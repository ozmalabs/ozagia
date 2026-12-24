"""Review pages for a single host-bound local identity."""

import json
from dataclasses import dataclass
from functools import partial
from itertools import accumulate

from .native_changes import _Controller, _content
from .native_forge import _DIFF_PAGE


@dataclass(frozen=True)
class _Passage:
    proposal: str
    point: str
    resource: str
    revision: str
    text: str


class ForgeController(_Controller):
    def __init__(self, stack, client):
        super().__init__(stack)
        self.client = client
        self._page = self._inbox

    def view(self):
        self.state = self.client.view()
        result = super().view()
        result["reviews"] = {
            key: self._rows[0]["detail"]
            for key in ("approve", "request", "integrate")
            if key in self._actions
        }
        return result

    def _can(self, action):
        try:
            self.client.require(action)
        except PermissionError:
            return False
        return True

    def _summary(self, item):
        d = item["value"]["desired"]
        check = self.state["checks"].get(item["id"])
        assurance = "pending"
        if check:
            status = (
                "invalidated" if check["invalidated"] else "passed" if check["passed"] else "failed"
            )
            assurance = f"{status} · {check['actor']} · {check['evidence']} · {check['point']}"
        return (
            f"{item['status']} · {len(item['votes'])}/2 votes: {', '.join(item['votes']) or '—'}\n"
            f"{d['author']} · {d['issue']} · {d['session']}\n{d['base']} → {d['generation']}\n"
            f"Delta: {item['point']}\nCheck: {assurance}\n{d['description']}"
        )

    def _readiness(self, key):
        item = self._item(key)
        check = self.state['checks'].get(key)
        if item['status'] == 'rejected':
            outcome = f"Changes requested by {item['actor']} · a new round needs fresh checks and votes"
        elif key in self.state['receipts']:
            outcome = 'Integrated · receipt verified'
        elif item['status'] == 'accepted':
            outcome = 'Accepted · integration rechecks permissions and evidence'
        elif item['status'] == 'superseded':
            outcome = 'Replaced by a newer proposal'
        else:
            outcome = 'Open · two independent approvals required'
        self._row('status', 'Review outcome', outcome)
        status = ('Missing' if not check else 'Invalidated' if check['invalidated'] else
                  'Passed' if check['passed'] else 'Failed')
        self._row('checks', 'Fixture check · ' + status, check['evidence'] if check else 'No result yet')
        for index, actor in enumerate(self.state['reviewers']):
            vote = ('Approved' if actor in item['votes'] else
                    'Requested changes' if item['status'] == 'rejected' and item['actor'] == actor else 'No vote')
            self._row(f'vote:{index}', actor, vote)
        threads = [t for t in self.state['threads'] if t['proposal'] == key]
        unresolved = sum(not t['resolved'] for t in threads)
        self._row('discussions', f'{unresolved} unresolved discussions',
                  f'{len(threads)} total · advisory only. Return to the review to read threads.')
        return 'Review status · ' + item['value']['title'], None

    def _inbox(self):
        for item in reversed(self.state["items"]):
            self._row(
                item["id"],
                f"{item['value']['title']} · {item['status']}",
                self._summary(item),
                partial(self._review, item["id"]),
            )
        return f"Local review · {self.client.actor}", None

    def _item(self, key):
        return next(i for i in self.state["items"] if i["id"] == key)

    def _changes(self, key, offset, render):
        item = self._item(key)
        revisions = item["value"]["desired"]["revisions"]
        changes = self.client.diff(item["point"], offset)
        for change, revision in zip(changes, revisions[offset:offset + _DIFF_PAGE], strict=True):
            if any(change[k] != revision[k] for k in ("resource_id", "representation_id", "change")):
                raise ValueError("diff binding mismatch")
            for side in ("before", "after"):
                if (change[side] or {}).get("revision") != revision[side + "_revision_id"]:
                    raise ValueError("diff revision mismatch")
            yield change
        if offset:
            self._row("prev", "Previous changes", str(offset), partial(render, key, offset - _DIFF_PAGE))
        if offset + _DIFF_PAGE < len(revisions):
            self._row("next", "Next changes", str(len(revisions)), partial(render, key, offset + _DIFF_PAGE))

    def _comparison(self, key, offset=0):
        d = self._item(key)["value"]["desired"]
        for change in self._changes(key, offset, self._comparison):
            resource, rep = change["resource_id"], change["representation_id"]
            self._row(json.dumps([resource, rep]), f"{change['change']} · {resource} · {rep}",
                      change["detail"], partial(self._sides, change))
        return f"Compare {d['base'][:12]} → {d['generation'][:12]} · offset {offset}", "diff"

    def _sides(self, change):
        for side in ("before", "after"):
            if preview := change[side]:
                self._row(side, f"{side.title()} · {preview['revision']}", _content(preview))
        return change["resource_id"], "code"

    def _review(self, key, offset=0):
        item = self._item(key)
        self._row(
            "compare",
            "Review changes",
            self._summary(item),
            partial(self._comparison, key, offset),
        )
        for thread in self.state["threads"]:
            if thread["proposal"] == key:
                resource, tid = thread["key"], thread["id"]
                self._row(
                    f"thread:{tid}:{resource}",
                    resource + (" · outdated" if thread["outdated"] else ""),
                    thread["quote"],
                    partial(self._thread, key, resource, tid),
                )
        point = item["point"]
        can_comment = item["status"] == "open" and self._can("comment")
        passages = []
        for change in self._changes(key, offset, self._review):
            resource = change["resource_id"]
            preview = change["after"]
            if (can_comment and change["representation_id"] == "native" and preview
                    and preview["state"] == "text" and not preview["truncated"]):
                text = preview["text"]
                self._row(
                    "comment:" + resource,
                    "Comment on " + resource,
                    text,
                    partial(self._compose, key, resource, text),
                )
                if text:
                    passages.append(_Passage(key, point, resource, preview["revision"], text))
        if item["status"] == "open":
            actor = self.client.actor
            if (
                actor in self.state["reviewers"]
                and actor not in item["votes"] + item["authors"]
                and self._can("review")
            ):
                self._row(
                    "request",
                    "Request changes",
                    "Close this round.",
                    action=partial(self.client.review, point, approve=False),
                )
                check = self.state["checks"].get(key)
                if check and check["passed"] and not check["invalidated"]:
                    self._row(
                        "approve",
                        "Approve",
                        "Record one independent Delta vote.",
                        action=partial(
                            self.client.review, point, approve=True, check=check["point"]
                        ),
                    )
        if key in self.state["receipts"]:
            receipt = self.state["receipts"][key]
            self._row("receipt", "Verified local Pack", f"{receipt['output']}\n{receipt['point']}")
        elif item["status"] == "accepted" and self._can("integrate"):
            self._row(
                "integrate",
                "Create new local Pack",
                "Verify approval and record integration.",
                action=partial(self.client.integrate, point),
            )
        self._row('readiness', 'Review status', 'Inspect votes, checks and open discussions',
                  partial(self._readiness, key))
        for passage in passages:
            self._row("lines:" + passage.resource, "Comment on lines · " + passage.resource,
                      f"Choose the first and last line.\nRevision: {passage.revision}",
                      partial(self._lines, passage))
        return item["value"]["title"], None

    def _available(self, passage):
        item = self._item(passage.proposal)
        if item["status"] == "open" and item["point"] == passage.point and self._can("comment"):
            return True
        self._row("unavailable", "Selection unavailable", "Return to the review and check access and revision.")
        return False

    def _lines(self, passage, first=None, offset=0):
        if not self._available(passage):
            return "Discussion unavailable", None
        lines = passage.text.splitlines(keepends=True)
        starts = list(accumulate(map(len, lines), initial=0))
        render = partial(self._lines, passage, first)
        for index in self._paginate(range((first or 0) + offset, len(lines)), offset, render):
            line = lines[index].splitlines()[0]
            if first is None:
                target = partial(self._lines, passage, index)
                verb = "Start at"
            else:
                end = starts[index] + len(line) if line else starts[index + 1]
                target = partial(self._preview, passage, first + 1, index + 1, starts[first], end)
                verb = "End at"
            self._row(f"line:{index + 1}", f"{verb} line {index + 1} · {line or '(blank)'}",
                      line or "(blank)", target)
        title = "Choose first line" if first is None else f"From line {first + 1} · choose last line"
        return f"{title} · {passage.resource}", None

    def _preview(self, passage, first, last, start, end):
        if not self._available(passage):
            return "Discussion unavailable", None
        label = f"Line {first}" if first == last else f"Lines {first}–{last}"
        self._row("anchor", f"{label} · {passage.resource}",
                  f"Revision: {passage.revision}\nCharacters [{start}, {end})\n\n{passage.text[start:end]}")
        self._input = ("Comment on selection", partial(self._post, passage.point, passage.proposal,
                                                       passage.resource, start, end))
        return "Review selection · " + label, None

    def _compose(self, key, resource, text):
        item = self._item(key)
        self._row("anchor", resource, text)
        if item["status"] == "open" and self._can("comment"):
            self._input = (
                "Comment on this revision",
                partial(self._post, item["point"], key, resource, 0, len(text)),
            )
        return "Discussion · " + item["status"], None

    def _post(self, point, key, resource, start, end, body):
        thread = self.client.comment(point, resource, start, end, body)
        self._page = partial(self._thread, key, resource, thread["id"])

    def _thread(self, key, resource, tid):
        item = self._item(key)
        thread = next(
            t
            for t in self.state["threads"]
            if (t["proposal"], t["key"], t["id"]) == (key, resource, tid)
        )
        self._row("anchor", resource, f"{thread['quote']}\n{thread['revision']}")
        for index, msg in enumerate(thread["messages"]):
            self._row(f"message:{index}", msg["author"], msg["body"])
        if item["status"] == "open" and self._can("comment"):
            args = (item["point"], resource, tid)
            if not thread["resolved"]:
                self._input = ("Reply", partial(self.client.reply, *args))
            verb = "reopen" if thread["resolved"] else "resolve"
            self._row(
                verb,
                verb.title(),
                thread["quote"],
                action=partial(self.client.resolve, *args, not thread["resolved"]),
            )
        return "Discussion · " + item["status"], None
