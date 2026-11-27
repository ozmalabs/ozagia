"""Offline schema checks for the read-only Dev Manager pilot contract."""

from __future__ import annotations

import copy

import pytest

from ozagia.integrations.outcomes.dev_manager import (
    CONTRACT_SCHEMA,
    BindingError,
    validate_binding,
)

REVISION = "1" * 64  # offline Ozagia intent revision; not a live host grant
REPOSITORY_REVISION = "4143f1bbc9f6bd65a9eaa41089e377d7b97dbca1"
ATTEMPT_ID = "a2c6e9af-a722-4de2-b818-2d5678b0f011"


@pytest.fixture
def binding() -> dict[str, object]:
    return {
        "schema": CONTRACT_SCHEMA,
        "intent": {"intent_id": "intent-pilot-task-262", "revision_hash": REVISION},
        "work_item": {
            "work_id": "2367", "task_id": "262",
            "intent_id": "intent-pilot-task-262",
            "revision_hash": REVISION, "attempt_id": ATTEMPT_ID,
        },
        "project": {"project_id": "sandbox", "registered": True},
        "workspace": {
            "workspace_id": "508b84cca44a4d03a9574ac0840764a6", "repository_id": "sandbox",
            "component_id": "app", "project_id": "sandbox", "registered": True,
            "repository_revision": REPOSITORY_REVISION,
        },
        "authority": {
            "principal": "operator-1", "decision_id": "aperture-1",
            "intent_id": "intent-pilot-task-262",
            "operation": "outcomes.read", "visible": True,
            "authorized": True, "revoked": False,
            "intent_revision_hash": REVISION, "project_id": "sandbox",
            "workspace_id": "508b84cca44a4d03a9574ac0840764a6",
        },
    }


def _validate(binding: dict[str, object]) -> dict[str, object]:
    return validate_binding(
        binding, current_revision_hash=REVISION,
        current_repository_revision=REPOSITORY_REVISION,
        expected_attempt_id=ATTEMPT_ID, expected_task_id="262",
        expected_component_id="app")


def test_accepts_one_registered_read_only_mapping(binding) -> None:
    result = _validate(binding)
    assert result["intent_id"] == "intent-pilot-task-262"
    assert result["work_id"] == "2367"
    assert result["task_id"] == "262"
    assert result["attempt_id"] == ATTEMPT_ID
    assert result["project_id"] == "sandbox"
    assert result["repository_id"] == "sandbox"
    assert result["workspace_id"] == "508b84cca44a4d03a9574ac0840764a6"
    assert result["component_id"] == "app"
    assert result["repository_revision"] == REPOSITORY_REVISION
    assert result["authority_decision_id"] == "aperture-1"


@pytest.mark.parametrize(("path", "value", "message"), [
    (("project", "registered"), False, "project is not registered"),
    (("workspace", "registered"), False, "workspace is not registered"),
    (("intent", "revision_hash"), "c" * 64, "intent revision is stale"),
    (("authority", "authorized"), False, "not authorized"),
    (("authority", "revoked"), True, "revoked"),
])
def test_fails_closed_for_unregistered_stale_or_unauthorized(
        binding, path, value, message) -> None:
    changed = copy.deepcopy(binding)
    changed[path[0]][path[1]] = value
    with pytest.raises(BindingError, match=message):
        _validate(changed)


def test_rejects_missing_project_workspace_and_authority(binding) -> None:
    for field in ("project", "workspace", "authority"):
        changed = copy.deepcopy(binding)
        del changed[field]
        with pytest.raises(BindingError):
            _validate(changed)


def test_rejects_missing_or_changed_attempt_identity(binding) -> None:
    changed = copy.deepcopy(binding)
    del changed["work_item"]["attempt_id"]
    with pytest.raises(BindingError, match="attempt_id is required"):
        _validate(changed)

    changed = copy.deepcopy(binding)
    changed["work_item"]["attempt_id"] = "different-attempt"
    with pytest.raises(BindingError, match="does not match the selected attempt"):
        _validate(changed)


@pytest.mark.parametrize(("section", "field", "value", "message"), [
    ("work_item", "task_id", None, "task_id is required"),
    ("work_item", "task_id", "263", "does not match the selected task"),
    ("workspace", "component_id", None, "component_id is required"),
    ("workspace", "component_id", "other", "does not match the selected component"),
    ("authority", "intent_id", "different-intent", "different intent"),
])
def test_rejects_missing_or_mismatched_identity_bindings(
        binding, section, field, value, message) -> None:
    changed = copy.deepcopy(binding)
    if value is None:
        del changed[section][field]
    else:
        changed[section][field] = value
    with pytest.raises(BindingError, match=message):
        _validate(changed)


def test_rejects_stale_repository_and_cross_project_workspace(binding) -> None:
    changed = copy.deepcopy(binding)
    changed["workspace"]["repository_revision"] = "d" * 40
    with pytest.raises(BindingError, match="repository revision is stale"):
        _validate(changed)

    changed = copy.deepcopy(binding)
    changed["workspace"]["project_id"] = "other-project"
    with pytest.raises(BindingError, match="not mapped"):
        _validate(changed)
