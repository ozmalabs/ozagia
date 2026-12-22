from pathlib import Path

import pytest

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.project_work_owner import (
    approve_project_work_change, preview_project_work_change,
)


def test_owner_preview_exact_approval_and_access(tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    root = tmp_path / "project"
    owner.mkdir()
    root.mkdir()
    add_project(owner, "p", "P", root)
    access.grant(owner, "https://issuer.test", "alice", "p", "contributor",
                 actor="local-operator")
    store = OutcomeStore(root)
    intent = store.submit_intent("Plan", intent_id="intent")["intent_id"]
    store.link_project(intent, "p")
    current = store.materialize().intent(intent)
    link = next(row.payload["link_id"] for row in store.materialize().project_links.values())
    work = store.add_work(intent, "Task", revision_hash=current.revision_hash,
                          project_ref="p", project_link_id=link, kind="task")["work_id"]
    preview = preview_project_work_change(
        owner, project_id="p", principal=("https://issuer.test", "alice"),
        intent_id=intent, work_id=work, operation="set_priority", value="high")
    with pytest.raises(PermissionError):
        approve_project_work_change(owner, project_id="p",
                                    principal=("https://issuer.test", "alice"),
                                    preview=preview, approval_token="wrong",
                                    idempotency_key="wrong")
    result = approve_project_work_change(
        owner, project_id="p", principal=("https://issuer.test", "alice"),
        preview=preview, approval_token=preview["approval_token"],
        idempotency_key="approved")
    assert result["record"]["actor"] == "oidc:alice@https://issuer.test"
    with pytest.raises(PermissionError):
        preview_project_work_change(owner, project_id="p",
                                    principal=("https://issuer.test", "bob"),
                                    intent_id=intent, work_id=work,
                                    operation="set_priority", value="low")


def test_assignment_requires_assignee_membership_and_approval_rechecks_it(
        tmp_path: Path) -> None:
    owner, root, intent, work, revision = _registered_work(tmp_path)
    access.grant(owner, "https://issuer.test", "alice", "p", "contributor",
                 actor="local-operator")
    with pytest.raises(PermissionError):
        preview_project_work_change(
            owner, project_id="p", principal=("https://issuer.test", "alice"),
            intent_id=intent, work_id=work, operation="assign_person",
            value="Alice", assignee=("https://issuer.test", "bob"))
    access.grant(owner, "https://issuer.test", "bob", "p", "viewer",
                 actor="local-operator")
    with pytest.raises(ValueError, match="verified assignee"):
        preview_project_work_change(
            owner, project_id="p", principal=("https://issuer.test", "alice"),
            intent_id=intent, work_id=work, operation="assign_person",
            value="Alice", assignee=("https://issuer.test", "bob"))
    preview = preview_project_work_change(
        owner, project_id="p", principal=("https://issuer.test", "alice"),
        intent_id=intent, work_id=work, operation="assign_person",
        value="oidc:bob@https://issuer.test", assignee=("https://issuer.test", "bob"))
    access.revoke(owner, "https://issuer.test", "bob", "p",
                  actor="local-operator")
    with pytest.raises(PermissionError):
        approve_project_work_change(
            owner, project_id="p", principal=("https://issuer.test", "alice"),
            preview=preview, approval_token=preview["approval_token"],
            idempotency_key="revoked-assignee")


def test_journal_edit_after_preview_is_stale_even_at_same_revision(
        tmp_path: Path) -> None:
    owner, root, intent, work, _ = _registered_work(tmp_path)
    access.grant(owner, "https://issuer.test", "alice", "p", "contributor",
                 actor="local-operator")
    preview = preview_project_work_change(
        owner, project_id="p", principal=("https://issuer.test", "alice"),
        intent_id=intent, work_id=work, operation="set_priority", value="high")
    store = OutcomeStore(root)
    store.append_event(intent, "project_work.priority_set", {
        "work_id": work, "priority": "low", "revision_hash": preview["revision_hash"]},
        actor="other-human", expected_revision_hash=preview["revision_hash"],
        idempotency_key="intervening")
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeStaleError, match="cursor"):
        approve_project_work_change(
            owner, project_id="p", principal=("https://issuer.test", "alice"),
            preview=preview, approval_token=preview["approval_token"],
            idempotency_key="after-intervening")
    assert store.journal.read_bytes() == before


def _registered_work(tmp_path: Path):
    owner = tmp_path / "owner"
    root = tmp_path / "project"
    owner.mkdir()
    root.mkdir()
    add_project(owner, "p", "P", root)
    store = OutcomeStore(root)
    intent = store.submit_intent("Plan", intent_id="intent")["intent_id"]
    store.link_project(intent, "p")
    current = store.materialize().intent(intent)
    link = next(row.payload["link_id"]
                for row in store.materialize().project_links.values())
    work = store.add_work(intent, "Task", revision_hash=current.revision_hash,
                          project_ref="p", project_link_id=link,
                          kind="task")["work_id"]
    return owner, root, intent, work, current.revision_hash
