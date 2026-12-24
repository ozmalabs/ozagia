"""Host-authorized local review. One protected target per private directory."""

import os
import json
import re
from hashlib import sha256
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .integrations.ozma._delta import discussion
from .integrations.ozma._delta.delta_changes import Changes
from .integrations.ozma._delta.delta_ledger import Ledger
from .integrations.ozma.pack import Package, _diff
from .native_changes import Browser, _bounded, _diff_text

_DIFF_PAGE = 4


def _projection(change):
    # Keep Pack metadata, history and unrelated bindings out of the review protocol.
    row = {k: change[k] for k in ("resource_id", "representation_id", "change")}
    row["detail"] = _bounded(_diff_text(change), 32768)
    for side in ("before", "after"):
        preview = change[side]
        row[side] = preview and {
            k: preview[k] for k in ("revision", "state", "text", "truncated") if k in preview
        }
    return row


def initialize(directory, source, *, expected, reviewers):
    """Trusted provisioning only. Snapshot an explicitly authorized generation."""
    root = Path(directory)
    root.mkdir(mode=0o700)
    with Package.open(source) as pack:
        if not expected:
            raise ValueError("explicit generation required")
        pack.verify(expected=expected)
        pack.snapshot(root / "source.ozma")
        value = dict(package=pack.id, generation=expected)
    delta = Changes(
        Ledger(root / "review.db"), "forge", authorize=lambda *args: True, admit=lambda *args: True
    )
    delta.create("host", "rule", "policy", dict(reviewers=list(reviewers), quorum=2))
    delta.create("host", "target", "pack", value, policy="rule")
    (root / "forge-v1.lock").touch(exist_ok=False)


