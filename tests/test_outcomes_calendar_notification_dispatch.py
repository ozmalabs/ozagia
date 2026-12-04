from __future__ import annotations

import json
import hashlib
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from ozagia.core.outcomes.errors import OutcomeConflictError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.calendar_events import admit_occurrence, record_occurrence_reevaluation
from ozagia.core.outcomes.calendar_notifications import (
    project_notifications,
    record_notification_intent,
    record_notification_reconciliation,
    record_notification_result,
)
from ozagia.core.outcomes.calendar_notifications import INTENT_KIND, SCHEMA
from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.calendar_events import project_reevaluations
from ozagia.integrations.outcomes.calendar_notification_dispatch import (
    dispatch_due_local_notification, dispatch_local_notification,
)
from ozagia.integrations.outcomes.local_ntfy import LocalNtfyNotifier


def _setup(root):
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Review local advisory", intent_id="intent-notify")
    work = store.add_work(intent["intent_id"], "Review", work_id="review-notify")
    admit_occurrence(store, intent["intent_id"], occurrence_id="notice", revision=1,
                     scheduled_at_ms=100, policy="notify")
    record_occurrence_reevaluation(store, intent["intent_id"], occurrence_id="notice",
        schedule_revision=1, policy_outcome="notify", work_id=work["work_id"],
        decision="hold", evaluated_at_ms=101)
    return store, intent["intent_id"]


def test_dispatch_journals_before_send_and_replays_receipt(tmp_path):
    calls = []
    class Server(ThreadingHTTPServer):
        daemon_threads = True
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(self.path)
            topic = self.path.split("?")[0].lstrip("/")
            body = json.dumps({"event":"message", "topic":topic,
                               "id":"local-receipt", "time":123}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *_args): pass
    server = Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        store, intent_id = _setup(tmp_path / "repo")
        notifier = LocalNtfyNotifier(f"http://127.0.0.1:{server.server_port}", "ozagia_test")
        sent = dispatch_local_notification(store, intent_id, occurrence_id="notice",
            schedule_revision=1, notifier=notifier, title="Review", message="Please review.", now_ms=102)
        replayed = project_notifications(OutcomeStore(tmp_path / "repo"), intent_id)
        item = replayed[sent["notification_id"]]
        assert item["state"] == "sent"
        assert len(calls) == 1
        assert sent["receipt"]["message_id"] == "local-receipt"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_uncertain_notification_reconciles_cached_receipt_once_without_resend(
        tmp_path):
    store, intent_id = _setup(tmp_path / "repo")
    title = "Review"
    message = "Please review this item."
    digest = hashlib.sha256((title + "\0" + message).encode()).hexdigest()
    notification = record_notification_intent(
        store, intent_id, occurrence_id="notice", schedule_revision=1,
        topic="cache_topic", content_sha256=digest, now_ms=102)
    record_notification_result(
        store, intent_id, notification_id=notification["notification_id"],
        state_value="uncertain", topic="cache_topic", message_id=None,
        published_at=None)
    before = project_notifications(OutcomeStore(tmp_path / "repo"), intent_id)
    assert before[notification["notification_id"]]["state"] == "uncertain"
    cursor = store.materialize().cursor

    resolved = record_notification_reconciliation(
        store, intent_id, notification_id=notification["notification_id"],
        topic="cache_topic", message_id="cached-message", published_at=456,
        content_sha256=digest, observer_principal="local-tty-uid:1000")
    duplicate = record_notification_reconciliation(
        OutcomeStore(tmp_path / "repo"), intent_id,
        notification_id=notification["notification_id"],
        topic="cache_topic", message_id="cached-message", published_at=456,
        content_sha256=digest, observer_principal="local-tty-uid:1000")

    replay = OutcomeStore(tmp_path / "repo")
    projected = project_notifications(replay, intent_id)[
        notification["notification_id"]]
    assert resolved["state"] == "server_observed"
    assert resolved["duplicate"] is False
    assert duplicate["duplicate"] is True
    assert projected["state"] == "uncertain"
    assert projected["effective_delivery"] == "server_observed"
    assert projected["reconciliation_ref"] == resolved["event_ref"]
    assert replay.materialize().cursor == cursor + 1
    reconciliation_record = next(
        record for record in replay.materialize().records
        if record.record_id == resolved["event_ref"])
    encoded = json.dumps(reconciliation_record.payload)
    assert message not in encoded
    assert digest in encoded


