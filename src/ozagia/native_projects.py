"""Read-only local planning and a disposable, interactive human-work demo."""

import contextlib
import hashlib
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from ozagia import native_projects_comments as comments
from ozagia import native_projects_iterations as iterations
from ozagia import native_projects_taxonomy as taxonomy
from ozagia.native_projects_bulk import BulkPriority
from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_backlog import project_backlog
from ozagia.core.project_registry import active_registrations, add_project
from ozagia.human_acceptance import HumanAcceptance
from ozagia.native_demo_ledger import keep_ledger_open
from ozagia.native_projects_views import GROUPS, SavedViews, Settings
from ozagia.project_backlog import _safe
from ozagia.project_work_owner import approve_project_work_change, preview_project_work_change


from . import native_journeys as journeys


def project_view(root: Path, project_id: str) -> dict:
    """Inspect one active registration at the trusted local registry root."""
    return planning_view(root, project_id, group_by="state")


def planning_view(
    root: Path,
    project_id: str,
    *,
    group_by: str,
    query: str | None = None,
    blocked: bool | None = None,
) -> dict:
    """Regroup or narrow the backlog without persisting presentation state."""
    board, _, _ = _snapshot(root, project_id, group_by, query, blocked)
    return board


def _snapshot(root, project_id, group_by, query, blocked):
    matches = [r for r in active_registrations(root) if r.project_id == project_id]
    if len(matches) != 1:
        raise ValueError("Project is not actively registered")
    registration = matches[0]
    data = project_backlog(
        matches, project_id=project_id, group_by='state' if group_by == 'iteration' else group_by,
        query=query, blocked=blocked
    )["projects"][0]
    if data.get("error") or data.get("stale_snapshot"):
        raise ValueError("Project unavailable or changed; refresh")
    state = OutcomeStore(registration.root, state_dir=registration.state_dir).materialize()
    if state.cursor != data["source"]["cursor"] or data["source"]["torn_bytes"]:
        raise ValueError("Incomplete or changed project journal; refresh")

    # A linked intent can span multiple projects. Scope individual items and
    # dependency references before deriving labels or showing any group.
    links = {
        key for key, link in state.project_links.items() if link.payload["project_id"] == project_id
    }
    visible = {
        key
        for key, item in state.work.items()
        if item.project_ref == project_id
        and item.project_link_id in links
        and item.revision_hash == state.intent(item.intent_id).revision_hash
    }
    rows = []
    cards = {}
    plans = iterations.project(state, visible)
    trees = taxonomy.project(state, visible)
    for group, items in data["groups"].items():
        for item in items:
            work_id = item["work_id"]
            if work_id not in visible:
                continue
            cards[work_id] = item
            item.update(plans[work_id])
            item.update(trees[work_id])
            if group_by == 'iteration':
                group = iterations.group(item)
            fields = [
                f"{item['kind']} {work_id}",
                f"goal: {item['intent_id']}",
                f"revision: {item['revision_hash']}",
                f"state: {item['state']}",
                iterations.group(item),
                iterations.points(item['estimate']),
            ]
            for key in ("assignee", "priority", "blocker", "resolution", "due_date", "milestone"):
                if item[key]:
                    fields.append(f"{key}: {item[key]}")
            for key in ('labels', 'parent', 'children'):
                if item[key]:
                    value = item[key] if key == 'parent' else ', '.join(item[key])
                    fields.append(f'{key}: {value}')
            for dependency in item["depends_on"]:
                relation = "waiting for" if dependency in item["blocked_by"] else "depends on"
                fields.append(
                    f"{relation}: {dependency if dependency in visible else 'unavailable'}"
                )
            if item["evidence_refs"]:
                fields.append(f"evidence references: {len(item['evidence_refs'])} (unverified)")
            rows.append(
                {
                    "id": work_id,
                    "group": _safe(group or "unassigned"),
                    "label": _safe(f"[{group or 'unassigned'}] {item['title']}"),
                    "detail": _safe(" · ".join(fields)),
                }
            )
    if group_by == 'iteration':
        rows.sort(key=lambda r: (r['group'], r['id']))
    title = f"{registration.name} ({project_id}) · Work by {group_by}"
    if data["work_omitted"] or any(
        data["omitted"].get(k) for k in ("intents", "scan_truncated", "gap")
    ):
        title += " · Partial snapshot"
    return {"title": _safe(title), "rows": rows}, cards, state


def demo_view() -> dict:
    """Build and discard an isolated registry, memberships and canonical journal."""
    with contextlib.ExitStack() as stack:
        return project_view(_seed(stack), "launch")


