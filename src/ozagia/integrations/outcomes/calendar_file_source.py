"""Polling source for a user-maintained local iCalendar export.

The source file is read as one bounded, no-follow snapshot and is never copied
into the journal. Normalized event provenance and changes are imported through
the canonical outcomes journal. This adapter does not connect to a calendar
provider, send notifications, or approve work.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import stat
from typing import Any, Callable, Mapping

from ...core.outcomes.calendar_events import supervise_local_occurrences
from ...core.outcomes.errors import OutcomeValidationError
from ...core.outcomes.store import OutcomeStore
from .calendar_ics import (
    MAX_ICS_BYTES, MAX_ICS_EVENTS, import_ics_calendar_bytes,
)


def _read_snapshot(path: Path, *, expected_owner_uid: int | None,
                   max_bytes: int = MAX_ICS_BYTES) -> bytes:
    """Read one regular file without following a final-component symlink."""
    try:
        before = path.lstat()
    except OSError as exc:
        raise OutcomeValidationError(f"cannot inspect calendar source: {exc}") from exc
    if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode):
        raise OutcomeValidationError(
            "calendar source must be a regular non-symlink file")
    if (expected_owner_uid is not None
            and before.st_uid != expected_owner_uid):
        raise OutcomeValidationError("calendar source has an unexpected owner")
    if before.st_size > max_bytes:
        raise OutcomeValidationError(
            f"iCalendar file exceeds configured {max_bytes} byte limit")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise OutcomeValidationError(f"cannot open calendar source: {exc}") from exc
    try:
        opened = os.fstat(fd)
        if (not stat.S_ISREG(opened.st_mode)
                or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)):
            raise OutcomeValidationError(
                "calendar source changed while it was being opened")
        if (expected_owner_uid is not None
                and opened.st_uid != expected_owner_uid):
            raise OutcomeValidationError("calendar source has an unexpected owner")
        if opened.st_size > max_bytes:
            raise OutcomeValidationError(
                f"iCalendar file exceeds configured {max_bytes} byte limit")
        chunks: list[bytes] = []
        remaining = max_bytes + 1
        while remaining:
            chunk = os.read(fd, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        after = os.fstat(fd)
    except OSError as exc:
        raise OutcomeValidationError(f"cannot read calendar source: {exc}") from exc
    finally:
        os.close(fd)
    raw = b"".join(chunks)
    if len(raw) > max_bytes:
        raise OutcomeValidationError(
            f"iCalendar file exceeds configured {max_bytes} byte limit")
    stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(opened, field) != getattr(after, field)
           for field in stable_fields):
        raise OutcomeValidationError("calendar source changed while it was read")
    return raw


@dataclass(frozen=True)
class ICSFileSource:
    """Configured local ICS source, with all imported state in OutcomeStore."""

    path: Path
    source_id: str
    policy: str = "inspect"
    default_tzid: str = "UTC"
    actor: str = "calendar_file_source"
    expected_owner_uid: int | None = None
    max_bytes: int = MAX_ICS_BYTES
    max_events: int = MAX_ICS_EVENTS

    def __init__(self, path: str | Path, *, source_id: str,
                 policy: str = "inspect", default_tzid: str = "UTC",
                 actor: str = "calendar_file_source",
                 expected_owner_uid: int | None = None,
                 max_bytes: int = MAX_ICS_BYTES,
                 max_events: int = MAX_ICS_EVENTS) -> None:
        object.__setattr__(self, "path", Path(path))
        object.__setattr__(self, "source_id", source_id)
        object.__setattr__(self, "policy", policy)
        object.__setattr__(self, "default_tzid", default_tzid)
        object.__setattr__(self, "actor", actor)
        if (isinstance(max_bytes, bool) or not isinstance(max_bytes, int)
                or not 1 <= max_bytes <= MAX_ICS_BYTES):
            raise OutcomeValidationError(
                f"max_bytes must be an integer from 1 to {MAX_ICS_BYTES}")
        if (isinstance(max_events, bool) or not isinstance(max_events, int)
                or not 1 <= max_events <= MAX_ICS_EVENTS):
            raise OutcomeValidationError(
                f"max_events must be an integer from 1 to {MAX_ICS_EVENTS}")
        object.__setattr__(self, "max_bytes", max_bytes)
        object.__setattr__(self, "max_events", max_events)
        owner_uid = expected_owner_uid
        if owner_uid is None:
            get_uid = getattr(os, "geteuid", None)
            owner_uid = get_uid() if callable(get_uid) else None
        elif (isinstance(owner_uid, bool) or not isinstance(owner_uid, int)
              or owner_uid < 0):
            raise OutcomeValidationError("expected_owner_uid must be non-negative")
        object.__setattr__(self, "expected_owner_uid", owner_uid)

    def poll(self, store: OutcomeStore, intent_id: str) -> dict[str, Any]:
        """Import the current file snapshot, or return a replayed duplicate."""
        raw = _read_snapshot(self.path,
                             expected_owner_uid=self.expected_owner_uid,
                             max_bytes=self.max_bytes)
        return import_ics_calendar_bytes(
            store, intent_id, raw, source_id=self.source_id,
            policy=self.policy, default_tzid=self.default_tzid,
            actor=self.actor, max_bytes=self.max_bytes,
            max_events=self.max_events)


def supervise_ics_file_source(
    source: ICSFileSource,
    store: OutcomeStore,
    intent_id: str,
    *,
    work_by_occurrence: Mapping[str, str],
    worker_ref: str,
    executor: Callable[[dict[str, Any]], Any],
    clock_ms: Callable[[], int],
    stop_requested: Callable[[], bool],
    wait: Callable[[int], bool],
    poll_interval_ms: int = 1_000,
    max_cycles: int = 100,
    max_items_per_cycle: int = 100,
    page_size: int = 100,
    after_occurrence_id: str | None = None,
    snapshot_seq: int | None = None,
    quota_reservation_by_occurrence: Mapping[str, str] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Poll the local export before each bounded canonical recovery cycle.

    The source import always uses the same ``OutcomeStore`` journal as
    occurrence admission and execution. Service managers should restart this
    bounded loop after exit; startup simply polls and relies on journaled source
    digests and executor-entry claims for idempotency.
    """
    return supervise_local_occurrences(
        store, intent_id, work_by_occurrence=work_by_occurrence,
        worker_ref=worker_ref, executor=executor, clock_ms=clock_ms,
        stop_requested=stop_requested, wait=wait,
        poll_interval_ms=poll_interval_ms, max_cycles=max_cycles,
        max_items_per_cycle=max_items_per_cycle, page_size=page_size,
        after_occurrence_id=after_occurrence_id, snapshot_seq=snapshot_seq,
        quota_reservation_by_occurrence=quota_reservation_by_occurrence,
        before_cycle=lambda: source.poll(store, intent_id), actor=actor)


__all__ = ["ICSFileSource", "supervise_ics_file_source"]
