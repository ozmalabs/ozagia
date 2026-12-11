"""Investigation-to-goal links, recorded in the goal's outcomes journal.

A link is an ``event.appended`` record whose ``kind`` is
``investigation.linked`` or ``investigation.unlinked``, with data
``{"investigation_id": ..., "project_id": ...}``. The journal's generic event
path takes any lowercase kind, so the outcomes schema is unchanged. Current
links are not stored anywhere: they are the result of replaying these events
in journal order. A link adds its investigation, an unlink removes it, and a
later link after an unlink is a new link.

The research graph keeps the investigation's content; the journal keeps only
the association and who made it. Nothing here writes to the research file.

Concurrency. ``OutcomeStore.append_event`` takes no precondition on link state,
and link events do not change the goal's revision hash, so the revision fence
does not cover them. A link or unlink is therefore checked against a snapshot
before the append, and the reply is decided after it: the result reads the
journal again and reports the link state that is current then, with
``superseded_by_concurrent`` set when a concurrent request changed it. Two
racing links can both append an event; replay treats them as one link.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from ozagia.core import research_index
from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
)

LINK_KIND = "investigation.linked"
UNLINK_KIND = "investigation.unlinked"
RESULT_SCHEMA = "ozagia.console.research_link_result.v1"


class ResearchLinkError(ValueError):
    """A link request that is refused; ``status`` and ``code`` say how."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def _apply(active: dict[str, dict[str, Any]], record: Any, project_id: str) -> None:
    if record.event != R.EVENT_APPENDED:
        return
    payload = record.payload or {}
    kind = payload.get("kind")
    if kind not in (LINK_KIND, UNLINK_KIND):
        return
    data = payload.get("data") or {}
    if not isinstance(data, Mapping) or data.get("project_id") != project_id:
        return
    investigation_id = data.get("investigation_id")
    if not isinstance(investigation_id, str):
        return
    if kind == LINK_KIND:
        active.setdefault(investigation_id, {
            "investigation_id": investigation_id,
            "project_id": project_id,
            "link_record_id": record.record_id,
            "linked_at": record.timestamp,
            "linked_by": record.actor,
        })
    else:
        # An unlink of something not linked is ignored on replay; the write
        # path refuses it before it is recorded, so this only handles races.
        active.pop(investigation_id, None)


def replay(records: Iterable[Any], intent_id: str, project_id: str) -> list[dict[str, Any]]:
    """The investigations currently linked to one goal in one project."""
    active: dict[str, dict[str, Any]] = {}
    for record in records:
        if record.intent_id == intent_id:
            _apply(active, record, project_id)
    return sorted(active.values(), key=lambda item: item["investigation_id"])


def replay_by_intent(records: Iterable[Any], project_id: str) -> dict[str, list[dict[str, Any]]]:
    """Current investigation links for every goal in one project's journal."""
    by_intent: dict[str, dict[str, dict[str, Any]]] = {}
    for record in records:
        if record.event != R.EVENT_APPENDED:
            continue
        bucket = by_intent.setdefault(record.intent_id, {})
        _apply(bucket, record, project_id)
    return {
        intent_id: sorted(bucket.values(), key=lambda item: item["investigation_id"])
        for intent_id, bucket in by_intent.items() if bucket
    }


def _linked_ids(records: Iterable[Any], intent_id: str, project_id: str) -> set[str]:
    return {item["investigation_id"] for item in replay(records, intent_id, project_id)}


def _same_request(prior: Any, intent_id: str, kind: str, data: Mapping[str, Any],
                  actor: str) -> bool:
    """True when a recorded event is this principal's identical request."""
    if prior.event != R.EVENT_APPENDED or prior.intent_id != intent_id:
        return False
    payload = prior.payload or {}
    return (payload.get("kind") == kind and payload.get("data") == dict(data)
            and prior.actor == actor)


def _check_loadable(location: research_index.Location, investigation_id: str) -> None:
    """A link needs an investigation this project can read and that validates."""
    try:
        research_index.load(location, investigation_id)
    except research_index.InvestigationError as exc:
        if exc.code in ("not_found", "invalid_id"):
            raise ResearchLinkError(404, "investigation_not_found",
                                    "no investigation with this ID in this project") from None
        raise ResearchLinkError(409, "investigation_unavailable",
                                f"the investigation cannot be linked: {exc.code}") from None


