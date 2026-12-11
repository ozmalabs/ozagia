"""Research contradictions as attention conditions of linked investigations."""
from __future__ import annotations

from pathlib import Path

import json

import pytest

from ozagia.core import attention as A
from ozagia.core import research_index, research_links
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.research.contradiction import record_contradiction
from ozagia.research.graph import ResearchGraph

NOW = 1_800_000_000_000


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})


def _project(tmp_path: Path, name: str) -> tuple[ProjectRegistration, OutcomeStore]:
    root = tmp_path / name
    root.mkdir()
    return ProjectRegistration(name, name.title(), root), OutcomeStore(root, actor="tester")


def _goal(store: OutcomeStore, project_id: str, intent_id: str = "goal") -> None:
    store.submit_intent("Ship it", intent_id=intent_id, idempotency_key=f"s-{intent_id}")
    store.link_project(intent_id, project_id, primary=True, idempotency_key=f"l-{intent_id}")


def _investigation(root: Path, investigation_id: str = "inv-x"):
    graph = ResearchGraph.create("Does X cause Y?", root=root, investigation_id=investigation_id,
                                 mode="empirical")
    left = graph.record("Claim", wording="X raises Y", status="supported_within_scope")
    right = graph.record("Claim", wording="X does not raise Y", status="open")
    contradiction = record_contradiction(graph, claim_a_id=left["id"], claim_b_id=right["id"],
                                         kind="other", rationale="conflict", reviewer="r")
    return graph, left["id"], right["id"], contradiction["contradiction"]["id"]


def _link(store: OutcomeStore, root: Path, investigation_id: str, *, project_id: str = "proj",
          intent_id: str = "goal") -> None:
    revision = store.materialize().intent(intent_id).revision_hash
    research_links.set_link(store, research_index.location(root), project_id=project_id, intent_id=intent_id,
                            investigation_id=investigation_id, expected_revision_hash=revision,
                            idempotency_key=f"link-{investigation_id}-{intent_id}", unlink=False,
                            actor="tester")


@pytest.fixture()
def linked(tmp_path):
    project, store = _project(tmp_path, "proj")
    _goal(store, "proj")
    graph, left, right, contradiction = _investigation(project.root)
    _link(store, project.root, "inv-x")
    return {"project": project, "store": store, "graph": graph, "left": left, "right": right,
            "contradiction": contradiction}


def test_a_candidate_contradiction_in_a_linked_investigation_is_a_condition(linked):
    payload = A.inbox([linked["project"]], None, NOW)
    (item,) = payload["items"]
    assert item["kind"] == "contradiction" and item["rank"] == A.RANK_RESEARCH
    assert item["urgent"] is False and item["intent_id"] == "goal"
    (member,) = item["members"]
    assert member["occurrence"].startswith(f"contradiction:goal:inv-x:{linked['contradiction']}:event-")
    assert member["label"].startswith("Contradiction to review: X raises Y vs X does not raise Y")
    assert payload["count"] == 1
    assert "contradiction" in payload["coverage"]["derived"]


def test_a_recorded_decision_clears_the_condition_and_it_stays_cleared(linked):
    linked["graph"].amend(linked["contradiction"], status="confirmed")
    assert A.inbox([linked["project"]], None, NOW)["items"] == []


def test_a_contradicted_claim_is_a_condition_until_its_status_changes(linked):
    linked["graph"].amend(linked["right"], status="contradicted")
    payload = A.inbox([linked["project"]], None, NOW)
    labels = [m["label"] for item in payload["items"] for m in item["members"]]
    assert any(label.startswith("Contradicted claim: X does not raise Y") for label in labels)
    linked["graph"].amend(linked["right"], status="superseded")
    linked["graph"].amend(linked["contradiction"], status="dismissed")
    assert A.inbox([linked["project"]], None, NOW)["items"] == []


