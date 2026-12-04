from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import pytest

from ozagia.core.outcomes.calendar_events import (
    due_occurrences,
    project_occurrences,
    run_due_occurrence_once,
)
from ozagia.core.outcomes.errors import OutcomeStaleError, OutcomeValidationError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.outcomes.calendar_ics import import_ics_calendar


def _store(root: Path) -> tuple[OutcomeStore, str]:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Review the scheduled work", intent_id="intent-ics")
    return store, intent["intent_id"]


def _calendar(*events: str) -> bytes:
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" +
            "".join(events) + "END:VCALENDAR\r\n").encode()


def _event(uid: str, dtstart: str, *, extra: str = "") -> str:
    return ("BEGIN:VEVENT\r\nUID:" + uid + "\r\nDTSTART:" + dtstart +
            "\r\n" + extra + "END:VEVENT\r\n")


def test_import_is_atomic_idempotent_and_revisions_follow_content(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(
        _event("review-1", "20261205T140000Z", extra="SEQUENCE:40\r\n"),
        _event("review-2", "20261206T140000Z", extra="SEQUENCE:1\r\n"),
    ))
    first = import_ics_calendar(store, intent_id, source, source_id="team-review")
    assert first["event_count"] == 2
    assert first["scheduled_count"] == 2
    assert first["duplicate"] is False
    journal_bytes = store.journal.read_bytes()
    assert b"team-review" not in journal_bytes
    assert b"review-1" not in journal_bytes
    before_retry = store.journal.read_bytes()
    retry = import_ics_calendar(OutcomeStore(root), intent_id, source,
                                source_id="team-review")
    assert retry["duplicate"] is True
    assert retry["scheduled_count"] == 0
    assert store.journal.read_bytes() == before_retry
    assert all(item["policy"] == "inspect" for item in
               project_occurrences(store, intent_id).values())

    for sequence in (39, 40):
        source.write_bytes(_calendar(
            _event("review-1", "20261204T140000Z",
                   extra=f"SEQUENCE:{sequence}\r\n"),
            _event("review-2", "20261206T140000Z", extra="SEQUENCE:1\r\n"),
        ))
        before_stale_import = store.journal.read_bytes()
        with pytest.raises(OutcomeStaleError):
            import_ics_calendar(store, intent_id, source,
                                source_id="team-review")
        assert store.journal.read_bytes() == before_stale_import

    source.write_bytes(_calendar(
        _event("review-1", "20261207T140000Z", extra="SEQUENCE:90\r\n"),
        _event("review-2", "20261206T140000Z", extra="SEQUENCE:2\r\n"),
    ))
    revised = import_ics_calendar(store, intent_id, source,
                                  source_id="team-review", policy="notify")
    assert revised["scheduled_count"] == 2
    occurrences = project_occurrences(OutcomeStore(root), intent_id)
    source_hash = sha256(b"team-review").hexdigest()
    uid_hash = sha256(b"review-1").hexdigest()
    first_id = "ics-" + sha256(
        f"{source_hash}:{uid_hash}".encode()).hexdigest()[:48]
    assert occurrences[first_id]["revision"] == 2
    assert occurrences[first_id]["scheduled_at_ms"] == int(
        datetime(2026, 12, 7, 14, tzinfo=timezone.utc).timestamp() * 1000)
    assert occurrences[first_id]["policy"] == "notify"
    second_id = "ics-" + sha256(
        f"{source_hash}:{sha256(b'review-2').hexdigest()}".encode()
    ).hexdigest()[:48]
    previous_second = occurrences[second_id]
    source.write_bytes(_calendar(
        _event("review-1", "20261208T140000Z", extra="SEQUENCE:91\r\n"),
    ))
    import_ics_calendar(store, intent_id, source, source_id="team-review")
    after_partial_export = project_occurrences(OutcomeStore(root), intent_id)
    assert after_partial_export[second_id] == previous_second


