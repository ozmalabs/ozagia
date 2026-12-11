"""Run requests waiting for an approver, stored in the owner state directory.

When a project's run policy sets ``approval: approver``, a person below the
approver role sends a request here instead of starting the run. An approver
other than the requester decides it at the policy's level. Approval moves the
request through ``approving`` to ``approved`` (or ``unconfirmed`` when the
agent service may have taken the run). Requests expire after EXPIRY_MS. The
requester may cancel a pending request.

The file is ``<owner state>/access/agent_run_requests.json``. Like the session
map it is private, replaced atomically, and changed only inside a process lock
plus an ``flock`` on a sibling file. A lock that cannot be taken within
LOCK_WAIT_S is refused, not waited for. The request text is stored here
because approvers read it; it is never written to the audit log.

Bounds, so that no one principal can fill the store:

- A requester has at most MAX_PENDING_PER_REQUESTER pending requests.
- A requester may create a request only ``recent_limit`` times per window
  (the caller passes the submit limits).
- Every transaction settles overdue rows: a pending request past its expiry
  becomes ``expired``, and an ``approving`` row older than APPROVING_STALE_MS
  becomes ``unconfirmed``. Settled rows are evictable.
- Creating a request evicts the oldest closed request until the count and the
  stored bytes fit under MAX_BYTES less WRITE_RESERVE_BYTES. The reserve is
  what lets decide, reject and cancel always write: a close adds only a few
  hundred bytes to a row, and the store has at most MAX_REQUESTS rows.

Standard library only.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import stat
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

SCHEMA = "ozagia.agent_run_requests.v1"
EXPIRY_MS = 24 * 3600 * 1000
IDEMPOTENCY_TTL_MS = 600 * 1000
APPROVING_STALE_MS = 2 * 60 * 1000
MAX_REQUESTS = 500
MAX_PENDING_PER_REQUESTER = 5
MAX_BYTES = 16 * 1024 * 1024
WRITE_RESERVE_BYTES = 1024 * 1024
ROW_MAX_BYTES = 64 * 1024
LOCK_WAIT_S = 2.0
LOCK_NAME = ".agent_run_requests.lock"
FILE_NAME = "agent_run_requests.json"

PENDING = "pending"
APPROVING = "approving"
APPROVED = "approved"
REJECTED = "rejected"
EXPIRED = "expired"
CANCELLED = "cancelled"
# The requester lost the role the request needed before it was approved.
REVOKED = "revoked"
# The service may or may not have taken the run after an approval (for
# example it timed out). The run is recorded against the requester, and the
# request is closed so a second approval cannot start a second run.
UNCONFIRMED = "unconfirmed"
TERMINAL = frozenset({APPROVED, REJECTED, EXPIRED, CANCELLED, UNCONFIRMED, REVOKED})
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class StoreError(Exception):
    """A refusal or an unavailable store, with an HTTP status and a stable code."""

    def __init__(self, status: int, code: str, message: str, *, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


def _empty() -> dict[str, Any]:
    return {"schema": SCHEMA, "requests": {}}


def effective_status(record: dict[str, Any], now: int) -> str:
    """The status a row has now: overdue pending rows read as expired, stale approvals as unconfirmed."""
    status = record["status"]
    if status == PENDING and now >= record["expires_at"]:
        return EXPIRED
    if status == APPROVING and now - record["approving_at"] >= APPROVING_STALE_MS:
        return UNCONFIRMED
    return status


def settle(data: dict[str, Any], now: int) -> bool:
    """Write the effective status of every overdue row into the record. Returns whether anything changed."""
    changed = False
    for row in data["requests"].values():
        status = effective_status(row, now)
        if status == row["status"]:
            continue
        row["status"] = status
        if status == UNCONFIRMED:
            row["decided_by"] = row.get("approving_by")
            row["decided_at"] = now
        changed = True
    return changed


def size_of(row: dict[str, Any]) -> int:
    """The bytes a row takes in the stored file (JSON with raw UTF-8, as written)."""
    return len(json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


@contextlib.contextmanager
def file_lock(directory: Path, name: str, thread_lock: threading.Lock, *, code: str,
              message: str) -> Iterator[None]:
    """Hold a process lock and an ``flock``, waiting at most LOCK_WAIT_S for either."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    deadline = time.monotonic() + LOCK_WAIT_S
    if not thread_lock.acquire(timeout=LOCK_WAIT_S):
        raise StoreError(503, code, message)
    try:
        fd = os.open(directory / name, os.O_CREAT | os.O_RDWR | _NOFOLLOW, 0o600)
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise StoreError(503, code, message) from None
                    time.sleep(0.02)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    finally:
        thread_lock.release()


