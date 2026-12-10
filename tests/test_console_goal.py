"""The site's goal read: one bounded payload per goal, scoped to the project."""
from __future__ import annotations

import pytest

from ozagia import console
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.project_workspace import ProjectRegistration


@pytest.fixture()
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Ship it", criteria=["it ships"], intent_id="goal", idempotency_key="s")
    store.link_project("goal", "proj", primary=True, idempotency_key="l")
    store.add_work("goal", "Build", work_id="w1", idempotency_key="w1")
    store.add_work("goal", "Test", work_id="w2", depends_on=["w1"], idempotency_key="w2")
    store.start_attempt("goal", "w1", attempt_id="a1", worker_ref="worker", idempotency_key="go")
    store.submit_intent("Elsewhere", intent_id="other", idempotency_key="o")
    store.link_project("other", "other-project", primary=True, idempotency_key="ol")
    store.submit_intent("Loose", intent_id="loose:v1.2", idempotency_key="loose")
    server = console.create_server(root, port=0, projects=[
        ProjectRegistration("proj", "Project", root)], manage_registry=False)
    yield server.state
    server.server_close()


def test_goal_payload_has_work_attempts_and_dependencies(state):
    goal = console._goal_payload(state, {"project_id": "proj", "intent_id": "goal"})
    assert goal["schema"] == "ozagia.console.goal.v1"
    assert goal["linked"] is True and goal["project_link_ids"]
    assert goal["revision"]["requested_outcome"] == "Ship it"
    assert goal["criteria"][0]["criterion"] == "it ships"
    work = {row["work_id"]: row for row in goal["work"]}
    assert work["w1"]["attempts"][0]["worker_ref"] == "worker"
    assert work["w1"]["attempts"][0]["state"] == "running"
    assert work["w2"]["blocked_by"] == ["w1"]
    assert all(row["revision_current"] for row in goal["work"])
    assert goal["writes"] is True


def test_goals_linked_only_elsewhere_are_not_visible(state):
    with pytest.raises(console.RequestError) as caught:
        console._goal_payload(state, {"project_id": "proj", "intent_id": "other"})
    assert caught.value.status == 404 and caught.value.code == "goal_not_found"


def test_unlinked_goals_with_store_ids_are_visible_but_not_linked(state):
    goal = console._goal_payload(state, {"project_id": "proj", "intent_id": "loose:v1.2"})
    assert goal["linked"] is False and goal["project_link_ids"] == []
    assert goal["tracker_references"] == []


@pytest.mark.parametrize("params,status", [
    ({"project_id": "proj"}, 400),
    ({"project_id": "nope", "intent_id": "goal"}, 404),
    ({"project_id": "proj", "intent_id": "missing"}, 404),
    ({"project_id": "proj", "intent_id": "goal", "extra": "1"}, 400),
    ({"project_id": "proj", "intent_id": "bad id"}, 400),
])
def test_invalid_goal_requests(state, params, status):
    with pytest.raises(console.RequestError) as caught:
        console._goal_payload(state, params)
    assert caught.value.status == status


def test_goal_reads_do_not_write(state):
    journal = OutcomeStore(state.projects[0].root).journal
    before = journal.read_bytes()
    console._goal_payload(state, {"project_id": "proj", "intent_id": "goal"})
    assert journal.read_bytes() == before
