"""Run authority in the bridge: who may start, approval, quota, slash commands, and the review fixes.

Uses the real protocol-1 service on a temporary socket (agent_harness.py). The
``service`` fixture records the ``open`` preset unless a test is marked
``runs_default``. ``submit`` in the harness stands in for the console's
assurance check by passing the digest the policy requires.
"""

from __future__ import annotations

import fcntl
import json
import os
import uuid

import pytest

from agent_harness import (
    KNOWN_GRANTS, known_grants,
    ISSUER, PROJECT, actor, finish_and_wait, project, run_view, set_runs_preset, submit, wait_for, _start_outside_the_bridge,
)
from ozagia.core import access as core_access
from ozagia.core import agent_bridge as bridge_module
from ozagia.core import gate_policy
from ozagia.core import run_requests
from ozagia.core.agent_bridge import Actor, RunBridge, RunError, SessionMap, StreamSlots, browser_text



@pytest.fixture(autouse=True)
def registry_grants(monkeypatch):
    KNOWN_GRANTS.clear()
    monkeypatch.setattr(bridge_module.core_access, "grants_for", known_grants)
    yield
    KNOWN_GRANTS.clear()


def bridge_for(service) -> RunBridge:
    return RunBridge(service.root, service.socket)


def projects_for(service):
    return (project(service.root),)


def set_runs(service, **fields) -> None:
    """Record run fields on the project's policy (the owner's terminal assurance)."""
    base = gate_policy.RunPolicy(**fields).to_dict()
    gate_policy.change(service.root, PROJECT, {"decision": "confirm", "evidence": "confirm", "gates": {},
                                               "runs": base}, changed_by="test-owner", assurance="terminal")


def owner(name="owner"):
    return actor(name, "owner")


def decide(bridge, who, service, rid, decision="approve", *, now_ms=None):
    """What the console does for an approver: check the decision, then decide with the digest verified."""
    payload = {"id": rid, "decision": decision}
    _record, _decision, _level, digest = bridge.decision_plan(who, projects_for(service), payload, now=now_ms)
    facts: dict = {}
    result = bridge.decide(who, projects_for(service), payload, facts, now_ms=now_ms, assured_digest=digest)
    return result, facts


def ask(bridge, who, service, text="Fix the scorer", *, key=None, now_ms=None):
    return submit(bridge, who, service, text, key=key, now_ms=now_ms)


# --------------------------------------------------------------------------- #
# who may start: the single-user default and the other roles
# --------------------------------------------------------------------------- #
@pytest.mark.runs_default
def test_by_default_only_the_owner_starts_and_must_echo_the_confirm_digest(service):
    bridge = bridge_for(service)
    who = owner()
    payload = {"request": "Fix the scorer", "idempotency_key": "k-default"}
    with pytest.raises(RunError) as none:
        bridge.submit(who, projects_for(service), payload, {})
    assert none.value.code == "assurance_required" and none.value.status == 403
    digest = bridge.plan_start(who, projects_for(service), payload).digest
    with pytest.raises(RunError) as stale:
        bridge.submit(who, projects_for(service), payload, {}, assured_digest="0" * 64)
    assert stale.value.code == "stale_assurance" and stale.value.status == 409
    result = bridge.submit(who, projects_for(service), payload, {}, assured_digest=digest)
    assert result["replayed"] is False
    wait_for(lambda: service.turns.count(result["session"]) == 1)
    finish_and_wait(service, result["session"])


@pytest.mark.runs_default
@pytest.mark.parametrize("who", [
    actor("bob", "contributor"),
    actor("carol", "approver"),
    Actor(ISSUER, "dan", "Dan", core_access.Grants(system=True)),
])
def test_by_default_contributors_approvers_and_system_access_cannot_start(service, who):
    bridge = bridge_for(service)
    with pytest.raises(RunError) as refused:
        bridge.plan_start(who, projects_for(service), {"request": "x", "idempotency_key": "k"})
    assert refused.value.status == 403 and refused.value.code == "forbidden"
    if who.grants.roles:
        assert "owners" in refused.value.message
    assert service.turns.count() == 0


