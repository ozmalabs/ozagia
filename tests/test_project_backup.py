from __future__ import annotations

import hashlib
import json
import shutil
import stat
from contextlib import contextmanager
from pathlib import Path

import pytest

from ozagia import cli
from ozagia.config import state_path
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeLockError
from ozagia.core.project_backup import (
    ProjectBackupError, _copy_file, _publish_no_replace, create_project_backup,
    verify_project_backup,
)
from ozagia.core import project_backup as backup_module
from ozagia.core.project_registry import add_project, read_registry, registry_path


def _registry(owner: Path, project: Path, project_id: str = "p",
              state_dir: Path | None = None) -> None:
    owner.mkdir(parents=True)
    project.mkdir(parents=True)
    add_project(owner, project_id, "Project", project, state_dir=state_dir)


def test_backup_hashes_registry_and_outcomes_without_mutating_sources(
        tmp_path: Path) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    store = OutcomeStore(project)
    store.submit_intent("Ship the feature", criteria=["Feature works"],
                        intent_id="intent-a")
    registry_before = state_path(owner, "projects", "registry.json").read_bytes()
    journal_before = (project / ".ozagia" / "outcomes" / "journal.jsonl").read_bytes()

    result = create_project_backup(owner, backup)
    verification = verify_project_backup(backup)
    manifest = json.loads((backup / "MANIFEST.json").read_text())
    assert (backup / "MANIFEST.json").stat().st_mode & 0o077 == 0
    indexed = {row["path"]: row for row in manifest["files"]}
    assert manifest["registry_revision"] == 1
    assert manifest["projects"][0]["journal"]["state"] == "present"
    assert "owner/projects/registry.json" in indexed
    assert "projects/p/outcomes/journal.jsonl" in indexed
    for relative, row in indexed.items():
        content = (backup / relative).read_bytes()
        assert hashlib.sha256(content).hexdigest() == row["sha256"]
        assert (backup / relative).stat().st_mode & 0o077 == 0
    assert result["backup_path"] == str(backup)
    assert verification["verified"] is True
    assert verification["files"] == len(indexed)
    assert state_path(owner, "projects", "registry.json").read_bytes() == registry_before
    assert (project / ".ozagia" / "outcomes" / "journal.jsonl").read_bytes() == journal_before


def test_backup_integrity_verifier_detects_tampering_and_unindexed_files(
        tmp_path: Path) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    OutcomeStore(project).submit_intent("Integrity sample", intent_id="integrity")
    create_project_backup(owner, backup)
    journal = backup / "projects/p/outcomes/journal.jsonl"
    journal.write_bytes(journal.read_bytes() + b"tampered")
    with pytest.raises(ProjectBackupError, match="integrity check"):
        verify_project_backup(backup)
    journal.unlink()
    (backup / "unindexed.txt").write_text("unexpected")
    with pytest.raises(ProjectBackupError, match="inventory"):
        verify_project_backup(backup)


@pytest.mark.parametrize("relative", [".", "MANIFEST.json", "owner"])
def test_backup_verifier_rejects_non_private_snapshot_permissions(
        tmp_path: Path, relative: str) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    create_project_backup(owner, backup)
    target = backup if relative == "." else backup / relative
    target.chmod(0o755 if relative != "MANIFEST.json" else 0o644)

    with pytest.raises(ProjectBackupError,
                       match="permissions are not owner-only"):
        verify_project_backup(backup)


@pytest.mark.parametrize("field,value", [
    ("project_id", "other-project"),
    ("state_dir", "/unexpected/outcomes"),
    ("journal", {"state": "present", "records": 2, "cursor": 2}),
])
def test_backup_verifier_binds_restore_metadata_to_snapshot_contents(
        tmp_path: Path, field: str, value: object) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    OutcomeStore(project).submit_intent("Metadata binding fixture",
                                        intent_id="metadata")
    create_project_backup(owner, backup)
    manifest_path = backup / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["projects"][0][field] = value
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ProjectBackupError,
                       match="project mapping|outcomes metadata"):
        verify_project_backup(backup)