def read_private_json(path: Path, *, schema: str, code: str, max_bytes: int) -> dict[str, Any]:
    """Read a private JSON file with the given schema. A missing file is empty."""
    try:
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW)
    except FileNotFoundError:
        return _empty() if schema == SCHEMA else {}
    except OSError as exc:
        raise StoreError(503, code, "the run request record cannot be read") from exc
    try:
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise StoreError(503, code, "the run request record must be a private file")
            raw = handle.read(max_bytes + 1)
    except OSError as exc:
        raise StoreError(503, code, "the run request record cannot be read") from exc
    if len(raw) > max_bytes:
        raise StoreError(503, code, "the run request record is too large")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise StoreError(503, code, "the run request record is not valid JSON") from exc
    if not isinstance(data, dict) or data.get("schema") != schema:
        raise StoreError(503, code, "the run request record has an unknown schema")
    return data


def write_private_json(path: Path, data: dict[str, Any], *, code: str, max_bytes: int,
                       prefix: str) -> None:
    body = (json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(body) > max_bytes:
        raise StoreError(503, code, "the run request record is full")
    fd, tmp = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(body)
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


class _Txn:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.dirty = False

    def commit(self) -> None:
        self.dirty = True


class RequestStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._thread_lock = threading.Lock()

    def read(self) -> dict[str, Any]:
        data = read_private_json(self.path, schema=SCHEMA, code="run_requests_unavailable",
                                 max_bytes=MAX_BYTES)
        if not isinstance(data.get("requests"), dict):
            raise StoreError(503, "run_requests_unavailable", "the run request record is malformed")
        return data

    @contextlib.contextmanager
    def transaction(self, now: int) -> Iterator[_Txn]:
        """Change the record under the locks. Overdue rows are settled first, whatever the caller does."""
        with file_lock(self.path.parent, LOCK_NAME, self._thread_lock,
                       code="run_requests_unavailable",
                       message="the run request record is busy; try again shortly"):
            txn = _Txn(self.read())
            if settle(txn.data, now):
                txn.commit()
            try:
                yield txn
            except BaseException:
                if txn.dirty:
                    with contextlib.suppress(StoreError, OSError):
                        self._write(txn.data)
                raise
            else:
                if txn.dirty:
                    self._write(txn.data)

    def _write(self, data: dict[str, Any]) -> None:
        write_private_json(self.path, data, code="run_requests_unavailable", max_bytes=MAX_BYTES,
                           prefix=".agent_run_requests.")


def new_id() -> str:
    return uuid.uuid4().hex


def create(data: dict[str, Any], *, record: dict[str, Any], requester_key: str, key_sha: str,
           text_sha: str, now: int, max_pending: int, recent_limit: int,
           window_ms: int) -> tuple[dict[str, Any], bool]:
    """Add a pending request, or return the one an earlier attempt with the same key created.

    Returns ``(record, duplicate)``. The caller checks that a duplicate has the
    same text. A requester over ``max_pending`` pending requests, or over
    ``recent_limit`` requests in ``window_ms``, is refused with 429. A full store
    evicts its oldest closed request until the new row fits; when no request is
    closed the store refuses.
    """
    requests = data["requests"]
    for existing in requests.values():
        if (existing.get("requester_key") == requester_key and existing.get("key") == key_sha
                and now - existing["created_at"] <= IDEMPOTENCY_TTL_MS):
            return existing, True
    mine = [item for item in requests.values() if item.get("requester_key") == requester_key]
    if sum(1 for item in mine if effective_status(item, now) == PENDING) >= max_pending:
        raise StoreError(429, "too_many_pending_requests",
                         f"you already have {max_pending} requests waiting; wait for a decision or cancel one")
    recent = [item["created_at"] for item in mine if now - item["created_at"] < window_ms]
    if len(recent) >= recent_limit:
        retry = max(1, int((min(recent) + window_ms - now) / 1000) + 1)
        raise StoreError(429, "rate_limited", "too many run requests; try again later",
                         headers={"Retry-After": str(retry)})
    row = {**record, "id": new_id(), "requester_key": requester_key, "key": key_sha,
           "text_sha256": text_sha, "created_at": now, "expires_at": now + EXPIRY_MS,
           "status": PENDING, "decided_by": None, "decided_at": None, "run_session": None,
           "approving_at": None, "approving_by": None}
    size = size_of(row)
    if size > ROW_MAX_BYTES:
        raise StoreError(400, "invalid_run_request", "the request is too large to store")
    total = sum(size_of(item) for item in requests.values())
    while len(requests) >= MAX_REQUESTS or total + size > MAX_BYTES - WRITE_RESERVE_BYTES:
        closed = [item for item in requests.values() if item["status"] in TERMINAL]
        if not closed:
            raise StoreError(503, "run_requests_full", "too many run requests are waiting; try again later")
        victim = min(closed, key=lambda item: item["created_at"])
        total -= size_of(victim)
        del requests[victim["id"]]
    requests[row["id"]] = row
    return row, False


__all__ = [
    "APPROVED", "APPROVING", "CANCELLED", "EXPIRED", "EXPIRY_MS", "PENDING", "REJECTED", "REVOKED",
    "SCHEMA", "StoreError", "RequestStore", "TERMINAL", "UNCONFIRMED", "create", "effective_status",
    "new_id", "settle", "size_of",
]