def test_occurrence_ids_are_stable_across_reloads(linked):
    first = A.inbox([linked["project"]], None, NOW)
    second = A.inbox([linked["project"]], None, NOW + 60_000)
    ids = lambda payload: [m["occurrence"] for item in payload["items"] for m in item["members"]]  # noqa: E731
    assert ids(first) == ids(second) and ids(first)


def test_a_recurrence_after_a_clear_is_a_new_occurrence(linked):
    linked["graph"].amend(linked["right"], status="contradicted")
    first = [m["occurrence"] for item in A.inbox([linked["project"]], None, NOW)["items"]
             for m in item["members"]]
    linked["graph"].amend(linked["right"], status="superseded")
    linked["graph"].amend(linked["right"], status="contradicted")
    second = [m["occurrence"] for item in A.inbox([linked["project"]], None, NOW)["items"]
              for m in item["members"]]
    claim_first = {m for m in first if ":claim-" in m}
    claim_second = {m for m in second if ":claim-" in m}
    assert len(claim_first) == len(claim_second) == 1
    assert claim_first.isdisjoint(claim_second)
    # The open candidate contradiction did not change, so it keeps its occurrence.
    assert {m for m in first if ":contradiction-" in m} == {m for m in second if ":contradiction-" in m}


def test_standalone_investigations_are_not_in_the_inbox(tmp_path):
    project, store = _project(tmp_path, "proj")
    _goal(store, "proj")
    _investigation(project.root, "inv-standalone")
    assert A.inbox([project], None, NOW)["items"] == []


def test_each_goal_that_links_an_investigation_gets_its_own_item(tmp_path):
    project, store = _project(tmp_path, "proj")
    _goal(store, "proj")
    _, left, right, _ = _investigation(project.root)
    _link(store, project.root, "inv-x")
    store.submit_intent("Other", intent_id="other", idempotency_key="s-o")
    store.link_project("other", "proj", primary=True, idempotency_key="l-o")
    _link(store, project.root, "inv-x", intent_id="other")
    assert {item["intent_id"] for item in A.inbox([project], None, NOW)["items"]} == {"goal", "other"}


def test_visibility_follows_the_projects_passed_in(tmp_path):
    proj, proj_store = _project(tmp_path, "proj")
    other, other_store = _project(tmp_path, "other")
    _goal(proj_store, "proj")
    _goal(other_store, "other")
    _investigation(proj.root)
    _link(proj_store, proj.root, "inv-x")
    assert len(A.inbox([proj], None, NOW)["items"]) == 1
    # A principal without a role on "proj" is given only "other": nothing leaks.
    assert A.inbox([other], None, NOW)["items"] == []


def test_an_investigation_from_another_repository_cannot_be_linked(tmp_path):
    proj, proj_store = _project(tmp_path, "proj")
    other, other_store = _project(tmp_path, "other")
    _goal(other_store, "other")
    _investigation(proj.root)
    revision = other_store.materialize().intent("goal").revision_hash
    with pytest.raises(research_links.ResearchLinkError) as caught:
        research_links.set_link(
            other_store, research_index.location(other.root), project_id="other", intent_id="goal",
            investigation_id="inv-x", expected_revision_hash=revision,
            idempotency_key="cross-1", unlink=False, actor="tester")
    assert caught.value.code == "investigation_not_found"
    assert A.inbox([other], None, NOW)["items"] == []


def test_a_broken_investigation_is_not_a_condition_and_does_not_break_the_inbox(linked):
    path = linked["project"].root / ".ozagia" / "research" / "inv-x.json"
    path.write_text("{not json")
    payload = A.inbox([linked["project"]], None, NOW)
    assert payload["items"] == []
    assert payload["sources"][0]["state"] == "current"
    assert payload["sources"][0]["research_unreadable"] == [
        {"investigation_id": "inv-x", "intent_id": "goal", "reason": "invalid_graph"}]