_EDITOR = ("https://example.invalid", "editor")
_REVIEWER = (_EDITOR[0], "reviewer")
_APPROVER = (_EDITOR[0], "auditor")
_INPUTS = {
    "comment:custom": ("Task comment", "add_comment", None),
    "due:custom": ("Due date (YYYY-MM-DD)", "set_due_date", "due_date"),
    "milestone:custom": ("Milestone", "set_milestone", "milestone"),
    "block:custom": ("Blocker reason", "record_blocker", "blocker"),
    "clear:custom": ("Resolution reason", "clear_blocker", "resolution"),
    'iteration:custom': ('Iteration name (1–64 characters)', 'set_iteration', 'iteration'),
    'estimate:custom': ('Estimate in whole points (0–999)', 'set_estimate', 'estimate'),
    'labels:custom': ('Labels (comma-separated)', 'set_labels', 'labels'),
    'parent:custom': ('Parent task ID', 'set_parent', 'parent'),
}
_STEPS = {
    "start": ("Start assigned task", _EDITOR),
    "verify": ("Verify deliverable against pinned SHA-256", _EDITOR),
    "review": ("Review verified deliverable", _APPROVER),
    "complete": ("Accept delivery and mark Done", _APPROVER),
}


def _seed(stack):
    directory = stack.enter_context(TemporaryDirectory(prefix="ozagia-planning-"))
    owner = Path(directory)
    (owner / '.ozagia').mkdir(mode=0o700)
    project = owner / "project"
    project.mkdir()
    add_project(owner, "launch", "Launch handbook", project)
    access.grant(owner, *_EDITOR, "launch", "contributor", actor="local-operator")
    access.grant(owner, *_REVIEWER, "launch", "viewer", actor="local-operator")
    store = OutcomeStore(project)
    store.submit_intent("Publish the handbook", intent_id="publish")
    with keep_ledger_open(store.directory):
        _seed_work(owner, store)
    return owner


def _seed_work(owner, store):
    editor, reviewer = _EDITOR, _REVIEWER
    store.link_project("publish", "launch")
    link = next(iter(store.materialize().project_links))
    for work_id, title, dependencies in (
        ("review", "Review installation instructions", []),
        ("release", "Publish approved instructions", ["review"]),
    ):
        store.add_work(
            "publish",
            title,
            work_id=work_id,
            project_ref="launch",
            project_link_id=link,
            depends_on=dependencies,
        )
    for operation, value in (
        ("assign_person", "oidc:reviewer@https://example.invalid"),
        ("set_priority", "high"),
        ("record_blocker", "Awaiting accessibility review"),
        ("attach_evidence", "checklist-1"),
    ):
        preview = preview_project_work_change(
            owner,
            project_id="launch",
            principal=editor,
            intent_id="publish",
            work_id="review",
            operation=operation,
            value=value,
            assignee=reviewer if operation == "assign_person" else None,
        )
        approve_project_work_change(
            owner,
            project_id="launch",
            principal=editor,
            preview=preview,
            approval_token=preview["approval_token"],
            idempotency_key=operation,
        )


def _row(key, label, detail, **extra):
    label = _safe(label)
    # Qt doubles mnemonic ampersands; retain the full reviewed value in details.
    if len(label.replace('&', '&&')) > 1024:
        detail = f'{label}\n{detail}'
        label = label[:500] + '…'
    return {"id": key, "label": label, "detail": _safe(detail), **extra}


