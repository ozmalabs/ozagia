"""U5 offline workflow coverage and explicit refusal boundaries."""
from __future__ import annotations

from pathlib import Path

import pytest

from ozagia.core.intent_policy import EffectivePolicy, EffectiveValue, Provenance
from ozagia.core.intent_routing import CatalogSnapshot, Deployment
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.intent_workflows import project_history, project_workflow, refuse_effect


def _project(tmp_path: Path) -> tuple[Path, ProjectRegistration]:
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    created = store.submit_intent("Prepare release", intent_id="intent-u5")
    linked = store.link_project(created["intent_id"], "local")
    intent = store.materialize().intent(created["intent_id"])
    store.add_work(intent.intent_id, "Review release checklist",
                   revision_hash=intent.revision_hash, project_ref="local",
                   project_link_id=linked["link_id"], kind="task")
    return root, ProjectRegistration("local", "Local", root)


def test_project_status_and_history_are_shared_and_read_only(tmp_path: Path) -> None:
    root, registration = _project(tmp_path)
    before = OutcomeStore(root).journal.read_bytes()
    view = project_workflow(workflow="project_status", projects=[registration],
                            project_id="local")
    history = project_history(str(root), intent_id="intent-u5")
    assert view["read_only"] and view["backlog"]["item_count"] == 1
    item = view["backlog"]["projects"][0]["groups"]["queued"][0]
    assert item["intent_id"] == "intent-u5" and item["kind"] == "task"
    assert item["assignee"] is None and item["priority"] is None
    assert history["events"] == []
    assert OutcomeStore(root).journal.read_bytes() == before


def test_question_route_reuses_evidence_or_selects_verified_local_candidate() -> None:
    policy = EffectivePolicy((EffectiveValue(
        "locality", "host_only", "mandatory", (Provenance("explicit", "test"),)),
    ), (), False)
    catalog = CatalogSnapshot("frozen-7", (
        Deployment("local-answer", True, True, ("answer",), 20),
        Deployment("remote-answer", False, True, ("answer",), 1),
    ))
    reused = project_workflow(workflow="question_route", projects=[], policy=policy,
                              catalog=catalog,
                              evidence={"fresh": True, "sufficient": True})
    candidate = project_workflow(workflow="question_route", projects=[], policy=policy,
                                 catalog=catalog)
    assert reused["route"]["route"] == "reuse_evidence"
    assert reused["route"]["model_calls"] == 0
    assert candidate["route"]["deployment"] == "local-answer"
    assert candidate["route"]["model_calls"] == 1
    assert candidate["read_only"]


@pytest.mark.parametrize("operation", ["complete", "approve", "dispatch", "cancel", "withdraw"])
def test_effectful_workflows_are_refused_without_effect(operation: str) -> None:
    result = refuse_effect(operation)
    assert result["refused"] and result["effect_count"] == 0


def test_change_operations_are_not_authorized_by_projection() -> None:
    result = refuse_effect("assign_person")
    assert result["refused"] and "authorization" in result["reason"]


def test_unknown_workflow_fails_closed() -> None:
    with pytest.raises(ValueError, match="unsupported workflow"):
        project_workflow(workflow="live_run", projects=[])