def test_project_backup_cli_creates_and_verifies_snapshot(
        tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    assert cli.main(["project", "backup", "--root", str(owner),
                     "--output", str(backup), "--json"]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["backup_path"] == str(backup)
    assert cli.main(["project", "backup", "--root", str(owner),
                     "--verify", str(backup), "--json"]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["verified"] is True

    def fail_repo_discovery() -> Path:
        raise AssertionError("verify must not resolve an owner repository")

    monkeypatch.setattr("ozagia.config.repo_root", fail_repo_discovery)
    assert cli.main(["project", "backup", "--verify", str(backup),
                     "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verified"] is True


def test_generated_backup_restores_registry_and_project_journal(
        tmp_path: Path) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    store = OutcomeStore(project)
    store.submit_intent("Recover this project", criteria=["Journal survives"],
                        intent_id="intent-restore")
    expected_cursor = store.materialize().cursor
    review_root = state_path(owner, "dev_manager_cutover")
    review_artifact = review_root / "review" / "candidate-decisions.json"
    review_artifact.parent.mkdir(parents=True)
    review_bytes = b'{"disposition":"pending-owner-review"}\n'
    review_artifact.write_bytes(review_bytes)
    create_project_backup(owner, backup)
    assert verify_project_backup(backup)["verified"] is True

    shutil.rmtree(store.directory)
    shutil.rmtree(review_root)
    registry_path(owner).unlink()
    registry_path(owner).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup / "owner/projects/registry.json", registry_path(owner))
    shutil.copytree(backup / "owner/dev_manager_cutover", review_root)
    shutil.copytree(backup / "projects/p/outcomes", store.directory)

    assert read_registry(owner)["projects"][0]["project_id"] == "p"
    assert review_artifact.read_bytes() == review_bytes
    recovered = OutcomeStore(project).recover()
    assert recovered["state"] == "current"
    assert recovered["cursor"] == expected_cursor
    assert recovered["truncated_bytes"] == 0
    assert "intent-restore" in OutcomeStore(project).materialize().intents


def test_backup_records_absent_and_archived_project_state(tmp_path: Path) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    from ozagia.core.project_registry import archive_project
    archive_project(owner, "p")
    result = create_project_backup(owner, backup)
    row = result["projects"][0]
    assert row["state"] == "archived"
    assert row["outcomes_present"] is False
    assert row["journal"]["state"] == "absent"
    assert not (project / ".ozagia").exists()


def test_backup_refuses_destination_inside_registered_or_existing_path(
        tmp_path: Path) -> None:
    owner, project = tmp_path / "owner", tmp_path / "repo"
    _registry(owner, project)
    with pytest.raises(ProjectBackupError, match="outside every registered"):
        create_project_backup(owner, project / "backup")
    existing = tmp_path / "existing"
    existing.mkdir()
    with pytest.raises(ProjectBackupError, match="already exists"):
        create_project_backup(owner, existing)


def test_backup_requires_existing_destination_parent(
        tmp_path: Path) -> None:
    owner, project = tmp_path / "owner", tmp_path / "repo"
    _registry(owner, project)
    parent = tmp_path / "not-created"
    with pytest.raises(ProjectBackupError,
                       match="parent must already exist"):
        create_project_backup(owner, parent / "snapshot")
    assert not parent.exists()


def test_backup_rejects_destination_symlink_without_following_it(
        tmp_path: Path) -> None:
    owner, project = tmp_path / "owner", tmp_path / "repo"
    _registry(owner, project)
    target = tmp_path / "redirected-backup"
    destination = tmp_path / "snapshot"
    destination.symlink_to(target, target_is_directory=True)

    with pytest.raises(ProjectBackupError,
                       match="destination must not be a symbolic link"):
        create_project_backup(owner, destination)

    assert destination.is_symlink()
    assert not target.exists()


def test_backup_publication_does_not_replace_a_racing_destination(
        tmp_path: Path) -> None:
    stage, destination = tmp_path / "stage", tmp_path / "destination"
    stage.mkdir()
    (stage / "snapshot").write_text("new", encoding="utf-8")
    destination.mkdir()
    (destination / "operator-file").write_text("keep", encoding="utf-8")
    with pytest.raises(ProjectBackupError, match="already exists"):
        _publish_no_replace(stage, destination)
    assert (stage / "snapshot").read_text() == "new"
    assert (destination / "operator-file").read_text() == "keep"


def test_backup_syncs_staging_directory_before_publication(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    real_fsync = backup_module.os.fsync
    real_publish = backup_module._publish_no_replace
    synced_directories: set[tuple[int, int]] = set()

    def track_fsync(descriptor: int) -> None:
        info = backup_module.os.fstat(descriptor)
        if stat.S_ISDIR(info.st_mode):
            synced_directories.add((info.st_dev, info.st_ino))
        elif stat.S_ISREG(info.st_mode):
            assert stat.S_IMODE(info.st_mode) & 0o077 == 0
        real_fsync(descriptor)

    def require_stage_sync(stage: Path, destination: Path) -> None:
        info = stage.stat()
        assert (info.st_dev, info.st_ino) in synced_directories
        real_publish(stage, destination)

    monkeypatch.setattr(backup_module.os, "fsync", track_fsync)
    monkeypatch.setattr(backup_module, "_publish_no_replace", require_stage_sync)
    result = create_project_backup(owner, backup)

    assert result["backup_path"] == str(backup)
    assert verify_project_backup(backup)["verified"] is True


def test_backup_directory_sync_failure_discards_staging_snapshot(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    real_fsync = backup_module.os.fsync

    def fail_directory_fsync(descriptor: int) -> None:
        if stat.S_ISDIR(backup_module.os.fstat(descriptor).st_mode):
            raise OSError("directory sync denied")
        real_fsync(descriptor)

    monkeypatch.setattr(backup_module.os, "fsync", fail_directory_fsync)
    with pytest.raises(ProjectBackupError, match="directory sync denied"):
        create_project_backup(owner, backup)

    assert not backup.exists()
    assert not list(tmp_path.glob(".snapshot.backup-*"))


def test_backup_parent_sync_failure_reports_published_snapshot(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    real_fsync = backup_module.os.fsync

    def fail_publish_parent_fsync(descriptor: int) -> None:
        info = backup_module.os.fstat(descriptor)
        path = Path(f"/proc/self/fd/{descriptor}").resolve()
        if stat.S_ISDIR(info.st_mode) and path == tmp_path.resolve():
            raise OSError("publish parent sync denied")
        real_fsync(descriptor)

    monkeypatch.setattr(backup_module.os, "fsync", fail_publish_parent_fsync)
    with pytest.raises(ProjectBackupError,
                       match="published.*durability is unconfirmed"):
        create_project_backup(owner, backup)

    assert backup.is_dir()
    assert verify_project_backup(backup)["verified"] is True
    assert not list(tmp_path.glob(".snapshot.backup-*"))


def test_project_backup_cli_reports_outcomes_lock_failure_cleanly(
        tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    OutcomeStore(project).submit_intent("Lock failure fixture", intent_id="lock")

    @contextmanager
    def locked_outcomes(_directory: Path):
        raise OutcomeLockError("test outcomes lock is busy")
        yield

    monkeypatch.setattr(backup_module, "_lock_outcomes", locked_outcomes)
    status = cli.main(["project", "backup", "--root", str(owner),
                       "--output", str(backup)])
    captured = capsys.readouterr()
    assert status == 2
    assert "cannot create project backup: test outcomes lock is busy" in captured.err
    assert "Traceback" not in captured.err
    assert not backup.exists()


def test_backup_rejects_symlinks_and_external_state_is_included(
        tmp_path: Path) -> None:
    owner, project, external, backup = (tmp_path / "owner", tmp_path / "repo",
                                        tmp_path / "external-state",
                                        tmp_path / "snapshot")
    _registry(owner, project, state_dir=external)
    external.mkdir()
    (external / "note").write_text("durable", encoding="utf-8")
    (external / "link").symlink_to(external / "note")
    with pytest.raises(ProjectBackupError, match="symbolic link"):
        create_project_backup(owner, backup)
    assert not backup.exists()
    (external / "link").unlink()
    result = create_project_backup(owner, backup)
    assert (backup / "projects/p/outcomes/note").read_text() == "durable"
    assert result["projects"][0]["state_dir"] == str(external)


def test_backup_fails_if_cutover_review_tree_changes_during_copy(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner, project, backup = (tmp_path / "owner", tmp_path / "repo",
                              tmp_path / "snapshot")
    _registry(owner, project)
    review_dir = state_path(owner, "dev_manager_cutover")
    review_dir.mkdir(parents=True)
    artifact = review_dir / "review.json"
    artifact.write_text("before", encoding="utf-8")
    real_copy_file = _copy_file

    def copy_then_change(source: Path, target: Path) -> None:
        real_copy_file(source, target)
        if source == artifact:
            artifact.write_text("changed during backup", encoding="utf-8")

    monkeypatch.setattr(backup_module, "_copy_file", copy_then_change)
    with pytest.raises(ProjectBackupError, match="changed while being copied"):
        create_project_backup(owner, backup)
    assert not backup.exists()