def _when(record):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(record.timestamp / 1000, timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')


def _history(state, card, *, show_comments=False):
    # Use the same cursor as the card. Never render arbitrary event payloads.
    fields = {
        "project_work.person_assigned": "person_ref",
        "project_work.priority_set": "priority",
        "project_work.blocker_recorded": "reason",
        "project_work.blocker_cleared": "resolution",
        "project_work.due_date_set": "due_date",
        "project_work.milestone_set": "milestone",
        "project_work.evidence_attached": None,
        "project_work.artifact_approved": "artifact_digest",
    }
    rows = []
    dates = {}
    previous_date = 'Unscheduled'
    for record in state.records:
        if record.intent_id == card['intent_id'] and record.payload.get('kind') == 'project_work.due_date_set':
            event = record.payload['data']
            if event.get('work_id') == card['work_id'] and event.get('revision_hash') == card['revision_hash']:
                dates[record.seq] = previous_date
                previous_date = event['due_date']
    for record in reversed(state.records):
        if record.intent_id != card["intent_id"]:
            continue
        if record.event == "work.transitioned" and record.payload["work_id"] == card["work_id"]:
            rows.append(
                _row(
                    record.record_id, f"#{record.seq} · {record.payload['to_state']}", f'{record.actor} · {_when(record)}'
                )
            )
            continue
        if (
            record.event == "evidence.recorded"
            and record.payload.get("source") == "human_task_artifact"
            and record.payload.get("coverage") == card["work_id"]
            and record.payload.get("revision_hash") == card["revision_hash"]
        ):
            rows.append(
                _row(
                    record.record_id,
                    f"#{record.seq} · artifact evidence",
                    f"{record.actor} · {_when(record)} · {record.payload.get('artifact_digest')}",
                )
            )
            continue
        if record.event != "event.appended":
            continue
        kind = record.payload.get("kind")
        data = record.payload.get("data", {})
        if kind in taxonomy.KINDS:
            update = card['taxonomy_history'].get(record.seq)
            if update:
                field, change = update
                rows.append(_row(record.record_id, f'#{record.seq} · {field.capitalize()}',
                                 f'{record.actor} · {_when(record)} · {change}'))
            continue
        if kind in iterations.KINDS:
            update = iterations.change(record, state.work[card['work_id']])
            if update:
                field, value = update
                if field == 'estimate':
                    value = iterations.points(value)
                rows.append(_row(record.record_id, f'#{record.seq} · {field.capitalize()}',
                                 f"{record.actor} · {_when(record)} · {value or 'No iteration'}"))
            continue
        if kind == comments.KIND:
            if show_comments:
                text = comments.read_comment(state.work[card["work_id"]], data)
                if text is not None:
                    rows.append(_row(record.record_id, f"#{record.seq} · Comment",
                                     f"{record.actor} · {_when(record)} · {text}"))
            continue
        if (
            kind not in fields
            or data.get("work_id") != card["work_id"]
            or data.get("revision_hash") != card["revision_hash"]
        ):
            continue
        field = fields[kind]
        value = data[field] if field else "unverified reference"
        if record.seq in dates:
            value = f'{dates[record.seq]} → {value}'
        rows.append(
            _row(
                record.record_id,
                f"#{record.seq} · {kind.split('.')[-1]}",
                f"{record.actor} · {_when(record)} · {value}",
            )
        )
    return rows or [_row("empty", "No human changes", "Current revision only")]


def _changes(card):
    for principal in (_EDITOR, _REVIEWER):
        identity = f"oidc:{principal[1]}@{principal[0]}"
        if identity != card["assignee"]:
            yield (
                f"assign:{principal[1]}",
                f"Assign to {principal[1]}",
                "assign_person",
                identity,
                principal,
            )
    for priority in ("urgent", "high", "normal", "low"):
        if priority != card["priority"]:
            yield (
                f"priority:{priority}",
                f"Set priority: {priority}",
                "set_priority",
                priority,
                None,
            )
    reason = "Awaiting editorial approval"
    if card["blocker"] != reason:
        yield "block", "Record blocker", "record_blocker", reason, None
    if card["blocker"]:
        yield (
            "clear_blocker",
            "Resolve recorded blocker",
            "clear_blocker",
            "Editorial team removed the review requirement",
            None,
        )
    for due in ("2027-01-08", "2027-01-15", "2027-02-01"):
        if due != card["due_date"]:
            yield f"due:{due}", f"Set due date: {due}", "set_due_date", due, None
    for milestone in ("Draft", "Launch"):
        if milestone != card["milestone"]:
            yield (
                f"milestone:{milestone}",
                f"Set milestone: {milestone}",
                "set_milestone",
                milestone,
                None,
            )
    ref = f"checklist-{len(card['evidence_refs']) + 1}"
    yield "evidence", "Attach evidence reference (unverified)", "attach_evidence", ref, None


def _completion_drill(owner, card):
    """Exercise only preview refusals in the disposable registry. Never approve."""
    checks = [
        (
            "review_work",
            "Independent review",
            "Reviewer approval",
            "Assignment does not record a review.",
        ),
        (
            "complete_work",
            "Human acceptance",
            "Accept delivery",
            "The task remains in its current state.",
        ),
    ]
    rows = []
    for operation, label, value, detail in checks:
        try:
            preview_project_work_change(
                owner,
                project_id="launch",
                principal=_EDITOR,
                intent_id=card["intent_id"],
                work_id=card["work_id"],
                operation=operation,
                value=value,
            )
        except ValueError as exc:
            # Stale scope or invalid inputs must never be mistaken for a policy decision.
            if str(exc) != "unsupported human project work operation":
                raise
            rows.append(
                _row(operation, f"{label} · unsupported", f"Owner refused {operation}. {detail}")
            )
        else:
            rows.append(
                _row(
                    operation,
                    f"{label} · not approved",
                    "Preview available; acceptance policy needs review.",
                )
            )
    return rows


class _Board:
    def __init__(self, root, project_id, group_by, query, blocked):
        self._root, self._project = root, project_id
        self._settings = Settings(group_by, query, blocked)
        self._views = None
        self._created = None
        self._selected = self._focus = self._preview = None
        self._page = "board"
        self._origin = "board"
        self._demo = False
        self._bulk = None
        self._journey = self._node = None
        self._acceptance = None

    def _read(self):
        settings = self._settings
        return _snapshot(self._root, self._project, settings.group, settings.query, settings.blocked)

    def _view_menu(self):
        if not self._demo or self._views.project != self._project:
            raise ValueError('Saved views unavailable for this project')
        return self._views

    def view(self) -> dict:
        if self._page == 'bulk' and self._demo:
            return self._bulk.view(_row)
        board, cards, state = self._read()
        mode = "Disposable demo" if self._demo else "Read only"
        if self._page == 'views':
            menu = self._view_menu().page(self._settings)
            if not self._views.pending:
                menu['rows'].append(_row('bulk', 'Set priority for multiple tasks…',
                                         'Select 2–5 visible unfinished tasks'))
            return menu
        if self._page == "board":
            rows = board["rows"]
            for row in rows:
                card = cards[row["id"]]
                row["label"] = _safe(card["title"])
                row["detail"] = row["detail"].replace(
                    "revision: " + card["revision_hash"] + " · ", ""
                )
                if self._demo:
                    row["detail"] = row["detail"].replace("@https://example.invalid", "")
            rows.append(
                _row(
                    "/group",
                    "Group by… / Timeline",
                    f"Current grouping: {self._settings.group}",
                    group="View",
                )
            )
            if self._demo:
                rows.append(_row('/create', 'New task', 'Enter a title for a task in the publish goal', group='View'))
                rows.append(_row('/views', 'Saved views and filters', self._settings.describe(), group='View'))
                if self._settings.query or self._settings.blocked is not None:
                    board['title'] += ' · Filtered'
                if self._created and self._created not in cards:
                    board['title'] += ' · Task created outside this view. Clear filters to see it.'
            return {
                **board,
                "title": board["title"],
                "layout": "board",
                # The workspace may append more tools after this snapshot.
                "filter_ids": list(cards),
                "searchable": True,
                "show_details": True,
                **({"focus": self._focus} if self._focus in cards else {}),
            }
        if self._page == "group":
            return {
                "title": "Group by",
                "show_details": True,
                "focus": self._settings.group,
                "rows": [
                    _row(key, key.capitalize(), "Keep filters and work IDs")
                    for key in GROUPS if key != 'iteration'
                ]
                + [_row("timeline", "Timeline", "Due dates in order, then unscheduled tasks"),
                   _row('summary', 'Milestone summary', 'Progress across the visible work items'),
                   _row('iteration', 'Iteration', 'Group visible tasks by iteration'),
                   _row('iterations', 'Iteration totals', 'Completed tasks, points and unestimated work')],
            }
        if self._page == 'iterations':
            groups = {}
            for item in cards.values():
                groups.setdefault(iterations.group(item), []).append(item)
            rows = [_row('total', 'All visible tasks', iterations.totals(cards.values()))]
            rows.extend(_row(f'iteration-{i}', name, iterations.totals(groups[name]))
                        for i, name in enumerate(sorted(groups)))
            return dict(title='Iteration totals · Visible work only · ' + board['title'],
                        rows=rows, show_details=True)
        if self._page == 'summary':
            groups = {}
            for item in cards.values():
                groups.setdefault(item['milestone'], []).append(item)
            rows = []
            for i, (name, items) in enumerate(groups.items()):
                done = sum(item['state'] == 'completed' for item in items)
                blocked = sum(item['blocked'] for item in items)
                rows.append(_row(f'group-{i}', name or 'No milestone',
                                 f'{done}/{len(items)} completed · {blocked} blocked · Visible work only'))
            return dict(title='Milestone summary · ' + board['title'], rows=rows, show_details=True)
        if self._page == 'create':
            return dict(title='New task · launch / publish', rows=[_row('cancel', 'Cancel', 'Discard draft')],
                        input=dict(label='Task title', value=''), show_details=True)
        if self._page == 'create-review':
            return dict(title='Review new task', show_details=True, rows=[
                _row('cancel', 'Cancel', 'Discard proposed work'),
                _row('confirm', 'Create task', f'{self._new_title} · launch / publish · Queued · no dispatch')])
        if self._page == "timeline":
            rows = board["rows"]
            for row in rows:
                item = cards[row["id"]]
                due = item["due_date"] or "Unscheduled"
                milestone = item["milestone"] or "No milestone"
                row["label"] = _safe(f"{due} · {milestone} · {item['title']}")
                row["group"] = due
            rows.sort(key=lambda r: (r["group"], r["id"]))
            return {
                "title": f"{mode} · Timeline · {board['title']}",
                "rows": rows,
                "show_details": True,
                **({"focus": self._focus} if self._focus in cards else {}),
            }
        if self._selected not in cards:
            raise ValueError("Work is no longer visible; return to the board")
        card = cards[self._selected]
        if self._page == 'journey':
            graph = journeys.requirements(state, self._selected)[self._journey[0]]
            if graph.revision != self._journey[1]:
                raise ValueError('Journey revision changed')
            return journeys.page(graph, self._node, _row)
        row = next(r for r in board["rows"] if r["id"] == self._selected)
        title = f"{mode} · {row['label']} · {self._selected}"
        if self._page == "history":
            show_comments = self._demo and access.grants_for(self._root, *_EDITOR).allows(
                self._project, "viewer"
            )
            rows = _history(state, card, show_comments=show_comments)
            created = next((r for r in state.records if r.event == 'work.added' and
                            r.intent_id == card['intent_id'] and r.payload['work_id'] == self._selected), None)
            if created:
                title += f' · Created by {created.actor} · {_when(created)}'
        elif self._page == "input" and self._demo:
            label, _, field = _INPUTS[self._input_key]
            initial = ', '.join(card[field]) if field == 'labels' else card.get(field)
            return {
                "title": title,
                "rows": [_row("cancel", "Cancel", "Discard input")],
                "input": {"label": label, "value": str(initial)[:1024] if initial is not None else ''},
            }
        elif self._page == "followup":
            rows = [
                _row("cancel", "Cancel", "Discard this proposal"),
                _row(
                    "create",
                    f"Create task: Check delivery after {self._selected}",
                    f"Editor · launch/publish · depends on {self._selected} · revision {self._preview}",
                ),
            ]
        elif self._page == "preview":
            p = self._preview
            target = ""
            if state.cursor != p["journal_cursor"]:
                target = "Stale proposal · "
            elif p["operation"] == "clear_blocker":
                target = f"Resolve: {card['blocker']} · "
            elif p.get("artifact_digest"):
                target = f"SHA-256 {p['artifact_digest']} · "
            action = f"Approve {p['operation']}: {p['value']}"
            if p['operation'] in taxonomy.FIELDS:
                field = taxonomy.FIELDS[p['operation']]
                action = f"Approve {field}: {taxonomy.display(field, p['data'][field])}"
                target += f'Current: {taxonomy.display(field, card[field])} · '
            if p['operation'] in iterations.FIELDS:
                field = iterations.FIELDS[p['operation']]
                new = p['data'][field]
                action = (f'Approve estimate: {iterations.points(new)}' if field == 'estimate'
                          else f'Approve {iterations.group(p["data"])}')
                previous = iterations.points(card[field]) if field == 'estimate' else iterations.group(card)
                target += f'Current: {previous} · '
            rows = [
                _row("cancel", "Cancel", "Discard this proposal"),
                _row(
                    "approve",
                    action,
                    f"{target}{p['actor']} · {p['project_id']}/{p['intent_id']}/{p['work_id']} · "
                    f"revision {p['revision_hash']} · cursor {p['journal_cursor']}",
                ),
            ]
        elif self._page == "done":
            reasons = []
            step = None
            if card["blocked_by"]:
                reasons.append("Unfinished dependencies")
            if card["blocker"]:
                reasons.append("Recorded blocker")
            if card["evidence_refs"]:
                reasons.append("Evidence references are unverified")
            if not self._demo:
                reasons.append("Read only")
            elif self._selected not in self._acceptance.artifacts:
                reasons.append("No pinned deliverable")
            else:
                if card["assignee"] != f"oidc:{_EDITOR[1]}@{_EDITOR[0]}":
                    reasons.append("Assign to editor")
                step = self._acceptance.next_step(state, self._selected)
                reasons.append(f"Next on the card: {_STEPS[step][0]}")
            rows = [_row("return", "Done unavailable", " · ".join(reasons))]
            if card["state"] == "completed":
                rows = [_row("return", "Completed", "See history for the recorded transitions")]
            elif self._demo:
                rows.append(
                    _row(
                        "corroboration",
                        "Text references are unverified",
                        f"{len(card['evidence_refs'])} attached reference{'s' if len(card['evidence_refs']) != 1 else ''}. "
                        "Text alone cannot establish artifact provenance.",
                    )
                )
                if card["state"] == "queued":
                    rows.extend(_completion_drill(self._root, card))
                elif step == "complete" and not card["blocker"] and not card["blocked_by"]:
                    rows[0] = _row("return", "Review recorded",
                                   f"Independent review found for the pinned deliverable. Next on the card: {_STEPS[step][0]}")
        else:
            rows = [
                _row("history", "Human change history", row["detail"]),
                _row("done", "Check Done requirements", "Inspect blockers and evidence"),
            ]
            for dep in card["depends_on"]:
                if dep in cards:
                    rows.append(
                        _row(f"dependency:{dep}", f"Inspect dependency: {dep}", cards[dep]["state"])
                    )
            if self._demo:
                rows.append(_row('reopen', 'Reopen acceptance owner',
                                 'Reload private receipts and journal without changing the task'))
            if self._demo and card["state"] != "completed":
                if self._selected in self._acceptance.artifacts:
                    for step, (label, principal) in _STEPS.items():
                        if (step == "start") == (card["state"] == "queued"):
                            rows.append(
                                _row(
                                    f"human:{step}",
                                    label,
                                    f"Preview as {principal[1]} · requires editor assignment",
                                )
                            )
                for key, (label, operation, _) in _INPUTS.items():
                    if operation in iterations.FIELDS or operation in taxonomy.FIELDS:
                        continue
                    if key != "clear:custom" or card["blocker"]:
                        rows.append(_row(key, f"Custom: {label}…", "Enter text to preview"))
                rows.append(
                    _row(
                        "followup",
                        "Add dependent task",
                        f"Preview a delivery check after {self._selected}",
                    )
                )
                rows.extend(
                    _row(key, label, f"Preview · {value}")
                    for key, label, _, value, _ in _changes(card)
                )
                for field in iterations.FIELDS.values():
                    key = f'{field}:custom'
                    rows.append(_row(key, f'Custom: {_INPUTS[key][0]}…', 'Enter a value to preview'))
                    if card[field] is not None:
                        rows.append(_row(f'{field}:clear', f'Clear {field}', f'Current: {card[field]}'))
                for field in taxonomy.FIELDS.values():
                    key = f'{field}:custom'
                    rows.append(_row(key, f'Custom: {_INPUTS[key][0]}…', 'Enter a value to preview'))
                    if card[field]:
                        rows.append(_row(f'{field}:clear', f'Clear {field}', taxonomy.display(field, card[field])))
            for relation, targets in [('parent', [card['parent']]), ('child', card['children'])]:
                for task in targets:
                    if task in cards:
                        rows.append(_row(f'inspect:{task}', f'Inspect {relation}: {task}', cards[task]['title']))
            for graph in journeys.requirements(state, self._selected).values():
                rows.append(_row(f'journey:{graph.id}:{graph.revision}', 'User journey · ' + graph.title,
                                 f'{len(graph.actors)} actors · {len(graph.nodes)} states · {len(graph.edges)} transitions'))
        return {"title": title, "rows": rows, "show_details": True}

    def submit(self, value):
        if self._page == 'views' and self._view_menu().pending in ('query', 'save'):
            result = self._views.submit(value, self._settings)
            if isinstance(result, str):
                return dict(self.view(), title=result)
            self._settings, self._page = result, 'board'
            return self.view()
        if not self._demo or self._page not in ('input', 'create'):
            raise ValueError("No editable input")
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= 1024
            or not value.isprintable()
            or value != value.strip()
        ):
            raise ValueError("Enter 1–1024 printable single-line characters without outer spaces")
        _, cards, state = self._read()
        if state.cursor != self._input_cursor:
            raise ValueError("Work changed; reopen the input")
        if self._page == 'create':
            if len(value) > 200:
                return dict(self.view(), title='Task title must be at most 200 characters')
            self._new_title, self._page = value, 'create-review'
            return self.view()
        operation = _INPUTS[self._input_key][1]
        if operation in taxonomy.FIELDS:
            self._preview = taxonomy.preview(self._acceptance, state, self._selected, operation, value)
            self._page = 'preview'
            return self.view()
        if operation in iterations.FIELDS:
            self._preview = iterations.preview(self._acceptance, state, self._selected, operation, value)
            self._page = 'preview'
            return self.view()
        if self._input_key == "comment:custom":
            self._preview = comments.preview(self._acceptance, state, self._selected, value)
            self._page = "preview"
            return self.view()
        proposal = preview_project_work_change(
            self._root,
            project_id=self._project,
            principal=_EDITOR,
            intent_id=cards[self._selected]["intent_id"],
            work_id=self._selected,
            operation=_INPUTS[self._input_key][1],
            value=value,
        )
        if proposal["journal_cursor"] != state.cursor:
            raise ValueError("Work changed; preview again")
        self._preview, self._page = proposal, "preview"
        return self.view()

    def open(self, row_id) -> dict:
        if row_id not in {r["id"] for r in self.view()["rows"]}:
            raise ValueError("Unknown or unavailable planning row")
        if self._page in ("board", "timeline"):
            self._created = None
            if row_id == "/group":
                self._page = "group"
            elif row_id == '/views' and self._demo:
                self._page = 'views'
            elif row_id == '/create' and self._demo:
                self._input_cursor = self._read()[2].cursor
                self._page = 'create'
            else:
                self._origin = self._page
                self._selected = self._focus = row_id
                self._page = "card"
        elif self._page == 'bulk' and self._demo:
            if row_id in ('cancel', 'board'):
                return self.back()
            self._bulk.open(row_id)
        elif self._page == 'views' and row_id == 'bulk' and self._demo:
            self._bulk = BulkPriority(self._root, self._project, _EDITOR, self._read)
            self._page = 'bulk'
        elif self._page == 'views':
            settings = self._view_menu().open(row_id, self._settings)
            if settings is not None:
                self._settings, self._page = settings, 'board'
        elif self._page == "group":
            if row_id in ('timeline', 'summary', 'iterations'):
                self._page = row_id
            else:
                self._settings, self._page = replace(self._settings, group=row_id), 'board'
        elif self._page == 'journey':
            if row_id == 'overview':
                self._node = None
            elif row_id.startswith('node:'):
                self._node = row_id[5:]
            else:
                graph = journeys.requirements(self._read()[2], self._selected)[self._journey[0]]
                if graph.revision != self._journey[1]:
                    raise ValueError('Journey revision changed')
                self._node = graph.edges[row_id[5:]]['target']
        elif self._page == "card":
            if row_id.startswith('journey:'):
                self._journey = row_id.split(':')[1:]
                self._node, self._page = None, 'journey'
            elif row_id == 'reopen' and self._demo:
                self._acceptance = self._acceptance.reopen()
                self._page = 'done'
            elif row_id in ("history", "done"):
                self._page = row_id
            elif row_id.startswith(("dependency:", "inspect:")):
                self._selected = self._focus = row_id.split(":", 1)[1]
            elif self._demo:
                _, cards, state = self._read()
                card = cards[self._selected]
                if row_id in ('labels:clear', 'parent:clear'):
                    operation = 'set_' + row_id.split(':')[0]
                    self._preview = taxonomy.preview(self._acceptance, state, self._selected, operation, None)
                    self._page = 'preview'
                    return self.view()
                if row_id in ('iteration:clear', 'estimate:clear'):
                    operation = 'set_' + row_id.split(':')[0]
                    self._preview = iterations.preview(self._acceptance, state, self._selected, operation, None)
                    self._page = 'preview'
                    return self.view()
                if row_id in _INPUTS:
                    self._input_key, self._input_cursor = row_id, state.cursor
                    self._page = "input"
                    return self.view()
                if row_id.startswith("human:"):
                    step = row_id.split(":", 1)[1]
                    proposal = self._acceptance.preview(_STEPS[step][1], self._selected, step)
                    if proposal["journal_cursor"] != state.cursor:
                        raise ValueError("Work changed; preview again")
                    self._preview, self._page = proposal, "preview"
                    return self.view()
                if row_id == "followup":
                    self._page, self._preview = "followup", card["revision_hash"]
                    return self.view()
                for key, _, operation, value, principal in _changes(card):
                    if key == row_id:
                        proposal = preview_project_work_change(
                            self._root,
                            project_id=self._project,
                            principal=_EDITOR,
                            intent_id=card["intent_id"],
                            work_id=self._selected,
                            operation=operation,
                            value=value,
                            assignee=principal,
                        )
                        if proposal["journal_cursor"] != state.cursor:
                            raise ValueError("Work changed; preview again")
                        self._preview, self._page = proposal, "preview"
                        break
        elif self._page == 'create-review' and row_id == 'confirm' and self._demo:
            store = OutcomeStore(self._root / 'project')
            state = store.materialize()
            link, = [r for r in state.project_links_for('publish') if r.payload['project_id'] == 'launch']

            def guard(current):
                if current.cursor != self._input_cursor:
                    raise ValueError('Work changed since task preview')
                if not access.grants_for(self._root, *_EDITOR).allows('launch', 'contributor'):
                    raise PermissionError('Contributor access required')

            result = store.add_work('publish', self._new_title, project_ref='launch',
                                    project_link_id=link.payload['link_id'], precondition=guard,
                                    revision_hash=state.intent('publish').revision_hash,
                                    actor=f'oidc:{_EDITOR[1]}@{_EDITOR[0]}')
            self._focus, self._page = result['work_id'], 'board'
            self._created = self._focus
        elif self._page == "followup" and row_id == "create" and self._demo:
            revision = self._preview
            self._preview, self._page = None, "card"
            if not access.grants_for(self._root, *_EDITOR).allows("launch", "contributor"):
                raise PermissionError("Editor requires contributor access")
            store = OutcomeStore(self._root / "project")
            source = store.materialize().work[self._selected]
            result = store.add_work(
                "publish",
                f"Check delivery after {self._selected}",
                project_ref="launch",
                project_link_id=source.project_link_id,
                depends_on=[self._selected],
                revision_hash=revision,
                actor=f"oidc:{_EDITOR[1]}@{_EDITOR[0]}",
            )
            self._focus, self._page = result["work_id"], "board"
            self._created = self._focus
        elif self._page == "preview" and row_id == "approve" and self._demo:
            proposal = self._preview
            self._preview, self._page = None, "card"
            token = proposal["approval_token"]
            if proposal['operation'] in taxonomy.FIELDS:
                taxonomy.approve(self._acceptance, self._selected, proposal)
                return self.view()
            if proposal['operation'] in iterations.FIELDS:
                iterations.approve(self._acceptance, self._selected, proposal)
                return self.view()
            if proposal["operation"] == "add_comment":
                comments.approve(self._acceptance, self._selected, proposal)
                return self.view()
            if proposal["operation"] in _STEPS:
                self._acceptance.approve(_STEPS[proposal["operation"]][1], proposal, token)
                return self.view()
            approve_project_work_change(
                self._root,
                project_id=self._project,
                principal=_EDITOR,
                preview=proposal,
                approval_token=token,
                idempotency_key=f"demo-{token}",
            )
            if self._settings.blocked is not None and self._selected not in self._read()[1]:
                self._page = self._origin
        else:
            return self.back()
        return self.view()

    def back(self) -> dict | None:
        if self._page == "board":
            return None
        previous = self._page
        self._preview = None
        if self._page == 'journey':
            if self._node is not None:
                self._node = None
            else:
                self._page = 'card'
        elif self._page == 'bulk':
            self._bulk = None
            self._page = 'board'
        elif self._page == 'views':
            if self._view_menu().pending:
                self._views.pending = None
            else:
                self._page = 'board'
        elif self._page == "card":
            self._page = self._origin
        else:
            self._page = "board" if self._page in ("group", "timeline", 'summary', 'iterations', 'create', 'create-review') else "card"
        page = self.view()
        if self._page == 'board' and previous != 'card':
            if previous in ('create', 'create-review'):
                page['focus'] = '/create'
            elif previous in ('views', 'bulk'):
                page['focus'] = '/views'
            else:
                page['focus'] = '/group'
        return page


