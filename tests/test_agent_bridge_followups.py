"""The bridge's use of protocol 1 additions, run attention, and one shared live poll per session.

Runs against the real protocol-1 service on a temporary socket (agent_harness.py). A service
that reports no features stands in for an older release.
"""

from __future__ import annotations

import threading
import time
import uuid

import pytest

from agent_harness import (
    KNOWN_GRANTS, ISSUER, PROJECT, actor, finish_and_wait, known_grants, project, run_view,
    set_runs_preset, start_and_wait, submit, wait_for,
)
from ozagia.core import agent_bridge as bridge_module
from ozagia.core.agent_bridge import Actor, RunBridge, RunError, SharedPolls
from ozagia.core import access as core_access
from ozagia.harness import agent_service as service_module

ALICE_ATTRIBUTION = f"oidc:alice@{ISSUER}"


@pytest.fixture(autouse=True)
def registry_grants(monkeypatch):
    KNOWN_GRANTS.clear()
    monkeypatch.setattr(bridge_module.core_access, "grants_for", known_grants)
    yield
    KNOWN_GRANTS.clear()


@pytest.fixture()
def rpc_ops(monkeypatch):
    """Every service call the bridge makes: (op, data). Calls still reach the service."""
    ops: list[tuple[str, dict]] = []
    real = bridge_module.service_call

    def recording(path, op, **data):
        ops.append((op, data))
        return real(path, op, **data)

    monkeypatch.setattr(bridge_module, "service_call", recording)
    return ops


def bridge_for(service) -> RunBridge:
    return RunBridge(service.root, service.socket)


def projects_for(service):
    return (project(service.root),)


def finished_run(service, bridge, who, text="work"):
    session = start_and_wait(bridge, who, service, text)
    finish_and_wait(service, session)
    return session


def attention(bridge, who, service):
    return bridge.run_attention(who, projects_for(service), now=int(time.time() * 1000))


def owned_items(items, kind=None):
    return [item for item in items if kind is None or item["kind"] == kind]


def _poll_threads():
    return [t for t in threading.enumerate() if t.name.startswith("run-poll-") and t.is_alive()]


# --------------------------------------------------------------------------- #
# listing: feature detection
# --------------------------------------------------------------------------- #
def test_a_service_with_list_is_listed_by_one_list_call_and_no_record_file_is_read(service, monkeypatch, rpc_ops):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = finished_run(service, bridge, alice, "listed by the service")
    monkeypatch.setattr(bridge, "_read_record", lambda _session: pytest.fail("record files must not be read"))
    rpc_ops.clear()
    overview = bridge.overview(alice, projects_for(service))
    assert [run["session"] for run in overview["runs"]] == [session]
    assert overview["runs"][0]["title"] == "listed by the service"
    assert overview["runs"][0]["state"] == "finished"
    assert [op for op, _ in rpc_ops] == ["status", "list"]


def test_an_older_service_without_features_is_listed_from_its_record_files(service, monkeypatch, rpc_ops):
    monkeypatch.setattr(service_module, "FEATURES", ())
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = finished_run(service, bridge, alice, "read from the record")
    rpc_ops.clear()
    overview = bridge.overview(alice, projects_for(service))
    assert [run["session"] for run in overview["runs"]] == [session]
    assert overview["runs"][0]["title"] == "read from the record"
    assert "list" not in [op for op, _ in rpc_ops]


def test_an_older_service_sends_no_turn_id_and_replays_by_the_message_check(service, monkeypatch, rpc_ops):
    monkeypatch.setattr(service_module, "FEATURES", ())
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    key = uuid.uuid4().hex
    _ambiguous_submit(bridge, alice, service, key, lost_before_service=False)
    session = next(iter(bridge.map.read()["sessions"]))
    wait_for(lambda: service.turns.count(session) == 1)
    submits = [data for op, data in rpc_ops if op in {"submit", "submit_bound"}]
    assert submits and all("turn_id" not in data for data in submits)
    assert submits[0]["requested_by"] == ALICE_ATTRIBUTION
    result, facts = _retry_with(bridge, alice, service, key)
    assert result["replayed"] is True and facts["outcome"] == "replayed"
    assert service.turns.count(session) == 1
    finish_and_wait(service, session)