def test_import_unfolds_lines_and_supports_date_and_tzid(tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(
        "BEGIN:VEVENT\r\nUID:folded-\r\n  uid\r\nDTSTART;VALUE=DATE:20261204\r\nEND:VEVENT\r\n",
        "BEGIN:VEVENT\r\nUID:local\r\nDTSTART;TZID=Australia/Melbourne:20261205T090000\r\nEND:VEVENT\r\n",
    ))
    result = import_ics_calendar(store, intent_id, source, source_id="s")
    assert result["event_count"] == 2
    times = {item["scheduled_at_ms"] for item in
             project_occurrences(store, intent_id).values()}
    assert int(datetime(2026, 12, 4, tzinfo=timezone.utc).timestamp() * 1000) in times
    assert int(datetime(2026, 12, 4, 22, tzinfo=timezone.utc).timestamp() * 1000) in times


def test_calendar_policy_can_be_tuned_without_editing_source_file(tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(_event("policy", "19700101T000001Z")))
    first = import_ics_calendar(store, intent_id, source, source_id="s")
    second = import_ics_calendar(
        store, intent_id, source, source_id="s", policy="notify")
    assert first["scheduled_count"] == 1
    assert second["scheduled_count"] == 1
    item = next(iter(project_occurrences(store, intent_id).values()))
    assert item["revision"] == 2
    assert item["policy"] == "notify"
    assert import_ics_calendar(
        store, intent_id, source, source_id="s", policy="notify")["duplicate"]


def test_date_only_uses_explicit_configured_calendar_timezone(tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(
        "BEGIN:VEVENT\r\nUID:all-day\r\n"
        "DTSTART;VALUE=DATE:20261204\r\nEND:VEVENT\r\n"))
    result = import_ics_calendar(
        store, intent_id, source, source_id="local", default_tzid="Australia/Melbourne")
    assert result["default_tzid"] == "Australia/Melbourne"
    item = next(iter(project_occurrences(store, intent_id).values()))
    assert item["scheduled_at_ms"] == int(
        datetime(2026, 12, 3, 13, tzinfo=timezone.utc).timestamp() * 1000)


@pytest.mark.parametrize("event", [
    _event("floating", "20261205T140000"),
    _event("recurring", "20261205T140000Z", extra="RRULE:FREQ=DAILY\r\n"),
    _event("detached", "20261205T140000Z", extra="RECURRENCE-ID:20261204T140000Z\r\n"),
    _event("tentative", "20261205T140000Z", extra="STATUS:TENTATIVE\r\n"),
])
def test_unsupported_or_ambiguous_calendar_facts_refuse_without_writes(
        tmp_path, event: str) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(event))
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeValidationError):
        import_ics_calendar(store, intent_id, source, source_id="s")
    assert store.journal.read_bytes() == before


def test_duplicate_uids_and_bad_later_event_are_rejected_atomically(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(
        _event("duplicate", "20261205T140000Z"),
        _event("duplicate", "20261206T140000Z"),
    ))
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeValidationError, match="duplicate VEVENT UIDs"):
        import_ics_calendar(store, intent_id, source, source_id="s")
    assert store.journal.read_bytes() == before
    source.write_bytes(_calendar(
        _event("valid", "20261205T140000Z"),
        "BEGIN:VEVENT\r\nUID:broken\r\nEND:VEVENT\r\n",
    ))
    with pytest.raises(OutcomeValidationError, match="active VEVENT requires DTSTART"):
        import_ics_calendar(store, intent_id, source, source_id="s")
    assert store.journal.read_bytes() == before


@pytest.mark.parametrize("dtstart", [
    "DTSTART;TZID=Not/A_Real_Zone:20261205T140000",
    "DTSTART;TZID=Australia/Melbourne:20261004T023000",
    "DTSTART;TZID=Australia/Melbourne:20260405T023000",
])
def test_unavailable_ambiguous_and_nonexistent_local_times_refuse(
        tmp_path, dtstart: str) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(
        "BEGIN:VEVENT\r\nUID:local\r\n" + dtstart + "\r\nEND:VEVENT\r\n"))
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeValidationError):
        import_ics_calendar(store, intent_id, source, source_id="s")
    assert store.journal.read_bytes() == before



def test_cli_import_defaults_to_inspect_and_never_runs_work(
        tmp_path, capsys) -> None:
    from ozagia import outcomes_cli

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(_event("cli", "20261205T140000Z")))
    args = ["calendar-import", "--intent", intent_id,
            "--ics-file", str(source), "--source-id", "calendar",
            "--root", str(root), "--json"]
    assert outcomes_cli.main(args) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["policy"] == "inspect"
    assert output["scheduled_count"] == 1
    assert store.materialize().attempts_for(intent_id) == []


