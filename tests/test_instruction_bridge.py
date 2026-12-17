"""Run requests for a goal with a confirmed instruction map: the request text, the turn, the
binding, requests waiting for an approver, and the refusals. Uses the real service (agent_harness.py)."""
from __future__ import annotations

import hashlib
import uuid

import pytest

from agent_harness import (
    KNOWN_GRANTS, known_grants,
    PROJECT, actor, project, set_runs_preset, wait_for, finish_and_wait,
)
from ozagia.core import agent_bridge as bridge_module
from ozagia.core import gate_policy
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.agent_bridge import RunBridge, RunError
from ozagia.core.outcomes import OutcomeStore

GOAL = "goal-x"
USER_TEXT = "Please fix the scorer"


def _doc(goal="Make the scorer handle empty input."):
    return {
        "schema": imap.SCHEMA, "id": "scorer-fix", "goal": goal,
        "scope": {"write": ["scorer.py"], "read_only": [], "forbidden": ["secrets/**"]},
        "invariants": [{"id": "i1", "text": "Never return a negative score"}],
        "decisions": [{"id": "d1", "text": "Empty input scores zero", "by": "matt", "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "empty input scores zero", "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_scorer.py"}],
        "questions": [], "rationale": {"d1": "Agreed with the reviewer."},
    }


@pytest.fixture(autouse=True)
def registry_grants(monkeypatch):
    KNOWN_GRANTS.clear()
    monkeypatch.setattr(bridge_module.core_access, "grants_for", known_grants)
    yield
    KNOWN_GRANTS.clear()


def _goal(service, *, linked_to=PROJECT, intent=GOAL):
    store = OutcomeStore(service.root, actor="test-owner")
    store.submit_intent("Fix the scorer", intent_id=intent, idempotency_key=f"{intent}-create")
    if linked_to is not None:
        store.link_project(intent, linked_to, primary=True, idempotency_key=f"{intent}-link")
    return store


def _confirm_map(store, doc, *, intent=GOAL, confirm=True):
    revision = store.read_snapshot().intent(intent).revision_hash
    mode = istore.CONFIRMED if confirm else istore.PROPOSAL
    result = istore.set_map(store, intent, doc, mode=mode, expected_revision_hash=revision,
                            idempotency_key=f"set-{uuid.uuid4().hex}", actor="test-owner")
    return result["digest"]


def _bridge(service):
    return RunBridge(service.root, service.socket)


def _projects(service):
    return (project(service.root),)


def _payload(text, *, intent=GOAL, key=None):
    payload = {"request": text, "idempotency_key": key or uuid.uuid4().hex}
    if intent is not None:
        payload["intent_id"] = intent
    return payload


def _start(bridge, who, service, text=USER_TEXT, *, intent=GOAL, key=None):
    payload = _payload(text, intent=intent, key=key)
    assured = bridge.plan_start(who, _projects(service), payload).digest
    return bridge.submit(who, _projects(service), payload, {}, assured_digest=assured)


def _request_text(service, session):
    return [text for sid, text in service.turns.started if sid == session][-1]


def _turn(bridge, session):
    return bridge.map.read()["sessions"][session]["turns"][-1]


def _requirements(doc):
    return imap.render_requirements(doc)["text"]


# --------------------------------------------------------------------------- #
# a direct start
# --------------------------------------------------------------------------- #
def test_a_run_for_a_goal_with_a_confirmed_map_gets_the_person_message_then_the_requirements(service):
    store = _goal(service)
    doc = _doc()
    digest = _confirm_map(store, doc)
    bridge = _bridge(service)
    result = _start(bridge, actor("owner", "owner"), service)
    session = result["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    assert _request_text(service, session) == f"{USER_TEXT}\n\n{_requirements(doc)}"
    turn = _turn(bridge, session)
    assert turn["instruction_digest"] == digest == istore.effective_digest(store, GOAL)
    finish_and_wait(service, session)


def test_a_goal_without_a_map_sends_the_message_unchanged_and_binds_like_a_standalone_run(service):
    _goal(service)
    bridge = _bridge(service)
    who = actor("owner", "owner")
    plan = bridge.plan_start(who, _projects(service), _payload(USER_TEXT))
    no_goal = bridge.plan_start(who, _projects(service), _payload(USER_TEXT, intent=None))
    assert plan.digest == no_goal.digest == gate_policy.digest(bridge_module.run_binding(
        PROJECT, None, hashlib.sha256(USER_TEXT.encode()).hexdigest(), bridge_module.TIMEOUT_DEFAULT_S,
        plan.policy_version, inference={"model_override": None}))
    result = _start(bridge, who, service)
    session = result["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    assert _request_text(service, session) == USER_TEXT
    assert "instruction_digest" not in _turn(bridge, session)
    finish_and_wait(service, session)


def test_a_proposal_does_not_change_the_run_until_it_is_confirmed(service):
    store = _goal(service)
    _confirm_map(store, _doc(), confirm=False)
    bridge = _bridge(service)
    result = _start(bridge, actor("owner", "owner"), service)
    session = result["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    assert _request_text(service, session) == USER_TEXT
    finish_and_wait(service, session)


def test_a_preview_is_stale_once_the_confirmed_map_changes(service):
    store = _goal(service)
    _confirm_map(store, _doc())
    bridge = _bridge(service)
    who = actor("owner", "owner")
    before = bridge.preview(who, _projects(service), _payload(USER_TEXT, key="preview-1"))["binding_digest"]
    _confirm_map(store, _doc(goal="Make the scorer handle empty input and large input."))
    after = bridge.preview(who, _projects(service), _payload(USER_TEXT, key="preview-1"))["binding_digest"]
    assert before and after and before != after
    with pytest.raises(RunError) as stale:
        bridge.submit(who, _projects(service), _payload(USER_TEXT, key="preview-1"), {},
                      assured_digest=before)
    assert stale.value.code == "stale_assurance"


def test_a_continued_run_gets_the_requirements_too(service):
    store = _goal(service)
    doc = _doc()
    _confirm_map(store, doc)
    bridge = _bridge(service)
    who = actor("owner", "owner")
    first = _start(bridge, who, service, text="First message")
    session = first["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    finish_and_wait(service, session)
    payload = _payload("Second message", intent=GOAL)
    payload["session"] = session
    assured = bridge.plan_start(who, _projects(service), payload).digest
    bridge.submit(who, _projects(service), payload, {}, assured_digest=assured)
    wait_for(lambda: service.turns.count(session) == 2)
    assert _request_text(service, session) == f"Second message\n\n{_requirements(doc)}"
    finish_and_wait(service, session)


# --------------------------------------------------------------------------- #
# requests for an approver
# --------------------------------------------------------------------------- #
def test_a_contributors_request_records_the_map_and_the_approver_is_bound_to_it(service):
    set_runs_preset(service.root, "team")
    store = _goal(service)
    doc = _doc()
    digest = _confirm_map(store, doc)
    bridge = _bridge(service)
    alice, bob = actor("alice", "contributor"), actor("bob", "approver")
    created = _start(bridge, alice, service)
    request = created["request"]
    assert request["status"] == "pending" and service.turns.count() == 0
    row = bridge.request_store.read()["requests"][request["id"]]
    assert row["instruction_digest"] == digest
    assert row["text"] == f"{USER_TEXT}\n\n{_requirements(doc)}"
    _record, _decision, _level, decision_digest = bridge.decision_plan(
        bob, _projects(service), {"id": request["id"], "decision": "approve"})
    version = bridge._policy(PROJECT).policy_version
    assert decision_digest == bridge_module.decision_digest(row, "approve", PROJECT, version)
    assert bridge_module.decision_binding(row, "approve", PROJECT, version)["run"]["instruction_digest"] == digest
    result, _facts = _decide(bridge, bob, service, request["id"])
    session = result["run_session"]
    wait_for(lambda: service.turns.count(session) == 1)
    assert _request_text(service, session) == f"{USER_TEXT}\n\n{_requirements(doc)}"
    assert _turn(bridge, session)["instruction_digest"] == digest
    finish_and_wait(service, session)


def _decide(bridge, who, service, rid):
    payload = {"id": rid, "decision": "approve"}
    digest = bridge.decision_plan(who, _projects(service), payload)[3]
    facts: dict = {}
    return bridge.decide(who, _projects(service), payload, facts, assured_digest=digest), facts


def test_a_request_made_before_a_map_changed_keeps_the_text_it_was_shown(service):
    set_runs_preset(service.root, "team")
    store = _goal(service)
    first = _doc()
    _confirm_map(store, first)
    bridge = _bridge(service)
    request = _start(bridge, actor("alice", "contributor"), service)["request"]
    _confirm_map(store, _doc(goal="A different goal entirely."))
    row = bridge.request_store.read()["requests"][request["id"]]
    assert row["text"] == f"{USER_TEXT}\n\n{_requirements(first)}"


# --------------------------------------------------------------------------- #
# refusals
# --------------------------------------------------------------------------- #
def test_a_goal_that_is_not_in_this_project_is_refused(service):
    _goal(service, linked_to="elsewhere")
    _confirm_map(OutcomeStore(service.root, actor="t"), _doc())
    bridge = _bridge(service)
    with pytest.raises(RunError) as refused:
        bridge.plan_start(actor("owner", "owner"), _projects(service), _payload(USER_TEXT))
    assert refused.value.status == 404 and refused.value.code == "goal_not_found"


def test_an_unknown_goal_is_refused_and_a_malformed_goal_id_is_a_bad_request(service):
    bridge = _bridge(service)
    who = actor("owner", "owner")
    with pytest.raises(RunError) as missing:
        bridge.plan_start(who, _projects(service), _payload(USER_TEXT, intent="no-such-goal"))
    assert missing.value.status == 404 and missing.value.code == "goal_not_found"
    with pytest.raises(RunError) as malformed:
        bridge.plan_start(who, _projects(service), _payload(USER_TEXT, intent="bad goal!"))
    assert malformed.value.status == 400 and malformed.value.code == "invalid_run_request"


def test_a_message_plus_map_too_long_for_one_run_request_is_refused(service):
    store = _goal(service)
    _confirm_map(store, _doc(goal="A long goal. " * 800))
    bridge = _bridge(service)
    with pytest.raises(RunError) as refused:
        bridge.plan_start(actor("owner", "owner"), _projects(service), _payload(USER_TEXT))
    assert refused.value.status == 400 and refused.value.code == "instruction_too_long"


def test_a_run_request_with_a_map_still_checks_slash_commands_on_the_person_message(service):
    store = _goal(service)
    _confirm_map(store, _doc())
    bridge = _bridge(service)
    with pytest.raises(RunError) as refused:
        bridge.plan_start(actor("bob", "contributor"), _projects(service), _payload("/cancel everything"))
    assert refused.value.code == "owner_command_refused"
