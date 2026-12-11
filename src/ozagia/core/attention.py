"""Attention: what needs a person, derived from outcomes journals.

This follows the Ozma attention model (``ozma-sdk``
``spec/prose/core/attention.md``) in Ozagia's terms:

- A **condition** is a journal fact that may need a person: a pending
  decision, failed current work, a blocker that needs an operation, or work
  made stale by a revision. Conditions are always recomputed from journals
  and never stored here. A condition clears only through the workflow.
- An **occurrence** is one instance of a condition, with an identity derived
  from the journal records that opened it, so a recurrence is a new
  occurrence and the earlier one stays distinguishable.
- **Presentation state** (snoozes and notification presentations) is
  personal schedule and delivery history. It is kept per principal in an
  append-only log under the owner's state directory. It never changes
  workflow state; losing it loses only that history. Nothing here records
  that a person has *seen* anything.

Ranking (owner decision, 2026-12-10): decisions first, then failed work and
blockers that need an operation, then tracker drafts whose destination
changed, research contradictions, and stale work. Gates the policy approved
automatically in the last seven days come last, as aware entries. Tracker
drafts are not derived yet; ``coverage`` says so.

Research contradictions are conditions of the investigations linked to a goal
(see :func:`ozagia.core.research_index.open_conditions` for the rule). They
rank as ``RANK_RESEARCH``, are never urgent, and so never raise a browser
notification.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from ozagia.core import research_index, research_links
from ozagia.core.auto_gates import policy_version_of
from ozagia.core.outcomes.errors import OutcomeError
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.outcomes.records import ACTIVE_INTENT_STATES
from ozagia.core.outcomes.store import MAX_ACTIVE, OutcomeStore
from ozagia.core.outcomes.view import list_view

SCHEMA = "ozagia.attention.v1"
LOG_SCHEMA = "ozagia.attention.log.v1"

RANK_DECISION = 1
RANK_ACTION = 2
RANK_DRAFT = 3
RANK_RESEARCH = 4
RANK_STALE = 5
# Aware: a gate the policy approved automatically. Quiet, never urgent, never a notification.
RANK_AWARE = 6
AWARE_WINDOW_MS = 7 * 24 * 3600 * 1000
MAX_AWARE_PER_PROJECT = 50
# Research conditions: investigations linked to one project's goals. Bounded
# per goal, and per kind (contradictions and contradicted claims) per project,
# so a large investigation cannot flood the inbox or hide the other kind.
MAX_RESEARCH_LINKS_PER_GOAL = 50
MAX_RESEARCH_CONDITIONS_PER_PROJECT = 200

TERMINAL_WORK_STATES = frozenset({"completed", "failed", "cancelled", "stale", "skipped"})

# View blockers that need a person's operation. Failed and stale work are
# derived below with their own identities; waiting on prerequisite work is
# normal progress, not a call for attention.
ACTION_BLOCKERS = frozenset({"finalize", "uncertain_attempt", "work_waiting", "failed_outcome"})

MAX_LOG_BYTES = 1_000_000
MAX_LOG_EVENTS = 5_000
MAX_SNOOZE_MS = 90 * 24 * 3600 * 1000
OCCURRENCE_RE = re.compile(r"^[a-z]+:[A-Za-z0-9_.:@~/-]{1,400}$")
PRINCIPAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@-]{0,127}$")
SURFACES = ("notification",)


class AttentionError(ValueError):
    """An invalid attention request or an unreadable attention log."""


# --------------------------------------------------------------------------- #
# conditions
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Occurrence:
    occurrence_id: str
    kind: str
    rank: int
    project_id: str
    intent_id: str
    label: str
    since: int


def _text(value: Any, limit: int = 300) -> str:
    return value[:limit] if isinstance(value, str) else ""


def _intent_conditions(project: ProjectRegistration, row: Mapping[str, Any],
                       state: Any) -> list[Occurrence]:
    """Conditions for one active, project-linked intent."""
    intent_id = row["intent_id"]
    found: list[Occurrence] = []
    intent = state.intents.get(intent_id)
    if intent is None or intent.state not in ACTIVE_INTENT_STATES:
        return found
    current_hash = intent.revision_hash
    record_times = {record.record_id: record.timestamp for record in state.records[-2000:]}

    decision = row.get("pending_decision")
    blocker = row.get("blocker") or {}
    if isinstance(decision, Mapping):
        ref = _text(decision.get("record_id"), 200) or intent_id
        found.append(Occurrence(
            f"decision:{intent_id}:{ref}", "decision", RANK_DECISION, project.project_id,
            intent_id, f"Decision needed on gate {_text(decision.get('gate_id'), 120)}",
            record_times.get(ref, intent.updated_at)))
    elif blocker.get("kind") == "decision":
        found.append(Occurrence(
            f"decision:{intent_id}:{(current_hash or '')[:16]}", "decision", RANK_DECISION,
            project.project_id, intent_id, _text(blocker.get("summary")) or "Decision needed",
            intent.updated_at))
    elif blocker.get("kind") in ACTION_BLOCKERS:
        ref = _text(blocker.get("gate_ref"), 200) or (current_hash or "")[:16]
        found.append(Occurrence(
            f"blocker:{intent_id}:{blocker.get('kind', 'other')}:{ref}", "blocker", RANK_ACTION,
            project.project_id, intent_id, _text(blocker.get("summary")) or "Blocked",
            intent.updated_at))

    work = [item for item in state.work.values() if item.intent_id == intent_id]
    attempts: dict[str, Any] = {}
    for attempt in state.attempts.values():
        if attempt.intent_id == intent_id:
            previous = attempts.get(attempt.work_id)
            if previous is None or attempt.last_seq > previous.last_seq:
                attempts[attempt.work_id] = attempt
    for item in work:
        if item.revision_hash != current_hash:
            continue
        latest = attempts.get(item.work_id)
        failed_work = item.state == "failed"
        failed_retry = (item.state not in TERMINAL_WORK_STATES and latest is not None
                        and latest.state == "terminal" and latest.outcome == "failed")
        if failed_work or failed_retry:
            marker = latest.attempt_id if latest is not None else str(item.last_seq)
            since = (latest.finished_at if latest is not None and latest.finished_at
                     else item.updated_at)
            found.append(Occurrence(
                f"failed:{intent_id}:{item.work_id}:{marker}", "failed", RANK_ACTION,
                project.project_id, intent_id, f"Failed: {_text(item.title, 200)}", since))

    current_open = [item for item in work
                    if item.revision_hash == current_hash and item.state not in TERMINAL_WORK_STATES]
    stale = [item for item in work if item.state == "stale"
             or (item.revision_hash != current_hash and item.state not in TERMINAL_WORK_STATES)]
    if stale and not current_open:
        newest = max(stale, key=lambda item: item.updated_at)
        found.append(Occurrence(
            f"stale:{intent_id}:{(current_hash or '')[:16]}", "stale", RANK_STALE,
            project.project_id, intent_id,
            f"{len(stale)} work item{'s' if len(stale) != 1 else ''} out of date after a revision",
            newest.updated_at))
    return found


def _automatic_approvals(project: ProjectRegistration, linked_ids: set[str], state: Any,
                         now_ms: int) -> list[Occurrence]:
    """Aware entries for gates the policy decided automatically within the window."""
    found: list[Occurrence] = []
    cutoff = now_ms - AWARE_WINDOW_MS
    # Bounded: the newest automatic approvals only.
    for decision in state.decisions.values():
        version = policy_version_of(decision.actor)
        if version is None or decision.intent_id not in linked_ids or decision.timestamp < cutoff:
            continue
        found.append(Occurrence(
            f"aware:{decision.intent_id}:{decision.record_id}", "aware", RANK_AWARE, project.project_id,
            decision.intent_id, f"Approved automatically by policy {version}", decision.timestamp))
    found.sort(key=lambda item: item.since, reverse=True)
    return found[:MAX_AWARE_PER_PROJECT]


def _project_research(project: ProjectRegistration, rows: Mapping[str, Mapping[str, Any]],
                      links_by_goal: Mapping[str, list[dict[str, Any]]],
                      owner_root: Any) -> tuple[list[Occurrence], list[dict[str, Any]]]:
    """Research conditions for the active goals of one project, and the investigations skipped.

    Each kind is capped on its own, so a long run of contradicted claims cannot
    push candidate contradictions out of the inbox. An investigation that cannot
    be read is skipped and reported; it never fails the inbox.
    """
    location = research_index.location(project.root, owner_root=owner_root)
    contradictions: list[Occurrence] = []
    claims: list[Occurrence] = []
    skipped: list[dict[str, Any]] = []
    for intent_id in sorted(links_by_goal):
        if intent_id not in rows:
            continue
        for link in links_by_goal[intent_id][:MAX_RESEARCH_LINKS_PER_GOAL]:
            investigation_id = link["investigation_id"]
            try:
                summary = research_index.describe(location, investigation_id)
            except research_index.InvestigationError as exc:
                skipped.append({"investigation_id": investigation_id, "intent_id": intent_id,
                                "reason": exc.code})
                continue
            for item in summary["conditions"]:
                occurrence = Occurrence(
                    f"contradiction:{intent_id}:{investigation_id}:{item['node_id']}:{item['marker']}",
                    "contradiction", RANK_RESEARCH, project.project_id, intent_id,
                    _text(item["label"], 300), item["since"] or 0)
                (contradictions if item["kind"] == "contradiction" else claims).append(occurrence)
    kept = (contradictions[:MAX_RESEARCH_CONDITIONS_PER_PROJECT]
            + claims[:MAX_RESEARCH_CONDITIONS_PER_PROJECT])
    return kept, skipped


def _running(project: ProjectRegistration, rows: Mapping[str, Mapping[str, Any]],
             state: Any) -> list[dict[str, Any]]:
    out = []
    for attempt in state.attempts.values():
        if attempt.state != "running" or attempt.intent_id not in rows:
            continue
        work = state.work.get(attempt.work_id)
        out.append({
            "project_id": project.project_id, "intent_id": attempt.intent_id,
            "work_id": attempt.work_id, "attempt_id": attempt.attempt_id,
            "title": _text(work.title if work else attempt.work_id, 200),
            "worker_ref": attempt.worker_ref, "started_at": attempt.started_at,
        })
    return sorted(out, key=lambda row: row["started_at"] or 0, reverse=True)


def derive(projects: Iterable[ProjectRegistration], now_ms: int | None = None, *,
           owner_root: Any = None) -> dict[str, Any]:
    """Recompute every condition from the registered journals (read only).

    ``owner_root`` is the console's own repository, the only project that takes
    ``OZAGIA_STATE_DIR`` for its research folder (see
    :func:`ozagia.core.research_index.location`).
    """
    now = int(time.time() * 1000) if now_ms is None else now_ms
    occurrences: list[Occurrence] = []
    titles: dict[tuple[str, str], str] = {}
    running: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    unlinked = 0
    for project in projects:
        store = OutcomeStore(project.root, state_dir=project.state_dir)
        source: dict[str, Any] = {"project_id": project.project_id, "name": project.name}
        try:
            if not store.journal.exists():
                sources.append({**source, "state": "absent", "affects_answer": False})
                continue
            # The signature is taken before the snapshot, so cached links are never older than their key.
            signature = research_links.journal_signature(store.journal)
            state = store.read_snapshot()
            listing = list_view(store, limit=MAX_ACTIVE)
        except (OutcomeError, OSError, ValueError) as exc:
            sources.append({**source, "state": "unavailable", "affects_answer": True,
                            "detail": str(exc)[:300]})
            continue
        linked_ids = {link.intent_id for link in state.project_links.values()
                      if link.payload.get("project_id") == project.project_id}
        rows = {row["intent_id"]: row for row in listing["intents"] if row["intent_id"] in linked_ids}
        for row in listing["intents"]:
            if row["intent_id"] in linked_ids:
                titles[(project.project_id, row["intent_id"])] = _text(row.get("requested_outcome"), 300)
                occurrences.extend(_intent_conditions(project, row, state))
            elif row.get("pending_decision") or (row.get("blocker") or {}).get("kind") == "decision":
                unlinked += 1
        occurrences.extend(_automatic_approvals(project, linked_ids, state, now))
        links_by_goal = research_links.replay_by_intent_cached(store.journal, signature, state.records,
                                                               project.project_id)
        research_found, research_skipped = _project_research(project, rows, links_by_goal, owner_root)
        occurrences.extend(research_found)
        running.extend(_running(project, rows, state))
        truncated = bool(listing.get("truncated"))
        sources.append({**source, "state": "current", "cursor": listing.get("cursor"),
                        "affects_answer": truncated,
                        **({"detail": "the journal has more goals than one read covers"}
                           if truncated else {}),
                        **({"research_unreadable": research_skipped} if research_skipped else {})})
    return {"occurrences": occurrences, "titles": titles, "running": running,
            "sources": sources, "unlinked_decisions": unlinked}


# --------------------------------------------------------------------------- #
# per-principal presentation log
# --------------------------------------------------------------------------- #
class AttentionLog:
    """Append-only snooze and presentation history for one principal."""

    def __init__(self, owner_state_dir: Path, principal: str) -> None:
        if not isinstance(principal, str) or not PRINCIPAL_RE.fullmatch(principal):
            raise AttentionError("principal is invalid")
        self.directory = Path(owner_state_dir) / "attention"
        self.path = self.directory / f"{principal}.jsonl"

    def _read(self) -> list[dict[str, Any]]:
        try:
            with open(self.path, "rb") as handle:
                data = handle.read(MAX_LOG_BYTES + 1)
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise AttentionError(f"cannot read the attention log: {exc}") from exc
        events = []
        for line in data[:MAX_LOG_BYTES].splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue  # a torn or foreign line is ignored, never fatal
            if isinstance(event, dict) and event.get("schema") == LOG_SCHEMA:
                events.append(event)
        return events[-MAX_LOG_EVENTS:]

    def state(self, now_ms: int) -> dict[str, Any]:
        snoozed: dict[str, int] = {}
        presented: dict[str, dict[str, Any]] = {}
        for event in self._read():
            occurrence = event.get("occurrence")
            if not isinstance(occurrence, str):
                continue
            if event.get("type") == "snooze" and isinstance(event.get("until"), int):
                snoozed[occurrence] = event["until"]
            elif event.get("type") == "unsnooze":
                snoozed.pop(occurrence, None)
            elif event.get("type") == "presented":
                presented.setdefault(occurrence, []).append({
                    "presentation": event.get("presentation"), "at": event.get("at"),
                    "surface": event.get("surface"), "replay_of": event.get("replay_of")})
        return {"snoozed": {key: until for key, until in snoozed.items() if until > now_ms},
                "presented": presented}

    def _append(self, events: list[dict[str, Any]]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        text = "".join(json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n"
                       for event in events)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.path, flags, 0o600)
        except OSError as exc:
            raise AttentionError(f"cannot write the attention log: {exc}") from exc
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                if os.fstat(handle.fileno()).st_size + len(text) > MAX_LOG_BYTES:
                    raise AttentionError("the attention log is full; compact or remove it")
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def snooze(self, occurrences: list[str], until_ms: int | None, now_ms: int) -> None:
        """Defer presentation; ``None`` presents the occurrences again now."""
        _valid_occurrences(occurrences)
        if until_ms is not None and (not isinstance(until_ms, int) or isinstance(until_ms, bool)
                                     or not now_ms < until_ms <= now_ms + MAX_SNOOZE_MS):
            raise AttentionError("until must be a future time within 90 days")
        self._append([{"schema": LOG_SCHEMA, "at": now_ms,
                       "type": "snooze" if until_ms is not None else "unsnooze",
                       "occurrence": item, **({"until": until_ms} if until_ms else {})}
                      for item in occurrences])

    def presented(self, occurrence: str, surface: str, now_ms: int,
                  replay_of: str | None = None) -> str:
        """Record that a presentation was shown, not that anyone saw it."""
        _valid_occurrences([occurrence])
        if surface not in SURFACES:
            raise AttentionError(f"surface must be one of: {', '.join(SURFACES)}")
        if replay_of is not None and (not isinstance(replay_of, str)
                                      or not re.fullmatch(r"p-[0-9a-f]{24}", replay_of)):
            raise AttentionError("replay_of must be a presentation id")
        presentation = "p-" + secrets.token_hex(12)
        self._append([{"schema": LOG_SCHEMA, "at": now_ms, "type": "presented",
                       "occurrence": occurrence, "presentation": presentation,
                       "surface": surface, "replay_of": replay_of}])
        return presentation


def _valid_occurrences(items: Any) -> None:
    if (not isinstance(items, list) or not 1 <= len(items) <= 100
            or any(not isinstance(item, str) or not OCCURRENCE_RE.fullmatch(item) for item in items)):
        raise AttentionError("occurrences must be a list of 1-100 occurrence ids")


# --------------------------------------------------------------------------- #
# the inbox
# --------------------------------------------------------------------------- #
def inbox(projects: Iterable[ProjectRegistration], log: AttentionLog | None,
          now_ms: int | None = None, *, extra_occurrences: Iterable[Occurrence] = (),
          extra_titles: Mapping[tuple[str, str], str] | None = None,
          owner_root: Any = None) -> dict[str, Any]:
    """Ranked, grouped attention items with this principal's snoozes applied.

    ``extra_occurrences`` and ``extra_titles`` carry conditions derived outside
    the journals, such as run requests waiting for this approver.
    """
    now = int(time.time() * 1000) if now_ms is None else now_ms
    projects = list(projects)
    names = {project.project_id: project.name for project in projects}
    derived = derive(projects, now_ms=now, owner_root=owner_root)
    personal = log.state(now) if log is not None else {"snoozed": {}, "presented": {}}
    titles = {**derived["titles"], **(dict(extra_titles) if extra_titles else {})}
    groups: dict[tuple[str, str, str], list[Occurrence]] = {}
    for occurrence in [*derived["occurrences"], *extra_occurrences]:
        groups.setdefault((occurrence.kind, occurrence.project_id, occurrence.intent_id), []).append(occurrence)
    active, snoozed = [], []
    for (kind, project_id, intent_id), members in groups.items():
        members.sort(key=lambda item: (item.since, item.occurrence_id))
        open_members = [m for m in members if m.occurrence_id not in personal["snoozed"]]
        item = {
            "id": f"{kind}:{project_id}:{intent_id}",
            "kind": kind, "rank": members[0].rank, "urgent": members[0].rank == RANK_DECISION,
            "project_id": project_id, "project_name": names.get(project_id, project_id),
            "intent_id": intent_id, "title": titles.get((project_id, intent_id), intent_id),
            "since": members[0].since,
        }
        rows = [{"occurrence": m.occurrence_id, "label": m.label, "since": m.since,
                 "presented": personal["presented"].get(m.occurrence_id, []),
                 "snoozed_until": personal["snoozed"].get(m.occurrence_id)} for m in members]
        if open_members:
            active.append({**item, "members": [r for r in rows if r["snoozed_until"] is None]})
        if len(open_members) < len(members):
            snoozed.append({**item, "members": [r for r in rows if r["snoozed_until"] is not None]})
    active.sort(key=lambda item: (item["rank"], item["since"], item["id"]))
    snoozed.sort(key=lambda item: (min(m["snoozed_until"] for m in item["members"]), item["id"]))
    return {
        "schema": SCHEMA, "generated_at": now,
        "items": active, "snoozed": snoozed,
        # Aware entries say what happened without asking anything of anyone,
        # so they do not count toward "Needs you" or the tab title.
        "count": sum(len(item["members"]) for item in active if item["rank"] != RANK_AWARE),
        "aware_count": sum(len(item["members"]) for item in active if item["rank"] == RANK_AWARE),
        "running": derived["running"],
        "sources": derived["sources"],
        "unlinked_decisions": derived["unlinked_decisions"],
        "coverage": {"derived": ["decision", "blocker", "failed", "stale", "contradiction",
                                 "run_request", "run", "run_update", "run_request_outcome", "aware"],
                     "not_yet_derived": ["tracker_draft"]},
    }


__all__ = ["AttentionError", "AttentionLog", "Occurrence", "derive", "inbox"]