def test_cli_import_rejects_symlink_without_appending(tmp_path, capsys) -> None:
    from ozagia import outcomes_cli

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(_event("cli-link", "20261205T140000Z")))
    link = tmp_path / "linked.ics"
    link.symlink_to(source)
    before = store.journal.read_bytes()

    args = ["calendar-import", "--intent", intent_id,
            "--ics-file", str(link), "--source-id", "calendar",
            "--root", str(root), "--json"]
    assert outcomes_cli.main(args) == 2
    assert "non-symlink" in capsys.readouterr().err
    assert store.journal.read_bytes() == before


def test_calendar_due_cli_pages_restart_safe_snapshot_without_writes(
        tmp_path, capsys) -> None:
    from ozagia import outcomes_cli

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(
        _event("due-b", "19700101T000002Z"),
        _event("due-a", "19700101T000001Z"),
    ))
    import_ics_calendar(store, intent_id, source, source_id="calendar")
    before = store.journal.read_bytes()
    args = ["calendar-due", "--intent", intent_id, "--limit", "1",
            "--root", str(root), "--json"]
    assert outcomes_cli.main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["schema"] == "ozagia.outcomes.calendar_due.v1"
    assert first["has_more"] is True
    expected_ids = sorted(
        "ics-" + sha256(
            f"{sha256(b'calendar').hexdigest()}:{sha256(uid).hexdigest()}"
            .encode()).hexdigest()[:48]
        for uid in (b"due-a", b"due-b"))
    expected_first = expected_ids[0]
    assert first["items"][0]["occurrence_id"] == expected_first
    continuation = [
        "calendar-due", "--intent", intent_id, "--limit", "1",
        "--after-occurrence-id", first["next_after_occurrence_id"],
        "--snapshot-seq", str(first["snapshot_seq"]),
        "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(continuation) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["has_more"] is False
    assert second["items"][0]["occurrence_id"] != first["items"][0]["occurrence_id"]
    assert store.journal.read_bytes() == before


def _cancel_calendar(uid: str, sequence: int) -> bytes:
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:CANCEL\r\n"
        "BEGIN:VEVENT\r\nUID:" + uid + "\r\nSEQUENCE:" + str(sequence) +
        "\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode()


def test_source_cancel_requires_newer_known_uid_and_reactivation_reschedules(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review", work_id="review")
    source = tmp_path / "calendar.ics"
    source.write_bytes(_calendar(
        _event("review-uid", "19700101T000001Z", extra="SEQUENCE:7\r\n")))
    imported = import_ics_calendar(
        store, intent_id, source, source_id="provider", policy="proceed")
    occurrence_id = next(iter(project_occurrences(store, intent_id)))
    assert imported["scheduled_count"] == 1

    cancel_file = tmp_path / "cancel.ics"
    cancel_file.write_bytes(_cancel_calendar("review-uid", 8))
    cancelled = import_ics_calendar(
        store, intent_id, cancel_file, source_id="provider", policy="proceed")
    assert cancelled["cancelled_count"] == 1
    replayed = project_occurrences(OutcomeStore(root), intent_id)[occurrence_id]
    assert replayed["cancelled"] is True
    assert due_occurrences(OutcomeStore(root), intent_id, now_ms=10)["items"] == []
    before_retry = store.journal.read_bytes()
    assert import_ics_calendar(
        OutcomeStore(root), intent_id, cancel_file, source_id="provider",
        policy="proceed")["duplicate"] is True
    assert store.journal.read_bytes() == before_retry

    from ozagia.core.outcomes.errors import OutcomeStaleError
    from ozagia.core.outcomes.worker import WorkerResult
    calls = []
    with pytest.raises(OutcomeStaleError, match="cancelled"):
        run_due_occurrence_once(
            OutcomeStore(root), intent_id, occurrence_id=occurrence_id,
            schedule_revision=1, work_id=work["work_id"],
            worker_ref="local", executor=lambda attempt: (
                calls.append(attempt) or WorkerResult("failed")), now_ms=10)
    assert calls == []
    assert OutcomeStore(root).materialize().attempts_for(intent_id) == []

    cancel_file.write_bytes(_cancel_calendar("review-uid", 7))
    before_stale = store.journal.read_bytes()
    with pytest.raises(OutcomeStaleError, match="older"):
        import_ics_calendar(
            store, intent_id, cancel_file, source_id="provider",
            policy="proceed")
    assert store.journal.read_bytes() == before_stale

    source.write_bytes(_calendar(
        _event("review-uid", "19700101T000003Z", extra="SEQUENCE:9\r\n")))
    import_ics_calendar(
        store, intent_id, source, source_id="provider", policy="proceed")
    resumed = project_occurrences(OutcomeStore(root), intent_id)[occurrence_id]
    assert resumed["revision"] == 2
    assert resumed.get("cancelled") is None
    assert resumed["scheduled_at_ms"] == 3000


def test_cancellation_wins_before_executor_entry_claim(tmp_path, monkeypatch) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review", work_id="review")
    active_file = tmp_path / "active.ics"
    active_file.write_bytes(_calendar(
        _event("review-uid", "19700101T000001Z", extra="SEQUENCE:7\r\n")))
    import_ics_calendar(
        store, intent_id, active_file, source_id="provider", policy="proceed")
    occurrence_id = next(iter(project_occurrences(store, intent_id)))
    cancel_file = tmp_path / "cancel.ics"
    cancel_file.write_bytes(_cancel_calendar("review-uid", 8))
    start_attempt = store.start_attempt

    def start_then_cancel(*args, **kwargs):
        result = start_attempt(*args, **kwargs)
        import_ics_calendar(
            store, intent_id, cancel_file, source_id="provider",
            policy="proceed")
        return result

    monkeypatch.setattr(store, "start_attempt", start_then_cancel)
    from ozagia.core.outcomes.errors import OutcomeStaleError
    calls = []
    with pytest.raises(OutcomeStaleError, match="cancelled"):
        run_due_occurrence_once(
            store, intent_id, occurrence_id=occurrence_id,
            schedule_revision=1, work_id=work["work_id"], worker_ref="local",
            executor=lambda attempt: calls.append(attempt), now_ms=2000)
    assert calls == []
    attempts = store.materialize().attempts_for(intent_id)
    assert len(attempts) == 1
    assert attempts[0].state == "terminal"
    assert attempts[0].outcome == "failed"

    # Recovery after process replacement must respect the durable cancellation
    # as well; it cannot re-enter the callback for the already-failed attempt.
    reopened = OutcomeStore(root)
    with pytest.raises(OutcomeStaleError, match="cancelled"):
        run_due_occurrence_once(
            reopened, intent_id, occurrence_id=occurrence_id,
            schedule_revision=1, work_id=work["work_id"], worker_ref="local",
            executor=lambda attempt: calls.append(attempt), now_ms=2000)
    assert calls == []
    replayed_attempts = reopened.materialize().attempts_for(intent_id)
    assert len(replayed_attempts) == 1
    assert replayed_attempts[0].state == "terminal"
    assert replayed_attempts[0].outcome == "failed"


def test_cancellation_after_executor_claim_does_not_reclassify_inflight_work(
        tmp_path) -> None:
    from ozagia.core.outcomes.worker import WorkerResult

    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Review", work_id="review")
    active_file = tmp_path / "active.ics"
    active_file.write_bytes(_calendar(
        _event("review-uid", "19700101T000001Z", extra="SEQUENCE:7\r\n")))
    import_ics_calendar(
        store, intent_id, active_file, source_id="provider", policy="proceed")
    occurrence_id = next(iter(project_occurrences(store, intent_id)))
    cancel_file = tmp_path / "cancel.ics"
    cancel_file.write_bytes(_cancel_calendar("review-uid", 8))
    calls = []

    def executor(attempt):
        calls.append(attempt)
        import_ics_calendar(
            store, intent_id, cancel_file, source_id="provider",
            policy="proceed")
        return WorkerResult("failed", detail="finished after cancellation")

    result = run_due_occurrence_once(
        store, intent_id, occurrence_id=occurrence_id,
        schedule_revision=1, work_id=work["work_id"], worker_ref="local",
        executor=executor, now_ms=2000)
    assert result["status"] == "finished"
    assert len(calls) == 1
    assert project_occurrences(store, intent_id)[occurrence_id]["cancelled"] is True