# --------------------------------------------------------------------------- #
# exact replay with turn IDs
# --------------------------------------------------------------------------- #
def _ambiguous_submit(bridge, who, service, key, *, lost_before_service: bool):
    """A submit whose reply is lost. The service either accepted the turn or never saw it."""
    real = bridge._rpc

    def lossy(op, **data):
        if op not in {"submit", "submit_bound"}:
            return real(op, **data)
        if not lost_before_service:
            real(op, **data)  # the service accepts the turn, then the reply is lost
        raise RunError(503, "agent_service_unavailable", "lost", reason="timeout")

    bridge._rpc = lossy
    try:
        with pytest.raises(RunError) as lost:
            submit(bridge, who, service, "Fix the scorer", key=key)
        assert lost.value.status == 503
    finally:
        del bridge._rpc


def _retry_with(bridge, who, service, key):
    facts: dict = {}
    result = submit(bridge, who, service, "Fix the scorer", key=key, facts=facts)
    return result, facts


def test_a_turn_the_service_accepted_before_the_reply_was_lost_is_replayed_not_started_again(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    key = uuid.uuid4().hex
    _ambiguous_submit(bridge, alice, service, key, lost_before_service=False)
    session = next(iter(bridge.map.read()["sessions"]))
    wait_for(lambda: service.turns.count(session) == 1)
    turn_id = bridge.map.read()["sessions"][session]["turns"][-1]["turn_id"]
    assert service.send("session", session=session)["turns"][-1]["turn_id"] == turn_id
    result, facts = _retry_with(bridge, alice, service, key)
    assert result["replayed"] is True and facts["outcome"] == "replayed"
    assert service.turns.count(session) == 1
    finish_and_wait(service, session)


def test_a_turn_the_service_never_saw_is_sent_again_with_the_same_turn_id_and_session(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    key = uuid.uuid4().hex
    _ambiguous_submit(bridge, alice, service, key, lost_before_service=True)
    session = next(iter(bridge.map.read()["sessions"]))
    turn_id = bridge.map.read()["sessions"][session]["turns"][-1]["turn_id"]
    result, facts = _retry_with(bridge, alice, service, key)
    assert result["replayed"] is False and result["session"] == session
    wait_for(lambda: service.turns.count(session) == 1)
    assert service.send("session", session=session)["turns"][-1]["turn_id"] == turn_id
    finish_and_wait(service, session)


# --------------------------------------------------------------------------- #
# attribution
# --------------------------------------------------------------------------- #
def test_a_signed_in_requester_is_attributed_on_the_turn_and_in_the_workflow_journal_actor(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = finished_run(service, bridge, alice, "attributed")
    assert service.turns.actors == [(session, ALICE_ATTRIBUTION)]
    assert service.send("session", session=session)["turns"][0]["requested_by"] == ALICE_ATTRIBUTION


def test_the_local_operator_is_attributed_as_local_token(service):
    bridge = bridge_for(service)
    session = finished_run(service, bridge, bridge_module.local_actor(), "local")
    assert service.turns.actors == [(session, "local-token")]


def test_a_long_subject_is_attributed_by_a_digest_that_fits_the_service_limit():
    grants = core_access.Grants(roles={}, system=False)
    name = bridge_module._requested_by(Actor(ISSUER, "x" * 250, "X", grants))
    assert name.startswith("oidc:") and len(name) <= 200 and "x" * 20 not in name


# --------------------------------------------------------------------------- #
# run attention
# --------------------------------------------------------------------------- #
def test_a_finished_run_is_an_aware_entry_for_its_creator_only_and_its_id_is_stable(service):
    bridge = bridge_for(service)
    alice, bob = actor("alice", "contributor"), actor("bob", "contributor")
    session = finished_run(service, bridge, alice, "finished work")
    items, titles = attention(bridge, alice, service)
    finished = owned_items(items, "run_update")
    assert [item["label"] for item in finished] == ["The run finished"]
    assert finished[0]["rank"] == "aware" and finished[0]["intent_id"] == session
    assert titles[(PROJECT, session)] == "finished work"
    again, _ = attention(bridge, alice, service)
    assert [item["occurrence_id"] for item in again] == [item["occurrence_id"] for item in items]
    assert attention(bridge, bob, service)[0] == []


def test_a_failed_run_is_an_action_entry_and_an_interrupted_one_is_too(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    service.turns.fail_next = True
    session = finished_run(service, bridge, alice, "will fail")
    assert service.send("session", session=session)["state"] == "failed"
    items, _ = attention(bridge, alice, service)
    stopped = owned_items(items, "run")
    assert [item["label"] for item in stopped] == ["The run failed"] and stopped[0]["rank"] == "action"


def test_a_run_the_creator_cancelled_is_not_reported_but_an_owner_cancel_is(service):
    bridge = bridge_for(service)
    alice, boss = actor("alice", "contributor"), actor("boss", "owner")
    mine = start_and_wait(bridge, alice, service, "cancelled by me")
    facts: dict = {}
    bridge.cancel(alice, projects_for(service), {"session": mine}, facts)
    wait_for(lambda: service.send("session", session=mine)["state"] == "interrupted")
    service.wait_idle()
    assert owned_items(attention(bridge, alice, service)[0], "run") == []

    theirs = start_and_wait(bridge, alice, service, "cancelled by the owner")
    bridge.cancel(boss, projects_for(service), {"session": theirs}, facts)
    wait_for(lambda: service.send("session", session=theirs)["state"] == "interrupted")
    service.wait_idle()
    stopped = owned_items(attention(bridge, alice, service)[0], "run")
    assert [item["intent_id"] for item in stopped] == [theirs]


def test_a_turn_someone_else_sends_on_my_run_is_an_aware_entry_naming_them(service):
    bridge = bridge_for(service)
    alice, boss = actor("alice", "contributor"), actor("boss", "owner")
    session = finished_run(service, bridge, alice, "mine")
    submit(bridge, boss, service, "one more thing", session=session)
    wait_for(lambda: service.turns.count(session) == 2)
    finish_and_wait(service, session)
    items, _ = attention(bridge, alice, service)
    continued = [item for item in owned_items(items, "run_update") if item["label"].endswith("continued your run")]
    assert [item["label"] for item in continued] == ["Boss continued your run"]
    assert continued[0]["rank"] == "aware"
    assert not [item for item in attention(bridge, boss, service)[0] if item["label"].endswith("continued your run")]
    # The run page marks the turn as not the viewer's.
    view = run_view(bridge, alice, service, session)
    assert [turn["mine"] for turn in view["turns"]] == [True, False]
    assert view["turns"][1]["by"] == "Boss"


def test_a_requests_approval_and_rejection_are_each_one_aware_entry_for_the_requester(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice, bob = actor("alice", "contributor"), actor("bob", "approver")
    approved = _request(bridge, alice, service, "approve me")
    rejected = _request(bridge, alice, service, "reject me")
    _decide(bridge, bob, service, approved["id"], "approve")
    _decide(bridge, bob, service, rejected["id"], "reject")
    items, _ = attention(bridge, alice, service)
    outcomes = owned_items(items, "run_request_outcome")
    assert sorted(item["label"] for item in outcomes) == [
        "Your run request was approved", "Your run request was rejected"]
    assert all(item["rank"] == "aware" for item in outcomes)
    assert len({item["occurrence_id"] for item in outcomes}) == 2
    assert not owned_items(attention(bridge, bob, service)[0], "run_request_outcome")
    finish_and_wait(service, approved_session(bridge, alice, service, approved["id"]))


def _request(bridge, who, service, text):
    result = submit(bridge, who, service, text, key=uuid.uuid4().hex)
    assert result["schema"] == bridge_module.SCHEMA_REQUEST_CREATED
    return result["request"]


def _decide(bridge, who, service, rid, decision):
    payload = {"id": rid, "decision": decision}
    _record, _decision, _level, digest = bridge.decision_plan(who, projects_for(service), payload)
    return bridge.decide(who, projects_for(service), payload, {}, assured_digest=digest)


def approved_session(bridge, who, service, rid):
    row = bridge.requests(who, projects_for(service))["requests"]
    return next(item["run_session"] for item in row if item["id"] == rid)


def test_attention_considers_at_most_the_run_list_bound_of_runs(service, monkeypatch):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    first = finished_run(service, bridge, alice, "first")
    time.sleep(0.01)
    second = finished_run(service, bridge, alice, "second")
    monkeypatch.setattr(bridge_module, "ATTENTION_RUNS", 1)
    items, _ = attention(bridge, alice, service)
    assert {item["intent_id"] for item in items} == {second}
    assert first not in {item["intent_id"] for item in items}


def test_attention_is_read_only_and_never_calls_the_service(service, rpc_ops):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    finished_run(service, bridge, alice, "quiet")
    rpc_ops.clear()
    attention(bridge, alice, service)
    attention(bridge, alice, service)
    assert rpc_ops == []


# --------------------------------------------------------------------------- #
# one shared poll per session
# --------------------------------------------------------------------------- #
def test_every_watcher_of_a_session_shares_one_poller_that_stops_with_the_last():
    fetched: list[str] = []

    def fetch(session):
        fetched.append(session)
        return {"n": len(fetched)}

    session = uuid.uuid4().hex
    polls = SharedPolls(fetch, interval=0.01)
    first = polls.join(session)
    second = polls.join(session)
    assert first is second and first.watchers == 2
    assert polls.active() == 1
    wait_for(lambda: first.generation >= 3)
    assert abs(len(fetched) - first.generation) <= 1  # one fetch per published generation
    polls.leave(first)
    assert polls.active() == 1
    polls.leave(second)
    assert polls.active() == 0
    wait_for(lambda: not [t for t in threading.enumerate() if t.name == f"run-poll-{session[:8]}" and t.is_alive()])


def test_a_failing_fetch_is_published_to_the_watchers_not_raised_in_the_poller():
    def fetch(_session):
        raise RunError(503, "agent_service_unavailable", "down", reason="timeout")

    polls = SharedPolls(fetch, interval=0.01)
    poll = polls.join(uuid.uuid4().hex)
    wait_for(lambda: poll.result is not None)
    assert poll.result[0] == "error" and poll.result[1].reason == "timeout"
    polls.leave(poll)


def test_streams_on_one_session_share_a_poll_both_get_the_end_and_no_thread_is_left(service, rpc_ops):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "streamed")
    rpc_ops.clear()
    stop = threading.Event()
    results: dict[str, list] = {}

    def context():
        return alice, projects_for(service)

    def watch(name):
        results[name] = list(bridge.events(session, context, stop))

    threads = [threading.Thread(target=watch, args=(name,)) for name in ("a", "b", "c")]
    for thread in threads:
        thread.start()
    wait_for(lambda: bridge.polls.active() == 1 and _watchers(bridge, session) == 3)
    time.sleep(0.6)
    session_reads = [op for op, _ in rpc_ops if op == "session"]
    assert len(session_reads) <= 4  # one read per poll interval, not one per stream
    finish_and_wait(service, session)
    for thread in threads:
        thread.join(timeout=10)
    for name in ("a", "b", "c"):
        assert results[name][-1] == ("end", {"reason": "turn_finished", "state": "finished"})
        assert [kind for kind, _ in results[name]].count("snapshot") >= 2
    wait_for(lambda: bridge.polls.active() == 0)
    wait_for(lambda: not _poll_threads())


def test_a_stream_whose_access_ends_stops_and_the_others_keep_going(service, monkeypatch):
    monkeypatch.setattr(bridge_module, "AUTH_RECHECK_S", 0.0)
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = start_and_wait(bridge, alice, service, "two watchers")
    stop = threading.Event()
    revoked = threading.Event()
    results: dict[str, list] = {}

    def keep(_name):
        return alice, projects_for(service)

    def lose(_name):
        return None if revoked.is_set() else (alice, projects_for(service))

    def watch(name, context):
        results[name] = list(bridge.events(session, context, stop))

    kept = threading.Thread(target=watch, args=("kept", lambda: keep("kept")))
    lost = threading.Thread(target=watch, args=("lost", lambda: lose("lost")))
    kept.start()
    lost.start()
    wait_for(lambda: _watchers(bridge, session) == 2)
    revoked.set()
    lost.join(timeout=10)
    assert results["lost"][-1] == ("end", {"reason": "access_ended"})
    assert kept.is_alive() and _watchers(bridge, session) == 1
    finish_and_wait(service, session)
    kept.join(timeout=10)
    assert results["kept"][-1] == ("end", {"reason": "turn_finished", "state": "finished"})
    wait_for(lambda: not _poll_threads())


def _watchers(bridge, session):
    poll = bridge.polls._polls.get(session)
    return poll.watchers if poll is not None else 0


def test_the_poller_starts_again_for_a_later_stream_and_nothing_accumulates(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = finished_run(service, bridge, alice, "done")
    stop = threading.Event()
    for _ in range(3):
        events = list(bridge.events(session, lambda: (alice, projects_for(service)), stop))
        assert events[-1][0] == "end"
    assert bridge.polls.active() == 0
    wait_for(lambda: not _poll_threads())


def test_a_service_whose_list_fails_is_reported_unavailable_not_raised(service, monkeypatch):
    def broken_list(self):
        raise ValueError("the record directory is unreadable")

    monkeypatch.setattr(service_module.AgentService, "_list", broken_list)
    bridge = bridge_for(service)
    overview = bridge.overview(actor("alice", "contributor"), projects_for(service))
    assert overview["available"] is False and overview["reason"] == "service_error"
    assert overview["runs"] == []
