"""Single-process, synthetic review scenario. No production store or Git adapter."""

from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from .integrations.ozma._delta import discussion
from .integrations.ozma._delta.delta_changes import Changes
from .integrations.ozma._delta.delta_ledger import Ledger
from .integrations.ozma.pack import Package, _diff
from .native_changes import Browser


@contextmanager
def disposable():
    with TemporaryDirectory(prefix="ozagia-review-") as tmp:
        yield _Lab(Path(tmp))


class _Lab:
    def __init__(self, directory):
        self.source = directory / "source.ozma"
        with Package.create(self.source) as pack:
            with pack.workspace(expected=pack.head, evidence={"author": "ada"}) as batch:
                batch.put("file:README.md", b"# Orchard\n", metadata={"path": "README.md"})
                batch.put("file:fruit.json", b"[]", metadata={"path": "fruit.json"})
            self.base = pack.head
            self.package = pack.id
        self.reviewers = {"bea", "cy"}
        self._connect()
        self._delta.create(
            "host", "rule", "policy", {"reviewers": sorted(self.reviewers), "quorum": 2}
        )
        self.target = self._delta.create(
            "host",
            "target",
            "pack",
            {"package": self.package, "generation": self.base},
            policy="rule",
        )

    def _connect(self):
        self._delta = Changes(
            Ledger(self.source.parent / "review.db"),
            "fixture",
            authorize=self._allow,
            admit=lambda actor, key, kind, old, value: kind in {"policy", "pack"},
        )
        self._rounds = []
        self._states = {}
        self._checks = {}
        self._last_event = None

    def reopen(self):
        """Reconstruct the fixture from its own private ledger while disposable is live."""
        self._connect()
        cursor = None
        while page := self._delta.ledger.feed(after=cursor):
            for event in page:
                cursor = event["point"]
                ref = event["ref"]
                if event["scope"] == "discussion-ci":
                    self._apply(cursor, ref)
                elif ref["version"] == 1:
                    if ref["id"] == "target":
                        self.target = cursor
                        self.base = ref["value"]["generation"]
                        self.package = ref["value"]["package"]
                    elif ref["kind"] == "proposal":
                        self._rounds.append(ref["id"])
        with Package.open(self.source) as pack:
            pack.verify(expected=self.base)
        for item in self.inbox("ada"):
            self._verify(item)

    def _apply(self, point, ref):
        self._last_event = point
        if "passed" in ref:
            self._checks[ref["proposal"]] = ref["passed"]
        else:
            self._states[ref["proposal"], ref["key"]] = ref["state"]

    def _record(self, item, **fields):
        parents = [item["point"]]
        if self._last_event:
            parents.append(self._last_event)
        ref = dict(proposal=item["id"], **fields)
        point = self._delta.ledger.append("discussion-ci", "fixture", ref, parents=parents)
        self._apply(point, ref)

    def check_status(self, actor, proposal):
        self._delta.read(actor, proposal)
        return self._checks.get(proposal)

    def _allow(self, actor, action, scope, key):
        return (
            actor == "host"
            and action == "create"
            or actor == "ada"
            and action in {"read", "submit", "propose"}
            or actor in self.reviewers
            and action in {"read", "review"}
        )

    @property
    def candidate(self):
        return self.candidate_for(self._rounds[-1])

    def candidate_for(self, proposal):
        if proposal not in self._rounds:
            raise KeyError(proposal)
        return self.source.parent / (proposal + ".ozma")

    def inbox(self, actor):
        return [self._delta.read(actor, key) for key in self._rounds]

    def propose(self, edits, *, title, issue, session, description="", replaces=None):
        previous = None
        if self._rounds:
            last = self.inbox("ada")[-1]
            if last["status"] != "rejected" or last["point"] != replaces:
                raise ValueError("expected latest rejected proposal")
            previous = last["id"]
        if not all(type(s) is str and s.strip() for s in (issue, session)):
            raise ValueError("issue and session required")
        key = f"change-{len(self._rounds) + 1}"
        path = self.source.parent / (key + ".ozma")
        with Package.open(self.source) as pack:
            pack.verify(expected=self.base)
            pack.snapshot(path)
        try:
            with Package.open(path, writable=True) as pack:
                with pack.workspace(expected=self.base, evidence={"author": "ada"}) as batch:
                    for name, data in edits.items():
                        resource = pack.resolve(name, at=self.base)
                        if type(data) is not bytes:
                            raise TypeError("expected bytes")
                        batch.put(name, data, metadata=resource.metadata)
                pack.verify()
                revisions = list(_diff(pack, self.base, pack.head))
                if not revisions:
                    raise ValueError("no changes")
                desired = dict(
                    package=pack.id,
                    base=self.base,
                    generation=pack.head,
                    revisions=revisions,
                    author="ada",
                    issue=issue,
                    session=session,
                    description=description,
                    previous=previous,
                    replaces=replaces,
                )
            point = self._delta.propose("ada", key, "target", self.target, title, desired)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        self._rounds.append(key)
        return point

    def _current(self, actor, expected):
        item = self._delta.read(actor, self._rounds[-1])
        if item["point"] != expected or item["status"] != "open":
            raise ValueError("stale decision")
        return item

    def _verify(self, item):
        desired = item["value"]["desired"]
        with Package.open(self.candidate_for(item["id"])) as pack:
            pack.verify(expected=desired["generation"])
            if (
                pack.id != self.package
                or list(_diff(pack, self.base, pack.head)) != desired["revisions"]
            ):
                raise ValueError("candidate mismatch")
        with Package.open(self.source) as pack:
            if pack.id != self.package or pack.head != self.base:
                raise ValueError(
                    f"divergence: base={self.base} current={pack.head} proposed={desired['generation']}"
                )
            pack.verify(expected=self.base)

    def check(self, expected, *, passed):
        """Inject synthetic CI for this proposal only; no recipes run."""
        item = self._current("ada", expected)
        self._verify(item)
        self._record(item, passed=passed is True)

    def review(self, actor, expected, *, approve):
        item = self._current(actor, expected)
        if approve:
            self._verify(item)
            if self._checks.get(item["id"]) is not True:
                raise ValueError("missing current check")
        return self._delta.review(actor, item["id"], expected, approve)

    def comment(self, actor, expected, key, start, end, body):
        item = self._current(actor, expected)
        desired = item["value"]["desired"]
        with Package.open(self.candidate) as pack:
            preview = Browser.pin(pack, desired["generation"]).view(key)
        if (
            preview["state"] != "text"
            or preview["truncated"]
            or not any(r["after_revision_id"] == preview["revision"] for r in desired["revisions"])
        ):
            raise ValueError("expected changed text")
        state = deepcopy(
            self._states.get((item["id"], key), dict(text=preview["text"], threads=[]))
        )
        thread = discussion.comment(state, actor, start, end, body)
        thread.update(revision=preview["revision"], point=expected)
        self._record(item, key=key, state=state)
        return deepcopy(thread)

    def resolve(self, actor, expected, key, thread, resolved):
        item = self._current(actor, expected)
        state = deepcopy(self._states[item["id"], key])
        result = discussion.resolve(state, actor, thread, resolved)
        self._record(item, key=key, state=state)
        return deepcopy(result)

    def reply(self, actor, expected, key, thread, body):
        item = self._current(actor, expected)
        state = deepcopy(self._states[item["id"], key])
        result = discussion.reply(state, actor, thread, body)
        self._record(item, key=key, state=state)
        return deepcopy(result)

    def threads(self, actor):
        items = self.inbox(actor)
        return [
            dict(deepcopy(thread), proposal=proposal, key=key, outdated=proposal != items[-1]["id"])
            for (proposal, key), state in self._states.items()
            for thread in state["threads"]
        ]
