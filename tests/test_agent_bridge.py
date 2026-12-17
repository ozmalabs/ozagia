"""The Run lens bridge: availability, roles, submit and cancel, rendering, live events, the map.

The service side is the real protocol-1 handler and AgentService, served on a
temporary Unix socket (agent_harness.py). Only the model workflow is replaced
by a fake that emits the events the coordinator emits, so no model runs.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import stat
import threading
import time
import uuid

import pytest

from agent_harness import (
    ISSUER, PROJECT, actor, canned_socket, finish_and_wait, project, run_view,
    start_and_wait, submit, wait_for, _start_outside_the_bridge,
)
from ozagia.core import access as core_access
from ozagia.core import agent_bridge as bridge_module
from ozagia.core.agent_bridge import Actor, RunBridge, RunError, SessionMap, StreamSlots

# --------------------------------------------------------------------------- #
# availability
# --------------------------------------------------------------------------- #
def test_a_missing_socket_is_unavailable_and_nothing_is_started(tmp):
    root = tmp / "repo"
    root.mkdir()
    socket_path = tmp / "state" / "agent-service" / "service.sock"
    bridge = RunBridge(root, socket_path)
    payload = bridge.overview(actor("alice", "viewer"), (project(root),))
    assert payload["available"] is False and payload["reason"] == "socket_missing"
    assert "not running" in payload["message"]
    assert not socket_path.exists()


def test_a_refused_connection_is_unavailable(tmp):
    root = tmp / "repo"
    root.mkdir()
    path = tmp / "stale.sock"
    path.write_text("not a socket")
    payload = RunBridge(root, path).overview(actor("alice", "viewer"), (project(root),))
    assert payload["available"] is False and payload["reason"] == "refused"


def test_another_protocol_is_unavailable(tmp):
    root = tmp / "repo"
    root.mkdir()
    path = tmp / "svc.sock"
    server = canned_socket(path, {"ok": True, "protocol": 2, "root": str(root), "draining": False})
    try:
        payload = RunBridge(root, path).overview(actor("alice", "viewer"), (project(root),))
    finally:
        server.shutdown()
        server.server_close()
    assert payload["available"] is False and payload["reason"] == "protocol"


def test_a_service_for_another_workspace_is_unavailable(tmp):
    root = tmp / "repo"
    root.mkdir()
    other = tmp / "other"
    other.mkdir()
    path = tmp / "svc.sock"
    server = canned_socket(path, {"ok": True, "protocol": 1, "root": str(other), "draining": False})
    try:
        payload = RunBridge(root, path).overview(actor("alice", "viewer"), (project(root),))
    finally:
        server.shutdown()
        server.server_close()
    assert payload["available"] is False and payload["reason"] == "root_mismatch"


def test_no_registered_project_for_the_service_root_is_said_plainly(service, tmp):
    bridge = RunBridge(service.root, service.socket)
    other = project(tmp / "elsewhere", "elsewhere")
    # A principal with no role on the service's project learns nothing about the service.
    with pytest.raises(RunError) as refused:
        bridge.overview(actor("alice", "viewer"), (other,))
    assert refused.value.status == 403 and refused.value.code == "forbidden"
    # The local operator owns the machine and is told why the workspace cannot be mapped.
    payload = bridge.overview(bridge_module.local_actor(), (other,))
    assert payload["available"] is False and payload["reason"] == "no_project"
    assert "No registered project" in payload["message"]


def test_two_projects_for_one_root_are_ambiguous(service):
    bridge = RunBridge(service.root, service.socket)
    rows = (project(service.root, "one"), project(service.root, "two"))
    payload = bridge.overview(bridge_module.local_actor(), rows)
    assert payload["available"] is False and payload["reason"] == "ambiguous_project"


def test_a_running_service_reports_status_limits_and_the_role(service):
    bridge = RunBridge(service.root, service.socket)
    payload = bridge.overview(actor("alice", "contributor"), (project(service.root),))
    assert payload["available"] is True and payload["role"] == "contributor"
    assert payload["project"] == {"id": PROJECT, "name": "Project"}
    assert payload["can_start"] is True and payload["can_control_others"] is False
    assert payload["limits"] == {"request_max": 8000, "timeout_default_s": 1800, "timeout_max_s": 3600,
                                 "submits_per_hour": 6}
    assert payload["service"]["busy"] is False and payload["service"]["draining"] is False
    assert payload["runs"] == [] and payload["runs_truncated"] is False


def test_no_role_means_no_status_and_no_runs(service):
    bridge = RunBridge(service.root, service.socket)
    with pytest.raises(RunError) as refused:
        bridge.overview(actor("mallory"), (project(service.root),))
    assert refused.value.status == 403


def test_viewers_see_status_but_no_run_contents(service):
    bridge = RunBridge(service.root, service.socket)
    viewer = actor("vera", "viewer")
    payload = bridge.overview(viewer, (project(service.root),))
    assert payload["can_start"] is False and payload["runs"] == []
    with pytest.raises(RunError) as refused:
        submit(bridge, viewer, service)
    assert refused.value.status == 403
    assert service.turns.count() == 0


# --------------------------------------------------------------------------- #
# submit: validation, ownership, limits, idempotency
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("payload", [
    {"idempotency_key": "k"},
    {"request": "   ", "idempotency_key": "k"},
    {"request": "x" * 8001, "idempotency_key": "k"},
    {"request": 7, "idempotency_key": "k"},
    {"request": "x", "idempotency_key": "k", "model": "other"},
    {"request": "x", "idempotency_key": "bad key"},
    {"request": "x", "idempotency_key": "k", "session": "../etc"},
    {"request": "x", "idempotency_key": "k", "timeout_seconds": 0},
    {"request": "x", "idempotency_key": "k", "timeout_seconds": 3601},
    {"request": "x", "idempotency_key": "k", "timeout_seconds": True},
    {"request": "x", "idempotency_key": "k", "timeout_seconds": "60"},
])
def test_invalid_submits_are_refused_before_anything_starts(service, payload):
    bridge = RunBridge(service.root, service.socket)
    with pytest.raises(RunError) as refused:
        bridge.submit(actor("alice", "contributor"), (project(service.root),), payload, {})
    assert refused.value.status == 400
    assert service.turns.count() == 0


def test_a_new_run_is_recorded_with_its_sender_and_never_its_text(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    facts: dict = {}
    text = "Fix the scorer rounding"
    result = submit(bridge, alice, service, text, timeout=600, facts=facts)
    session = result["session"]
    assert result == {"schema": bridge_module.SCHEMA_SUBMIT, "session": session, "state": "running",
                      "replayed": False, "timeout_seconds": 600}
    assert len(session) == 32 and facts["session"] == session
    assert facts["outcome"] == "started" and facts["project_id"] == PROJECT
    assert facts["request_length"] == len(text)
    assert facts["request_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    wait_for(lambda: service.turns.count(session) == 1)
    entry = SessionMap(bridge.map.path).read()["sessions"][session]
    assert entry["issuer"] == ISSUER and entry["subject"] == "alice" and entry["label"] == "Alice"
    assert entry["turns"][0]["length"] == len(text)
    assert entry["turns"][0]["sha256"] == facts["request_sha256"]
    assert text not in bridge.map.path.read_text()
    finish_and_wait(service, session)


def test_a_second_run_while_one_is_active_is_refused_and_leaves_no_trace(service):
    bridge = RunBridge(service.root, service.socket)
    first = start_and_wait(bridge, actor("alice", "contributor"), service, "first")
    before = bridge.map.read()
    with pytest.raises(RunError) as busy:
        submit(bridge, actor("bob", "contributor"), service, "second")
    assert busy.value.status == 409 and busy.value.code == "agent_busy"
    assert bridge.map.read() == before
    assert service.turns.count() == 1
    finish_and_wait(service, first)


def test_a_draining_service_takes_no_new_runs(service):
    bridge = RunBridge(service.root, service.socket)
    service.send("drain")
    try:
        with pytest.raises(RunError) as draining:
            submit(bridge, actor("alice", "contributor"), service)
        assert draining.value.status == 409 and draining.value.code == "agent_draining"
    finally:
        service.send("resume")


def test_the_site_continues_its_own_finished_run(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "first")
    finish_and_wait(service, session)
    result = submit(bridge, alice, service, "and then this", session=session)
    assert result["session"] == session and result["replayed"] is False
    wait_for(lambda: service.turns.count(session) == 2)
    turns = SessionMap(bridge.map.path).read()["sessions"][session]["turns"]
    assert [turn["subject"] for turn in turns] == ["alice", "alice"]
    finish_and_wait(service, session)


def test_a_contributor_cannot_continue_someone_elses_run(service):
    bridge = RunBridge(service.root, service.socket)
    session = start_and_wait(bridge, actor("alice", "contributor"), service, "first")
    finish_and_wait(service, session)
    with pytest.raises(RunError) as refused:
        submit(bridge, actor("bob", "contributor"), service, "mine now", session=session)
    assert refused.value.status == 403 and refused.value.code == "run_not_visible"
    assert service.turns.count() == 1


def test_system_access_with_only_a_viewer_grant_cannot_send_turns(service):
    bridge = RunBridge(service.root, service.socket)
    session = start_and_wait(bridge, actor("alice", "contributor"), service, "first")
    finish_and_wait(service, session)
    for kwargs in ({}, {"session": session}):
        # A turn on someone else's run spends model time just like a new run.
        with pytest.raises(RunError) as refused:
            submit(bridge, actor("sam", "viewer", system=True), service, "operator note", **kwargs)
        assert refused.value.status == 403
    assert service.turns.count(session) == 1


def test_an_owner_continues_another_principals_run_and_the_turn_names_them(service):
    bridge = RunBridge(service.root, service.socket)
    session = start_and_wait(bridge, actor("alice", "contributor"), service, "first")
    finish_and_wait(service, session)
    submit(bridge, actor("olive", "owner"), service, "owner note", session=session)
    wait_for(lambda: service.turns.count(session) == 2)
    entry = SessionMap(bridge.map.path).read()["sessions"][session]
    assert entry["subject"] == "alice" and entry["turns"][-1]["subject"] == "olive"
    finish_and_wait(service, session)


def test_an_owner_session_stays_an_owner_session_when_continued_from_the_site(service):
    """A run the terminal started has no map entry. Continuing it from the site does not claim it."""
    bridge = RunBridge(service.root, service.socket)
    session = uuid.uuid4().hex
    _start_outside_the_bridge(service, session)
    finish_and_wait(service, session)
    with pytest.raises(RunError) as contributor:
        submit(bridge, actor("bob", "contributor"), service, "x", session=session)
    assert contributor.value.status == 403
    with pytest.raises(RunError) as viewer:
        run_view(bridge, actor("vera", "viewer"), service, session)
    assert viewer.value.status == 403
    submit(bridge, actor("olive", "owner"), service, "owner continues", session=session)
    wait_for(lambda: service.turns.count(session) == 2)
    entry = SessionMap(bridge.map.path).read()["sessions"][session]
    assert entry["issuer"] is None and entry["subject"] is None
    assert entry["turns"][-1]["subject"] == "olive"
    finish_and_wait(service, session)


def test_a_repeated_key_replays_the_first_result_and_starts_nothing_twice(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    first = start_and_wait(bridge, alice, service, "same", key="fixed-key")
    replayed = submit(bridge, alice, service, "same", key="fixed-key")
    assert replayed["session"] == first and replayed["replayed"] is True
    assert service.turns.count() == 1
    finish_and_wait(service, first)


def test_a_repeated_key_with_different_text_is_a_conflict(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    first = start_and_wait(bridge, alice, service, "one", key="fixed-key")
    with pytest.raises(RunError) as conflict:
        submit(bridge, alice, service, "two", key="fixed-key")
    assert conflict.value.status == 409 and conflict.value.code == "idempotency_conflict"
    finish_and_wait(service, first)


def test_the_same_key_from_another_principal_is_a_different_request(service):
    bridge = RunBridge(service.root, service.socket)
    first = start_and_wait(bridge, actor("alice", "contributor"), service, "one", key="shared")
    finish_and_wait(service, first)
    second = submit(bridge, actor("bob", "contributor"), service, "one", key="shared")
    assert second["replayed"] is False and second["session"] != first
    wait_for(lambda: service.turns.count(second["session"]) == 1)
    finish_and_wait(service, second["session"])


def test_a_repeated_key_after_ten_minutes_is_a_new_request(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    now = int(time.time() * 1000)
    first = start_and_wait(bridge, alice, service, "same", key="k-expire", now_ms=now)
    finish_and_wait(service, first)
    later = submit(bridge, alice, service, "same", key="k-expire", session=first,
                   now_ms=now + bridge_module.IDEMPOTENCY_TTL_S * 1000 + 1)
    assert later["replayed"] is False
    wait_for(lambda: service.turns.count(first) == 2)
    finish_and_wait(service, first)


def test_six_runs_an_hour_per_principal_then_a_retry_hint(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    now = int(time.time() * 1000)
    for index in range(6):
        session = start_and_wait(bridge, alice, service, f"run {index}", now_ms=now + index * 1000)
        finish_and_wait(service, session)
    with pytest.raises(RunError) as limited:
        submit(bridge, alice, service, "seventh", now_ms=now + 10_000)
    assert limited.value.status == 429 and limited.value.code == "rate_limited"
    assert 1 <= int(limited.value.headers["Retry-After"]) <= 3600
    other = start_and_wait(bridge, actor("bob", "contributor"), service, "bob", now_ms=now + 10_000)
    finish_and_wait(service, other)


def test_a_refused_run_leaves_the_map_unchanged(service):
    bridge = RunBridge(service.root, service.socket)
    before = bridge.map.read()
    with pytest.raises(RunError):
        submit(bridge, actor("alice", "contributor"), service, "x" * 8001)
    assert bridge.map.read() == before


def test_a_failed_turn_is_shown_as_failed_and_can_be_continued(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    service.turns.fail_next = True
    session = start_and_wait(bridge, alice, service, "will fail")
    service.turns.finish(session)
    wait_for(lambda: run_view(bridge, alice, service, session)["state"] == "failed")
    assert submit(bridge, alice, service, "try again", session=session)["session"] == session
    wait_for(lambda: service.turns.count(session) == 2)
    finish_and_wait(service, session)


# --------------------------------------------------------------------------- #
# cancel and visibility
# --------------------------------------------------------------------------- #
def test_cancel_follows_the_same_rules_and_only_stops_a_running_run(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "long one")
    with pytest.raises(RunError) as viewer:
        bridge.cancel(actor("vera", "viewer"), (project(service.root),), {"session": session}, {})
    assert viewer.value.status == 403
    with pytest.raises(RunError) as other:
        bridge.cancel(actor("bob", "contributor"), (project(service.root),), {"session": session}, {})
    assert other.value.status == 403
    facts: dict = {}
    result = bridge.cancel(alice, (project(service.root),), {"session": session}, facts)
    assert result == {"schema": bridge_module.SCHEMA_CANCEL, "session": session, "cancelled": True}
    assert facts["outcome"] == "cancelled" and facts["session"] == session
    wait_for(lambda: run_view(bridge, alice, service, session)["state"] == "interrupted")
    with pytest.raises(RunError) as inactive:
        bridge.cancel(alice, (project(service.root),), {"session": session}, {})
    assert inactive.value.status == 409 and inactive.value.code == "run_not_active"


def test_an_owner_can_cancel_another_principals_run(service):
    bridge = RunBridge(service.root, service.socket)
    session = start_and_wait(bridge, actor("alice", "contributor"), service, "long one")
    bridge.cancel(actor("olive", "owner"), (project(service.root),), {"session": session}, {})
    service.wait_idle()


def test_cancel_takes_exactly_one_session_field(service):
    bridge = RunBridge(service.root, service.socket)
    with pytest.raises(RunError) as refused:
        bridge.cancel(actor("alice", "contributor"), (project(service.root),),
                      {"session": uuid.uuid4().hex, "extra": 1}, {})
    assert refused.value.status == 400


def test_the_run_list_shows_own_runs_and_owner_runs_by_role(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    mine = start_and_wait(bridge, alice, service, "alice's run")
    finish_and_wait(service, mine)
    terminal = uuid.uuid4().hex
    _start_outside_the_bridge(service, terminal)
    finish_and_wait(service, terminal)

    own = bridge.overview(alice, (project(service.root),))["runs"]
    assert [row["session"] for row in own] == [mine]
    assert own[0]["mine"] is True and own[0]["owner_session"] is False
    assert own[0]["title"] == "alice's run"
    assert own[0]["controls"] == {"continue": True, "cancel": False}

    assert bridge.overview(actor("bob", "contributor"), (project(service.root),))["runs"] == []

    owner_rows = bridge.overview(actor("olive", "owner"), (project(service.root),))["runs"]
    by_id = {row["session"]: row for row in owner_rows}
    assert set(by_id) == {mine, terminal}
    assert by_id[terminal]["owner_session"] is True and by_id[terminal]["started_by"] is None
    assert by_id[mine]["started_by"] == "Alice" and by_id[mine]["mine"] is False

    # System access alone is not a project role: the Run lens still needs a viewer grant on the project.
    with pytest.raises(RunError) as no_role:
        bridge.overview(actor("sam", system=True), (project(service.root),))
    assert no_role.value.status == 403
    system_rows = bridge.overview(actor("sam", "viewer", system=True), (project(service.root),))["runs"]
    assert {row["session"] for row in system_rows} == {mine, terminal}


def test_a_running_record_with_no_active_turn_shows_as_interrupted(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "about to be lost")
    # The service loses track of its turn while the record still says "running".
    service.agent.active = None
    view = run_view(bridge, alice, service, session)
    assert view["state"] == "interrupted" and view["busy"] is False
    service.turns.release_all()


def test_a_run_the_service_does_not_know_is_not_found(service):
    bridge = RunBridge(service.root, service.socket)
    with pytest.raises(RunError) as missing:
        run_view(bridge, bridge_module.local_actor(), service, uuid.uuid4().hex)
    assert missing.value.status == 404 and missing.value.code == "run_not_found"


@pytest.mark.parametrize("bad", ["", "ABC", "g" * 32, 7, None, "a" * 31])
def test_a_malformed_run_id_is_refused(service, bad):
    bridge = RunBridge(service.root, service.socket)
    with pytest.raises(RunError) as refused:
        run_view(bridge, bridge_module.local_actor(), service, bad)
    assert refused.value.status == 400


# --------------------------------------------------------------------------- #
# rendering: the TUI's Status and Worklog, bounded
# --------------------------------------------------------------------------- #
def test_the_view_carries_what_the_tui_shows_and_nothing_raw(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "Fix the scorer")
    finish_and_wait(service, session)
    view = run_view(bridge, alice, service, session)
    assert view["schema"] == bridge_module.SCHEMA_RUN
    assert view["state"] == "finished" and view["busy"] is False
    assert view["goal"] == {"intent_id": "goal-1", "state": "Open", "label": "Ship the fix"}
    assert view["project_status"] == "Open · Ship the fix"
    assert view["plan"] == {"goal": "Ship the fix", "kind": "investigation", "boundary": "",
                            "workers": [{"title": "Survey code", "task": "read the repo"}],
                            "follow_up": None}
    assert view["status"]["totals"] == {"calls": 3, "edits": 1}
    assert view["status"]["coordinator"] == "Idle" and view["status"]["active_agent"] is None
    assert [m["role"] for m in view["messages"]] == ["You", "Coordinator"]
    worker = view["agents"][0]
    assert worker["title"] == "Survey code" and worker["status"] == "Finished"
    assert worker["role"] == "Investigation agent" and worker["changes"] == ["scorer.py"]
    assert worker["calls"] == 3 and worker["edits"] == 1
    assert "session" not in worker and "activity" not in view
    assert view["controls"] == {"continue": True, "cancel": False}
    assert view["turns"][0]["mine"] is True and view["turns"][0]["by"] == "Alice"
    assert view["started_by"] == {"label": "Alice", "mine": True}


def test_while_running_the_status_names_the_active_agent(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "running now")
    view = wait_for(lambda: (lambda v: v if v["agents"] else None)(run_view(bridge, alice, service, session)))
    assert view["busy"] is True and view["state"] == "running"
    assert view["status"]["coordinator"] == "Waiting"
    assert view["status"]["active_agent"]["title"] == "Survey code"
    assert view["status"]["active_workers"] == 1
    assert view["status"]["phase"] == "Checking scope"
    assert view["controls"] == {"continue": False, "cancel": True}
    finish_and_wait(service, session)


def test_rendering_is_bounded(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "bounded")
    finish_and_wait(service, session)
    path = service.record_path(session)
    data = json.loads(path.read_text())
    data["messages"].append(["Coordinator", "y" * 5000])
    data["activity"]["worker:huge"] = ["worker", ["huge", "t" * 500, "Running", "d" * 5000, "s"]]
    data["activity"]["edit_report:huge"] = ["edit_report", ["huge", ["c" * 900] * 10]]
    data["activity"]["plan"] = ["plan", {"goal": "g", "kind": "nonsense", "workers": [], "follow_up": None}]
    path.write_text(json.dumps(data))
    view = run_view(bridge, alice, service, session)
    assert max(len(m["text"]) for m in view["messages"]) <= 2000
    huge = next(row for row in view["agents"] if row["id"] == "huge")
    assert len(huge["title"]) <= 80 and len(huge["detail"]) <= 400
    assert len(huge["changes"]) == 3 and all(len(c) <= 300 for c in huge["changes"])
    assert view["plan"] is None


def test_unparseable_activity_is_skipped_not_fatal(service):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "odd records")
    finish_and_wait(service, session)
    path = service.record_path(session)
    data = json.loads(path.read_text())
    data["activity"].update({"x": "not a list", "y": ["worker", "bad"], "z": ["project_status", 3]})
    data["messages"].append("not a pair")
    path.write_text(json.dumps(data))
    view = run_view(bridge, alice, service, session)
    assert view["goal"] is not None and view["agents"]
    assert all(isinstance(m["text"], str) for m in view["messages"])


def test_a_turn_from_the_terminal_renders_for_its_owner(service):
    bridge = RunBridge(service.root, service.socket)
    session = uuid.uuid4().hex
    _start_outside_the_bridge(service, session)
    finish_and_wait(service, session)
    view = run_view(bridge, bridge_module.local_actor(), service, session)
    assert view["owner_session"] is True and view["started_by"] is None and view["turns"] == []


# --------------------------------------------------------------------------- #
# live output
# --------------------------------------------------------------------------- #
def test_live_events_send_snapshots_only_on_change_and_end_with_the_turn(service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.02)
    monkeypatch.setattr(bridge_module, "HEARTBEAT_S", 0.2)
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "live")
    events: list[tuple[str, object]] = []
    stream = bridge.events(session, lambda: (alice, (project(service.root),)), threading.Event())

    def consume():
        for item in stream:
            events.append(item)

    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    wait_for(lambda: any(kind == "heartbeat" for kind, _ in events))
    idle = [json.dumps(d, sort_keys=True) for kind, d in events if kind == "snapshot"]
    assert len(idle) == len(set(idle)) and len(idle) >= 1
    finish_and_wait(service, session)
    thread.join(10)
    assert not thread.is_alive()
    assert events[0][0] == "snapshot" and events[-1][0] == "end"
    assert events[-1][1] == {"reason": "turn_finished", "state": "finished"}
    assert events[-2][0] == "snapshot" and events[-2][1]["state"] == "finished"


def test_a_revoked_grant_ends_the_stream_at_the_next_check(service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.02)
    monkeypatch.setattr(bridge_module, "AUTH_RECHECK_S", 0.05)
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "watched")
    current: dict = {"actor": alice}

    def context():
        return (current["actor"], (project(service.root),)) if current["actor"] else None

    stream = bridge.events(session, context, threading.Event())
    assert next(stream)[0] == "snapshot"
    current["actor"] = None  # the grant is revoked or the sign-in ends
    rest = list(stream)
    assert rest == [("end", {"reason": "access_ended"})]
    finish_and_wait(service, session)


def test_a_stream_ends_when_the_server_stops(service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.02)
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "stopping")
    stop = threading.Event()
    stream = bridge.events(session, lambda: (alice, (project(service.root),)), stop)
    assert next(stream)[0] == "snapshot"
    stop.set()
    assert list(stream) == [("end", {"reason": "server_stopping"})]
    finish_and_wait(service, session)


def test_a_stream_stops_after_its_maximum_so_the_client_reconnects(service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.01)
    monkeypatch.setattr(bridge_module, "STREAM_MAX_S", 0.2)
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "long")
    started = time.monotonic()
    kinds = [kind for kind, _ in bridge.events(session, lambda: (alice, (project(service.root),)),
                                               threading.Event())]
    assert "end" not in kinds and time.monotonic() - started < 5
    finish_and_wait(service, session)


def test_a_service_outage_during_a_stream_is_reported_and_the_stream_keeps_trying(service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.02)
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "outage")
    stop = threading.Event()
    stream = bridge.events(session, lambda: (alice, (project(service.root),)), stop)
    assert next(stream)[0] == "snapshot"
    service.server.shutdown()
    service.server.server_close()
    service.socket.unlink()
    kind, data = next(stream)
    assert kind == "problem" and data["reason"] == "socket_missing"
    stop.set()
    assert list(itertools.takewhile(lambda item: item[0] != "end", stream)) == []
    service.turns.finish(session)


def test_stream_slots_cap_each_principal_and_the_total():
    slots = StreamSlots()
    for _ in range(bridge_module.STREAMS_PER_PRINCIPAL):
        assert slots.acquire("a")
    assert slots.acquire("a") is False
    slots.release("a")
    assert slots.acquire("a")
    # Other principals stop short of the owners' reserve; owners may use every slot.
    other_limit = bridge_module.STREAMS_TOTAL - bridge_module.STREAMS_RESERVED_FOR_OWNERS
    for index in range(other_limit - bridge_module.STREAMS_PER_PRINCIPAL):
        assert slots.acquire(f"p{index}")
    assert slots.acquire("late") is False
    for index in range(bridge_module.STREAMS_RESERVED_FOR_OWNERS):
        assert slots.acquire(f"owner{index}", owner=True)
    assert slots.acquire("owner-late", owner=True) is False
    slots.release("p0")
    assert slots.acquire("late") is False and slots.acquire("late", owner=True)


# --------------------------------------------------------------------------- #
# the ownership map on disk
# --------------------------------------------------------------------------- #
def test_the_map_is_private_and_written_atomically(service):
    bridge = RunBridge(service.root, service.socket)
    session = start_and_wait(bridge, actor("alice", "contributor"), service, "map")
    path = bridge.map.path
    assert path.parent.name == "access"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert not [p for p in path.parent.iterdir() if p.name.endswith(".tmp")]
    assert session in json.loads(path.read_text())["sessions"]
    finish_and_wait(service, session)


def test_a_symlinked_map_is_refused(tmp):
    target = tmp / "elsewhere.json"
    target.write_text(json.dumps({"schema": bridge_module.SCHEMA_MAP, "sessions": {}}))
    access = tmp / "state" / "access"
    access.mkdir(parents=True)
    (access / "agent_sessions.json").symlink_to(target)
    with pytest.raises(RunError) as refused:
        SessionMap(access / "agent_sessions.json").read()
    assert refused.value.status == 503 and refused.value.code == "session_map_unavailable"


def test_a_map_readable_by_others_or_malformed_is_refused(tmp):
    access = tmp / "state" / "access"
    access.mkdir(parents=True)
    path = access / "agent_sessions.json"
    path.write_text(json.dumps({"schema": bridge_module.SCHEMA_MAP, "sessions": {}}))
    os.chmod(path, 0o644)
    with pytest.raises(RunError):
        SessionMap(path).read()
    os.chmod(path, 0o600)
    path.write_text("{not json")
    with pytest.raises(RunError):
        SessionMap(path).read()
    path.write_text(json.dumps({"schema": "other", "sessions": {}}))
    with pytest.raises(RunError):
        SessionMap(path).read()


def _entry(index: int) -> tuple[str, dict]:
    sid = f"{index:032x}"
    return sid, {"session": sid, "project_id": PROJECT, "issuer": ISSUER, "subject": "a", "label": "A",
                 "created_at": 1000 + index, "last_request_at": 1000 + index, "turns": []}


def test_the_map_evicts_the_oldest_finished_run_and_never_the_active_one(monkeypatch):
    monkeypatch.setattr(bridge_module, "MAX_SESSIONS", 3)
    sessions = dict(_entry(index) for index in range(3))
    active = f"{0:032x}"
    data = {"history_floor": 0}
    bridge_module._make_room(data, sessions, keep={active}, incoming=0)
    assert active in sessions and f"{1:032x}" not in sessions and len(sessions) == 2
    assert data["history_floor"] == 1001
    sessions.update([_entry(3)])
    bridge_module._make_room(data, sessions, keep={active}, incoming=0)
    assert f"{2:032x}" not in sessions and f"{3:032x}" in sessions and active in sessions


def test_a_full_map_with_only_the_active_run_refuses_new_runs(monkeypatch):
    monkeypatch.setattr(bridge_module, "MAX_SESSIONS", 1)
    sessions = dict([_entry(7)])
    with pytest.raises(RunError) as full:
        bridge_module._make_room({}, sessions, keep={f"{7:032x}"}, incoming=0)
    assert full.value.code == "session_map_full"


def test_a_transaction_that_fails_leaves_the_file_unchanged(tmp):
    path = tmp / "state" / "access" / "agent_sessions.json"
    transaction = SessionMap(path)
    with transaction.transaction() as txn:
        txn.data["sessions"]["x"] = {"session": "x", "project_id": PROJECT, "turns": []}
        txn.commit()
    before = path.read_text()
    with pytest.raises(RuntimeError):
        with transaction.transaction() as txn:
            txn.data["sessions"].clear()
            raise RuntimeError("boom")
    assert path.read_text() == before


@pytest.mark.parametrize("role, own, other", [
    ("viewer", False, False),
    ("contributor", True, False),
    ("approver", True, False),
    ("owner", True, True),
    (None, False, False),
])
def test_roles_decide_view_continue_and_cancel_for_own_and_others_runs(role, own, other):
    entry = {"session": "a" * 32, "project_id": PROJECT, "issuer": ISSUER, "subject": "alice", "turns": []}
    alice = actor("alice", "contributor")
    assert bridge_module.may_use(alice, PROJECT, entry) is True
    someone = actor("someone", role)
    assert bridge_module.may_use(
        Actor(ISSUER, "someone", "Someone", someone.grants), PROJECT, entry) is other
    own_actor = Actor(ISSUER, "alice", "Alice", core_access.Grants(roles={PROJECT: role} if role else {}))
    assert bridge_module.may_use(own_actor, PROJECT, entry) is own
    assert bridge_module.may_use(someone, PROJECT, None) is other


def test_owner_sessions_need_owner_or_system_access():
    assert bridge_module.may_use(actor("sam", system=True), PROJECT, None) is True
    assert bridge_module.may_use(actor("olive", "owner"), PROJECT, None) is True
    assert bridge_module.may_use(actor("c", "contributor"), PROJECT, None) is False
    assert bridge_module.may_use(bridge_module.local_actor(), PROJECT, None) is True


def test_the_actor_owns_only_entries_it_created():
    alice = actor("alice", "contributor")
    assert alice.owns({"issuer": ISSUER, "subject": "alice"})
    assert not alice.owns({"issuer": ISSUER, "subject": "bob"})
    assert not alice.owns({"issuer": None, "subject": None})
    assert not alice.owns(None)


def test_an_unconfirmed_submit_keeps_its_owner_and_a_retry_replays(service, monkeypatch):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    real = bridge._rpc

    def accepted_then_silent(op, **data):
        reply = real(op, **data)
        if op in {"submit", "submit_bound"}:
            # The service accepted the turn, but its reply never arrived.
            raise RunError(503, "agent_service_unavailable", "timed out", reason="timeout")
        return reply

    monkeypatch.setattr(bridge, "_rpc", accepted_then_silent)
    with pytest.raises(RunError) as unconfirmed:
        submit(bridge, alice, service, "work", key="retry-me")
    assert unconfirmed.value.status == 503
    monkeypatch.setattr(bridge, "_rpc", real)
    [session] = bridge.map.read()["sessions"]
    assert bridge.map.read()["sessions"][session]["subject"] == "alice"
    wait_for(lambda: service.turns.count(session) == 1)
    again = submit(bridge, alice, service, "work", key="retry-me")
    assert again["replayed"] is True and again["session"] == session
    assert service.turns.count(session) == 1
    finish_and_wait(service, session)


def test_a_replay_of_a_run_the_service_never_accepted_submits_again(service, monkeypatch):
    bridge = RunBridge(service.root, service.socket)
    alice = actor("alice", "contributor")
    real = bridge._rpc

    def lost(op, **data):
        if op in {"submit", "submit_bound"}:
            raise RunError(503, "agent_service_unavailable", "timed out", reason="timeout")
        return real(op, **data)

    monkeypatch.setattr(bridge, "_rpc", lost)
    with pytest.raises(RunError):
        submit(bridge, alice, service, "work", key="lost-key")
    monkeypatch.setattr(bridge, "_rpc", real)
    again = submit(bridge, alice, service, "work", key="lost-key")
    assert again["replayed"] is False
    wait_for(lambda: service.turns.count(again["session"]) == 1)
    finish_and_wait(service, again["session"])