def test_a_malformed_linked_graph_leaves_the_rest_of_the_inbox_working(linked):
    """Finding 3: `nodes` of integers must not raise out of the inbox."""
    path = linked["project"].root / ".ozagia" / "research" / "inv-x.json"
    data = json.loads(path.read_text())
    data["nodes"] = [1]
    path.write_text(json.dumps(data))
    payload = A.inbox([linked["project"]], None, NOW)
    assert payload["items"] == []
    assert payload["sources"][0]["state"] == "current"


def test_an_absolute_state_directory_does_not_put_the_owner_research_in_another_inbox(tmp_path, monkeypatch):
    """Finding 1, attention side. The console gives the owner the override and every other project its own outcomes folder."""
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(tmp_path / "ownerstate"))
    owner_root = tmp_path / "owner"
    other_root = tmp_path / "other"
    owner_root.mkdir()
    other_root.mkdir()
    owner = ProjectRegistration("owner", "Owner", owner_root)
    other = ProjectRegistration("other", "Other", other_root, state_dir=other_root / ".ozagia" / "outcomes")
    owner_store = OutcomeStore(owner_root, actor="tester")
    _goal(owner_store, "owner")
    _investigation(owner_root)
    owner_location = research_index.location(owner_root, owner_root=owner_root)
    research_links.set_link(owner_store, owner_location, project_id="owner", intent_id="goal",
                            investigation_id="inv-x",
                            expected_revision_hash=owner_store.materialize().intent("goal").revision_hash,
                            idempotency_key="owner-link", unlink=False, actor="tester")
    assert A.inbox([owner], None, NOW, owner_root=owner_root)["items"]
    other_store = OutcomeStore(other_root, state_dir=other.state_dir, actor="tester")
    _goal(other_store, "other")
    # A link written into the other journal names the owner's file. It must not resolve.
    other_store.append_event("goal", "investigation.linked",
                             {"investigation_id": "inv-x", "project_id": "other"}, actor="tester")
    payload = A.inbox([other], None, NOW, owner_root=owner_root)
    assert payload["items"] == []
    assert payload["sources"][0]["research_unreadable"] == [
        {"investigation_id": "inv-x", "intent_id": "goal", "reason": "not_found"}]


def test_snoozing_defers_the_condition_without_resolving_it(linked, tmp_path):
    log = A.AttentionLog(tmp_path / "state", "local-operator")
    occurrence = A.inbox([linked["project"]], None, NOW)["items"][0]["members"][0]["occurrence"]
    log.snooze([occurrence], NOW + 3_600_000, NOW)
    payload = A.inbox([linked["project"]], log, NOW)
    assert payload["items"] == []
    assert [item["kind"] for item in payload["snoozed"]] == ["contradiction"]
    assert A.inbox([linked["project"]], None, NOW + 7_200_000)["items"]


def test_research_conditions_never_notify(linked):
    (item,) = A.inbox([linked["project"]], None, NOW)["items"]
    assert item["urgent"] is False


def test_linked_goals_are_replayed_once_until_the_journal_changes(linked, monkeypatch):
    project, store = linked["project"], linked["store"]
    calls: list[str] = []
    real = research_links.replay_by_intent

    def counting(records, project_id):
        calls.append(project_id)
        return real(records, project_id)

    monkeypatch.setattr(research_links, "replay_by_intent", counting)
    A.derive([project])
    A.derive([project])
    A.derive([project])
    assert len(calls) == 1
    _goal(store, "proj", "other-goal")
    A.derive([project])
    assert len(calls) == 2


def test_a_link_written_after_a_cached_read_is_seen_on_the_next_poll(linked):
    project, store = linked["project"], linked["store"]
    A.derive([project])  # warm the replay cache
    _goal(store, "proj", "second")
    _link(store, project.root, "inv-x", intent_id="second")
    occurrences = [item.occurrence_id for item in A.derive([project])["occurrences"]]
    assert any(item.startswith("contradiction:second:inv-x:") for item in occurrences)