def test_notification_reconciliation_refuses_mismatched_or_sent_notices(
        tmp_path):
    store, intent_id = _setup(tmp_path / "repo")
    digest = hashlib.sha256(b"Review\0Please review.").hexdigest()
    notification = record_notification_intent(
        store, intent_id, occurrence_id="notice", schedule_revision=1,
        topic="cache_topic", content_sha256=digest, now_ms=102)
    cursor = store.materialize().cursor
    with pytest.raises(OutcomeConflictError, match="does not match"):
        record_notification_reconciliation(
            store, intent_id, notification_id=notification["notification_id"],
            topic="wrong_topic", message_id="cached-message", published_at=456,
            content_sha256=digest, observer_principal="local-tty-uid:1000")
    with pytest.raises(OutcomeConflictError, match="does not match"):
        record_notification_reconciliation(
            store, intent_id, notification_id=notification["notification_id"],
            topic="cache_topic", message_id="cached-message", published_at=456,
            content_sha256="0" * 64,
            observer_principal="local-tty-uid:1000")
    assert store.materialize().cursor == cursor
    record_notification_result(
        store, intent_id, notification_id=notification["notification_id"],
        state_value="sent", topic="cache_topic", message_id="direct-receipt",
        published_at=456)
    cursor = store.materialize().cursor
    with pytest.raises(OutcomeConflictError, match="only a pending or uncertain"):
        record_notification_reconciliation(
            store, intent_id, notification_id=notification["notification_id"],
            topic="cache_topic", message_id="cached-message", published_at=456,
            content_sha256=digest, observer_principal="local-tty-uid:1000")
    assert store.materialize().cursor == cursor


