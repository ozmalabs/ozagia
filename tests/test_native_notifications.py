import pytest

from ozagia import native_projects_comments as comments
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project, archive_project, update_project
from ozagia.native_notifications import controller


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    state = tmp_path / "external"
    add_project(tmp_path, "launch", "Private name", repo, state_dir=state)
    store = OutcomeStore(repo, state_dir=state)
    store.submit_intent("Private goal", intent_id="goal")
    store.link_project("goal", "launch", link_id="link")
    store.add_work(
        "goal", "Private title", work_id="task", project_ref="launch", project_link_id="link"
    )
    return store


def change(store, kind="blocker_recorded", work_id="task", **fields):
    work = store.read_snapshot().work[work_id]
    data = {
        "work_id": work_id,
        "revision_hash": work.revision_hash,
        **(fields or {"reason": "Private reason"}),
    }
    store.append_event("goal", "project_work." + kind, data, actor="Private actor")


def notices(view):
    return [row for row in view["rows"] if row["id"].startswith("notice:")]


def test_unhashable_work_reference_does_not_hide_valid_notices(tmp_path, project):
    from ozagia.native_projects import local_controller
    work = project.read_snapshot().work['task']
    project.append_event('goal', 'project_work.estimate_set', {
        'work_id': ['task'], 'revision_hash': work.revision_hash, 'estimate': 5})
    change(project)
    assert len(notices(controller(tmp_path, 'launch').view())) == 1
    board = local_controller(tmp_path, 'launch', group_by='iteration')
    assert board.view()['rows'][0]['id'] == 'task'


def test_open_card_and_return_to_notice(tmp_path, project):
    from ozagia.native_projects import local_controller
    from ozagia.native_workspace import ProjectWorkspace
    change(project)
    before = project.journal.read_bytes()
    workspace = ProjectWorkspace(local_controller(tmp_path, 'launch'))
    notice, = notices(workspace.open('/notifications'))
    detail = workspace.open(notice['id'])
    assert 'Private' not in str(detail)
    assert 'Private title' in workspace.open('open-notified-task')['title']
    assert workspace.back()['focus'] == 'open-notified-task'
    assert workspace.back()['title'].startswith('Notifications')
    assert workspace.back()['focus'] == '/notifications'
    assert project.journal.read_bytes() == before


def test_navigation_and_read_are_session_only(tmp_path, project):
    inbox = controller(tmp_path, "launch")
    assert not notices(inbox.view())
    change(project, "person_assigned", person_ref="Private identity")
    change(project)
    work = project.read_snapshot().work["task"]
    project.append_event("goal", comments.KIND, comments._data(work, "Private text"))
    project.record_gate("goal", "private-gate", target="Private-target")
    project.record_decision("goal", "private-gate", "rejected", target="Private-target")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    view = inbox.open("refresh")
    rows = notices(view)
    assert [r["label"] for r in rows] == [
        "Unread · Gate decision recorded",
        "Unread · Gate created",
        "Unread · Comment added",
        "Unread · Blocker recorded",
        "Unread · Assignment changed",
    ]
    assert "private" not in str(view).lower()
    for row in rows:
        detail = inbox.open(row["id"])
        assert "private" not in str(detail).lower()
        assert inbox.back() == view
    inbox.open("filter")
    detail = inbox.open(rows[2]["id"])
    read = detail["rows"][0]["id"]
    assert inbox.open("back") == inbox.open(read)
    inbox.open(rows[2]["id"])
    assert notices(inbox.open(read)) == rows[:2] + rows[3:]
    assert notices(inbox.open("filter"))[2]["label"] == "Read · Comment added"
    assert inbox.back() is None
    assert controller(tmp_path, "launch").view() == view
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}


def test_scope_and_stale_selection(tmp_path, project):
    project.link_project("goal", "other", link_id="other-link")
    project.add_work(
        "goal", "Other", work_id="foreign", project_ref="other", project_link_id="other-link"
    )
    change(project, work_id="foreign")
    project.record_gate("goal", "foreign-gate")
    project.unlink_project("goal", "other-link")
    work = project.read_snapshot().work["task"]
    data = dict(comments._data(work, "Private"), project_id="other")
    project.append_event("goal", comments.KIND, data)
    change(project, reason="Private", project_link_id="other-link")
    change(project, "unknown")
    change(project)
    inbox = controller(tmp_path, "launch")
    (row,) = notices(inbox.view())
    detail = inbox.open(row["id"])
    project.revise_intent("goal", "A new goal")
    assert not notices(inbox.open(detail["rows"][0]["id"]))
    assert inbox.back() is None


def test_rejects_torn_rollback_and_replacement(tmp_path, project):
    journal = project.journal
    base = journal.read_bytes()
    change(project)
    good = journal.read_bytes()
    inbox = controller(tmp_path, "launch")
    (row,) = notices(inbox.view())
    read = inbox.open(row["id"])["rows"][0]["id"]
    for bad in (good + b"{", base, b"Private\n"):
        journal.write_bytes(bad)
        view = inbox.open(read)
        assert "unavailable" in view["title"] and "Private" not in str(view)
        assert journal.read_bytes() == bad
    journal.write_bytes(base)
    change(project, "priority_set", priority="high")
    assert "unavailable" in inbox.open("refresh")["title"]
    journal.write_bytes(good)
    assert notices(inbox.open("refresh")) == [row]


def test_relink_does_not_recover_old_notices(tmp_path, project):
    change(project)
    project.record_gate("goal", "old")
    inbox = controller(tmp_path, "launch")
    assert len(notices(inbox.view())) == 2
    project.unlink_project("goal", "link")
    assert not notices(inbox.view())
    project.link_project("goal", "launch", link_id="new")
    assert not notices(inbox.open("refresh"))


def test_registration_and_empty_store(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(ValueError):
        controller(tmp_path, "launch")
    add_project(tmp_path, "launch", "Launch", repo)
    inbox = controller(tmp_path, "launch")
    assert not notices(inbox.view())
    assert not list(repo.iterdir())
    update_project(tmp_path, "launch", name="Replacement")
    assert "unavailable" in inbox.view()["title"]
    fresh = controller(tmp_path, "launch")
    archive_project(tmp_path, "launch")
    assert "unavailable" in fresh.view()["title"]


def test_bounded_window(tmp_path, project):
    for i in range(51):
        change(project, reason=f"Private {i}")
    inbox = controller(tmp_path, "launch")
    view = inbox.view()
    assert "50 unread in latest 50" in view["title"]
    assert len(notices(view)) == 50
    assert "Private" not in str(view)
    detail = inbox.open(notices(view)[-1]["id"])
    change(project)
    assert "expired" in inbox.open(detail["rows"][0]["id"])["title"]
    assert "50 unread" in inbox.view()["title"]
