"""Second review of the R5 Run lens: the fixes, one test per finding.

The probes from the review (``/tmp/r5scratch/test_scratch.py``) are the first
tests here; they assert the fixed behaviour. The rest cover the other
blocking and non-blocking items. The real protocol-1 service runs on a temp
socket (agent_harness.py); nothing calls a model.
"""

from __future__ import annotations

import uuid

import pytest

from agent_harness import (
    ISSUER, KNOWN_GRANTS, PROJECT, _start_outside_the_bridge, actor, finish_and_wait, known_grants, project,
    run_view, set_runs_preset, submit, wait_for,
)
from ozagia.core import access as core_access
from ozagia.core import agent_bridge as bridge_module
from ozagia.core import gate_policy
from ozagia.core import run_requests
from ozagia.core.agent_bridge import Actor, RunBridge, RunError


@pytest.fixture(autouse=True)
def registry_grants(monkeypatch):
    KNOWN_GRANTS.clear()
    monkeypatch.setattr(bridge_module.core_access, "grants_for", known_grants)
    yield
    KNOWN_GRANTS.clear()


def bridge_for(service) -> RunBridge:
    return RunBridge(service.root, service.socket)


def P(service):
    return (project(service.root),)


def set_runs(service, **fields) -> None:
    base = gate_policy.RunPolicy(**fields).to_dict()
    gate_policy.change(service.root, PROJECT, {"decision": "confirm", "evidence": "confirm", "gates": {},
                                               "runs": base}, changed_by="test-owner", assurance="terminal")


def decide(bridge, who, service, rid, decision="approve", *, now_ms=None):
    """What the console does for an approver: check the decision, then decide with the digest verified."""
    payload = {"id": rid, "decision": decision}
    _record, _decision, _level, digest = bridge.decision_plan(who, P(service), payload, now=now_ms)
    facts: dict = {}
    result = bridge.decide(who, P(service), payload, facts, now_ms=now_ms, assured_digest=digest)
    return result, facts


def ask(bridge, who, service, text="Fix the scorer", *, key=None, session=None, now_ms=None):
    return submit(bridge, who, service, text, key=key, session=session, now_ms=now_ms)


class _Quota:
    """Stands in for the quota record: no window unless a test says otherwise."""

    def __init__(self, active: bool) -> None:
        self.active = active

    def install(self, monkeypatch) -> None:
        active = self.active

        class Store:
            def __init__(self, *args, **kwargs):
                self.journal = type("J", (), {"exists": staticmethod(lambda: True)})()

            def read_snapshot(self):
                return object()

        monkeypatch.setattr(bridge_module, "OutcomeStore", Store)
        monkeypatch.setattr(bridge_module, "active_hard_window_ids",
                            lambda state, at_ms: {"window-1"} if active else set())


# --------------------------------------------------------------------------- #
# Blocking 1: a request may continue only what its requester may continue
# --------------------------------------------------------------------------- #
def test_a_request_cannot_continue_the_owners_terminal_session(service):
    """Probe: a contributor's request for an owner TUI session was stored and, once approved, sent a turn."""
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    tui = uuid.uuid4().hex
    _start_outside_the_bridge(service, tui)
    finish_and_wait(service, tui)
    with pytest.raises(RunError) as refused:
        ask(bridge, actor("bob", "contributor"), service, "continue the owner's run", session=tui)
    assert refused.value.status == 403 and refused.value.code == "run_not_visible"
    assert bridge.request_store.read()["requests"] == {}
    assert service.turns.count(tui) == 1