def local_controller(root, project_id, group_by="state", query="", blocked=None):
    if group_by == "timeline":
        board = _Board(Path(root), project_id, "due_date", query, blocked)
        board._page = "timeline"
        return board
    return _Board(Path(root), project_id, group_by, query, blocked)


def _demo_acceptance(root, *, seed=False):
    # The trusted fixture supplies the manifest even after a process restart.
    directory = OutcomeStore(root / "project").directory
    artifacts = {}
    for work_id, data in {
        "review": b"Installation review: prerequisites, install command and rollback checked.",
        "release": b"Publication checklist: reviewed installation instructions included in handbook.",
    }.items():
        path = directory / f"{work_id}.txt"
        if seed:
            path.write_bytes(data)
        artifacts[work_id] = (path, hashlib.sha256(data).hexdigest())
    return HumanAcceptance(
        root, "launch", "publish", worker=_EDITOR, reviewer=_APPROVER, artifacts=artifacts
    )


def demo_controller(stack: contextlib.ExitStack, *, preferences: Path | None = None):
    views = SavedViews('launch', preferences=preferences)
    board = _Board(_seed(stack), "launch", "state", "", None)
    access.grant(board._root, *_APPROVER, "launch", "approver", actor="local-operator")
    board._acceptance = _demo_acceptance(board._root, seed=True)
    journeys.define(board._acceptance, 'release', journeys.example())
    board._demo = True
    board._views = views
    return board
