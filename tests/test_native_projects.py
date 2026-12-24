from contextlib import ExitStack

import pytest

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import (
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.project_registry import add_project
from ozagia.native_projects import (
    demo_controller,
    demo_view,
    local_controller,
    planning_view,
    project_view,
)
from ozagia.project_work_owner import approve_project_work_change, preview_project_work_change


@pytest.fixture
def store(tmp_path):
    project = tmp_path / "repository"
    project.mkdir()
    add_project(tmp_path, "p", "Plan", project)
    journal = OutcomeStore(project)
    journal.submit_intent("private goal text", intent_id="goal")
    journal.link_project("goal", "p", link_id="local")
    journal.add_work(
        "goal", "Prepare\x1b[31m", work_id="prepare", project_ref="p", project_link_id="local"
    )
    return journal


def test_disposable_demo():
    result = demo_view()
    rows = {row["id"]: row for row in result["rows"]}
    assert set(rows) == {"release", "review"}
    assert "waiting for: review" in rows["release"]["detail"]
    for field in (
        "assignee: oidc:reviewer",
        "priority: high",
        "blocker: Awaiting",
        "evidence references: 1 (unverified)",
    ):
        assert field in rows["review"]["detail"]


def test_interactive_demo():
    with ExitStack() as stack:
        c = demo_controller(stack)
        root = c._root
        store = OutcomeStore(root / "project")
        assert c.view()["layout"] == "board"
        before = store.journal.read_bytes()
        c.open("release")
        assert "Unfinished dependencies" in str(c.open("done"))
        c.back()
        assert "review" in c.open("dependency:review")["title"]
        assert "Recorded blocker" in str(c.open("done"))
        c.back()
        assert "checklist-1" not in str(c.open("history"))
        c.back()
        c.open("priority:low")
        c.open("cancel")
        assert c.back()["focus"] == "review"
        assert store.journal.read_bytes() == before
        c.open("release")
        for action in ("assign:reviewer", "priority:urgent", "block", "evidence"):
            cursor = store.materialize().cursor
            preview = c.open(action)
            assert [r["id"] for r in preview["rows"]] == ["cancel", "approve"]
            assert store.materialize().cursor == cursor
            c.open("approve")
            assert store.materialize().cursor == cursor + 1
        history = c.open("history")["rows"]
        assert len(history) == 4 and "evidence_attached" in history[0]["label"]
        c.back()
        assert "unverified" in str(c.open("done"))
        c.back()
        c.back()
        c.open("/group")
        board = c.open("priority")
        release = next(r for r in board["rows"] if r["id"] == "release")
        assert release["group"] == "urgent" and board["focus"] == "release"
        assert "oidc:reviewer" in release["detail"] and "editorial" in release["detail"]
        c.open("release")
        c.open("followup")
        created = c.open("create")["focus"]
        assert "dependency:release" in str(c.open(created))
        assert not store.materialize().attempts
        c.back()
        assert c.back() is None
    assert not root.exists()


def test_demo_stale_proposal():
    with ExitStack() as stack:
        c = demo_controller(stack)
        c.open("review")
        c.open("priority:urgent")
        store = OutcomeStore(c._root / "project")
        store.submit_intent("Concurrent change", intent_id="other")
        before = store.journal.read_bytes()
        with pytest.raises(OutcomeStaleError):
            c.open("approve")
        assert store.journal.read_bytes() == before
        assert "priority: high" in str(c.view())


def test_local_controller_read_only(tmp_path, store):
    store.add_work(
        "goal",
        "Release",
        work_id="release",
        project_ref="p",
        project_link_id="local",
        depends_on=["prepare"],
    )
    before = store.journal.read_bytes()
    c = local_controller(tmp_path, "p", query="Rele", blocked=True)
    c.open("/group")
    assert [r["id"] for r in c.open("blocked")["rows"]] == ["release", "/group"]
    assert [r["id"] for r in c.open("release")["rows"]] == ["history", "done"]
    for action in (
        "assign:editor",
        "priority:low",
        "block",
        "evidence",
        "approve",
        "followup",
        "create",
    ):
        with pytest.raises(ValueError):
            c.open(action)
    assert "No human changes" in str(c.open("history"))
    c.back()
    assert "Done unavailable" in str(c.open("done"))
    assert store.journal.read_bytes() == before


def test_only_current_scoped_work_and_dependencies(tmp_path, store):
    store.link_project("goal", "other", link_id="foreign")
    store.add_work(
        "goal", "Secret", work_id="secret", project_ref="other", project_link_id="foreign"
    )
    store.add_work(
        "goal",
        "Release",
        work_id="release",
        project_ref="p",
        project_link_id="local",
        depends_on=["prepare", "secret"],
    )
    revision = store.materialize().intent("goal").revision_hash
    for work_id in ("secret", "release"):
        store.append_event(
            "goal", "project_work.blocker_recorded",
            {"work_id": work_id, "revision_hash": revision, "reason": f"{work_id} review"},
            actor="editor", expected_revision_hash=revision,
        )
    before = store.journal.read_bytes()
    controller = local_controller(tmp_path, "p")
    assert "secret" not in str(controller.open("release"))
    history = controller.open("history")["rows"]
    assert len(history) == 1 and "release review" in history[0]["detail"]
    snapshot = project_view(tmp_path, "p")
    assert [row["id"] for row in snapshot["rows"]] == ["prepare", "release"]
    for text in ("secret", str(tmp_path), "private", "\x1b"):
        assert text not in str(snapshot).lower()
    assert "\x1b" not in snapshot["rows"][0]["label"]
    blocked = planning_view(tmp_path, "p", group_by="blocked", blocked=True, query="release")
    assert [row["id"] for row in blocked["rows"]] == ["release"]
    assert "waiting for: prepare" in blocked["rows"][0]["detail"]
    assert "waiting for: unavailable" in blocked["rows"][0]["detail"]
    with pytest.raises(ValueError, match="registered"):
        project_view(tmp_path, "other")
    assert store.journal.read_bytes() == before
    store.revise_intent("goal", "New", reason="scope", expected_revision=1)
    assert project_view(tmp_path, "p")["rows"] == []


def test_competing_reviews_and_revoked_contributor(tmp_path, store):
    principal = ("https://example.invalid", "editor")
    access.grant(tmp_path, *principal, "p", "contributor", actor="local-operator")

    def preview(priority):
        return preview_project_work_change(
            tmp_path,
            project_id="p",
            principal=principal,
            intent_id="goal",
            work_id="prepare",
            operation="set_priority",
            value=priority,
        )

    def commit(change):
        return approve_project_work_change(
            tmp_path,
            project_id="p",
            principal=principal,
            preview=change,
            approval_token=change["approval_token"],
            idempotency_key=change["value"],
        )

    first, second = preview("urgent"), preview("low")
    commit(first)
    before = store.journal.read_bytes()
    with pytest.raises(OutcomeStaleError):
        commit(second)
    third = preview("normal")
    access.revoke(tmp_path, *principal, "p", actor="local-operator")
    with pytest.raises(PermissionError):
        commit(third)
    assert store.journal.read_bytes() == before
    row = planning_view(tmp_path, "p", group_by="priority")["rows"][0]
    assert row["id"] == "prepare" and row["label"].startswith("[urgent]")


def test_no_self_cycle_forward_edge_or_queued_to_done(store):
    before = store.journal.read_bytes()
    for dependency in ("loop", "future"):
        with pytest.raises(OutcomeValidationError):
            store.add_work(
                "goal",
                "Loop",
                work_id="loop",
                project_ref="p",
                project_link_id="local",
                depends_on=[dependency],
            )
    with pytest.raises(OutcomeTransitionError):
        store.transition_work("goal", "prepare", "completed", expected_state="queued")
    assert store.journal.read_bytes() == before