class Client:
    """The trusted host binds identity and supplies a live grants lookup."""

    def __init__(self, directory, actor, *, authorize):
        self.root = Path(directory).absolute()
        self.actor = actor
        self._authorize = authorize
        self.require("read")

    def require(self, action):
        if self._authorize(self.actor, action) is not True:
            raise PermissionError("operation denied")

    @contextmanager
    def _session(self, action="read"):
        import fcntl

        self.require("read")
        root = self.root
        if root.is_symlink() or root.stat().st_mode & 0o077 or root.stat().st_uid != os.getuid():
            raise PermissionError("private local directory required")
        with (root / "forge-v1.lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.require("read")
            self.require(action)
            if any(p.is_symlink() for p in root.iterdir()) or not (root / "review.db").is_file():
                raise ValueError("invalid store")
            yield _Store(self)

    def view(self):
        with self._session() as s:
            return dict(
                items=s.items,
                threads=s.threads(),
                checks=s.checks,
                receipts=s.receipts,
                reviewers=s.policy["value"]["reviewers"],
                base=s.base,
            )

    def diff(self, expected, offset=0):
        """Read only the recorded changes at a proposal's current Delta point."""
        with self._session() as s:
            item = next((i for i in s.items if i["point"] == expected), None)
            if item is None:
                raise ValueError("stale decision")
            desired = item["value"]["desired"]
            count = len(desired["revisions"])
            if type(offset) is not int or not 0 <= offset < count:
                raise ValueError("invalid diff offset")
            with s.verified_pack(s.path(item), desired) as pack:
                changes = Browser.pin(pack).compare(desired["base"], offset, _DIFF_PAGE)
                return [_projection(change) for change in changes]

    def propose(self, edits, *, base, title, issue, session, description="", replaces=None):
        with self._session("propose") as s:
            if not all(type(x) is str and x.strip() for x in (issue, session)):
                raise ValueError("issue and session required")
            if base != s.base or s.target["value"]["generation"] != base:
                raise ValueError("stale base or pending integration")
            previous = s.items[-1] if s.items else None
            if previous and previous["status"] != "accepted":
                if replaces != previous["point"] or previous["authors"] != [self.actor]:
                    raise ValueError("expected latest author revision")
            elif replaces is not None:
                raise ValueError("unexpected replacement")
            key = "change-" + uuid4().hex
            with TemporaryDirectory(dir=self.root) as tmp, s.candidate(tmp, key, base) as pack:
                with pack.workspace(expected=base, evidence={"author": self.actor}) as batch:
                    for name, data in edits.items():
                        resource = pack.resolve(name, at=base)
                        if type(data) is not bytes or resource.kind != "bytes":
                            raise ValueError("expected bytes")
                        batch.put(name, data, metadata=resource.metadata)
                pack.verify()
                revisions = list(_diff(pack, base, pack.head))
                if not revisions:
                    raise ValueError("no changes")
                desired = dict(
                    package=pack.id,
                    base=base,
                    generation=pack.head,
                    revisions=revisions,
                    author=self.actor,
                    issue=issue,
                    session=session,
                    description=description,
                    replaces=replaces,
                )
            return s.delta.propose(self.actor, key, "target", s.target["point"], title, desired)

    def check(self, expected, *, passed, evidence, request_id=None):
        with self._session("check") as s:
            item = s.current(expected)
            if type(passed) is not bool or type(evidence) is not str or not evidence.strip():
                raise ValueError("explicit check and evidence required")
            if self.actor in item["authors"]:
                raise PermissionError("independent check required")
            s.verify(item)
            previous, fields = s.request(request_id, 'check', expected, passed, evidence)
            if previous:
                if previous != s.checks[item['id']]:
                    raise ValueError('superseded check')
                return previous
            return s.record(
                "check", item, passed=passed, evidence=evidence, invalidated=bool(item["votes"]), **fields
            )

    def review(self, expected, *, approve, check=None):
        with self._session("review") as s:
            item = s.current(expected)
            if approve:
                s.verify(item)
                current = s.assurance(item)
                if check is not None and check != current:
                    raise ValueError("stale check")
            return s.delta.review(self.actor, item["id"], expected, approve)

    def comment(self, expected, key, start, end, body, *, request_id=None):
        with self._session("comment") as s:
            item = s.current(expected)
            desired = item["value"]["desired"]
            revision = next((r for r in desired["revisions"] if r["resource_id"] == key
                             and r["representation_id"] == "native"), None)
            if not revision or not revision["after_revision_id"]:
                raise ValueError("expected changed text")
            with s.verified_pack(s.path(item), desired) as pack:
                preview = Browser.pin(pack).view(key)
            if (
                preview["state"] != "text"
                or preview["truncated"]
                or revision["after_revision_id"] != preview["revision"]
            ):
                raise ValueError("expected changed text")
            state = s.states.get((item["id"], key), dict(text=preview["text"], threads=[]))
            previous, fields = s.request(request_id, 'comment', expected, key, start, end, body)
            if previous:
                return previous['state']['threads'][-1]
            thread = discussion.comment(state, self.actor, start, end, body)
            thread.update(revision=preview["revision"], point=expected)
            s.record("discussion", item, key=key, state=state, **fields)
            return thread

    def reply(self, expected, key, thread, body):
        return self._discuss(expected, key, thread, discussion.reply, body)

    def resolve(self, expected, key, thread, resolved):
        return self._discuss(expected, key, thread, discussion.resolve, resolved)

    def _discuss(self, expected, key, thread, operation, value):
        with self._session("comment") as s:
            item = s.current(expected)
            state = s.states[item["id"], key]
            if operation == discussion.reply and any(
                t["id"] == thread and t["resolved"] for t in state["threads"]
            ):
                raise ValueError("thread resolved")
            result = operation(state, self.actor, thread, value)
            s.record("discussion", item, key=key, state=state)
            return result

    def integrate(self, expected):
        """Materialize an accepted target once. Retry reconciles an interrupted link."""
        with self._session("integrate") as s:
            item = s.current(expected, "accepted")
            desired = item["value"]["desired"]
            if s.target["value"] != desired:
                raise ValueError("stale target")
            if item["id"] in s.receipts:
                return s.receipts[item["id"]]
            s.verify(item)
            check = s.assurance(item)
            output = self.root / ("integrated-" + expected + ".ozma")
            if not output.exists():
                with TemporaryDirectory(dir=self.root) as tmp:
                    staged = Path(tmp) / "new.ozma"
                    with Package.open(s.path(item)) as pack:
                        pack.snapshot(staged)
                    s.verify_pack(staged, desired)
                    os.link(staged, output)
            s.verify_pack(output, desired)
            s.verify(item)
            s.assurance(item)
            self.require("integrate")
            return s.record(
                "integration",
                item,
                target=s.target["point"],
                check=check,
                policy=s.policy["point"],
                output=output.name,
                base=s.base,
                parents=[s.target["point"], check],
            )


class _Store:
    """One locked operation; discard all projections before releasing the lock."""

    def __init__(self, client):
        self.client = client
        self.root = client.root
        self.actor = client.actor
        ledger = Ledger(self.root / "review.db")
        self.delta = Changes(
            ledger,
            "forge",
            authorize=lambda actor, action, scope, key: client._authorize(
                actor, "propose" if action == "submit" else action
            ),
            admit=lambda actor, key, kind, old, value: kind == "pack",
        )
        self.policy = self.delta.read(self.actor, "rule")
        self.target = self.delta.read(self.actor, "target")
        ledger.impact(self.target["point"])  # verifies all canonical point identities and parents
        self.items, self.states, self.checks, self.receipts = [], {}, {}, {}
        self.requests = {}
        self.source = self.root / "source.ozma"
        self.last = None
        cursor = None
        while page := ledger.feed(after=cursor):
            for event in page:
                cursor, ref = event["point"], event["ref"]
                if event["scope"] == "forge":
                    if ref["version"] == 1 and ref["id"] == "target":
                        self.base = ref["value"]["generation"]
                        self.package = ref["value"]["package"]
                    if ref["kind"] == "proposal" and ref["version"] == 1:
                        self.items.append(self.delta.read(self.actor, ref["id"]))
                    continue
                if event["scope"] != "evidence" or not self.items:
                    raise ValueError("unexpected event")
                item = self.items[-1]
                links = [ref["decision"]]
                if event["kind"] == "integration":
                    links.extend([ref["target"], ref["check"]])
                if self.last:
                    links.append(self.last)
                if (
                    event["parents"] != list(dict.fromkeys(links))
                    or ref["proposal"] != item["id"]
                    or ref["generation"] != item["value"]["desired"]["generation"]
                ):
                    raise ValueError("invalid evidence chain")
                self.last = cursor
                if 'request_id' in ref:
                    identity = ref['actor'], ref['request_id']
                    if identity in self.requests:
                        raise ValueError('duplicate request')
                    self.requests[identity] = dict(ref, point=cursor)
                proposal = ref["proposal"]
                if event["kind"] == "discussion":
                    self.states[proposal, ref["key"]] = ref["state"]
                elif event["kind"] == "check":
                    self.checks[proposal] = dict(ref, point=cursor)
                elif event["kind"] == "integration":
                    self.restore(ref, cursor)
                else:
                    raise ValueError("unexpected event")
        for old in self.items[:-1]:
            if old["status"] == "open":
                old["status"] = "superseded"

    def restore(self, ref, point):
        item = self.items[-1]
        output = "integrated-" + item["point"] + ".ozma"
        target = self.delta.read(self.actor, "target", point=ref["target"])
        desired = item["value"]["desired"]
        check = self.checks[item["id"]]
        policy = self.delta.read(self.actor, "rule", point=item["governance"])["value"]
        voters = set(item["votes"])
        if (
            item["status"] != "accepted"
            or len(voters) < policy["quorum"]
            or not voters.issubset(policy["reviewers"])
            or not voters.isdisjoint(item["authors"])
            or check["passed"] is not True
            or check["invalidated"]
            or check["actor"] in item["authors"]
            or ref["proposal"] != item["id"]
            or ref["decision"] != item["point"]
            or ref["generation"] != desired["generation"]
            or ref["base"] != self.base
            or desired["base"] != self.base
            or ref["policy"] != item["governance"]
            or ref["output"] != output
            or ref["check"] != check["point"]
            or target["value"] != desired
        ):
            raise ValueError("invalid receipt")
        self.source = self.root / output
        self.verify_pack(self.source, desired)
        self.base = desired["generation"]
        self.receipts[item["id"]] = dict(ref, point=point)

    def path(self, item):
        return self.root / (item["id"] + ".ozma")

    @contextmanager
    def candidate(self, tmp, key, base):
        path = Path(tmp) / (key + ".ozma")
        with Package.open(self.source) as pack:
            self.verify_source(pack, base)
            pack.snapshot(path)
        with Package.open(path, writable=True) as pack:
            yield pack
        # Only a closed, verified Pack may be referenced by a durable proposal.
        os.link(path, self.root / path.name)

    def current(self, expected, status="open"):
        if (
            not self.items
            or self.items[-1]["point"] != expected
            or self.items[-1]["status"] != status
        ):
            raise ValueError("stale decision")
        return self.items[-1]

    def verify_source(self, pack, proposed):
        if pack.id != self.package or pack.head != self.base:
            raise ValueError(
                f"divergence: base={self.base} current={pack.head} proposed={proposed}"
            )
        pack.verify(expected=self.base)

    def verify_pack(self, path, desired):
        with self.verified_pack(path, desired):
            pass

    @contextmanager
    def verified_pack(self, path, desired):
        with Package.open(path) as pack:
            pack.verify(expected=desired["generation"])
            if (
                pack.id != self.package
                or desired["package"] != pack.id
                or list(_diff(pack, desired["base"], pack.head)) != desired["revisions"]
            ):
                raise ValueError("candidate mismatch")
            yield pack

    def verify(self, item):
        desired = item["value"]["desired"]
        if desired["base"] != self.base:
            raise ValueError("stale base")
        with Package.open(self.source) as pack:
            self.verify_source(pack, desired["generation"])
        self.verify_pack(self.path(item), desired)

    def assurance(self, item):
        check = self.checks.get(item["id"])
        if (
            not check
            or not check["passed"]
            or check["invalidated"]
            or check["generation"] != item["value"]["desired"]["generation"]
            or self.policy["point"] != item["governance"]
        ):
            raise ValueError("missing current check or stale policy")
        rule = self.policy["value"]
        if item["status"] == "accepted" and len(set(item["votes"])) < rule["quorum"]:
            raise ValueError("missing quorum")
        for actor in item["votes"]:
            if actor not in rule["reviewers"] or actor in item["authors"]:
                raise PermissionError("ineligible voter")
            for action in ("review", "read"):
                if self.client._authorize(actor, action) is not True:
                    raise PermissionError("revoked voter")
        if self.client._authorize(check["actor"], "check") is not True:
            raise PermissionError("revoked check")
        return check["point"]

    def request(self, request_id, *args):
        if request_id is None:
            return None, {}
        if not isinstance(request_id, str) or not re.fullmatch('[0-9a-f]{32}', request_id):
            raise ValueError('invalid request identifier')
        digest = sha256(json.dumps(args, separators=(',', ':')).encode()).hexdigest()
        previous = self.requests.get((self.actor, request_id))
        if previous and previous['request_digest'] != digest:
            raise ValueError('request identifier reused')
        return previous, dict(request_id=request_id, request_digest=digest)

    def record(self, kind, item, *, parents=(), **fields):
        ref = dict(
            actor=self.actor,
            proposal=item["id"],
            decision=item["point"],
            generation=item["value"]["desired"]["generation"],
            **fields,
        )
        links = [item["point"], *parents]
        if self.last:
            links.append(self.last)
        point = self.delta.ledger.append("evidence", kind, ref, parents=list(dict.fromkeys(links)))
        return dict(ref, point=point)

    def threads(self):
        return [
            dict(thread, proposal=proposal, key=key, outdated=proposal != self.items[-1]["id"])
            for (proposal, key), state in self.states.items()
            for thread in state["threads"]
        ]
