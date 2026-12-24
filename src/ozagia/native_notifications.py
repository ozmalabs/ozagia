"""Local project inbox with optional private settings outside the project."""

from collections import deque
from pathlib import Path

from ozagia import native_projects_comments as comments
from ozagia import native_projects_iterations as iterations
from ozagia import native_projects_taxonomy as taxonomy
from ozagia.core.outcomes import OutcomeStore
from ozagia.native_notifications_preferences import CATEGORIES, LIMIT, Preferences
from ozagia.project_work_owner import _project

_CHANGES = {
    "project_work.person_assigned": ("person_ref", "Assignment changed"),
    "project_work.priority_set": ("priority", "Priority changed"),
    "project_work.blocker_recorded": ("reason", "Blocker recorded"),
    "project_work.blocker_cleared": ("resolution", "Blocker resolved"),
    "project_work.due_date_set": ("due_date", "Due date changed"),
    "project_work.milestone_set": ("milestone", "Milestone changed"),
    "project_work.evidence_attached": ("evidence_ref", "Evidence reference attached (unverified)"),
    "project_work.artifact_approved": ("artifact_digest", "Artifact approval recorded"),
}
_GATES = {"gate.created": "Gate created", "decision.recorded": "Gate decision recorded"}
_CATEGORY = {
    comments.KIND: "comments",
    "project_work.person_assigned": "assignments",
    "project_work.blocker_recorded": "blockers",
    "project_work.blocker_cleared": "blockers",
    "project_work.evidence_attached": "evidence",
    "project_work.artifact_approved": "evidence",
}


def _change(work, kind, data):
    if kind == comments.KIND:
        return "Comment added" if comments.read_comment(work, data) else None
    if not isinstance(kind, str) or kind not in _CHANGES:
        return None
    field, label = _CHANGES[kind]
    if (
        data.get("revision_hash") == work.revision_hash
        and data.get("project_id", work.project_ref) == work.project_ref
        and data.get("project_link_id", work.project_link_id) == work.project_link_id
        and isinstance(data.get(field), str)
        and data[field].strip()
    ):
        return label
    return None


def _notices(state, project):
    links = {
        key: link
        for key, link in state.project_links.items()
        if link.payload["project_id"] == project
    }
    # Gates belong to an intent, with no task binding. Unlinking a second
    # project must never make that project's historical gates visible here.
    shared = {
        r.intent_id
        for r in state.records
        if r.event == "project.linked" and r.payload["project_id"] != project
    }
    first_link = {}
    for link in links.values():
        first_link.setdefault(link.intent_id, link.seq)
    tasks = {}
    hierarchy = taxonomy.project(state, {key for key, work in state.work.items()
                                        if work.project_link_id in links and work.project_ref == project})
    for record in state.records:
        intent, payload = record.intent_id, record.payload
        if intent not in first_link or record.seq <= first_link[intent]:
            continue
        revision = state.intent(intent).revision_hash
        if record.event in _GATES:
            if intent not in shared and payload.get("revision_hash") == revision:
                yield "gates", record, _GATES[record.event], f"Project link #{first_link[intent]}"
            continue
        if record.event == "work.added":
            work = state.work[payload["work_id"]]
            link = links.get(work.project_link_id)
            if (
                link
                and link.intent_id == intent
                and work.project_ref == project
                and work.revision_hash == revision
            ):
                tasks[work.work_id] = record.seq
            continue
        if record.event not in ("work.transitioned", "event.appended"):
            continue
        data = payload if record.event == "work.transitioned" else payload.get("data")
        work_id = data.get("work_id") if isinstance(data, dict) else None
        if not isinstance(work_id, str) or work_id not in tasks:
            continue
        work = state.work[work_id]
        if work.intent_id != intent:
            continue
        change = hierarchy.get(work_id, {}).get('taxonomy_history', {}).get(record.seq)
        if change:
            yield "planning", record, f'{change[0].capitalize()} changed', f'Task created at #{tasks[work_id]}'
            continue
        planning = iterations.change(record, work)
        label = f'{planning[0].capitalize()} changed' if planning else (
            "Task state changed"
            if record.event == "work.transitioned"
            else _change(work, payload.get("kind"), data)
        )
        if label:
            category = ("state" if record.event == "work.transitioned"
                        else _CATEGORY.get(payload.get("kind"), "planning"))
            yield category, record, label, f"Task created at #{tasks[work_id]}"


def _row(key, label, detail):
    return {"id": key, "label": label, "detail": detail}


