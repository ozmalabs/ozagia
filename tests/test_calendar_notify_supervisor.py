from __future__ import annotations

import json
import os
import subprocess
import sys
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from ozagia.core.outcomes.calendar_events import (
    project_occurrences, record_occurrence_reevaluation,
)
from ozagia.core.outcomes.calendar_notifications import project_notifications
from ozagia.core.outcomes.calendar_notifications import (
    record_notification_intent,
    record_notification_reconciliation,
    record_notification_result,
)
from ozagia.core.outcomes.calendar_events import project_reevaluations
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.outcomes.calendar_file_source import ICSFileSource
from ozagia.integrations.outcomes.calendar_ics import import_ics_calendar_bytes
from ozagia.integrations.outcomes.calendar_notify_supervisor import (
    supervise_ics_notifications,
)
from ozagia.integrations.outcomes.calendar_url_source import HTTPSICSCalendarSource
from ozagia.integrations.outcomes.local_ntfy import LocalNtfyError


def _calendar(*events: str) -> bytes:
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" +
            "".join(events) + "END:VCALENDAR\r\n").encode()


def _event(uid: str, dtstart: str, sequence: int) -> str:
    return (
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\nSEQUENCE:{sequence}\r\n"
        f"DTSTART:{dtstart}\r\nEND:VEVENT\r\n"
    )


def _occurrence_id(source_id: str, uid: str) -> str:
    source_hash = sha256(source_id.encode()).hexdigest()
    uid_hash = sha256(uid.encode()).hexdigest()
    return "ics-" + sha256(
        f"{source_hash}:{uid_hash}".encode()).hexdigest()[:48]


class _Server(ThreadingHTTPServer):
    daemon_threads = True


