"""Temporary, standard-library-only worker protocol for SSH conformance.

This file intentionally imports no Ozagia package and has no journal, model,
network, effect or approval API. Its small allowlist contains deterministic
checkpointed operations to exercise Stage 5 transport.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import fcntl
import signal
import time
from threading import Event
from pathlib import Path
from typing import Any

REQUEST_SCHEMA = "ozagia.remote_worker.request.v1"
RESPONSE_SCHEMA = "ozagia.remote_worker.response.v1"
MAX_REQUEST_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 64 * 1024
MAX_INTEGER = 2**31 - 1
MAX_JSON_BYTES = 2 * 1024 * 1024
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}\Z")
_HASH_RE = re.compile(r"[0-9a-f]{64}\Z")
_TOKEN_RE = re.compile(r"[0-9a-f]{32}\Z")
_CANCEL_EVENT = Event()
_CONTROL_SCHEMA = "ozagia.remote_worker.control.v1"
_CANCELLABLE_OPERATIONS = frozenset({
    "checkpointed_add", "inspect_portable_checkpoint", "graph_node",
    "wait_for_cancel", "replace_json",
})


class _EffectCancelledBeforeCommit(Exception):
    """Remote cancellation won the target replacement linearization race."""


def _control_dir() -> Path:
    """Return a private per-worker control directory, never workflow state."""
    worker_dir = Path(__file__).resolve().parent
    info = worker_dir.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("worker staging directory is unsafe")
    path = worker_dir / ".ozagia-control"
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("worker control directory is unsafe")
    return path


def _validate_token(token: Any) -> str:
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
        raise ValueError("worker cancellation token is invalid")
    return token


def _control_state_path(token: str) -> Path:
    return _control_dir() / f"{_validate_token(token)}.json"


def _proc_start_time(pid: int) -> str | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
        # comm is parenthesized and may contain spaces; fields after its final
        # ')' begin at field 3. starttime is field 22 (index 19 here).
        fields = raw[raw.rfind(")") + 2:].split()
        return fields[19]
    except (OSError, IndexError):
        return None


def _proc_is_this_worker(pid: Any, start_time: Any) -> bool:
    if (isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0
            or not isinstance(start_time, str)):
        return False
    try:
        proc = Path(f"/proc/{pid}")
        info = proc.stat()
        cmdline = (proc / "cmdline").read_bytes().decode(
            "utf-8", errors="replace").split("\0")
    except OSError:
        return False
    return (info.st_uid == os.getuid()
            and _proc_start_time(pid) == start_time
            and any(Path(arg).name == Path(__file__).name
                    and Path(arg).resolve() == Path(__file__).resolve()
                    for arg in cmdline if arg))


def _read_control_state(path: Path) -> dict[str, Any] | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_size > 4096):
            raise ValueError("worker control state is unsafe")
        raw = os.read(fd, 4097)
    finally:
        os.close(fd)
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("worker control state is invalid") from exc
    expected = {"schema", "token", "status", "pid", "start_time",
                "cancellable"}
    if (not isinstance(value, dict) or set(value) != expected
            or value["schema"] != _CONTROL_SCHEMA
            or value["token"] != path.stem
            or value["status"] not in {
                "cancel_requested", "running", "cancelled", "completed"}
            or not isinstance(value["cancellable"], bool)):
        raise ValueError("worker control state fields are invalid")
    return value


def _write_control_state(path: Path, value: dict[str, Any]) -> None:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"))
    fd, temp_name = tempfile.mkstemp(prefix=".state-", dir=path.parent)
    temp = Path(temp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _with_control_lock(token: str) -> tuple[Path, int]:
    path = _control_state_path(token)
    lock_path = path.with_suffix(".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        os.close(fd)
        raise ValueError("worker control lock is unsafe")
    os.fchmod(fd, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return path, fd


def _control_value(token: str, status: str, *, pid: int | None,
                   start_time: str | None,
                   cancellable: bool) -> dict[str, Any]:
    return {"schema": _CONTROL_SCHEMA, "token": token, "status": status,
            "pid": pid, "start_time": start_time,
            "cancellable": cancellable}


def _terminal_control_status(state: dict[str, Any] | None) -> str | None:
    if state is None or state["status"] not in {"cancelled", "completed"}:
        return None
    # ``completed`` is written under the commit lock immediately after the
    # target rename and is therefore already a definitive commit receipt even
    # while the worker is still serializing its response. ``cancelled`` means
    # the worker stopped without committing, so retain the process-exit check.
    if state["status"] == "completed":
        return "completed"
    pid, start_time = state["pid"], state["start_time"]
    if pid is not None and _proc_is_this_worker(pid, start_time):
        return None
    return state["status"]


def _register_worker(token: str, cancellable: bool) -> bool:
    path, lock_fd = _with_control_lock(token)
    try:
        current = _read_control_state(path)
        if current is not None and current["status"] == "cancel_requested":
            _write_control_state(path, _control_value(
                token, "cancelled", pid=os.getpid(),
                start_time=_proc_start_time(os.getpid()),
                cancellable=cancellable))
            return False
        if current is not None:
            # A control token identifies one remote process attempt. Reusing it
            # must not replace the PID/status that cancellation and recovery
            # rely on, even after the original process has completed.
            raise ValueError("worker cancellation token was already used")
        _write_control_state(path, _control_value(
            token, "running", pid=os.getpid(),
            start_time=_proc_start_time(os.getpid()),
            cancellable=cancellable))
        return True
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def _finish_worker(token: str, status: str, cancellable: bool) -> None:
    path, lock_fd = _with_control_lock(token)
    try:
        current = _read_control_state(path)
        if current is not None and current["status"] in {
                "running", "cancel_requested"}:
            _write_control_state(path, _control_value(
                token, status, pid=os.getpid(),
                start_time=_proc_start_time(os.getpid()),
                cancellable=cancellable))
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def _cancel_remote_worker(token: str, *, wait_s: float = 3.0) -> str:
    """Signal only the matching safe task and wait for its explicit ack."""
    path, lock_fd = _with_control_lock(token)
    try:
        current = _read_control_state(path)
        if current is None:
            _write_control_state(path, _control_value(
                token, "cancel_requested", pid=None, start_time=None,
                cancellable=True))
        elif _terminal_control_status(current) is not None:
            return _terminal_control_status(current) or "unconfirmed"
        elif current["status"] in {"running", "cancel_requested"}:
            if not current["cancellable"]:
                return "unsafe"
            pid = current["pid"]
            start_time = current["start_time"]
            if current["status"] == "running":
                if not _proc_is_this_worker(pid, start_time):
                    return "unconfirmed"
                _write_control_state(path, _control_value(
                    token, "cancel_requested", pid=pid,
                    start_time=start_time, cancellable=True))
                try:
                    os.kill(pid, signal.SIGUSR1)
                except (ProcessLookupError, PermissionError):
                    return "unconfirmed"
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        current = _read_control_state(path)
        terminal = _terminal_control_status(current)
        if terminal is not None:
            return terminal
        time.sleep(0.05)
    return "unconfirmed"


def _bounded_int(value: Any, name: str) -> int:
    if (isinstance(value, bool) or not isinstance(value, int)
            or not -MAX_INTEGER <= value <= MAX_INTEGER):
        raise ValueError(f"{name} must be a bounded integer")
    return value


def _project_file(token: Any) -> tuple[Path, Path, Path]:
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("project token is invalid")
    root = Path("/tmp") / f"ozagia-project-{token}"
    info = root.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o700
            or info.st_uid != os.getuid()):
        raise ValueError("project staging directory is unsafe")
    target = root / "issue.json"
    try:
        target_info = target.lstat()
    except FileNotFoundError:
        target_info = None
    if (target_info is not None
            and (not stat.S_ISREG(target_info.st_mode)
                 or stat.S_ISLNK(target_info.st_mode))):
        raise ValueError("project document is not a regular file")
    state_dir = root / ".ozagia-effects"
    try:
        state_dir.mkdir(mode=0o700)
    except FileExistsError:
        state_info = state_dir.lstat()
        if (not stat.S_ISDIR(state_info.st_mode)
                or stat.S_ISLNK(state_info.st_mode)
                or stat.S_IMODE(state_info.st_mode) != 0o700
                or state_info.st_uid != os.getuid()):
            raise ValueError("effect staging directory is unsafe")
    return root, target, state_dir


def _atomic_write(path: Path, data: bytes, *, cancel_token: str | None = None) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=".ozagia-", dir=path.parent)
    temp = Path(temp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb", closefd=True) as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        control_fd: int | None = None
        try:
            if cancel_token is not None:
                control_path, control_fd = _with_control_lock(cancel_token)
                control = _read_control_state(control_path)
                if (control is None or control["status"] != "running"
                        or not control["cancellable"]):
                    raise _EffectCancelledBeforeCommit
            os.replace(temp, path)
            dir_fd = os.open(
                path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
            if cancel_token is not None and control_fd is not None:
                control_path = _control_state_path(cancel_token)
                _write_control_state(control_path, _control_value(
                    cancel_token, "completed", pid=os.getpid(),
                    start_time=_proc_start_time(os.getpid()), cancellable=True))
        finally:
            if control_fd is not None:
                fcntl.flock(control_fd, fcntl.LOCK_UN)
                os.close(control_fd)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _json_document(task: dict[str, Any]) -> tuple[bytes, str]:
    document = task.get("document")
    if not isinstance(document, dict):
        raise ValueError("document must be an object")
    data = (json.dumps(document, ensure_ascii=False, allow_nan=False,
                        sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_JSON_BYTES:
        raise ValueError("document exceeds its byte limit")
    return data, hashlib.sha256(data).hexdigest()


def _backend_effect(task: dict[str, Any], *,
                    cancel_token: str | None = None,
                    request_context: dict[str, Any] | None = None) -> str:
    operation = task.get("operation")
    fields = {"operation", "project_token", "request_digest",
              "expected_base", "document", "mapping_id", "backend_ref",
              "mapping_revision", "link_id"}
    if set(task) != fields or operation not in {"replace_json", "reconcile_json"}:
        raise ValueError("backend task fields are invalid")
    request_digest = task["request_digest"]
    expected_base = task["expected_base"]
    if (not isinstance(request_digest, str) or not _HASH_RE.fullmatch(request_digest)
            or not isinstance(expected_base, str)
            or not _HASH_RE.fullmatch(expected_base)):
        raise ValueError("backend revision is invalid")
    if (not isinstance(task["mapping_id"], str)
            or not _ID_RE.fullmatch(task["mapping_id"])
            or task["backend_ref"] != "issue.json"
            or isinstance(task["mapping_revision"], bool)
            or not isinstance(task["mapping_revision"], int)
            or task["mapping_revision"] < 1
            or not isinstance(task["link_id"], str)
            or not _ID_RE.fullmatch(task["link_id"])):
        raise ValueError("backend mapping scope is invalid")
    desired_bytes, desired_digest = _json_document(task)
    request_payload = {"operation": "replace_json",
                       "document": task["document"],
                       "project_token": task["project_token"]}
    request_body = {
        "schema": "ozagia.backend-effect.v1",
        "mapping_id": task["mapping_id"],
        "backend_ref": task["backend_ref"],
        "mapping_revision": task["mapping_revision"],
        "link_id": task["link_id"],
        "request": request_payload,
    }
    computed_digest = hashlib.sha256(json.dumps(
        request_body, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    if computed_digest != request_digest:
        raise ValueError("backend request digest does not match its fields")
    root, target, state_dir = _project_file(task["project_token"])
    lock_path = state_dir / "lock"
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        lock_info = os.fstat(lock_fd)
        if not stat.S_ISREG(lock_info.st_mode) or lock_info.st_uid != os.getuid():
            raise ValueError("effect lock is unsafe")
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        receipt_path = state_dir / f"{request_digest}.json"
        if receipt_path.is_symlink():
            raise ValueError("effect receipt path is a symlink")
        receipt: dict[str, Any] | None = None
        try:
            receipt_fd = os.open(receipt_path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                receipt_info = os.fstat(receipt_fd)
                if (not stat.S_ISREG(receipt_info.st_mode)
                        or receipt_info.st_uid != os.getuid()
                        or receipt_info.st_size > 8192):
                    raise ValueError("effect receipt is unsafe")
                raw_receipt = os.read(receipt_fd, 8193)
            finally:
                os.close(receipt_fd)
            receipt = json.loads(raw_receipt.decode("utf-8"))
            if (not isinstance(receipt, dict)
                    or receipt.get("request_digest") != request_digest
                    or receipt.get("expected_base") != expected_base
                    or receipt.get("desired_digest") != desired_digest):
                raise ValueError("effect receipt does not match request")
        except FileNotFoundError:
            pass

        # Exact terminal receipts remain replayable across a lease handoff.
        # A request with a new digest must match the current remote generation.
        context = _lease_context(request_context)
        fence_path = _generation_fence_path(state_dir, context["attempt_id"])
        fence = _read_generation_fence(fence_path)
        terminal_receipt = (receipt is not None and receipt.get("state") in {
            "applied", "no_write", "cas_conflict"})
        if not terminal_receipt:
            if fence is None:
                if context["lease_generation"] != 1:
                    raise ValueError("remote lease generation is not fenced")
                fence = _generation_record(context)
                _write_json_state(fence_path, fence)
            elif fence != _generation_record(context):
                raise ValueError("remote lease generation is stale or mismatched")

        def observe() -> str:
            try:
                fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
            except FileNotFoundError:
                return "missing"
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_JSON_BYTES:
                    raise ValueError("project document is unsafe")
                digest = hashlib.sha256()
                while True:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    digest.update(chunk)
                return digest.hexdigest()
            finally:
                os.close(fd)

        observed = observe()
        if receipt is not None and receipt.get("state") in {
                "applied", "no_write", "cas_conflict"}:
            state = receipt["state"]
            return json.dumps({"state": state, "request_digest": request_digest,
                               "expected_base": expected_base,
                               "observed_revision": observed,
                               "new_revision": receipt.get("new_revision"),
                               "cancelled": receipt.get("cancelled", False),
                               "target": "issue.json"}, sort_keys=True,
                              separators=(",", ":"))

        if operation == "reconcile_json":
            state = ("applied" if observed == desired_digest else
                     "no_write" if observed == expected_base else
                     "cas_conflict")
            receipt = {"request_digest": request_digest,
                       "expected_base": expected_base,
                       "desired_digest": desired_digest, "state": state,
                       "new_revision": (desired_digest if state == "applied" else None),
                       "cancelled": False}
            _atomic_write(receipt_path, json.dumps(
                receipt, sort_keys=True, separators=(",", ":")).encode())
            return json.dumps({"state": state, "request_digest": request_digest,
                               "expected_base": expected_base,
                               "observed_revision": observed,
                               "new_revision": receipt["new_revision"],
                               "cancelled": False,
                               "target": "issue.json"}, sort_keys=True,
                              separators=(",", ":"))

        if observed != expected_base:
            state = "cas_conflict"
            receipt = {"request_digest": request_digest,
                       "expected_base": expected_base,
                       "desired_digest": desired_digest, "state": state,
                       "new_revision": None, "cancelled": False}
            _atomic_write(receipt_path, json.dumps(
                receipt, sort_keys=True, separators=(",", ":")).encode())
        else:
            if receipt is None:
                receipt = {"request_digest": request_digest,
                           "expected_base": expected_base,
                           "desired_digest": desired_digest,
                           "state": "prepared", "new_revision": None,
                           "cancelled": False}
                _atomic_write(receipt_path, json.dumps(
                    receipt, sort_keys=True, separators=(",", ":")).encode())
            if receipt.get("state") == "no_write":
                state = "no_write"
            else:
                # Recheck under the same lock after the durable intent marker.
                if observe() != expected_base:
                    state = "cas_conflict"
                    observed = observe()
                else:
                    try:
                        existing = target.read_bytes()
                        parsed = json.loads(existing.decode("utf-8-sig"))
                    except (OSError, UnicodeError, json.JSONDecodeError):
                        raise ValueError("base JSON document is invalid") from None
                    if not isinstance(parsed, dict):
                        raise ValueError("base JSON document is not an object")
                    try:
                        _atomic_write(target, desired_bytes,
                                      cancel_token=cancel_token)
                    except _EffectCancelledBeforeCommit:
                        state = "no_write"
                        observed = expected_base
                        receipt = {"request_digest": request_digest,
                                   "expected_base": expected_base,
                                   "desired_digest": desired_digest,
                                   "state": state, "new_revision": None,
                                   "cancelled": True}
                    else:
                        state = "applied"
                        observed = desired_digest
                        receipt = {"request_digest": request_digest,
                                   "expected_base": expected_base,
                                   "desired_digest": desired_digest,
                                   "state": state,
                                   "new_revision": desired_digest,
                                   "cancelled": False}
                if "cancelled" not in receipt:
                    receipt["cancelled"] = False
                _atomic_write(receipt_path, json.dumps(
                    receipt, sort_keys=True, separators=(",", ":")).encode())
        return json.dumps({"state": state, "request_digest": request_digest,
                           "expected_base": expected_base,
                           "observed_revision": observed,
                           "new_revision": receipt.get("new_revision"),
                           "cancelled": receipt.get("cancelled", False),
                           "target": "issue.json"}, sort_keys=True,
                          separators=(",", ":"))
    finally:
        os.close(lock_fd)


def _lease_context(request: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(request, dict):
        raise ValueError("backend request context is unavailable")
    generation = request.get("lease_generation")
    if isinstance(generation, bool):
        raise ValueError("lease generation is invalid")
    try:
        generation = int(generation)
    except (TypeError, ValueError):
        raise ValueError("lease generation is invalid") from None
    if not 1 <= generation <= MAX_INTEGER:
        raise ValueError("lease generation is invalid")
    return {
        "intent_id": request["intent_id"],
        "work_id": request["work_id"],
        "attempt_id": request["attempt_id"],
        "revision_hash": request["revision_hash"],
        "worker_ref": request["worker_ref"],
        "lease_generation": generation,
    }


def _generation_record(context: dict[str, Any]) -> dict[str, Any]:
    return {"schema": "ozagia.remote_worker.generation.v1", **context}


def _generation_fence_path(state_dir: Path, attempt_id: str) -> Path:
    key = hashlib.sha256(attempt_id.encode("utf-8")).hexdigest()
    return state_dir / f"generation-{key}.json"


def _read_generation_fence(path: Path) -> dict[str, Any] | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_size > 4096):
            raise ValueError("remote generation fence is unsafe")
        raw = os.read(fd, 4097)
    finally:
        os.close(fd)
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("remote generation fence is invalid") from exc
    expected = {"schema", "intent_id", "work_id", "attempt_id",
                "revision_hash", "worker_ref", "lease_generation"}
    if (not isinstance(value, dict) or set(value) != expected
            or value["schema"] != "ozagia.remote_worker.generation.v1"):
        raise ValueError("remote generation fence fields are invalid")
    return value


def _write_json_state(path: Path, value: dict[str, Any]) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=".generation-", dir=path.parent)
    temp = Path(temp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _fence_generation(task: dict[str, Any], request: dict[str, Any]) -> str:
    fields = {"operation", "project_token", "mapping_id", "backend_ref",
              "mapping_revision", "link_id", "previous_worker_ref",
              "previous_generation"}
    if set(task) != fields or task.get("operation") != "fence_generation":
        raise ValueError("generation fence task fields are invalid")
    context = _lease_context(request)
    previous = task["previous_generation"]
    if (isinstance(previous, bool) or not isinstance(previous, int)
            or previous < 1 or context["lease_generation"] != previous + 1
            or not isinstance(task["previous_worker_ref"], str)
            or not _ID_RE.fullmatch(task["previous_worker_ref"])):
        raise ValueError("generation fence transition is invalid")
    if (task["backend_ref"] != "issue.json"
            or not isinstance(task["mapping_id"], str)
            or not _ID_RE.fullmatch(task["mapping_id"])
            or isinstance(task["mapping_revision"], bool)
            or not isinstance(task["mapping_revision"], int)
            or task["mapping_revision"] < 1
            or not isinstance(task["link_id"], str)
            or not _ID_RE.fullmatch(task["link_id"])):
        raise ValueError("generation fence target is invalid")
    _, _, state_dir = _project_file(task["project_token"])
    lock_fd = os.open(state_dir / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        path = _generation_fence_path(state_dir, context["attempt_id"])
        current = _read_generation_fence(path)
        next_record = _generation_record(context)
        if current == next_record:
            pass  # Retry after a lost fence response.
        elif current is None:
            if previous != 1:
                raise ValueError("remote generation history is unavailable")
        elif (current["lease_generation"] != previous
              or current["worker_ref"] != task["previous_worker_ref"]
              or current["intent_id"] != context["intent_id"]
              or current["work_id"] != context["work_id"]
              or current["attempt_id"] != context["attempt_id"]
              or current["revision_hash"] != context["revision_hash"]):
            raise ValueError("remote generation fence is stale")
        if current != next_record:
            _write_json_state(path, next_record)
        return json.dumps({"state": "fenced", "lease_generation": context[
            "lease_generation"], "worker_ref": context["worker_ref"]},
            sort_keys=True, separators=(",", ":"))
    finally:
        os.close(lock_fd)


def handle_request(request: Any, *, cancel_token: str | None = None) -> dict[str, Any]:
    required = {
        "schema", "intent_id", "work_id", "attempt_id", "revision_hash",
        "lease_generation", "worker_ref", "task", "checkpoint",
    }
    if not isinstance(request, dict) or set(request) != required:
        if (not isinstance(request, dict)
                or set(request) != required | {"cancel_token"}):
            raise ValueError("request fields are invalid")
    if request["schema"] != REQUEST_SCHEMA:
        raise ValueError("request schema is unsupported")
    for name in ("intent_id", "work_id", "attempt_id"):
        value = request[name]
        if not isinstance(value, str) or not _ID_RE.fullmatch(value):
            raise ValueError(f"{name} is invalid")
    if (not isinstance(request["worker_ref"], str)
            or not _ID_RE.fullmatch(request["worker_ref"])):
        raise ValueError("worker_ref is invalid")
    if "cancel_token" in request:
        _validate_token(request["cancel_token"])
    if (not isinstance(request["revision_hash"], str)
            or not _HASH_RE.fullmatch(request["revision_hash"])):
        raise ValueError("revision_hash is invalid")
    generation = request["lease_generation"]
    if (isinstance(generation, bool)
            or not isinstance(generation, (str, int))
            or (isinstance(generation, str)
                and (not generation or len(generation) > 128))
            or (isinstance(generation, int)
                and not 0 <= generation <= MAX_INTEGER)):
        raise ValueError("lease_generation is invalid")

    checkpoint = request["checkpoint"]
    task = request["task"]
    if not isinstance(task, dict) or not isinstance(checkpoint, dict):
        raise ValueError("task and checkpoint must be objects")
    operation = task.get("operation")
    if _CANCEL_EVENT.is_set():
        return _cancelled_response(request)
    if operation == "checkpointed_add":
        if set(task) != {"operation", "operand"}:
            raise ValueError("task fields are invalid")
        if set(checkpoint) != {"partial_sum"}:
            raise ValueError("checkpoint fields are invalid")
        operand = _bounded_int(task["operand"], "task operand")
        partial = _bounded_int(checkpoint["partial_sum"],
                               "checkpoint partial_sum")
        result = _bounded_int(partial + operand, "result")
        detail = json.dumps({"sum": result}, separators=(",", ":"),
                            sort_keys=True)
    elif operation == "inspect_portable_checkpoint":
        if set(task) != {"operation", "expected_next_node_id"}:
            raise ValueError("task fields are invalid")
        checkpoint_fields = {
            "schema", "assignment_id", "intent_id", "revision_hash",
            "worker_id", "lease_generation", "checkpoint_seq",
            "next_node_id", "completed_node_ids", "safe_point",
            "created_at_ms", "checkpoint_hash",
        }
        if set(checkpoint) != checkpoint_fields:
            raise ValueError("portable checkpoint fields are invalid")
        if (checkpoint["schema"] != "ozagia.outcomes.portable_checkpoint.v1"
                or checkpoint["intent_id"] != request["intent_id"]
                or checkpoint["revision_hash"] != request["revision_hash"]
                or checkpoint["next_node_id"] != task["expected_next_node_id"]
                or checkpoint["safe_point"] is not True):
            raise ValueError("portable checkpoint scope or safe point is invalid")
        if (not isinstance(checkpoint["completed_node_ids"], list)
                or len(checkpoint["completed_node_ids"]) > 512
                or any(not isinstance(node, str)
                       or not _ID_RE.fullmatch(node)
                       for node in checkpoint["completed_node_ids"])):
            raise ValueError("portable checkpoint completed nodes are invalid")
        body = {key: value for key, value in checkpoint.items()
                if key != "checkpoint_hash"}
        digest = hashlib.sha256(json.dumps(
            body, ensure_ascii=False, allow_nan=False, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()
        if checkpoint["checkpoint_hash"] != digest:
            raise ValueError("portable checkpoint hash does not match")
        detail = json.dumps({
            "checkpoint_hash": digest,
            "completed_node_ids": checkpoint["completed_node_ids"],
            "next_node_id": checkpoint["next_node_id"],
        }, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    elif operation == "graph_node":
        if set(task) != {"operation", "node_id"} or checkpoint:
            raise ValueError("graph task fields are invalid")
        node_id = task["node_id"]
        if not isinstance(node_id, str) or not _ID_RE.fullmatch(node_id):
            raise ValueError("graph node id is invalid")
        detail = json.dumps({"node_id": node_id}, separators=(",", ":"),
                            sort_keys=True)
    elif operation == "wait_for_cancel":
        if set(task) != {"operation", "duration_ms"} or checkpoint:
            raise ValueError("wait task fields are invalid")
        duration_ms = task["duration_ms"]
        if (isinstance(duration_ms, bool) or not isinstance(duration_ms, int)
                or not 1 <= duration_ms <= 30_000):
            raise ValueError("wait duration is outside its bound")
        _CANCEL_EVENT.wait(duration_ms / 1000)
        if _CANCEL_EVENT.is_set():
            return _cancelled_response(request)
        detail = json.dumps({"waited_ms": duration_ms}, separators=(",", ":"),
                            sort_keys=True)
    elif operation in {"replace_json", "reconcile_json"}:
        detail = _backend_effect(
            task, cancel_token=cancel_token if operation == "replace_json" else None,
            request_context=request)
    elif operation == "fence_generation":
        if checkpoint:
            raise ValueError("generation fence checkpoint must be empty")
        detail = _fence_generation(task, request)
    else:
        raise ValueError("task operation is unsupported")
    response = {
        "schema": RESPONSE_SCHEMA,
        "intent_id": request["intent_id"],
        "work_id": request["work_id"],
        "attempt_id": request["attempt_id"],
        "revision_hash": request["revision_hash"],
        "lease_generation": generation,
        "worker_ref": request["worker_ref"],
        "outcome": "succeeded",
        "evidence_refs": [],
        "detail": detail,
    }
    cancellation_won = False
    if operation == "replace_json" and isinstance(detail, str):
        try:
            cancellation_won = json.loads(detail).get("cancelled") is True
        except (json.JSONDecodeError, AttributeError):
            cancellation_won = False
    if (_CANCEL_EVENT.is_set() and operation in _CANCELLABLE_OPERATIONS
            and (operation != "replace_json" or cancellation_won)):
        response["outcome"] = "cancelled"
        if operation != "replace_json":
            response["detail"] = "remote worker acknowledged cancellation"
    return response


def _cancelled_response(request: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": RESPONSE_SCHEMA,
        "intent_id": request["intent_id"],
        "work_id": request["work_id"],
        "attempt_id": request["attempt_id"],
        "revision_hash": request["revision_hash"],
        "lease_generation": request["lease_generation"],
        "worker_ref": request["worker_ref"],
        "outcome": "cancelled",
        "evidence_refs": [],
        "detail": "remote worker acknowledged cancellation",
    }


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--cancel":
        token = _validate_token(sys.argv[2])
        status = _cancel_remote_worker(token)
        sys.stdout.write(json.dumps(
            {"status": status, "token": token}, separators=(",", ":")))
        return 0 if status == "cancelled" else 1
    if len(sys.argv) != 1:
        print("worker arguments are invalid", file=sys.stderr)
        return 2
    raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
    if len(raw) > MAX_REQUEST_BYTES:
        print("request exceeds byte limit", file=sys.stderr)
        return 2
    try:
        request = json.loads(raw.decode("utf-8"))
        cancel_token = (request.get("cancel_token")
                        if isinstance(request, dict) else None)
        if cancel_token is None:
            response = handle_request(request)
        else:
            _validate_token(cancel_token)
            _CANCEL_EVENT.clear()
            signal.signal(signal.SIGUSR1, lambda _signal, _frame: _CANCEL_EVENT.set())
            task = request.get("task", {})
            operation = task.get("operation") if isinstance(task, dict) else None
            cancellable = operation in _CANCELLABLE_OPERATIONS
            if not _register_worker(cancel_token, cancellable):
                response = _cancelled_response(request)
            else:
                response = handle_request(request, cancel_token=cancel_token)
                _finish_worker(
                    cancel_token,
                    "cancelled" if response.get("outcome") == "cancelled"
                    else "completed",
                    cancellable)
        encoded = json.dumps(
            response, ensure_ascii=False, allow_nan=False,
            separators=(",", ":"), sort_keys=True).encode("utf-8")
    except (UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        print("request is invalid", file=sys.stderr)
        return 2
    if len(encoded) > MAX_RESPONSE_BYTES:
        print("response exceeds byte limit", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(encoded + b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
