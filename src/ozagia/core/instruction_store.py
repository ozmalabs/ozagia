"""Instruction maps attached to goal revisions, recorded in the goal's outcomes journal.

Two generic ``event.appended`` kinds carry the instruction state. The outcomes schema is unchanged:

* ``instruction.map_set`` with data ``{"revision_hash", "digest", "mode"}``. ``mode`` is
  ``proposal`` (compiled or drafted, waiting for a person) or ``confirmed`` (set by an owner).
* ``instruction.map_confirmed`` with data ``{"revision_hash", "digest"}``. The record's actor is
  the person who confirmed. It confirms the pending proposal with that digest, and nothing else.

The map body is not in the journal. It is in a content store under the journal's directory,
``<journal dir>/instruction_maps/<digest>.json``. It is written atomically with mode 0600, in a
directory with mode 0700, and bounded to :data:`MAX_MAP_BYTES`. A read checks the size and that
the content hashes to its name.

Revision scope. A map applies to the goal revision it was set against. When the goal is revised,
the map no longer applies until someone sets or confirms one for the new revision.

Which map is in effect. The *confirmed* map is the one in effect: runs and gate decisions bind to
its digest. A newer *proposal* is shown beside it and does not change runs until it is confirmed.

Carry-forward. When a goal is revised and the new revision has no map, but an earlier revision had
a confirmed map, that map is carried forward as a proposal for the new revision. The proposal is
journaled as ``instruction.map_set`` with ``mode`` ``proposal`` and ``derived_from`` set to
``{"revision_hash", "digest"}`` of the earlier revision. :func:`record_carry_forward` records it when
the site revises a goal. Revisions made elsewhere have no record yet. :func:`status_for_state`
reports them as an unrecorded *carry* (see :class:`Carry`), and :func:`confirm` records it just
before the confirmation. A carry is never in effect until it is confirmed.

Checks. :func:`confirm` and a confirmed :func:`set_map` refuse a map with blocking findings from
:func:`ozagia.core.instruction_map.dispatch_check`. The refusal carries the findings in ``details``.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from ozagia.core import instruction_map as imap
from ozagia.core.instruction_map import InstructionMapError
from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
)

SET_KIND = "instruction.map_set"
CONFIRMED_KIND = "instruction.map_confirmed"
PROPOSAL = "proposal"
CONFIRMED = "confirmed"
MODES = (PROPOSAL, CONFIRMED)
CONTENT_DIR = "instruction_maps"
MAX_MAP_BYTES = imap.MAX_MAP_BYTES
STATUS_SCHEMA = "ozagia.instruction.status.v1"
RESULT_SCHEMA = "ozagia.console.instruction_result.v1"
_HASH_RE = re.compile(r"[0-9a-f]{64}")
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class InstructionError(ValueError):
    """A refused instruction request. ``status`` is the HTTP-style status and ``code`` names the reason.

    ``details`` carries structured data for the caller, such as the blocking findings of a refused map.
    """

    def __init__(self, status: int, code: str, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


@dataclass(frozen=True)
class Slot:
    """One instruction map state on a revision: its digest, mode and who recorded it.

    ``derived_from`` is set on a carried-forward proposal: ``{"revision_hash", "digest"}`` of the
    earlier revision whose confirmed map it is.
    """

    digest: str
    mode: str
    actor: str
    at: int
    record_id: str
    seq: int
    derived_from: dict[str, str] | None = None

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"digest": self.digest, "mode": self.mode, "by": self.actor, "at": self.at,
                               "record_id": self.record_id, "seq": self.seq}
        if self.derived_from is not None:
            out["derived_from"] = dict(self.derived_from)
        return out


@dataclass(frozen=True)
class Carry:
    """A confirmed map from an earlier revision, offered for the current revision.

    ``recorded`` is False while the offer exists only in the computed state. It becomes a pending
    proposal in the journal when :func:`record_carry_forward` or :func:`confirm` records it.
    ``changes`` says what the goal revision changed since the source revision, for the person who
    confirms.
    """

    digest: str
    source_revision_hash: str
    source_revision: int
    recorded: bool
    changes: tuple[str, ...]

    def public(self) -> dict[str, Any]:
        return {"digest": self.digest, "source_revision": self.source_revision,
                "source_revision_hash": self.source_revision_hash, "recorded": self.recorded,
                "changes": list(self.changes)}


@dataclass(frozen=True)
class Status:
    """The instruction state of one goal at its current revision."""

    intent_id: str
    revision_hash: str
    confirmed: Slot | None
    pending: Slot | None
    carry: Carry | None = None

    @property
    def effective_digest(self) -> str | None:
        """The digest runs and gate decisions bind to, or None when the goal has no confirmed map."""
        return self.confirmed.digest if self.confirmed is not None else None

    def public(self) -> dict[str, Any]:
        return {"schema": STATUS_SCHEMA, "intent_id": self.intent_id,
                "revision_hash": self.revision_hash,
                "effective_digest": self.effective_digest,
                "confirmed": self.confirmed.public() if self.confirmed else None,
                "pending": self.pending.public() if self.pending else None,
                "carry": self.carry.public() if self.carry else None}


# --------------------------------------------------------------------------- #
# Journal replay
# --------------------------------------------------------------------------- #
def _instruction_records(records: Iterable[R.OutcomeRecord], intent_id: str) -> list[R.OutcomeRecord]:
    found = []
    for record in records:
        if record.intent_id != intent_id or record.event != R.EVENT_APPENDED:
            continue
        if (record.payload or {}).get("kind") in (SET_KIND, CONFIRMED_KIND):
            found.append(record)
    return found


def replay(records: Iterable[R.OutcomeRecord], revision_hash: str) -> tuple[Slot | None, Slot | None]:
    """``(confirmed, pending)`` for one revision, replaying the instruction events in journal order.

    Events for other revisions are ignored. A confirmation that does not name the pending proposal
    changes nothing. The write path refuses such a confirmation, so this only handles a replay that
    meets one.
    """
    confirmed: Slot | None = None
    pending: Slot | None = None
    for record in records:
        payload = record.payload or {}
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        if data.get("revision_hash") != revision_hash or not isinstance(data.get("digest"), str):
            continue
        digest = data["digest"]
        kind = payload.get("kind")
        if kind == SET_KIND:
            mode = data.get("mode")
            if mode not in MODES:
                continue
            slot = Slot(digest, mode, record.actor, record.timestamp, record.record_id, record.seq,
                        derived_from=_derived_from(data.get("derived_from")))
            if mode == CONFIRMED:
                confirmed = slot
                if pending is not None and pending.digest == digest:
                    pending = None
            elif confirmed is None or confirmed.digest != digest:
                pending = slot
            else:
                pending = None
        elif kind == CONFIRMED_KIND:
            if pending is not None and pending.digest == digest:
                confirmed = Slot(digest, CONFIRMED, record.actor, record.timestamp, record.record_id,
                                 record.seq)
                pending = None
    return confirmed, pending


def _derived_from(value: Any) -> dict[str, str] | None:
    if (isinstance(value, dict) and isinstance(value.get("revision_hash"), str)
            and isinstance(value.get("digest"), str)):
        return {"revision_hash": value["revision_hash"], "digest": value["digest"]}
    return None


def _changes(source: Any, current: Any) -> tuple[str, ...]:
    """What the goal revision changed in the outcome, criteria, project and interpretation."""
    out: list[str] = []
    if source.requested_outcome != current.requested_outcome:
        out.append(f'The requested outcome changed from "{source.requested_outcome}" to '
                   f'"{current.requested_outcome}".')
    for added in [item for item in current.criteria if item not in source.criteria]:
        out.append(f'Criterion added: "{added}".')
    for removed in [item for item in source.criteria if item not in current.criteria]:
        out.append(f'Criterion removed: "{removed}".')
    if source.project_ref != current.project_ref:
        out.append("The project reference changed.")
    if source.interpretation != current.interpretation:
        out.append("The interpretation changed.")
    if tuple(source.context_refs) != tuple(current.context_refs):
        out.append("The context references changed.")
    return tuple(out) or ("The outcome, criteria, project and interpretation are unchanged.",)


def _carry(intent: Any, records: list[R.OutcomeRecord], confirmed: Slot | None,
            pending: Slot | None) -> Carry | None:
    """The carry-forward offer for a revision with no map, or None.

    A recorded carry is the pending proposal with ``derived_from``. Otherwise the newest earlier
    revision with a confirmed map is the source, and the offer is not recorded yet.
    """
    if confirmed is not None:
        return None
    if pending is not None:
        if pending.derived_from is None:
            return None
        source_hash, digest, recorded = pending.derived_from["revision_hash"], pending.digest, True
    else:
        source = None
        for revision in intent.revisions[:-1]:
            found, _ = replay(records, revision.revision_hash)
            if found is not None:
                source = (revision.revision_hash, found.digest)
        if source is None:
            return None
        source_hash, digest, recorded = source[0], source[1], False
    source_revision = intent.revision_for(source_hash)
    if source_revision is None:
        return None
    return Carry(digest, source_hash, source_revision.revision, recorded,
                 _changes(source_revision, intent.current_revision))


def status_for_state(state: Any, intent_id: str) -> Status:
    """The instruction status of a goal, from a materialized outcomes state."""
    intent = state.intent(intent_id)
    records = _instruction_records(state.records, intent_id)
    confirmed, pending = replay(records, intent.revision_hash)
    carry = _carry(intent, records, confirmed, pending)
    return Status(intent_id, intent.revision_hash, confirmed, pending, carry)


def status(store: Any, intent_id: str) -> Status:
    """The instruction status of a goal in ``store``. Raises OutcomeNotFoundError for an unknown goal."""
    return status_for_state(store.read_snapshot(), intent_id)


def effective_digest(store: Any, intent_id: str) -> str | None:
    """The confirmed map's digest for the goal's current revision, or None. Used by bindings."""
    return status(store, intent_id).effective_digest


# --------------------------------------------------------------------------- #
# Content store
# --------------------------------------------------------------------------- #
def content_dir(store: Any) -> Path:
    return Path(store.directory) / CONTENT_DIR


def _fsync_directory(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_map(directory: Path, doc: Any) -> str:
    """Store a validated map under its digest, atomically and privately. Returns the digest.

    Writing a digest that is already stored changes nothing, since the name is the content's hash.
    """
    digest = imap.digest(doc)
    body = imap.canonical(doc).encode("utf-8")
    if len(body) > MAX_MAP_BYTES:
        raise InstructionError(400, "invalid_instruction_map",
                               f"the map is {len(body)} bytes; the limit is {MAX_MAP_BYTES}")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    target = directory / f"{digest}.json"
    if target.exists():
        return digest
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp)
        raise
    _fsync_directory(directory)
    return digest


def read_map(store: Any, digest: str) -> dict[str, Any]:
    """The map stored under ``digest``. Refuses a missing, oversized, non-regular or altered file."""
    if not isinstance(digest, str) or not _HASH_RE.fullmatch(digest):
        raise InstructionError(400, "invalid_digest", "the instruction digest is not valid")
    path = content_dir(store) / f"{digest}.json"
    try:
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW)
    except FileNotFoundError:
        raise InstructionError(503, "instruction_content_missing",
                               "this goal's instruction map is not in the content store") from None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise InstructionError(503, "instruction_content_invalid",
                                   "the instruction map file is not a regular file") from None
        raise InstructionError(503, "instruction_content_unavailable",
                               "the instruction map could not be read") from None
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MAP_BYTES:
            raise InstructionError(503, "instruction_content_invalid",
                                   "the instruction map file is not a regular file within the size limit")
        data = handle.read(MAX_MAP_BYTES + 1)
    if len(data) > MAX_MAP_BYTES:
        raise InstructionError(503, "instruction_content_invalid",
                               "the instruction map file is larger than the size limit")
    try:
        doc = json.loads(data.decode("utf-8"))
        actual = imap.digest(doc)
    except (UnicodeError, ValueError, InstructionMapError):
        raise InstructionError(503, "instruction_content_invalid",
                               "the instruction map file is not valid JSON") from None
    if actual != digest:
        raise InstructionError(503, "instruction_content_invalid",
                               "the instruction map file does not match its digest")
    return doc


# --------------------------------------------------------------------------- #
# Writes
# --------------------------------------------------------------------------- #
def _intent_state(state: Any, intent_id: str) -> Any:
    try:
        return state.intent(intent_id)
    except OutcomeNotFoundError:
        raise InstructionError(404, "goal_not_found", f"goal {intent_id!r} does not exist") from None


def _result(intent_id: str, revision_hash: str, digest: str, *, mode: str | None, changed: bool,
            record_id: str | None, actor: str | None) -> dict[str, Any]:
    return {"schema": RESULT_SCHEMA, "intent_id": intent_id, "revision_hash": revision_hash,
            "digest": digest, "mode": mode, "changed": changed, "duplicate": not changed,
            "record_id": record_id, "actor": actor}


def _append(store: Any, intent_id: str, kind: str, data: dict[str, Any], *, actor: str,
            expected_revision_hash: str, idempotency_key: str) -> dict[str, Any]:
    try:
        return store.append_event(intent_id, kind, data, actor=actor,
                                  expected_revision_hash=expected_revision_hash,
                                  idempotency_key=idempotency_key)
    except OutcomeStaleError:
        raise InstructionError(409, "stale_revision",
                               "the goal changed since you opened this; review it and try again") from None
    except OutcomeConflictError as exc:
        raise InstructionError(409, "idempotency_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise InstructionError(404, "goal_not_found", str(exc)) from None


def set_map(store: Any, intent_id: str, doc: Any, *, mode: str, expected_revision_hash: str,
            idempotency_key: str, actor: str, scope_root: str | None = None) -> dict[str, Any]:
    """Record ``doc`` as the goal's instruction map at its current revision.

    ``mode`` is ``proposal`` (checked with the proposal rule) or ``confirmed`` (checked with the
    strict rule, and with :func:`dispatch_check`, since it takes effect now). Recording a map that
    is already current changes nothing.
    """
    if mode not in MODES:
        raise InstructionError(400, "invalid_mode", f"mode must be one of {', '.join(MODES)}")
    errors = imap.validate(doc, "proposal" if mode == PROPOSAL else "strict")
    if errors:
        raise InstructionError(400, "invalid_instruction_map", "; ".join(errors[:5]))
    digest = imap.digest(doc)
    snapshot = store.read_snapshot()
    intent = _intent_state(snapshot, intent_id)
    revision = intent.revision_hash
    if revision != expected_revision_hash:
        raise InstructionError(409, "stale_revision",
                               "the goal changed since you opened this; review it and try again")
    confirmed, pending = replay(_instruction_records(snapshot.records, intent_id), revision)
    same_confirmed = confirmed is not None and confirmed.digest == digest
    if same_confirmed or (mode == PROPOSAL and pending is not None and pending.digest == digest):
        current = confirmed if same_confirmed else pending
        return _result(intent_id, revision, digest, mode=mode, changed=False,
                       record_id=current.record_id, actor=current.actor)
    if mode == CONFIRMED:
        _refuse_on_blocks(doc, scope_root)
    write_map(content_dir(store), doc)
    recorded = _append(store, intent_id, SET_KIND,
                       {"revision_hash": revision, "digest": digest, "mode": mode},
                       actor=actor, expected_revision_hash=expected_revision_hash,
                       idempotency_key=idempotency_key)
    changed = not recorded.get("duplicate")
    return _result(intent_id, revision, digest, mode=mode, changed=changed,
                   record_id=recorded.get("event_ref"), actor=actor)


def _refuse_on_blocks(doc: Any, scope_root: str | None) -> None:
    """Refuse a map that has blocking findings. Warnings are not refused."""
    blocks = imap.blocking(imap.dispatch_check(doc, scope_root=scope_root))
    if blocks:
        raise InstructionError(409, "dispatch_blocked",
                               "the map has blocking findings; add a decision that resolves each one, "
                               "or change the map: " + imap.summarize(blocks), details=blocks)


def _write_carry(store: Any, current: Status, carry: Carry, actor: str) -> dict[str, Any]:
    """Journal a carried-forward proposal for the current revision. Idempotent per revision and digest."""
    doc = read_map(store, carry.digest)
    if imap.validate(doc, "proposal"):
        raise InstructionError(503, "instruction_content_invalid",
                               "the earlier revision's map no longer passes the proposal rule")
    write_map(content_dir(store), doc)
    key = "instruction-carry-" + hashlib.sha256(
        "\n".join([current.intent_id, current.revision_hash, carry.digest]).encode("utf-8")).hexdigest()[:40]
    data = {"revision_hash": current.revision_hash, "digest": carry.digest, "mode": PROPOSAL,
            "derived_from": {"revision_hash": carry.source_revision_hash, "digest": carry.digest}}
    recorded = _append(store, current.intent_id, SET_KIND, data, actor=actor,
                       expected_revision_hash=current.revision_hash, idempotency_key=key)
    return recorded


def record_carry_forward(store: Any, intent_id: str, *, actor: str) -> str:
    """Record the carry-forward proposal for the goal's current revision, if it has one that is not recorded.

    Returns ``recorded`` (a proposal was journaled now), ``present`` (it already was) or ``none``
    (no earlier revision had a confirmed map). Called by the site after a revision is recorded.
    """
    current = status_for_state(store.read_snapshot(), intent_id)
    if current.carry is None:
        return "none"
    if current.carry.recorded:
        return "present"
    _write_carry(store, current, current.carry, actor)
    return "recorded"


def confirm(store: Any, intent_id: str, *, digest: str, expected_revision_hash: str,
            idempotency_key: str, actor: str, scope_root: str | None = None) -> dict[str, Any]:
    """Confirm the pending proposal with ``digest``. Idempotent: confirming the confirmed map again changes nothing.

    A carried-forward map that is not recorded yet is recorded as the proposal first, so one call
    takes it from the earlier revision to confirmed. Refused when the revision moved, when ``digest``
    is neither the pending proposal nor the carried map, when the map fails the strict rule (an
    acceptance criterion has no check), or when it has a blocking finding. Every refusal is checked
    before anything is journaled.
    """
    if not isinstance(digest, str) or not _HASH_RE.fullmatch(digest):
        raise InstructionError(400, "invalid_digest", "the instruction digest is not valid")
    snapshot = store.read_snapshot()
    intent = _intent_state(snapshot, intent_id)
    revision = intent.revision_hash
    if revision != expected_revision_hash:
        raise InstructionError(409, "stale_revision",
                               "the goal changed since you opened this; review it and try again")
    current = status_for_state(snapshot, intent_id)
    if current.confirmed is not None and current.confirmed.digest == digest:
        confirmed = current.confirmed
        return _result(intent_id, revision, digest, mode=CONFIRMED, changed=False,
                       record_id=confirmed.record_id, actor=confirmed.actor)
    carried = current.carry is not None and not current.carry.recorded and current.carry.digest == digest
    if not carried and (current.pending is None or current.pending.digest != digest):
        raise InstructionError(409, "instruction_not_pending",
                               "this map is not the proposal awaiting confirmation; review the current map")
    doc = read_map(store, digest)
    missing = imap.incomplete_acceptance(doc)
    if missing:
        raise InstructionError(409, "incomplete_instruction_map",
                               "name a check for each acceptance criterion before confirming: "
                               + ", ".join(missing))
    _refuse_on_blocks(doc, scope_root)
    if carried:
        _write_carry(store, current, current.carry, actor)
    recorded = _append(store, intent_id, CONFIRMED_KIND, {"revision_hash": revision, "digest": digest},
                       actor=actor, expected_revision_hash=expected_revision_hash,
                       idempotency_key=idempotency_key)
    return _result(intent_id, revision, digest, mode=CONFIRMED, changed=not recorded.get("duplicate"),
                   record_id=recorded.get("event_ref"), actor=actor)


# --------------------------------------------------------------------------- #
# Runs
# --------------------------------------------------------------------------- #
CARRY_NOTE = ("No confirmed instruction map for this revision; the previous one (digest {digest}) is "
              "proposed and is not applied to this run.")
OMITTED_NOTE = "The goal's instruction map was not sent: the person chose to send the request without it."


def requirements_for_run(store: Any, intent_id: str, *, scope_root: str | None = None) -> tuple[str, str] | None:
    """``(requirements text, digest)`` for the goal's confirmed map, or None when it has none.

    Refused when the stored map no longer passes the strict rule, or when it has a blocking finding.
    A confirmed map passed both checks when it was confirmed, so a refusal here means the map changed
    outside the normal path.
    """
    current = status(store, intent_id)
    if current.confirmed is None:
        return None
    doc = read_map(store, current.confirmed.digest)
    if imap.validate(doc, "strict"):
        raise InstructionError(503, "instruction_content_invalid",
                               "the stored instruction map no longer passes the strict rule")
    blocks = imap.blocking(imap.dispatch_check(doc, scope_root=scope_root))
    if blocks:
        raise InstructionError(409, "instruction_blocked",
                               "the goal's instruction map has blocking findings, so no run is sent: "
                               + imap.summarize(blocks), details=blocks)
    return imap.render_requirements(doc)["text"], current.confirmed.digest


def carry_for_run(store: Any, intent_id: str) -> tuple[str, str] | None:
    """``(carried digest, run-text sentence)`` for a goal whose current revision has a carry and no confirmed map.

    None otherwise. The digest is for the composer to show; it is not part of any binding, since the
    carried map is not in effect.
    """
    current = status(store, intent_id)
    if current.confirmed is not None or current.carry is None:
        return None
    return current.carry.digest, CARRY_NOTE.format(digest=current.carry.digest[:12])


def carry_note_for_run(store: Any, intent_id: str) -> str | None:
    """The run-text sentence for a goal whose current revision has no confirmed map but has a carry, or None."""
    found = carry_for_run(store, intent_id)
    return None if found is None else found[1]


__all__ = [
    "CARRY_NOTE", "CONFIRMED", "CONFIRMED_KIND", "Carry", "InstructionError", "MAX_MAP_BYTES", "MODES",
    "OMITTED_NOTE", "PROPOSAL", "SET_KIND", "Slot", "Status", "carry_for_run", "carry_note_for_run", "confirm",
    "content_dir", "effective_digest", "read_map", "record_carry_forward", "replay",
    "requirements_for_run", "set_map", "status", "status_for_state", "write_map",
]
