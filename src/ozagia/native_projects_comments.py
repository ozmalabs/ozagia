"""Informational task comments for the disposable native Projects fixture."""

from ozagia.core import access, contracts, project_registry
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.project_work_owner import _authorize, _project

KIND = "project_work.comment_added"


def _valid(text):
    return (
        isinstance(text, str)
        and 1 <= len(text) <= 1024
        and text.isprintable()
        and text == text.strip()
    )


def _data(work, text):
    return {
        "schema": "ozagia.task_comment.v1",
        "project_id": work.project_ref,
        "project_link_id": work.project_link_id,
        "work_id": work.work_id,
        "revision_hash": work.revision_hash,
        "comment": text,
    }


def read_comment(work, data):
    """Only render the known shape, scoped to this visible task and revision."""
    text = data.get("comment") if isinstance(data, dict) else None
    if _valid(text) and data == _data(work, text):
        return text
    return None


def preview(owner, state, work_id, text):
    if not _valid(text):
        raise ValueError("Invalid comment")
    return task_preview(owner, state, work_id, 'add_comment', text, _data)


def task_preview(owner, state, work_id, operation, value, build_data):
    actor = _authorize(owner.owner, owner.project, owner.worker)
    work = state.work.get(work_id)
    if (
        _project(owner.owner, owner.project) != owner.registration
        or work is None
        or work.intent_id != owner.intent
        or work.project_ref != owner.project
        or work.revision_hash != owner.revision
        or state.intent(owner.intent).revision_hash != owner.revision
        or work.state == "completed"
        or not any(
            link.payload["project_id"] == owner.project
            and link.payload["link_id"] == work.project_link_id
            for link in state.project_links_for(owner.intent)
        )
    ):
        raise OutcomeStaleError("Task target changed or unavailable")
    proposal = {
        "operation": operation,
        "actor": actor,
        "intent_id": owner.intent,
        "work_id": work_id,
        "project_id": owner.project,
        "revision_hash": owner.revision,
        "value": value,
        "journal_cursor": state.cursor,
        "head": state.records[-1].record_hash,
        "registry_revision": project_registry.read_registry(owner.owner)["revision"],
        "access_revision": access.read_registry(owner.owner)["revision"],
        "data": build_data(work, value),
    }
    return {**proposal, "approval_token": contracts.content_hash(proposal)}


def approve(owner, work_id, proposal):
    append_reviewed(owner, proposal, KIND, lambda current: preview(owner, current, work_id, proposal['value']))


def append_reviewed(owner, proposal, kind, rebuild):
    def guard(current):
        if current.cursor != proposal["journal_cursor"]:
            raise OutcomeStaleError("Stale task cursor")
        if contracts.content_hash(rebuild(current)) != contracts.content_hash(proposal):
            raise PermissionError("Task approval no longer matches the preview")

    prefix = 'comment' if kind == KIND else kind.split('.')[-1]
    owner.store.append_event(
        owner.intent,
        kind,
        proposal["data"],
        actor=proposal["actor"],
        expected_revision_hash=owner.revision,
        idempotency_key=f"{prefix}-{proposal['approval_token']}",
        precondition=guard,
    )
