"""Owner-local project metadata, separate from canonical workflow journals.

The registry stores project identity, display metadata and repository paths.
Intent state, attempts, decisions and evidence remain in outcomes journals.
Writes are explicit CLI or local-console operations and use an atomic,
owner-only file under the configured Ozagia state directory.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ozagia.config import state_path
from ozagia.core.outcomes.project_workspace import ProjectRegistration

REGISTRY_DIR = "projects"
REGISTRY_NAME = "registry.json"
LOCK_NAME = ".registry.lock"
SCHEMA = "ozagia.project_registry.v1"
EXPORT_SCHEMA = "ozagia.project_registry_export.v1"
MAX_PROJECTS = 32
MAX_HISTORY = 500
MAX_BYTES = 512 * 1024
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,128}$")
_LOCK = threading.RLock()


class ProjectRegistryError(ValueError):
    """A registry record or project metadata mutation is invalid."""


def registry_path(root: str | Path) -> Path:
    return state_path(root, REGISTRY_DIR, REGISTRY_NAME)


def _empty() -> dict[str, Any]:
    return {"schema": SCHEMA, "revision": 0, "projects": [], "history": []}


_PROJECT_KEYS = {"project_id", "name", "root", "state_dir", "state",
                 "created_at", "updated_at"}
_HISTORY_KEYS = {"revision", "at", "actor", "operation", "project_id",
                 "before", "after"}
_HISTORY_OPERATIONS = {"created", "updated", "archived", "restored", "imported"}


def _valid_project(row: Any) -> bool:
    if not isinstance(row, dict) or set(row) != _PROJECT_KEYS:
        return False
    if (not isinstance(row["project_id"], str)
            or not _ID.fullmatch(row["project_id"])
            or not isinstance(row["name"], str)
            or not _NAME.fullmatch(row["name"])
            or not isinstance(row["root"], str)
            or not Path(row["root"]).is_absolute()
            or row["state"] not in ("active", "archived")):
        return False
    for key in ("created_at", "updated_at"):
        value = row[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return False
    state_dir = row["state_dir"]
    return (state_dir is None
            or (isinstance(state_dir, str) and Path(state_dir).is_absolute()))


def _read(path: Path) -> dict[str, Any]:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return _empty()
    except OSError as exc:
        raise ProjectRegistryError(f"cannot inspect project registry: {exc}") from exc
    if not path.is_file() or path.is_symlink():
        raise ProjectRegistryError("project registry is not a regular file")
    if info.st_size > MAX_BYTES:
        raise ProjectRegistryError("project registry exceeds its size bound")
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProjectRegistryError(f"cannot read project registry: {exc}") from exc
    if (not isinstance(data, dict)
            or set(data) != {"schema", "revision", "projects", "history"}
            or data.get("schema") != SCHEMA):
        raise ProjectRegistryError("unsupported project registry schema")
    if (isinstance(data.get("revision"), bool)
            or not isinstance(data.get("revision"), int)
            or data["revision"] < 0
            or not isinstance(data.get("projects"), list)
            or not isinstance(data.get("history"), list)):
        raise ProjectRegistryError("malformed project registry")
    if len(data["projects"]) > MAX_PROJECTS or len(data["history"]) > MAX_HISTORY:
        raise ProjectRegistryError("project registry exceeds its record bounds")
    seen: set[str] = set()
    for row in data["projects"]:
        if not _valid_project(row):
            raise ProjectRegistryError("malformed project registry entry")
        if row["project_id"] in seen:
            raise ProjectRegistryError("duplicate project ID in registry")
        seen.add(row["project_id"])
    history = data["history"]
    expected_first = max(1, data["revision"] - len(history) + 1)
    latest_history_after: dict[str, dict[str, Any]] = {}
    previous_history_after: dict[str, dict[str, Any]] = {}
    for offset, entry in enumerate(history):
        if (not isinstance(entry, dict) or set(entry) != _HISTORY_KEYS
                or isinstance(entry.get("revision"), bool)
                or entry.get("revision") != expected_first + offset
                or isinstance(entry.get("at"), bool)
                or not isinstance(entry.get("at"), int)
                or entry["at"] < 0
                or entry.get("actor") != "local-operator"
                or entry.get("operation") not in _HISTORY_OPERATIONS
                or not isinstance(entry.get("project_id"), str)
                or not _ID.fullmatch(entry["project_id"])):
            raise ProjectRegistryError("malformed project registry history")
        if entry["operation"] in {"created", "imported"}:
            valid_transition = entry["before"] is None and _valid_project(entry["after"])
        else:
            valid_transition = (_valid_project(entry["before"])
                                and _valid_project(entry["after"]))
        if not valid_transition:
            raise ProjectRegistryError("malformed project registry history transition")
        before, after = entry["before"], entry["after"]
        project_id = entry["project_id"]
        if after["project_id"] != project_id or (
                before is not None and before["project_id"] != project_id):
            raise ProjectRegistryError("project registry history ID does not match its snapshot")
        prior_after = previous_history_after.get(project_id)
        if prior_after is not None and before != prior_after:
            raise ProjectRegistryError("project registry history snapshots do not connect")
        operation = entry["operation"]
        if operation == "created" and after["state"] != "active":
            raise ProjectRegistryError("invalid created project history state")
        if operation == "updated" and (
                before["state"] != after["state"]
                or before["created_at"] != after["created_at"]):
            raise ProjectRegistryError("invalid updated project history transition")
        if operation == "archived" and not (
                before["state"] == "active" and after["state"] == "archived"):
            raise ProjectRegistryError("invalid archived project history transition")
        if operation == "restored" and not (
                before["state"] == "archived" and after["state"] == "active"):
            raise ProjectRegistryError("invalid restored project history transition")
        previous_history_after[project_id] = after
        latest_history_after[project_id] = after
    if (data["revision"] == 0) != (not history):
        raise ProjectRegistryError("project registry revision and history disagree")
    current_by_id = {row["project_id"]: row for row in data["projects"]}
    if any(current_by_id.get(project_id) != row
           for project_id, row in latest_history_after.items()):
        raise ProjectRegistryError("project registry state disagrees with its history")
    return data


def read_registry(root: str | Path) -> dict[str, Any]:
    """Read registry metadata without creating the state directory."""
    path = registry_path(root)
    data = _read(path)
    return {**data, "path": str(path), "present": path.exists()}


def active_registrations(root: str | Path) -> tuple[ProjectRegistration, ...]:
    data = read_registry(root)
    return tuple(
        ProjectRegistration(
            project_id=row["project_id"], name=row["name"],
            root=Path(row["root"]),
            state_dir=Path(row["state_dir"]) if row.get("state_dir") else None,
        )
        for row in data["projects"] if row["state"] == "active"
    )


def _write(path: Path, data: dict[str, Any]) -> None:
    encoded = (json.dumps(data, sort_keys=True, ensure_ascii=False,
                          allow_nan=False, separators=(",", ":")) + "\n").encode()
    if len(encoded) > MAX_BYTES:
        raise ProjectRegistryError("project registry exceeds its size bound")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix="registry.", suffix=".tmp",
                                    dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, path)
        with contextlib.suppress(OSError):
            dir_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


@contextlib.contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = path.parent / LOCK_NAME
    with _LOCK:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def _append_history(data: dict[str, Any], operation: str, project_id: str,
                    before: dict[str, Any] | None,
                    after: dict[str, Any] | None) -> None:
    data["revision"] += 1
    data["history"].append({
        "revision": data["revision"], "at": int(time.time() * 1000),
        "actor": "local-operator", "operation": operation,
        "project_id": project_id, "before": before, "after": after,
    })
    data["history"] = data["history"][-MAX_HISTORY:]


def _normalize(project_id: str, name: str, root: str | Path,
               state_dir: str | Path | None) -> dict[str, Any]:
    if not isinstance(project_id, str) or not _ID.fullmatch(project_id):
        raise ProjectRegistryError(
            "project ID must match [A-Za-z0-9][A-Za-z0-9_.:-]*")
    if not isinstance(name, str) or not _NAME.fullmatch(name.strip()):
        raise ProjectRegistryError("project name must contain 1-128 printable characters")
    try:
        root_path = Path(root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, TypeError) as exc:
        raise ProjectRegistryError(f"project root is unavailable: {exc}") from exc
    if not root_path.is_dir():
        raise ProjectRegistryError("project root must be a directory")
    state_path_value = None
    if state_dir is not None:
        try:
            candidate = Path(state_dir).expanduser()
            if not candidate.is_absolute():
                candidate = root_path / candidate
            state_path_value = str(candidate.resolve())
        except (OSError, RuntimeError, TypeError) as exc:
            raise ProjectRegistryError(f"invalid project state directory: {exc}") from exc
    now = int(time.time() * 1000)
    return {"project_id": project_id, "name": name.strip(),
            "root": str(root_path), "state_dir": state_path_value,
            "state": "active", "created_at": now, "updated_at": now}


def add_project(root: str | Path, project_id: str, name: str,
                repository: str | Path, *,
                state_dir: str | Path | None = None) -> dict[str, Any]:
    path = registry_path(root)
    row = _normalize(project_id, name, repository, state_dir)
    with _locked(path):
        data = _read(path)
        if len(data["projects"]) >= MAX_PROJECTS:
            raise ProjectRegistryError(f"at most {MAX_PROJECTS} projects may be registered")
        if any(item["project_id"] == project_id for item in data["projects"]):
            raise ProjectRegistryError(f"project ID already exists: {project_id}")
        data["projects"].append(row)
        _append_history(data, "created", project_id, None, row)
        _write(path, data)
    return row


def update_project(root: str | Path, project_id: str, *,
                   name: str | None = None,
                   repository: str | Path | None = None,
                   state_dir: str | Path | None = None,
                   use_default_state_dir: bool = False) -> dict[str, Any]:
    path = registry_path(root)
    with _locked(path):
        data = _read(path)
        row = next((item for item in data["projects"]
                    if item["project_id"] == project_id), None)
        if row is None:
            raise ProjectRegistryError(f"unknown project ID: {project_id}")
        before = dict(row)
        next_name = row["name"] if name is None else name
        next_root = row["root"] if repository is None else repository
        if use_default_state_dir:
            next_state_dir = None
        elif state_dir is None:
            next_state_dir = row.get("state_dir")
        else:
            next_state_dir = state_dir
        normalized = _normalize(project_id, next_name, next_root, next_state_dir)
        if (normalized["root"] != row["root"]
                and row.get("state_dir") is None
                and state_dir is None
                and not use_default_state_dir):
            raise ProjectRegistryError(
                "changing the repository would switch the implicit outcomes "
                "directory; provide an explicit state directory to preserve "
                "or select a path, or explicitly choose the new repository's "
                "default outcomes directory")
        normalized["created_at"] = row["created_at"]
        normalized["state"] = row["state"]
        normalized["updated_at"] = int(time.time() * 1000)
        row.update(normalized)
        _append_history(data, "updated", project_id, before, dict(row))
        _write(path, data)
    return dict(row)


def archive_project(root: str | Path, project_id: str) -> dict[str, Any]:
    path = registry_path(root)
    with _locked(path):
        data = _read(path)
        row = next((item for item in data["projects"]
                    if item["project_id"] == project_id), None)
        if row is None:
            raise ProjectRegistryError(f"unknown project ID: {project_id}")
        if row["state"] == "archived":
            return dict(row)
        before = dict(row)
        row["state"] = "archived"
        row["updated_at"] = int(time.time() * 1000)
        _append_history(data, "archived", project_id, before, dict(row))
        _write(path, data)
    return dict(row)


def restore_project(root: str | Path, project_id: str) -> dict[str, Any]:
    """Reactivate an archived project without changing its stable identity."""
    path = registry_path(root)
    with _locked(path):
        data = _read(path)
        row = next((item for item in data["projects"]
                    if item["project_id"] == project_id), None)
        if row is None:
            raise ProjectRegistryError(f"unknown project ID: {project_id}")
        if row["state"] == "active":
            return dict(row)
        before = dict(row)
        row["state"] = "active"
        row["updated_at"] = int(time.time() * 1000)
        _append_history(data, "restored", project_id, before, dict(row))
        _write(path, data)
    return dict(row)


def list_projects(root: str | Path, *, include_archived: bool = False
                  ) -> list[dict[str, Any]]:
    rows = read_registry(root)["projects"]
    return [dict(row) for row in rows
            if include_archived or row["state"] == "active"]


def export_projects(root: str | Path) -> dict[str, Any]:
    """Return a reviewable metadata-only bundle; workflow history is excluded."""
    rows = read_registry(root)["projects"]
    return {"schema": EXPORT_SCHEMA,
            "projects": [{key: row[key] for key in (
                "project_id", "name", "root", "state_dir", "state",
                "created_at", "updated_at")} for row in rows]}


def import_projects(root: str | Path, bundle: Any, *, apply: bool = False
                    ) -> dict[str, Any]:
    """Validate a project bundle, then optionally import it as one mutation."""
    if (not isinstance(bundle, dict)
            or set(bundle) != {"schema", "projects"}
            or bundle.get("schema") != EXPORT_SCHEMA
            or not isinstance(bundle.get("projects"), list)
            or len(bundle["projects"]) > MAX_PROJECTS):
        raise ProjectRegistryError("unsupported or malformed project export")
    prepared: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source in bundle["projects"]:
        if not isinstance(source, dict) or set(source) != _PROJECT_KEYS:
            raise ProjectRegistryError("malformed project export entry")
        project_id = source.get("project_id")
        if project_id in seen:
            raise ProjectRegistryError("duplicate project ID in project export")
        seen.add(project_id)
        normalized = _normalize(project_id, source.get("name"), source.get("root"),
                                source.get("state_dir"))
        state = source.get("state")
        if state not in ("active", "archived"):
            raise ProjectRegistryError("invalid project state in export")
        for key in ("created_at", "updated_at"):
            value = source.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ProjectRegistryError(f"invalid {key} in project export")
            normalized[key] = value
        normalized["state"] = state
        prepared.append(normalized)

    def preview(data: dict[str, Any]) -> dict[str, Any]:
        existing = {row["project_id"] for row in data["projects"]}
        conflicts = sorted(existing.intersection(seen))
        if conflicts:
            raise ProjectRegistryError(
                "project ID already exists: " + ", ".join(conflicts))
        if len(data["projects"]) + len(prepared) > MAX_PROJECTS:
            raise ProjectRegistryError(f"at most {MAX_PROJECTS} projects may be registered")
        return {"schema": EXPORT_SCHEMA, "applied": bool(apply),
                "project_count": len(prepared),
                "project_ids": [row["project_id"] for row in prepared],
                "registry_revision": data["revision"]}

    path = registry_path(root)
    if not apply:
        return preview(read_registry(root))
    with _locked(path):
        data = _read(path)
        result = preview(data)
        for row in prepared:
            data["projects"].append(row)
            _append_history(data, "imported", row["project_id"], None, row)
        if prepared:
            _write(path, data)
        result["registry_revision"] = data["revision"]
        return result


__all__ = [
    "EXPORT_SCHEMA", "MAX_HISTORY", "MAX_PROJECTS", "ProjectRegistryError",
    "active_registrations", "add_project", "archive_project", "export_projects",
    "import_projects", "list_projects", "read_registry", "restore_project",
    "registry_path", "update_project", "preview_project_wave",
]


def preview_project_wave(rows, *, heads, dependencies, verified, observe,
                         slots=6):
    """Preview a project wave against pinned live repository heads.

    The graph is validated first, then ``observe`` is called for every
    project in lexical order before planning and again after planning.
    Each observation must exactly match the caller-supplied pin.  Inputs
    are defensively snapshotted and re-checked after observation, so a
    caller mutating ``rows``, ``heads``, ``dependencies`` or ``verified``
    during observation is rejected.  This is a preview only: it performs
    no dispatch and no network access, and reports ``authority='none'``.
    """
    import copy
    from ozagia.harness.project_runner import plan_project_wave, ready_pack_projects

    if not callable(observe) or not isinstance(rows, (list, tuple)):
        raise ValueError('Expected a backlog and a trusted head observer.')
    inputs = (rows, heads, dependencies, verified)
    snapshot = copy.deepcopy(inputs)
    backlog, pins, parents, confirmed = snapshot
    ready_pack_projects(pins, parents, confirmed, slots=slots)

    def observe_all():
        for project in sorted(pins):
            if observe(project) != pins[project]:
                raise ValueError(f'Unconfirmed repository head: {project}')
        if inputs != snapshot:
            raise ValueError('Planning inputs changed during observation.')

    observe_all()
    items = plan_project_wave(backlog, heads=pins, dependencies=parents,
                              verified=confirmed, slots=slots)
    observe_all()
    return {'items': items, 'heads': pins, 'authority': 'none'}