def test_calendar_notify_cli_sends_one_loopback_message_and_refuses_retry(
        tmp_path, capsys):
    from ozagia import outcomes_cli

    calls = []

    class Server(ThreadingHTTPServer):
        daemon_threads = True

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(self.path)
            topic = self.path.split("?")[0].lstrip("/")
            body = json.dumps({"event": "message", "topic": topic,
                               "id": "cli-local-receipt", "time": 123}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "repo"
    store, intent_id = _setup(root)
    message_file = tmp_path / "message.txt"
    message_file.write_text("Please review the pending decision.\n")
    server = Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    args = [
        "calendar-notify-local", "--intent", intent_id,
        "--occurrence-id", "notice", "--schedule-revision", "1",
        "--base-url", f"http://127.0.0.1:{server.server_port}",
        "--topic", "ozagia_cli_test", "--title", "Review",
        "--message-file", str(message_file), "--now-ms", "102",
        "--root", str(root), "--json",
    ]
    try:
        assert outcomes_cli.main(args) == 0
        result = json.loads(capsys.readouterr().out)
        assert result["schema"] == "ozagia.outcomes.calendar_notification_result.v1"
        assert result["status"] == "sent"
        assert result["receipt"]["message_id"] == "cli-local-receipt"
        assert len(calls) == 1

        assert outcomes_cli.main(args) == 2
        assert "already has a durable intent" in capsys.readouterr().err
        assert len(calls) == 1
        reopened = OutcomeStore(root)
        item = project_notifications(reopened, intent_id)[result["notification_id"]]
        assert item["state"] == "sent"
        assert item["result_ref"] == result["result_ref"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_due_notify_cli_holds_sends_records_receipt_and_never_runs_work(
        tmp_path, capsys):
    from ozagia import outcomes_cli

    calls = []

    class Server(ThreadingHTTPServer):
        daemon_threads = True

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(self.path)
            topic = self.path.split("?")[0].lstrip("/")
            body = json.dumps({"event": "message", "topic": topic,
                               "id": "due-local-receipt", "time": 123}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "due-notify-repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review a scheduled change", intent_id="intent-due-notify")["intent_id"]
    work = store.add_work(intent_id, "Review", work_id="review-due-notify")
    revision = store.materialize().intent(intent_id).revision_hash
    store.record_gate(
        intent_id, "gate-review", required=True, revision_hash=revision,
        action_digest="review-action", target="work:review-due-notify",
        idempotency_key="gate-review")
    admit_occurrence(
        store, intent_id, occurrence_id="due-review", revision=1,
        scheduled_at_ms=100, policy="notify")
    message_file = tmp_path / "due-message.txt"
    message_file.write_text("Please review the held item.\n")
    topic = f"ozagia_due_{secrets.token_hex(6)}"
    server = Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    args = [
        "calendar-notify-due-local", "--intent", intent_id,
        "--occurrence-id", "due-review", "--schedule-revision", "1",
        "--work-id", work["work_id"],
        "--base-url", f"http://127.0.0.1:{server.server_port}",
        "--topic", topic, "--title", "Review", "--message-file",
        str(message_file), "--now-ms", "102", "--root", str(root), "--json",
    ]
    try:
        assert outcomes_cli.main(args) == 0
        result = json.loads(capsys.readouterr().out)
        assert result["status"] == "sent"
        assert result["decision"] == "hold"
        assert result["attempts_created"] == 0
        assert result["receipt"]["message_id"] == "due-local-receipt"
        assert len(calls) == 1

        replay = OutcomeStore(root)
        reevaluation = project_reevaluations(replay, intent_id)[("due-review", 1)]
        notification = project_notifications(replay, intent_id)[
            result["notification_id"]]
        state = replay.materialize()
        assert reevaluation["decision"] == "hold"
        assert notification["state"] == "sent"
        assert state.work[work["work_id"]].state == "queued"
        assert state.attempts == {}
        assert state.effects == {}
        assert state.gates["gate-review"].payload["required"] is True
        assert not state.decisions

        assert outcomes_cli.main(args) == 2
        assert "already has a durable intent" in capsys.readouterr().err
        assert len(calls) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_calendar_notify_cli_rejects_non_loopback_before_journal_write(
        tmp_path, capsys):
    from ozagia import outcomes_cli

    root = tmp_path / "repo"
    store, intent_id = _setup(root)
    message_file = tmp_path / "message.txt"
    message_file.write_text("Please review.\n")
    before = store.journal.read_bytes()
    args = [
        "calendar-notify-local", "--intent", intent_id,
        "--occurrence-id", "notice", "--schedule-revision", "1",
        "--base-url", "http://example.com:8080", "--topic", "test",
        "--title", "Review", "--message-file", str(message_file),
        "--now-ms", "102", "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(args) == 2
    assert "loopback" in capsys.readouterr().err
    assert store.journal.read_bytes() == before
    assert project_notifications(store, intent_id) == {}


def test_unresolved_intent_refuses_retry_without_second_send(tmp_path):
    class Broken:
        topic = "local_topic"
        def send(self, *_args): raise TimeoutError("ambiguous")
    store, intent_id = _setup(tmp_path / "repo")
    args = dict(occurrence_id="notice", schedule_revision=1, notifier=Broken(),
                title="Review", message="Please review.", now_ms=102)
    with pytest.raises(OutcomeConflictError, match="uncertain"):
        dispatch_local_notification(store, intent_id, **args)
    with pytest.raises(OutcomeConflictError, match="already has a durable intent"):
        dispatch_local_notification(store, intent_id, **args)
    assert len(project_notifications(store, intent_id)) == 1


def test_future_evaluation_timestamp_is_rejected_before_journal_append(tmp_path):
    store, intent_id = _setup(tmp_path / "repo")
    future = store._now(None) + 60_000
    with pytest.raises(OutcomeValidationError, match="later than append time"):
        dispatch_local_notification(store, intent_id, occurrence_id="notice",
            schedule_revision=1,
            notifier=type("NeverSend", (), {"topic":"local_topic", "send":lambda *_: None})(),
            title="Review", message="Please review.", now_ms=future)
    assert project_notifications(store, intent_id) == {}


def test_due_dispatch_uses_server_time_not_caller_time(tmp_path):
    root = tmp_path / "future-schedule-repo"
    store, intent_id = _setup(root)
    future_ms = store._now(None) + 60_000
    admit_occurrence(
        store, intent_id, occurrence_id="not-yet-due", revision=1,
        scheduled_at_ms=future_ms, policy="notify")
    work = store.add_work(intent_id, "Review future item", work_id="future-work")
    before = store.journal.read_bytes()

    class NeverSend:
        topic = "future_topic"

        def send(self, *_args):
            raise AssertionError("future occurrence must not send")

    with pytest.raises(OutcomeConflictError, match="not due at server time"):
        dispatch_due_local_notification(
            store, intent_id, occurrence_id="not-yet-due",
            schedule_revision=1, work_id=work["work_id"], notifier=NeverSend(),
            title="Future", message="Not yet", now_ms=future_ms + 1,
        )
    assert store.journal.read_bytes() == before
    assert ("not-yet-due", 1) not in project_reevaluations(store, intent_id)


def test_replay_hook_rejects_tampered_future_evaluation_timestamp(tmp_path):
    store, intent_id = _setup(tmp_path / "repo")
    schedule = "notice"
    reevaluation = project_reevaluations(store, intent_id)[(schedule, 1)]
    notification_id = hashlib.sha256(
        f"{intent_id}\0{schedule}\0{1}".encode()).hexdigest()
    tampered = {
        "schema": SCHEMA,
        "notification_id": notification_id,
        "occurrence_id": schedule,
        "schedule_revision": 1,
        "intent_revision_hash": reevaluation["intent_revision_hash"],
        "reevaluation_ref": reevaluation["event_ref"],
        "topic": "local_topic",
        "content_sha256": hashlib.sha256(b"content").hexdigest(),
        "evaluated_at_ms": store._now(None) + 60_000,
    }
    with pytest.raises(OutcomeValidationError, match="later than its journal record"):
        store.append_event(intent_id, INTENT_KIND, tampered,
            causation_id=reevaluation["event_ref"],
            idempotency_key=f"calendar-notification:{notification_id}")
    assert project_notifications(store, intent_id) == {}
