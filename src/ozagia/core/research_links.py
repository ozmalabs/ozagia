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
before the append. After the append the journal is read again, and the reply
reports whether this event changed the link, by replaying the events before it
in journal order. Two racing links can both append an event: the first changes
the link and reports ``changed: true``; the second is a no-op on replay and
reports ``changed: false, duplicate: true``. ``superseded_by_concurrent`` is set
when the link state the reply reports differs from what the request asked for.
"""
from __future__ import annotations

import os
import threading
from collections import OrderedDict
from pathlib import Path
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


_LINK_CACHE_MAX = 64
_link_cache: OrderedDict[tuple[str, str], tuple[tuple[Any, ...], dict[str, list[dict[str, Any]]]]] = OrderedDict()
_link_cache_lock = threading.Lock()


def journal_signature(journal: Path) -> tuple[Any, ...] | None:
    """The stat signature that keys :func:`replay_by_intent_cached`. None when the journal is absent."""
    try:
        info = os.stat(journal)
    except OSError:
        return None
    return (info.st_ino, info.st_size, info.st_mtime_ns)


def replay_by_intent_cached(journal: Path, signature: tuple[Any, ...] | None, records: Iterable[Any],
                            project_id: str) -> dict[str, list[dict[str, Any]]]:
    """:func:`replay_by_intent`, reused while the journal's stat signature is unchanged.

    ``signature`` must be taken before ``records`` is read. Then the records are never
    older than the signature that keys them, and a change to the journal makes the next
    call replay again. Callers must treat the result as read-only.
    """
    if signature is None:
        return replay_by_intent(records, project_id)
    key = (str(journal), project_id)
    with _link_cache_lock:
        hit = _link_cache.get(key)
        if hit is not None and hit[0] == signature:
            _link_cache.move_to_end(key)
            return hit[1]
    value = replay_by_intent(records, project_id)
    with _link_cache_lock:
        _link_cache[key] = (signature, value)
        _link_cache.move_to_end(key)
        while len(_link_cache) > _LINK_CACHE_MAX:
            _link_cache.popitem(last=False)
    return value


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
    final_records = store.read_snapshot().records
    final = _linked_ids(final_records, intent_id, project_id)
    linked = investigation_id in final
    duplicate = bool(recorded.get("duplicate"))
    record_id = recorded.get("event_ref")
    changed = False
    if not duplicate:
        # Whether this event changed the link. A concurrent request may have linked (or unlinked)
        # the investigation first; then this event is a no-op on replay and reports no change.
        before = _linked_before(final_records, record_id, intent_id, project_id, investigation_id)
        changed = before is None or before != (not unlink)
    return _result(project_id, intent_id, investigation_id, linked=linked, changed=changed,
                   duplicate=duplicate or not changed, record_id=record_id,
                   superseded=linked != (not unlink))


def _linked_before(records: Iterable[Any], record_id: str, intent_id: str, project_id: str,
                   investigation_id: str) -> bool | None:
    """Whether the investigation was linked just before the event ``record_id``, replaying in journal order.

    None when the event is not in ``records``.
    """
    active: dict[str, dict[str, Any]] = {}
    for record in records:
        if record.record_id == record_id:
            return investigation_id in active
        if record.intent_id == intent_id:
            _apply(active, record, project_id)
    return None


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
    "journal_signature",
    "replay",
    "replay_by_intent",
    "replay_by_intent_cached",
    "set_link",
]
