"""Durable append-only outcome journal and lifecycle operations.

The journal lives at ``<state>/outcomes/journal.jsonl`` by default and is a
single canonical JSON record per line in ``ozagia.outcomes.record.v1``.  Writes
hold an ``fcntl`` lock, append with ``fsync`` and fail closed on interior
damage.  A torn final line is truncated on recovery and before the next write.
Replay materializes :class:`OutcomeState` and rejects transition or hash-chain
damage.

The store never writes a code graph, goals, sessions, evidence or edits.  It
touches only its own directory and is deliberately separate from
``DevMemory`` (rebuildable code index), ``DevSession`` (presentation receipts)
and ``evidence_store`` (goal/run/test evidence).  Effect adapters, gate
evaluation and the versioned view are S1-B/C.
"""

from __future__ import annotations

import contextlib
import base64
import hashlib
import json
import logging
import sqlite3
import os
import secrets
import stat
import threading
import time
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ozagia.config import state_path
from ozagia.core import contracts as C

from . import records as R
from . import state as S
from .study_protocol_v4 import (
    STAGE3_V5_EXACT_REVIEW_FILES,
    STAGE3_V5_EXACT_REVIEW_REQUEST,
    STAGE3_V6_EXACT_REVIEW_FILES,
    STAGE3_V6_EXACT_REVIEW_REQUEST,
    STAGE3_V7_EXACT_REVIEW_FILES,
    STAGE3_V7_EXACT_REVIEW_REQUEST,
)
from .study_protocol_v4 import validate_registration as _validate_v4_registration
from .study_protocol_v4 import validate_phase1_review as _validate_v4_phase1_review
from .study_protocol_v4 import validate_runtime_binding as _validate_v4_runtime_binding
from .study_protocol_v4 import validate_static_package as _validate_v4_static_package
from .study_protocol_v4 import validate_expertise_task_fit as _validate_v4_expertise_task_fit
from .study_protocol_v4 import validate_score as _validate_v4_score
from .study_protocol_v4 import build_request, is_paired_study_version, study_protocol
from . import workflow_contracts as W
from .errors import (
    OutcomeBoundsError,
    OutcomeConflictError,
    OutcomeIntegrityError,
    OutcomeLockError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeStoreError,
    OutcomeTransitionError,
    OutcomeUnsupportedError,
    OutcomeValidationError,
)

OUTCOMES_DIR = "outcomes"
JOURNAL_NAME = "journal.jsonl"
LOCK_NAME = ".lock"

LOCK_TIMEOUT_S = 30.0
DEFAULT_FOLLOW = 100
MAX_FOLLOW = 1000
DEFAULT_EVENTS = 50
MAX_EVENTS = 500
DEFAULT_ACTIVE = 100
MAX_ACTIVE = 500

def stage3_v5_exact_review_hashes() -> dict[str, str]:
    """Return the fixed, current source inventory required for v5 review."""
    source_root = Path(__file__).resolve().parents[4]
    hashes: dict[str, str] = {}
    for relative in STAGE3_V5_EXACT_REVIEW_FILES:
        data = _regular_path_bytes(source_root / relative, max_bytes=5_000_000)
        hashes[relative] = hashlib.sha256(data).hexdigest()
    return hashes


def stage3_v6_exact_review_hashes() -> dict[str, str]:
    """Return the fixed, current source inventory required for v6 review."""
    source_root = Path(__file__).resolve().parents[4]
    return {
        relative: hashlib.sha256(_regular_path_bytes(
            source_root / relative, max_bytes=5_000_000)).hexdigest()
        for relative in STAGE3_V6_EXACT_REVIEW_FILES
    }


def stage3_v7_exact_review_hashes() -> dict[str, str]:
    """Return the fixed, current source inventory required for v7 review."""
    source_root = Path(__file__).resolve().parents[4]
    return {
        relative: hashlib.sha256(_regular_path_bytes(
            source_root / relative, max_bytes=5_000_000)).hexdigest()
        for relative in STAGE3_V7_EXACT_REVIEW_FILES
    }

_INHERIT = object()
_THREAD_LOCK = threading.Lock()


def _unresolved_effects(state: S.OutcomeState, intent_id: str, *,
                        attempt_id: str | None = None,
                        work_id: str | None = None,
                        actor: str | None = None) -> list[S.ReservedRecord]:
    """Return latest effect rows that still require apply/reconciliation."""
    latest: dict[tuple[str, str], S.ReservedRecord] = {}
    matching_actor_keys: set[tuple[str, str]] = set()
    for item in sorted(state.effects.values(), key=lambda row: row.seq):
        payload = item.payload
        if item.intent_id != intent_id:
            continue
        if attempt_id is not None and payload.get("attempt_id") != attempt_id:
            continue
        key = payload.get("effect_key")
        attempt = state.attempts.get(payload.get("attempt_id"))
        if work_id is not None and (
                attempt is None or attempt.work_id != work_id):
            continue
        effect_work_id = attempt.work_id if attempt is not None else None
        if isinstance(key, str) and isinstance(effect_work_id, str):
            scoped_key = (effect_work_id, key)
            latest[scoped_key] = item
            if actor is not None and item.actor == actor:
                matching_actor_keys.add(scoped_key)
    result: list[S.ReservedRecord] = []
    for item in latest.values():
        if item.payload.get("state") not in {"intended", "uncertain"}:
            continue
        attempt = state.attempts.get(item.payload.get("attempt_id"))
        scoped_key = (
            (attempt.work_id if attempt is not None else None),
            item.payload.get("effect_key"),
        )
        if actor is None or scoped_key in matching_actor_keys:
            result.append(item)
    return result


def _unresolved_backend_effects(
        state: S.OutcomeState, intent_id: str, *,
        mapping_id: str | None = None,
        link_id: str | None = None) -> list[S.ReservedRecord]:
    """Return unresolved project-backend effects bound to a mapping or link."""
    result = []
    for item in _unresolved_effects(state, intent_id):
        receipt = item.payload.get("observed_receipt") or {}
        if receipt.get("effect_kind") != "project_backend":
            continue
        if mapping_id is not None and receipt.get("mapping_id") != mapping_id:
            continue
        if link_id is not None and receipt.get("link_id") != link_id:
            continue
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# Public paths
# ---------------------------------------------------------------------------


def outcomes_dir(root: str | Path) -> Path:
    """The default outcome store directory for ``root``."""
    return state_path(root, OUTCOMES_DIR)


def journal_path(root: str | Path) -> Path:
    return outcomes_dir(root) / JOURNAL_NAME


# ---------------------------------------------------------------------------
# Journal scan and recovery
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _JournalScan:
    records: tuple[R.OutcomeRecord, ...]
    torn_bytes: int
    complete_bytes: int
    exists: bool

    @property
    def cursor(self) -> int:
        return self.records[-1].seq if self.records else 0

    @property
    def state(self) -> str:
        if not self.exists:
            return "absent"
        return "partial" if self.torn_bytes else "current"


def _scan_journal(path: Path) -> _JournalScan:
    """Read and structurally validate the journal without writing.

    Complete lines are canonical, individually hashed and chained.  Bytes after
    the final newline are a torn tail and are reported, not served.  A
    malformed complete line, non-canonical text or broken hash fails closed.
    """
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return _JournalScan((), 0, 0, False)
    except OSError as exc:
        raise OutcomeStoreError(f"cannot read the outcome journal: {exc}") from exc
    last = data.rfind(b"\n")
    complete_bytes = last + 1 if last >= 0 else 0
    complete = data[:complete_bytes]
    torn_bytes = len(data) - complete_bytes
    records: list[R.OutcomeRecord] = []
    if complete:
        raw_lines = complete.split(b"\n")[:-1]
        for index, raw in enumerate(raw_lines, start=1):
            if not raw:
                raise OutcomeIntegrityError(
                    f"line {index} of the outcome journal is empty")
            if len(raw) > R.MAX_RECORD_BYTES:
                raise OutcomeIntegrityError(
                    f"line {index} exceeds {R.MAX_RECORD_BYTES} bytes")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise OutcomeIntegrityError(
                    f"line {index} is not UTF-8: {exc}") from exc
            try:
                parsed = json.loads(text)
            except ValueError as exc:
                raise OutcomeIntegrityError(
                    f"line {index} is not valid JSON: {exc}") from exc
            if not isinstance(parsed, dict):
                raise OutcomeIntegrityError(
                    f"line {index} is not a JSON object")
            try:
                canonical = C.canonical_json(parsed)
            except C.ContractError as exc:
                raise OutcomeIntegrityError(
                    f"line {index} is not canonical JSON: {exc}") from exc
            if text != canonical:
                raise OutcomeIntegrityError(
                    f"line {index} is not in canonical form")
            record = R.OutcomeRecord.from_dict(parsed)
            if records:
                previous = records[-1]
                if record.seq != previous.seq + 1:
                    raise OutcomeIntegrityError(
                        f"outcome journal sequence gap at line {index}: "
                        f"{previous.seq} then {record.seq}")
                if record.prev_hash != previous.record_hash:
                    raise OutcomeIntegrityError(
                        f"outcome record {record.record_id} has a broken "
                        "previous hash")
            else:
                if record.seq < 1:
                    raise OutcomeIntegrityError(
                        "the outcome journal starts below sequence 1")
                if record.seq == 1 and record.prev_hash is not None:
                    raise OutcomeIntegrityError(
                        "the first outcome record must have a null prev_hash")
            records.append(record)
    return _JournalScan(
        tuple(records), torn_bytes=torn_bytes, complete_bytes=complete_bytes,
        exists=True)


# Validated read snapshots, keyed by the journal file's identity, size and
# modification time. The journal is append-only (torn-tail recovery only
# truncates), so any change alters the key and forces a fresh validated scan.
# Writes never use this cache: they rescan under the journal lock. Entries
# also expire after a few seconds, so an out-of-band edit that preserves size,
# mtime and tail is still caught by a full validated scan soon after.
_READ_CACHE_LIMIT = 16
_READ_CACHE_TTL_S = 5.0
_read_cache: dict[str, tuple[tuple[Any, ...] | None, float, "_JournalScan", "S.OutcomeState | None"]] = {}
_read_cache_lock = threading.Lock()


def _file_key(path: Path) -> tuple[Any, ...] | None:
    """Identity, size, mtime and a digest of the last 4 KiB of the journal.

    The tail digest covers filesystems with coarse timestamps, where a torn
    tail repair followed by an equal-sized append could keep size and mtime.
    """
    try:
        with open(path, "rb") as handle:
            info = os.fstat(handle.fileno())
            handle.seek(max(0, info.st_size - 4096))
            tail = hashlib.sha256(handle.read(4096)).digest()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise OutcomeStoreError(f"cannot read the outcome journal: {exc}") from exc
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, tail)


def _cached_read(path: Path, *, replay: bool = True) -> tuple["_JournalScan", "S.OutcomeState | None"]:
    """Return a validated scan and, when asked, its replayed state, for reads.

    The state is shared between readers and must not be mutated; read paths
    only project it into new dictionaries. Replay runs only when requested,
    so structural reads such as ``follow`` still work on a journal that
    cannot be replayed.
    """
    key = _file_key(path)
    name = str(path)
    now = time.monotonic()
    hit = None
    if key is not None:
        with _read_cache_lock:
            hit = _read_cache.get(name)
        if hit is None or hit[0] != key or now - hit[1] >= _READ_CACHE_TTL_S:
            hit = None
    if hit is None:
        scan = _scan_journal(path)
        hit = (key, now, scan, None)
    scan, state = hit[2], hit[3]
    if replay and state is None:
        state = S.replay_records(scan.records)
    if key is not None:
        with _read_cache_lock:
            _read_cache.pop(name, None)
            _read_cache[name] = (key, hit[1], scan, state)
            while len(_read_cache) > _READ_CACHE_LIMIT:
                _read_cache.pop(next(iter(_read_cache)))
    return scan, state


def _truncate_locked(path: Path, complete_bytes: int) -> None:
    try:
        with open(path, "r+b") as handle:
            handle.truncate(complete_bytes)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        raise OutcomeStoreError(
            f"cannot truncate the torn outcome journal tail: {exc}") from exc


def _append_locked(path: Path, records: Iterable[R.OutcomeRecord]) -> None:
    data = "".join(
        C.canonical_json(record.to_dict()) + "\n"
        for record in records).encode("utf-8")
    if not data:
        return
    try:
        descriptor = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            view = memoryview(data)
            while view:
                written = os.write(descriptor, view)
                if written <= 0:
                    raise OutcomeStoreError(
                        "cannot append to the outcome journal: short write")
                view = view[written:]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as exc:
        raise OutcomeStoreError(
            f"cannot append to the outcome journal: {exc}") from exc


@contextlib.contextmanager
def _locked(directory: Path, timeout_s: float = LOCK_TIMEOUT_S):
    try:
        import fcntl
    except ImportError:
        raise OutcomeLockError(
            "the outcome store needs fcntl file locking, which this platform "
            "does not provide") from None
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OutcomeStoreError(
            f"cannot create the outcome store directory: {exc}") from exc
    deadline = time.monotonic() + timeout_s
    with _THREAD_LOCK, open(directory / LOCK_NAME, "a+") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise OutcomeLockError(
                        "the outcome store is locked by another writer "
                        f"(waited {timeout_s:.0f} s)") from None
                time.sleep(0.05)
            except OSError as exc:
                raise OutcomeLockError(
                    f"cannot lock the outcome store: {exc}") from exc
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(handle, fcntl.LOCK_UN)


# ---------------------------------------------------------------------------
# Write internals
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Pending:
    event: str
    intent_id: str
    payload: dict[str, Any]
    actor: str
    idempotency_key: str | None
    correlation_id: str | None
    causation_id: str | None
    request_hash: str


@dataclass(frozen=True)
class _WriteResult:
    records: list[R.OutcomeRecord]
    duplicate: bool
    state: S.OutcomeState
    truncated_bytes: int


def _auto_key(event: str, intent_id: str,
              payload: Mapping[str, Any]) -> str:
    digest = C.content_hash({
        "event": event, "intent_id": intent_id, "payload": dict(payload),
    })
    return f"auto-{digest}"


def _new_id(prefix: str, key: str | None) -> str:
    if key is not None:
        suffix = C.content_hash({"prefix": prefix, "key": key})[:16]
    else:
        suffix = secrets.token_hex(8)
    return f"{prefix}-{suffix}"


def _entity_id(value: Any, prefix: str, key: str | None) -> str:
    if value is None:
        return R.identifier(_new_id(prefix, key), f"{prefix}_id")
    return R.identifier(value, f"{prefix}_id")


def _request_key(event: str, intent_id: str,
                 fields: Mapping[str, Any]) -> str:
    return R.request_hash(event, intent_id, fields)


MAX_V5_OUTPUT_BYTES = 1024 * 1024
MAX_V5_PACKET_BYTES = 4 * MAX_V5_OUTPUT_BYTES
MAX_V5_PACKAGE_FILE_BYTES = 64 * 1024