def set_link(store: Any, location: research_index.Location, *, project_id: str, intent_id: str,
             investigation_id: str, expected_revision_hash: str, idempotency_key: str,
             unlink: bool, actor: str) -> dict[str, Any]:
    """Link or unlink one investigation, fenced to the goal's current revision.

    ``store`` is the goal's project :class:`OutcomeStore`; ``location`` gives the
    project's research folders, where a link must name a readable investigation.
    An unlink never reads the investigation file, so it works after the file is
    gone or damaged. Linking an investigation that is already linked changes
    nothing. Unlinking one that is not linked is refused.

    An idempotency key belongs to the principal (``actor``) that first used it.
    The same principal repeating the same request gets the recorded result. Any
    other use of the key is refused, so it never reports another principal's
    write as its own.
    """
    kind = UNLINK_KIND if unlink else LINK_KIND
    data = {"investigation_id": investigation_id, "project_id": project_id}
    try:
        state = store.read_snapshot()
        intent = state.intent(intent_id)
    except OutcomeNotFoundError as exc:
        raise ResearchLinkError(404, "goal_not_found", str(exc)) from None
    links = state.project_links_for(intent_id)
    if links and not any(link.payload.get("project_id") == project_id for link in links):
        raise ResearchLinkError(404, "goal_not_found", "this goal is not visible in this project")
    prior = state.idempotency.get(idempotency_key)
    if prior is not None:
        if not _same_request(prior, intent_id, kind, data, actor):
            raise ResearchLinkError(409, "idempotency_conflict",
                                    "this idempotency key was already used for another request")
        linked = investigation_id in _linked_ids(state.records, intent_id, project_id)
        return _result(project_id, intent_id, investigation_id, linked=linked, changed=False,
                       duplicate=True, record_id=prior.record_id, superseded=False)
    if intent.current_revision.revision_hash != expected_revision_hash:
        raise ResearchLinkError(409, "stale_revision",
                                "the goal changed since you opened this; review it and try again")
    active = {item["investigation_id"]: item for item in replay(state.records, intent_id, project_id)}
    if unlink:
        if investigation_id not in active:
            raise ResearchLinkError(409, "investigation_not_linked",
                                    "this investigation is not linked to this goal")
    else:
        if investigation_id in active:
            return _result(project_id, intent_id, investigation_id, linked=True, changed=False,
                           duplicate=False, record_id=active[investigation_id]["link_record_id"],
                           superseded=False)
        _check_loadable(location, investigation_id)
    try:
        recorded = store.append_event(
            intent_id, kind, data, actor=actor,
            expected_revision_hash=expected_revision_hash,
            idempotency_key=idempotency_key)
    except OutcomeStaleError:
        raise ResearchLinkError(409, "stale_revision",
                                "the goal changed since you opened this; review it and try again") from None
    except OutcomeConflictError as exc:
        raise ResearchLinkError(409, "idempotency_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise ResearchLinkError(404, "goal_not_found", str(exc)) from None
    final = _linked_ids(store.read_snapshot().records, intent_id, project_id)
    linked = investigation_id in final
    duplicate = bool(recorded.get("duplicate"))
    return _result(project_id, intent_id, investigation_id, linked=linked, changed=not duplicate,
                   duplicate=duplicate, record_id=recorded.get("event_ref"),
                   superseded=linked != (not unlink))


def _result(project_id: str, intent_id: str, investigation_id: str, *, linked: bool,
            changed: bool, duplicate: bool, record_id: str | None, superseded: bool) -> dict[str, Any]:
    return {
        "schema": RESULT_SCHEMA,
        "project_id": project_id,
        "intent_id": intent_id,
        "investigation_id": investigation_id,
        "linked": linked,
        "changed": changed,
        "duplicate": duplicate,
        "record_id": record_id,
        "superseded_by_concurrent": superseded,
    }


__all__ = [
    "LINK_KIND",
    "UNLINK_KIND",
    "ResearchLinkError",
    "replay",
    "replay_by_intent",
    "set_link",
]
