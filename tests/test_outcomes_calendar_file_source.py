from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest

from ozagia.core.outcomes.errors import OutcomeStaleError, OutcomeValidationError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.worker import WorkerResult
from ozagia.core.outcomes.calendar_events import project_occurrences
from ozagia.integrations.outcomes.calendar_file_source import (
    ICSFileSource,
    supervise_ics_file_source,
)


def _store(root: Path) -> tuple[OutcomeStore, str]:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Complete a scheduled review", intent_id="intent-file-source")
    return store, intent["intent_id"]


def _event(uid: str, dtstart: str, sequence: int) -> bytes:
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
        f"UID:{uid}\r\nSEQUENCE:{sequence}\r\n"
        f"DTSTART:{dtstart}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode()


def _occurrence_id(source_id: str, uid: str) -> str:
    source_hash = sha256(source_id.encode()).hexdigest()
    uid_hash = sha256(uid.encode()).hexdigest()
    return "ics-" + sha256(f"{source_hash}:{uid_hash}".encode()).hexdigest()[:48]


def test_supervised_file_source_imports_reschedule_and_runs_once(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review booking", work_id="review")
    source_path = tmp_path / "team.ics"
    source_path.write_bytes(_event("private-event-uid", "19700101T000200Z", 1))
    source = ICSFileSource(source_path, source_id="team-review",
                           policy="proceed")
    occurrence_id = _occurrence_id("team-review", "private-event-uid")
    calls: list[str] = []
    waits: list[int] = []

    def wait(interval_ms: int) -> bool:
        waits.append(interval_ms)
        if len(waits) == 1:
            source_path.write_bytes(
                _event("private-event-uid", "19700101T000100Z", 2))
            return False
        return len(waits) == 3

    result = supervise_ics_file_source(
        source, store, intent_id,
        work_by_occurrence={occurrence_id: work["work_id"]},
        worker_ref="ics-file-supervisor",
        executor=lambda attempt: (
            calls.append(attempt["attempt_id"]) or WorkerResult("succeeded")),
        clock_ms=iter((0, 90_000, 120_000)).__next__,
        stop_requested=lambda: False,
        wait=wait,
        poll_interval_ms=10,
        max_cycles=5,
    )

    reopened = OutcomeStore(root)
    projected = project_occurrences(reopened, intent_id)
    assert result["status"] == "stop_requested"
    assert result["cycles"] == 3
    assert waits == [10, 10, 10]
    assert projected[occurrence_id]["revision"] == 2
    assert projected[occurrence_id]["scheduled_at_ms"] == 60_000
    assert len(calls) == 1
    inspect = reopened.inspect(intent_id)
    assert len(inspect["attempts"]) == 1
    assert inspect["work"][0]["state"] == "completed"
    assert len(inspect["effects"]) == 0
    journal = reopened.journal.read_bytes()
    assert b"private-event-uid" not in journal
    assert str(source_path).encode() not in journal

    duplicate = source.poll(reopened, intent_id)
    assert duplicate["duplicate"] is True
    assert len(OutcomeStore(root).inspect(intent_id)["attempts"]) == 1


def test_file_source_stale_import_is_atomic_and_symlinks_are_refused(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source_path = tmp_path / "team.ics"
    source_path.write_bytes(_event("private-event-uid", "19700101T000200Z", 4))
    source = ICSFileSource(source_path, source_id="team-review")
    first = source.poll(store, intent_id)
    assert first["duplicate"] is False

    source_path.write_bytes(_event("private-event-uid", "19700101T000100Z", 4))
    before_stale = store.journal.read_bytes()
    with pytest.raises(OutcomeStaleError):
        source.poll(store, intent_id)
    assert store.journal.read_bytes() == before_stale

    link = tmp_path / "link.ics"
    link.symlink_to(source_path)
    linked_source = ICSFileSource(link, source_id="other-source")
    before_link = store.journal.read_bytes()
    with pytest.raises(OutcomeValidationError, match="non-symlink"):
        linked_source.poll(store, intent_id)
    assert store.journal.read_bytes() == before_link


def test_file_source_size_limit_fails_before_journal_append(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source_path = tmp_path / "large.ics"
    source_path.write_bytes(b"x" * (1_048_577))
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeValidationError, match="configured 1048576 byte"):
        ICSFileSource(source_path, source_id="large").poll(store, intent_id)
    assert store.journal.read_bytes() == before


def test_file_source_rejects_unexpected_owner_before_journal_append(tmp_path) -> None:
    import os

    if not hasattr(os, "geteuid"):
        pytest.skip("owner checks require POSIX uid support")
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source_path = tmp_path / "team.ics"
    source_path.write_bytes(_event("private-event-uid", "19700101T000200Z", 1))
    source = ICSFileSource(source_path, source_id="team-review",
                           expected_owner_uid=os.geteuid() + 1)
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeValidationError, match="unexpected owner"):
        source.poll(store, intent_id)
    assert store.journal.read_bytes() == before