def test_ics_notification_supervisor_restarts_pages_and_reschedules(tmp_path):
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            topic = self.path.split("?")[0].lstrip("/")
            calls.append(topic)
            body = json.dumps({
                "event": "message", "topic": topic,
                "id": f"receipt-{len(calls)}", "time": 123,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review calendar items", intent_id="intent-calendar-notify")["intent_id"]
    work_ids = {
        "review-a": store.add_work(
            intent_id, "Review A", work_id="review-a")["work_id"],
        "review-b": store.add_work(
            intent_id, "Review B", work_id="review-b")["work_id"],
        "review-c": store.add_work(
            intent_id, "Review C", work_id="review-c")["work_id"],
    }
    source_id = "local-team-calendar"
    source_path = tmp_path / "team.ics"
    source_path.write_bytes(_calendar(
        _event("event-a", "19700101T000100Z", 1),
        _event("event-b", "19700101T000200Z", 1),
        _event("event-c", "19700101T000300Z", 1),
    ))
    source = ICSFileSource(source_path, source_id=source_id, policy="notify")
    ids = {uid: _occurrence_id(source_id, uid)
           for uid in ("event-a", "event-b", "event-c")}
    occurrence_order = sorted(ids.values())
    topic_by_occurrence = {
        ids["event-a"]: "calendar_review_a",
        ids["event-b"]: "calendar_review_b",
        ids["event-c"]: "calendar_review_c",
    }
    routes = {
        ids["event-a"]: {
            "work_id": work_ids["review-a"], "topic": "calendar_review_a",
            "title": "Review A", "message": "Please review A.",
        },
        ids["event-b"]: {
            "work_id": work_ids["review-b"], "topic": "calendar_review_b",
            "title": "Review B", "message": "Please review B.",
        },
        ids["event-c"]: {
            "work_id": work_ids["review-c"], "topic": "calendar_review_c",
            "title": "Review C", "message": "Please review C.",
        },
    }
    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        first = supervise_ics_notifications(
            source, store, intent_id, routes=routes,
            base_url=base_url, limit=1)
        assert first["scanned"] == 1
        assert first["results"][0]["status"] == "sent"
        assert first["results"][0]["attempts_created"] == 0
        assert first["has_more"] is True
        assert first["snapshot_seq"] is not None

        # A normal periodic activation starts at the beginning without an
        # external cursor. Durable intents are excluded, so the next unseen
        # due notification advances instead of being starved by page one.
        second = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=routes,
            base_url=base_url, limit=1)
        assert second["scanned"] == 1
        assert second["results"][0]["status"] == "sent"
        assert second["has_more"] is True
        third = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=routes,
            base_url=base_url, limit=1)
        assert third["scanned"] == 1
        assert third["results"][0]["status"] == "sent"
        assert third["has_more"] is False
        assert calls == [topic_by_occurrence[item] for item in occurrence_order]

        restarted = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=routes,
            base_url=base_url)
        assert restarted["results"] == []
        assert restarted["handled"] == {
            "already_sent": 3, "uncertain": 0,
            "already_reevaluated": 0, "total": 3,
        }
        assert len(calls) == 3

        source_path.write_bytes(_calendar(
            _event("event-a", "19700102T000100Z", 2),
            _event("event-b", "19700101T000200Z", 1),
            _event("event-c", "19700101T000300Z", 1),
        ))
        rescheduled = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=routes,
            base_url=base_url)
        assert [(row["occurrence_id"], row["schedule_revision"], row["status"])
                for row in rescheduled["results"]] == [
                    (ids["event-a"], 2, "sent")]
        assert rescheduled["handled"] == {
            "already_sent": 2, "uncertain": 0,
            "already_reevaluated": 0, "total": 2,
        }
        assert calls == ([topic_by_occurrence[item] for item in occurrence_order]
                         + [topic_by_occurrence[ids["event-a"]]])

        replay = OutcomeStore(root)
        schedules = project_occurrences(replay, intent_id)
        notices = project_notifications(replay, intent_id)
        assert schedules[ids["event-a"]]["revision"] == 2
        assert len(notices) == 4
        state = replay.materialize()
        assert state.attempts == {}
        assert state.effects == {}
        assert not state.decisions
        assert all(item.state == "queued" for item in state.work.values())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_reschedule_reevaluates_routed_work_holds_gate_and_notifies_once(
        tmp_path):
    calls: list[tuple[str, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            topic = self.path.split("?")[0].lstrip("/")
            calls.append((topic, self.headers.get("X-Sequence-ID")))
            body = json.dumps({
                "event": "message", "topic": topic,
                "id": f"revision-receipt-{len(calls)}", "time": 123,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "revision-gate-repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review a rescheduled item", intent_id="intent-revision-gate")[
            "intent_id"]
    work = store.add_work(
        intent_id, "Review the rescheduled item", work_id="review-rescheduled")
    revision_hash = store.materialize().intent(intent_id).revision_hash
    store.record_gate(
        intent_id, "review-required", required=True,
        revision_hash=revision_hash, action_digest="review-rescheduled",
        target=f"work:{work['work_id']}", idempotency_key="review-required")

    source_id = "revision-gate-calendar"
    source_path = tmp_path / "revision-gate.ics"
    source_path.write_bytes(_calendar(
        _event("event-rescheduled", "19700101T000100Z", 1)))
    source = ICSFileSource(source_path, source_id=source_id, policy="notify")
    occurrence_id = _occurrence_id(source_id, "event-rescheduled")
    route = {
        occurrence_id: {
            "work_id": work["work_id"], "topic": "review_rescheduled",
            "title": "Review rescheduled item",
            "message": "The schedule changed; review remains gated.",
        },
    }

    def journaled_receipt_message_id(replay, notice):
        result = next(
            record for record in replay.materialize().records
            if record.record_id == notice["result_ref"])
        assert result.payload["kind"] == "calendar.notification_result"
        return result.payload["data"]["message_id"]

    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        first = supervise_ics_notifications(
            source, store, intent_id, routes=route, base_url=base_url)
        assert first["results"][0]["status"] == "sent"
        assert first["results"][0]["schedule_revision"] == 1
        assert first["results"][0]["attempts_created"] == 0
        first_receipt = first["results"][0]["receipt"]
        assert first_receipt["message_id"] == "revision-receipt-1"

        # A fresh store replays the revision, routed hold and send receipt.
        replay = OutcomeStore(root)
        assert project_occurrences(replay, intent_id)[occurrence_id][
            "revision"] == 1
        first_reeval = project_reevaluations(replay, intent_id)[
            (occurrence_id, 1)]
        assert first_reeval["work_id"] == work["work_id"]
        assert first_reeval["decision"] == "hold"
        first_notice = next(iter(project_notifications(replay, intent_id).values()))
        assert first_notice["state"] == "sent"
        assert journaled_receipt_message_id(replay, first_notice) == (
            first_receipt["message_id"])
        assert replay.materialize().gates["review-required"].payload[
            "required"] is True

        duplicate = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=route,
            base_url=base_url)
        assert duplicate["results"] == []
        assert len(calls) == 1

        # A higher source sequence is a new schedule revision and gets a new
        # revision-bound hold and notification, still without starting work.
        source_path.write_bytes(_calendar(
            _event("event-rescheduled", "19700102T000100Z", 2)))
        rescheduled = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=route,
            base_url=base_url)
        assert [(row["schedule_revision"], row["status"])
                for row in rescheduled["results"]] == [(2, "sent")]
        assert rescheduled["results"][0]["attempts_created"] == 0
        second_receipt = rescheduled["results"][0]["receipt"]
        assert second_receipt["message_id"] == "revision-receipt-2"
        assert [topic for topic, _sequence in calls] == [
            "review_rescheduled", "review_rescheduled"]
        assert all(sequence for _topic, sequence in calls)

        after_revision = OutcomeStore(root)
        final = supervise_ics_notifications(
            source, after_revision, intent_id, routes=route,
            base_url=base_url)
        assert final["results"] == []
        assert len(calls) == 2

        replay = OutcomeStore(root)
        state = replay.materialize()
        schedules = project_occurrences(replay, intent_id)
        reevaluations = project_reevaluations(replay, intent_id)
        notices = project_notifications(replay, intent_id)
        assert schedules[occurrence_id]["revision"] == 2
        assert reevaluations[(occurrence_id, 1)]["decision"] == "hold"
        assert reevaluations[(occurrence_id, 2)]["decision"] == "hold"
        assert {journaled_receipt_message_id(replay, item)
                for item in notices.values()} == {
            "revision-receipt-1", "revision-receipt-2"}
        assert state.gates["review-required"].payload["required"] is True
        assert state.work[work["work_id"]].state == "queued"
        assert state.attempts == {}
        assert state.effects == {}
        assert not state.decisions
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_https_revision_reaches_held_deduplicated_local_supervisor(
        tmp_path, monkeypatch):
    """Exercise the HTTPS adapter through reevaluation and loopback receipt."""
    calls: list[tuple[str, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            topic = self.path.split("?", 1)[0].lstrip("/")
            calls.append((topic, self.headers.get("X-Sequence-ID")))
            body = json.dumps({
                "event": "message", "topic": topic,
                "id": f"https-revision-receipt-{len(calls)}", "time": 123,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "https-revision-repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review a provider-rescheduled item", intent_id="intent-https-revision")[
            "intent_id"]
    work = store.add_work(
        intent_id, "Review the provider reschedule", work_id="review-https-reschedule")
    revision_hash = store.materialize().intent(intent_id).revision_hash
    store.record_gate(
        intent_id, "https-review-required", required=True,
        revision_hash=revision_hash, action_digest="https-review",
        target=f"work:{work['work_id']}", idempotency_key="https-review-required")

    source_id = "allowlisted-public-calendar"
    uid = "provider-event-2026"
    occurrence_id = _occurrence_id(source_id, uid)
    baseline = _calendar(_event(uid, "19700101T000100Z", 0))
    imported = import_ics_calendar_bytes(
        store, intent_id, baseline, source_id=source_id, policy="notify")
    assert imported["scheduled_count"] == 1

    updated_feed = _calendar(_event(uid, "19700102T000100Z", 1))
    source = HTTPSICSCalendarSource(
        "https://calendar.example.test/team.ics", source_id=source_id,
        allowed_hosts=("calendar.example.test",), policy="notify")
    monkeypatch.setattr(
        HTTPSICSCalendarSource, "_fetch", lambda _source: updated_feed)
    route = {occurrence_id: {
        "work_id": work["work_id"], "topic": "https_revision_review",
        "title": "Review provider reschedule",
        "message": "The schedule changed; the required review remains held.",
    }}
    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        first = supervise_ics_notifications(
            source, store, intent_id, routes=route, base_url=base_url,
            cache_mode="disabled")
        assert [(row["schedule_revision"], row["status"])
                for row in first["results"]] == [(2, "sent")]
        assert first["results"][0]["attempts_created"] == 0
        assert first["results"][0]["receipt"]["message_id"] == (
            "https-revision-receipt-1")

        replay = OutcomeStore(root)
        state = replay.materialize()
        schedule = project_occurrences(replay, intent_id)[occurrence_id]
        reevaluation = project_reevaluations(replay, intent_id)[
            (occurrence_id, 2)]
        notice = next(iter(project_notifications(replay, intent_id).values()))
        assert schedule["action"] == "rescheduled"
        assert reevaluation["decision"] == "hold"
        assert reevaluation["policy_outcome"] == "notify"
        assert reevaluation["work_id"] == work["work_id"]
        assert state.gates["https-review-required"].payload["required"] is True
        assert notice["state"] == "sent"
        assert state.work[work["work_id"]].state == "queued"
        assert state.attempts == {}
        assert state.effects == {}
        assert state.decisions == {}
        cursor = state.cursor
        digest = sha256(replay.journal.read_bytes()).hexdigest()

        duplicate = supervise_ics_notifications(
            source, replay, intent_id, routes=route, base_url=base_url,
            cache_mode="disabled")
        after = OutcomeStore(root).materialize()
        assert duplicate["results"] == []
        assert calls == [("https_revision_review", calls[0][1])]
        assert calls[0][1]
        assert after.cursor == cursor
        assert sha256(replay.journal.read_bytes()).hexdigest() == digest
        assert after.attempts == {} and after.effects == {} and after.decisions == {}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_ics_notification_supervisor_marks_uncertain_and_never_retries(
        tmp_path):
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(self.path)
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review one event", intent_id="intent-uncertain-calendar")["intent_id"]
    work_id = store.add_work(
        intent_id, "Review", work_id="review-one")["work_id"]
    source_id = "one-event-source"
    source_path = tmp_path / "one.ics"
    source_path.write_bytes(_calendar(
        _event("event-one", "19700101T000100Z", 1)))
    source = ICSFileSource(source_path, source_id=source_id, policy="notify")
    occurrence_id = _occurrence_id(source_id, "event-one")
    routes = {occurrence_id: {
        "work_id": work_id, "topic": "calendar_uncertain",
        "title": "Review", "message": "Please review.",
    }}
    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        first = supervise_ics_notifications(
            source, store, intent_id, routes=routes, base_url=base_url)
        assert [row["status"] for row in first["results"]] == ["uncertain"]
        second = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=routes,
            base_url=base_url)
        assert second["results"] == []
        assert second["handled"] == {
            "already_sent": 0, "uncertain": 1,
            "already_reevaluated": 0, "total": 1,
        }
        assert len(calls) == 1
        state = OutcomeStore(root).materialize()
        assert state.attempts == {}
        assert state.effects == {}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_supervisor_does_not_hold_or_send_future_ics_occurrence(tmp_path):
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review future calendar item", intent_id="intent-future-notify")["intent_id"]
    work_id = store.add_work(
        intent_id, "Future review", work_id="future-review")["work_id"]
    source_id = "future-source"
    source_path = tmp_path / "future.ics"
    source_path.write_bytes(_calendar(
        _event("future-event", "20991231T235900Z", 1)))
    source = ICSFileSource(source_path, source_id=source_id, policy="notify")
    occurrence_id = _occurrence_id(source_id, "future-event")
    routes = {occurrence_id: {
        "work_id": work_id, "topic": "future_review",
        "title": "Future", "message": "Not due yet.",
    }}
    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = supervise_ics_notifications(
            source, store, intent_id, routes=routes,
            base_url=f"http://127.0.0.1:{server.server_port}")
        assert result["scanned"] == 0
        assert result["results"] == []
        assert calls == []
        replay = OutcomeStore(root)
        assert project_reevaluations(replay, intent_id) == {}
        assert project_notifications(replay, intent_id) == {}
        assert replay.materialize().attempts == {}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_supervisor_rejects_non_loopback_before_ics_import(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review local calendar", intent_id="intent-non-loopback")["intent_id"]
    source_path = tmp_path / "calendar.ics"
    source_path.write_bytes(_calendar(
        _event("one", "19700101T000100Z", 1)))
    source = ICSFileSource(source_path, source_id="local", policy="notify")
    before = store.journal.read_bytes()
    with pytest.raises(LocalNtfyError, match="loopback"):
        supervise_ics_notifications(
            source, store, intent_id, routes={}, base_url="http://example.com")
    assert store.journal.read_bytes() == before


def test_supervisor_treats_reconciled_cached_receipt_as_handled_without_resend(
        tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review reconciled notice", intent_id="intent-reconciled-notice")[
            "intent_id"]
    work_id = store.add_work(
        intent_id, "Review", work_id="reconciled-work")["work_id"]
    source_id = "reconciled-source"
    source_path = tmp_path / "reconciled.ics"
    source_path.write_bytes(_calendar(
        _event("reconciled-event", "19700101T000100Z", 1)))
    source = ICSFileSource(source_path, source_id=source_id, policy="notify")
    source.poll(store, intent_id)
    occurrence_id = _occurrence_id(source_id, "reconciled-event")
    now_ms = store._now(None)
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id=occurrence_id, schedule_revision=1,
        policy_outcome="notify", work_id=work_id, decision="hold",
        evaluated_at_ms=now_ms)
    title = "Review"
    message = "Please review."
    content_sha256 = sha256((title + "\0" + message).encode()).hexdigest()
    notification = record_notification_intent(
        store, intent_id, occurrence_id=occurrence_id, schedule_revision=1,
        topic="reconciled_notice", content_sha256=content_sha256,
        now_ms=now_ms)
    record_notification_result(
        store, intent_id, notification_id=notification["notification_id"],
        state_value="uncertain", topic="reconciled_notice", message_id=None,
        published_at=None)
    record_notification_reconciliation(
        store, intent_id, notification_id=notification["notification_id"],
        topic="reconciled_notice", message_id="cached-message",
        published_at=123, content_sha256=content_sha256,
        observer_principal="local-tty-uid:1000")
    routes = {occurrence_id: {
        "work_id": work_id, "topic": "reconciled_notice",
        "title": title, "message": message,
    }}

    resumed = supervise_ics_notifications(
        ICSFileSource(source_path, source_id=source_id, policy="notify"),
        OutcomeStore(root), intent_id, routes=routes,
        base_url="http://127.0.0.1:9")

    assert resumed["results"] == []
    assert resumed["handled"] == {
        "already_sent": 1, "uncertain": 0,
        "already_reevaluated": 0, "total": 1,
    }
    assert resumed["scanned"] == 0
    replay = OutcomeStore(root).materialize()
    assert replay.attempts == {}
    assert replay.effects == {}


def test_unmapped_earlier_occurrence_does_not_starve_later_routed_notice(
        tmp_path):
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            topic = self.path.split("?")[0].lstrip("/")
            calls.append(topic)
            body = json.dumps({
                "event": "message", "topic": topic,
                "id": "mapped-receipt", "time": 123,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review mapped notice", intent_id="intent-unmapped-starvation")["intent_id"]
    work_id = store.add_work(
        intent_id, "Mapped review", work_id="mapped-review")["work_id"]
    source_id = "route-source"
    source_path = tmp_path / "route.ics"
    source_path.write_bytes(_calendar(
        _event("unmapped-event", "19700101T000100Z", 1),
        _event("mapped-event", "19700101T000200Z", 1),
    ))
    source = ICSFileSource(source_path, source_id=source_id, policy="notify")
    mapped_id = _occurrence_id(source_id, "mapped-event")
    routes = {mapped_id: {
        "work_id": work_id, "topic": "mapped_notice",
        "title": "Mapped", "message": "Please review.",
    }}
    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = supervise_ics_notifications(
            source, store, intent_id, routes=routes,
            base_url=f"http://127.0.0.1:{server.server_port}", limit=1)
        assert result["scanned"] == 1
        assert result["unmapped_count"] == 1
        assert result["results"][0]["occurrence_id"] == mapped_id
        assert result["results"][0]["status"] == "sent"
        assert calls == ["mapped_notice"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_cli_process_restart_replays_notice_without_duplicate_send(tmp_path):
    """Separate CLI processes recover the canonical receipt and dedupe."""
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            topic = self.path.split("?")[0].lstrip("/")
            calls.append(topic)
            body = json.dumps({
                "event": "message", "topic": topic,
                "id": f"process-restart-{len(calls)}", "time": 123,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "restart-repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review a calendar occurrence", intent_id="restart-calendar-intent"
    )["intent_id"]
    work_id = store.add_work(
        intent_id, "Review the occurrence", work_id="restart-calendar-work"
    )["work_id"]
    source_id, uid = "process-restart-calendar", "restart-event"
    occurrence_id = _occurrence_id(source_id, uid)
    feed = tmp_path / "restart.ics"
    feed.write_bytes(_calendar(_event(uid, "19700101T000100Z", 1)))
    routes = tmp_path / "routes.json"
    routes.write_text(json.dumps({occurrence_id: {
        "work_id": work_id, "topic": "restart_review",
        "title": "Review event", "message": "Please review this event.",
    }}), encoding="utf-8")
    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    repo_src = str(Path(__file__).resolve().parents[1] / "src")
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (repo_src, env.get("PYTHONPATH", "")) if part)
    args = [
        sys.executable, "-m", "ozagia.outcomes_cli",
        "calendar-notify-supervise-local", "--intent", intent_id,
        "--ics-file", str(feed), "--source-id", source_id,
        "--routes-file", str(routes),
        "--base-url", f"http://127.0.0.1:{server.server_port}",
        "--root", str(root), "--json",
    ]
    try:
        first = subprocess.run(args, cwd=root, env=env, capture_output=True,
                              text=True, timeout=15, check=False)
        assert first.returncode == 0, first.stderr
        first_payload = json.loads(first.stdout)
        assert [row["status"] for row in first_payload["results"]] == ["sent"]
        assert calls == ["restart_review"]

        # The first CLI process is gone. A new process reopens the same
        # journal and handles the sent revision without issuing a second POST.
        restarted = subprocess.run(args, cwd=root, env=env, capture_output=True,
                                   text=True, timeout=15, check=False)
        assert restarted.returncode == 0, restarted.stderr
        second_payload = json.loads(restarted.stdout)
        assert second_payload["results"] == []
        assert second_payload["handled"]["already_sent"] == 1
        assert calls == ["restart_review"]

        reopened = OutcomeStore(root)
        projection = project_notifications(reopened, intent_id)
        assert len(projection) == 1
        assert next(iter(projection.values()))["state"] == "sent"
        state = reopened.materialize()
        assert state.attempts == {}
        assert state.effects == {}
        assert not state.decisions
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_conflicting_preexisting_hold_does_not_starve_next_routed_notice(
        tmp_path):
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            topic = self.path.split("?")[0].lstrip("/")
            calls.append(topic)
            body = json.dumps({
                "event": "message", "topic": topic,
                "id": "next-receipt", "time": 123,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review routed notices", intent_id="intent-reeval-starvation")["intent_id"]
    work_a = store.add_work(
        intent_id, "Work A", work_id="work-a")["work_id"]
    work_b = store.add_work(
        intent_id, "Work B", work_id="work-b")["work_id"]
    wrong_work = store.add_work(
        intent_id, "Wrong work", work_id="wrong-work")["work_id"]
    source_id = "reeval-source"
    source_path = tmp_path / "reeval.ics"
    source_path.write_bytes(_calendar(
        _event("event-a", "19700101T000100Z", 1),
        _event("event-b", "19700101T000200Z", 1),
    ))
    source = ICSFileSource(source_path, source_id=source_id, policy="notify")
    source.poll(store, intent_id)
    ids = {uid: _occurrence_id(source_id, uid)
           for uid in ("event-a", "event-b")}
    ordered = sorted(ids.values())
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id=ordered[0], schedule_revision=1,
        policy_outcome="notify", work_id=wrong_work, decision="hold",
        evaluated_at_ms=store._now(None))
    routes = {
        ids["event-a"]: {
            "work_id": work_a, "topic": "route_a",
            "title": "A", "message": "Review A.",
        },
        ids["event-b"]: {
            "work_id": work_b, "topic": "route_b",
            "title": "B", "message": "Review B.",
        },
    }
    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = supervise_ics_notifications(
            source, OutcomeStore(root), intent_id, routes=routes,
            base_url=f"http://127.0.0.1:{server.server_port}", limit=1)
        assert result["handled"] == {
            "already_sent": 0, "uncertain": 0,
            "already_reevaluated": 1, "total": 1,
        }
        assert result["results"][0]["occurrence_id"] == ordered[1]
        assert result["results"][0]["status"] == "sent"
        assert calls == [routes[ordered[1]]["topic"]]
        state = OutcomeStore(root).materialize()
        assert state.attempts == {}
        assert state.effects == {}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