def test_the_open_preset_lets_contributors_start_directly(service):
    bridge = bridge_for(service)
    result = ask(bridge, actor("bob", "contributor"), service, "bob's run")
    wait_for(lambda: service.turns.count(result["session"]) == 1)
    finish_and_wait(service, result["session"])


def test_a_start_role_of_approver_refuses_contributors(service):
    set_runs(service, start="approver")
    bridge = bridge_for(service)
    with pytest.raises(RunError) as refused:
        bridge.plan_start(actor("bob", "contributor"), projects_for(service), {"request": "x", "idempotency_key": "k"})
    assert refused.value.code == "forbidden"
    assert bridge.plan_start(actor("carol", "approver"), projects_for(service),
                             {"request": "x", "idempotency_key": "k"}).runs.start == "approver"


def test_the_overview_says_what_the_policy_is_and_whether_this_actor_may_start(service):
    set_runs(service, start="contributor", approval="approver", level="physical")
    bridge = bridge_for(service)
    view = bridge.overview(actor("bob", "contributor"), projects_for(service))
    assert view["policy"]["approval"] == "approver" and view["policy"]["level"] == "physical"
    assert view["policy"]["can_start"] is True and view["can_start"] is True
    assert "approver" in view["policy"]["summary"] and "Physical" in view["policy"]["summary"]
    viewer = bridge.overview(actor("vic", "viewer"), projects_for(service))
    assert viewer["policy"]["can_start"] is False and viewer["can_start"] is False


def test_the_local_operator_is_unaffected_by_the_policy(service):
    set_runs(service, start="owner", approval="approver", level="physical", quota_required=True)
    from ozagia.core.agent_bridge import local_actor

    bridge = bridge_for(service)
    plan = bridge.plan_start(local_actor(), projects_for(service), {"request": "x", "idempotency_key": "k"})
    assert plan.governed is False and plan.approval == "none"


# --------------------------------------------------------------------------- #
# slash commands: owner-only commands never run from the site for other roles
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text", ["/work", "/open goal-1", "/scope", "/drafts", "/review-draft 3", "/implement fix it"])
def test_owner_only_slash_commands_are_refused_for_other_roles(service, text):
    bridge = bridge_for(service)
    with pytest.raises(RunError) as refused:
        bridge.plan_start(actor("bob", "contributor"), projects_for(service), {"request": text, "idempotency_key": "k"})
    assert refused.value.code == "owner_command_refused" and refused.value.status == 403
    assert bridge.plan_start(owner(), projects_for(service), {"request": text, "idempotency_key": "k"})


def test_plain_text_and_coordinate_are_open_to_the_start_role(service):
    bridge = bridge_for(service)
    bob = actor("bob", "contributor")
    for text in ["Check the release notes", "/coordinate check the release notes"]:
        assert bridge.plan_start(bob, projects_for(service), {"request": text, "idempotency_key": "k"})


