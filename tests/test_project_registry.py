"""Persistent local project registry lifecycle and isolation tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ozagia.core.project_registry import (
    EXPORT_SCHEMA,
    ProjectRegistryError,
    active_registrations,
    add_project,
    archive_project,
    export_projects,
    import_projects,
    list_projects,
    read_registry,
    registry_path,
    restore_project,
    update_project,
)


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def _workflow_journal(root: Path) -> Path:
    return root / ".ozagia" / "outcomes" / "journal.jsonl"


def test_registry_lifecycle_history_export_import_and_workflow_isolation(
        tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    repo = _repo(tmp_path / "repo")
    external_state = tmp_path / "external-outcomes"

    added = add_project(owner, "lib-a", "Library A", repo,
                        state_dir=external_state)
    assert added["state"] == "active"
    assert list_projects(owner) == [added]
    assert active_registrations(owner)[0].state_dir == external_state

    updated = update_project(owner, "lib-a", name="Library Alpha")
    assert updated["name"] == "Library Alpha"
    assert updated["root"] == str(repo.resolve())
    assert updated["state_dir"] == str(external_state.resolve())

    archived = archive_project(owner, "lib-a")
    assert archived["state"] == "archived"
    assert list_projects(owner) == []
    assert list_projects(owner, include_archived=True) == [archived]
    assert active_registrations(owner) == ()

    restored = restore_project(owner, "lib-a")
    assert restored["state"] == "active"
    assert restored["project_id"] == "lib-a"
    assert restored["created_at"] == added["created_at"]

    registry = read_registry(owner)
    assert registry["revision"] == 4
    assert [row["operation"] for row in registry["history"]] == [
        "created", "updated", "archived", "restored"]
    assert registry["history"][0]["before"] is None
    assert registry["history"][-1]["after"] == restored

    bundle = export_projects(owner)
    assert bundle["schema"] == EXPORT_SCHEMA
    assert bundle["projects"] == [restored]
    assert all("history" not in row for row in bundle["projects"])

    second_owner = tmp_path / "second-owner"
    preview = import_projects(second_owner, bundle)
    assert preview["applied"] is False
    assert preview["registry_revision"] == 0
    assert not registry_path(second_owner).exists()
    applied = import_projects(second_owner, bundle, apply=True)
    assert applied["applied"] is True
    assert applied["project_ids"] == ["lib-a"]
    assert list_projects(second_owner) == [restored]
    assert read_registry(second_owner)["history"][0]["operation"] == "imported"

    # Registry metadata can be persisted without creating or changing any
    # canonical per-project workflow journal.
    assert not _workflow_journal(repo).exists()
    assert not (external_state / "journal.jsonl").exists()
    assert not _workflow_journal(owner).exists()
    assert not _workflow_journal(second_owner).exists()


def test_duplicate_import_and_invalid_mutations_leave_registry_unchanged(
        tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    repo = _repo(tmp_path / "repo")
    add_project(owner, "existing", "Existing", repo)
    before = registry_path(owner).read_bytes()

    with pytest.raises(ProjectRegistryError, match="already exists"):
        add_project(owner, "existing", "Duplicate", repo)
    with pytest.raises(ProjectRegistryError, match="project ID"):
        add_project(owner, "../bad", "Bad", repo)
    with pytest.raises(ProjectRegistryError, match="unknown project"):
        update_project(owner, "missing", name="Nope")
    with pytest.raises(ProjectRegistryError, match="unknown project"):
        archive_project(owner, "missing")
    with pytest.raises(ProjectRegistryError, match="unknown project"):
        restore_project(owner, "missing")

    duplicate_bundle = export_projects(owner)
    duplicate_bundle["projects"].append(copy.deepcopy(duplicate_bundle["projects"][0]))
    with pytest.raises(ProjectRegistryError, match="duplicate project ID"):
        import_projects(tmp_path / "another-owner", duplicate_bundle, apply=True)
    assert registry_path(owner).read_bytes() == before
    assert not _workflow_journal(repo).exists()


def test_repository_change_requires_explicit_implicit_state_path_choice(
        tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    original = _repo(tmp_path / "original")
    replacement = _repo(tmp_path / "replacement")
    added = add_project(owner, "lib-a", "Library A", original)
    before = registry_path(owner).read_bytes()

    with pytest.raises(ProjectRegistryError, match="implicit outcomes directory"):
        update_project(owner, "lib-a", repository=replacement)
    assert registry_path(owner).read_bytes() == before
    assert list_projects(owner)[0] == added

    # The operator may preserve the current journal path explicitly while
    # changing repositories.
    preserved = update_project(
        owner, "lib-a", repository=replacement,
        state_dir=original / ".ozagia" / "outcomes")
    assert preserved["root"] == str(replacement.resolve())
    assert preserved["state_dir"] == str((original / ".ozagia" / "outcomes").resolve())

    # Or explicitly select the replacement repository's default journal.
    defaulted = update_project(
        owner, "lib-a", repository=original, use_default_state_dir=True)
    assert defaulted["root"] == str(original.resolve())
    assert defaulted["state_dir"] is None


@pytest.mark.parametrize("tamper", [
    lambda row: row.update(created_at=True),
    lambda row: row.update(state="deleted"),
    lambda row: row.update(unrecognized="hidden metadata"),
])
def test_tampered_persisted_registry_is_rejected_without_rewrite(
        tmp_path: Path, tamper) -> None:
    owner = tmp_path / "owner"
    repo = _repo(tmp_path / "repo")
    add_project(owner, "lib-a", "Library A", repo)
    path = registry_path(owner)
    data = json.loads(path.read_text(encoding="utf-8"))
    tamper(data["projects"][0])
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()

    with pytest.raises(ProjectRegistryError, match="malformed project"):
        read_registry(owner)
    with pytest.raises(ProjectRegistryError, match="malformed project"):
        add_project(owner, "lib-b", "Library B", repo)
    assert path.read_bytes() == before
    assert not _workflow_journal(repo).exists()


def test_tampered_history_and_invalid_import_payloads_fail_closed(
        tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    repo = _repo(tmp_path / "repo")
    add_project(owner, "lib-a", "Library A", repo)
    path = registry_path(owner)
    original = path.read_bytes()
    tampered = json.loads(original)
    tampered["history"][0]["revision"] = 9
    path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ProjectRegistryError, match="history"):
        read_registry(owner)
    path.write_bytes(original)

    good = export_projects(owner)
    invalid_bundles = []
    extra_top = copy.deepcopy(good)
    extra_top["workflow_events"] = []
    invalid_bundles.append(extra_top)
    extra_project = copy.deepcopy(good)
    extra_project["projects"][0]["workflow"] = {"state": "completed"}
    invalid_bundles.append(extra_project)
    boolean_time = copy.deepcopy(good)
    boolean_time["projects"][0]["created_at"] = True
    invalid_bundles.append(boolean_time)
    relative_root = copy.deepcopy(good)
    relative_root["projects"][0]["root"] = "relative/repository"
    invalid_bundles.append(relative_root)

    target = tmp_path / "target"
    for bundle in invalid_bundles:
        with pytest.raises(ProjectRegistryError):
            import_projects(target, bundle, apply=True)
    assert not registry_path(target).exists()
    assert not _workflow_journal(repo).exists()


def test_non_json_registry_is_not_overwritten_by_mutation(tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    repo = _repo(tmp_path / "repo")
    path = registry_path(owner)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"{broken")
    before = path.read_bytes()

    with pytest.raises(ProjectRegistryError, match="cannot read"):
        add_project(owner, "lib-a", "Library A", repo)
    assert path.read_bytes() == before
    assert not _workflow_journal(repo).exists()


def _wave_row(project_id: str, *, priority: str = "normal",
              dependencies_ready: bool = True) -> dict:
    return {
        "project_id": project_id,
        "intent_id": f"intent-{project_id}",
        "work_id": f"work-{project_id}",
        "kind": "task",
        "state": "queued",
        "blocked": False,
        "dependencies_ready": dependencies_ready,
        "priority": priority,
    }


def test_preview_project_wave_checks_all_heads_before_and_after():
    from ozagia.core.project_registry import preview_project_wave

    rows = [_wave_row('gamma', priority='urgent'), _wave_row('alpha'),
            _wave_row('beta', priority='high')]
    heads = {'gamma': 'c' * 40, 'alpha': 'a' * 40, 'beta': 'b' * 40}
    dependencies = {'alpha': (), 'beta': (), 'gamma': ('alpha',)}
    calls = []

    def observe(project):
        calls.append(project)
        return heads[project]

    options = dict(heads=heads, dependencies=dependencies, verified={}, slots=1)
    result = preview_project_wave(rows, observe=observe, **options)
    assert result == dict(items=[rows[2]], heads=heads, authority='none')
    assert result['heads'] is not heads and result['items'][0] is not rows[2]
    assert calls == ['alpha', 'beta', 'gamma'] * 2
    options['verified'] = {'alpha': heads['alpha']}
    assert preview_project_wave(rows, observe=observe, **options)['items'] == [rows[0]]
    calls.clear()

    def moved(project):
        value = observe(project)
        return 'd' * 40 if len(calls) == 6 else value

    with pytest.raises(ValueError, match='Unconfirmed'):
        preview_project_wave(rows, observe=moved, **options)

    def changed(project):
        rows[0]['priority'] = 'low'
        return heads[project]

    with pytest.raises(ValueError, match='changed'):
        preview_project_wave(rows, observe=changed, **options)
    dependencies['alpha'] = ('gamma',)
    with pytest.raises(ValueError):
        preview_project_wave(rows, observe=lambda _: pytest.fail('invalid graph'), **options)
