"""Runs for a goal's instruction map: the carried-forward note, the preview's facts, the length refusal,
sending without the map, and the refusal of a blocked map. Uses the real service (agent_harness.py)."""
from __future__ import annotations

import uuid

import pytest

from agent_harness import KNOWN_GRANTS, PROJECT, actor, finish_and_wait, known_grants, project, wait_for
from ozagia.core import agent_bridge as bridge_module
from ozagia.core import gate_policy
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.agent_bridge import RunBridge, RunError
from ozagia.core.outcomes import OutcomeStore

GOAL = "goal-carry-run"
USER_TEXT = "Please fix the scorer"


def _doc(goal="Make the scorer handle empty input."):
    return {
        "schema": imap.SCHEMA, "id": "scorer-fix", "goal": goal,
        "scope": {"write": ["scorer.py"], "read_only": [], "forbidden": ["secrets/**"]},
        "invariants": [{"id": "i1", "text": "Never return a negative score"}],
        "decisions": [{"id": "d1", "text": "Empty input scores zero", "by": "matt", "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "empty input scores zero", "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_scorer.py"}],
        "questions": [], "rationale": {},
    }


def _long_doc():
    """A map whose requirements text is about 7,000 characters, under the map's own byte limit."""
    doc = _doc()
    doc["invariants"] = [{"id": f"i{n}", "text": ("Keep this invariant in force. " * 18).strip()}
                         for n in range(1, 13)]
    return doc


@pytest.fixture(autouse=True)
def registry_grants(monkeypatch):
    KNOWN_GRANTS.clear()
    monkeypatch.setattr(bridge_module.core_access, "grants_for", known_grants)
    yield
    KNOWN_GRANTS.clear()


def _goal(service):
    store = OutcomeStore(service.root, actor="test-owner")
    store.submit_intent("Fix the scorer", intent_id=GOAL, idempotency_key=f"{GOAL}-create")
    store.link_project(GOAL, PROJECT, primary=True, idempotency_key=f"{GOAL}-link")
    return store


def _set(store, doc, *, mode=istore.CONFIRMED):
    revision = store.read_snapshot().intent(GOAL).revision_hash
    return istore.set_map(store, GOAL, doc, mode=mode, expected_revision_hash=revision,
                          idempotency_key=f"set-{uuid.uuid4().hex}", actor="test-owner")


def _bridge(service):
    return RunBridge(service.root, service.socket)


def _projects(service):
    return (project(service.root),)


def _payload(text, *, intent=GOAL, omit=None):
    payload = {"request": text, "idempotency_key": uuid.uuid4().hex}
    if intent is not None:
        payload["intent_id"] = intent
    if omit is not None:
        payload["omit_instruction"] = omit
    return payload


def _request_text(service, session):
    return [text for sid, text in service.turns.started if sid == session][-1]


def _turn(bridge, session):
    return bridge.map.read()["sessions"][session]["turns"][-1]


def _start(bridge, who, service, payload):
    assured = bridge.plan_start(who, _projects(service), payload).digest
    return bridge.submit(who, _projects(service), payload, {}, assured_digest=assured)


# --------------------------------------------------------------------------- #
# the carried-forward note
# --------------------------------------------------------------------------- #
def test_a_run_for_a_goal_whose_map_is_carried_says_so_in_the_text_and_binds_no_map(service):
    store = _goal(service)
    _set(store, _doc())
    store.revise_intent(GOAL, "Make the scorer handle empty input and report it.", criteria=[],
                        reason="steered", idempotency_key="rev-1", actor="test-owner")
    who = actor("owner", "owner")
    bridge = _bridge(service)
    plan = bridge.plan_start(who, _projects(service), _payload(USER_TEXT))
    assert plan.text == f"{USER_TEXT}\n\n{istore.CARRY_NOTE.format(digest=imap.digest(_doc())[:12])}"
    assert plan.instruction_digest is None and plan.instruction["state"] == "carried"
    no_goal = bridge.plan_start(who, _projects(service), _payload(USER_TEXT, intent=None))
    assert plan.digest == gate_policy.digest(bridge_module.run_binding(
        PROJECT, None, plan.text_sha, bridge_module.TIMEOUT_DEFAULT_S, plan.policy_version,
        inference={"model_override": None}))
    assert no_goal.digest != plan.digest  # the note is in the text, so the text digest differs
    result = _start(bridge, who, service, _payload(USER_TEXT))
    session = result["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    assert _request_text(service, session) == plan.text
    assert "instruction_digest" not in _turn(bridge, session)
    finish_and_wait(service, session)


def test_the_preview_says_a_carried_map_is_not_applied(service):
    store = _goal(service)
    _set(store, _doc())
    store.revise_intent(GOAL, "A new outcome.", criteria=[], reason="steered",
                        idempotency_key="rev-1", actor="test-owner")
    preview = _bridge(service).preview(actor("owner", "owner"), _projects(service), _payload(USER_TEXT))
    assert preview["available"] is True
    # The carried digest is shown for the person, but it is not in the binding (see the run digest test).
    assert preview["instruction"]["state"] == "carried"
    assert preview["instruction"]["digest"] == imap.digest(_doc())


def test_a_goal_with_no_map_and_no_earlier_map_gets_no_note(service):
    _goal(service)
    bridge = _bridge(service)
    plan = bridge.plan_start(actor("owner", "owner"), _projects(service), _payload(USER_TEXT))
    assert plan.text == USER_TEXT and plan.instruction["state"] == "none"


# --------------------------------------------------------------------------- #
# the preview facts for a confirmed map, the length refusal and sending without the map
# --------------------------------------------------------------------------- #
def test_the_preview_of_a_confirmed_map_shows_its_digest_and_lengths(service):
    store = _goal(service)
    _set(store, _doc())
    preview = _bridge(service).preview(actor("owner", "owner"), _projects(service), _payload(USER_TEXT))
    facts = preview["instruction"]
    rendered = imap.render_requirements(_doc())["text"]
    assert preview["available"] is True
    assert facts == {"state": "confirmed", "digest": imap.digest(_doc()), "rendered_length": len(rendered),
                     "combined_length": len(USER_TEXT) + 2 + len(rendered), "limit": bridge_module.REQUEST_MAX,
                     "fits": True}
    assert istore.effective_digest(store, GOAL) == facts["digest"]


def test_a_request_too_long_with_the_map_is_refused_before_submit_with_its_sizes(service):
    store = _goal(service)
    _set(store, _long_doc())
    bridge = _bridge(service)
    long_text = "x" * 2_000
    preview = bridge.preview(actor("owner", "owner"), _projects(service), _payload(long_text))
    assert preview["available"] is False and preview["reason"] == "instruction_too_long"
    assert "send it without the map" in preview["message"]
    facts = preview["instruction"]
    assert facts["fits"] is False and facts["state"] == "confirmed"
    assert facts["combined_length"] > facts["limit"] == bridge_module.REQUEST_MAX
    assert facts["rendered_length"] == len(imap.render_requirements(_long_doc())["text"])
    with pytest.raises(RunError) as caught:
        bridge.submit(actor("owner", "owner"), _projects(service), _payload(long_text), {}, assured_digest=None)
    assert caught.value.code == "instruction_too_long" and caught.value.status == 400
    assert caught.value.details["fits"] is False


def test_sending_without_the_map_is_an_explicit_choice_that_removes_the_map_from_the_run(service):
    store = _goal(service)
    digest = _set(store, _long_doc())["digest"]
    who = actor("owner", "owner")
    bridge = _bridge(service)
    long_text = "x" * 2_000
    preview = bridge.preview(who, _projects(service), _payload(long_text, omit=True))
    assert preview["available"] is True
    assert preview["instruction"]["state"] == "omitted" and preview["instruction"]["digest"] is None
    no_goal = bridge.plan_start(who, _projects(service), _payload(long_text, intent=None))
    assert preview["binding_digest"] == no_goal.digest  # the binding is the one a goal without a map gets
    result = _start(bridge, who, service, _payload(long_text, omit=True))
    session = result["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    assert _request_text(service, session) == long_text
    assert "instruction_digest" not in _turn(bridge, session)
    assert digest == istore.effective_digest(store, GOAL)  # the map is still confirmed for later runs
    finish_and_wait(service, session)


def test_omit_must_be_a_boolean(service):
    _goal(service)
    payload = _payload(USER_TEXT)
    payload["omit_instruction"] = "yes"
    with pytest.raises(RunError) as caught:
        _bridge(service).plan_start(actor("owner", "owner"), _projects(service), payload)
    assert caught.value.code == "invalid_run_request"


def test_a_goal_run_with_a_map_that_fits_sends_the_map(service):
    store = _goal(service)
    digest = _set(store, _doc())["digest"]
    who = actor("owner", "owner")
    bridge = _bridge(service)
    preview = bridge.preview(who, _projects(service), _payload(USER_TEXT))
    assert preview["instruction"]["digest"] == digest
    result = _start(bridge, who, service, _payload(USER_TEXT))
    session = result["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    assert _request_text(service, session).startswith(USER_TEXT + "\n\nGoal: ")
    finish_and_wait(service, session)


# --------------------------------------------------------------------------- #
# a blocked map is refused when a run is planned
# --------------------------------------------------------------------------- #
def test_a_confirmed_map_with_a_block_changed_outside_the_normal_path_is_refused(service):
    store = _goal(service)
    doc = _doc()
    doc["scope"]["write"] = ["scorer.py", "secrets/key.py"]  # a write path that secrets/** forbids: a block
    istore.write_map(istore.content_dir(store), doc)
    revision = store.read_snapshot().intent(GOAL).revision_hash
    store.append_event(GOAL, istore.SET_KIND,
                       {"revision_hash": revision, "digest": imap.digest(doc), "mode": istore.CONFIRMED},
                       actor="outside", expected_revision_hash=revision, idempotency_key="oob-1")
    bridge = _bridge(service)
    with pytest.raises(RunError) as caught:
        bridge.plan_start(actor("owner", "owner"), _projects(service), _payload(USER_TEXT))
    assert caught.value.code == "instruction_blocked" and caught.value.status == 409
    assert caught.value.details["findings"][0]["code"] == "scope_conflict"
    preview = bridge.preview(actor("owner", "owner"), _projects(service), _payload(USER_TEXT))
    assert preview["available"] is False and preview["reason"] == "instruction_blocked"
    assert preview["instruction"]["findings"][0]["nodes"] == ["secrets/key.py", "secrets/**"]
    assert _bridge(service).map.read()["sessions"] == {}


def test_the_bridge_reads_the_goal_as_visible_only_in_its_project(service):
    store = OutcomeStore(service.root, actor="test-owner")
    store.submit_intent("Elsewhere", intent_id="goal-other", idempotency_key="other-create")
    store.link_project("goal-other", "some-other-project", primary=True, idempotency_key="other-link")
    with pytest.raises(RunError) as caught:
        _bridge(service).plan_start(actor("owner", "owner"), _projects(service),
                                    _payload(USER_TEXT, intent="goal-other"))
    assert caught.value.code == "goal_not_found"

