"""Pinned Pack browsing and isolated review controllers."""

import json
from contextlib import ExitStack
from dataclasses import dataclass
from difflib import unified_diff
from functools import partial
from itertools import islice

from .integrations.ozma._delta.ozmapack import _object
from .integrations.ozma.pack import Package, _diff


def _check_page(offset, limit):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid page")


def _page(rows, offset, limit):
    _check_page(offset, limit)
    return list(islice(rows, offset, offset + limit))


def _preview(resource):
    result = dict(
        key=resource.resource_id,
        rep=resource.representation_id,
        revision=resource.revision,
        size=resource.size,
        kind=resource.kind,
        root=resource.root,
        metadata=resource.metadata,
    )
    if resource.kind == "org.ozma.link/1":
        return dict(result, state="unresolved dependency")
    if resource.kind != "bytes":
        return dict(result, state="encoded")
    try:
        data = resource.read(0, 8192)
    except ValueError as exc:
        if str(exc) != "missing shared block":
            raise
        return dict(result, state="missing shared block")
    truncated = resource.size > len(data)
    try:
        text = data.decode()
    except UnicodeDecodeError as exc:
        if not truncated or exc.reason != "unexpected end of data":
            return dict(result, state="binary")
        text = data[: exc.start].decode()
    if any(not c.isprintable() and c not in "\r\n\t" for c in text):
        return dict(result, state="binary")
    if not truncated and text.lstrip().startswith(("{", "[")):
        try:
            pretty = json.dumps(json.loads(text), indent=2, ensure_ascii=True)
        except (ValueError, RecursionError):
            pass
        else:
            if len(pretty) <= 8192:
                result["structured"] = pretty
    return dict(result, state="text", text=text, truncated=truncated)


@dataclass(frozen=True)
class Browser:
    """Keep the Package open for the lifetime of this pinned view."""

    pack: Package
    head: str

    def __post_init__(self):
        if not self.head:
            raise ValueError("explicit generation required")
        self.pack._seq(self.head)

    @classmethod
    def pin(cls, pack, at=None):
        point = pack.head if at is None else at
        return cls(pack, point)

    def generations(self, offset=0, limit=30):
        rows = self.pack.db.execute(
            "SELECT hash FROM generations WHERE seq<=? ORDER BY seq DESC",
            (self.pack._seq(self.head),),
        )
        return _page((row[0] for row in rows), offset, limit)

    def tree(self, offset=0, limit=30):
        return _page(
            (
                dict(
                    key=r.resource_id,
                    rep=r.representation_id,
                    revision=r.revision,
                    path=r.metadata.get("path"),
                    kind=r.kind,
                    size=r.size,
                )
                for r in self.pack.resources(at=self.head)
            ),
            offset,
            limit,
        )

    def history(self, key, rep="native", offset=0, limit=30):
        _check_page(offset, limit)
        # Apply the pin and page before decoding any change evidence.
        rows = self.pack.db.execute(
            """SELECT g.hash, c.revision, c.evidence
               FROM changes c JOIN generations g USING(seq)
               WHERE c.resource=? AND c.rep=? AND c.seq<=?
               ORDER BY c.seq DESC LIMIT ? OFFSET ?""",
            (key, rep, self.pack._seq(self.head), limit, offset),
        )
        return [
            dict(generation=point, revision=revision, author=_object(evidence).get("author"))
            for point, revision, evidence in rows
        ]

    def view(self, key="file:README.md", rep="native"):
        return _preview(self.pack.resolve(key, rep, at=self.head))

    def release(self, target):
        """Explicit full artifact scan; no build, extraction or execution."""
        from .integrations.ozma._delta.ozmapack_build import verified_binaries
        from .integrations.ozma._delta.ozmaos_pack import release_id

        source = self.pack.resolve("build:source", at=self.head)
        if source.kind != "org.ozma.build/1" or source.size > 8192:
            raise ValueError("invalid provenance")
        provenance = json.loads(source.read(0, source.size))
        binaries, manifest = verified_binaries(self.pack, self.head, target)
        return dict(
            generation=self.head,
            release=release_id(manifest),
            binaries=binaries,
            source=provenance["source"],
            recipe_sha256=provenance["recipe_sha256"],
        )

    def compare(self, base, offset=0, limit=30):
        if not base:
            raise ValueError("explicit base required")
        for row in _page(_diff(self.pack, base, self.head), offset, limit):
            key, rep = row["resource_id"], row["representation_id"]
            old = self.pack.resolve(key, rep, at=base) if row["before_revision_id"] else None
            new = self.pack.resolve(key, rep, at=self.head) if row["after_revision_id"] else None
            row.update(_comparison(old, new, base, self.head))
            yield row