def test_a_request_cannot_continue_another_contributors_run(service):
    """Probe: a contributor's request against another contributor's run reached the service on approval."""
    bridge = bridge_for(service)
    session = ask(bridge, actor("alice", "contributor"), service, "alice's run")["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    finish_and_wait(service, session)
    set_runs_preset(service.root, "team")
    with pytest.raises(RunError) as refused:
        ask(bridge, actor("bob", "contributor"), service, "inject into alice's run", session=session)
    assert refused.value.code == "run_not_visible"
    assert service.turns.count(session) == 1


def test_a_requester_may_ask_to_continue_their_own_run(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    first = ask(bridge, alice, service, "first")["request"]
    result, _ = decide(bridge, actor("bob", "approver"), service, first["id"])
    run = result["run_session"]
    wait_for(lambda: service.turns.count(run) == 1)
    finish_and_wait(service, run)
    created = ask(bridge, alice, service, "second", session=run)
    assert created["schema"] == bridge_module.SCHEMA_REQUEST_CREATED
    assert created["request"]["target"] == {"kind": "continue", "run": run, "owner_session": False,
                                            "started_by": "Alice"}
    result, _ = decide(bridge, actor("bob", "approver"), service, created["request"]["id"])
    wait_for(lambda: service.turns.count(run) == 2)
    assert result["run_session"] == run
    finish_and_wait(service, run)


# --------------------------------------------------------------------------- #
# Blocking 2: start preconditions are checked again at approval
# --------------------------------------------------------------------------- #
def test_approval_refuses_when_the_quota_window_has_closed_and_keeps_the_request(service, monkeypatch):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    request = ask(bridge, actor("alice", "contributor"), service, "inside a window")["request"]
    set_runs(service, start="contributor", approval="approver", level="confirm", quota_required=True)
    _Quota(active=False).install(monkeypatch)
    with pytest.raises(RunError) as closed:
        decide(bridge, actor("bob", "approver"), service, request["id"])
    assert closed.value.code == "quota_window_required" and closed.value.status == 409
    assert bridge.requests(actor("bob", "approver"), P(service))["requests"][0]["status"] == "pending"
    assert service.turns.count() == 0
    _Quota(active=True).install(monkeypatch)
    result, _ = decide(bridge, actor("bob", "approver"), service, request["id"])
    assert result["status"] == "approved"
    finish_and_wait(service, result["run_session"])


# --------------------------------------------------------------------------- #
# Blocking 3: the request store cannot be filled by one requester
# --------------------------------------------------------------------------- #
def test_a_requester_has_a_cap_on_pending_requests_and_a_rate_limit(service, monkeypatch):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    made = [ask(bridge, alice, service, f"r{i}")["request"]["id"] for i in range(5)]
    with pytest.raises(RunError) as capped:
        ask(bridge, alice, service, "one too many")
    assert capped.value.status == 429 and capped.value.code == "too_many_pending_requests"
    bridge.cancel_request(alice, P(service), {"id": made[0]}, {})
    assert ask(bridge, alice, service, "room again")["schema"] == bridge_module.SCHEMA_REQUEST_CREATED


def test_the_hourly_rate_limit_refuses_with_retry_after(service, monkeypatch):
    set_runs_preset(service.root, "team")
    monkeypatch.setattr(bridge_module, "MAX_PENDING_PER_REQUESTER", 100)
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    now = 1_800_000_000_000
    for i in range(bridge_module.SUBMIT_LIMIT):
        ask(bridge, alice, service, f"r{i}", now_ms=now + i)
    with pytest.raises(RunError) as limited:
        ask(bridge, alice, service, "seventh", now_ms=now + 10)
    assert limited.value.status == 429 and limited.value.code == "rate_limited"
    assert int(limited.value.headers["Retry-After"]) >= 1


def test_expired_requests_are_settled_in_storage_and_then_evicted(service, monkeypatch):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    now = 1_800_000_000_000
    old = ask(bridge, actor("alice", "contributor"), service, "old", now_ms=now)["request"]
    later = now + run_requests.EXPIRY_MS + 1
    ask(bridge, actor("bob", "contributor"), service, "new", now_ms=later)
    row = bridge.request_store.read()["requests"][old["id"]]
    assert row["status"] == "expired"
    monkeypatch.setattr(run_requests, "MAX_REQUESTS", 2)
    ask(bridge, actor("carol", "contributor"), service, "third", now_ms=later + 1)
    assert old["id"] not in bridge.request_store.read()["requests"]


def test_a_full_store_evicts_the_oldest_closed_request_and_refuses_when_none_is_closed(service, monkeypatch):
    set_runs_preset(service.root, "team")
    monkeypatch.setattr(run_requests, "MAX_REQUESTS", 3)
    bridge = bridge_for(service)
    first = ask(bridge, actor("alice", "contributor"), service, "first")["request"]
    ask(bridge, actor("bob", "contributor"), service, "second")
    ask(bridge, actor("carol", "contributor"), service, "third")
    with pytest.raises(RunError) as full:
        ask(bridge, actor("dan", "contributor"), service, "fourth")
    assert full.value.code == "run_requests_full"
    decide(bridge, actor("olive", "approver"), service, first["id"], "reject")
    ask(bridge, actor("dan", "contributor"), service, "fourth")
    assert first["id"] not in bridge.request_store.read()["requests"]


def test_the_byte_cap_fills_without_blocking_decide_or_cancel(service, monkeypatch):
    set_runs_preset(service.root, "team")
    monkeypatch.setattr(run_requests, "MAX_BYTES", 60_000)
    monkeypatch.setattr(run_requests, "WRITE_RESERVE_BYTES", 10_000)
    bridge = bridge_for(service)
    text = "x" * 2000
    ids = []
    for index in range(40):
        try:
            ids.append(ask(bridge, actor(f"user{index}", "contributor"), service, text)["request"]["id"])
        except RunError as exc:
            assert exc.code == "run_requests_full"
            break
    assert len(ids) >= 15
    victim = ids[0]
    bridge.cancel_request(actor("user0", "contributor"), P(service), {"id": victim}, {})
    result, _ = decide(bridge, actor("olive", "approver"), service, ids[1], "reject")
    assert result["status"] == "rejected"
    assert service.turns.count() == 0


def test_control_and_bidi_characters_are_refused_and_stored_size_is_bounded(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    for bad in ("look\x01here", "a\u202eb", "tab\x0cform", "carriage\rreturn"):
        with pytest.raises(RunError) as refused:
            ask(bridge, alice, service, bad)
        assert refused.value.status == 400 and refused.value.code == "invalid_run_request"
    created = ask(bridge, alice, service, "line one\nline two\tindented")["request"]
    assert created["text"] == "line one\nline two\tindented"
    # 8,000 characters outside the BMP are 32,000 UTF-8 bytes, the most a request can store.
    big = ask(bridge, actor("bob", "contributor"), service, "\U0001F600" * bridge_module.REQUEST_MAX)
    assert big["request"]["status"] == "pending"
    with pytest.raises(RunError) as long:
        ask(bridge, actor("carol", "contributor"), service, "a" * (bridge_module.REQUEST_MAX + 1))
    assert long.value.status == 400


# --------------------------------------------------------------------------- #
# Blocking 4: approvers and owners start directly; contributors ask
# --------------------------------------------------------------------------- #
def test_under_team_approvers_and_owners_start_directly_and_contributors_ask(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    owner_preview = bridge.preview(actor("olive", "owner"), P(service), {"request": "x", "idempotency_key": "k1"})
    approver_preview = bridge.preview(actor("carol", "approver"), P(service), {"request": "x", "idempotency_key": "k2"})
    contributor_preview = bridge.preview(actor("bob", "contributor"), P(service),
                                         {"request": "x", "idempotency_key": "k3"})
    assert owner_preview["requires"] == "starter" and owner_preview["level"] == "confirm"
    assert approver_preview["requires"] == "starter"
    assert contributor_preview["requires"] == "approver"
    owner_run = ask(bridge, actor("olive", "owner"), service, "owner's own run")
    assert owner_run["schema"] == bridge_module.SCHEMA_SUBMIT
    wait_for(lambda: service.turns.count(owner_run["session"]) == 1)
    finish_and_wait(service, owner_run["session"])
    approver_run = ask(bridge, actor("carol", "approver"), service, "approver's run")
    assert approver_run["schema"] == bridge_module.SCHEMA_SUBMIT
    finish_and_wait(service, approver_run["session"])


# --------------------------------------------------------------------------- #
# Non-blocking: digests, purpose, the approver's card
# --------------------------------------------------------------------------- #
def test_approve_reject_and_a_direct_start_have_different_digests(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    bob = actor("bob", "contributor")
    carol = actor("carol", "approver")
    rid = ask(bridge, bob, service, "same text")["request"]["id"]
    listed = bridge.requests(carol, P(service))["requests"][0]
    approve, reject = listed["digests"]["approve"], listed["digests"]["reject"]
    start = bridge.plan_start(actor("olive", "owner"), P(service),
                              {"request": "same text", "idempotency_key": "x"}).digest
    assert len({approve, reject, start}) == 3
    with pytest.raises(RunError) as swapped:
        bridge.decide(carol, P(service), {"id": rid, "decision": "approve"}, {}, assured_digest=reject)
    assert swapped.value.code == "stale_assurance"
    assert service.turns.count() == 0


def test_every_runs_digest_names_its_purpose(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    rid = ask(bridge, actor("bob", "contributor"), service, "purpose")["request"]["id"]
    record = bridge.request_store.read()["requests"][rid]
    assert bridge_module.run_binding(PROJECT, None, record["text_sha256"], 1800, "v")["purpose"] == "start"
    for decision in ("approve", "reject"):
        binding = bridge_module.decision_binding(record, decision, PROJECT, "v")
        assert binding["purpose"] == decision and binding["request_id"] == rid


def test_the_card_shows_the_time_limit_the_target_and_a_short_principal_id(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    ask(bridge, actor("bob", "contributor"), service, "card")
    [row] = bridge.requests(actor("carol", "approver"), P(service))["requests"]
    assert row["timeout_seconds"] == 1800 and row["target"]["kind"] == "new"
    assert row["requester"]["label"] == "Bob" and len(row["requester"]["short_id"]) == 8
    assert row["hidden_characters"] is False
    assert row["level"] == "confirm" and row["policy_current"] is True and row["can_decide"] is True


def test_a_request_with_hidden_characters_on_file_is_flagged_for_the_approver(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    with bridge.request_store.transaction(1000) as txn:
        record = {"project_id": PROJECT, "requester": {"issuer": "x", "subject": "y", "label": "Y"},
                  "text": "pay\u202e 10", "timeout_seconds": 1800, "session": None, "policy_version": "v"}
        row, _ = run_requests.create(txn.data, record=record, requester_key="k" * 64, key_sha="s" * 64,
                                     text_sha="t" * 64, now=1000, max_pending=5, recent_limit=6,
                                     window_ms=3_600_000)
        txn.commit()
    [listed] = bridge.requests(actor("carol", "approver"), P(service), now=2000)["requests"]
    assert listed["hidden_characters"] is True and listed["id"] == row["id"]


# --------------------------------------------------------------------------- #
# Non-blocking: stale requests, approvals that crashed, revoked requesters
# --------------------------------------------------------------------------- #
def test_an_approval_left_approving_after_a_crash_reads_as_unconfirmed(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    rid = ask(bridge, actor("bob", "contributor"), service, "crashed")["request"]["id"]
    now = 1_800_000_000_000
    with bridge.request_store.transaction(now) as txn:
        row = txn.data["requests"][rid]
        row.update(status="approving", approving_at=now, approving_by={"label": "Carol", "key": "c" * 64})
        txn.commit()
    later = now + run_requests.APPROVING_STALE_MS + 1
    [listed] = bridge.requests(actor("bob", "contributor"), P(service), now=later)["requests"]
    assert listed["status"] == "unconfirmed"
    with pytest.raises(RunError) as closed:
        decide(bridge, actor("carol", "approver"), service, rid, now_ms=later)
    assert closed.value.code == "run_request_closed"
    with bridge.request_store.transaction(later):  # any write settles the row and keeps the approver's name
        pass
    assert bridge.request_store.read()["requests"][rid]["decided_by"]["label"] == "Carol"


def test_a_fresh_approving_request_cannot_be_decided_twice(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    rid = ask(bridge, actor("bob", "contributor"), service, "in flight")["request"]["id"]
    now = 1_800_000_000_000
    with bridge.request_store.transaction(now) as txn:
        txn.data["requests"][rid].update(status="approving", approving_at=now,
                                         approving_by={"label": "Carol", "key": "c" * 64})
        txn.commit()
    with pytest.raises(RunError) as busy:
        decide(bridge, actor("dan", "approver"), service, rid, now_ms=now + 1000)
    assert busy.value.code == "run_request_closed"


def test_a_requester_whose_role_lapsed_gets_a_revoked_request(service):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    rid = ask(bridge, alice, service, "lapsed")["request"]["id"]
    KNOWN_GRANTS["alice"] = core_access.NOBODY
    with pytest.raises(RunError) as refused:
        decide(bridge, actor("bob", "approver"), service, rid)
    assert refused.value.code == "requester_not_allowed"
    listed = bridge.requests(actor("alice", "viewer"), P(service))  # the same person, now a viewer
    assert listed["requests"][0]["status"] == "revoked"


def test_a_registry_read_error_during_a_decision_is_503_not_500(service, monkeypatch):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    rid = ask(bridge, actor("bob", "contributor"), service, "registry down")["request"]["id"]

    def broken(*_args, **_kwargs):
        raise core_access.AccessError("registry unreadable")

    monkeypatch.setattr(bridge_module.core_access, "grants_for", broken)
    with pytest.raises(RunError) as unavailable:
        decide(bridge, actor("carol", "approver"), service, rid)
    assert unavailable.value.status == 503 and unavailable.value.code == "runs_unavailable"
    assert bridge.request_store.read()["requests"][rid]["status"] == "pending"


# --------------------------------------------------------------------------- #
# Non-blocking: learning nothing without a role; follow-ups; start role on controls
# --------------------------------------------------------------------------- #
def test_a_role_elsewhere_gets_403_before_any_service_call(service, monkeypatch):
    bridge = bridge_for(service)
    calls = []
    monkeypatch.setattr(bridge, "_rpc", lambda op, **data: calls.append(op))
    elsewhere_only = Actor(ISSUER, "alice", "Alice", core_access.Grants(roles={"elsewhere": "viewer"}))
    with pytest.raises(RunError) as refused:
        bridge.overview(elsewhere_only, P(service))
    assert refused.value.status == 403 and calls == []
    with pytest.raises(RunError) as view_refused:
        bridge.view(elsewhere_only, P(service), "a" * 32)
    assert view_refused.value.status == 403 and calls == []


def test_an_unconfirmed_follow_up_is_not_reported_as_replayed(service, monkeypatch):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = ask(bridge, alice, service, "first")["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    finish_and_wait(service, session)
    real = bridge._rpc

    def timed_out(op, **data):
        if op in {"submit", "submit_bound"}:
            raise RunError(503, "agent_service_unavailable", "timed out", reason="timeout")
        return real(op, **data)

    monkeypatch.setattr(bridge, "_rpc", timed_out)
    with pytest.raises(RunError) as unconfirmed:
        ask(bridge, alice, service, "follow-up", session=session, key="same-key")
    assert unconfirmed.value.status == 503
    monkeypatch.setattr(bridge, "_rpc", real)
    again = ask(bridge, alice, service, "follow-up", session=session, key="same-key")
    assert again["replayed"] is False
    wait_for(lambda: service.turns.count(session) == 2)
    finish_and_wait(service, session)


def test_a_turn_the_service_has_is_reported_as_replayed(service, monkeypatch):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = ask(bridge, alice, service, "first")["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    finish_and_wait(service, session)
    real = bridge._rpc

    def accepted_then_timed_out(op, **data):
        reply = real(op, **data)
        if op in {"submit", "submit_bound"}:
            raise RunError(503, "agent_service_unavailable", "timed out", reason="timeout")
        return reply

    monkeypatch.setattr(bridge, "_rpc", accepted_then_timed_out)
    with pytest.raises(RunError):
        ask(bridge, alice, service, "follow-up", session=session, key="same-key")
    monkeypatch.setattr(bridge, "_rpc", real)
    again = ask(bridge, alice, service, "follow-up", session=session, key="same-key")
    assert again["replayed"] is True
    wait_for(lambda: service.turns.count(session) == 2)
    finish_and_wait(service, session)


def test_continue_is_offered_only_to_people_who_meet_the_start_role(service):
    bridge = bridge_for(service)
    alice = actor("alice", "contributor")
    session = ask(bridge, alice, service, "mine")["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    finish_and_wait(service, session)
    assert run_view(bridge, alice, service, session)["controls"]["continue"] is True
    set_runs(service, start="approver")
    assert run_view(bridge, alice, service, session)["controls"]["continue"] is False
    assert run_view(bridge, actor("olive", "owner"), service, session)["controls"]["continue"] is True
    listed = bridge.overview(alice, P(service))["runs"]
    assert [row["controls"]["continue"] for row in listed if row["session"] == session] == [False]



def test_no_request_lock_is_held_while_the_service_is_called(service, monkeypatch):
    set_runs_preset(service.root, "team")
    bridge = bridge_for(service)
    rid = ask(bridge, actor("bob", "contributor"), service, "outside the lock")["request"]["id"]
    real = bridge._rpc
    held_during_call: list[bool] = []

    def probe(op, **data):
        held_during_call.append(bridge.request_store._thread_lock.locked())
        return real(op, **data)

    monkeypatch.setattr(bridge, "_rpc", probe)
    result, _ = decide(bridge, actor("carol", "approver"), service, rid)
    assert held_during_call and not any(held_during_call)
    assert result["status"] == "approved"
    wait_for(lambda: service.turns.count(result["run_session"]) == 1)
    finish_and_wait(service, result["run_session"])