# --------------------------------------------------------------------------- #
# approval: requests, approving, rejecting, cancelling, expiry
# --------------------------------------------------------------------------- #
def test_under_team_a_request_waits_for_an_approver_and_starts_nothing(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    result = ask(bridge, actor("alice", "contributor"), service, "Fix the scorer", key="req-1")
    assert result["schema"] == bridge_module.SCHEMA_REQUEST_CREATED and result["replayed"] is False
    request = result["request"]
    assert request["status"] == "pending" and request["text"] == "Fix the scorer"
    assert request["can_cancel"] is True and request["can_decide"] is False
    assert service.turns.count() == 0


def test_an_approver_approves_and_the_run_is_the_requesters_with_the_approver_recorded(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice, bob = actor("alice", "contributor"), actor("bob", "approver")
    request = ask(bridge, alice, service, "Fix the scorer")["request"]
    listed = bridge.requests(bob, projects_for(service))
    assert listed["can_approve"] is True and [r["id"] for r in listed["requests"]] == [request["id"]]
    assert listed["requests"][0]["level"] == "confirm"
    assert set(listed["requests"][0]["digests"]) == {"approve", "reject"}
    result, facts = decide(bridge, bob, service, request["id"])
    assert result["status"] == "approved" and result["run_session"]
    session = result["run_session"]
    wait_for(lambda: service.turns.count(session) == 1)
    view = run_view(bridge, alice, service, session)
    assert view["started_by"] == {"label": "Alice", "mine": True}
    assert view["turns"][-1]["approved_by"] == "Bob"
    assert facts["outcome"] == "approved" and facts["request_id"] == request["id"]
    assert bridge.requests(alice, projects_for(service))["requests"][0]["status"] == "approved"
    finish_and_wait(service, session)


def test_a_requester_who_is_now_an_approver_cannot_approve_their_own_request(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service, "Fix the scorer")["request"]
    promoted = actor("alice", "approver")  # the same person, promoted after asking
    with pytest.raises(RunError) as own:
        decide(bridge, promoted, service, request["id"])
    assert own.value.code == "self_approval_refused" and own.value.status == 403
    assert service.turns.count() == 0


def test_a_rejection_closes_the_request_and_starts_nothing(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service)["request"]
    result, facts = decide(bridge, actor("bob", "approver"), service, request["id"], "reject")
    assert result["status"] == "rejected" and result["run_session"] is None
    assert facts["outcome"] == "rejected" and service.turns.count() == 0
    with pytest.raises(RunError) as closed:
        decide(bridge, actor("bob", "approver"), service, request["id"])
    assert closed.value.code == "run_request_closed"


def test_only_the_requester_may_cancel_and_a_cancelled_request_cannot_be_approved(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    request = ask(bridge, alice, service)["request"]
    facts: dict = {}
    with pytest.raises(RunError) as not_yours:
        bridge.cancel_request(actor("bob", "approver"), projects_for(service), {"id": request["id"]}, facts)
    assert not_yours.value.code == "run_request_not_yours"
    cancelled = bridge.cancel_request(alice, projects_for(service), {"id": request["id"]}, facts)
    assert cancelled["status"] == "cancelled" and facts["outcome"] == "cancelled"
    with pytest.raises(RunError) as closed:
        decide(bridge, actor("bob", "approver"), service, request["id"])
    assert closed.value.code == "run_request_closed"


def test_a_request_expires_after_a_day_and_cannot_be_approved(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    now = 1_800_000_000_000
    request = ask(bridge, actor("alice", "contributor"), service, now_ms=now)["request"]
    later = now + run_requests.EXPIRY_MS + 1
    # Approvers see pending requests only; the requester still sees theirs, now expired.
    assert bridge.requests(actor("bob", "approver"), projects_for(service), now=later)["requests"] == []
    listed = bridge.requests(actor("alice", "contributor"), projects_for(service), now=later)
    assert listed["requests"][0]["status"] == "expired" and listed["requests"][0]["can_decide"] is False
    with pytest.raises(RunError) as closed:
        decide(bridge, actor("bob", "approver"), service, request["id"], now_ms=later)
    assert closed.value.code == "run_request_closed"
    assert service.turns.count() == 0


def test_approval_while_the_service_is_busy_leaves_the_request_pending(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service, "first")["request"]
    terminal = uuid.uuid4().hex
    _start_outside_the_bridge(service, terminal)
    with pytest.raises(RunError) as busy:
        decide(bridge, actor("bob", "approver"), service, request["id"])
    assert busy.value.code == "agent_busy" and busy.value.status == 409
    still = bridge.requests(actor("bob", "approver"), projects_for(service))["requests"][0]
    assert still["status"] == "pending"
    finish_and_wait(service, terminal)
    result, _ = decide(bridge, actor("bob", "approver"), service, request["id"])
    assert result["status"] == "approved"
    finish_and_wait(service, result["run_session"])


def test_an_approval_the_service_may_have_taken_closes_the_request_and_keeps_the_owner(service, monkeypatch):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service, "slow one")["request"]
    real = bridge._rpc

    def accepted_then_silent(op, **data):
        reply = real(op, **data)
        if op in {"submit", "submit_bound"}:
            raise RunError(503, "agent_service_unavailable", "timed out", reason="timeout")
        return reply

    monkeypatch.setattr(bridge, "_rpc", accepted_then_silent)
    with pytest.raises(RunError) as unconfirmed:
        decide(bridge, actor("bob", "approver"), service, request["id"])
    assert unconfirmed.value.status == 503
    monkeypatch.setattr(bridge, "_rpc", real)
    [session] = [s for s, entry in bridge.map.read()["sessions"].items() if entry["subject"] == "alice"]
    assert bridge.map.read()["sessions"][session]["turns"][-1]["approved_by"]["label"] == "Bob"
    row = bridge.requests(actor("alice", "contributor"), projects_for(service))["requests"][0]
    assert row["status"] == "unconfirmed"
    with pytest.raises(RunError) as closed:
        decide(bridge, actor("bob", "approver"), service, request["id"])
    assert closed.value.code == "run_request_closed"
    wait_for(lambda: service.turns.count(session) == 1)
    finish_and_wait(service, session)


def test_model_selection_change_refuses_a_pending_request_before_dispatch(service, monkeypatch):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service)["request"]
    assert request["inference"] == {"model_override": None}
    status = bridge._status()
    monkeypatch.setattr(bridge, "_status", lambda: {**status, "inference": {"model_override": "other/model"}})
    with pytest.raises(RunError) as changed:
        decide(bridge, actor("bob", "approver"), service, request["id"])
    assert changed.value.code == "inference_changed"
    assert service.turns.count() == 0


def test_a_policy_change_rebinds_a_pending_request_to_the_current_policy(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service)["request"]
    set_runs(service, start="contributor", approval="approver", level="physical")
    bob = actor("bob", "approver")
    listed = bridge.requests(bob, projects_for(service))["requests"][0]
    assert listed["level"] == "physical" and listed["policy_current"] is False
    result, _ = decide(bridge, bob, service, request["id"])
    assert result["status"] == "approved"
    wait_for(lambda: service.turns.count(result["run_session"]) == 1)
    finish_and_wait(service, result["run_session"])


def test_a_stale_request_can_still_be_rejected(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service)["request"]
    set_runs(service, start="contributor", approval="approver", level="physical")
    result, _ = decide(bridge, actor("bob", "approver"), service, request["id"], "reject")
    assert result["status"] == "rejected" and service.turns.count() == 0


def test_a_repeated_request_key_is_one_request_and_different_text_is_a_conflict(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    first = ask(bridge, alice, service, "Fix it", key="same")
    again = ask(bridge, alice, service, "Fix it", key="same")
    assert again["replayed"] is True and again["request"]["id"] == first["request"]["id"]
    with pytest.raises(RunError) as conflict:
        ask(bridge, alice, service, "Something else", key="same")
    assert conflict.value.code == "idempotency_conflict"


def test_two_identical_requests_from_one_requester_each_start_their_own_run(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    first = ask(bridge, alice, service, "same words", key="one")["request"]
    second = ask(bridge, alice, service, "same words", key="two")["request"]
    assert first["id"] != second["id"]
    approver = actor("bob", "approver")
    one, _ = decide(bridge, approver, service, first["id"])
    wait_for(lambda: service.turns.count(one["run_session"]) == 1)
    finish_and_wait(service, one["run_session"])  # one turn at a time: the second waits for it
    two, _ = decide(bridge, approver, service, second["id"])
    assert one["run_session"] != two["run_session"] and two["replayed"] is False
    wait_for(lambda: service.turns.count(two["run_session"]) == 1)
    finish_and_wait(service, two["run_session"])


def test_the_requester_sees_their_own_requests_and_others_see_only_pending_ones(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice, carol = actor("alice", "contributor"), actor("carol", "contributor")
    ask(bridge, alice, service, "alice asks")
    ask(bridge, carol, service, "carol asks")
    assert {r["text"] for r in bridge.requests(alice, projects_for(service))["requests"]} == {"alice asks"}
    assert bridge.requests(carol, projects_for(service))["can_approve"] is False
    assert {r["text"] for r in bridge.requests(actor("bob", "approver"), projects_for(service))["requests"]} \
        == {"alice asks", "carol asks"}


def test_a_contributor_with_no_approver_role_cannot_decide(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service)["request"]
    with pytest.raises(RunError) as no_role:
        decide(bridge, actor("carol", "contributor"), service, request["id"])
    assert no_role.value.code == "forbidden" and no_role.value.status == 403


def test_the_attention_items_list_only_requests_an_approver_can_decide(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    ask(bridge, actor("alice", "contributor"), service, "alice asks")
    bob_items = bridge.attention_items(actor("bob", "approver"), projects_for(service))
    assert len(bob_items) == 1 and bob_items[0]["requester"] == "Alice"
    assert bridge.attention_items(actor("alice", "contributor"), projects_for(service)) == []
    assert bridge.attention_items(actor("bob", "approver"), projects_for(service),
                                  now=1_900_000_000_000 + run_requests.EXPIRY_MS * 2) == []


# --------------------------------------------------------------------------- #
# quota
# --------------------------------------------------------------------------- #
def test_quota_required_refuses_when_no_window_is_active(service, monkeypatch):
    set_runs(service, quota_required=True)
    bridge = bridge_for(service)
    monkeypatch.setattr(bridge_module, "active_hard_window_ids", lambda state, at_ms: set())

    class Store:
        def __init__(self, *args, **kwargs):
            self.journal = type("J", (), {"exists": staticmethod(lambda: True)})()

        def read_snapshot(self):
            return object()

    monkeypatch.setattr(bridge_module, "OutcomeStore", Store)
    with pytest.raises(RunError) as none:
        bridge.plan_start(owner(), projects_for(service), {"request": "x", "idempotency_key": "k"})
    assert none.value.code == "quota_window_required" and none.value.status == 409
    monkeypatch.setattr(bridge_module, "active_hard_window_ids", lambda state, at_ms: {"window-1"})
    assert bridge.plan_start(owner(), projects_for(service), {"request": "x", "idempotency_key": "k"})


def test_an_unreadable_quota_record_pauses_runs_that_need_it(service, monkeypatch):
    set_runs(service, quota_required=True)
    bridge = bridge_for(service)

    class Broken:
        def __init__(self, *args, **kwargs):
            raise OSError("disk")

    monkeypatch.setattr(bridge_module, "OutcomeStore", Broken)
    with pytest.raises(RunError) as paused:
        bridge.plan_start(owner(), projects_for(service), {"request": "x", "idempotency_key": "k"})
    assert paused.value.code == "quota_unavailable" and paused.value.status == 503


# --------------------------------------------------------------------------- #
# audit facts: ids, hashes and levels, never the text
# --------------------------------------------------------------------------- #
def test_request_and_decision_facts_carry_ids_and_hashes_and_never_the_text(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    text = "Rotate the vault token ZX-42 in billing"
    facts: dict = {}
    result = bridge.submit(actor("alice", "contributor"), projects_for(service),
                           {"request": text, "idempotency_key": "audit"}, facts,
                           assured_digest=None)
    assert result["request"]["id"] and facts["outcome"] == "requested" and facts["approval"] == "approver"
    assert facts["level"] == "confirm" and facts["policy_version"] == "proj.v2"
    assert len(facts["request_sha256"]) == 64 and facts["request_length"] == len(text)
    assert "ZX-42" not in json.dumps(facts, default=str)
    _, decided = decide(bridge, actor("bob", "approver"), service, result["request"]["id"], "reject")
    assert decided["outcome"] == "rejected" and decided["level"] == "confirm"
    assert "ZX-42" not in json.dumps(decided, default=str)


# --------------------------------------------------------------------------- #
# review fixes
# --------------------------------------------------------------------------- #
def test_a_principal_with_no_role_learns_nothing_about_the_service(service):
    bridge = RunBridge(service.root, service.root / "nowhere.sock")
    with pytest.raises(RunError) as refused:
        bridge.overview(Actor(ISSUER, "eve", "Eve", core_access.NOBODY), projects_for(service))
    assert refused.value.status == 403 and refused.value.code == "forbidden"
    with pytest.raises(RunError):
        bridge.view(Actor(ISSUER, "eve", "Eve", core_access.NOBODY), projects_for(service), "a" * 32)
    # With some role, the same question gets the availability answer.
    shown = bridge.overview(actor("bob", "viewer"), projects_for(service))
    assert shown["available"] is False and shown["reason"] == "socket_missing"


def test_a_revoked_principal_gets_no_replay(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    first = ask(bridge, alice, service, "work", key="revoked-key")
    wait_for(lambda: service.turns.count(first["session"]) == 1)
    revoked = Actor(ISSUER, "alice", "Alice", core_access.NOBODY)
    with pytest.raises(RunError) as refused:
        ask(bridge, revoked, service, "work", key="revoked-key")
    assert refused.value.status == 403
    finish_and_wait(service, first["session"])


def test_a_replay_must_name_the_same_session(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    first = ask(bridge, alice, service, "work", key="session-key")
    wait_for(lambda: service.turns.count(first["session"]) == 1)
    finish_and_wait(service, first["session"])
    with pytest.raises(RunError) as conflict:
        submit(bridge, alice, service, "work", key="session-key", session="b" * 32)
    assert conflict.value.code == "idempotency_conflict"


def _entry(session: str, created: int, *, issuer=ISSUER, subject="a"):
    return session, {"session": session, "project_id": PROJECT, "issuer": issuer, "subject": subject,
                     "label": subject, "created_at": created, "last_request_at": created, "turns": []}


def test_eviction_takes_from_the_principal_with_the_most_runs_not_from_everyone(monkeypatch):
    monkeypatch.setattr(bridge_module, "MAX_SESSIONS", 4)
    sessions = dict([_entry(f"{i:032x}", 10 + i, subject="busy") for i in range(3)]
                    + [_entry(f"{9:032x}", 1, subject="quiet")])
    data = {"history_floor": 0}
    bridge_module._make_room(data, sessions, keep=set(), incoming=0)
    assert f"{9:032x}" in sessions                      # the quiet principal keeps its only run
    assert f"{0:032x}" not in sessions                  # the busy principal loses its oldest run
    assert data["history_floor"] == 10


def test_the_byte_cap_evicts_before_the_map_can_refuse(monkeypatch):
    # Six entries of about 176 bytes are 1,056 bytes, over this cap once a 600-byte turn is added.
    monkeypatch.setattr(bridge_module, "MAP_BYTES", 1_000)
    sessions = dict(_entry(f"{i:032x}", 100 + i, subject=f"p{i}") for i in range(6))
    data = {"history_floor": 0}
    bridge_module._make_room(data, sessions, keep=set(), incoming=600)
    total = sum(len(json.dumps(e, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
                for e in sessions.values())
    assert total + 600 <= 1_000 and len(sessions) < 6 and data["history_floor"] > 0


def test_a_map_lock_held_by_another_process_is_refused_not_waited_for(service, monkeypatch):
    monkeypatch.setattr(run_requests, "LOCK_WAIT_S", 0.1)
    bridge = bridge_for(service)
    directory = bridge.map.path.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    holder = os.open(directory / ".agent_sessions.lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(holder, fcntl.LOCK_EX)
    try:
        with pytest.raises(RunError) as busy:
            ask(bridge, actor("alice", "contributor"), service, "work")
        assert busy.value.code == "session_map_unavailable" and busy.value.status == 503
        assert service.turns.count() == 0
    finally:
        fcntl.flock(holder, fcntl.LOCK_UN)
        os.close(holder)


def test_a_write_failure_after_the_service_accepted_says_the_run_started_unrecorded(service, monkeypatch):
    bridge = bridge_for(service)

    def no_disk(path, data):
        raise OSError("disk full")

    monkeypatch.setattr(bridge_module, "_write_map", no_disk)
    facts: dict = {}
    result = submit(bridge, actor("alice", "contributor"), service, "work", facts=facts)
    assert result["state"] == "running" and result["recorded"] is False
    assert "could not record who started it" in result["message"]
    assert facts["outcome"] == "started_unrecorded"
    wait_for(lambda: service.turns.count(result["session"]) == 1)
    monkeypatch.undo()
    finish_and_wait(service, result["session"])


def test_browser_text_drops_terminal_key_hints_and_workspace_lines_and_hides_paths():
    text = "Workspace: /home/x/repo\nPress Ctrl+W to open details\nSaved to /srv/state/journal.jsonl now\nDone"
    assert browser_text(text) == "Saved to <path> now\nDone"


def test_a_session_without_an_entry_older_than_the_history_floor_is_owner_unknown(service):
    bridge = bridge_for(service)
    record = {"session": "c" * 32, "state": "finished", "messages": [], "activity": {}}
    viewer = actor("bob", "owner")
    older = bridge._list_row(viewer, PROJECT, "c" * 32, None, record, 1000, None, 2000, True)
    newer = bridge._list_row(viewer, PROJECT, "c" * 32, None, record, 3000, None, 2000, True)
    assert older["owner_session"] is True and older["owner_known"] is False
    assert newer["owner_session"] is True and newer["owner_known"] is True


def test_the_stream_limit_drops_to_two_per_principal_under_pressure():
    slots = StreamSlots()
    assert all(slots.acquire("one") for _ in range(4)) and slots.acquire("one") is False
    fresh = StreamSlots()
    for index in range(8):
        assert fresh.acquire(f"p{index}") and fresh.acquire(f"p{index}")
    assert fresh.acquire("p0") is False           # at half the total, two each
    assert fresh.acquire("new") is True


def test_the_session_map_parse_is_reused_until_the_file_changes(tmp_path):
    path = tmp_path / "access" / "agent_sessions.json"
    path.parent.mkdir(parents=True, mode=0o700)
    reads = []
    original = bridge_module._read_map

    def counting(p):
        reads.append(p)
        return original(p)

    bridge_module._read_map = counting
    try:
        mapped = SessionMap(path)
        with mapped.transaction() as txn:
            txn.commit()  # creates the file: one parse inside the transaction
        base = len(reads)
        mapped.read()
        mapped.read()
        assert len(reads) == base + 1  # the second read reuses the parse
        with mapped.transaction() as txn:
            txn.commit()
        mapped.read()
        assert len(reads) == base + 3  # the transaction parses, and the write changes the file
    finally:
        bridge_module._read_map = original


def test_a_request_from_someone_whose_role_was_revoked_is_closed_not_run(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice, bob = actor("alice", "contributor"), actor("bob", "approver")
    request = ask(bridge, alice, service, "Fix the scorer")["request"]
    KNOWN_GRANTS["alice"] = core_access.NOBODY   # the owner revoked Alice meanwhile
    with pytest.raises(RunError) as refused:
        decide(bridge, bob, service, request["id"])
    assert refused.value.status == 409 and refused.value.code == "requester_not_allowed"
    assert service.turns.count() == 0
    [row] = bridge.request_store.read()["requests"].values()
    assert row["status"] == "revoked"