def _comparison(old, new, base, head):
    sides = [_preview(r) if r else None for r in (old, new)]
    result = dict(
        before=sides[0],
        after=sides[1],
        metadata_changed=not old or not new or (old.kind, old.metadata) != (new.kind, new.metadata),
        payload_changed=not old or not new or old.root != new.root,
    )
    if all(s is None or (s["state"] == "text" and not s["truncated"]) for s in sides):
        lines = [s["text"].splitlines(keepends=True) if s else [] for s in sides]
        result["unified"] = list(unified_diff(*lines, fromfile=base, tofile=head))
    return result


def demo_view() -> dict:
    from .native_changes_lab import disposable

    with disposable() as lab:
        point = lab.propose(
            {"file:README.md": b"# Orchard\nHarvest notes\n"},
            title="Add harvest notes",
            issue="task:7",
            session="session:3",
        )
        lab.check(point, passed=True)
        lab.review("bea", point, approve=True)
        item = lab.inbox("cy")[-1]
        with Package.open(lab.candidate) as pack:
            browser = Browser.pin(pack)
            diff = next(browser.compare(lab.base))
            return {
                "title": "Pack & Delta · disposable review",
                "rows": [
                    dict(
                        id="pack",
                        label="Orchard / README.md",
                        detail=browser.view()["text"].strip(),
                    ),
                    dict(
                        id="compare",
                        label="Compare generations",
                        detail=f"{lab.base[:10]} → {browser.head[:10]}\n"
                        + "".join(diff["unified"]),
                    ),
                    dict(
                        id="review",
                        label=item["value"]["title"],
                        detail=f"{item['id']} · {item['status']} · {len(item['votes'])}/2 approvals · fixture check passed",
                    ),
                ],
            }


def local_controller(stack, path, at=None, base=None, offset=0):
    """The caller's ExitStack owns the read-only handle across navigation."""
    repo = Browser.pin(stack.enter_context(Package.open(path)), at)
    if type(offset) is not int or offset < 0:
        raise ValueError("invalid offset")
    if base is not None:
        repo.pack._seq(base)
    return _Controller(stack, repo=repo, base=base, offset=offset)


def demo_controller(stack):
    from .native_changes_lab import disposable

    lab = stack.enter_context(disposable())
    point = lab.propose(
        {"file:README.md": b"# Orchard\nHarvest notes\n"},
        title="Add harvest notes",
        issue="task:7",
        session="session:3",
    )
    lab.comment("bea", point, "file:README.md", 10, 23, "Which fruit is ready?")
    return _Controller(stack, lab=lab)


def forge_controller(stack, client):
    """Open a host-authorized native_forge.Client, retaining pinned Pack handles."""
    from .native_forge_controller import ForgeController

    return ForgeController(stack, client)


def _content(preview):
    text = preview.get("text", preview["state"])
    return text + ("\n[Partial preview]" if preview.get("truncated") else "")


def _bounded(text, limit):
    text = text.replace("\0", "\\0")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _diff_text(change):
    fields = [field for field in ("metadata", "payload") if change[field + "_changed"]]
    lines = ["Changed: " + ", ".join(fields) if fields else "No differences"]
    lines.extend(line.rstrip("\n") for line in change.get("unified", ()))
    for side in ("before", "after"):
        value = change[side]
        if value:
            lines.append(f"{side}: {value['kind']} · {value['size']} bytes · {value['revision']}")
            if "unified" not in change:
                lines.append(value["state"] + (" · partial" if value.get("truncated") else ""))
            if change["metadata_changed"]:
                lines.append(json.dumps(value["metadata"], ensure_ascii=False))
    return "\n".join(lines)


