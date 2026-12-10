"""Create hash-indexed backups of the project registry and outcomes stores."""
from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from ozagia.config import state_path
from ozagia.core.outcomes.store import JOURNAL_NAME, LOCK_NAME, _locked as _lock_outcomes
from ozagia.core.project_registry import (
    REGISTRY_DIR as PROJECT_REGISTRY_DIR,
    REGISTRY_NAME as PROJECT_REGISTRY_NAME,
    SCHEMA as PROJECT_REGISTRY_SCHEMA,
    _locked as _lock_registry,
    _read as _read_project_registry,
    read_registry,
    registry_path,
)

BACKUP_SCHEMA = "ozagia.project_backup.v1"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ProjectBackupError(ValueError):
    """A safe project backup could not be created."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    target_fd: int | None = None
    try:
        before = os.fstat(source_fd)
        if not stat.S_ISREG(before.st_mode):
            raise ProjectBackupError(
                f"backup source is not a regular file: {source}")
        target_fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                            0o600)
        copied_bytes = 0
        while chunk := os.read(source_fd, 1024 * 1024):
            copied_bytes += len(chunk)
            view = memoryview(chunk)
            while view:
                written = os.write(target_fd, view)
                if written <= 0:
                    raise OSError("short write while creating project backup")
                view = view[written:]
        after = os.fstat(source_fd)
        stable_before = (before.st_dev, before.st_ino, before.st_size,
                         before.st_mtime_ns, before.st_ctime_ns)
        stable_after = (after.st_dev, after.st_ino, after.st_size,
                        after.st_mtime_ns, after.st_ctime_ns)
        if copied_bytes != before.st_size or stable_before != stable_after:
            raise ProjectBackupError(
                f"backup source changed while being copied: {source}")
        os.fsync(target_fd)
    except OSError as exc:
        raise ProjectBackupError(f"cannot copy backup source {source}: {exc}") from exc
    finally:
        os.close(source_fd)
        if target_fd is not None:
            os.close(target_fd)


def _copy_tree(source: Path, target: Path) -> None:
    source_info = source.lstat()
    if not stat.S_ISDIR(source_info.st_mode):
        raise ProjectBackupError(
            f"backup source is not a regular directory: {source}")
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(target, 0o700)
    for entry in sorted(source.iterdir(), key=lambda item: item.name):
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ProjectBackupError(
                f"backup source contains a symbolic link: {entry}")
        child = target / entry.name
        if stat.S_ISDIR(info.st_mode):
            _copy_tree(entry, child)
        elif stat.S_ISREG(info.st_mode):
            _copy_file(entry, child)
        else:
            raise ProjectBackupError(
                f"backup source contains an unsupported file: {entry}")
    os.chmod(target, 0o700)


def _outcomes_path(owner: Path, project: dict[str, Any]) -> Path:
    root = Path(project["root"]).expanduser().resolve()
    state_dir = project.get("state_dir")
    if state_dir is not None:
        return Path(state_dir).expanduser().resolve()
    if root == owner:
        return state_path(owner, "outcomes").resolve()
    return (root / ".ozagia" / "outcomes").resolve()


def _check_destination(destination: Path, owner: Path,
                       projects: list[dict[str, Any]],
                       store_paths: list[Path]) -> None:
    if destination.exists():
        raise ProjectBackupError(
            f"backup destination already exists: {destination}")
    blocked = [owner, state_path(owner).resolve(), *store_paths]
    blocked.extend(Path(row["root"]).expanduser().resolve()
                   for row in projects)
    for source in blocked:
        if destination == source or source in destination.parents:
            raise ProjectBackupError(
                "backup destination must be outside every registered "
                f"repository and state directory: {source}")


def _publish_no_replace(stage: Path, destination: Path) -> None:
    """Atomically publish a directory without replacing a racing destination."""
    renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if renameat2 is None:
        raise ProjectBackupError(
            "atomic no-replace backup publication is unavailable on this platform")
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p,
                          ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    renameat2.restype = ctypes.c_int
    result = renameat2(-100, os.fsencode(stage), -100,
                       os.fsencode(destination), 1)  # RENAME_NOREPLACE
    if result != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise ProjectBackupError(
                f"backup destination already exists: {destination}")
        raise OSError(error, os.strerror(error), str(destination))


def _journal_summary(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"state": "absent", "records": 0, "cursor": 0}
    cursor = 0
    records = 0
    try:
        with path.open("rb") as source:
            for line in source:
                if not line.strip():
                    continue
                row = json.loads(line)
                if (not isinstance(row, dict)
                        or isinstance(row.get("seq"), bool)
                        or not isinstance(row.get("seq"), int)):
                    raise ValueError("record has no integer sequence")
                cursor = row["seq"]
                records += 1
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return {"state": "unreadable", "records": None, "cursor": None}
    return {"state": "present", "records": records, "cursor": cursor}


def _validate_manifest_metadata(root: Path, manifest: dict[str, Any]) -> None:
    """Bind restore metadata to the registry and state stored in the snapshot."""
    owner_value = manifest.get("owner_root")
    registry_value = manifest.get("registry_path")
    cutover_present = manifest.get("cutover_review_present")
    rows = manifest.get("projects")
    if (not isinstance(owner_value, str) or not Path(owner_value).is_absolute()
            or not isinstance(registry_value, str)
            or not Path(registry_value).is_absolute()
            or not isinstance(cutover_present, bool)
            or not isinstance(rows, list)):
        raise ProjectBackupError("backup manifest has malformed source metadata")
    owner = Path(owner_value).resolve()
    registry_file = Path(registry_value)
    if (registry_file.name != PROJECT_REGISTRY_NAME
            or registry_file.parent.name != PROJECT_REGISTRY_DIR):
        raise ProjectBackupError("backup manifest has an unsafe registry path")
    try:
        registry = _read_project_registry(
            root / "owner" / PROJECT_REGISTRY_DIR / PROJECT_REGISTRY_NAME)
    except Exception as exc:
        raise ProjectBackupError(
            f"backup registry metadata is invalid: {exc}") from exc
    if (registry.get("schema") != PROJECT_REGISTRY_SCHEMA
            or registry.get("revision") != manifest.get("registry_revision")
            or manifest.get("registry_present") is not True):
        raise ProjectBackupError(
            "backup manifest does not match its stored project registry")
    registry_rows = registry.get("projects")
    if not isinstance(registry_rows, list) or len(rows) != len(registry_rows):
        raise ProjectBackupError(
            "backup manifest project list does not match its stored registry")

    state_root = registry_file.parent.parent
    project_fields = {
        "project_id", "name", "state", "repository", "repository_present",
        "state_dir", "outcomes_present", "journal", "backup_path",
    }
    for registry_row, row in zip(registry_rows, rows, strict=True):
        if not isinstance(row, dict) or set(row) != project_fields:
            raise ProjectBackupError("backup manifest has a malformed project entry")
        project_id = registry_row["project_id"]
        project_root = Path(registry_row["root"]).expanduser().resolve()
        stored_state_dir = registry_row.get("state_dir")
        if stored_state_dir is not None:
            outcomes_path = Path(stored_state_dir).expanduser().resolve()
        elif project_root == owner:
            outcomes_path = (state_root / "outcomes").resolve()
        else:
            outcomes_path = (project_root / ".ozagia" / "outcomes").resolve()
        expected_metadata = {
            "project_id": project_id,
            "name": registry_row["name"],
            "state": registry_row["state"],
            "repository": str(project_root),
            "state_dir": str(outcomes_path),
        }
        if any(row.get(key) != value
               for key, value in expected_metadata.items()):
            raise ProjectBackupError(
                "backup manifest project mapping differs from its stored registry")
        if not isinstance(row.get("repository_present"), bool):
            raise ProjectBackupError(
                "backup manifest has malformed repository presence metadata")

        outcomes_dir = root / "projects" / project_id / "outcomes"
        outcomes_present = outcomes_dir.is_dir()
        backup_path = (f"projects/{project_id}/outcomes"
                       if outcomes_present else None)
        if (row.get("outcomes_present") is not outcomes_present
                or row.get("backup_path") != backup_path
                or row.get("journal") != _journal_summary(
                    outcomes_dir / JOURNAL_NAME)):
            raise ProjectBackupError(
                "backup manifest outcomes metadata does not match its stored files")

    cutover_dir = root / "owner" / "dev_manager_cutover"
    if cutover_dir.is_dir() is not cutover_present:
        raise ProjectBackupError(
            "backup manifest cutover metadata does not match its stored files")


def _inventory(root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ProjectBackupError(
                f"backup staging area contains a symbolic link: {path}")
        if not stat.S_ISREG(info.st_mode):
            continue
        relative = path.relative_to(root).as_posix()
        rows.append({
            "path": relative,
            "bytes": info.st_size,
            "mode": stat.S_IMODE(info.st_mode),
            "sha256": _sha256(path),
        })
    return rows


def _tree_signature(root: Path) -> tuple[tuple[Any, ...], ...]:
    """Capture path and inode metadata for best-effort concurrent-change checks."""
    paths = [root, *sorted(root.rglob("*"))]
    signature: list[tuple[Any, ...]] = []
    for path in paths:
        info = path.lstat()
        relative = "." if path == root else path.relative_to(root).as_posix()
        signature.append((relative, info.st_mode, info.st_dev, info.st_ino,
                          info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return tuple(signature)


def verify_project_backup(backup_path: str | Path) -> dict[str, Any]:
    """Verify that a snapshot contains exactly its indexed files and hashes."""
    try:
        supplied_root = Path(backup_path).expanduser()
        if stat.S_ISLNK(supplied_root.lstat().st_mode):
            raise ProjectBackupError("backup path must not be a symbolic link")
        root = supplied_root.resolve(strict=True)
        root_info = root.lstat()
        if not stat.S_ISDIR(root_info.st_mode):
            raise ProjectBackupError("backup path is not a directory")
        if stat.S_IMODE(root_info.st_mode) & 0o077:
            raise ProjectBackupError(
                "backup directory permissions are not owner-only")
        manifest_path = root / "MANIFEST.json"
        manifest_info = manifest_path.lstat()
        if not stat.S_ISREG(manifest_info.st_mode):
            raise ProjectBackupError("backup manifest is not a regular file")
        if stat.S_IMODE(manifest_info.st_mode) & 0o077:
            raise ProjectBackupError(
                "backup manifest permissions are not owner-only")
        if manifest_info.st_size > 16 * 1024 * 1024:
            raise ProjectBackupError("backup manifest exceeds its size bound")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ProjectBackupError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProjectBackupError(f"cannot read backup manifest: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != BACKUP_SCHEMA:
        raise ProjectBackupError("unsupported project backup manifest")
    revision = manifest.get("registry_revision")
    projects = manifest.get("projects")
    if (isinstance(revision, bool) or not isinstance(revision, int)
            or revision < 0 or not isinstance(projects, list)):
        raise ProjectBackupError("backup manifest has malformed project metadata")
    indexed = manifest.get("files")
    if not isinstance(indexed, list):
        raise ProjectBackupError("backup manifest has no file inventory")
    expected: dict[str, dict[str, Any]] = {}
    for row in indexed:
        if (not isinstance(row, dict)
                or set(row) != {"path", "bytes", "mode", "sha256"}
                or not isinstance(row.get("path"), str)
                or isinstance(row.get("bytes"), bool)
                or not isinstance(row.get("bytes"), int)
                or row["bytes"] < 0
                or isinstance(row.get("mode"), bool)
                or not isinstance(row.get("mode"), int)
                or not _SHA256.fullmatch(str(row.get("sha256", "")))):
            raise ProjectBackupError("backup manifest has a malformed file entry")
        relative = Path(row["path"])
        if (relative.is_absolute() or not relative.parts
                or any(part in ("", ".", "..") for part in relative.parts)
                or relative.as_posix() != row["path"]
                or row["path"] == "MANIFEST.json"
                or row["path"] in expected):
            raise ProjectBackupError("backup manifest has an unsafe or duplicate path")
        expected[row["path"]] = row

    actual: set[str] = set()
    for path in root.rglob("*"):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ProjectBackupError(f"backup contains a symbolic link: {path}")
        if stat.S_ISREG(info.st_mode):
            actual.add(path.relative_to(root).as_posix())
        elif stat.S_ISDIR(info.st_mode):
            if stat.S_IMODE(info.st_mode) & 0o077:
                raise ProjectBackupError(
                    f"backup directory permissions are not owner-only: {path}")
        else:
            raise ProjectBackupError(f"backup contains an unsupported file: {path}")
    if actual != set(expected) | {"MANIFEST.json"}:
        raise ProjectBackupError("backup files do not match the manifest inventory")
    total_bytes = 0
    for relative, row in expected.items():
        path = root / relative
        info = path.lstat()
        if (info.st_size != row["bytes"]
                or stat.S_IMODE(info.st_mode) != row["mode"]
                or _sha256(path) != row["sha256"]):
            raise ProjectBackupError(f"backup file failed integrity check: {relative}")
        total_bytes += info.st_size
    _validate_manifest_metadata(root, manifest)
    return {"backup_path": str(root), "verified": True,
            "files": len(expected), "bytes": total_bytes,
            "registry_revision": revision, "projects": len(projects)}


def create_project_backup(owner_root: str | Path,
                          destination: str | Path) -> dict[str, Any]:
    """Write a private, immutable-by-default project state snapshot.

    Existing registry and outcomes locks are held while their bytes are copied.
    Missing outcomes directories are described as absent and are never created.
    The output directory must not exist and must be outside registered roots
    and state directories.
    """
    try:
        owner = Path(owner_root).expanduser().resolve(strict=True)
    except OSError as exc:
        raise ProjectBackupError(
            f"owner repository root does not exist: {owner_root}") from exc
    if not owner.is_dir():
        raise ProjectBackupError("owner repository root is not a directory")
    destination_path = Path(destination).expanduser()
    if not destination_path.is_absolute():
        destination_path = Path.cwd() / destination_path
    try:
        destination_info = destination_path.lstat()
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise ProjectBackupError(
            f"cannot inspect backup destination: {exc}") from exc
    else:
        if stat.S_ISLNK(destination_info.st_mode):
            raise ProjectBackupError(
                "backup destination must not be a symbolic link")
    destination_path = destination_path.resolve()
    parent = destination_path.parent
    if not parent.is_dir():
        raise ProjectBackupError(
            "backup destination parent must already exist and be a directory")
    registry_file = registry_path(owner)
    if not registry_file.is_file():
        raise ProjectBackupError(
            "project registry is absent; initialize or inspect it before backup")

    stage: Path | None = None
    try:
        with ExitStack() as locks:
            locks.enter_context(_lock_registry(registry_file))
            registry = read_registry(owner)
            projects = list(registry["projects"])
            stores = {
                row["project_id"]: _outcomes_path(owner, row)
                for row in projects
            }
            store_paths = list(stores.values())
            _check_destination(destination_path, owner, projects, store_paths)
            for store_path in sorted(set(store_paths), key=str):
                if store_path.is_dir():
                    locks.enter_context(_lock_outcomes(store_path))

            stage = Path(tempfile.mkdtemp(
                prefix=f".{destination_path.name}.backup-", dir=parent))
            os.chmod(stage, 0o700)

            registry_target = stage / "owner" / "projects" / "registry.json"
            _copy_file(registry_file, registry_target)
            cutover_source = state_path(owner, "dev_manager_cutover")
            cutover_target = stage / "owner" / "dev_manager_cutover"
            cutover_present = cutover_source.is_dir()
            if cutover_present:
                cutover_before = _tree_signature(cutover_source)
                _copy_tree(cutover_source, cutover_target)
                if _tree_signature(cutover_source) != cutover_before:
                    raise ProjectBackupError(
                        "cutover review artifacts changed while being copied")

            project_rows: list[dict[str, Any]] = []
            for row in projects:
                project_id = row["project_id"]
                source_dir = stores[project_id]
                target_dir = stage / "projects" / project_id / "outcomes"
                journal = source_dir / JOURNAL_NAME
                journal_state = _journal_summary(journal)
                present = source_dir.is_dir()
                if present:
                    target_dir.parent.mkdir(
                        parents=True, exist_ok=True, mode=0o700)
                    target_dir.mkdir(mode=0o700)
                    for entry in sorted(source_dir.iterdir(),
                                        key=lambda item: item.name):
                        if entry.name == LOCK_NAME:
                            continue
                        info = entry.lstat()
                        target = target_dir / entry.name
                        if stat.S_ISLNK(info.st_mode):
                            raise ProjectBackupError(
                                "backup source contains a symbolic link: "
                                f"{entry}")
                        if stat.S_ISDIR(info.st_mode):
                            _copy_tree(entry, target)
                        elif stat.S_ISREG(info.st_mode):
                            _copy_file(entry, target)
                        else:
                            raise ProjectBackupError(
                                "backup source contains an unsupported "
                                f"file: {entry}")
                project_rows.append({
                    "project_id": project_id,
                    "name": row["name"],
                    "state": row["state"],
                    "repository": str(Path(row["root"]).resolve()),
                    "repository_present": Path(row["root"]).is_dir(),
                    "state_dir": str(source_dir),
                    "outcomes_present": present,
                    "journal": journal_state,
                    "backup_path": (f"projects/{project_id}/outcomes"
                                    if present else None),
                })

            manifest = {
                "schema": BACKUP_SCHEMA,
                "created_at_ms": time.time_ns() // 1_000_000,
                "owner_root": str(owner),
                "registry_revision": registry["revision"],
                "registry_path": str(registry_file),
                "registry_present": True,
                "cutover_review_present": cutover_present,
                "projects": project_rows,
                "files": _inventory(stage),
            }
            manifest_path = stage / "MANIFEST.json"
            with manifest_path.open("x", encoding="utf-8") as output:
                json.dump(manifest, output, ensure_ascii=False,
                          sort_keys=True, indent=2)
                output.write("\n")
                output.flush()
                os.fchmod(output.fileno(), 0o600)
                os.fsync(output.fileno())
            directories = [stage, *(path for path in stage.rglob("*")
                                    if path.is_dir())]
            for directory in sorted(
                    directories, key=lambda item: len(item.parts), reverse=True):
                os.chmod(directory, 0o700)
                descriptor = os.open(
                    directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
            _publish_no_replace(stage, destination_path)
            stage = None
            try:
                descriptor = os.open(
                    parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            except OSError as exc:
                raise ProjectBackupError(
                    "backup was published at "
                    f"{destination_path}, but its parent directory could "
                    "not be synced; publication durability is unconfirmed: "
                    f"{exc}") from exc
            try:
                try:
                    os.fsync(descriptor)
                except OSError as exc:
                    raise ProjectBackupError(
                        "backup was published at "
                        f"{destination_path}, but its parent directory could "
                        "not be synced; publication durability is unconfirmed: "
                        f"{exc}") from exc
            finally:
                os.close(descriptor)
    except ProjectBackupError:
        raise
    except (OSError, ValueError) as exc:
        raise ProjectBackupError(f"cannot create project backup: {exc}") from exc
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)

    return {"backup_path": str(destination_path), **manifest}


__all__ = ["BACKUP_SCHEMA", "ProjectBackupError", "create_project_backup",
           "verify_project_backup"]