class _Inbox:
    def __init__(self, root, project, preferences):
        self.root, self.project = Path(root).resolve(), project
        self.registration = _project(self.root, project)
        self.cursor, self.head = 0, None
        self.preferences = None
        self.muted, self.read = set(), set()
        if preferences is not None:
            self.preferences = Preferences(preferences, self.root, self.registration)
            self.muted, self.read = self.preferences.load()
        self.subscriptions = False
        self.unread_only = False
        self.selected = None

    def _save(self, muted, read):
        if self.preferences:
            self.preferences.write(muted, read)
        self.muted, self.read = muted, read

    def _subscriptions(self):
        rows = [_row("back", "Return to inbox", "Show subscribed categories")]
        for key, label in CATEGORIES.items():
            action = "Subscribe" if key in self.muted else "Mute"
            rows.append(_row("category:" + key, f"{action} · {label}",
                             "Muted" if key in self.muted else "Subscribed"))
        scope = "Saved locally" if self.preferences else "This session only"
        return {"title": f"Notification subscriptions · {scope}", "rows": rows, "show_details": True}

    def _snapshot(self):
        if _project(self.root, self.project) != self.registration:
            raise ValueError("Registration changed")
        store = OutcomeStore(self.registration.root, state_dir=self.registration.state_dir)
        # Use a single validated scan for both the replay and torn-tail status.
        scan, state = store._read_state()
        if (
            scan.torn_bytes
            or state.cursor < self.cursor
            or (self.cursor and state.records[self.cursor - 1].record_hash != self.head)
            or _project(self.root, self.project) != self.registration
        ):
            raise ValueError("Incomplete or replaced source")
        self.cursor = state.cursor
        self.head = state.records[-1].record_hash if self.cursor else None
        return state

    def view(self) -> dict:
        self.task = None
        refresh = _row("refresh", "Refresh", "Read the local project journal")
        try:
            state = self._snapshot()
        except (OSError, ValueError, RuntimeError):
            self.selected = None
            return {
                "title": "Notifications unavailable · Check registration and journal",
                "rows": [refresh],
            }

        if self.subscriptions:
            return self._subscriptions()
        latest = deque(maxlen=LIMIT + 1)
        # Muting a category must not erase its receipts or crowd out other notices.
        recent = {key: deque(maxlen=LIMIT) for key in CATEGORIES}
        for category, record, label, subject in _notices(state, self.project):
            recent[category].append(record.record_hash)
            if category not in self.muted:
                latest.append((record, label, subject))
        partial = len(latest) > LIMIT
        if partial:
            latest.popleft()
        self.read.intersection_update(key for group in recent.values() for key in group)
        count = sum(r.record_hash not in self.read for r, _, _ in latest)
        title = f"Notifications · {count} unread"
        if partial:
            title += f" in latest {LIMIT}"
        toggle = "Show all" if self.unread_only else "Show unread only"
        duration = "Read status saved locally" if self.preferences else "Read status lasts for this session"
        rows = [refresh, _row("filter", toggle, duration),
                _row("subscriptions", "Subscriptions", f"{len(CATEGORIES) - len(self.muted)} of {len(CATEGORIES)} categories")]
        for record, label, subject in reversed(latest):
            key = record.record_hash
            unread = key not in self.read
            detail = f"{subject} · Journal #{record.seq}"
            if key == self.selected:
                if record.event not in _GATES:
                    payload = record.payload if record.event == 'work.transitioned' else record.payload['data']
                    self.task = payload['work_id']
                actions = [_row("back", "Return to inbox", detail)]
                if unread:
                    scope = "Saved locally" if self.preferences else "This session only"
                    actions.insert(0, _row("read:" + key, "Mark read", scope))
                return {"title": f"{label} · {detail}", "rows": actions}
            if unread or not self.unread_only:
                status = "Unread" if unread else "Read"
                rows.append(_row("notice:" + key, f"{status} · {label}", detail))
        if self.selected:
            self.selected = None
            title += " · Selection expired"
        if len(rows) == 3:
            title += " · No matching notifications"
        return {"title": title, "rows": rows, "show_details": True}

    def open(self, row_id) -> dict:
        current = self.view()
        if row_id not in {row["id"] for row in current["rows"]}:
            return current
        if row_id == "filter":
            self.unread_only = not self.unread_only
        elif row_id == "subscriptions":
            self.subscriptions = True
        elif row_id.startswith("category:"):
            self._save(self.muted ^ {row_id.removeprefix("category:")}, self.read)
        elif row_id.startswith("notice:"):
            self.selected = row_id.removeprefix("notice:")
        elif row_id.startswith("read:"):
            self._save(self.muted, self.read | {self.selected})
            self.selected = None
        elif row_id == "back":
            self.selected = None
            self.subscriptions = False
        else:
            return current
        return self.view()

    def back(self) -> dict | None:
        if self.selected is None and not self.subscriptions:
            return None
        self.subscriptions = False
        self.selected = None
        return self.view()


def controller(root: Path, project_id: str, *, preferences: Path | None = None):
    """Bind one inbox session to an active registration at the trusted owner root."""
    return _Inbox(root, project_id, preferences)