class _Controller:
    """Only actions registered by the displayed page can be invoked."""

    def __init__(self, stack, *, lab=None, repo=None, base=None, offset=0):
        self.lab = lab
        self.stack = stack.enter_context(ExitStack())
        self._packs = {}
        self._trail = []
        if lab:
            self._page = self._home
        elif base is not None:
            self._page = partial(self._compare, repo, base, offset)
        else:
            self._page = partial(self._tree, repo, offset)
        self._actions = None

    def _row(self, key, label, detail, page=None, *, action=None):
        if len(key) > 1024:
            key = f"binding:{len(self._rows)}"
        self._rows.append(dict(id=key, label=_bounded(label, 512), detail=_bounded(detail, 65536)))
        self._actions[key] = page, action

    @property
    def at_root(self):
        return not self._trail

    def view(self):
        self._rows, self._actions = [], {}
        self._input = None
        title, layout = self._page()
        if not self._rows:
            self._row("empty", "No entries", "Go back to return.")
        result = dict(title=_bounded(title, 1024), rows=self._rows, show_details=True)
        if self._input:
            result['input'] = dict(label=self._input[0], value='')
        if self.lab:
            result['reviews'] = {key: self._rows[0]['detail'] for key, (_, action) in self._actions.items()
                                 if action and (key.startswith('approve:') or key in ('request', 'resubmit'))}
        if layout:
            result["layout"] = layout
        if getattr(self._page, 'func', None) == self._tree:
            result['searchable'] = True
        return result

    def submit(self, value):
        if not getattr(self, '_input', None):
            raise ValueError('no active comment input')
        if type(value) is not str or not value.strip() or len(value) > 4096 or '\0' in value:
            raise ValueError('expected a comment of 1–4096 characters')
        self._input[1](value)
        return self.view()

    def open(self, row_id):
        if self._actions is None:
            self.view()
        page, action = self._actions.get(row_id, (None, None))
        if action:
            action()
        if page:
            self._trail.append((self._page, row_id))
            self._page = page
        result = self.view()
        if not page and row_id in self._actions:
            result["focus"] = row_id
        return result

    def back(self):
        if not self._trail:
            return None
        self._page, key = self._trail.pop()
        result = self.view()
        if key in self._actions:
            result["focus"] = key
        return result

    def _paginate(self, rows, offset, render):
        if offset:
            self._row(
                "prev",
                "Previous page",
                f"Offset {max(0, offset - 30)}",
                partial(render, max(0, offset - 30)),
            )
        yield from rows[:30]
        if len(rows) > 30:
            self._row("next", "Next page", f"Offset {offset + 30}", partial(render, offset + 30))

    def _tree(self, repo, offset=0):
        items = repo.tree(offset, 31)
        for item in self._paginate(items, offset, partial(self._tree, repo)):
            key, rep = item["key"], item["rep"]
            self._row(
                json.dumps([key, rep]),
                f"{item['path'] or key} · {rep}",
                f"{key} · {item['size']} bytes · {item['revision']}\n{_content(repo.view(key, rep))}",
                partial(self._file, repo, key, rep),
            )
        if not items:
            self._row("empty", "No resources on this page", repo.head)
        self._row("generations", "Generations", repo.head, partial(self._generations, repo))
        previous = repo.generations(1, 1)
        if previous:
            self._row(
                "compare",
                "Compare with previous generation",
                previous[0],
                partial(self._compare, repo, previous[0]),
            )
        return f"Pack · {repo.head} · offset {offset}", None

    def _generations(self, repo, offset=0):
        points = repo.generations(offset, 31)
        for point in self._paginate(points, offset, partial(self._generations, repo)):
            self._row(
                point,
                point[:16] + (" · pinned" if point == repo.head else ""),
                point,
                partial(self._generation, repo, point),
            )
        return "Pack · Generations", None

    def _generation(self, repo, point):
        self._row("tree", "Browse tree", point, partial(self._tree, Browser.pin(repo.pack, point)))
        if point != repo.head:
            self._row(
                "compare",
                "Compare to pinned generation",
                f"{point} → {repo.head}",
                partial(self._compare, repo, point),
            )
        return f"Generation · {point}", None

    def _file(self, repo, key, rep, pinned=None):
        data = repo.view(key, rep)
        self._row("content", f"{key} · {rep}", _content(data))
        if "structured" in data:
            self._row("json", "Formatted JSON", data["structured"])
        self._row(
            "history", "Revision history", data["revision"],
            partial(self._history, repo, key, rep, pinned or repo),
        )
        self._row(
            "metadata",
            "Resource metadata",
            json.dumps(
                {k: v for k, v in data.items() if k not in {"text", "structured"}}, indent=2
            ),
        )
        if pinned and repo.head != pinned.head:
            self._revision_action(pinned, repo.head, key, rep)
        return f"{key} · {repo.head}", "code"

    def _history(self, repo, key, rep, pinned, offset=0):
        items = repo.history(key, rep, offset, 31)
        render = partial(self._history, repo, key, rep, pinned)
        for item in self._paginate(items, offset, render):
            point = item["generation"]
            self._row(
                point,
                f"{point[:12]} · {item['author'] or 'Unknown author'}",
                f"{point}\n{item['revision'] or 'Removed'}",
                partial(self._revision, repo, item, pinned, key, rep),
            )
        return f"History · {key} · {rep}", None

    def _revision(self, repo, item, pinned, key, rep):
        point = item["generation"]
        if item["revision"] is not None:
            return self._file(Browser(repo.pack, point), key, rep, pinned)
        page = self._generation(repo, point)
        self._revision_action(pinned, point, key, rep, removed=True)
        return page

    def _revision_action(self, pinned, point, key, rep, removed=False):
        self._row(
            "compare-revision", "Compare to pinned revision",
            f"{key} · {rep}\n{point} → {pinned.head}",
            partial(self._revision_diff, pinned, point, key, rep, removed),
        )

    def _revision_diff(self, pinned, point, key, rep, removed):
        old = None if removed else pinned.pack.resolve(key, rep, at=point)
        new = pinned.pack.resolve(key, rep, at=pinned.head)
        change = _comparison(old, new, point, pinned.head)
        detail = f"{point} → {pinned.head}\n" + ("before: Removed\n" if removed else "")
        self._row(json.dumps([key, rep]), f"{key} · {rep}", detail + _diff_text(change))
        return f"Compare {point[:12]} → {pinned.head[:12]}", "diff"

    def _compare(self, repo, base, offset=0):
        items = list(repo.compare(base, offset, 31))
        for change in self._paginate(items, offset, partial(self._compare, repo, base)):
            key, rep = change["resource_id"], change["representation_id"]
            side = repo if change["after"] else Browser.pin(repo.pack, base)
            self._row(
                json.dumps([key, rep]),
                f"{change['change']} · {key} · {rep}",
                _diff_text(change),
                partial(self._file, side, key, rep),
            )
        if not items:
            self._row("empty", "No differences on this page", f"{base} → {repo.head}")
        self._row("tree", "Browse pinned tree", repo.head, partial(self._tree, repo))
        return f"Compare {base[:12]} → {repo.head[:12]} · offset {offset}", "diff"

    def _candidate(self, item):
        key = item["id"]
        if key not in self._packs:
            path = self.lab.candidate_for(key)
            pack = self.stack.enter_context(Package.open(path))
            self._packs[key] = Browser.pin(pack, item["value"]["desired"]["generation"])
        return self._packs[key]

    def _reopen(self):
        self.stack.close()
        self._packs.clear()
        self.lab.reopen()

    def _summary(self, item):
        status = self.lab.check_status("ada", item["id"])
        check = {None: "pending", True: "passed", False: "failed"}[status]
        desired = item["value"]["desired"]
        return (
            f"{item['id']} · {item['status']} · {len(item['votes'])}/2 approvals "
            f"· fixture check {check}\n{desired['author']} · {desired['issue']} · {desired['session']}\n"
            f"{desired['base']} → {desired['generation']}\nDelta point: {item['point']}\n"
            f"Approved by: {', '.join(item['votes']) or '—'} · Last actor: {item['actor']}"
        )

    def _home(self):
        item = self.lab.inbox("ada")[-1]
        repo = self._candidate(item)
        self._row("inbox", "Delta review inbox", self._summary(item), self._inbox)
        self._row("tree", "Orchard · Candidate tree", repo.head, partial(self._tree, repo))
        self._row("generations", "Generations", repo.head, partial(self._generations, repo))
        self._row(
            "compare",
            "Compare generations",
            f"{self.lab.base} → {repo.head}",
            partial(self._compare, repo, self.lab.base),
        )
        self._row(
            "reopen",
            "Reopen disposable review ledger",
            "Reload ballots, checks and threads from disk.",
            self._inbox,
            action=self._reopen,
        )
        return "Pack & Delta · Disposable Orchard review", None

    def _inbox(self):
        for item in reversed(self.lab.inbox("ada")):
            self._row(
                item["id"],
                f"{item['id']} · {item['value']['title']} · {item['status']}",
                self._summary(item),
                partial(self._review, item["id"]),
            )
        return "Delta · Review inbox · Disposable", None

    def _review(self, key):
        items = self.lab.inbox("ada")
        item = next(i for i in items if i["id"] == key)
        repo = self._candidate(item)
        point = item["point"]
        self._row(
            "compare",
            "Review changes",
            self._summary(item),
            partial(self._compare, repo, self.lab.base),
        )
        threads = [t for t in self.lab.threads("ada") if t["proposal"] == key]
        active = item["status"] == "open"
        if threads:
            thread = threads[0]
            self._row(
                "thread",
                "README.md · Discussion" + (" · outdated" if thread["outdated"] else ""),
                thread["quote"],
                partial(self._thread, key),
            )
        elif active:
            self._row(
                "comment",
                "Bea · Start README.md thread",
                "Check the harvest date.",
                partial(self._thread, key),
                action=partial(
                    self.lab.comment,
                    "bea",
                    point,
                    "file:README.md",
                    10,
                    23,
                    "Check the harvest date.",
                ),
            )
        if active:
            if not threads:
                self._input = ('Bea · Comment on README.md', partial(
                    self.lab.comment, 'bea', point, 'file:README.md', 10, 23))
            self._row(
                "check",
                "Pass fixture check",
                "Verify both Packs and record synthetic success.",
                action=partial(self.lab.check, point, passed=True),
            )
            self._row(
                "fail",
                "Fail fixture check",
                "Block further approvals for this round.",
                action=partial(self.lab.check, point, passed=False),
            )
            reviewers = sorted(self.lab.reviewers.difference(item["votes"]))
            actor = reviewers[0]
            self._row(
                "request",
                f"{actor} · Request changes",
                "Reject this round. Ada can submit a replacement.",
                action=partial(self.lab.review, actor, point, approve=False),
            )
            if self.lab.check_status("ada", key):
                for actor in reviewers:
                    self._row(
                        "approve:" + actor,
                        f"{actor} · Approve",
                        "Two approvals advance only the disposable Delta target.",
                        action=partial(self.lab.review, actor, point, approve=True),
                    )
        elif item["status"] == "rejected" and item == items[-1]:
            self._row(
                "resubmit",
                "Ada · Resubmit with fruit details",
                "Add apples to README.md and fruit.json. Reset approvals and checks.",
                action=partial(self._resubmit, item, len(items) + 1),
            )
        return f"{key} · {item['status']} · Disposable review", None

    def _resubmit(self, item, number):
        desired = item["value"]["desired"]
        self.lab.propose(
            {
                "file:README.md": f"# Orchard\nHarvest notes: apples (round {number})\n".encode(),
                "file:fruit.json": b'["apple"]\n',
            },
            title=item["value"]["title"],
            issue=desired["issue"],
            session=desired["session"],
            replaces=item["point"],
        )
        key = self.lab.inbox("ada")[-1]["id"]
        self._page = partial(self._review, key)
        parent, _ = self._trail[-1]
        self._trail[-1] = parent, key

    def _thread(self, key):
        item = next(i for i in self.lab.inbox("ada") if i["id"] == key)
        thread = next(t for t in self.lab.threads("ada") if t["proposal"] == key)
        status = "resolved" if thread["resolved"] else "open"
        if thread["outdated"]:
            status += " · outdated"
        self._row(
            "anchor",
            f"{thread['key']} · {status}",
            f"{thread['quote']} [{thread['start']}:{thread['end']}]\nRevision: {thread['revision']}\nPoint: {thread['point']}",
        )
        for index, msg in enumerate(thread["messages"]):
            self._row(f"message:{index}", msg["author"], msg["body"])
        if item["status"] == "open":
            args = (item["point"], thread["key"], thread["id"])
            if not thread["resolved"]:
                self._input = ('Ada · Reply', partial(self.lab.reply, 'ada', *args))
                self._row(
                    "reply:cy",
                    "Cy · Reply",
                    "Please include fruit.json in the update.",
                    action=partial(
                        self.lab.reply, "cy", *args, "Please include fruit.json in the update."
                    ),
                )
                self._row(
                    "reply",
                    "Ada · Reply",
                    "I'll check with the orchard team.",
                    action=partial(
                        self.lab.reply, "ada", *args, "I'll check with the orchard team."
                    ),
                )
            verb = "reopen" if thread["resolved"] else "resolve"
            self._row(
                verb,
                f"Bea · {verb.title()} thread",
                thread["quote"],
                action=partial(self.lab.resolve, "bea", *args, not thread["resolved"]),
            )
        return f"Discussion · {key} · {status}", None