def _study_artifact(store: "OutcomeStore", ref: str, digest: str, *,
                    max_bytes: int | None = None) -> bytes:
    if not isinstance(digest, str) or len(digest) != 64:
        raise OutcomeIntegrityError("study artifact digest is malformed")
    path = store.directory / ref
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise OutcomeIntegrityError("study artifact is not a regular file")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(max_bytes + 1 if max_bytes is not None else -1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise OutcomeIntegrityError("study artifact is missing or changed") from exc
    if ((max_bytes is not None and (len(data) > max_bytes or info.st_size > max_bytes))
            or hashlib.sha256(data).hexdigest() != digest):
        raise OutcomeIntegrityError("study artifact is missing, oversized or changed")
    return data


def _validate_stage3_v5_exact_review(
        store: "OutcomeStore", state: S.OutcomeState,
        registration: Mapping[str, Any], *, actor: str) -> dict[str, Any]:
    """Require a passing independent review of the current exact v5 sources."""
    pin = registration.get("exact_hash_review")
    if not isinstance(pin, dict) or set(pin) != {
            "evidence_ref", "review_request_sha256"}:
        raise OutcomeTransitionError(
            "v5 registration requires a current exact-hash review receipt")
    evidence_ref = R.ref(pin.get("evidence_ref"), "exact_hash_review.evidence_ref")
    evidence = state.evidence.get(evidence_ref)
    if (evidence is None
            or evidence.payload.get("source") != "stage3_v5_exact_hash_review"
            or evidence.payload.get("method") != "independent_exact_hash_review"):
        raise OutcomeTransitionError(
            "v5 registration exact-hash review evidence is missing or invalid")
    try:
        review = json.loads(evidence.payload.get("detail") or "{}")
    except (TypeError, json.JSONDecodeError):
        raise OutcomeValidationError("v5 exact-hash review receipt is malformed") from None
    required = {"schema", "reviewer", "reviewer_type", "verdict",
                "review_request_sha256", "reviewed_hashes", "findings"}
    if (not isinstance(review, dict) or set(review) != required
            or review.get("schema") != "ozagia.stage3_v5_exact_hash_review.v1"
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("reviewer_type") != "independent_agent"
            or review.get("verdict") != "pass"
            or not isinstance(review.get("findings"), list)
            or review["findings"]):
        raise OutcomeTransitionError(
            "v5 registration requires a passing independent review with no open findings")
    owner = R.identifier(registration.get("registration_intent_id"),
                         "registration_intent_id")
    if (evidence.intent_id != owner
            or evidence.payload.get("revision_hash")
            != state.intent(owner).revision_hash
            or evidence.actor != review["reviewer"]
            or evidence.payload.get("artifact_digest") is not None
            or evidence.payload.get("refs") != []):
        raise OutcomeTransitionError(
            "v5 exact-hash review is not current, independent, or canonically recorded")
    expected_hashes = stage3_v5_exact_review_hashes()
    if (review.get("reviewed_hashes") != expected_hashes
            or review.get("review_request_sha256")
            != expected_hashes[STAGE3_V5_EXACT_REVIEW_REQUEST]
            or pin.get("review_request_sha256")
            != review.get("review_request_sha256")):
        raise OutcomeStaleError(
            "v5 exact-hash review does not match the current package/controller snapshot")
    if review["reviewer"] == actor:
        raise OutcomeTransitionError(
            "v5 exact-hash reviewer and registration controller must differ")
    return review


def _validate_stage3_v6_exact_review(
        store: "OutcomeStore", state: S.OutcomeState,
        registration: Mapping[str, Any], *, actor: str) -> dict[str, Any]:
    """Require a passing independent review of the current exact v6 sources."""
    pin = registration.get("exact_hash_review")
    if not isinstance(pin, dict) or set(pin) != {
            "evidence_ref", "review_request_sha256"}:
        raise OutcomeTransitionError(
            "v6 registration requires a current exact-hash review receipt")
    evidence_ref = R.ref(pin.get("evidence_ref"), "exact_hash_review.evidence_ref")
    evidence = state.evidence.get(evidence_ref)
    if (evidence is None
            or evidence.payload.get("source") != "stage3_v6_exact_hash_review"
            or evidence.payload.get("method") != "independent_exact_hash_review"):
        raise OutcomeTransitionError("v6 exact-hash review evidence is missing or invalid")
    try:
        review = json.loads(evidence.payload.get("detail") or "{}")
    except (TypeError, json.JSONDecodeError):
        raise OutcomeValidationError("v6 exact-hash review receipt is malformed") from None
    required = {"schema", "reviewer", "reviewer_type", "verdict",
                "review_request_sha256", "reviewed_hashes", "findings"}
    if (not isinstance(review, dict) or set(review) != required
            or review.get("schema") != "ozagia.stage3_v6_exact_hash_review.v1"
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("reviewer_type") != "independent_agent"
            or review.get("verdict") != "pass"
            or not isinstance(review.get("findings"), list)
            or review["findings"]):
        raise OutcomeTransitionError(
            "v6 registration requires a passing independent review with no open findings")
    owner = R.identifier(registration.get("registration_intent_id"),
                         "registration_intent_id")
    if (evidence.intent_id != owner
            or evidence.payload.get("revision_hash") != state.intent(owner).revision_hash
            or evidence.actor != review["reviewer"]
            or evidence.payload.get("artifact_digest") is not None
            or evidence.payload.get("refs") != []):
        raise OutcomeTransitionError("v6 exact-hash review is not current or canonical")
    expected = stage3_v6_exact_review_hashes()
    if (review.get("reviewed_hashes") != expected
            or review.get("review_request_sha256") != expected[STAGE3_V6_EXACT_REVIEW_REQUEST]
            or pin.get("review_request_sha256") != review.get("review_request_sha256")):
        raise OutcomeStaleError("v6 exact-hash review does not match current source hashes")
    if review["reviewer"] == actor:
        raise OutcomeTransitionError("v6 exact-hash reviewer and controller must differ")
    return review


def _validate_stage3_v7_exact_review(
        store: "OutcomeStore", state: S.OutcomeState,
        registration: Mapping[str, Any], *, actor: str) -> dict[str, Any]:
    """Require a passing independent review of the current exact v7 sources."""
    pin = registration.get("exact_hash_review")
    if not isinstance(pin, dict) or set(pin) != {
            "evidence_ref", "review_request_sha256"}:
        raise OutcomeTransitionError(
            "v7 registration requires a current exact-hash review receipt")
    evidence_ref = R.ref(pin.get("evidence_ref"), "exact_hash_review.evidence_ref")
    evidence = state.evidence.get(evidence_ref)
    if (evidence is None
            or evidence.payload.get("source") != "stage3_v7_exact_hash_review"
            or evidence.payload.get("method") != "independent_exact_hash_review"):
        raise OutcomeTransitionError("v7 exact-hash review evidence is missing or invalid")
    try:
        review = json.loads(evidence.payload.get("detail") or "{}")
    except (TypeError, json.JSONDecodeError):
        raise OutcomeValidationError("v7 exact-hash review receipt is malformed") from None
    required = {"schema", "reviewer", "reviewer_type", "verdict",
                "review_request_sha256", "reviewed_hashes", "findings"}
    if (not isinstance(review, dict) or set(review) != required
            or review.get("schema") != "ozagia.stage3_v7_exact_hash_review.v1"
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("reviewer_type") != "independent_agent"
            or review.get("verdict") != "pass"
            or not isinstance(review.get("findings"), list)
            or review["findings"]):
        raise OutcomeTransitionError(
            "v7 registration requires a passing independent review with no open findings")
    owner = R.identifier(registration.get("registration_intent_id"),
                         "registration_intent_id")
    if (evidence.intent_id != owner
            or evidence.payload.get("revision_hash") != state.intent(owner).revision_hash
            or evidence.actor != review["reviewer"]
            or evidence.payload.get("artifact_digest") is not None
            or evidence.payload.get("refs") != []):
        raise OutcomeTransitionError("v7 exact-hash review is not current or canonical")
    expected = stage3_v7_exact_review_hashes()
    if (review.get("reviewed_hashes") != expected
            or review.get("review_request_sha256") != expected[STAGE3_V7_EXACT_REVIEW_REQUEST]
            or pin.get("review_request_sha256") != review.get("review_request_sha256")):
        raise OutcomeStaleError("v7 exact-hash review does not match current source hashes")
    if review["reviewer"] == actor:
        raise OutcomeTransitionError("v7 exact-hash reviewer and controller must differ")
    return review


def _regular_path_bytes(path: Path, *, max_bytes: int | None = None) -> bytes:
    """Read a regular file without following links, optionally under a cap."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise OutcomeIntegrityError("artifact is not a regular file")
            if max_bytes is not None and info.st_size > max_bytes:
                raise OutcomeIntegrityError("artifact exceeds its byte limit")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(max_bytes + 1 if max_bytes is not None else -1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise OutcomeIntegrityError("artifact is missing or changed") from exc
    if max_bytes is not None and len(data) > max_bytes:
        raise OutcomeIntegrityError("artifact exceeds its byte limit")
    return data


def _observed_file_digest(path: Path, *, max_bytes: int | None = None,
                          missing_marker: bytes = b"<missing-request-artifact>") -> str:
    try:
        data = _regular_path_bytes(path, max_bytes=max_bytes)
    except OutcomeIntegrityError:
        if path.is_symlink() or not path.exists():
            data = missing_marker
        else:
            data = (b"<oversized-or-invalid-artifact>" if max_bytes is not None
                    else missing_marker)
    return hashlib.sha256(data).hexdigest()


def _v4_closed_prompt_mismatches(state: S.OutcomeState,
                                registration: Mapping[str, Any],
                                current_work_id: str | None,
                                root: Path) -> set[str]:
    """Proof-derived allowance for unrelated prompts closed before this claim."""
    allowed: set[str] = set()
    by_work = {row.get("work_id"): row for row in registration.get("planned_works", [])}
    protocol = study_protocol(registration.get("protocol_version"))
    package = root / protocol.package_relative
    manifest = {}
    manifest_bytes = (
        _regular_path_bytes(package / "SHA256SUMS.txt",
                            max_bytes=MAX_V5_PACKAGE_FILE_BYTES)
        if protocol.version in {5, 6, 7} else
        (package / "SHA256SUMS.txt").read_bytes())
    if hashlib.sha256(manifest_bytes).hexdigest() != registration.get(
            "static_manifest_sha256"):
        raise OutcomeIntegrityError("v4 package manifest changed during claim validation")
    for line in manifest_bytes.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        manifest[name] = digest
    for record in state.study_preclaim_failures.values():
        payload = record.payload
        if (payload.get("study_id") != registration.get("study_id")
                or payload.get("reason_code") != "registered_request_pin_invalid"):
            continue
        failed_id = payload.get("failed_work_id")
        row = by_work.get(failed_id)
        if row is None or (current_work_id is not None and failed_id == current_work_id):
            continue
        prefix = "a" if row.get("case_token") == "CASE_A" else "b"
        name = f"case-{prefix}-{row.get('phase')}-prompt.txt"
        expected = manifest.get(name)
        path = package / name
        observed = _observed_file_digest(
            path, max_bytes=(MAX_V5_OUTPUT_BYTES if protocol.version in {5, 6, 7} else None))
        proof = payload.get("failure_proof", {})
        if (expected is not None and row.get("prompt_sha256") == expected
                and proof.get("expected_sha256") == expected
                and proof.get("observed_sha256") == observed
                and observed != expected):
            allowed.add(name)
    return allowed


def _validate_v4_study_claim(store: "OutcomeStore", state: S.OutcomeState,
                             intent_id: str, work: S.WorkItem,
                             claim: Mapping[str, Any]) -> dict[str, str] | None:
    required = {"registration_evidence_ref", "phase", "case_token",
                "condition", "runtime_binding_evidence_ref"}
    if set(claim) != required:
        raise OutcomeValidationError("v4 study claim fields are malformed")
    reg_ref = R.ref(claim["registration_evidence_ref"],
                    "registration_evidence_ref")
    reg_evidence = state.evidence.get(reg_ref)
    if (reg_evidence is None
            or reg_evidence.payload.get("source") != "study_registration_committed"):
        raise OutcomeTransitionError("v4 dispatch requires committed preregistration")
    try:
        reg_detail = json.loads(reg_evidence.payload["detail"])
        study_id = R.identifier(reg_detail["study_id"], "study_id")
    except (KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
        raise OutcomeIntegrityError(
            f"v4 registration commit is malformed: {exc}") from None
    commit = state.study_registrations.get(study_id)
    if commit is None or commit.record_id != reg_ref:
        raise OutcomeTransitionError(
            "v4 registration reference is not the dedicated commit event")
    try:
        reg_digest = R._hash(reg_detail["registration_artifact_sha256"],
                             "registration_artifact_sha256")
        reg_ref_path = f"study/sha256/{reg_digest}"
        if (reg_evidence.payload.get("artifact_digest") != reg_digest
                or reg_evidence.payload.get("refs") != [reg_ref_path]
                or reg_detail.get("status") != "committed"
                or commit.payload.get("registration_artifact_sha256") != reg_digest
                or commit.payload.get("registration_artifact_ref") != reg_ref_path):
            raise ValueError("registration evidence does not match commit pins")
        registration_bytes = _study_artifact(
            store, reg_ref_path, reg_digest,
            max_bytes=(MAX_V5_OUTPUT_BYTES
                       if commit.payload.get("registration", {}).get("protocol_version") in {5, 6, 7}
                       else None))
        registration = json.loads(registration_bytes)
        event_registration = commit.payload.get("registration")
        if (json.dumps(registration, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False)
                != json.dumps(event_registration, sort_keys=True,
                              separators=(",", ":"), ensure_ascii=False)):
            raise ValueError("registration artifact differs from commit event")
    except (KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
        raise OutcomeIntegrityError(
            f"v4 registration commit is malformed: {exc}") from None
    closed_prompt_mismatches = _v4_closed_prompt_mismatches(
        state, registration, work.work_id, store.root)
    package, _settings = _validate_v4_static_package(
        store.root, reg_detail.get("static_manifest_sha256"),
        protocol_version=registration["protocol_version"],
        allowed_prompt_mismatch_names=closed_prompt_mismatches)
    _validate_v4_registration(
        registration, package,
        allowed_prompt_mismatch_names=closed_prompt_mismatches)
    owner = registration.get("registration_intent_id")
    if (reg_evidence.intent_id != owner
            or state.intent(owner).revision_hash
            != registration.get("registration_intent_revision_hash")
            or registration.get("study_id") != work.details.get("study_id")
            or registration.get("static_manifest_sha256")
            != reg_detail.get("static_manifest_sha256")):
        raise OutcomeStaleError("v4 registration identity or revision is stale")
    compact_rows = reg_detail.get("planned_works")
    if not isinstance(compact_rows, list) or len(compact_rows) != 6:
        raise OutcomeIntegrityError("v4 registration commit does not bind six planned works")
    closed_stale_cases = {
        key[1] for key, record in state.study_preclaim_failures.items()
        if key[0] == registration.get("study_id")
        and record.payload.get("reason_code") == "stale_source_revision"}
    for row in registration["planned_works"]:
        target = state.work.get(row["work_id"])
        target_intent = state.intent(row["intent_id"])
        attempts = [attempt for attempt in state.attempts.values()
                    if attempt.work_id == row["work_id"]]
        stale_source_allowed = (
            row.get("phase") == "phase1" and row.get("condition") == "source"
            and row.get("case_token") in closed_stale_cases)
        if (target is None or target.intent_id != row["intent_id"]
                or (target_intent.revision_hash != row["revision_hash"]
                    and not stale_source_allowed)
                or target.revision_hash != row["revision_hash"]
                or target.details.get("study_id") != registration["study_id"]
                or target.details.get("study_protocol_version") != registration["protocol_version"]
                or target.details.get("case_token") != row["case_token"]
                or target.details.get("phase") != row["phase"]
                or target.details.get("condition") != row["condition"]
                or target.details.get("frozen_prompt_sha256") != row["prompt_sha256"]
                or len(attempts) > 1):
            raise OutcomeStaleError("one or more registered v4 works no longer match the commit")
    expected_compact = [
        {key: row[key] for key in ("intent_id", "work_id", "revision_hash",
                                   "case_token", "phase", "condition")}
        for row in registration["planned_works"]]
    if compact_rows != expected_compact:
        raise OutcomeIntegrityError("registration commit planned-work summary differs")
    case = claim["case_token"]
    phase = claim["phase"]
    condition = claim["condition"]
    if (work.details.get("study_protocol_version") != registration["protocol_version"]
            or work.details.get("case_token") != case
            or work.details.get("phase") != phase
            or work.details.get("condition") != condition):
        raise OutcomeTransitionError("v4 study claim does not match work metadata")
    matches = [row for row in registration.get("planned_works", [])
               if row.get("intent_id") == intent_id
               and row.get("work_id") == work.work_id]
    if (len(matches) != 1 or matches[0].get("revision_hash") != work.revision_hash
            or matches[0].get("revision_hash") != state.intent(intent_id).revision_hash
            or matches[0].get("case_token") != case
            or matches[0].get("phase") != phase
            or matches[0].get("condition") != condition
            or matches[0].get("prompt_sha256") != work.details.get("frozen_prompt_sha256")):
        raise OutcomeStaleError("v4 work is not pinned to this current registration")
    if any(attempt.intent_id == intent_id and attempt.work_id == work.work_id
           for attempt in state.attempts.values()):
        raise OutcomeTransitionError("v4 work already has an attempt; retries are prohibited")
    case_order = registration.get("case_order")
    if not isinstance(case_order, list) or case not in case_order:
        raise OutcomeValidationError("v4 case order is malformed")
    if case_order.index(case) == 1:
        for row in registration["planned_works"]:
            if row.get("case_token") == case_order[0]:
                earlier = state.work.get(row["work_id"])
                if earlier is None or earlier.state not in {"completed", "failed", "cancelled", "skipped"}:
                    raise OutcomeTransitionError("earlier case has not reached a terminal state")
    if phase == "phase1":
        if condition != "source" or claim["runtime_binding_evidence_ref"] is not None:
            raise OutcomeValidationError("v4 Phase 1 claim is malformed")
        if registration["protocol_version"] in {5, 6, 7}:
            prompt_name = f"case-{case[-1].lower()}-phase1-prompt.txt"
            user_bytes = _regular_path_bytes(
                package / prompt_name, max_bytes=MAX_V5_PACKAGE_FILE_BYTES)
            if hashlib.sha256(user_bytes).hexdigest() != matches[0]["prompt_sha256"]:
                raise OutcomeIntegrityError("v5 Phase 1 prompt changed before the atomic claim")
            return _paired_request_hashes(package, registration, user_bytes)
        return None
    if phase != "phase2" or condition not in {"baseline", "expertise"}:
        raise OutcomeValidationError("v4 study phase/condition is invalid")
    source_row = next((row for row in registration["planned_works"]
                       if row.get("case_token") == case
                       and row.get("phase") == "phase1"
                       and row.get("condition") == "source"), None)
    source = state.work.get(source_row["work_id"]) if source_row else None
    if source is None or source.state != "completed":
        raise OutcomeTransitionError("v4 Phase 2 requires completed Phase 1")
    if (source.revision_hash != source_row.get("revision_hash")
            or state.intent(source_row["intent_id"]).revision_hash
            != source_row.get("revision_hash")):
        raise OutcomeStaleError("v4 Phase 1 source revision became stale")
    binding_ref = R.ref(claim["runtime_binding_evidence_ref"],
                        "runtime_binding_evidence_ref")
    binding_evidence = state.evidence.get(binding_ref)
    if (binding_evidence is None
            or binding_evidence.payload.get("source") != "study_runtime_binding_committed"
            or (registration["protocol_version"] in {5, 6, 7}
                and binding_evidence.payload.get("schema") != R.STUDY_RUNTIME_BINDING_SCHEMA)):
        raise OutcomeTransitionError("v4 Phase 2 requires a committed runtime binding")
    try:
        binding_detail = json.loads(binding_evidence.payload["detail"])
        binding_digest = binding_detail["runtime_binding_sha256"]
        binding = json.loads(_study_artifact(
            store, binding_detail["runtime_binding_ref"], binding_digest,
            max_bytes=(MAX_V5_OUTPUT_BYTES
                       if registration["protocol_version"] in {5, 6, 7} else None)))
    except (KeyError, TypeError, json.JSONDecodeError):
        raise OutcomeIntegrityError("v4 runtime binding is malformed") from None
    expected_bindings = {
        row["condition"]: {"intent_id": row["intent_id"],
                           "work_id": row["work_id"],
                           "revision_hash": row["revision_hash"]}
        for row in registration["planned_works"]
        if row.get("case_token") == case and row.get("phase") == "phase2"
    }
    if (binding_evidence.intent_id != owner
            or binding_detail.get("study_id") != registration["study_id"]
            or binding_detail.get("case_token") != case
            or binding_detail.get("static_manifest_sha256")
            != registration["static_manifest_sha256"]
            or binding_detail.get("registration_evidence_ref") != reg_ref
            or binding_detail.get("case_work_bindings") != expected_bindings
            or binding.get("case_token") != case
            or binding.get("source_revision_id_sha256")
            != source_row.get("revision_hash")
            or binding.get("static_manifest_sha256")
            != registration["static_manifest_sha256"]
            or expected_bindings.get(condition, {}).get("intent_id") != intent_id
            or expected_bindings.get(condition, {}).get("work_id") != work.work_id
            or expected_bindings.get(condition, {}).get("revision_hash")
            != work.revision_hash):
        raise OutcomeStaleError("v4 Phase 2 runtime binding does not match work")
    try:
        source_attempt_id = R.identifier(
            binding_detail["phase1_attempt_id"], "phase1_attempt_id")
        source_attempt = state.attempts.get(source_attempt_id)
        output_ref = R.ref(binding_detail["phase1_output_evidence_ref"],
                           "phase1_output_evidence_ref")
        review_ref = R.ref(binding_detail["phase1_review_evidence_ref"],
                           "phase1_review_evidence_ref")
        output_record = state.evidence.get(output_ref)
        review_record = state.evidence.get(review_ref)
        output_digest = output_record.payload.get("artifact_digest")
        review_digest = review_record.payload.get("artifact_digest")
        review_detail = json.loads(review_record.payload.get("detail") or "{}")
        report_digest = review_detail["report_sha256"]
        output_bytes = _study_artifact(
            store, f"study/sha256/{output_digest}", output_digest,
            max_bytes=(MAX_V5_OUTPUT_BYTES
                       if registration["protocol_version"] in {5, 6, 7} else None))
        review_bytes = _study_artifact(
            store, f"study/sha256/{review_digest}", review_digest,
            max_bytes=(MAX_V5_OUTPUT_BYTES
                       if registration["protocol_version"] in {5, 6, 7} else None))
        report_bytes = _study_artifact(
            store, f"study/sha256/{report_digest}", report_digest,
            max_bytes=(MAX_V5_OUTPUT_BYTES
                       if registration["protocol_version"] in {5, 6, 7} else None))
        source_attempt_detail = json.loads(output_record.payload.get("detail") or "{}")
        package, _ = _validate_v4_static_package(
            store.root, registration["static_manifest_sha256"],
            protocol_version=registration["protocol_version"],
            allowed_prompt_mismatch_names=_v4_closed_prompt_mismatches(
                state, registration, work.work_id, store.root))
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError,
            ValueError) as exc:
        raise OutcomeIntegrityError(
            f"v4 Phase 2 binding provenance is incomplete: {exc}") from None
    if (source_attempt is None or source_attempt.intent_id != source_row["intent_id"]
            or source_attempt.work_id != source_row["work_id"]
            or source_attempt.revision_hash != source_row["revision_hash"]
            or source_attempt.state != "terminal"
            or source_attempt.outcome != "succeeded"
            or output_ref not in source_attempt.evidence_refs
            or review_record.intent_id != source_row["intent_id"]
            or review_record.payload.get("source") != "study_phase1_review"
            or review_record.payload.get("revision_hash") != source_row["revision_hash"]
            or f"study/sha256/{output_digest}" not in output_record.payload.get("refs", [])
            or f"study/sha256/{review_digest}" not in review_record.payload.get("refs", [])
            or f"study/sha256/{report_digest}" not in review_record.payload.get("refs", [])
            or output_record.record_id not in review_record.payload.get("refs", [])
            or source_attempt_detail.get("attempt_id") != source_attempt_id
            or output_record.payload.get("source") != "model_output"
            or output_record.payload.get("revision_hash") != source_row["revision_hash"]
            or review_detail.get("study_id") != registration["study_id"]
            or review_detail.get("case_token") != case
            or review_detail.get("phase1_attempt_id") != source_attempt_id
            or review_detail.get("output_sha256") != output_digest
            or review_detail.get("review_record_sha256") != review_digest
            or review_detail.get("verdict") != "passed"
            or binding_detail.get("phase1_review_record_sha256") != review_digest):
        raise OutcomeTransitionError(
            "v4 Phase 2 binding does not reference its accepted exact Phase 1 attempt/review")
    try:
        inputs = _validate_v4_runtime_binding(
            registration, binding, package, output_bytes, review_bytes,
            report_bytes,
            allowed_prompt_mismatch_names=_v4_closed_prompt_mismatches(
                state, registration, source_row["work_id"], store.root))
    except (KeyError, TypeError, ValueError) as exc:
        raise OutcomeTransitionError(
            f"v4 Phase 2 binding no longer validates: {exc}") from None
    order = registration.get("condition_order_by_case", {}).get(case)
    if not isinstance(order, list) or len(order) != 2:
        raise OutcomeValidationError("v4 condition order is malformed")
    if condition == order[1]:
        predecessor = expected_bindings[order[0]]
        predecessor_work = state.work.get(predecessor["work_id"])
        attempts = [attempt for attempt in state.attempts.values()
                    if attempt.intent_id == predecessor["intent_id"]
                    and attempt.work_id == predecessor["work_id"]]
        if (predecessor_work is None or predecessor_work.state != "completed"
                or len(attempts) != 1 or attempts[0].state != "terminal"
                or attempts[0].outcome != "succeeded"):
            raise OutcomeTransitionError("v4 second arm requires a successful first arm")
        if registration["protocol_version"] in {5, 6, 7}:
            _verify_v5_predecessor_output(store, state, attempts[0])
    if registration["protocol_version"] in {5, 6, 7}:
        return _paired_request_hashes(package, registration, inputs[f"{condition}_user_message"])
    return None


def _paired_request_hashes(package: Path, registration: dict[str, Any],
                           user_bytes: bytes) -> dict[str, str]:
    system = _regular_path_bytes(
        package / "worker-system.txt", max_bytes=MAX_V5_PACKAGE_FILE_BYTES)
    _, envelope, body = build_request(
        registration["protocol_version"], endpoint=registration["endpoint"],
        system=system, user=user_bytes)
    return {"request_envelope_sha256": hashlib.sha256(envelope).hexdigest(),
            "request_body_sha256": hashlib.sha256(body).hexdigest()}


def _verify_v5_predecessor_output(store: "OutcomeStore", state: S.OutcomeState,
                                  attempt: S.Attempt) -> None:
    receipt = S.require_v5_native_receipt(state, attempt, "succeeded")
    digest = receipt["artifact_digest"]
    output = _study_artifact(
        store, f"study/sha256/{digest}", digest, max_bytes=MAX_V5_OUTPUT_BYTES)
    if not output.decode("utf-8", errors="strict").strip():
        raise OutcomeIntegrityError("v5 native predecessor output is empty")


def _verify_pinned_envelope(envelope: Any, intent_id: str,
                           key: bytes, now_ms: int) -> Mapping[str, Any]:
    if not isinstance(envelope, Mapping):
        raise OutcomeStaleError("host work pin envelope is missing")
    signature = envelope.get("signature")
    if (envelope.get("signature_algorithm") != "Ed25519"
            or envelope.get("schema") != "ozagia.outcomes.dev_manager_binding.v1"
            or envelope.get("intent_id") != intent_id
            or not isinstance(signature, str)):
        raise OutcomeStaleError("host work pin envelope is invalid")
    signed = dict(envelope)
    signed.pop("signature", None)
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
    except ImportError:
        raise OutcomeStoreError(
            "host binding verification needs the optional cryptography "
            "dependency; install ozagia[outcomes-host]"
        ) from None
    try:
        encoded = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        Ed25519PublicKey.from_public_bytes(key).verify(
            encoded, json.dumps(signed, sort_keys=True, separators=(",", ":"),
                                ensure_ascii=True).encode())
        issued = datetime.fromisoformat(envelope["issued_at"])
        expires = datetime.fromisoformat(envelope["expires_at"])
        now = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
        # The durable store clock is millisecond precision, while a host
        # envelope may carry microseconds. Permit only the sub-millisecond
        # truncation interval; larger future issue times remain invalid.
        if issued.tzinfo is None or expires.tzinfo is None \
                or issued > now + timedelta(milliseconds=1) or expires <= now:
            raise ValueError
    except (InvalidSignature, KeyError, TypeError, ValueError):
        raise OutcomeStaleError("host work pin envelope is invalid or expired") from None
    return envelope["binding"]


class OutcomeStore:
    """One logical store over the canonical outcome journal."""

    def __init__(self, root: str | Path, *, state_dir: str | Path | None = None,
                 actor: str = "operator",
                 host_binding_verification_key: bytes | None = None,
                 clock: Callable[[], int] | None = None) -> None:
        self.root = _resolve_root(root)
        if state_dir is None:
            directory = state_path(self.root, OUTCOMES_DIR)
        else:
            candidate = Path(state_dir).expanduser()
            directory = candidate if candidate.is_absolute() else self.root / candidate
        self.directory = Path(directory).resolve()
        self.actor = R.text(actor, "actor", limit=R.MAX_ACTOR)
        assert self.actor is not None
        if (host_binding_verification_key is not None
                and (not isinstance(host_binding_verification_key, bytes)
                     or len(host_binding_verification_key) != 32)):
            raise OutcomeValidationError("host binding verification key is invalid")
        self.host_binding_verification_key = host_binding_verification_key
        self._clock = clock or (lambda: time.time_ns() // 1_000_000)

    # -- paths and low-level reads --------------------------------------

    @property
    def journal(self) -> Path:
        return self.directory / JOURNAL_NAME

    @property
    def lock_path(self) -> Path:
        return self.directory / LOCK_NAME

    def _now(self, now_ms: int | None) -> int:
        return self._clock() if now_ms is None else R.timestamp(now_ms, "now_ms")

    def _scan(self) -> _JournalScan:
        return _cached_read(self.journal, replay=False)[0]

    def _read_state(self) -> tuple[_JournalScan, S.OutcomeState]:
        """A shared, validated read snapshot; never mutate the state."""
        scan, state = _cached_read(self.journal)
        assert state is not None
        return scan, state

    def _load_complete_locked(self) -> tuple[_JournalScan, int]:
        scan = _scan_journal(self.journal)
        if not scan.torn_bytes:
            return scan, 0
        _truncate_locked(self.journal, scan.complete_bytes)
        recovered = _scan_journal(self.journal)
        return recovered, scan.torn_bytes

    def read_snapshot(self) -> S.OutcomeState:
        """The shared, validated read snapshot of the journal.

        Cheap to call repeatedly. The returned state is shared with other
        readers and must not be mutated; use :meth:`materialize` for a state
        the caller owns.
        """
        return self._read_state()[1]

    def materialize(self) -> S.OutcomeState:
        """Read the journal and return validated materialized state.

        The caller owns the returned state; it is replayed afresh from a
        validated scan.
        """
        return S.replay_records(self._scan().records)

    def recover(self) -> dict[str, Any]:
        """Truncate a torn tail and validate the complete journal.

        A malformed interior line or broken hash chain raises
        :class:`OutcomeIntegrityError`; nothing is silently discarded.
        """
        if not self.journal.exists():
            return {
                "state": "absent",
                "records": 0,
                "cursor": 0,
                "truncated_bytes": 0,
                "recovered": False,
                "path": self.journal.as_posix(),
            }
        with _locked(self.directory):
            scan, truncated = self._load_complete_locked()
            state = S.replay_records(scan.records)
        return {
            "state": "recovered" if truncated else "current",
            "records": len(scan.records),
            "cursor": state.cursor,
            "truncated_bytes": truncated,
            "recovered": bool(truncated),
            "path": self.journal.as_posix(),
        }

    def delta_head(self, intent_id: str | None = None) -> str | None:
        """Catch up the local Delta history after recovery or import without starting a worker."""
        from ozagia.integrations.ozma.outcome_delta import project
        with _locked(self.directory):
            scan = self._scan()
            if scan.torn_bytes:
                raise OutcomeStoreError('Recover the torn outcome journal before synchronizing OzmaDelta.')
            try:
                return project(self.directory, S.replay_records(scan.records).records, intent=intent_id)
            except (OSError, sqlite3.Error, ValueError) as exc:
                raise OutcomeStoreError(f'Cannot synchronize OzmaDelta: {exc}') from exc

    # -- write execution -------------------------------------------------

    def _request_matches(self, record: R.OutcomeRecord,
                         request_hash: str | None) -> bool:
        stored = record.payload.get("request_hash")
        return bool(request_hash and isinstance(stored, str)
                    and stored == request_hash)

    def _execute(self, build: Callable[[S.OutcomeState], Any], *,
                 idempotency_key: str | None = None,
                 request_hash: str | None = None,
                 precondition: Callable[[S.OutcomeState], None] | None = None,
                 now_ms: int | None = None) -> _WriteResult:
        moment = self._now(now_ms)
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        with _locked(self.directory):
            scan, truncated = self._load_complete_locked()
            state = S.replay_records(scan.records)
            if precondition is not None:
                precondition(state)
            if key is not None:
                existing = state.idempotency.get(key)
                if existing is not None:
                    if self._request_matches(existing, request_hash):
                        return _WriteResult([existing], True, state, truncated)
                    raise OutcomeConflictError(
                        f"idempotency key {key!r} is already used by a "
                        "different request")
            built = build(state)
            if built is None:
                pendings: list[_Pending] = []
            elif isinstance(built, _Pending):
                pendings = [built]
            else:
                pendings = list(built)
            if not pendings:
                return _WriteResult([], False, state, truncated)
            prepared: list[_Pending] = []
            for index, pending in enumerate(pendings):
                event = R.event_name(pending.event)
                if event not in R.EVENT_TYPES:
                    raise OutcomeUnsupportedError(
                        f"unknown outcome event {event!r}")
                intent_id = R.identifier(pending.intent_id, "intent_id")
                actor = R.text(
                    pending.actor, "actor", limit=R.MAX_ACTOR)
                assert actor is not None
                payload = R.canonical_payload(pending.payload)
                pending_hash = R.require_request_hash(payload)
                resolved_key = None
                if index == 0 and key is not None:
                    resolved_key = key
                elif pending.idempotency_key is not None:
                    resolved_key = R.idempotency_key(
                        pending.idempotency_key)
                else:
                    resolved_key = _auto_key(event, intent_id, payload)
                if pending.request_hash != pending_hash:
                    raise OutcomeValidationError(
                        "internal request fingerprint mismatch")
                prepared.append(_Pending(
                    event=event, intent_id=intent_id, payload=payload,
                    actor=actor, idempotency_key=resolved_key,
                    correlation_id=R.ref(
                        pending.correlation_id, "correlation_id",
                        required=False),
                    causation_id=R.ref(
                        pending.causation_id, "causation_id",
                        required=False),
                    request_hash=pending.request_hash))
            seen_keys: set[str] = set()
            for index, pending in enumerate(prepared):
                assert pending.idempotency_key is not None
                if pending.idempotency_key in seen_keys:
                    raise OutcomeConflictError(
                        "one request produced duplicate idempotency keys")
                seen_keys.add(pending.idempotency_key)
                existing = state.idempotency.get(pending.idempotency_key)
                if existing is not None:
                    if (index == 0
                            and self._request_matches(
                                existing, pending.request_hash)):
                        return _WriteResult(
                            [existing], True, state, truncated)
                    raise OutcomeConflictError(
                        f"idempotency key {pending.idempotency_key!r} is "
                        "already used by a different request")
            seq = state.cursor
            previous = (state.records[-1].record_hash
                        if state.records else None)
            new_records: list[R.OutcomeRecord] = []
            for pending in prepared:
                seq += 1
                record = R.make_record(
                    seq=seq, event=pending.event,
                    intent_id=pending.intent_id, actor=pending.actor,
                    timestamp=moment, payload=pending.payload,
                    idempotency_key=pending.idempotency_key or "",
                    prev_hash=previous,
                    correlation_id=pending.correlation_id,
                    causation_id=pending.causation_id)
                state.apply(record)
                new_records.append(record)
                previous = record.record_hash
            _append_locked(self.journal, new_records)
            # Journal commit wins. A crash here is recoverable from its validated prefix.
            from ozagia.integrations.ozma.outcome_delta import project
            try:
                project(self.directory, state.records)
            except (OSError, sqlite3.Error, ValueError) as exc:
                logging.getLogger(__name__).warning('Outcome committed; OzmaDelta catch-up required: %s', exc)
        return _WriteResult(new_records, False, state, truncated)

    # -- intent lifecycle ------------------------------------------------

    def submit_intent(
            self, requested_outcome: Any, *, criteria: Any = (),
            context_refs: Any = (), project_ref: Any = None,
            interpretation: Any = None, principal: Any = None,
            conversation_ref: Any = None, intent_id: Any = None,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        principal_value = R.text(principal or actor_value, "principal",
                                 limit=R.MAX_ACTOR)
        assert principal_value is not None
        requested = R.text(requested_outcome, "requested_outcome")
        assert requested is not None
        criteria_value = R.criteria_list(criteria)
        contexts = R.ref_list(context_refs)
        project = R.ref(project_ref, "project_ref", required=False)
        interpretation_value = R.detail_text(
            interpretation, "interpretation")
        conversation = R.ref(
            conversation_ref, "conversation_ref", required=False)
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        intent = _entity_id(intent_id, "intent", key)
        request = {
            "intent_id": intent,
            "requested_outcome": requested,
            "criteria": criteria_value,
            "context_refs": contexts,
            "project_ref": project,
            "interpretation": interpretation_value,
            "principal": principal_value,
            "conversation_ref": conversation,
        }
        fingerprint = _request_key(R.INTENT_SUBMITTED, intent, request)

        def build(state: S.OutcomeState) -> _Pending:
            payload = R.build_revision_payload(
                intent_id=intent, revision=1, parent=None,
                requested_outcome=requested, criteria=criteria_value,
                context_refs=contexts, project_ref=project,
                interpretation=interpretation_value, principal=principal_value,
                conversation_ref=conversation, reason="submitted",
                request_fingerprint=fingerprint)
            return _Pending(
                R.INTENT_SUBMITTED, intent, payload, actor_value, None,
                None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        materialized = result.state.intent(intent)
        revision = materialized.current_revision
        record = result.records[0]
        return {
            "intent_id": intent,
            "revision": revision.revision,
            "revision_hash": revision.revision_hash,
            "state": materialized.state,
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    def revise_intent(
            self, intent_id: str, requested_outcome: Any, *,
            criteria: Any = None, context_refs: Any = None,
            project_ref: Any = _INHERIT, interpretation: Any = _INHERIT,
            reason: Any = "steered", expected_revision: int | None = None,
            mark_stale: bool = True, actor: Any = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        requested = R.text(requested_outcome, "requested_outcome")
        assert requested is not None
        criteria_value = (None if criteria is None
                          else R.criteria_list(criteria))
        contexts = (None if context_refs is None
                    else R.ref_list(context_refs))
        inherit_project = project_ref is _INHERIT
        project = (None if inherit_project
                   else R.ref(project_ref, "project_ref", required=False))
        inherit_interpretation = interpretation is _INHERIT
        interpretation_value = (
            None if inherit_interpretation
            else R.detail_text(interpretation, "interpretation"))
        reason_value = R.text(reason, "reason", limit=R.MAX_SHORT)
        assert reason_value is not None
        expected = (None if expected_revision is None
                    else R.integer(expected_revision, "expected_revision",
                                   minimum=1))
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "requested_outcome": requested,
            "criteria": criteria_value,
            "context_refs": contexts,
            "inherit_project": inherit_project,
            "project_ref": project,
            "inherit_interpretation": inherit_interpretation,
            "interpretation": interpretation_value,
            "reason": reason_value,
            "expected_revision": expected,
        }
        fingerprint = _request_key(R.INTENT_REVISED, intent_value, request)

        def build(state: S.OutcomeState) -> list[_Pending]:
            materialized = state.intent(intent_value)
            if _unresolved_effects(state, intent_value):
                raise OutcomeTransitionError(
                    "an effect is in flight or unresolved; reconcile it before "
                    "revising the intent")
            if expected is not None and materialized.revision != expected:
                raise OutcomeStaleError(
                    f"intent is at revision {materialized.revision}, not "
                    f"{expected}")
            if materialized.state in R.TERMINAL_INTENT_STATES:
                raise OutcomeTransitionError(
                    f"intent is {materialized.state}; it cannot be revised")
            current = materialized.current_revision
            resolved_criteria = (current.criteria if criteria_value is None
                                 else criteria_value)
            resolved_contexts = (current.context_refs if contexts is None
                                 else contexts)
            resolved_project = (current.project_ref if inherit_project
                                else project)
            resolved_interpretation = (
                current.interpretation if inherit_interpretation
                else interpretation_value)
            payload = R.build_revision_payload(
                intent_id=intent_value, revision=current.revision + 1,
                parent=current.revision_hash,
                requested_outcome=requested,
                criteria=resolved_criteria, context_refs=resolved_contexts,
                project_ref=resolved_project,
                interpretation=resolved_interpretation,
                principal=actor_value,
                conversation_ref=materialized.conversation_ref,
                reason=reason_value, request_fingerprint=fingerprint)
            pending = [_Pending(
                R.INTENT_REVISED, intent_value, payload, actor_value, None,
                None, None, fingerprint)]
            if mark_stale:
                pending.extend(self._stale_pendings(
                    state, materialized, payload["revision_hash"],
                    reason_value, actor_value))
            return pending

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        primary = result.records[0]
        revision = R.IntentRevision.from_payload(
            primary.payload, record_id=primary.record_id,
            created_at=primary.timestamp)
        stale_work = [
            record.payload.get("work_id") for record in result.records
            if record.event == R.WORK_STALE
        ]
        return {
            "intent_id": intent_value,
            "revision": revision.revision,
            "revision_hash": revision.revision_hash,
            "parent": revision.parent,
            "state": result.state.intent(intent_value).state,
            "duplicate": result.duplicate,
            "stale_work": stale_work,
            "record_id": primary.record_id,
            "record": primary.to_dict(),
        }

    def _stale_pendings(self, state: S.OutcomeState, intent: S.IntentState,
                        revision_hash: str, reason: str,
                        actor: str) -> list[_Pending]:
        pending: list[_Pending] = []
        for item in state.work_for(intent.intent_id):
            if item.state != "queued":
                continue
            if item.revision_hash == revision_hash:
                continue
            fields = {
                "work_id": item.work_id,
                "from_state": "queued",
                "to_state": "stale",
                "reason": reason,
                "revision_ref": revision_hash,
            }
            fingerprint = _request_key(
                R.WORK_STALE, intent.intent_id, fields)
            payload = dict(fields)
            payload.update({
                "schema": R.WORK_TRANSITION_SCHEMA,
                "request_hash": fingerprint,
            })
            pending.append(_Pending(
                R.WORK_STALE, intent.intent_id, payload, actor, None,
                None, None, fingerprint))
        return pending

    def mark_queued_work_stale(
            self, intent_id: str, *, revision_hash: str | None = None,
            reason: Any = "intent revision changed", actor: Any = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        reason_value = R.text(reason, "reason", limit=R.MAX_SHORT)
        assert reason_value is not None
        target = (None if revision_hash is None
                  else R.text(revision_hash, "revision_hash", limit=64))
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "revision_hash": target,
            "reason": reason_value,
        }
        fingerprint = _request_key(R.WORK_STALE, intent_value, request)

        def build(state: S.OutcomeState) -> list[_Pending]:
            materialized = state.intent(intent_value)
            resolved = (materialized.revision_hash if target is None
                        else target)
            if resolved != materialized.revision_hash:
                raise OutcomeStaleError(
                    "queued work can only be staled against the current "
                    "revision")
            return self._stale_pendings(
                state, materialized, resolved, reason_value, actor_value)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        return {
            "intent_id": intent_value,
            "revision_hash": result.state.intent(intent_value).revision_hash,
            "duplicate": result.duplicate,
            "stale_work": [
                record.payload.get("work_id") for record in result.records
            ],
            "records": [record.to_dict() for record in result.records],
        }

    def transition_intent(
            self, intent_id: str, state_name: str, *,
            reason: Any = None, expected_state: str | None = None,
            outcome_ref: str | None = None, actor: Any = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        target = R.text(state_name, "state", limit=64)
        assert target is not None
        if target not in R.INTENT_STATES:
            raise OutcomeValidationError(
                f"intent state must be one of {R.INTENT_STATES}")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        reason_value = R.detail_text(reason, "reason")
        expected = (None if expected_state is None
                    else R.text(expected_state, "expected_state", limit=64))
        named_outcome = (None if outcome_ref is None
                         else R.ref(outcome_ref, "outcome_ref", required=False))
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "state": target,
            "reason": reason_value,
            "expected_state": expected,
            "outcome_ref": named_outcome,
        }
        fingerprint = _request_key(R.INTENT_TRANSITIONED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            if (target in R.TERMINAL_INTENT_STATES
                    and _unresolved_effects(state, intent_value)):
                raise OutcomeTransitionError(
                    "intent cannot be terminalized while an effect is "
                    "unresolved; reconcile the effect first")
            if expected is not None and materialized.state != expected:
                raise OutcomeStaleError(
                    f"intent is {materialized.state}, not {expected}")
            if target == materialized.state:
                raise OutcomeTransitionError(
                    f"intent is already {target}")
            allowed = R.INTENT_TRANSITIONS.get(materialized.state,
                                               frozenset())
            if target not in allowed:
                raise OutcomeTransitionError(
                    f"intent cannot move from {materialized.state} to "
                    f"{target}")
            resolved_outcome = named_outcome
            decision_ref = None
            if target == "satisfied":
                outcome, decision = state.resolve_satisfaction(
                    materialized, outcome_ref=named_outcome)
                resolved_outcome = outcome.record_id
                decision_ref = decision.record_id
            elif named_outcome is not None:
                named = state.outcomes.get(named_outcome)
                if named is None or named.intent_id != intent_value:
                    raise OutcomeNotFoundError(
                        f"outcome {named_outcome!r} does not exist")
            payload = {
                "schema": R.INTENT_TRANSITION_SCHEMA,
                "from_state": materialized.state,
                "to_state": target,
                "reason": reason_value,
                "outcome_ref": resolved_outcome,
                "decision_ref": decision_ref,
                "request_hash": fingerprint,
            }
            return _Pending(
                R.INTENT_TRANSITIONED, intent_value, payload, actor_value,
                None, None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        materialized = result.state.intent(intent_value)
        return {
            "intent_id": intent_value,
            "state": materialized.state,
            "previous_state": record.payload.get("from_state"),
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    def cancel_intent(self, intent_id: str, *, reason: Any = None,
                      actor: Any = None, idempotency_key: str | None = None,
                      now_ms: int | None = None) -> dict[str, Any]:
        return self.transition_intent(
            intent_id, "cancelled", reason=reason, actor=actor,
            idempotency_key=idempotency_key, now_ms=now_ms)

    # -- work and attempts ----------------------------------------------

    def add_work(
            self, intent_id: str, title: Any, *, kind: Any = "task",
            work_id: Any = None, revision_hash: str | None = None,
            project_ref: Any = _INHERIT,
            project_link_id: Any = None, context_refs: Any = (),
            details: Mapping[str, Any] | None = None,
            depends_on: Any = (), actor: Any = None,
            precondition: Callable[[S.OutcomeState], None] | None = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        title_value = R.text(title, "title", limit=R.MAX_SHORT)
        kind_value = R.text(kind, "kind", limit=R.MAX_SHORT)
        assert title_value is not None and kind_value is not None
        contexts = R.ref_list(context_refs, "context_refs")
        dependencies = R.ref_list(depends_on, "depends_on")
        dependencies = [R.identifier(value, "depends_on item")
                        for value in dependencies]
        details_value = R.canonical_payload(details or {}, "details")
        inherit_project = project_ref is _INHERIT
        project = (None if inherit_project
                   else R.ref(project_ref, "project_ref", required=False))
        requested_link = (None if project_link_id is None else
                          R.ref(project_link_id, "project_link_id"))
        target_revision = (None if revision_hash is None
                           else R._hash(revision_hash, "revision_hash"))
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        work = _entity_id(work_id, "work", key)
        request = {
            "intent_id": intent_value,
            "work_id": work,
            "title": title_value,
            "kind": kind_value,
            "revision_hash": target_revision,
            "inherit_project": inherit_project,
            "project_ref": project,
            "context_refs": contexts,
            "depends_on": dependencies,
            "details": details_value,
        }
        # Keep retries from clients predating explicit project-link selection
        # on their historical request fingerprint.
        if requested_link is not None:
            request["project_link_id"] = requested_link
        fingerprint = _request_key(R.WORK_ADDED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            if materialized.state in R.TERMINAL_INTENT_STATES:
                raise OutcomeTransitionError(
                    f"intent is {materialized.state}; work cannot be added")
            current = materialized.current_revision
            revision = (current if target_revision is None
                        else state.revision(intent_value, target_revision))
            if revision.revision_hash != current.revision_hash:
                raise OutcomeStaleError(
                    "new work must target the current intent revision")
            if work in dependencies:
                raise OutcomeValidationError(
                    "work item cannot depend on itself")
            for dependency_id in dependencies:
                dependency = state.work.get(dependency_id)
                if (dependency is None
                        or dependency.intent_id != intent_value):
                    raise OutcomeValidationError(
                        "work dependencies must name existing items in the "
                        "same intent")
                if dependency.revision_hash != revision.revision_hash:
                    raise OutcomeStaleError(
                        "work dependencies must use the same intent revision")
            resolved_project = (current.project_ref if inherit_project
                                else project)
            candidates = [link for link in state.project_links.values()
                          if link.intent_id == intent_value
                          and link.payload.get("project_id") == resolved_project]
            if requested_link is not None:
                selected_link = next(
                    (link for link in candidates
                     if link.payload.get("link_id") == requested_link), None)
                if selected_link is None:
                    raise OutcomeStaleError(
                        "project_link_id is not an active link for this project")
                resolved_link_id = requested_link
            elif len(candidates) == 1:
                resolved_link_id = R.ref(
                    candidates[0].payload.get("link_id"),
                    "project_link_id")
            elif len(candidates) > 1:
                raise OutcomeConflictError(
                    "multiple active links match this project; choose project_link_id")
            else:
                # Preserve unlinked project planning and historical callers.
                # Effects and worker replacement must fail closed when they
                # need a project scope and this field is absent.
                resolved_link_id = None
            payload = {
                "schema": R.WORK_SCHEMA,
                "work_id": work,
                "revision": revision.revision,
                "revision_hash": revision.revision_hash,
                "title": title_value,
                "kind": kind_value,
                "state": "queued",
                "project_ref": resolved_project,
                "project_link_id": resolved_link_id,
                "context_refs": contexts,
                "depends_on": dependencies,
                "details": details_value,
                "request_hash": fingerprint,
            }
            return _Pending(
                R.WORK_ADDED, intent_value, payload, actor_value, None,
                None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            precondition=precondition, now_ms=now_ms)
        item = result.state.work[work]
        return {
            "work_id": work,
            "intent_id": intent_value,
            "revision": item.revision,
            "revision_hash": item.revision_hash,
            "state": item.state,
            "depends_on": list(item.depends_on),
            "project_link_id": item.project_link_id,
            "duplicate": result.duplicate,
            "record_id": result.records[0].record_id,
            "record": result.records[0].to_dict(),
        }

    def set_workflow_graph(
            self, intent_id: str, nodes: Mapping[str, Any], edges: Any, *,
            actor: Any = None, idempotency_key: str | None = None,
            revision_hash: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Persist a validated typed work graph for the current revision.

        Nodes are keyed by existing work ID. Branch routing is declared in
        node descriptors and validated against the graph's typed edges.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        if not isinstance(nodes, Mapping):
            raise OutcomeValidationError("workflow nodes must be a mapping")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        expected_revision = (None if revision_hash is None else
                             R._hash(revision_hash, "revision_hash"))
        node_values = {
            R.identifier(work_id, "work_id"): W.validate_workflow_node(node)
            for work_id, node in nodes.items()
        }
        if not isinstance(edges, (list, tuple)):
            raise OutcomeValidationError("workflow edges must be a list")
        edge_values = sorted(
            (W.validate_workflow_edge(edge) for edge in edges),
            key=lambda edge: (
                edge["parent_id"], edge["child_id"], edge["edge_type"],
                edge.get("branch_outcome", "")))
        request = {"intent_id": intent_value, "nodes": node_values,
                   "edges": edge_values}
        if expected_revision is not None:
            request["revision_hash"] = expected_revision
        fingerprint = _request_key(R.WORKFLOW_GRAPH_SET, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            intent = state.intent(intent_value)
            if (expected_revision is not None
                    and expected_revision != intent.revision_hash):
                raise OutcomeStaleError(
                    "revision_hash does not match the current intent revision")
            if intent.state in R.TERMINAL_INTENT_STATES:
                raise OutcomeTransitionError(
                    f"intent is {intent.state}; workflow cannot be changed")
            items = [item for item in state.work_for(intent_value)
                     if item.revision_hash == intent.revision_hash]
            if set(node_values) != {item.work_id for item in items}:
                raise OutcomeValidationError(
                    "workflow nodes must describe every work item")
            graph = W.validate_workflow_graph(
                [{"work_id": item.work_id, "intent_id": intent_value,
                  "workflow_node": node_values[item.work_id]}
                 for item in items], edge_values, intent_id=intent_value)
            payload = {
                "schema": R.WORKFLOW_GRAPH_SCHEMA,
                "intent_id": intent_value,
                "revision_hash": intent.revision_hash,
                "nodes": {work_id: graph["nodes"][work_id]["workflow_node"]
                          for work_id in sorted(graph["nodes"])},
                "edges": graph["edges"],
                "request_hash": fingerprint,
            }
            return _Pending(
                R.WORKFLOW_GRAPH_SET, intent_value, payload, actor_value,
                None, None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        state = result.state
        graph_revision = state.workflow_revision_hash.get(intent_value)
        return {
            "intent_id": intent_value,
            "nodes": {item.work_id: item.workflow_node
                      for item in state.work_for(intent_value)
                      if item.revision_hash == graph_revision},
            "edges": list(state.workflow_edges.get(intent_value, [])),
            "duplicate": result.duplicate,
            "record_id": result.records[0].record_id,
            "record": result.records[0].to_dict(),
        }

    def queue_attempt(
            self, intent_id: str, work_id: str, *, attempt_id: Any = None,
            worker_ref: Any = None, assignment_ref: Any = None,
            baseline_ref: Any = None, lease_generation: Any = 1,
            lease_ref: Any = None, actor: Any = None,
            expected_revision_hash: str | None = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        work_value = R.identifier(work_id, "work_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        attempt = _entity_id(attempt_id, "attempt", key)
        worker = R.ref(worker_ref, "worker_ref", required=False)
        assignment = R.ref(assignment_ref, "assignment_ref", required=False)
        baseline = R.ref(baseline_ref, "baseline_ref", required=False)
        lease = R.lease_generation(lease_generation)
        lease_ref_value = R.ref(lease_ref, "lease_ref", required=False)
        expected_revision = (None if expected_revision_hash is None else
                             R._hash(expected_revision_hash,
                                     "expected_revision_hash"))
        request = {
            "intent_id": intent_value,
            "work_id": work_value,
            "attempt_id": attempt,
            "worker_ref": worker,
            "assignment_ref": assignment,
            "baseline_ref": baseline,
            "lease_generation": lease,
            "lease_ref": lease_ref_value,
        }
        if expected_revision is not None:
            request["expected_revision_hash"] = expected_revision
        fingerprint = _request_key(R.ATTEMPT_QUEUED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            from .portable_checkpoint import remote_fence_pending
            if remote_fence_pending(state, intent_value):
                raise OutcomeTransitionError(
                    "attempt queue is blocked until the pending SSH handoff is completed")
            if (expected_revision is not None
                    and materialized.current_revision.revision_hash
                    != expected_revision):
                raise OutcomeStaleError(
                    "attempt queue revision is no longer current")
            item = _work(state, intent_value, work_value)
            if is_paired_study_version(item.details.get("study_protocol_version")):
                raise OutcomeTransitionError(
                    "v4 study attempts must use the atomic start claim")
            S._check_claimable(state, materialized, item)
            if any(other.work_id == work_value
                   and other.state in ("queued", "running")
                   for other in state.attempts.values()):
                raise OutcomeTransitionError(
                    "another attempt is already active for this work item")
            revision = materialized.current_revision
            payload = {
                "schema": R.ATTEMPT_SCHEMA,
                "attempt_id": attempt,
                "work_id": work_value,
                "revision": revision.revision,
                "revision_hash": revision.revision_hash,
                "project_link_id": item.project_link_id,
                "state": "queued",
                "outcome": None,
                "worker_ref": worker,
                "assignment_ref": assignment,
                "baseline_ref": baseline,
                "lease_generation": lease,
                "lease_ref": lease_ref_value,
                "request_hash": fingerprint,
            }
            return _Pending(
                R.ATTEMPT_QUEUED, intent_value, payload, actor_value, None,
                None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        item = result.state.attempts[attempt]
        return _attempt_result(item, result, intent_value)

    def select_workflow_branch(
            self, intent_id: str, branch_id: str, outcome: str, *,
            decision_ref: str, actor: Any = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Record a branch choice bound to an approved current-revision gate.

        The selection event derives all selected and skipped children from the
        persisted graph. It does not accept a principal claim; the existing
        journaled decision is the local approval record, and ``actor`` remains
        audit metadata.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        branch_value = R.identifier(branch_id, "branch_id")
        outcome_value = R.identifier(outcome, "outcome")
        decision_value = R.ref(decision_ref, "decision_ref")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "branch_id": branch_value,
            "outcome": outcome_value,
            "decision_ref": decision_value,
        }
        fingerprint = _request_key(
            R.WORKFLOW_BRANCH_SELECTED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            intent = state.intent(intent_value)
            branch = _work(state, intent_value, branch_value)
            if (branch.workflow_node is None
                    or branch.workflow_node.get("node_type") != "branch"):
                raise OutcomeValidationError("work item is not a branch node")
            selected = W.selected_branch_children(
                branch.workflow_node, outcome_value)
            skipped = S._branch_children_skipped_after_selection(
                state, branch_value, outcome_value)
            decision = state.decisions.get(decision_value)
            if decision is None or decision.intent_id != intent_value:
                raise OutcomeNotFoundError("branch decision does not exist")
            gate_id = R.identifier(decision.payload.get("gate_id"), "gate_id")
            payload = {
                "schema": R.WORKFLOW_BRANCH_SELECTION_SCHEMA,
                "branch_id": branch_value,
                "outcome": outcome_value,
                "revision_hash": intent.revision_hash,
                "selected_children": selected,
                "skipped_children": skipped,
                "gate_id": gate_id,
                "decision_ref": decision_value,
                "request_hash": fingerprint,
            }
            return _Pending(
                R.WORKFLOW_BRANCH_SELECTED, intent_value, payload,
                actor_value, None, None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "branch_id": branch_value,
            "outcome": outcome_value,
            "selected_children": list(
                record.payload["selected_children"]),
            "skipped_children": list(record.payload["skipped_children"]),
            "decision_ref": decision_value,
            "selection_ref": record.record_id,
            "duplicate": result.duplicate,
            "record": record.to_dict(),
        }

    def start_attempt(
            self, intent_id: str, work_id: str, *, attempt_id: Any = None,
            worker_ref: Any = None, assignment_ref: Any = None,
            baseline_ref: Any = None, lease_generation: Any = None,
            lease_ref: Any = None, expertise_ids: Any = (), actor: Any = None,
            quota_reservation_id: str | None = None,
            revision_hash: str | None = None,
            study_claim: Mapping[str, Any] | None = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        work_value = R.identifier(work_id, "work_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        attempt = _entity_id(attempt_id, "attempt", key)
        worker = R.ref(worker_ref, "worker_ref", required=False)
        assignment = R.ref(assignment_ref, "assignment_ref", required=False)
        baseline = R.ref(baseline_ref, "baseline_ref", required=False)
        lease = (None if lease_generation is None
                 else R.lease_generation(lease_generation))
        lease_ref_value = R.ref(lease_ref, "lease_ref", required=False)
        requested_expertise = R.ref_list(expertise_ids, "expertise_ids")
        if len(requested_expertise) != len(set(requested_expertise)):
            raise OutcomeValidationError("expertise_ids must be unique")
        quota_reservation = (None if quota_reservation_id is None else
                             R.identifier(quota_reservation_id,
                                          "quota_reservation_id"))
        expected_revision = (None if revision_hash is None else
                             R._hash(revision_hash, "revision_hash"))
        moment = self._now(now_ms)
        request = {
            "intent_id": intent_value,
            "work_id": work_value,
            "attempt_id": attempt,
            "worker_ref": worker,
            "assignment_ref": assignment,
            "baseline_ref": baseline,
            "lease_generation": lease,
            "lease_ref": lease_ref_value,
            "expertise_ids": requested_expertise,
        }
        if quota_reservation is not None:
            request["quota_reservation_id"] = quota_reservation
        normalized_study_claim = (dict(study_claim)
                                  if study_claim is not None else None)
        if normalized_study_claim is not None:
            request["study_claim"] = normalized_study_claim
        fingerprint = _request_key(R.ATTEMPT_STARTED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            item = _work(state, intent_value, work_value)
            study_request = None
            if is_paired_study_version(item.details.get("study_protocol_version")):
                if study_claim is None:
                    raise OutcomeTransitionError(
                        "v4 study work must start through its atomic study claim")
                study_request = _validate_v4_study_claim(
                    self, state, intent_value, item, study_claim)
                expected_expertise = (["resume-canonical-state"]
                                      if item.details.get("phase") == "phase2"
                                      and item.details.get("condition") == "expertise"
                                      else [])
                if requested_expertise != expected_expertise:
                    raise OutcomeTransitionError(
                        "v4 condition requires an exact expertise pin set")
                if expected_expertise:
                    registration_evidence = state.evidence[
                        study_claim["registration_evidence_ref"]]
                    registration_commit = json.loads(
                        registration_evidence.payload["detail"])
                    registration = json.loads(_study_artifact(
                        self,
                        f"study/sha256/{registration_commit['registration_artifact_sha256']}",
                        registration_commit["registration_artifact_sha256"],
                        max_bytes=(MAX_V5_OUTPUT_BYTES
                                   if item.details.get("study_protocol_version") in {5, 6, 7}
                                   else None)))
            elif study_claim is not None:
                raise OutcomeValidationError(
                    "study claim was supplied for non-v4 work")
            S._check_claimable(state, materialized, item)
            from .quota import validate_attempt_reservation
            selected_quota_reservation = validate_attempt_reservation(
                state, intent_id=intent_value, work_id=work_value,
                revision_hash=materialized.revision_hash, at_ms=moment,
                reservation_id=quota_reservation,
                work_last_seq=item.last_seq)
            if S._has_unresolved_effect(state, intent_value, work_value):
                raise OutcomeTransitionError(
                    "work has an unresolved effect; reconcile it before starting")
            from .expertise import resolve_attempt_pins
            expertise_pins = resolve_attempt_pins(
                state, intent_value, work_value, requested_expertise)
            if (is_paired_study_version(item.details.get("study_protocol_version"))
                    and item.details.get("phase") == "phase2"
                    and item.details.get("condition") == "expertise"):
                try:
                    fit = _validate_v4_expertise_task_fit(
                        state, intent_id=intent_value,
                        revision_hash=materialized.revision_hash,
                        registration=registration,
                        case_token=item.details["case_token"],
                        pins=expertise_pins)
                    fit_detail = json.loads(
                        fit["review"].payload.get("detail") or "{}")
                    review_digest = fit_detail["review_report_sha256"]
                    review_bytes = _study_artifact(
                        self, f"study/sha256/{review_digest}", review_digest,
                        max_bytes=(MAX_V5_OUTPUT_BYTES
                                   if registration["protocol_version"] in {5, 6, 7} else None))
                    review = json.loads(review_bytes.decode("utf-8", errors="strict"))
                    if (review.get("verdict") != "pass"
                            or review.get("phase2_prompt_sha256") != {
                                row["case_token"]: row["prompt_sha256"]
                                for row in registration["planned_works"]
                                if row["phase"] == "phase2"}
                            or not isinstance(review.get("criteria"), list)
                            or not review["criteria"]
                            or any(item.get("verdict") != "pass"
                                   for item in review["criteria"])):
                        raise ValueError("task-fit report content differs from its evidence")
                    if (registration["protocol_version"] in {5, 6, 7}
                            and (review.get("protocol_version") != registration["protocol_version"]
                                 or review.get("static_manifest_sha256")
                                 != registration["static_manifest_sha256"])):
                        raise ValueError("task-fit report does not bind the v5 package")
                except (KeyError, TypeError, UnicodeDecodeError,
                        json.JSONDecodeError, ValueError) as exc:
                    raise OutcomeTransitionError(
                        f"v4 expertise task-fit review is invalid: {exc}") from None
            pin_records = [
                record for record in state.records
                if record.event == R.EVENT_APPENDED
                and record.payload.get("kind") in {
                    "dev_manager.work_bound", "dev_manager.work_pinned"}
                and record.intent_id == intent_value
                and record.payload.get("data", {}).get("pin", {}).get("work_id")
                == work_value]
            pinned_work = bool(pin_records)
            if pinned_work:
                latest_pin = max(pin_records, key=lambda record: record.seq)
                if baseline != latest_pin.record_id:
                    raise OutcomeStaleError(
                        "the latest journaled host work pin is required")
                pin_record = next(
                    (record for record in pin_records
                     if record.record_id == baseline),
                    None)
                pin_data = (pin_record.payload.get("data", {})
                            if pin_record is not None else {})
                pin = pin_data.get("pin", {})
                if (pin_record is None
                        or pin.get("intent_id") != intent_value
                        or pin.get("revision_hash") != materialized.revision_hash
                        or pin.get("work_id") != work_value
                        or pin.get("attempt_id") != attempt):
                    raise OutcomeStaleError(
                        "host work pin is missing or no longer current")
                if self.host_binding_verification_key is None:
                    raise OutcomeStaleError(
                        "host work pin verifier is not configured")
                signed_binding = _verify_pinned_envelope(
                    pin_data.get("signed_envelope"), intent_value,
                    self.host_binding_verification_key, self._now(now_ms))
                inner = signed_binding.get("work_item", {})
                workspace = signed_binding.get("workspace", {})
                project = signed_binding.get("project", {})
                signed_fields = {
                    "task_id": inner.get("task_id"),
                    "work_id": inner.get("work_id"),
                    "attempt_id": inner.get("attempt_id"),
                    "revision_hash": inner.get("revision_hash"),
                    "project_id": project.get("project_id"),
                    "workspace_id": workspace.get("workspace_id"),
                    "component_id": workspace.get("component_id"),
                    "repository_id": workspace.get("repository_id"),
                    "repository_revision": workspace.get("repository_revision"),
                }
                for field, value in signed_fields.items():
                    if pin.get(field) != value:
                        raise OutcomeStaleError(
                            "host work pin does not match signed binding")
            if pinned_work and baseline is None:
                raise OutcomeStaleError(
                    "a journaled host work pin is required to start this work")
            existing = state.attempts.get(attempt)
            if existing is not None:
                if existing.state != "queued":
                    raise OutcomeTransitionError(
                        f"attempt {attempt!r} is {existing.state}; it cannot "
                        "start again")
                if existing.work_id != work_value:
                    raise OutcomeValidationError(
                        "the queued attempt belongs to another work item")
                previous_state = "queued"
                worker_value = worker if worker is not None else existing.worker_ref
                assignment_value = (assignment if assignment is not None
                                    else existing.assignment_ref)
                baseline_value = (baseline if baseline is not None
                                  else existing.baseline_ref)
                generation = (lease if lease is not None
                              else existing.lease_generation)
                lease_value = (lease_ref_value if lease_ref_value is not None
                               else existing.lease_ref)
                if any(other.attempt_id != attempt
                       and other.work_id == work_value
                       and other.state == "running"
                       for other in state.attempts.values()):
                    raise OutcomeTransitionError(
                        "another attempt is already running for this work item")
            else:
                if any(other.work_id == work_value
                       and other.state in ("queued", "running")
                       for other in state.attempts.values()):
                    raise OutcomeTransitionError(
                        "another attempt is already active for this work item")
                previous_state = None
                worker_value = worker
                assignment_value = assignment
                baseline_value = baseline
                generation = lease if lease is not None else 1
                lease_value = lease_ref_value
            revision = materialized.current_revision
            payload = {
                "schema": R.ATTEMPT_SCHEMA,
                "attempt_id": attempt,
                "work_id": work_value,
                "revision": revision.revision,
                "revision_hash": revision.revision_hash,
                "project_link_id": item.project_link_id,
                "state": "running",
                "previous_state": previous_state,
                "outcome": None,
                "worker_ref": worker_value,
                "assignment_ref": assignment_value,
                "baseline_ref": baseline_value,
                "lease_generation": generation,
                "lease_ref": lease_value,
                "expertise_pins": expertise_pins,
                "quota_enforcement_checked": True,
                "request_hash": fingerprint,
            }
            if selected_quota_reservation is not None:
                payload["quota_reservation_id"] = selected_quota_reservation
            if normalized_study_claim is not None:
                payload["study_claim"] = normalized_study_claim
            if study_request is not None:
                payload["study_request"] = study_request
            return _Pending(
                R.ATTEMPT_STARTED, intent_value, payload, actor_value, None,
                None, None, fingerprint)

        def check_revision(state: S.OutcomeState) -> None:
            if (expected_revision is not None
                    and state.intent(intent_value).revision_hash
                    != expected_revision):
                raise OutcomeStaleError(
                    "revision hash does not match the current intent revision")

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            precondition=check_revision, now_ms=moment)
        item = result.state.attempts[attempt]
        return _attempt_result(item, result, intent_value)

    def finish_attempt(self, intent_id: str, attempt_id: str, outcome: str, *,
                       detail: Any = None, evidence_refs: Any = (),
                       lease_generation: Any = None, actor: Any = None,
                       require_current_evidence: bool = False,
                       idempotency_key: str | None = None,
                       now_ms: int | None = None) -> dict[str, Any]:
        """Finish an ordinary attempt through the public generic surface."""
        return self._finish_attempt(
            intent_id, attempt_id, outcome, detail=detail,
            evidence_refs=evidence_refs, lease_generation=lease_generation,
            actor=actor, require_current_evidence=require_current_evidence,
            idempotency_key=idempotency_key, now_ms=now_ms)

    def finish_v5_study_attempt(
            self, intent_id: str, attempt_id: str, outcome: str, *,
            evidence_ref: str, native_dispatch_receipt: Mapping[str, Any],
            idempotency_key: str) -> dict[str, Any]:
        """Internal controller surface for receipt-bound v5 study completion."""
        return self.finish_paired_study_attempt(
            intent_id, attempt_id, outcome, evidence_ref=evidence_ref,
            native_dispatch_receipt=native_dispatch_receipt,
            idempotency_key=idempotency_key)

    def finish_paired_study_attempt(
            self, intent_id: str, attempt_id: str, outcome: str, *,
            evidence_ref: str, native_dispatch_receipt: Mapping[str, Any],
            idempotency_key: str) -> dict[str, Any]:
        """Internal controller surface for receipt-bound v5/v6 completion."""
        if not isinstance(native_dispatch_receipt, Mapping):
            raise OutcomeValidationError("paired-study completion requires a native receipt")
        return self._finish_attempt(
            intent_id, attempt_id, outcome, evidence_refs=[evidence_ref],
            _native_dispatch_receipt=native_dispatch_receipt,
            idempotency_key=idempotency_key)

    def _finish_attempt(
            self, intent_id: str, attempt_id: str, outcome: str, *,
            detail: Any = None, evidence_refs: Any = (),
            _native_dispatch_receipt: Mapping[str, Any] | None = None,
            lease_generation: Any = None, actor: Any = None,
            require_current_evidence: bool = False,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        attempt = R.identifier(attempt_id, "attempt_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        outcome_value = R.text(outcome, "outcome", limit=64)
        if outcome_value not in R.ATTEMPT_OUTCOMES:
            raise OutcomeValidationError(
                f"attempt outcome must be one of {R.ATTEMPT_OUTCOMES}")
        detail_value = R.detail_text(detail, "detail")
        evidence = R.ref_list(
            evidence_refs, "evidence_refs", limit=R.MAX_EVIDENCE_REFS)
        if not isinstance(require_current_evidence, bool):
            raise OutcomeValidationError(
                "require_current_evidence must be a boolean")
        if require_current_evidence and outcome_value != "succeeded":
            raise OutcomeValidationError(
                "current evidence is required only for a succeeded attempt")
        lease = (None if lease_generation is None
                 else R.lease_generation(lease_generation))
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "attempt_id": attempt,
            "outcome": outcome_value,
            "detail": detail_value,
            "evidence_refs": evidence,
            "lease_generation": lease,
        }
        if _native_dispatch_receipt is not None:
            request["native_dispatch_receipt"] = dict(_native_dispatch_receipt)
        # Preserve the historical fingerprint for existing callers. Opt-in
        # evidence-gated finish requests bind the enforcement mode into the
        # idempotency digest.
        if require_current_evidence:
            request["require_current_evidence"] = True
        fingerprint = _request_key(R.ATTEMPT_FINISHED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            intent = state.intent(intent_value)
            item = state.attempts.get(attempt)
            if item is None or item.intent_id != intent_value:
                raise OutcomeNotFoundError(
                    f"attempt {attempt!r} does not exist")
            if state.work[item.work_id].details.get("study_protocol_version") in {5, 6, 7}:
                if _native_dispatch_receipt is None:
                    raise OutcomeTransitionError("v5 study attempts require a native dispatch receipt")
                if not isinstance(_native_dispatch_receipt, Mapping):
                    raise OutcomeValidationError("v5 native dispatch receipt must be an object")
                if (set(_native_dispatch_receipt) != {
                        "schema", "protocol_version", "registration_evidence_ref",
                        "request_envelope_sha256", "request_body_sha256", "outcome",
                        "evidence_ref", "artifact_digest"}
                        or _native_dispatch_receipt.get("outcome") != outcome_value
                        or evidence != [_native_dispatch_receipt.get("evidence_ref")]):
                    raise OutcomeValidationError("v5 native dispatch receipt does not match finish request")
                if outcome_value == "succeeded":
                    digest = R._hash(_native_dispatch_receipt.get("artifact_digest"),
                                     "artifact_digest")
                    artifact = _study_artifact(
                        self, f"study/sha256/{digest}", digest,
                        max_bytes=MAX_V5_OUTPUT_BYTES)
                    try:
                        decoded = artifact.decode("utf-8", errors="strict")
                    except UnicodeDecodeError:
                        raise OutcomeIntegrityError("v5 successful output is not UTF-8") from None
                    if not decoded.strip():
                        raise OutcomeIntegrityError("v5 successful output artifact is empty")
                    if item.revision_hash != intent.current_revision.revision_hash:
                        raise OutcomeStaleError("v5 success is not on the current study revision")
            elif _native_dispatch_receipt is not None:
                raise OutcomeTransitionError(
                    "native dispatch receipts are reserved for v5 study attempts")
            if (require_current_evidence
                    and item.revision_hash != intent.current_revision.revision_hash):
                raise OutcomeStaleError(
                    "succeeded attempt is not on the current intent revision")
            if item.state != "running":
                raise OutcomeTransitionError(
                    f"attempt {attempt!r} is {item.state}; only a running "
                    "attempt can finish")
            from .portable_checkpoint import remote_fence_pending
            if remote_fence_pending(state, intent_value, attempt):
                raise OutcomeTransitionError(
                    "attempt cannot finish while its remote lease fence is pending")
            if any(request.intent_id == intent_value
                   and request.payload.get("attempt_id") == attempt
                   and request.payload.get("status") == "pending"
                   for request in state.cancellation_requests.values()):
                raise OutcomeTransitionError(
                    "attempt cannot finish while its cancellation request is pending")
            if require_current_evidence:
                if not evidence:
                    raise OutcomeValidationError(
                        "succeeded outcome requires current-revision evidence refs")
                for evidence_ref in evidence:
                    source = state.evidence.get(evidence_ref)
                    if source is None or source.intent_id != intent_value:
                        raise OutcomeNotFoundError(
                            "succeeded outcome evidence ref does not resolve "
                            "to same-intent evidence")
                    if (source.payload.get("revision_hash")
                            != intent.current_revision.revision_hash
                            or source.payload.get("freshness") != "current"):
                        raise OutcomeStaleError(
                            "succeeded outcome evidence is stale or not current")
            has_replacement = any(
                prior.intent_id == intent_value
                and prior.event == R.EVENT_APPENDED
                and prior.payload.get("kind") == "assignment.worker_replaced"
                and prior.payload.get("data", {}).get("attempt_id") == attempt
                for prior in state.records)
            if has_replacement and lease is None:
                raise OutcomeStaleError(
                    "replacement attempts must finish with their lease generation")
            unresolved = _unresolved_effects(
                state, intent_value, attempt_id=attempt)
            host_unresolved = _unresolved_effects(
                state, intent_value, attempt_id=attempt,
                actor="dev_manager_adapter")
            if outcome_value == "succeeded" and unresolved or host_unresolved:
                raise OutcomeTransitionError(
                    "an effect is in flight or unresolved; reconcile it before "
                    "finishing the attempt")
            if lease is not None and lease != item.lease_generation:
                raise OutcomeStaleError(
                    "the lease generation does not match the running attempt")
            payload = {
                "schema": R.ATTEMPT_SCHEMA,
                "attempt_id": attempt,
                "work_id": item.work_id,
                "revision": item.revision,
                "revision_hash": item.revision_hash,
                "state": "terminal",
                "outcome": outcome_value,
                "detail": detail_value,
                "evidence_refs": evidence,
                "lease_generation": item.lease_generation,
                "request_hash": fingerprint,
            }
            if _native_dispatch_receipt is not None:
                payload["native_dispatch_receipt"] = dict(_native_dispatch_receipt)
            return _Pending(
                R.ATTEMPT_FINISHED, intent_value, payload, actor_value, None,
                None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        item = result.state.attempts[attempt]
        return _attempt_result(item, result, intent_value)

    def commit_study_registration(
            self, registration: Any, *, actor: Any = None,
            approval_reference: Any,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Append the final study registration after all six works exist."""
        if not isinstance(registration, dict):
            raise OutcomeValidationError("study registration must be an object")
        study_id = R.identifier(registration.get("study_id"), "study_id")
        if not is_paired_study_version(registration.get("protocol_version")):
            raise OutcomeValidationError("unsupported Stage 3 paired-study registration version")
        version = registration["protocol_version"]
        owner = R.identifier(registration.get("registration_intent_id"),
                             "registration_intent_id")
        manifest = R._hash(registration.get("static_manifest_sha256"),
                           "static_manifest_sha256")
        package, _settings = _validate_v4_static_package(
            self.root, manifest, protocol_version=version)
        _validate_v4_registration(registration, package)
        if version == 5:
            _validate_stage3_v5_exact_review(
                self, self.materialize(), registration, actor=actor or self.actor)
        elif version == 6:
            _validate_stage3_v6_exact_review(
                self, self.materialize(), registration, actor=actor or self.actor)
        elif version == 7:
            _validate_stage3_v7_exact_review(
                self, self.materialize(), registration, actor=actor or self.actor)
        planned = registration.get("planned_works")
        if not isinstance(planned, list) or len(planned) != 6:
            raise OutcomeValidationError("study registration must enumerate six planned works")
        canonical_detail = json.dumps(registration, sort_keys=True,
                                      separators=(",", ":"),
                                      ensure_ascii=False)
        artifact_bytes = canonical_detail.encode("utf-8")
        artifact_digest = hashlib.sha256(artifact_bytes).hexdigest()
        artifact_ref = f"study/sha256/{artifact_digest}"
        artifact_path = self.directory / artifact_ref
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        if artifact_path.exists():
            if _study_artifact(
                    self, artifact_ref, artifact_digest,
                    max_bytes=len(artifact_bytes)) != artifact_bytes:
                raise OutcomeIntegrityError("study registration artifact is corrupt")
        else:
            with artifact_path.open("xb") as stream:
                stream.write(artifact_bytes)
                stream.flush()
                os.fsync(stream.fileno())
        compact_registration = {
            "study_id": study_id, "static_manifest_sha256": manifest,
            "status": "committed", "registration_artifact_sha256": artifact_digest,
            "planned_works": [
                {key: row[key] for key in ("intent_id", "work_id", "revision_hash",
                                            "case_token", "phase", "condition")}
                for row in planned],
            "condition_order_by_case": registration.get("condition_order_by_case"),
            "neutral_label_by_case": registration.get("neutral_label_by_case"),
        }
        detail_value = R.detail_text(json.dumps(
            compact_registration, sort_keys=True, separators=(",", ":")),
            "detail")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        approval_value = R.text(approval_reference, "approval_reference", limit=500)
        assert approval_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {"intent_id": owner, "study_id": study_id,
                   "static_manifest_sha256": manifest,
                   "registration_artifact_sha256": artifact_digest,
                   "approval_reference": approval_value,
                   "detail": detail_value}
        fingerprint = _request_key(R.STUDY_REGISTRATION_COMMITTED, owner, request)

        def build(state: S.OutcomeState) -> _Pending:
            package, _settings = _validate_v4_static_package(
                self.root, manifest, protocol_version=version)
            _validate_v4_registration(registration, package)
            owner_state = state.intent(owner)
            if version == 5:
                _validate_stage3_v5_exact_review(
                    self, state, registration, actor=actor or self.actor)
            elif version == 6:
                _validate_stage3_v6_exact_review(
                    self, state, registration, actor=actor or self.actor)
            elif version == 7:
                _validate_stage3_v7_exact_review(
                    self, state, registration, actor=actor or self.actor)
            if registration.get("registration_intent_revision_hash") != owner_state.revision_hash:
                raise OutcomeStaleError("study registration owner revision is stale")
            identities: set[str] = set()
            roles: set[tuple[str, str, str]] = set()
            for row in planned:
                if not isinstance(row, dict):
                    raise OutcomeValidationError("planned study work row is malformed")
                target_intent_id = R.identifier(row.get("intent_id"), "intent_id")
                work_id = R.identifier(row.get("work_id"), "work_id")
                revision_hash = R._hash(row.get("revision_hash"), "revision_hash")
                case_token = R.text(row.get("case_token"), "case_token", limit=32)
                phase = R.text(row.get("phase"), "phase", limit=32)
                condition = R.text(row.get("condition"), "condition", limit=32)
                prompt_hash = R._hash(row.get("prompt_sha256"), "prompt_sha256")
                intent = state.intent(target_intent_id)
                work = state.work.get(work_id)
                if (work is None or work.intent_id != target_intent_id
                        or intent.revision_hash != revision_hash
                        or work.revision_hash != revision_hash or work.state != "queued"):
                    raise OutcomeStaleError("planned study work is missing, stale, or not queued")
                if any(attempt.intent_id == target_intent_id
                       and attempt.work_id == work_id
                       for attempt in state.attempts.values()):
                    raise OutcomeTransitionError("study registration cannot commit after an attempt exists")
                details = work.details
                if (details.get("study_id") != study_id
                        or type(details.get("study_protocol_version")) is not int
                        or details["study_protocol_version"] != version
                        or details.get("case_token") != case_token
                        or details.get("phase") != phase
                        or details.get("condition") != condition
                        or details.get("frozen_prompt_sha256") != prompt_hash):
                    raise OutcomeTransitionError("planned work metadata differs from registration")
                identity = work_id
                role = (case_token, phase, condition)
                if identity in identities or role in roles:
                    raise OutcomeValidationError("study registration repeats a work or role")
                identities.add(identity)
                roles.add(role)
            expected_roles = {
                (case, "phase1", "source") for case in ("CASE_A", "CASE_B")
            } | {
                (case, "phase2", condition)
                for case in ("CASE_A", "CASE_B")
                for condition in ("baseline", "expertise")
            }
            if roles != expected_roles:
                raise OutcomeValidationError("study registration does not cover the six required roles")
            if study_id in state.study_registrations:
                raise OutcomeConflictError(
                    "a v4 registration already exists for this study ID")
            payload = {
                "schema": R.STUDY_REGISTRATION_SCHEMA,
                "registration": registration,
                "registration_artifact_sha256": artifact_digest,
                "registration_artifact_ref": artifact_ref,
                "approval_reference": approval_value,
                "evidence_id": f"{study_id}-registration-commit",
                "source": "study_registration_committed",
                "artifact_digest": artifact_digest,
                "method": f"stage3_v{version}_registration_commit",
                "coverage": "static_preregistration",
                "freshness": "current", "refs": [artifact_ref],
                "detail": detail_value,
                "revision_hash": owner_state.revision_hash,
                "request_hash": fingerprint,
            }
            return _Pending(R.STUDY_REGISTRATION_COMMITTED, owner, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        return {"study_id": study_id, "registration_evidence_ref": result.records[0].record_id,
                "duplicate": result.duplicate}

    def commit_study_packet_release(
            self, *, registration_ref: Any, case_token: Any,
            manifest_bytes: bytes, archive_bytes: bytes | None,
            controller_outcomes: Any,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Pin an exact blinded packet after all six registered works terminate."""
        registration_ref_value = R.ref(registration_ref, "registration_ref")
        case = R.text(case_token, "case_token", limit=32)
        if case not in {"CASE_A", "CASE_B"}:
            raise OutcomeValidationError("invalid study packet case")
        if not isinstance(manifest_bytes, bytes) or not manifest_bytes:
            raise OutcomeValidationError("packet manifest bytes are required")
        if len(manifest_bytes) > MAX_V5_OUTPUT_BYTES:
            raise OutcomeValidationError("packet manifest exceeds its byte cap")
        if archive_bytes is not None and len(archive_bytes) > MAX_V5_PACKET_BYTES:
            raise OutcomeValidationError("packet archive exceeds its byte cap")
        manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
        manifest_ref = f"study/sha256/{manifest_digest}"
        manifest_path = self.directory / manifest_ref
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        if not manifest_path.exists():
            with manifest_path.open("xb") as stream:
                stream.write(manifest_bytes)
                stream.flush()
                os.fsync(stream.fileno())
        elif _study_artifact(
                self, manifest_ref, manifest_digest,
                max_bytes=len(manifest_bytes)) != manifest_bytes:
            raise OutcomeIntegrityError("packet manifest artifact is corrupt")
        archive_digest = hashlib.sha256(archive_bytes).hexdigest() if archive_bytes else None
        archive_ref = f"study/sha256/{archive_digest}" if archive_digest else None
        if archive_bytes is not None:
            archive_path = self.directory / archive_ref
            if not archive_path.exists():
                with archive_path.open("xb") as stream:
                    stream.write(archive_bytes)
                    stream.flush()
                    os.fsync(stream.fileno())
            elif _study_artifact(
                    self, archive_ref, archive_digest,
                    max_bytes=len(archive_bytes)) != archive_bytes:
                raise OutcomeIntegrityError("packet archive artifact is corrupt")
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise OutcomeValidationError("packet manifest bytes are malformed") from None
        if (manifest.get("case_token") != case
                or manifest.get("packet_status") not in {"no_answers", "ready_to_score"}
                or set(manifest) != {"schema_version", "case_token", "packet_status",
                                     "rubric_file", "rubric_sha256", "answers",
                                     "condition_key_included",
                                     "controller_dispositions_included", "blinding_caveat"}
                or manifest.get("schema_version") != "1.0"
                or manifest.get("condition_key_included") is not False
                or manifest.get("controller_dispositions_included") is not False
                or not isinstance(manifest.get("blinding_caveat"), str)
                or not manifest["blinding_caveat"].strip()
                or not isinstance(manifest.get("answers"), list)
                or (manifest["packet_status"] == "no_answers" and manifest["answers"])
                or (manifest["packet_status"] == "ready_to_score"
                    and not 1 <= len(manifest["answers"]) <= 2)):
            raise OutcomeValidationError("packet manifest identity/status is malformed")
        owner_state = self.materialize().evidence.get(registration_ref_value)
        if owner_state is None:
            raise OutcomeNotFoundError("packet release registration is missing")
        owner = owner_state.intent_id
        answer_pins = []
        rubric_digest = R._hash(manifest.get("rubric_sha256"), "rubric_sha256")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = R.idempotency_key(idempotency_key) if idempotency_key else None
        # Material/package/file validation is repeated inside the journal lock.
        request_base = {"registration_ref": registration_ref_value,
                        "case_token": case, "manifest_sha256": manifest_digest,
                        "archive_sha256": archive_digest, "rubric_sha256": rubric_digest,
                        "controller_outcomes": controller_outcomes}

        def build(state: S.OutcomeState) -> _Pending:
            nonlocal owner, answer_pins
            registration_record = state.evidence.get(registration_ref_value)
            if (registration_record is None
                    or registration_record.payload.get("source") != "study_registration_committed"):
                raise OutcomeTransitionError("packet release registration is missing")
            owner = registration_record.intent_id
            registration = state.study_registrations.get(
                json.loads(registration_record.payload["detail"]).get("study_id"))
            if registration is None or registration.record_id != registration_ref_value:
                raise OutcomeTransitionError("packet release lacks canonical registration event")
            compact = json.loads(registration_record.payload["detail"])
            canonical_registration = registration.payload.get("registration", {})
            protocol = study_protocol(canonical_registration.get("protocol_version"))
            planned = canonical_registration.get("planned_works", [])
            compact_ids = {row.get("work_id") for row in compact["planned_works"]}
            if (len(planned) != 6
                    or compact_ids != {row.get("work_id") for row in planned}):
                raise OutcomeTransitionError(
                    "packet release registration work pins are incomplete")
            for row in planned:
                work = state.work.get(row["work_id"])
                if work is None or work.state not in {"completed", "failed", "skipped"}:
                    raise OutcomeTransitionError("packet release requires all six works terminal")
            allowed_prompt_mismatches: set[str] = set()
            for preclaim in state.study_preclaim_failures.values():
                if (preclaim.payload.get("study_id") != compact.get("study_id")
                        or preclaim.payload.get("reason_code")
                        != "registered_request_pin_invalid"):
                    continue
                failed_row = next((row for row in planned
                                   if row.get("work_id") == preclaim.payload.get(
                                       "failed_work_id")), None)
                proof = preclaim.payload.get("failure_proof", {})
                if (failed_row is None
                        or proof.get("expected_sha256") != failed_row.get("prompt_sha256")):
                    raise OutcomeTransitionError(
                        "request-pin closure does not bind a registered prompt row")
                prefix = "a" if failed_row["case_token"] == "CASE_A" else "b"
                prompt_name = (f"case-{prefix}-{failed_row['phase']}-prompt.txt")
                prompt_path = self.root / protocol.package_relative / prompt_name
                observed = _observed_file_digest(
                    prompt_path,
                    max_bytes=(MAX_V5_OUTPUT_BYTES if protocol.version in {5, 6, 7} else None))
                if observed == proof.get("expected_sha256"):
                    continue
                if observed != proof.get("observed_sha256"):
                    raise OutcomeTransitionError(
                        "request-pin closure does not match current prompt bytes")
                allowed_prompt_mismatches.add(prompt_name)
            package, _ = _validate_v4_static_package(
                self.root, compact["static_manifest_sha256"], full_verification=True,
                protocol_version=protocol.version,
                allowed_prompt_mismatch_names=allowed_prompt_mismatches)
            if (manifest.get("rubric_file") != f"case-{case[-1].lower()}-phase2-rubric.json"
                    or rubric_digest != hashlib.sha256(
                        (_regular_path_bytes(
                            package / manifest["rubric_file"],
                            max_bytes=MAX_V5_PACKAGE_FILE_BYTES)
                         if protocol.version in {5, 6, 7} else
                         (package / manifest["rubric_file"]).read_bytes())).hexdigest()):
                raise OutcomeTransitionError("packet rubric differs from frozen scoring rubric")
            expected_labels = compact["neutral_label_by_case"][case]
            if len(manifest["answers"]) > 2:
                raise OutcomeValidationError("packet contains too many answers")
            for answer in manifest["answers"]:
                if not isinstance(answer, dict) or set(answer) != {
                        "blinded_label", "answer_file", "answer_sha256"}:
                    raise OutcomeValidationError("packet answer row is malformed")
                label = answer["blinded_label"]
                digest = R._hash(answer["answer_sha256"], "answer_sha256")
                condition = next((cond for cond, assigned in expected_labels.items()
                                  if assigned == label), None)
                if condition is None or answer["answer_file"] != f"answer-{label}.txt":
                    raise OutcomeTransitionError("packet label differs from frozen neutral key")
                row = next(item for item in planned if item["case_token"] == case
                           and item["phase"] == "phase2" and item["condition"] == condition)
                work = state.work[row["work_id"]]
                attempts = [attempt for attempt in state.attempts.values()
                            if attempt.work_id == row["work_id"]]
                if work.state != "completed" or len(attempts) != 1:
                    raise OutcomeTransitionError("packet answer must have one completed arm attempt")
                outputs = [state.evidence.get(ref) for ref in attempts[0].evidence_refs]
                outputs = [item for item in outputs if item is not None
                           and item.payload.get("source") == "model_output"
                           and item.payload.get("artifact_digest") == digest]
                if len(outputs) != 1:
                    raise OutcomeTransitionError("packet answer digest differs from returned output")
                answer_pins.append({"blinded_label": label, "answer_sha256": digest,
                                    "output_evidence_ref": outputs[0].record_id,
                                    "work_id": row["work_id"], "condition": condition})
            if bool(manifest["answers"]) != bool(archive_bytes):
                raise OutcomeValidationError("zero-answer packets have no ZIP and answers require a ZIP")
            labels_in_order = [row.get("blinded_label") for row in manifest["answers"]]
            if labels_in_order not in ([], ["X"], ["Y"], ["X", "Y"]):
                raise OutcomeValidationError("packet answer labels must be unique and X before Y")
            if archive_bytes is not None:
                if protocol.version in {5, 6, 7} and len(archive_bytes) > 4 * MAX_V5_OUTPUT_BYTES:
                    raise OutcomeIntegrityError("v5 scorer packet archive exceeds its byte cap")
                import zipfile
                from io import BytesIO
                with zipfile.ZipFile(BytesIO(archive_bytes)) as archive:
                    names = archive.namelist()
                    for entry in archive.infolist():
                        if (entry.file_size > MAX_V5_OUTPUT_BYTES
                                or entry.compress_type != zipfile.ZIP_STORED
                                or entry.date_time != (1980, 1, 1, 0, 0, 0)
                                or entry.create_system != 3
                                or entry.external_attr >> 16 != 0o100644
                                or entry.extra or entry.comment):
                            raise OutcomeIntegrityError("scorer ZIP entry exceeds frozen bounded format")
                    expected_names = (["manifest.json"]
                                      + [f"answer-{label}.txt" for label in ("X", "Y")
                                         if any(row["blinded_label"] == label for row in manifest["answers"])]
                                      + [manifest["rubric_file"]])
                    if (names != expected_names or archive.comment
                            or archive.read("manifest.json") != manifest_bytes):
                        raise OutcomeIntegrityError("scorer ZIP layout/content differs from manifest")
                    for answer in manifest["answers"]:
                        expected = next(pin for pin in answer_pins
                                        if pin["blinded_label"] == answer["blinded_label"])
                        zip_answer = archive.read(answer["answer_file"])
                        original = _study_artifact(
                            self, f"study/sha256/{expected['answer_sha256']}",
                            expected["answer_sha256"],
                            max_bytes=(MAX_V5_OUTPUT_BYTES
                                       if protocol.version in {5, 6, 7} else None))
                        if (hashlib.sha256(zip_answer).hexdigest() != expected["answer_sha256"]
                                or zip_answer != original):
                            raise OutcomeIntegrityError("ZIP answer bytes differ from registered output")
                    if hashlib.sha256(archive.read(manifest["rubric_file"])).hexdigest() != rubric_digest:
                        raise OutcomeIntegrityError("ZIP rubric bytes differ from frozen rubric")
            fingerprint = request_hash
            payload = {"schema": "ozagia.outcomes.study_packet_released.v1",
                       "study_id": compact["study_id"], "case_token": case,
                       "registration_ref": registration_ref_value,
                       "manifest_sha256": manifest_digest, "manifest_ref": manifest_ref,
                       "archive_sha256": archive_digest, "archive_ref": archive_ref,
                       "rubric_sha256": rubric_digest, "answers": answer_pins,
                       "controller_outcomes": controller_outcomes,
                       "request_hash": fingerprint}
            return _Pending(R.STUDY_PACKET_RELEASED, owner, payload,
                            actor_value, None, None, None, fingerprint)

        request_hash = _request_key(R.STUDY_PACKET_RELEASED, owner, request_base)
        result = self._execute(build, idempotency_key=key,
                               request_hash=request_hash,
                               now_ms=now_ms)
        return {"study_id": result.records[0].payload["study_id"],
                "release_ref": result.records[0].record_id,
                "duplicate": result.duplicate}

    def commit_study_score(
            self, *, release_ref: Any, score_bytes: bytes, report_bytes: bytes,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Commit a validated score against one answer in a canonical release."""
        release_id = R.ref(release_ref, "packet_release_ref")
        if not isinstance(score_bytes, bytes) or not isinstance(report_bytes, bytes):
            raise OutcomeValidationError("score and report must be exact bytes")
        try:
            score = json.loads(score_bytes.decode("utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise OutcomeValidationError("score artifact is malformed") from None
        score_digest = hashlib.sha256(score_bytes).hexdigest()
        report_digest = hashlib.sha256(report_bytes).hexdigest()
        score_ref = f"study/sha256/{score_digest}"
        report_ref = f"study/sha256/{report_digest}"
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        label = score.get("blinded_label")
        case = score.get("case_token")
        if case not in {"CASE_A", "CASE_B"} or label not in {"X", "Y"}:
            raise OutcomeValidationError("score case or label is malformed")
        state_before = self.materialize()
        release_before = next((record for record in state_before.study_packet_releases.values()
                               if record.record_id == release_id), None)
        if release_before is None:
            raise OutcomeNotFoundError("packet release does not exist")
        pin_before = next((item for item in release_before.payload["answers"]
                           if item["blinded_label"] == label), None)
        if pin_before is None:
            raise OutcomeTransitionError("score label is absent from released packet")
        request = {"packet_release_ref": release_id,
                   "case_token": case, "blinded_label": label,
                   "answer_sha256": score.get("answer_sha256"),
                   "output_evidence_ref": pin_before["output_evidence_ref"],
                   "rubric_sha256": score.get("rubric_sha256"),
                   "report_sha256": report_digest,
                   "score_sha256": score_digest,
                   "passed": score.get("passed")}
        key = R.idempotency_key(idempotency_key) if idempotency_key else None

        def build(state: S.OutcomeState) -> _Pending:
            released = next((record for record in state.study_packet_releases.values()
                             if record.record_id == release_id), None)
            if released is None or (released.payload["study_id"], case) not in state.study_packet_releases:
                raise OutcomeTransitionError("score packet release is missing or for another case")
            if released.payload["case_token"] != case or released.payload["archive_ref"] is None:
                raise OutcomeTransitionError("score requires the exact nonempty packet release")
            if state.study_packet_releases[(released.payload["study_id"], case)].record_id != release_id:
                raise OutcomeTransitionError("score release is not the canonical case release")
            pin = next((item for item in released.payload["answers"]
                        if item["blinded_label"] == label), None)
            if (pin is None or pin["answer_sha256"] != score.get("answer_sha256")
                    or released.payload["rubric_sha256"] != score.get("rubric_sha256")
                    or score.get("report_sha256") != report_digest
                    or score.get("max_points") not in {3, 4, 5}
                    or not isinstance(score.get("passed"), bool)):
                raise OutcomeTransitionError("score differs from released answer/rubric/report pins")
            registration_for_cap = state.study_registrations.get(
                released.payload["study_id"])
            if registration_for_cap is None:
                raise OutcomeTransitionError("score registration event is missing")
            protocol_for_cap = study_protocol(
                registration_for_cap.payload["registration"]["protocol_version"])
            if (protocol_for_cap.version in {5, 6, 7}
                    and (len(score_bytes) > MAX_V5_OUTPUT_BYTES
                         or len(report_bytes) > MAX_V5_OUTPUT_BYTES)):
                raise OutcomeIntegrityError("v5 score or report exceeds its byte cap")
            archive_bytes = _study_artifact(
                self, released.payload["archive_ref"], released.payload["archive_sha256"],
                max_bytes=(4 * MAX_V5_OUTPUT_BYTES
                           if protocol_for_cap.version in {5, 6, 7} else None))
            registration_evidence = state.evidence[released.payload["registration_ref"]]
            registration_detail = json.loads(registration_evidence.payload["detail"])
            registration_event = state.study_registrations.get(
                registration_detail["study_id"])
            if registration_event is None:
                raise OutcomeTransitionError("score registration event is missing")
            registration = registration_event.payload.get("registration", {})
            prompt_mismatches = _v4_closed_prompt_mismatches(
                state, registration, None, self.root)
            package, _ = _validate_v4_static_package(
                self.root, registration_detail["static_manifest_sha256"],
                protocol_version=registration_event.payload["registration"]["protocol_version"],
                full_verification=True,
                allowed_prompt_mismatch_names=prompt_mismatches)
            rubric_name = f"case-{case[-1].lower()}-phase2-rubric.json"
            rubric_bytes = (
                _regular_path_bytes(package / rubric_name,
                                    max_bytes=MAX_V5_PACKAGE_FILE_BYTES)
                if registration_event.payload["registration"]["protocol_version"] in {5, 6, 7}
                else (package / rubric_name).read_bytes())
            import zipfile
            from io import BytesIO
            with zipfile.ZipFile(BytesIO(archive_bytes)) as archive:
                answer_name = f"answer-{label}.txt"
                answer_bytes = archive.read(answer_name)
                if hashlib.sha256(answer_bytes).hexdigest() != pin["answer_sha256"]:
                    raise OutcomeIntegrityError("released answer ZIP bytes changed")
                if hashlib.sha256(archive.read(rubric_name)).hexdigest() != released.payload["rubric_sha256"]:
                    raise OutcomeIntegrityError("released rubric ZIP bytes changed")
            _validate_v4_score(score, answer_bytes=answer_bytes,
                               rubric_bytes=rubric_bytes, report_bytes=report_bytes,
                               protocol_version=registration_event.payload[
                                   "registration"]["protocol_version"])
            for ref, data in ((score_ref, score_bytes), (report_ref, report_bytes)):
                path = self.directory / ref
                path.parent.mkdir(parents=True, exist_ok=True)
                if not path.exists():
                    with path.open("xb") as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                elif _study_artifact(
                        self, ref, hashlib.sha256(data).hexdigest(),
                        max_bytes=len(data)) != data:
                    raise OutcomeIntegrityError("study score artifact is corrupt")
            owner = state.evidence[released.payload["registration_ref"]].intent_id
            request_hash = _request_key(R.STUDY_SCORE_COMMITTED, owner, request)
            payload = {"schema": "ozagia.outcomes.study_score_committed.v1",
                       "study_id": released.payload["study_id"], "case_token": case,
                       "blinded_label": label, "packet_release_ref": release_id,
                       "answer_sha256": score["answer_sha256"],
                       "output_evidence_ref": pin["output_evidence_ref"],
                       "rubric_sha256": score["rubric_sha256"],
                       "report_sha256": report_digest, "report_ref": report_ref,
                       "score_sha256": score_digest, "score_ref": score_ref,
                       "passed": score["passed"], "request_hash": request_hash}
            return _Pending(R.STUDY_SCORE_COMMITTED, owner, payload,
                            actor_value, None, None, None, request_hash)

        # The release event identifies the registration owner for fingerprinting.
        state = self.materialize()
        release = next((record for record in state.study_packet_releases.values()
                        if record.record_id == release_id), None)
        if release is None:
            raise OutcomeNotFoundError("packet release does not exist")
        owner_id = state.evidence[release.payload["registration_ref"]].intent_id
        fingerprint = _request_key(R.STUDY_SCORE_COMMITTED, owner_id, request)
        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        return {"score_ref": result.records[0].record_id,
                "duplicate": result.duplicate}

    def commit_study_runtime_binding(
            self, binding: Any, *, phase1_attempt_id: Any,
            phase1_output_evidence_ref: Any,
            phase1_review_evidence_ref: Any,
            registration_evidence_ref: Any,
            study_id: Any, registration_intent_id: Any,
            case_work_bindings: Any,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Commit a case binding atomically after accepted Phase 1."""
        if not isinstance(binding, dict) or not isinstance(case_work_bindings, dict):
            raise OutcomeValidationError("runtime binding inputs must be objects")
        study_id = R.identifier(study_id, "study_id")
        owner = R.identifier(registration_intent_id, "registration_intent_id")
        case_token = R.text(binding.get("case_token"), "case_token", limit=32)
        manifest = R._hash(binding.get("static_manifest_sha256"),
                           "static_manifest_sha256")
        revision_hash = R._hash(binding.get("source_revision_id_sha256"),
                                "source_revision_id_sha256")
        phase1_attempt = R.identifier(phase1_attempt_id, "phase1_attempt_id")
        output_ref = R.ref(phase1_output_evidence_ref,
                           "phase1_output_evidence_ref")
        review_ref = R.ref(phase1_review_evidence_ref,
                           "phase1_review_evidence_ref")
        registration_ref = R.ref(registration_evidence_ref,
                                  "registration_evidence_ref")
        if set(case_work_bindings) != {"baseline", "expertise"}:
            raise OutcomeValidationError("runtime binding must pin both case arms")
        normalized_bindings = {}
        for condition, row in case_work_bindings.items():
            if not isinstance(row, dict) or set(row) != {
                    "intent_id", "work_id", "revision_hash"}:
                raise OutcomeValidationError("runtime binding work pin is malformed")
            normalized_bindings[condition] = {
                "intent_id": R.identifier(row["intent_id"], "intent_id"),
                "work_id": R.identifier(row["work_id"], "work_id"),
                "revision_hash": R._hash(row["revision_hash"], "revision_hash"),
            }
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        binding_bytes = json.dumps(binding, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=False).encode("utf-8")
        binding_digest = hashlib.sha256(binding_bytes).hexdigest()
        artifact_ref = f"study/sha256/{binding_digest}"
        artifact_path = self.directory / artifact_ref
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        if artifact_path.exists():
            if _study_artifact(
                    self, artifact_ref, binding_digest,
                    max_bytes=len(binding_bytes)) != binding_bytes:
                raise OutcomeIntegrityError("runtime binding artifact is corrupt")
        else:
            with artifact_path.open("xb") as stream:
                stream.write(binding_bytes)
                stream.flush()
                os.fsync(stream.fileno())
        detail = {
            "study_id": study_id, "case_token": case_token,
            "static_manifest_sha256": manifest,
            "source_revision_id_sha256": revision_hash,
            "runtime_binding_sha256": binding_digest,
            "runtime_binding_ref": artifact_ref,
            "registration_evidence_ref": registration_ref,
            "phase1_attempt_id": phase1_attempt,
            "phase1_output_evidence_ref": output_ref,
            "phase1_review_evidence_ref": review_ref,
            "phase1_review_record_sha256": binding.get("phase1_review_record_sha256"),
            "case_work_bindings": normalized_bindings,
        }
        v5_binding = "baseline_canonical_request_body_sha256" in binding
        event = R.STUDY_RUNTIME_BINDING_COMMITTED if v5_binding else R.EVIDENCE_RECORDED
        if v5_binding:
            detail["phase2_request_hashes"] = R.v5_runtime_binding_request_hashes(binding)
        detail_value = R.detail_text(json.dumps(
            detail, sort_keys=True, separators=(",", ":")), "detail")
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {"intent_id": owner,
                   "study_id": study_id, "case_token": case_token,
                   "runtime_binding_sha256": binding_digest,
                   "detail": detail_value}
        fingerprint = _request_key(event, owner, request)

        def build(state: S.OutcomeState) -> _Pending:
            registration = state.evidence.get(registration_ref)
            if (registration is None
                    or registration.payload.get("source") != "study_registration_committed"
                    or registration.intent_id != owner):
                raise OutcomeTransitionError("runtime binding requires its committed registration")
            committed_registration = state.study_registrations.get(study_id)
            if (committed_registration is None
                    or committed_registration.record_id != registration.record_id):
                raise OutcomeTransitionError(
                    "runtime binding requires the dedicated registration commit event")
            committed_protocol = committed_registration.payload.get(
                "registration", {}).get("protocol_version")
            try:
                reg_detail = json.loads(registration.payload["detail"])
            except (KeyError, TypeError, json.JSONDecodeError):
                raise OutcomeValidationError("registration evidence detail is malformed") from None
            if (reg_detail.get("study_id") != study_id
                    or reg_detail.get("static_manifest_sha256") != manifest):
                raise OutcomeTransitionError("runtime binding registration pins differ")
            registration_digest = registration.payload.get("artifact_digest")
            registration_ref_path = f"study/sha256/{registration_digest}"
            if (not R._hash(registration_digest, "registration artifact digest")
                    or registration_ref_path not in registration.payload.get("refs", [])):
                raise OutcomeIntegrityError("committed registration artifact is missing or corrupt")
            try:
                registration_bytes = _study_artifact(
                    self, registration_ref_path, registration_digest,
                    max_bytes=(MAX_V5_OUTPUT_BYTES
                               if committed_protocol in {5, 6, 7} else None))
                full_registration = json.loads(
                    registration_bytes.decode("utf-8", errors="strict"))
            except (OutcomeIntegrityError, json.JSONDecodeError, UnicodeDecodeError):
                raise OutcomeIntegrityError("committed registration artifact is malformed") from None
            if v5_binding != (committed_protocol in {5, 6, 7}):
                raise OutcomeValidationError("runtime binding fields differ from the registered protocol")
            source_for_package = next(
                row for row in full_registration["planned_works"]
                if row["case_token"] == case_token and row["phase"] == "phase1")
            prompt_mismatches = _v4_closed_prompt_mismatches(
                state, full_registration, source_for_package["work_id"], self.root)
            package, _settings = _validate_v4_static_package(
                self.root, manifest,
                protocol_version=full_registration["protocol_version"],
                allowed_prompt_mismatch_names=prompt_mismatches)
            _validate_v4_registration(
                full_registration, package,
                allowed_prompt_mismatch_names=prompt_mismatches)
            if (state.intent(owner).revision_hash
                    != full_registration.get("registration_intent_revision_hash")):
                raise OutcomeStaleError("runtime binding registration owner revision is stale")
            binding_rows = {}
            for row in reg_detail.get("planned_works", []):
                if (isinstance(row, dict) and row.get("case_token") == case_token
                        and row.get("phase") == "phase2"):
                    binding_rows[row.get("condition")] = {
                        "intent_id": row.get("intent_id"),
                        "work_id": row.get("work_id"),
                        "revision_hash": row.get("revision_hash"),
                    }
            if binding_rows != normalized_bindings:
                raise OutcomeTransitionError("runtime binding does not match registered case work pins")
            for row in normalized_bindings.values():
                arm_intent = state.intent(row["intent_id"])
                arm_work = state.work.get(row["work_id"])
                if (arm_work is None or arm_work.intent_id != row["intent_id"]
                        or arm_intent.revision_hash != row["revision_hash"]
                        or arm_work.revision_hash != row["revision_hash"]
                        or arm_work.state != "queued"
                        or any(existing.intent_id == row["intent_id"]
                               and existing.work_id == row["work_id"]
                               for existing in state.attempts.values())):
                    raise OutcomeStaleError("bound Phase 2 work is no longer current and queued")
            source_row = next((row for row in reg_detail.get("planned_works", [])
                               if row.get("case_token") == case_token
                               and row.get("phase") == "phase1"
                               and row.get("condition") == "source"), None)
            if source_row is None:
                raise OutcomeTransitionError("registered case has no Phase 1 source work")
            source_intent = state.intent(source_row["intent_id"])
            if (source_intent.revision_hash != revision_hash
                    or source_row.get("revision_hash") != revision_hash):
                raise OutcomeStaleError("Phase 1 source revision differs from runtime binding")
            attempt = state.attempts.get(phase1_attempt)
            if (attempt is None or attempt.intent_id != source_row["intent_id"]
                    or attempt.work_id != source_row["work_id"]
                    or attempt.revision_hash != revision_hash
                    or attempt.state != "terminal" or attempt.outcome != "succeeded"
                    or output_ref not in attempt.evidence_refs):
                raise OutcomeTransitionError("runtime binding requires the exact successful Phase 1 attempt")
            output_evidence = state.evidence.get(output_ref)
            if (output_evidence is None or output_evidence.intent_id != attempt.intent_id
                    or output_evidence.payload.get("source") != "model_output"
                    or output_evidence.payload.get("artifact_digest") != binding.get("phase1_output_sha256")):
                raise OutcomeTransitionError("runtime binding output evidence does not match raw output")
            output_digest = output_evidence.payload.get("artifact_digest")
            if (not isinstance(output_digest, str)
                    or f"study/sha256/{output_digest}" not in output_evidence.payload.get("refs", [])):
                raise OutcomeIntegrityError("raw Phase 1 output artifact is missing or corrupt")
            output_bytes = _study_artifact(
                self, f"study/sha256/{output_digest}", output_digest,
                max_bytes=(MAX_V5_OUTPUT_BYTES
                           if full_registration["protocol_version"] in {5, 6, 7} else None))
            review_evidence = state.evidence.get(review_ref)
            if (review_evidence is None or review_evidence.intent_id != attempt.intent_id
                    or review_evidence.payload.get("source") != "study_phase1_review"
                    or review_evidence.payload.get("revision_hash") != revision_hash):
                raise OutcomeTransitionError("runtime binding requires current Phase 1 review evidence")
            try:
                review_detail = json.loads(review_evidence.payload.get("detail") or "{}")
            except (TypeError, json.JSONDecodeError):
                raise OutcomeValidationError("Phase 1 review evidence detail is malformed") from None
            if (review_detail.get("study_id") != study_id
                    or review_detail.get("case_token") != case_token
                    or review_detail.get("verdict") != "passed"
                    or review_detail.get("output_sha256") != binding.get("phase1_output_sha256")
                    or review_detail.get("review_record_sha256") != binding.get("phase1_review_record_sha256")):
                raise OutcomeTransitionError("Phase 1 review does not accept this exact output")
            review_digest = review_evidence.payload.get("artifact_digest")
            if (review_digest != binding.get("phase1_review_record_sha256")
                    or f"study/sha256/{review_digest}" not in review_evidence.payload.get("refs", [])):
                raise OutcomeIntegrityError("Phase 1 review record artifact is missing or corrupt")
            artifact_limit = (MAX_V5_OUTPUT_BYTES
                              if full_registration["protocol_version"] in {5, 6, 7} else None)
            review_bytes = _study_artifact(
                self, f"study/sha256/{review_digest}", review_digest,
                max_bytes=artifact_limit)
            report_digest = review_detail.get("report_sha256")
            if (not isinstance(report_digest, str)
                    or f"study/sha256/{report_digest}" not in review_evidence.payload.get("refs", [])):
                raise OutcomeIntegrityError("Phase 1 review report is missing or corrupt")
            report_bytes = _study_artifact(
                self, f"study/sha256/{report_digest}", report_digest,
                max_bytes=artifact_limit)
            try:
                _validate_v4_runtime_binding(
                    full_registration, binding, package,
                    output_bytes, review_bytes, report_bytes,
                    allowed_prompt_mismatch_names=prompt_mismatches)
            except (KeyError, TypeError, ValueError) as exc:
                raise OutcomeTransitionError(
                    f"runtime binding does not match the reviewed input contract: {exc}") from None
            if any(any(attempt.intent_id == row["intent_id"]
                       and attempt.work_id == row["work_id"]
                       for attempt in state.attempts.values())
                   for row in normalized_bindings.values()):
                raise OutcomeTransitionError("runtime binding must be committed before Phase 2 attempts")
            payload = {
                "schema": R.PAYLOAD_SCHEMAS[event],
                "evidence_id": f"{study_id}-{case_token}-runtime-binding",
                "source": "study_runtime_binding_committed",
                "artifact_digest": binding_digest,
                "method": f"stage3_v{full_registration['protocol_version']}_runtime_binding_commit",
                "coverage": "pre_phase2_dispatch",
                "freshness": "current",
                "refs": [artifact_ref, registration_ref, output_ref, review_ref],
                "detail": detail_value,
                "revision_hash": state.intent(owner).revision_hash,
                "request_hash": fingerprint,
            }
            if v5_binding:
                payload["runtime_binding"] = binding
            return _Pending(event, owner, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        return {"study_id": study_id, "case_token": case_token,
                "runtime_binding_evidence_ref": result.records[0].record_id,
                "runtime_binding_sha256": binding_digest,
                "duplicate": result.duplicate}

    def record_study_preclaim_failure(
            self, *, study_id: Any, case_token: Any, phase: Any,
            condition: Any, reason_code: Any,
            registration_evidence_ref: Any,
            runtime_binding_evidence_ref: Any = None,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Close a registered work after an objectively pinned preclaim refusal.

        Only stale source revision, corrupted committed binding artifact, and
        changed registered request bytes are closure causes. Generic argument,
        approval, duplicate, ordering, and transient claim errors never close.
        """
        study = R.identifier(study_id, "study_id")
        case = R.text(case_token, "case_token", limit=32)
        phase_value = R.text(phase, "phase", limit=16)
        condition_value = R.text(condition, "condition", limit=16)
        reason = R.text(reason_code, "reason_code", limit=64)
        if case not in {"CASE_A", "CASE_B"} or phase_value not in {"phase1", "phase2"}:
            raise OutcomeValidationError("preclaim case or phase is invalid")
        if reason not in {"stale_source_revision", "runtime_binding_invalid",
                          "registered_request_pin_invalid"}:
            raise OutcomeValidationError("preclaim reason is not an allowed objective failure")
        registration_ref = R.ref(registration_evidence_ref,
                                  "registration_evidence_ref")
        binding_ref = R.ref(runtime_binding_evidence_ref,
                            "runtime_binding_evidence_ref", required=False)
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        request = {"study_id": study, "case_token": case,
                   "phase": phase_value, "condition": condition_value,
                   "reason_code": reason,
                   "registration_evidence_ref": registration_ref,
                   "runtime_binding_evidence_ref": binding_ref}
        initial_registration = self.materialize().evidence.get(registration_ref)
        if initial_registration is None:
            raise OutcomeTransitionError("preclaim registration is missing")
        owner_id = initial_registration.intent_id
        fingerprint = R.request_hash(R.STUDY_PRECLAIM_FAILED, owner_id, request)
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)

        def build(state: S.OutcomeState) -> _Pending:
            registration_record = state.evidence.get(registration_ref)
            committed = state.study_registrations.get(study)
            if (registration_record is None or committed is None
                    or committed.record_id != registration_ref
                    or registration_record.payload.get("source")
                    != "study_registration_committed"):
                raise OutcomeTransitionError("preclaim closure requires canonical registration")
            try:
                detail = json.loads(registration_record.payload["detail"])
                digest = R._hash(detail["registration_artifact_sha256"],
                                 "registration artifact digest")
                ref = f"study/sha256/{digest}"
                protocol_version = committed.payload.get("registration", {}).get(
                    "protocol_version")
                registration = json.loads(_study_artifact(
                    self, ref, digest,
                    max_bytes=(MAX_V5_OUTPUT_BYTES if protocol_version in {5, 6, 7} else None)))
            except (KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
                raise OutcomeIntegrityError(
                    f"preclaim registration cannot be verified: {exc}") from None
            owner = R.identifier(registration["registration_intent_id"],
                                 "registration_intent_id")
            if registration_record.intent_id != owner:
                raise OutcomeTransitionError("preclaim registration owner differs")
            planned = registration["planned_works"]
            row = next((item for item in planned
                        if item["case_token"] == case and item["phase"] == phase_value
                        and item["condition"] == condition_value), None)
            if row is None:
                raise OutcomeTransitionError("preclaim work is outside registration")
            source_row = next(item for item in planned
                              if item["case_token"] == case and item["phase"] == "phase1"
                              and item["condition"] == "source")
            work = state.work.get(row["work_id"])
            if work is None:
                raise OutcomeNotFoundError("registered preclaim work is missing")
            current_work_revision = state.intent(row["intent_id"]).revision_hash
            current_source_revision = state.intent(source_row["intent_id"]).revision_hash
            proof_kind: str
            if reason == "stale_source_revision":
                if ((phase_value == "phase1" and condition_value != "source")
                        or (phase_value == "phase2"
                            and condition_value not in {"baseline", "expertise"})):
                    raise OutcomeValidationError("stale source closure role is invalid")
                if current_source_revision == source_row["revision_hash"]:
                    raise OutcomeTransitionError("source revision is still current")
                proof_kind = "revision"
                expected_digest = source_row["revision_hash"]
                observed_digest = current_source_revision
            elif reason == "registered_request_pin_invalid":
                prefix = "a" if case == "CASE_A" else "b"
                prompt_name = f"case-{prefix}-{phase_value}-prompt.txt"
                protocol = study_protocol(registration.get("protocol_version"))
                prompt_path = self.root / protocol.package_relative / prompt_name
                observed_digest = _observed_file_digest(
                    prompt_path,
                    max_bytes=(MAX_V5_OUTPUT_BYTES if protocol.version in {5, 6, 7} else None))
                expected_digest = R._hash(row["prompt_sha256"], "registered prompt pin")
                if observed_digest == expected_digest:
                    raise OutcomeTransitionError("registered request bytes still match")
                proof_kind = "request_pin"
            else:
                if phase_value != "phase2" or binding_ref is None:
                    raise OutcomeValidationError(
                        "runtime binding closure requires Phase 2 and a binding reference")
                binding = state.evidence.get(binding_ref)
                if (binding is None or binding.intent_id != owner
                        or binding.payload.get("source") != "study_runtime_binding_committed"):
                    raise OutcomeTransitionError("runtime binding evidence is not committed")
                binding_detail = json.loads(binding.payload.get("detail") or "{}")
                if (binding_detail.get("study_id") != study
                        or binding_detail.get("case_token") != case):
                    raise OutcomeTransitionError("runtime binding belongs to another case")
                expected_digest = R._hash(binding.payload.get("artifact_digest"),
                                          "runtime binding artifact digest")
                binding_path = self.directory / f"study/sha256/{expected_digest}"
                observed_digest = _observed_file_digest(
                    binding_path,
                    max_bytes=(MAX_V5_OUTPUT_BYTES
                               if registration["protocol_version"] in {5, 6, 7} else None),
                    missing_marker=b"<missing-binding-artifact>")
                if observed_digest == expected_digest:
                    raise OutcomeTransitionError("runtime binding artifact still matches")
                proof_kind = "binding_artifact"
            order = registration["condition_order_by_case"][case]
            phase2_rows = [item for item in planned
                           if item["case_token"] == case and item["phase"] == "phase2"]
            target_ids: list[str]
            if phase_value == "phase1":
                target_ids = [next(item["work_id"] for item in phase2_rows
                                   if item["condition"] == name) for name in order]
            else:
                position = order.index(condition_value)
                target_ids = ([next(item["work_id"] for item in phase2_rows
                                    if item["condition"] == order[position + 1])]
                              if position + 1 < len(order) else [])
            payload = {
                "schema": "ozagia.outcomes.study_preclaim_failed.v1",
                "study_id": study, "case_token": case, "registration_ref": registration_ref,
                "phase": phase_value, "condition": condition_value,
                "failed_work_id": row["work_id"],
                "registered_work_revision_hash": row["revision_hash"],
                "current_work_revision_hash": current_work_revision,
                "registered_source_revision_hash": source_row["revision_hash"],
                "current_source_revision_hash": current_source_revision,
                "reason_code": reason, "runtime_binding_evidence_ref": binding_ref,
                "failure_proof": {"kind": proof_kind,
                                  "expected_sha256": expected_digest,
                                  "observed_sha256": observed_digest},
                "target_work_ids": target_ids,
            }
            if owner != owner_id:
                raise OutcomeTransitionError("preclaim registration owner changed")
            payload["request_hash"] = fingerprint
            return _Pending(R.STUDY_PRECLAIM_FAILED, owner, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        return {"study_id": study, "case_token": case,
                "preclaim_failure_ref": result.records[0].record_id,
                "reason_code": reason, "duplicate": result.duplicate}

    def skip_study_works(
            self, targets: Any, *, study_id: Any,
            static_manifest_sha256: Any,
            registration_evidence_ref: Any,
            registration_intent_id: Any,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Atomically skip one failed successor or both rejected Phase 1 arms.

        Replay validates every causal reference and target before changing any
        work state, serializing the skip against attempt claims in the journal.
        """
        allowed = {"intent_id", "work_id", "revision_hash", "case_token",
                   "condition", "reason", "gate_evidence_ref",
                   "predecessor_attempt_id", "predecessor_evidence_ref",
                   "runtime_binding_evidence_ref"}
        if not isinstance(targets, list) or not 1 <= len(targets) <= 2:
            raise OutcomeValidationError("study skip requires one or two targets")
        normalized: list[dict[str, Any]] = []
        for target in targets:
            if not isinstance(target, dict) or set(target) != allowed:
                raise OutcomeValidationError("study skip target fields are malformed")
            row = dict(target)
            row["intent_id"] = R.identifier(row["intent_id"], "intent_id")
            row["work_id"] = R.identifier(row["work_id"], "work_id")
            row["revision_hash"] = R._hash(row["revision_hash"], "revision_hash")
            row["case_token"] = R.text(row["case_token"], "case_token", limit=32)
            row["condition"] = R.text(row["condition"], "condition", limit=32)
            row["reason"] = R.text(row["reason"], "reason", limit=64)
            for name in ("gate_evidence_ref", "predecessor_evidence_ref",
                         "runtime_binding_evidence_ref"):
                row[name] = R.ref(row[name], name, required=False)
            row["predecessor_attempt_id"] = (
                None if row["predecessor_attempt_id"] is None else
                R.identifier(row["predecessor_attempt_id"],
                             "predecessor_attempt_id"))
            normalized.append(row)
        study_value = R.identifier(study_id, "study_id")
        manifest_value = R._hash(static_manifest_sha256,
                                 "static_manifest_sha256")
        registration_ref = R.ref(registration_evidence_ref,
                                  "registration_evidence_ref")
        registration_intent = R.identifier(registration_intent_id,
                                           "registration_intent_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        outer_intent = registration_intent
        request = {"study_id": study_value,
                   "static_manifest_sha256": manifest_value,
                   "registration_evidence_ref": registration_ref,
                   "registration_intent_id": registration_intent,
                   "targets": normalized}
        fingerprint = _request_key(R.STUDY_WORK_SKIPPED, outer_intent, request)
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(outer_intent)
            registration_record = state.evidence.get(registration_ref)
            if registration_record is None:
                raise OutcomeTransitionError("study skip registration is missing")
            try:
                registration_detail = json.loads(
                    registration_record.payload.get("detail") or "{}")
                registration_digest = registration_detail["registration_artifact_sha256"]
                registration_commit = state.study_registrations.get(study_value)
                protocol_version = (
                    registration_commit.payload.get("registration", {}).get("protocol_version")
                    if registration_commit is not None else None)
                registration_bytes = _study_artifact(
                    self, f"study/sha256/{registration_digest}", registration_digest,
                    max_bytes=(MAX_V5_OUTPUT_BYTES
                               if protocol_version in {5, 6, 7}
                               else None))
                registration = json.loads(registration_bytes)
                prompt_mismatches = (_v4_closed_prompt_mismatches(
                    state, registration, None, self.root)
                    if registration["protocol_version"] in {5, 6, 7} else None)
                package, _ = _validate_v4_static_package(
                    self.root, manifest_value, protocol_version=registration["protocol_version"],
                    allowed_prompt_mismatch_names=prompt_mismatches)
                _validate_v4_registration(
                    registration, package, allowed_prompt_mismatch_names=prompt_mismatches)
            except (KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
                raise OutcomeIntegrityError(
                    f"study skip registration cannot be verified: {exc}") from None
            if (registration_record.intent_id != outer_intent
                    or registration.get("study_id") != study_value
                    or registration_detail.get("static_manifest_sha256") != manifest_value):
                raise OutcomeTransitionError("study skip registration identity differs")
            canonical_registration = state.study_registrations.get(study_value)
            if (canonical_registration is None
                    or canonical_registration.record_id != registration_record.record_id):
                raise OutcomeTransitionError(
                    "study skip requires the dedicated registration commit event")
            for target in normalized:
                if target["reason"] == "phase1_not_accepted":
                    gate = state.evidence.get(target["gate_evidence_ref"])
                    if gate is None:
                        raise OutcomeTransitionError("Phase 1 review evidence is missing")
                    try:
                        phase1_artifact_limit = (MAX_V5_OUTPUT_BYTES
                                                 if registration["protocol_version"] in {5, 6, 7}
                                                 else None)
                        detail = json.loads(gate.payload.get("detail") or "{}")
                        review_digest = detail["review_record_sha256"]
                        report_digest = detail["report_sha256"]
                        review_bytes = _study_artifact(
                            self, f"study/sha256/{review_digest}", review_digest,
                            max_bytes=phase1_artifact_limit)
                        report_bytes = _study_artifact(
                            self, f"study/sha256/{report_digest}", report_digest,
                            max_bytes=phase1_artifact_limit)
                        json.loads(review_bytes.decode("utf-8", errors="strict"))
                        output_records = [
                            state.evidence.get(ref) for ref in gate.payload.get("refs", [])
                            if state.evidence.get(ref) is not None
                            and state.evidence[ref].payload.get("source") == "model_output"]
                        if len(output_records) != 1:
                            raise ValueError("review must reference one Phase 1 output record")
                        output_record = output_records[0]
                        output_digest = output_record.payload.get("artifact_digest")
                        output_bytes = _study_artifact(
                            self, f"study/sha256/{output_digest}", output_digest,
                            max_bytes=phase1_artifact_limit)
                        phase1 = next(row for row in registration["planned_works"]
                                      if row["case_token"] == target["case_token"]
                                      and row["phase"] == "phase1")
                        attempt_id = detail["phase1_attempt_id"]
                        attempt = state.attempts.get(attempt_id)
                        if (gate.intent_id != phase1["intent_id"]
                                or gate.payload.get("artifact_digest") != review_digest
                                or f"study/sha256/{review_digest}" not in gate.payload.get("refs", [])
                                or f"study/sha256/{report_digest}" not in gate.payload.get("refs", [])
                                or output_record.record_id not in gate.payload.get("refs", [])
                                or attempt is None or attempt.intent_id != phase1["intent_id"]
                                or attempt.work_id != phase1["work_id"]
                                or attempt.revision_hash != phase1["revision_hash"]
                                or attempt.outcome != "succeeded"
                                or output_record.record_id not in attempt.evidence_refs
                                or output_record.payload.get("revision_hash") != phase1["revision_hash"]):
                            raise ValueError("review/output/source attempt binding differs")
                        checked = _validate_v4_phase1_review(
                            package, case_token=target["case_token"],
                            output=output_bytes,
                            source_revision=phase1["revision_hash"],
                            review_bytes=review_bytes, report=report_bytes,
                            protocol_version=registration["protocol_version"],
                            allowed_prompt_mismatch_names=_v4_closed_prompt_mismatches(
                                state, registration, phase1["work_id"], self.root))
                        if (checked["verdict"] != "rejected"
                                or detail.get("study_id") != study_value
                                or detail.get("phase1_attempt_id") != attempt_id
                                or detail.get("output_sha256") != output_digest
                                or detail.get("review_record_sha256") != review_digest
                                or detail.get("report_sha256") != report_digest):
                            raise ValueError("review is not a bound rejected Phase 1 outcome")
                    except (KeyError, TypeError, UnicodeDecodeError,
                            json.JSONDecodeError, ValueError) as exc:
                        raise OutcomeTransitionError(
                            f"Phase 1 rejection artifacts are invalid: {exc}") from None
                elif target["reason"] == "phase1_terminal_failed":
                    evidence = state.evidence.get(target["predecessor_evidence_ref"])
                    attempt = state.attempts.get(target["predecessor_attempt_id"])
                    try:
                        detail = json.loads(evidence.payload.get("detail") or "{}")
                    except (AttributeError, TypeError, json.JSONDecodeError):
                        raise OutcomeTransitionError(
                            "technical failure detail is missing or malformed") from None
                    if (evidence is None or attempt is None
                            or detail.get("attempt_id") != attempt.attempt_id
                            or detail.get("failure_class") not in {
                                "transport_error", "timeout", "incomplete_response",
                                "preflight_failure", "pin_mismatch",
                                "request_mismatch", "secret_response_rejected",
                                "persistence_failure"}
                            or evidence.payload.get("source") not in {
                                "model_session_failure", "study_phase1_dispatch_failure"}):
                        raise OutcomeTransitionError(
                            "technical failure is not bound to the exact failed attempt and class")
                elif target["reason"] == "predecessor_terminal_failed":
                    evidence = state.evidence.get(target["predecessor_evidence_ref"])
                    attempt = state.attempts.get(target["predecessor_attempt_id"])
                    try:
                        detail = json.loads(evidence.payload.get("detail") or "{}")
                    except (AttributeError, TypeError, json.JSONDecodeError):
                        raise OutcomeTransitionError(
                            "predecessor failure detail is missing or malformed") from None
                    if (evidence is None or attempt is None
                            or evidence.intent_id != attempt.intent_id
                            or evidence.payload.get("revision_hash") != attempt.revision_hash
                            or detail.get("attempt_id") != attempt.attempt_id
                            or detail.get("failure_class") not in {
                                "transport_error", "timeout", "incomplete_response",
                                "preflight_failure", "pin_mismatch",
                                "request_mismatch", "secret_response_rejected",
                                "persistence_failure"}):
                        raise OutcomeTransitionError(
                            "predecessor failure is not bound to exact failed attempt/class")
                    if evidence.payload.get("source") not in {
                            "model_session_failure", "study_phase2_dispatch_failure"}:
                        raise OutcomeTransitionError(
                            "predecessor failure source is not an allowed technical source")
                    binding_ref = target["runtime_binding_evidence_ref"]
                    if (not isinstance(attempt.study_claim, dict)
                            or attempt.study_claim.get("registration_evidence_ref")
                            != registration_record.record_id
                            or attempt.study_claim.get("runtime_binding_evidence_ref")
                            != binding_ref):
                        raise OutcomeTransitionError(
                            "successor skip does not use predecessor's durable study claim")
                    binding_record = state.evidence.get(binding_ref)
                    try:
                        binding_detail = json.loads(
                            binding_record.payload.get("detail") or "{}")
                        binding_digest = binding_detail["runtime_binding_sha256"]
                        binding_bytes = _study_artifact(
                            self, binding_detail["runtime_binding_ref"], binding_digest,
                            max_bytes=(MAX_V5_OUTPUT_BYTES
                                       if registration.get("protocol_version") in {5, 6, 7}
                                       else None))
                        binding = json.loads(binding_bytes)
                    except (AttributeError, KeyError, TypeError,
                            json.JSONDecodeError, ValueError) as exc:
                        raise OutcomeIntegrityError(
                            f"predecessor runtime binding is missing or corrupt: {exc}") from None
                    if (binding_record.payload.get("source")
                            != "study_runtime_binding_committed"
                            or binding_record.payload.get("artifact_digest") != binding_digest
                            or binding_detail.get("study_id") != study_value
                            or binding_detail.get("case_token") != target["case_token"]
                            or binding_detail.get("registration_evidence_ref")
                            != registration_record.record_id
                            or binding_digest != hashlib.sha256(binding_bytes).hexdigest()
                            or binding_detail.get("static_manifest_sha256") != manifest_value
                            or binding.get("case_token") != target["case_token"]
                            or binding.get("source_revision_id_sha256")
                            != next(row["revision_hash"] for row in registration["planned_works"]
                                    if row["case_token"] == target["case_token"]
                                    and row["phase"] == "phase1")):
                        raise OutcomeTransitionError(
                            "predecessor runtime binding evidence/artifact does not match its claim")
            return _Pending(
                R.STUDY_WORK_SKIPPED, outer_intent,
                {"schema": R.STUDY_WORK_SKIPPED_SCHEMA, **request,
                 "request_hash": fingerprint}, actor_value, None, None, None,
                fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"study_id": study_value,
                "skipped_work_ids": [row["work_id"] for row in normalized],
                "event_ref": record.record_id,
                "duplicate": result.duplicate}

    def transition_work(
            self, intent_id: str, work_id: str, state_name: str, *,
            reason: Any = None, actor: Any = None,
            expected_state: str | None = None,
            expected_revision_hash: str | None = None,
            precondition: Callable[[S.OutcomeState], None] | None = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Move a work item on an explicit, non-stale transition.

        The store only validates the state machine; S1-B owns the reasons and
        evidence for completing or failing work.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        work_value = R.identifier(work_id, "work_id")
        target = R.text(state_name, "state", limit=64)
        assert target is not None
        if target not in R.WORK_STATES:
            raise OutcomeValidationError(
                f"work state must be one of {R.WORK_STATES}")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        reason_value = R.detail_text(reason, "reason")
        expected_state_value = (None if expected_state is None else
                                R.text(expected_state, "expected_state", limit=64))
        if expected_state_value is not None and expected_state_value not in R.WORK_STATES:
            raise OutcomeValidationError("expected_state is not a known work state")
        expected_revision = (None if expected_revision_hash is None else
                             R._hash(expected_revision_hash, "expected_revision_hash"))
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        moment = self._now(now_ms)
        event = R.WORK_STALE if target == "stale" else R.WORK_TRANSITIONED
        request = {
            "intent_id": intent_value,
            "work_id": work_value,
            "state": target,
            "reason": reason_value,
        }
        if expected_state_value is not None:
            request["expected_state"] = expected_state_value
        if expected_revision is not None:
            request["expected_revision_hash"] = expected_revision
        fingerprint = _request_key(event, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            item = _work(state, intent_value, work_value)
            if expected_state_value is not None and item.state != expected_state_value:
                raise OutcomeStaleError(
                    f"work state changed from expected {expected_state_value!r} to {item.state!r}")
            if expected_revision is not None and item.revision_hash != expected_revision:
                raise OutcomeStaleError("work revision changed before transition")
            if (item.details.get("study_protocol_version") in {5, 6, 7}
                    and event == R.WORK_TRANSITIONED):
                raise OutcomeTransitionError("v5 study work requires its versioned lifecycle")
            if target == "running":
                from .quota import active_hard_window_ids
                if active_hard_window_ids(state, at_ms=moment):
                    raise OutcomeTransitionError(
                        "active hard quota windows require starting an attempt "
                        "with a reservation")
            if (target in R.WORK_TERMINAL_STATES
                    and _unresolved_effects(state, intent_value)):
                raise OutcomeTransitionError(
                    "work cannot be terminalized while an intent effect is "
                    "unresolved; reconcile the effect first")
            if target == item.state:
                raise OutcomeTransitionError(
                    f"work {work_value!r} is already {target}")
            if target == "queued" and item.state == "failed":
                raise OutcomeTransitionError(
                    "failed work must be retried with retry_work")
            if target not in R.WORK_TRANSITIONS.get(item.state, frozenset()):
                raise OutcomeTransitionError(
                    f"work cannot move from {item.state} to {target}")
            if target == "stale" and not reason_value:
                raise OutcomeValidationError("stale work requires a reason")
            payload = {
                "schema": R.WORK_TRANSITION_SCHEMA,
                "work_id": work_value,
                "from_state": item.state,
                "to_state": target,
                "reason": reason_value,
                "revision_ref": (materialized.revision_hash
                                 if target == "stale" else None),
                "request_hash": fingerprint,
            }
            return _Pending(
                event, intent_value, payload, actor_value,
                None, None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            precondition=precondition, now_ms=moment)
        item = result.state.work[work_value]
        return {
            "work_id": work_value,
            "intent_id": intent_value,
            "state": item.state,
            "duplicate": result.duplicate,
            "record_id": result.records[0].record_id,
            "record": result.records[0].to_dict(),
        }

    def interrupt_work(
            self, intent_id: str, work_id: str, cause: str, *,
            reason: Any, expected_revision_hash: str | None = None,
            revocation_ref: str | None = None, actor: Any = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Record a typed stop, timeout, or exact project-scope revocation.

        Operator stop cancels work, timeout fails it, and revocation marks it
        stale. Any active attempt is terminalized in the same journal record.
        After the durable append, a registered cooperative executor in this
        process is signaled; this cannot signal or forcibly stop an external
        worker process. Revocation is per work item and is accepted only when
        its cited scope-revocation record matches the work's project and no
        other active scope for that project remains.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        work_value = R.identifier(work_id, "work_id")
        if not isinstance(cause, str) or cause not in R.WORK_INTERRUPTION_CAUSES:
            raise OutcomeValidationError(
                "cause must be operator_stop, timeout, or revocation")
        reason_value = R.detail_text(reason, "reason")
        if not reason_value:
            raise OutcomeValidationError("work interruption requires a reason")
        expected_revision = (None if expected_revision_hash is None else
                             R._hash(expected_revision_hash,
                                     "expected_revision_hash"))
        revocation = (None if revocation_ref is None else
                      R.ref(revocation_ref, "revocation_ref"))
        if (cause == "revocation") != (revocation is not None):
            raise OutcomeValidationError(
                "revocation_ref is required only for revocation interruptions")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "work_id": work_value,
            "cause": cause,
            "reason": reason_value,
            "expected_revision_hash": expected_revision,
            "revocation_ref": revocation,
        }
        fingerprint = _request_key(R.WORK_INTERRUPTED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            intent = state.intent(intent_value)
            item = _work(state, intent_value, work_value)
            if item.revision_hash != intent.revision_hash:
                raise OutcomeStaleError(
                    "work interruption requires current-revision work")
            if (expected_revision is not None
                    and expected_revision != intent.revision_hash):
                raise OutcomeStaleError(
                    "work interruption expected a stale intent revision")
            if item.state not in {"queued", "running", "waiting"}:
                raise OutcomeTransitionError(
                    f"work {work_value!r} is not active and cannot be interrupted")
            if cause == "timeout" and item.state not in {"running", "waiting"}:
                raise OutcomeTransitionError(
                    "timeout applies only to running or waiting work")
            if cause == "revocation":
                if item.project_ref is None:
                    raise OutcomeValidationError(
                        "revocation applies only to project-scoped work")
                revoked = next((record for record in state.records
                                if record.record_id == revocation), None)
                if (revoked is None
                        or revoked.event != R.PROJECT_SCOPE_REVOKED
                        or revoked.intent_id != intent_value
                        or revoked.payload.get("project_id") != item.project_ref):
                    raise OutcomeStaleError(
                        "revocation reference does not match this work's project")
                revoked_link = R.identifier(
                    revoked.payload.get("link_id"), "link_id")
                revoked_epoch = R.integer(
                    revoked.payload.get("epoch"), "epoch", minimum=1)
                if state.project_scope_epochs.get(revoked_link) != revoked_epoch:
                    raise OutcomeStaleError(
                        "revocation reference was superseded by a later scope epoch")
                if item.project_link_id is not None and revoked_link != item.project_link_id:
                    raise OutcomeStaleError(
                        "revocation reference does not match this work's pinned project link")
                if (item.project_link_id is None and any(
                        scope.intent_id == intent_value
                        and scope.payload.get("project_id") == item.project_ref
                        for scope in state.project_scopes.values())):
                    raise OutcomeStaleError(
                        "another active project scope remains for this project")
            if _unresolved_effects(state, intent_value, work_id=work_value):
                raise OutcomeTransitionError(
                    "work cannot be interrupted while an effect is unresolved; "
                    "reconcile the effect first")
            active_attempts = [attempt for attempt in state.attempts.values()
                               if attempt.intent_id == intent_value
                               and attempt.work_id == work_value
                               and attempt.state in {"queued", "running"}]
            if len(active_attempts) > 1:
                raise OutcomeIntegrityError(
                    "work has multiple active attempts")
            attempt = active_attempts[0] if active_attempts else None
            if (attempt is not None and attempt.state == "running"
                    and state.work[work_value].details.get("study_protocol_version") in {5, 6, 7}):
                raise OutcomeTransitionError(
                    "running v5 study attempts must close through the study controller")
            target = R.WORK_INTERRUPTION_TARGETS[cause]
            payload = {
                "schema": R.WORK_INTERRUPTION_SCHEMA,
                "work_id": work_value,
                "from_state": item.state,
                "to_state": target,
                "cause": cause,
                "reason": reason_value,
                "revision_hash": intent.revision_hash,
                "expected_revision_hash": expected_revision,
                "revocation_ref": revocation,
                "attempt_id": None if attempt is None else attempt.attempt_id,
                "attempt_from_state": None if attempt is None else attempt.state,
                "attempt_lease_generation": (
                    None if attempt is None else attempt.lease_generation),
                "attempt_outcome": (
                    None if attempt is None else
                    R.WORK_INTERRUPTION_ATTEMPT_OUTCOMES[cause]),
                "request_hash": fingerprint,
            }
            return _Pending(
                R.WORK_INTERRUPTED, intent_value, payload, actor_value,
                None, None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        stopped_attempt = record.payload.get("attempt_id")
        if stopped_attempt is not None:
            from .worker import signal_attempt_cancel

            signal_attempt_cancel(self, stopped_attempt)
        item = result.state.work[work_value]
        return {
            "work_id": work_value,
            "intent_id": intent_value,
            "state": item.state,
            "cause": cause,
            "attempt_id": record.payload.get("attempt_id"),
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    def request_work_cancellation(
            self, intent_id: str, work_id: str, attempt_id: str, *,
            cause: str, reason: Any, effect_ref: str,
            expected_revision_hash: str, lease_generation: Any,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Journal a nonterminal stop request for one unresolved backend effect.

        The effect remains unresolved and the attempt remains active. Once the
        append is durable, a cooperative executor registered in this process
        receives a cancellation signal. A caller must reconcile/close the
        exact effect, then call :meth:`finalize_work_cancellation`.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        work_value = R.identifier(work_id, "work_id")
        attempt_value = R.identifier(attempt_id, "attempt_id")
        effect_reference = R.ref(effect_ref, "effect_ref")
        revision = R._hash(expected_revision_hash,
                           "expected_revision_hash")
        lease = R.lease_generation(lease_generation)
        if not isinstance(cause, str) or cause not in R.WORK_INTERRUPTION_CAUSES:
            raise OutcomeValidationError(
                "cause must be operator_stop, timeout, or revocation")
        reason_value = R.detail_text(reason, "reason")
        if not reason_value:
            raise OutcomeValidationError(
                "work cancellation request requires a reason")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        observed = self.materialize()
        observed_effect = observed.effects.get(effect_reference)
        if (observed_effect is None
                or observed_effect.intent_id != intent_value
                or observed_effect.payload.get("attempt_id") != attempt_value):
            raise OutcomeStaleError(
                "work cancellation request requires the exact unresolved effect")
        observed_receipt = observed_effect.payload.get("observed_receipt") or {}
        if observed_receipt.get("effect_kind") != "project_backend":
            raise OutcomeValidationError(
                "journaled cancellation currently requires a project backend effect")
        observed_key = observed_effect.payload.get("effect_key")
        observed_link = R.identifier(observed_receipt.get("link_id"),
                                     "effect.link_id")
        observed_scope = R.identifier(observed_receipt.get("scope_ref"),
                                      "effect.scope_ref")
        observed_epoch = R.integer(observed_receipt.get("scope_epoch"),
                                   "effect.scope_epoch", minimum=1)
        request = {
            "work_id": work_value,
            "attempt_id": attempt_value,
            "revision_hash": revision,
            "lease_generation": lease,
            "effect_ref": effect_reference,
            "effect_key": observed_key,
            "cause": cause,
            "reason": reason_value,
            "link_id": observed_link,
            "scope_ref": observed_scope,
            "scope_epoch": observed_epoch,
        }
        fingerprint = _request_key(
            R.WORK_CANCELLATION_REQUESTED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            intent = state.intent(intent_value)
            work = _work(state, intent_value, work_value)
            attempt = state.attempts.get(attempt_value)
            effect = state.effects.get(effect_reference)
            if revision != intent.revision_hash or revision != work.revision_hash:
                raise OutcomeStaleError(
                    "work cancellation request is bound to a stale revision")
            if (work.state not in {"running", "waiting"}
                    or attempt is None or attempt.intent_id != intent_value
                    or attempt.work_id != work_value
                    or attempt.state != "running"
                    or attempt.revision_hash != revision
                    or attempt.lease_generation != lease):
                raise OutcomeStaleError(
                    "work cancellation request does not match the active attempt")
            if (effect is None or effect.intent_id != intent_value
                    or effect.payload.get("attempt_id") != attempt_value
                    or effect.payload.get("state") not in {"intended", "uncertain"}):
                raise OutcomeStaleError(
                    "work cancellation request requires the exact unresolved effect")
            effect_key = effect.payload.get("effect_key")
            same_key = sorted(
                (item for item in state.effects.values()
                 if item.intent_id == intent_value
                 and item.payload.get("attempt_id") == attempt_value
                 and item.payload.get("effect_key") == effect_key),
                key=lambda item: item.seq)
            if not same_key or same_key[-1].record_id != effect_reference:
                raise OutcomeStaleError(
                    "work cancellation request effect is not the latest receipt")
            receipt = effect.payload.get("observed_receipt") or {}
            if receipt.get("effect_kind") != "project_backend":
                raise OutcomeValidationError(
                    "journaled cancellation currently requires a project backend effect")
            link_id = R.identifier(receipt.get("link_id"), "effect.link_id")
            scope_ref = R.identifier(receipt.get("scope_ref"), "effect.scope_ref")
            scope_epoch = R.integer(receipt.get("scope_epoch"),
                                    "effect.scope_epoch", minimum=1)
            if (effect.payload.get("lease_generation") != lease
                    or effect.payload.get("revision_hash") != revision):
                raise OutcomeStaleError(
                    "work cancellation request lease or revision differs from effect")
            if cause == "revocation" and (
                    work.project_ref is None or work.project_link_id != link_id):
                raise OutcomeStaleError(
                    "revocation cancellation does not match work's project link")
            if any(request.intent_id == intent_value
                   and request.payload.get("attempt_id") == attempt_value
                   and request.payload.get("status") == "pending"
                   for request in state.cancellation_requests.values()):
                raise OutcomeConflictError(
                    "the active attempt already has a pending cancellation request")
            payload = {
                "schema": R.WORK_CANCELLATION_REQUEST_SCHEMA,
                "work_id": work_value,
                "attempt_id": attempt_value,
                "revision_hash": revision,
                "lease_generation": lease,
                "effect_ref": effect_reference,
                "effect_key": effect_key,
                "cause": cause,
                "reason": reason_value,
                "link_id": link_id,
                "scope_ref": scope_ref,
                "scope_epoch": scope_epoch,
                "status": "pending",
                "request_hash": fingerprint,
            }
            return _Pending(R.WORK_CANCELLATION_REQUESTED, intent_value,
                            payload, actor_value, None, None, None,
                            fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        from .worker import signal_attempt_cancel

        signal_attempt_cancel(self, attempt_value)
        return {
            "intent_id": intent_value,
            "work_id": work_value,
            "attempt_id": attempt_value,
            "effect_ref": effect_reference,
            "request_ref": record.record_id,
            "status": "pending",
            "duplicate": result.duplicate,
            "record": record.to_dict(),
        }

    def finalize_work_cancellation(
            self, intent_id: str, request_ref: str, *,
            actor: Any = None, now_ms: int | None = None
            ) -> dict[str, Any]:
        """Finalize a pending request after its exact effect is resolved.

        Revocation is deliberately ordered after effect closure and before the
        linked work interruption. Deterministic idempotency keys let a retry
        resume after either intermediate append.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        request_id = R.ref(request_ref, "request_ref")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        state = self.materialize()
        request = state.cancellation_requests.get(request_id)
        if request is None or request.intent_id != intent_value:
            raise OutcomeNotFoundError(
                "work cancellation request does not exist")
        data = request.payload
        if data.get("status") == "resolved":
            return {
                "intent_id": intent_value,
                "request_ref": request_id,
                "status": "resolved",
                "effect_terminal_ref": data.get("effect_terminal_ref"),
                "revocation_ref": data.get("revocation_ref"),
                "interruption_ref": data.get("interruption_ref"),
                "duplicate": True,
            }
        effects = sorted(
            (effect for effect in state.effects.values()
             if effect.intent_id == intent_value
             and effect.payload.get("attempt_id") == data.get("attempt_id")
             and effect.payload.get("effect_key") == data.get("effect_key")),
            key=lambda effect: effect.seq)
        if not effects:
            raise OutcomeNotFoundError(
                "requested cancellation effect does not exist")
        terminal_effect = effects[-1]
        if terminal_effect.payload.get("state") in {"intended", "uncertain"}:
            raise OutcomeTransitionError(
                "work cancellation requires effect reconciliation first")
        if (terminal_effect.payload.get("attempt_id") != data.get("attempt_id")
                or terminal_effect.payload.get("effect_key")
                != data.get("effect_key")):
            raise OutcomeStaleError(
                "resolved effect does not match the cancellation request")
        terminal_receipt = terminal_effect.payload.get("observed_receipt") or {}
        if (terminal_receipt.get("effect_kind") != "project_backend"
                or terminal_receipt.get("link_id") != data.get("link_id")
                or terminal_receipt.get("scope_ref") != data.get("scope_ref")
                or terminal_receipt.get("scope_epoch") != data.get("scope_epoch")):
            raise OutcomeStaleError(
                "resolved backend receipt does not match the cancellation request")

        revocation_ref_value: str | None = None
        if data.get("cause") == "revocation":
            if _unresolved_backend_effects(
                    state, intent_value, link_id=data["link_id"]):
                raise OutcomeTransitionError(
                    "project scope has another unresolved backend effect")
            revoke_key = f"cancel-revoke-{request_id}"
            existing = state.idempotency.get(revoke_key)
            if existing is not None:
                revocation_ref_value = existing.record_id
            else:
                external_revoke = next((item for item in state.records
                    if item.intent_id == intent_value
                    and item.event == R.PROJECT_SCOPE_REVOKED
                    and item.payload.get("link_id") == data["link_id"]
                    and item.payload.get("scope_ref") == data["scope_ref"]
                    and item.payload.get("epoch") == data["scope_epoch"] + 1),
                    None)
                if external_revoke is not None:
                    revocation_ref_value = external_revoke.record_id
                else:
                    if state.project_scope_epochs.get(data["link_id"]) != data["scope_epoch"]:
                        raise OutcomeStaleError(
                            "project scope changed after cancellation was requested")
                    revoked = self.revoke_project_scope(
                        intent_value, data["link_id"], actor=actor_value,
                        reason=data["reason"], idempotency_key=revoke_key,
                        now_ms=now_ms)
                    revocation_ref_value = revoked["record_id"]

        interrupt_key = f"cancel-interrupt-{request_id}"
        existing_interruption = self.materialize().idempotency.get(interrupt_key)
        if existing_interruption is not None:
            interruption_ref = existing_interruption.record_id
        else:
            interrupted = self.interrupt_work(
                intent_value, data["work_id"], data["cause"],
                reason=data["reason"],
                expected_revision_hash=data["revision_hash"],
                revocation_ref=revocation_ref_value,
                actor=actor_value, idempotency_key=interrupt_key,
                now_ms=now_ms)
            interruption_ref = interrupted["record_id"]

        terminal_effect = self.materialize().effects.get(terminal_effect.record_id)
        if terminal_effect is None:
            raise OutcomeIntegrityError(
                "resolved cancellation effect disappeared during finalization")
        finalize_request = {
            "request_ref": request_id,
            "effect_terminal_ref": terminal_effect.record_id,
            "revocation_ref": revocation_ref_value,
            "interruption_ref": interruption_ref,
            "status": "resolved",
        }
        fingerprint = _request_key(
            R.WORK_CANCELLATION_FINALIZED, intent_value, finalize_request)
        payload = {
            "schema": R.WORK_CANCELLATION_FINALIZED_SCHEMA,
            **finalize_request,
            "request_hash": fingerprint,
        }
        result = self._execute(
            lambda current: _Pending(
                R.WORK_CANCELLATION_FINALIZED, intent_value, payload,
                actor_value, None, None, None, fingerprint),
            idempotency_key=f"cancel-finalize-{request_id}",
            request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "request_ref": request_id,
            "status": "resolved",
            "effect_terminal_ref": terminal_effect.record_id,
            "revocation_ref": revocation_ref_value,
            "interruption_ref": interruption_ref,
            "record_id": record.record_id,
            "duplicate": result.duplicate,
        }

    def retry_work(self, intent_id: str, work_id: str, *,
                   reason: Any = "retry requested", actor: Any = None,
                   idempotency_key: str | None = None,
                   now_ms: int | None = None) -> dict[str, Any]:
        """Re-queue failed work, preserving its prior attempt history."""
        intent_value = R.identifier(intent_id, "intent_id")
        work_value = R.identifier(work_id, "work_id")
        reason_value = R.text(reason, "reason", limit=R.MAX_SHORT)
        assert reason_value is not None
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {"intent_id": intent_value, "work_id": work_value,
                   "state": "queued", "reason": reason_value}
        fingerprint = _request_key(R.WORK_TRANSITIONED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            item = _work(state, intent_value, work_value)
            if is_paired_study_version(item.details.get("study_protocol_version")):
                raise OutcomeTransitionError(
                    "v4 study work cannot be retried or requeued")
            if item.state != "failed":
                raise OutcomeTransitionError(
                    f"work {work_value!r} is {item.state}; only failed work can retry")
            if item.revision_hash != materialized.revision_hash:
                raise OutcomeStaleError(
                    "failed work is bound to a superseded intent revision")
            payload = {
                "schema": R.WORK_TRANSITION_SCHEMA,
                "work_id": work_value,
                "from_state": "failed",
                "to_state": "queued",
                "reason": reason_value,
                "revision_ref": None,
                "request_hash": fingerprint,
            }
            return _Pending(R.WORK_TRANSITIONED, intent_value, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        item = result.state.work[work_value]
        return {
            "work_id": work_value,
            "intent_id": intent_value,
            "state": item.state,
            "duplicate": result.duplicate,
            "record_id": result.records[0].record_id,
            "record": result.records[0].to_dict(),
        }

    # -- generic events --------------------------------------------------

    def append_event(
            self, intent_id: str, event_type: str, payload: Any = None, *,
            correlation_id: str | None = None,
            causation_id: str | None = None, actor: Any = None,
            expected_revision_hash: str | None = None,
            idempotency_key: str | None = None,
            precondition: Callable[[S.OutcomeState], None] | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        kind = R.event_name(event_type, "event_type")
        data = R.canonical_payload(payload or {}, "payload")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        correlation = R.ref(
            correlation_id, "correlation_id", required=False)
        causation = R.ref(causation_id, "causation_id", required=False)
        expected_revision = (None if expected_revision_hash is None
                             else R._hash(expected_revision_hash,
                                         "expected_revision_hash"))
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "kind": kind,
            "data": data,
            "correlation_id": correlation,
            "causation_id": causation,
        }
        if expected_revision is not None:
            request["expected_revision_hash"] = expected_revision
        fingerprint = _request_key(R.EVENT_APPENDED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            from .portable_checkpoint import remote_fence_pending
            if (remote_fence_pending(state, intent_value)
                    and kind not in {
                        "assignment.remote_fence_requested",
                        "assignment.remote_fence_recorded"}):
                raise OutcomeTransitionError(
                    "intent events are blocked until the pending SSH handoff is completed")
            if (expected_revision is not None
                    and materialized.current_revision.revision_hash
                    != expected_revision):
                raise OutcomeStaleError(
                    "event pin revision is no longer current")
            if (kind.startswith("project_work.")
                    and data.get("revision_hash")
                    != materialized.current_revision.revision_hash):
                raise OutcomeStaleError(
                    "project work event pin revision is no longer current")
            if kind == "grant.revoked":
                revocation = data.get("epoch", 1)
                targets = data.get("targets") or []
                pending = _unresolved_effects(
                    state, intent_value, actor="dev_manager_adapter")
                for item in pending:
                    observed = item.payload.get("observed_receipt") or {}
                    effect_epoch = observed.get("grant_epoch", 1)
                    effect_target = item.payload.get("target")
                    if (isinstance(revocation, int)
                            and not isinstance(revocation, bool)
                            and isinstance(effect_epoch, int)
                            and not isinstance(effect_epoch, bool)
                            and revocation >= effect_epoch
                            and (not targets or effect_target in targets)):
                        raise OutcomeTransitionError(
                            "a host effect grant is in flight; revoke it at the "
                            "host authority and reconcile before recording the "
                            "local revocation")
            elif kind == "assignment.checkpoint":
                from .portable_checkpoint import validate_checkpoint_event
                validate_checkpoint_event(
                    state, intent_value, data,
                    idempotency_key=(key or ""))
            elif kind == "assignment.remote_fence_requested":
                from .portable_checkpoint import validate_remote_fence_request
                validate_remote_fence_request(
                    state, intent_value, data,
                    idempotency_key=(key or ""))
            elif kind == "assignment.remote_fence_recorded":
                from .portable_checkpoint import validate_remote_fence_receipt
                validate_remote_fence_receipt(
                    state, intent_value, data,
                    idempotency_key=(key or ""))
            elif kind == "assignment.resume_started":
                from .portable_checkpoint import validate_resume_started
                validate_resume_started(
                    state, intent_value, data,
                    idempotency_key=(key or ""))
            body = {
                "schema": R.EVENT_SCHEMA,
                "kind": kind,
                "data": data,
                "request_hash": fingerprint,
            }
            return _Pending(
                R.EVENT_APPENDED, intent_value, body, actor_value, None,
                correlation, causation, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            precondition=precondition,
            now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "event_ref": record.record_id,
            "seq": record.seq,
            "cursor": record.seq,
            "duplicate": result.duplicate,
            "record": record.to_dict(),
        }

    # -- reserved S1-B/C records ----------------------------------------

    def authorize_inference_fallback(
            self, intent_id: str, *, attempt_id: str,
            failed_attempt_id: str, gate_id: str, decision_ref: str,
            model_ref: str, endpoint_ref: str, input_digest: str,
            max_input_tokens: int, max_output_tokens: int,
            max_duration_ms: int, quota_reservation_id: str,
            project_link_id: str | None = None,
            scope_epoch: int | None = None,
            authorization_id: str | None = None, actor: Any = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Journal a gate-approved, bounded inference fallback authorization.

        This records authorization only; it performs no model request. The
        gate's action digest must equal the digest of every supplied bound.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        auth_id = _entity_id(authorization_id, "inference-auth", None)
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        revision = self.materialize().intent(intent_value).revision_hash
        link_id = R.ref(project_link_id, "project_link_id", required=False)
        epoch = (None if scope_epoch is None else
                 R.integer(scope_epoch, "scope_epoch", minimum=1))
        action_digest = R.inference_authorization_action_digest(
            intent_value, revision, R.identifier(attempt_id, "attempt_id"),
            R.identifier(failed_attempt_id, "failed_attempt_id"),
            R.ref(model_ref, "model_ref"), R.ref(endpoint_ref, "endpoint_ref"),
            R._hash(input_digest, "input_digest"),
            R.integer(max_input_tokens, "max_input_tokens", minimum=1),
            R.integer(max_output_tokens, "max_output_tokens", minimum=1),
            R.integer(max_duration_ms, "max_duration_ms", minimum=1),
            R.identifier(quota_reservation_id, "quota_reservation_id"),
            link_id, epoch)
        request = {
            "authorization_id": auth_id,
            "attempt_id": attempt_id,
            "failed_attempt_id": failed_attempt_id,
            "gate_id": gate_id,
            "decision_ref": decision_ref,
            "revision_hash": revision,
            "model_ref": model_ref,
            "endpoint_ref": endpoint_ref,
            "input_digest": input_digest,
            "max_input_tokens": max_input_tokens,
            "max_output_tokens": max_output_tokens,
            "max_duration_ms": max_duration_ms,
            "quota_reservation_id": quota_reservation_id,
            "project_link_id": link_id,
            "scope_epoch": epoch,
            "action_digest": action_digest,
        }
        fingerprint = _request_key(R.INFERENCE_AUTHORIZED, intent_value, request)
        payload = dict(request, schema=R.INFERENCE_AUTHORIZATION_SCHEMA,
                       request_hash=fingerprint)
        result = self._execute(
            lambda state: _Pending(R.INFERENCE_AUTHORIZED, intent_value,
                                   payload, actor_value, None, None, None,
                                   fingerprint),
            request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "authorization_id": auth_id,
                "authorization_ref": record.record_id,
                "action_digest": action_digest,
                "duplicate": result.duplicate, "record": record.to_dict()}

    def start_inference_request(
            self, intent_id: str, authorization_id: str, *, request_id: str,
            actor: Any = None, now_ms: int | None = None) -> dict[str, Any]:
        """Durably mark the single inference request before transport begins."""
        intent_value = R.identifier(intent_id, "intent_id")
        auth_id = R.identifier(authorization_id, "authorization_id")
        request_id_value = R.identifier(request_id, "request_id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        state = self.materialize()
        auth = state.inference_authorizations.get(auth_id)
        if auth is None or auth.intent_id != intent_value:
            raise OutcomeNotFoundError("inference authorization does not exist")
        fields = {"authorization_id": auth_id, "request_id": request_id_value,
                  "attempt_id": auth.payload["attempt_id"],
                  "revision_hash": auth.payload["revision_hash"],
                  "input_digest": auth.payload["input_digest"]}
        fingerprint = _request_key(R.INFERENCE_REQUEST_STARTED,
                                   intent_value, fields)
        payload = dict(fields, schema=R.INFERENCE_REQUEST_SCHEMA,
                       request_hash=fingerprint)
        result = self._execute(
            lambda current: _Pending(
                R.INFERENCE_REQUEST_STARTED, intent_value, payload,
                actor_value, None, None, None, fingerprint),
            request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "authorization_id": auth_id,
                "request_id": request_id_value, "record_id": record.record_id,
                "duplicate": result.duplicate, "record": record.to_dict()}

    def record_inference_receipt(
            self, intent_id: str, authorization_id: str, *,
            status: str, output_digest: str | None = None,
            tokens_used: int = 0, http_status: int | None = None,
            actor: Any = None, now_ms: int | None = None) -> dict[str, Any]:
        """Record one complete or ambiguous response for a started request."""
        intent_value = R.identifier(intent_id, "intent_id")
        auth_id = R.identifier(authorization_id, "authorization_id")
        state = self.materialize()
        request_start = state.inference_requests.get(auth_id)
        if request_start is None or request_start.intent_id != intent_value:
            raise OutcomeNotFoundError("inference request start does not exist")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        fields = {"authorization_id": auth_id,
                  "request_id": request_start.payload["request_id"],
                  "status": status, "output_digest": output_digest,
                  "tokens_used": tokens_used, "http_status": http_status}
        fingerprint = _request_key(R.INFERENCE_RECEIPT, intent_value, fields)
        payload = dict(fields, schema=R.INFERENCE_RECEIPT_SCHEMA,
                       request_hash=fingerprint)
        result = self._execute(
            lambda current: _Pending(R.INFERENCE_RECEIPT, intent_value,
                                     payload, actor_value, None, None, None,
                                     fingerprint),
            request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "authorization_id": auth_id,
                "status": status, "record_id": record.record_id,
                "duplicate": result.duplicate, "record": record.to_dict()}

    def record_gate(
            self, intent_id: str, gate_id: str, *, required: bool = True,
            revision_hash: str | None = None, action_digest: Any = None,
            target: Any = None, expected_base: Any = None,
            policy_version: Any = None, expires_at: int | None = None,
            evidence_refs: Any = (), detail: Any = None,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        gate = R.identifier(gate_id, "gate_id")
        required_value = R.boolean(required, "required")
        revision = (None if revision_hash is None
                    else R._hash(revision_hash, "revision_hash"))
        action = R.ref(action_digest, "action_digest", required=False)
        target_value = R.ref(target, "target", required=False)
        base = R.ref(expected_base, "expected_base", required=False)
        policy = R.text(policy_version, "policy_version", limit=R.MAX_SHORT,
                        required=False)
        expires = (None if expires_at is None
                   else R.timestamp(expires_at, "expires_at"))
        evidence = R.ref_list(
            evidence_refs, "evidence_refs", limit=R.MAX_EVIDENCE_REFS)
        detail_value = R.detail_text(detail, "detail")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "gate_id": gate,
            "required": required_value,
            "revision_hash": revision,
            "action_digest": action,
            "target": target_value,
            "expected_base": base,
            "policy_version": policy,
            "expires_at": expires,
            "evidence_refs": evidence,
            "detail": detail_value,
        }
        fingerprint = _request_key(R.GATE_CREATED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            current = materialized.current_revision
            if revision is not None and revision != current.revision_hash:
                raise OutcomeStaleError(
                    "a new gate must bind the current intent revision")
            payload = dict(request)
            payload.pop("intent_id")
            payload["revision_hash"] = current.revision_hash
            payload["schema"] = R.GATE_SCHEMA
            payload["request_hash"] = fingerprint
            return _Pending(
                R.GATE_CREATED, intent_value, payload, actor_value, None,
                None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "gate_id": gate,
            "gate_ref": record.record_id,
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    def record_decision(
            self, intent_id: str, gate_id: str, decision: str, *,
            revision_hash: str | None = None, action_digest: Any = None,
            target: Any = None, expected_base: Any = None,
            policy_version: Any = None, evidence_refs: Any = (),
            detail: Any = None, actor: Any = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None,
            precondition: Any = None) -> dict[str, Any]:
        """Append a decision from a trusted caller after identity checks.

        ``precondition``, if given, is called with the journal state under
        the journal lock, just before the decision is appended, and may raise
        to refuse. Callers use it to re-check conditions that a check made
        before the lock could miss (a decision or effect that landed meanwhile).

        This canonical store primitive validates the gate and its bindings but
        does not authenticate the caller. User-facing integrations must
        establish operator authority before invoking it; currently that path
        is the TTY-confirmed CLI. Actor is audit metadata only.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        gate = R.identifier(gate_id, "gate_id")
        decision_value = R.text(decision, "decision", limit=64)
        if decision_value not in R.DECISIONS:
            raise OutcomeValidationError(
                f"decision must be one of {R.DECISIONS}")
        revision = (None if revision_hash is None
                    else R._hash(revision_hash, "revision_hash"))
        action = R.ref(action_digest, "action_digest", required=False)
        target_value = R.ref(target, "target", required=False)
        base = R.ref(expected_base, "expected_base", required=False)
        policy = R.text(policy_version, "policy_version", limit=R.MAX_SHORT,
                        required=False)
        evidence = R.ref_list(
            evidence_refs, "evidence_refs", limit=R.MAX_EVIDENCE_REFS)
        detail_value = R.detail_text(detail, "detail")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "gate_id": gate,
            "decision": decision_value,
            "revision_hash": revision,
            "action_digest": action,
            "target": target_value,
            "expected_base": base,
            "policy_version": policy,
            "evidence_refs": evidence,
            "detail": detail_value,
        }
        fingerprint = _request_key(R.DECISION_RECORDED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            gate_record = state.gates.get(gate)
            if gate_record is None or gate_record.intent_id != intent_value:
                raise OutcomeNotFoundError(f"gate {gate!r} does not exist")
            gate_payload = gate_record.payload
            gate_revision = gate_payload.get("revision_hash")
            resolved_revision = revision or gate_revision
            if resolved_revision != gate_revision:
                raise OutcomeStaleError(
                    "the decision revision does not match its gate")
            if precondition is not None:
                precondition(state)
            payload = {
                "schema": R.DECISION_SCHEMA,
                "gate_id": gate,
                "decision": decision_value,
                "revision_hash": resolved_revision,
                "action_digest": (action if action is not None
                                  else gate_payload.get("action_digest")),
                "target": (target_value if target_value is not None
                           else gate_payload.get("target")),
                "expected_base": (base if base is not None
                                  else gate_payload.get("expected_base")),
                "policy_version": (policy if policy is not None
                                   else gate_payload.get("policy_version")),
                "evidence_refs": evidence,
                "detail": detail_value,
                "request_hash": fingerprint,
            }
            return _Pending(
                R.DECISION_RECORDED, intent_value, payload, actor_value,
                None, None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "gate_id": gate,
            "decision": decision_value,
            "decision_ref": record.record_id,
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    def record_evidence(
            self, intent_id: str, *, source: Any, evidence_id: Any = None,
            artifact_digest: Any = None, method: Any = None,
            coverage: Any = None, freshness: str = "current",
            refs: Any = (), detail: Any = None, revision_hash: str | None = None,
            require_current_revision: bool = False,
            precondition: Callable[[S.OutcomeState], None] | None = None,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Append evidence supplied by a trusted internal integration.

        This journal primitive validates schema and revision binding, but does
        not authenticate the source, refs, or actor. User-facing adapters must
        establish provenance before calling it; actor remains audit metadata.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        source_value = R.text(source, "source", limit=R.MAX_SHORT)
        assert source_value is not None
        evidence_key = (None if evidence_id is None
                        else R.identifier(evidence_id, "evidence_id"))
        artifact = R.ref(artifact_digest, "artifact_digest", required=False)
        method_value = R.text(method, "method", limit=R.MAX_SHORT,
                              required=False)
        coverage_value = R.text(coverage, "coverage", limit=R.MAX_SHORT,
                                required=False)
        freshness_value = R.text(freshness, "freshness", limit=64)
        if freshness_value not in R.EVIDENCE_FRESHNESS:
            raise OutcomeValidationError(
                f"freshness must be one of {sorted(R.EVIDENCE_FRESHNESS)}")
        refs_value = R.ref_list(refs, "refs")
        detail_value = R.detail_text(detail, "detail")
        revision = (None if revision_hash is None
                    else R._hash(revision_hash, "revision_hash"))
        require_current = R.boolean(
            require_current_revision, "require_current_revision")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "evidence_id": evidence_key,
            "source": source_value,
            "artifact_digest": artifact,
            "method": method_value,
            "coverage": coverage_value,
            "freshness": freshness_value,
            "refs": refs_value,
            "detail": detail_value,
            "revision_hash": revision,
        }
        fingerprint = _request_key(R.EVIDENCE_RECORDED, intent_value, request)

        def ensure_current_revision(state: S.OutcomeState) -> None:
            if precondition is not None:
                precondition(state)
            if not require_current:
                return
            current = state.intent(intent_value).current_revision
            resolved = revision or current.revision_hash
            if resolved != current.revision_hash:
                raise OutcomeStaleError(
                    "evidence revision is no longer current")

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            current = materialized.current_revision
            resolved = revision or current.revision_hash
            state.revision(intent_value, resolved)
            if require_current and resolved != current.revision_hash:
                raise OutcomeStaleError(
                    "evidence revision is no longer current")
            payload = dict(request)
            payload.pop("intent_id")
            payload["revision_hash"] = resolved
            payload["schema"] = R.EVIDENCE_SCHEMA
            payload["request_hash"] = fingerprint
            return _Pending(
                R.EVIDENCE_RECORDED, intent_value, payload, actor_value,
                None, None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            precondition=(ensure_current_revision if require_current or precondition is not None else None),
            now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "evidence_id": evidence_key,
            "evidence_ref": record.record_id,
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    def record_effect(
            self, intent_id: str, attempt_id: str, effect_key: str, *,
            state_name: str, target: Any, expected_base: Any = None,
            observed_receipt: Mapping[str, Any] | None = None,
            lease_generation: Any = None, evidence_refs: Any = (),
            detail: Any = None, revision_hash: str | None = None,
            require_current_revision: bool = False,
            require_running_attempt: bool = False,
            grant_epoch: int | None = None,
            backend_mapping_id: Any = None,
            backend_link_id: Any = None, backend_scope_ref: Any = None,
            backend_scope_epoch: Any = None, backend_principal: Any = None,
            expected_backend_mapping_revision: Any = None,
            backend_request_digest: Any = None,
            backend_grant_epoch: Any = None,
            backend_reconcile_resolution: Any = None,
            backend_reconcile_attempt_id: Any = None,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        attempt = R.identifier(attempt_id, "attempt_id")
        effect = R.text(effect_key, "effect_key", limit=R.MAX_REF)
        effect_state = R.text(state_name, "state", limit=64)
        if effect_state not in R.EFFECT_STATES:
            raise OutcomeValidationError(
                f"effect state must be one of {R.EFFECT_STATES}")
        target_value = R.ref(target, "target", required=True)
        base = R.ref(expected_base, "expected_base", required=False)
        receipt = (None if observed_receipt is None
                   else R.canonical_payload(observed_receipt,
                                            "observed_receipt"))
        lease = (None if lease_generation is None
                 else R.lease_generation(lease_generation))
        evidence = R.ref_list(
            evidence_refs, "evidence_refs", limit=R.MAX_EVIDENCE_REFS)
        detail_value = R.detail_text(detail, "detail")
        revision = (None if revision_hash is None
                    else R._hash(revision_hash, "revision_hash"))
        if not isinstance(require_current_revision, bool):
            raise OutcomeValidationError(
                "require_current_revision must be a boolean")
        if not isinstance(require_running_attempt, bool):
            raise OutcomeValidationError(
                "require_running_attempt must be a boolean")
        epoch = (None if grant_epoch is None else
                 R.integer(grant_epoch, "grant_epoch", minimum=1))
        backend_mapping = (None if backend_mapping_id is None
                           else R.identifier(backend_mapping_id,
                                             "backend_mapping_id"))
        expected_backend_revision = (None if expected_backend_mapping_revision is None
                                     else R.integer(expected_backend_mapping_revision,
                                                    "expected_backend_mapping_revision",
                                                    minimum=1))
        if (backend_mapping is None) != (expected_backend_revision is None):
            raise OutcomeValidationError(
                "backend mapping fencing requires both mapping id and revision")
        if (backend_mapping is None) != (backend_request_digest is None):
            raise OutcomeValidationError(
                "backend fencing requires a request digest")
        backend_link = (None if backend_link_id is None else R.identifier(backend_link_id, "backend_link_id"))
        scope_ref = (None if backend_scope_ref is None else R.identifier(backend_scope_ref, "backend_scope_ref"))
        scope_epoch = (None if backend_scope_epoch is None else R.integer(backend_scope_epoch, "backend_scope_epoch", minimum=1))
        scope_principal = (None if backend_principal is None else R.text(backend_principal, "backend_principal", limit=128))
        if backend_mapping is not None and any(v is None for v in (backend_link, scope_ref, scope_epoch, scope_principal)):
            raise OutcomeValidationError("backend fencing requires an exact project scope")
        if backend_mapping is None and any(v is not None for v in (backend_link, scope_ref, scope_epoch, scope_principal)):
            raise OutcomeValidationError("project scope fencing requires a backend mapping")
        grant_epoch = (None if backend_grant_epoch is None else
                       R.integer(backend_grant_epoch, "backend_grant_epoch",
                                minimum=1))
        reconcile_resolution = (None if backend_reconcile_resolution is None else
                               R.text(backend_reconcile_resolution,
                                      "backend_reconcile_resolution", limit=32))
        reconcile_attempt = (None if backend_reconcile_attempt_id is None else
                             R.identifier(backend_reconcile_attempt_id,
                                          "backend_reconcile_attempt_id"))
        if reconcile_resolution is not None and reconcile_attempt is None:
            raise OutcomeValidationError(
                "backend reconciliation requires the recorded attempt id")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "attempt_id": attempt,
            "effect_key": effect,
            "state": effect_state,
            "target": target_value,
            "expected_base": base,
            "observed_receipt": receipt,
            "lease_generation": lease,
            "evidence_refs": evidence,
            "detail": detail_value,
            "revision_hash": revision,
        }
        fingerprint = _request_key(R.EFFECT_RECORDED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            attempt_state = state.attempts.get(attempt)
            if attempt_state is None or attempt_state.intent_id != intent_value:
                raise OutcomeNotFoundError(
                    f"attempt {attempt!r} does not exist")
            materialized_intent = state.intent(intent_value)
            if require_running_attempt and attempt_state.state != "running":
                raise OutcomeTransitionError(
                    "a host effect requires a running attempt")
            if (require_running_attempt
                    and materialized_intent.state not in R.ACTIVE_INTENT_STATES):
                raise OutcomeTransitionError(
                    "a host effect requires an active intent")
            if backend_mapping is not None and attempt_state.state != "running":
                raise OutcomeTransitionError(
                    "only a running attempt can prepare a backend effect")
            if (backend_mapping is not None
                    and effect_state in {"intended", "uncertain"}):
                for cancellation in state.cancellation_requests.values():
                    cancel_payload = cancellation.payload
                    if (cancellation.intent_id != intent_value
                            or cancel_payload.get("status") != "pending"):
                        continue
                    same_attempt = (
                        cancel_payload.get("attempt_id") == attempt)
                    same_revoking_scope = (
                        cancel_payload.get("cause") == "revocation"
                        and cancel_payload.get("link_id") == backend_link
                        and cancel_payload.get("scope_epoch") == backend_scope_epoch)
                    if same_attempt or same_revoking_scope:
                        raise OutcomeTransitionError(
                            "a pending cancellation request blocks new backend effects")
            resolved = revision or attempt_state.revision_hash
            if resolved != attempt_state.revision_hash:
                raise OutcomeStaleError(
                    "the effect revision does not match its attempt")
            if (require_current_revision
                    and resolved != materialized_intent.current_revision.revision_hash):
                raise OutcomeStaleError(
                    "the effect attempt is not bound to the current intent revision")
            has_replacement = any(
                prior.intent_id == intent_value
                and prior.event == R.EVENT_APPENDED
                and prior.payload.get("kind") == "assignment.worker_replaced"
                and prior.payload.get("data", {}).get("attempt_id") == attempt
                for prior in state.records)
            if has_replacement and lease is None:
                raise OutcomeStaleError(
                    "replacement effects must present their lease generation")
            generation = (lease if lease is not None
                          else attempt_state.lease_generation)
            if generation != attempt_state.lease_generation:
                raise OutcomeStaleError(
                    "the effect lease generation does not match its attempt")
            if epoch is not None:
                for prior in state.records:
                    if (prior.event != R.EVENT_APPENDED
                            or prior.intent_id != intent_value
                            or prior.payload.get("kind") != "grant.revoked"):
                        continue
                    data = prior.payload.get("data") or {}
                    if not isinstance(data, Mapping):
                        continue
                    revoked_epoch = data.get("epoch", 1)
                    targets = data.get("targets") or []
                    if (isinstance(revoked_epoch, int)
                            and not isinstance(revoked_epoch, bool)
                            and revoked_epoch >= epoch
                            and (not targets or target_value in targets)):
                        raise OutcomeStaleError(
                            "the host grant is revoked before the effect")
            if backend_mapping is not None:
                work_state = state.work.get(attempt_state.work_id)
                if (work_state is None or work_state.project_link_id is None
                        or attempt_state.project_link_id != work_state.project_link_id
                        or backend_link != work_state.project_link_id):
                    raise OutcomeStaleError(
                        "backend effect link does not match the work's pinned project link")
                for prior in state.effects.values():
                    if (prior.intent_id == intent_value and
                            prior.payload.get("effect_key") == effect):
                        prior_receipt = prior.payload.get("observed_receipt") or {}
                        if prior_receipt.get("request_digest") == backend_request_digest:
                            raise OutcomeConflictError(
                                "backend effect already exists; reconcile it before retrying")
                        raise OutcomeConflictError(
                            "effect key is already used by another backend request")
                mapping = state.backend_mappings.get(backend_mapping)
                if mapping is None or mapping.intent_id != intent_value:
                    raise OutcomeNotFoundError(
                        f"backend mapping {backend_mapping!r} does not exist")
                if mapping.payload.get("mapping_revision") != expected_backend_revision:
                    raise OutcomeStaleError(
                        "the backend mapping revision is no longer current")
                if mapping.payload.get("backend_ref") != target_value:
                    raise OutcomeConflictError(
                        "the effect target does not match the backend mapping")
                link = state.project_links.get(backend_link)
                scope = state.project_scopes.get(backend_link)
                getuid = getattr(os, "getuid", None)
                expected_principal = f"local-user:{getuid()}" if callable(getuid) else None
                if (link is None or link.intent_id != intent_value
                        or link.payload.get("project_id") != mapping.payload.get("project_id")):
                    raise OutcomeStaleError("the selected project link is no longer active for this mapping")
                if (scope is None or scope.payload.get("scope_ref") != scope_ref
                        or scope.payload.get("epoch") != scope_epoch
                        or scope.payload.get("principal") != expected_principal
                        or scope_principal != expected_principal
                        or "write" not in scope.payload.get("capabilities", ())):
                    raise OutcomeStaleError("the selected project scope is stale or lacks write capability")
                if receipt is not None:
                    receipt.update({"link_id": backend_link, "scope_ref": scope_ref,
                                    "scope_epoch": scope_epoch})
                if grant_epoch is not None:
                    for prior in state.records:
                        if (prior.event == R.EVENT_APPENDED and
                                prior.intent_id == intent_value and
                                prior.payload.get("kind") == "grant.revoked"):
                            data = prior.payload.get("data") or {}
                            if isinstance(data, Mapping):
                                revoked_epoch = data.get("epoch", 1)
                                targets = data.get("targets") or []
                                if (isinstance(revoked_epoch, int) and
                                        revoked_epoch >= grant_epoch and
                                        (not targets or target_value in targets)):
                                    raise OutcomeStaleError(
                                        "the pilot grant is revoked before the effect")
            if reconcile_resolution is not None:
                prior = sorted(
                    (item for item in state.effects.values()
                     if item.intent_id == intent_value and
                     item.payload.get("effect_key") == effect),
                    key=lambda item: item.seq)
                if not prior:
                    raise OutcomeNotFoundError("the backend effect does not exist")
                latest = prior[-1]
                if (reconcile_attempt is not None and
                        latest.payload.get("attempt_id") != reconcile_attempt):
                    raise OutcomeConflictError(
                        "the backend effect belongs to another attempt")
                latest_state = latest.payload.get("state")
                if latest_state == "reconciled":
                    latest_receipt = latest.payload.get("observed_receipt") or {}
                    if latest_receipt.get("resolution") != reconcile_resolution:
                        raise OutcomeConflictError(
                            "the backend effect already has the opposite resolution")
                elif latest_state not in ("intended", "uncertain"):
                    raise OutcomeTransitionError(
                        "the backend effect is not unresolved")
            payload = dict(request)
            payload.pop("intent_id")
            payload["revision_hash"] = resolved
            payload["lease_generation"] = generation
            payload["schema"] = R.EFFECT_SCHEMA
            payload["request_hash"] = fingerprint
            return _Pending(
                R.EFFECT_RECORDED, intent_value, payload, actor_value, None,
                None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "effect_key": effect,
            "effect_ref": record.record_id,
            "attempt_id": attempt,
            "state": effect_state,
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    def record_outcome(
            self, intent_id: str, *, status: str = "satisfied",
            evidence_refs: Any = (), criteria_satisfied: Any = (),
            decision_ref: Any = None, summary: Any = None, detail: Any = None,
            revision_hash: str | None = None, actor: Any = None,
            idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        status_value = R.text(status, "status", limit=64)
        if status_value not in R.OUTCOME_STATUSES:
            raise OutcomeValidationError(
                f"outcome status must be one of {R.OUTCOME_STATUSES}")
        evidence = R.ref_list(
            evidence_refs, "evidence_refs", limit=R.MAX_EVIDENCE_REFS)
        criteria = R.criteria_list(criteria_satisfied, "criteria_satisfied")
        decision = R.ref(decision_ref, "decision_ref", required=False)
        summary_value = R.text(summary, "summary", limit=R.MAX_DETAIL,
                               required=False)
        detail_value = R.detail_text(detail, "detail")
        revision = (None if revision_hash is None
                    else R._hash(revision_hash, "revision_hash"))
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {
            "intent_id": intent_value,
            "status": status_value,
            "evidence_refs": evidence,
            "criteria_satisfied": criteria,
            "decision_ref": decision,
            "summary": summary_value,
            "detail": detail_value,
            "revision_hash": revision,
        }
        fingerprint = _request_key(R.OUTCOME_RECORDED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            materialized = state.intent(intent_value)
            current = materialized.current_revision
            if (status_value == "satisfied"
                    and _unresolved_effects(state, intent_value)):
                raise OutcomeTransitionError(
                    "intent cannot be satisfied while an effect is unresolved")
            resolved = revision or current.revision_hash
            state.revision(intent_value, resolved)
            if decision is not None:
                recorded = state.decisions.get(decision)
                if recorded is None or recorded.intent_id != intent_value:
                    raise OutcomeNotFoundError(
                        f"decision {decision!r} does not exist")
                if recorded.payload.get("revision_hash") != resolved:
                    raise OutcomeStaleError(
                        "the outcome decision is bound to another revision")
            payload = dict(request)
            payload.pop("intent_id")
            payload["revision_hash"] = resolved
            payload["schema"] = R.OUTCOME_SCHEMA
            payload["request_hash"] = fingerprint
            return _Pending(
                R.OUTCOME_RECORDED, intent_value, payload, actor_value, None,
                None, None, fingerprint)

        result = self._execute(
            build, idempotency_key=key, request_hash=fingerprint,
            now_ms=now_ms)
        record = result.records[0]
        return {
            "intent_id": intent_value,
            "status": status_value,
            "outcome_ref": record.record_id,
            "duplicate": result.duplicate,
            "record_id": record.record_id,
            "record": record.to_dict(),
        }

    # -- reads -----------------------------------------------------------

    def inspect(self, intent_id: str, *,
                events_limit: int = DEFAULT_EVENTS) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        limit = _limit(events_limit, "events_limit", MAX_EVENTS)
        scan, state = self._read_state()
        materialized = state.intent(intent_value)
        events = [record.to_dict() for record in state.records
                  if record.intent_id == intent_value]
        recent = events[-limit:]
        work = [item.to_dict() for item in state.work_for(intent_value)]
        attempts = [item.to_dict() for item in state.attempts_for(intent_value)]
        gates = [item.to_dict()
                 for item in _reserved_for(state.gates, intent_value)]
        decisions = [item.to_dict()
                     for item in state.decisions_for(intent_value)]
        evidence = [item.to_dict()
                    for item in _reserved_for(state.evidence, intent_value)]
        effects = [item.to_dict()
                   for item in _reserved_for(state.effects, intent_value)]
        outcomes = [item.to_dict()
                    for item in state.outcomes_for(intent_value)]
        current_outcomes = [
            item for item in state.outcomes_for(intent_value)
            if item.payload.get("revision_hash") == materialized.revision_hash
        ]
        return {
            "intent": materialized.summary(),
            "revisions": [item.to_dict() for item in materialized.revisions],
            "work": work,
            "project_links": [item.to_dict()
                              for item in state.project_links_for(intent_value)],
            "backend_mappings": [item.to_dict()
                                 for item in state.backend_mappings_for(intent_value)],
            "backend_conflicts": [item.to_dict()
                                  for item in state.backend_conflicts_for(intent_value)],
            "attempts": attempts,
            "events": recent,
            "event_count": len(events),
            "events_truncated": len(events) > len(recent),
            "gates": gates,
            "decisions": decisions,
            "evidence": evidence,
            "effects": effects,
            "outcomes": outcomes,
            "outcome": (current_outcomes[-1].to_dict()
                        if current_outcomes else None),
            "latest_outcome": outcomes[-1] if outcomes else None,
            "cursor": state.cursor,
            "journal": {
                "path": self.journal.as_posix(),
                "state": scan.state,
                "torn_bytes": scan.torn_bytes,
                "record_count": len(scan.records),
            },
        }

    def ready_work(self, intent_id: str, *,
                   limit: int = DEFAULT_ACTIVE) -> dict[str, Any]:
        """Return the deterministic, currently eligible work frontier.

        This is a read-only scheduling hint, not a reservation. Callers must
        still use ``queue_attempt`` or ``start_attempt``; those operations
        revalidate the intent revision and prerequisites under the journal
        lock before recording an attempt.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        bound = _limit(limit, "limit", MAX_ACTIVE)
        _, state = self._read_state()
        intent = state.intent(intent_value)
        eligible = []
        if intent.state in ("accepted", "running"):
            # Queueing an attempt does not transition its work item; it stays
            # queued until the attempt starts. Hide both queued and running
            # attempts so repeated frontier polling cannot hand the same work
            # to another scheduler claim.
            claimed = {
                attempt.work_id for attempt in state.attempts.values()
                if attempt.intent_id == intent_value
                and attempt.state in ("queued", "running")
            }
            eligible = [
                item for item in state.work_for(intent_value)
                if item.state == "queued"
                and (item.workflow_node is None
                     or item.workflow_node.get("node_type")
                     not in {"branch", "consultation"})
                and item.work_id not in claimed
                and item.revision_hash == intent.revision_hash
                and S._workflow_branch_prerequisites_satisfied(state, item)
                and not S._unresolved_work_prerequisites(state, item)
            ]
        selected = eligible[:bound]
        return {
            "intent_id": intent_value,
            "revision": intent.revision,
            "revision_hash": intent.revision_hash,
            "items": [item.to_dict() for item in selected],
            "count": len(selected),
            "truncated": len(eligible) > bound,
        }

    def link_project(self, intent_id: str, project_id: Any, *,
                     primary: Any = False, provenance: Any = "operator",
                     access_scope: Any = None, link_id: Any = None,
                     actor: Any = None, idempotency_key: str | None = None,
                     now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        project_value = R.identifier(project_id, "project_id")
        primary_value = R.boolean(primary, "primary")
        provenance_value = R.text(provenance, "provenance", limit=R.MAX_SHORT)
        assert provenance_value is not None
        scope_value = R.ref(access_scope, "access_scope", required=False)
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        link = _entity_id(link_id, "link", key)
        request = {"intent_id": intent_value, "link_id": link,
                   "project_id": project_value, "primary": primary_value,
                   "provenance": provenance_value, "access_scope": scope_value}
        fingerprint = _request_key(R.PROJECT_LINKED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            if link in state.project_link_ids:
                raise OutcomeConflictError(f"project link {link!r} was already used")
            payload = dict(request)
            payload.update({"schema": R.PROJECT_LINK_SCHEMA,
                            "state": "active", "request_hash": fingerprint})
            return _Pending(R.PROJECT_LINKED, intent_value, payload, actor_value,
                            None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "link_id": link,
                "project_id": project_value, "primary": primary_value,
                "duplicate": result.duplicate, "record_id": record.record_id,
                "record": record.to_dict()}

    def unlink_project(self, intent_id: str, link_id: str, *,
                       project_id: Any = None, provenance: Any = "operator",
                       reason: Any = None, actor: Any = None,
                       idempotency_key: str | None = None,
                       now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        link_value = R.identifier(link_id, "link_id")
        project_value = (None if project_id is None
                         else R.identifier(project_id, "project_id"))
        provenance_value = R.text(provenance, "provenance", limit=R.MAX_SHORT)
        reason_value = R.detail_text(reason, "reason")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None and provenance_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {"intent_id": intent_value, "link_id": link_value,
                   "project_id": project_value, "provenance": provenance_value,
                   "reason": reason_value}
        fingerprint = _request_key(R.PROJECT_UNLINKED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            link = state.project_links.get(link_value)
            if link is None or link.intent_id != intent_value:
                raise OutcomeNotFoundError(f"project link {link_value!r} does not exist")
            if _unresolved_backend_effects(
                    state, intent_value, link_id=link_value):
                raise OutcomeTransitionError(
                    "project link has an unresolved backend effect; "
                    "reconcile it before unlinking")
            resolved = link.payload.get("project_id") if project_value is None else project_value
            if resolved != link.payload.get("project_id"):
                raise OutcomeStaleError("project unlink project does not match link")
            payload = {"schema": R.PROJECT_LINK_SCHEMA, "link_id": link_value,
                       "project_id": resolved, "provenance": provenance_value,
                       "reason": reason_value, "request_hash": fingerprint}
            return _Pending(R.PROJECT_UNLINKED, intent_value, payload, actor_value,
                            None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "link_id": link_value,
                "project_id": record.payload["project_id"],
                "duplicate": result.duplicate, "record_id": record.record_id,
                "record": record.to_dict()}

    def grant_project_scope(self, intent_id: str, link_id: str,
                            capabilities: Iterable[str], *, actor: Any = None,
                            idempotency_key: str | None = None,
                            now_ms: int | None = None) -> dict[str, Any]:
        """Grant bounded local capabilities to the current OS user on one link."""
        getuid = getattr(os, "getuid", None)
        if not callable(getuid):
            raise OutcomeValidationError("local project scope requires an OS UID backend")
        principal = f"local-user:{getuid()}"
        intent_value = R.identifier(intent_id, "intent_id")
        link_value = R.identifier(link_id, "link_id")
        if isinstance(capabilities, (str, bytes)):
            raise OutcomeValidationError("capabilities must be a collection of read/write values")
        caps = sorted(set(capabilities))
        if not caps or any(item not in ("read", "write") for item in caps):
            raise OutcomeValidationError("capabilities must contain only read/write")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = R.idempotency_key(idempotency_key) if idempotency_key else None
        request = {"intent_id": intent_value, "link_id": link_value,
                   "capabilities": caps}
        fingerprint = _request_key(R.PROJECT_SCOPE_GRANTED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            link = state.project_links.get(link_value)
            if link is None or link.intent_id != intent_value:
                raise OutcomeNotFoundError(f"project link {link_value!r} does not exist")
            epoch_value = state.project_scope_epochs.get(link_value, 0) + 1
            scope_ref = f"scope-{link_value}-{epoch_value}"
            payload = {"schema": R.PROJECT_SCOPE_SCHEMA, "link_id": link_value,
                       "project_id": link.payload["project_id"], "principal": principal,
                       "capabilities": caps, "scope_ref": scope_ref,
                       "epoch": epoch_value, "provenance": "ozagia.local-os-uid.v1",
                       "request_hash": fingerprint}
            return _Pending(R.PROJECT_SCOPE_GRANTED, intent_value, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "link_id": link_value,
                "scope_ref": record.payload["scope_ref"], "epoch": record.payload["epoch"],
                "capabilities": caps, "duplicate": result.duplicate,
                "record_id": record.record_id, "record": record.to_dict()}

    def revoke_project_scope(self, intent_id: str, link_id: str, *,
                             actor: Any = None, reason: Any = None,
                             idempotency_key: str | None = None,
                             now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        link_value = R.identifier(link_id, "link_id")
        reason_value = R.detail_text(reason, "reason")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = R.idempotency_key(idempotency_key) if idempotency_key else None
        request = {"intent_id": intent_value, "link_id": link_value,
                   "reason": reason_value}
        fingerprint = _request_key(R.PROJECT_SCOPE_REVOKED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            link = state.project_links.get(link_value)
            scope = state.project_scopes.get(link_value)
            if link is None or link.intent_id != intent_value or scope is None:
                raise OutcomeNotFoundError("active project scope does not exist")
            if _unresolved_backend_effects(
                    state, intent_value, link_id=link_value):
                raise OutcomeTransitionError(
                    "project scope has an unresolved backend effect; "
                    "reconcile it before revoking the scope")
            epoch_value = state.project_scope_epochs[link_value] + 1
            payload = {"schema": R.PROJECT_SCOPE_SCHEMA, "link_id": link_value,
                       "project_id": link.payload["project_id"],
                       "scope_ref": scope.payload["scope_ref"], "epoch": epoch_value,
                       "reason": reason_value, "request_hash": fingerprint}
            return _Pending(R.PROJECT_SCOPE_REVOKED, intent_value, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        return {"intent_id": intent_value, "link_id": link_value,
                "epoch": result.records[0].payload["epoch"],
                "duplicate": result.duplicate, "record_id": result.records[0].record_id}

    def bind_project_backend(self, intent_id: str, project_id: str,
                              backend_id: str, backend_ref: str,
                              backend_revision: str, *,
                              capabilities: Mapping[str, Any] | None = None,
                              sync_status: str = "unknown",
                              mapping_id: Any = None, actor: Any = None,
                              idempotency_key: str | None = None,
                              now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        project_value = R.identifier(project_id, "project_id")
        backend_value = R.identifier(backend_id, "backend_id")
        backend_ref_value = R.ref(backend_ref, "backend_ref")
        backend_revision_value = R.ref(backend_revision, "backend_revision")
        capability_value = R.canonical_payload(capabilities or {}, "capabilities")
        sync_value = R.text(sync_status, "sync_status", limit=64)
        if sync_value not in R.BACKEND_SYNC_STATES:
            raise OutcomeValidationError(
                f"sync_status must be one of {R.BACKEND_SYNC_STATES}")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        mapping = _entity_id(mapping_id, "mapping", key)
        request = {"intent_id": intent_value, "mapping_id": mapping,
                   "project_id": project_value, "backend_id": backend_value,
                   "backend_ref": backend_ref_value,
                   "backend_revision": backend_revision_value,
                   "mapping_revision": 1,
                   "expected_mapping_revision": None,
                   "capabilities": capability_value,
                   "sync_status": sync_value}
        fingerprint = _request_key(R.PROJECT_BACKEND_MAPPED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            if not any(item.intent_id == intent_value
                       and item.payload.get("project_id") == project_value
                       for item in state.project_links.values()):
                raise OutcomeNotFoundError(
                    "project backend requires an active project link")
            if mapping in state.backend_mappings:
                raise OutcomeConflictError(f"backend mapping {mapping!r} already exists")
            payload = dict(request)
            payload.update({"schema": R.PROJECT_BACKEND_SCHEMA,
                            "request_hash": fingerprint})
            return _Pending(R.PROJECT_BACKEND_MAPPED, intent_value, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "mapping_id": mapping,
                "mapping_revision": 1, "duplicate": result.duplicate,
                "record_id": record.record_id, "record": record.to_dict()}

    def update_project_backend(self, intent_id: str, mapping_id: str,
                               backend_ref: str, backend_revision: str, *,
                               expected_mapping_revision: int,
                               capabilities: Mapping[str, Any] | None = None,
                               sync_status: str | None = None,
                               actor: Any = None,
                               idempotency_key: str | None = None,
                               now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        mapping_value = R.identifier(mapping_id, "mapping_id")
        backend_ref_value = R.ref(backend_ref, "backend_ref")
        backend_revision_value = R.ref(backend_revision, "backend_revision")
        expected = R.integer(expected_mapping_revision,
                             "expected_mapping_revision", minimum=1)
        capability_value = R.canonical_payload(capabilities or {}, "capabilities")
        sync_value = (None if sync_status is None
                      else R.text(sync_status, "sync_status", limit=64))
        if sync_value is not None and sync_value not in R.BACKEND_SYNC_STATES:
            raise OutcomeValidationError(
                f"sync_status must be one of {R.BACKEND_SYNC_STATES}")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {"intent_id": intent_value, "mapping_id": mapping_value,
                   "backend_ref": backend_ref_value,
                   "backend_revision": backend_revision_value,
                   "expected_mapping_revision": expected,
                   "capabilities": capability_value,
                   "sync_status": sync_value}
        fingerprint = _request_key(R.PROJECT_BACKEND_MAPPED, intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            current = state.backend_mappings.get(mapping_value)
            if current is None or current.intent_id != intent_value:
                raise OutcomeNotFoundError("backend mapping does not exist")
            if _unresolved_backend_effects(
                    state, intent_value, mapping_id=mapping_value):
                raise OutcomeTransitionError(
                    "backend mapping has an unresolved backend effect; "
                    "reconcile it before updating the mapping")
            if not any(item.intent_id == intent_value
                       and item.payload.get("project_id")
                       == current.payload.get("project_id")
                       for item in state.project_links.values()):
                raise OutcomeNotFoundError(
                    "backend mapping project link is inactive")
            payload = dict(current.payload)
            payload.update({"backend_ref": backend_ref_value,
                            "backend_revision": backend_revision_value,
                            "mapping_revision": expected + 1,
                            "expected_mapping_revision": expected,
                            "capabilities": capability_value,
                            "sync_status": (current.payload.get("sync_status")
                                             if sync_value is None else sync_value),
                            "request_hash": fingerprint})
            return _Pending(R.PROJECT_BACKEND_MAPPED, intent_value, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "mapping_id": mapping_value,
                "mapping_revision": record.payload["mapping_revision"],
                "duplicate": result.duplicate, "record_id": record.record_id,
                "record": record.to_dict()}

    def complete_backend_effect(
            self, intent_id: str, attempt_id: str, effect_key: str,
            mapping_id: str, *, mapping_revision: int, link_id: str,
            scope_ref: str, scope_epoch: int, principal: str,
            expected_backend_revision: str,
            state_name: str, observed_receipt: Mapping[str, Any],
            new_backend_revision: str | None = None,
            conflict_receipt: Mapping[str, Any] | None = None,
            no_write: bool = False,
            reconciliation: bool = False,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        """Atomically finish a prepared backend effect and project its result.

        This single journal event advances an applied mapping revision or
        records a failed CAS conflict. It only accepts the latest unresolved
        effect whose exact request, mapping and scope epoch match.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        attempt_value = R.identifier(attempt_id, "attempt_id")
        effect_value = R.text(effect_key, "effect_key", limit=R.MAX_REF)
        mapping_value = R.identifier(mapping_id, "mapping_id")
        mapping_version = R.integer(mapping_revision, "mapping_revision",
                                     minimum=1)
        link_value = R.identifier(link_id, "link_id")
        scope_value = R.identifier(scope_ref, "scope_ref")
        epoch_value = R.integer(scope_epoch, "scope_epoch", minimum=1)
        principal_value = R.text(principal, "principal", limit=128)
        expected_revision = R.ref(expected_backend_revision,
                                  "expected_backend_revision")
        terminal = R.text(state_name, "state_name", limit=32)
        if terminal not in {"applied", "failed"}:
            raise OutcomeValidationError("state_name must be applied or failed")
        receipt = R.canonical_payload(observed_receipt, "observed_receipt")
        new_revision = (None if new_backend_revision is None
                        else R.ref(new_backend_revision,
                                   "new_backend_revision"))
        conflict = (None if conflict_receipt is None else
                    R.canonical_payload(conflict_receipt, "conflict_receipt"))
        if not isinstance(no_write, bool):
            raise OutcomeValidationError("no_write must be a boolean")
        if not isinstance(reconciliation, bool):
            raise OutcomeValidationError("reconciliation must be a boolean")
        if terminal == "applied" and (new_revision is None or conflict is not None
                                      or no_write):
            raise OutcomeValidationError(
                "applied completion requires new_backend_revision only")
        if terminal == "failed" and (new_revision is not None
                                      or (no_write == (conflict is not None))):
            raise OutcomeValidationError(
                "failed completion requires either a no-write receipt or a conflict")
        request = {
            "attempt_id": attempt_value,
            "effect_key": effect_value,
            "mapping_id": mapping_value,
            "mapping_revision": mapping_version,
            "link_id": link_value,
            "scope_ref": scope_value,
            "scope_epoch": epoch_value,
            "principal": principal_value,
            "terminal_state": terminal,
            "request_digest": receipt.get("request_digest"),
            "expected_backend_revision": expected_revision,
            "new_backend_revision": new_revision,
            "observed_receipt": receipt,
            "conflict_receipt": conflict,
            "no_write": no_write,
            "reconciliation": reconciliation,
            "detail": ("backend effect applied" if terminal == "applied"
                       else "backend effect confirmed not written" if no_write
                       else "backend effect failed compare-and-swap"),
        }
        digest = _request_key(R.PROJECT_BACKEND_EFFECT_TERMINAL,
                              intent_value, request)
        payload = {"schema": R.BACKEND_EFFECT_TERMINAL_SCHEMA,
                   **request, "request_hash": digest}
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            attempt = state.attempts.get(attempt_value)
            if attempt is None or attempt.intent_id != intent_value:
                raise OutcomeNotFoundError("backend terminal attempt does not exist")
            mapping = state.backend_mappings.get(mapping_value)
            if mapping is None or mapping.intent_id != intent_value:
                raise OutcomeNotFoundError("backend terminal mapping does not exist")
            if (mapping.payload.get("mapping_revision") != mapping_version
                    or mapping.payload.get("backend_revision")
                    != request["expected_backend_revision"]):
                raise OutcomeStaleError("backend terminal mapping base is stale")
            link = state.project_links.get(link_value)
            scope = (state.project_scope_history.get((link_value, epoch_value))
                     if reconciliation else state.project_scopes.get(link_value))
            if (link is None or link.intent_id != intent_value
                    or link.payload.get("project_id")
                    != mapping.payload.get("project_id")
                    or scope is None or scope.intent_id != intent_value
                    or scope.payload.get("scope_ref") != scope_value
                    or scope.payload.get("epoch") != epoch_value
                    or scope.payload.get("principal") != principal_value
                    or "write" not in scope.payload.get("capabilities", ())):
                raise OutcomeStaleError(
                    "backend terminal project scope was revoked or replaced")
            effects = sorted(
                (item for item in state.effects.values()
                 if item.intent_id == intent_value
                 and item.payload.get("effect_key") == effect_value),
                key=lambda item: item.seq)
            if not effects:
                raise OutcomeNotFoundError("prepared backend effect does not exist")
            prepared = effects[-1]
            prepared_receipt = prepared.payload.get("observed_receipt") or {}
            if (prepared.payload.get("state") not in {"intended", "uncertain"}
                    or prepared.payload.get("attempt_id") != attempt_value
                    or prepared.payload.get("target")
                    != mapping.payload.get("backend_ref")
                    or prepared.payload.get("expected_base")
                    != mapping.payload.get("backend_revision")
                    or prepared_receipt.get("mapping_id") != mapping_value
                    or prepared_receipt.get("mapping_revision") != mapping_version
                    or prepared_receipt.get("link_id") != link_value
                    or prepared_receipt.get("scope_ref") != scope_value
                    or prepared_receipt.get("scope_epoch") != epoch_value
                    or prepared_receipt.get("request_digest")
                    != receipt.get("request_digest")
                    or receipt.get("link_id") != link_value
                    or receipt.get("scope_ref") != scope_value
                    or receipt.get("scope_epoch") != epoch_value
                    or receipt.get("backend_ref")
                    != mapping.payload.get("backend_ref")):
                raise OutcomeConflictError(
                    "backend terminal does not match the latest unresolved effect")
            if terminal == "applied":
                if conflict is not None:
                    raise OutcomeValidationError(
                        "applied backend completion cannot contain a conflict")
                if (receipt.get("observed_backend_revision")
                        != expected_revision
                        or receipt.get("new_backend_revision") != new_revision
                        or receipt.get("document_sha256") != new_revision):
                    raise OutcomeValidationError(
                        "applied backend receipt does not match its revision transition")
            else:
                if no_write:
                    if (conflict is not None
                            or receipt.get("expected_backend_revision")
                            != expected_revision
                            or receipt.get("observed_backend_revision")
                            != expected_revision):
                        raise OutcomeValidationError(
                            "no-write receipt must confirm the unchanged base")
                else:
                    assert conflict is not None
                    observed_revision = R.ref(
                        conflict.get("observed_backend_revision"),
                        "observed_backend_revision")
                    observed_ref = R.ref(conflict.get("observed_backend_ref"),
                                         "observed_backend_ref")
                    if (observed_revision == mapping.payload.get("backend_revision")
                            or observed_ref != mapping.payload.get("backend_ref")):
                        raise OutcomeValidationError(
                            "backend conflict must observe a different revision at the same ref")
                    if (receipt.get("expected_backend_revision")
                            != expected_revision
                            or receipt.get("observed_backend_revision")
                            != observed_revision):
                        raise OutcomeValidationError(
                            "backend conflict receipt does not match the observed revision")
            return _Pending(
                R.PROJECT_BACKEND_EFFECT_TERMINAL, intent_value,
                dict(payload), actor_value, None, None, None, digest)

        result = self._execute(build, idempotency_key=key,
                               request_hash=digest, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "attempt_id": attempt_value,
                "effect_key": effect_value, "mapping_id": mapping_value,
                "state": terminal, "duplicate": result.duplicate,
                "effect_ref": record.record_id,
                "mapping_revision": (mapping_version + 1
                                     if terminal == "applied"
                                     else mapping_version),
                "record": record.to_dict()}

    def record_project_backend_conflict(
            self, intent_id: str, mapping_id: str,
            expected_backend_revision: str, observed_backend_revision: str,
            observed_backend_ref: str, *, detail: Any = None,
            actor: Any = None, idempotency_key: str | None = None,
            now_ms: int | None = None) -> dict[str, Any]:
        intent_value = R.identifier(intent_id, "intent_id")
        mapping_value = R.identifier(mapping_id, "mapping_id")
        expected_value = R.ref(expected_backend_revision,
                               "expected_backend_revision")
        observed_revision = R.ref(observed_backend_revision,
                                  "observed_backend_revision")
        observed_ref = R.ref(observed_backend_ref, "observed_backend_ref")
        detail_value = R.detail_text(detail, "detail")
        actor_value = R.text(actor or self.actor, "actor", limit=R.MAX_ACTOR)
        assert actor_value is not None
        key = (R.idempotency_key(idempotency_key)
               if idempotency_key is not None else None)
        request = {"intent_id": intent_value, "mapping_id": mapping_value,
                   "expected_backend_revision": expected_value,
                   "observed_backend_revision": observed_revision,
                   "observed_backend_ref": observed_ref,
                   "detail": detail_value}
        fingerprint = _request_key(R.PROJECT_BACKEND_CONFLICT,
                                   intent_value, request)

        def build(state: S.OutcomeState) -> _Pending:
            state.intent(intent_value)
            mapping = state.backend_mappings.get(mapping_value)
            if mapping is None or mapping.intent_id != intent_value:
                raise OutcomeNotFoundError("backend mapping does not exist")
            project_id = mapping.payload.get("project_id")
            if not any(item.intent_id == intent_value
                       and item.payload.get("project_id") == project_id
                       for item in state.project_links.values()):
                raise OutcomeNotFoundError(
                    "backend mapping project link is inactive")
            current_revision = mapping.payload.get("backend_revision")
            if expected_value != current_revision:
                raise OutcomeStaleError(
                    "backend conflict expected revision is stale")
            if observed_revision == expected_value:
                raise OutcomeValidationError(
                    "backend conflict observed revision must differ from expected")
            payload = {"schema": R.PROJECT_BACKEND_SCHEMA,
                       "mapping_id": mapping_value,
                       "expected_backend_revision": expected_value,
                       "observed_backend_revision": observed_revision,
                       "observed_backend_ref": observed_ref,
                       "mapping_revision": mapping.payload.get("mapping_revision"),
                       "verification": "caller_reported_unverified",
                       "detail": detail_value,
                       "request_hash": fingerprint}
            return _Pending(R.PROJECT_BACKEND_CONFLICT, intent_value, payload,
                            actor_value, None, None, None, fingerprint)

        result = self._execute(build, idempotency_key=key,
                               request_hash=fingerprint, now_ms=now_ms)
        record = result.records[0]
        return {"intent_id": intent_value, "mapping_id": mapping_value,
                "conflict_id": record.record_id,
                "duplicate": result.duplicate,
                "record": record.to_dict()}

    def project_backend_operation(self, intent_id: str, mapping_id: str,
                                  operation: str) -> dict[str, Any]:
        """Report caller-recorded backend metadata without invoking it.

        Capability and sync flags are caller-recorded metadata, not proof that
        the backend advertises, is synchronized, authorizes or can execute it.
        """
        intent_value = R.identifier(intent_id, "intent_id")
        mapping_value = R.identifier(mapping_id, "mapping_id")
        operation_value = R.identifier(operation, "operation")
        state = self.materialize()
        state.intent(intent_value)
        mapping = state.backend_mappings.get(mapping_value)
        if mapping is None or mapping.intent_id != intent_value:
            raise OutcomeNotFoundError("backend mapping does not exist")
        project_id = mapping.payload.get("project_id")
        if not any(item.intent_id == intent_value
                   and item.payload.get("project_id") == project_id
                   for item in state.project_links.values()):
            raise OutcomeNotFoundError("backend mapping project link is inactive")
        capabilities = mapping.payload.get("capabilities") or {}
        recorded = capabilities.get(operation_value) is True
        return {
            "intent_id": intent_value,
            "mapping_id": mapping_value,
            "project_id": project_id,
            "backend_id": mapping.payload.get("backend_id"),
            "backend_revision": mapping.payload.get("backend_revision"),
            "mapping_revision": mapping.payload.get("mapping_revision"),
            "recorded_sync_status": mapping.payload.get("sync_status"),
            "sync_status_verified": False,
            "operation": operation_value,
            "recorded_as_supported": recorded,
            "authorization_established": False,
            "execution_established": False,
            "reason": ("recorded_as_supported" if recorded
                        else "not_recorded_as_supported"),
        }

    def follow(self, after_seq: int = 0, *, intent_id: str | None = None,
               limit: int = DEFAULT_FOLLOW,
               event_type: str | None = None) -> dict[str, Any]:
        cursor = R.integer(after_seq, "after_seq", minimum=0)
        bound = _limit(limit, "limit", MAX_FOLLOW)
        intent_value = (None if intent_id is None
                        else R.identifier(intent_id, "intent_id"))
        event_value = (None if event_type is None
                       else R.event_name(event_type, "event_type"))
        scan = self._scan()
        records = scan.records
        gap = None
        if records and cursor + 1 < records[0].seq:
            first = records[0].seq
            gap = {
                "expected_seq": cursor + 1,
                "first_available_seq": first,
                "missing": first - (cursor + 1),
            }
        candidates = [
            record for record in records
            if record.seq > cursor
            and (intent_value is None or record.intent_id == intent_value)
            and (event_value is None or record.event == event_value)
        ]
        selected = candidates[:bound]
        more = len(candidates) > bound
        next_cursor = selected[-1].seq if selected else cursor
        return {
            "records": [record.to_dict() for record in selected],
            "count": len(selected),
            "cursor": next_cursor,
            "next_cursor": next_cursor,
            "more": more,
            "truncated": more,
            "gap": gap,
            "tail_truncated": bool(scan.torn_bytes),
            "torn_bytes": scan.torn_bytes,
            "journal_state": scan.state,
        }

    def list_active(self, limit: int = DEFAULT_ACTIVE) -> dict[str, Any]:
        bound = _limit(limit, "limit", MAX_ACTIVE)
        _, state = self._read_state()
        active = [
            intent for intent in state.intents.values()
            if intent.state in R.ACTIVE_INTENT_STATES
        ]
        active.sort(key=lambda intent: (-intent.last_seq, intent.intent_id))
        selected = active[:bound]
        rows: list[dict[str, Any]] = []
        for intent in selected:
            work = state.work_for(intent.intent_id)
            attempts = state.attempts_for(intent.intent_id)
            decisions = state.decisions_for(intent.intent_id)
            approved = {
                decision.payload.get("gate_id") for decision in decisions
                if decision.payload.get("decision") == "approved"
            }
            gates = [
                gate for gate in state.gates.values()
                if gate.intent_id == intent.intent_id
            ]
            summary = intent.summary()
            summary["work_counts"] = _count_states(work)
            summary["attempt_counts"] = _count_states(attempts)
            summary["pending_gate_count"] = sum(
                1 for gate in gates
                if gate.payload.get("gate_id") not in approved)
            rows.append(summary)
        return {
            "intents": rows,
            "count": len(rows),
            "total": len(active),
            "truncated": len(active) > len(rows),
            "cursor": state.cursor,
        }


def _resolve_root(root: str | Path) -> Path:
    try:
        path = Path(root).expanduser().resolve(strict=True)
    except OSError as exc:
        raise OutcomeValidationError(
            f"repository root does not exist: {root}") from exc
    if not path.is_dir():
        raise OutcomeValidationError(f"repository root is not a directory: {path}")
    return path


def _limit(value: Any, name: str, hard: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise OutcomeValidationError(f"{name} must be an integer")
    if value < 1 or value > hard:
        raise OutcomeBoundsError(
            f"{name} must be between 1 and {hard}")
    return value


def _work(state: S.OutcomeState, intent_id: str,
          work_id: str) -> S.WorkItem:
    item = state.work.get(work_id)
    if item is None or item.intent_id != intent_id:
        raise OutcomeNotFoundError(f"work item {work_id!r} does not exist")
    return item


def _reserved_for(bucket: Mapping[str, S.ReservedRecord],
                  intent_id: str) -> list[S.ReservedRecord]:
    return sorted(
        (item for item in bucket.values() if item.intent_id == intent_id),
        key=lambda item: item.seq)


def _count_states(items: Iterable[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        value = item.state if hasattr(item, "state") else None
        if isinstance(value, str):
            counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def _attempt_result(item: S.Attempt, result: _WriteResult,
                    intent_id: str) -> dict[str, Any]:
    record = result.records[0]
    return {
        "attempt_id": item.attempt_id,
        "work_id": item.work_id,
        "intent_id": intent_id,
        "revision": item.revision,
        "revision_hash": item.revision_hash,
        "state": item.state,
        "outcome": item.outcome,
        "lease_generation": item.lease_generation,
        "duplicate": result.duplicate,
        "record_id": record.record_id,
        "record": record.to_dict(),
        "expertise_pins": [dict(pin) for pin in item.expertise_pins],
    }


# ---------------------------------------------------------------------------
# Module-level convenience API
# ---------------------------------------------------------------------------


def submit_intent(root: str | Path, requested_outcome: Any,
                  **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).submit_intent(requested_outcome, **kwargs)


def revise_intent(root: str | Path, intent_id: str, requested_outcome: Any,
                  **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).revise_intent(
        intent_id, requested_outcome, **kwargs)


def add_work(root: str | Path, intent_id: str, title: Any,
             **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).add_work(intent_id, title, **kwargs)


def queue_attempt(root: str | Path, intent_id: str, work_id: str,
                  **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).queue_attempt(intent_id, work_id, **kwargs)


def start_attempt(root: str | Path, intent_id: str, work_id: str,
                  **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).start_attempt(intent_id, work_id, **kwargs)


def finish_attempt(root: str | Path, intent_id: str, attempt_id: str,
                   outcome: str, **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).finish_attempt(
        intent_id, attempt_id, outcome, **kwargs)


def transition_intent(root: str | Path, intent_id: str, state_name: str,
                      **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).transition_intent(
        intent_id, state_name, **kwargs)


def cancel_intent(root: str | Path, intent_id: str,
                  **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).cancel_intent(intent_id, **kwargs)


def append_event(root: str | Path, intent_id: str, event_type: str,
                 payload: Any = None, **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).append_event(
        intent_id, event_type, payload, **kwargs)


def follow(root: str | Path, after_seq: int = 0, *,
           intent_id: str | None = None, limit: int = DEFAULT_FOLLOW,
           event_type: str | None = None) -> dict[str, Any]:
    return OutcomeStore(root).follow(
        after_seq, intent_id=intent_id, limit=limit, event_type=event_type)


def inspect_intent(root: str | Path, intent_id: str,
                   **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).inspect(intent_id, **kwargs)


def list_active(root: str | Path, limit: int = DEFAULT_ACTIVE) -> dict[str, Any]:
    return OutcomeStore(root).list_active(limit=limit)


def ready_work(root: str | Path, intent_id: str, *,
               limit: int = DEFAULT_ACTIVE) -> dict[str, Any]:
    return OutcomeStore(root).ready_work(intent_id, limit=limit)


def link_project(root: str | Path, intent_id: str, project_id: Any,
                 **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).link_project(intent_id, project_id, **kwargs)


def retry_work(root: str | Path, intent_id: str, work_id: str,
               **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).retry_work(intent_id, work_id, **kwargs)


def bind_project_backend(root: str | Path, intent_id: str, project_id: str,
                         backend_id: str, backend_ref: str,
                         backend_revision: str, **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).bind_project_backend(
        intent_id, project_id, backend_id, backend_ref, backend_revision,
        **kwargs)


def update_project_backend(root: str | Path, intent_id: str, mapping_id: str,
                           backend_ref: str, backend_revision: str,
                           **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).update_project_backend(
        intent_id, mapping_id, backend_ref, backend_revision, **kwargs)


def project_backend_operation(root: str | Path, intent_id: str, mapping_id: str,
                              operation: str) -> dict[str, Any]:
    return OutcomeStore(root).project_backend_operation(
        intent_id, mapping_id, operation)


def record_project_backend_conflict(root: str | Path, intent_id: str,
                                    mapping_id: str,
                                    expected_backend_revision: str,
                                    observed_backend_revision: str,
                                    observed_backend_ref: str,
                                    **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).record_project_backend_conflict(
        intent_id, mapping_id, expected_backend_revision,
        observed_backend_revision, observed_backend_ref, **kwargs)


def unlink_project(root: str | Path, intent_id: str, link_id: str,
                   **kwargs: Any) -> dict[str, Any]:
    return OutcomeStore(root).unlink_project(intent_id, link_id, **kwargs)


def recover(root: str | Path, *, state_dir: str | Path | None = None) -> dict[str, Any]:
    return OutcomeStore(root, state_dir=state_dir).recover()
