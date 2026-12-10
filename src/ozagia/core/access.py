"""Who may see and change which projects, for named (signed-in) principals.

A principal is ``(issuer, subject)`` from an OpenID Connect sign-in. Access is
default-deny: a principal with no grant sees no project. Roles are ordered
viewer < contributor < approver < owner, granted per project. A separate
``system`` flag allows the operator views (graph, status, worktree, testing,
actions, files) and project administration.

The registry is owner-local metadata, like the project registry: an atomic,
owner-only file under the owner state directory, changed only by explicit
CLI operations, with a bounded audit history. It never stores workflow state.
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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Mapping

from ozagia.config import state_path

SCHEMA = "ozagia.access_registry.v1"
ROLES = ("viewer", "contributor", "approver", "owner")
RANK = {role: index for index, role in enumerate(ROLES)}
MAX_PRINCIPALS = 256
MAX_HISTORY = 1000
MAX_BYTES = 1024 * 1024
_ISSUER = re.compile(r"^https?://[^\s\x00-\x1f\x7f]{1,512}$")
_SUBJECT = re.compile(r"^[^\s\x00-\x1f\x7f]{1,255}$")
_PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_LABEL = re.compile(r"^[^\x00-\x1f\x7f]{0,200}$")
_LOCK = threading.RLock()


class AccessError(ValueError):
    """An invalid grant or an unreadable access registry."""


@dataclass(frozen=True)
class Grants:
    """What one principal may do. ``everything`` is the local token operator."""

    roles: Mapping[str, str] = field(default_factory=dict)
    system: bool = False
    everything: bool = False

    def role(self, project_id: str) -> str | None:
        if self.everything:
            return "owner"
        return self.roles.get(project_id)

    def allows(self, project_id: str, needed: str) -> bool:
        role = self.role(project_id)
        return role is not None and RANK[role] >= RANK[needed]

    def visible(self, project_ids: list[str]) -> list[str]:
        return [pid for pid in project_ids if self.role(pid) is not None]

    @property
    def system_allowed(self) -> bool:
        return self.everything or self.system


LOCAL_OPERATOR = Grants(everything=True)
NOBODY = Grants()


def registry_path(root: str | Path) -> Path:
    return state_path(root, "access", "registry.json")


def _empty() -> dict[str, Any]:
    return {"schema": SCHEMA, "revision": 0, "principals": [], "history": []}


def _check_principal(row: Any) -> None:
    if not isinstance(row, dict) or set(row) != {"issuer", "subject", "label", "system", "projects"}:
        raise AccessError("access registry has an invalid principal entry")
    if not isinstance(row["issuer"], str) or not _ISSUER.fullmatch(row["issuer"]):
        raise AccessError("access registry has an invalid issuer")
    if not isinstance(row["subject"], str) or not _SUBJECT.fullmatch(row["subject"]):
        raise AccessError("access registry has an invalid subject")
    if not isinstance(row["label"], str) or not _LABEL.fullmatch(row["label"]):
        raise AccessError("access registry has an invalid label")
    if not isinstance(row["system"], bool) or not isinstance(row["projects"], dict):
        raise AccessError("access registry has an invalid grant")
    for project_id, role in row["projects"].items():
        if not _PROJECT.fullmatch(project_id) or role not in RANK:
            raise AccessError("access registry has an invalid project role")


def read_registry(root: str | Path) -> dict[str, Any]:
    """Read without creating anything. A missing registry grants nothing."""
    path = registry_path(root)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return {**_empty(), "present": False}
    except OSError as exc:
        raise AccessError(f"cannot read the access registry: {exc}") from exc
    if len(raw) > MAX_BYTES:
        raise AccessError("the access registry exceeds its size bound")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise AccessError("the access registry is not valid JSON") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise AccessError("the access registry has an unknown schema")
    for row in data.get("principals", []):
        _check_principal(row)
    return {**data, "present": True}


def grants_for(root: str | Path, issuer: str, subject: str) -> Grants:
    data = read_registry(root)
    for row in data["principals"]:
        if row["issuer"] == issuer and row["subject"] == subject:
            return Grants(roles=dict(row["projects"]), system=row["system"])
    return NOBODY


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _LOCK:
        fd = os.open(path.parent / ".registry.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def _write(path: Path, data: dict[str, Any]) -> None:
    body = {key: data[key] for key in ("schema", "revision", "principals", "history")}
    encoded = (json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(encoded) > MAX_BYTES:
        raise AccessError("the access registry exceeds its size bound")
    fd, tmp = tempfile.mkstemp(prefix="registry.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def _mutate(root: str | Path, issuer: str, subject: str, operation: str,
            change, *, actor: str) -> dict[str, Any]:
    if not isinstance(issuer, str) or not _ISSUER.fullmatch(issuer):
        raise AccessError("issuer must be an http(s) URL")
    if not isinstance(subject, str) or not _SUBJECT.fullmatch(subject):
        raise AccessError("subject must be 1-255 visible characters")
    path = registry_path(root)
    with _locked(path):
        data = read_registry(root)
        rows = data["principals"]
        row = next((r for r in rows if r["issuer"] == issuer and r["subject"] == subject), None)
        before = json.loads(json.dumps(row)) if row else None
        if row is None:
            if len(rows) >= MAX_PRINCIPALS:
                raise AccessError("the access registry is full")
            row = {"issuer": issuer, "subject": subject, "label": "", "system": False, "projects": {}}
            rows.append(row)
        change(row)
        _check_principal(row)
        if not row["projects"] and not row["system"]:
            rows.remove(row)
            after = None
        else:
            after = row
        data["revision"] = int(data.get("revision", 0)) + 1
        data["history"] = (data.get("history", []) + [{
            "revision": data["revision"], "at": int(time.time() * 1000), "actor": actor,
            "operation": operation, "issuer": issuer, "subject": subject,
            "before": before, "after": after}])[-MAX_HISTORY:]
        _write(path, data)
        return {"revision": data["revision"], "principal": after}


def grant(root: str | Path, issuer: str, subject: str, project_id: str, role: str, *,
          label: str | None = None, actor: str = "local-operator") -> dict[str, Any]:
    if role not in RANK:
        raise AccessError(f"role must be one of: {', '.join(ROLES)}")
    if not isinstance(project_id, str) or not _PROJECT.fullmatch(project_id):
        raise AccessError("project_id is invalid")

    def change(row):
        row["projects"][project_id] = role
        if label is not None:
            row["label"] = label

    return _mutate(root, issuer, subject, "granted", change, actor=actor)


def revoke(root: str | Path, issuer: str, subject: str, project_id: str | None = None, *,
           actor: str = "local-operator") -> dict[str, Any]:
    def change(row):
        if project_id is None:
            row["projects"].clear()
            row["system"] = False
        else:
            row["projects"].pop(project_id, None)

    return _mutate(root, issuer, subject, "revoked", change, actor=actor)


def set_system(root: str | Path, issuer: str, subject: str, allowed: bool, *,
               actor: str = "local-operator") -> dict[str, Any]:
    def change(row):
        row["system"] = bool(allowed)

    return _mutate(root, issuer, subject, "system" if allowed else "system_revoked", change, actor=actor)


__all__ = ["AccessError", "Grants", "LOCAL_OPERATOR", "NOBODY", "RANK", "ROLES",
           "grant", "grants_for", "read_registry", "registry_path", "revoke", "set_system"]
