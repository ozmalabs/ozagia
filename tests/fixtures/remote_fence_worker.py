"""Temporary SSH conformance worker for a fixed /tmp target-fence sandbox.

This is a test fixture, not a project edit adapter. It can only touch the
fixed ``sandbox/target.txt`` and sidecar files adjacent to its staged copy.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from typing import Any

MAX_REQUEST = 8192
MAX_RESPONSE = 4096
_STAGE_RE = re.compile(r"/tmp/ozagia-worker-[A-Za-z0-9_-]{8,64}\Z")
_HASH_RE = re.compile(r"[0-9a-f]{64}\Z")


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _read_state(state_path: Path, target_path: Path) -> tuple[int, str]:
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or set(state) != {"generation", "sha256"}:
        raise ValueError("fence state is malformed")
    generation, digest = state["generation"], state["sha256"]
    if (isinstance(generation, bool) or not isinstance(generation, int)
            or generation < 1 or not isinstance(digest, str)
            or not _HASH_RE.fullmatch(digest)):
        raise ValueError("fence state values are invalid")
    body = target_path.read_bytes()
    actual = hashlib.sha256(body).hexdigest()
    if actual != digest:
        raise ValueError("target and fence state disagree")
    return generation, digest


def handle(request: Any) -> dict[str, Any]:
    if not isinstance(request, dict) or "operation" not in request:
        raise ValueError("request is invalid")
    stage = Path(__file__).absolute().parent
    if not _STAGE_RE.fullmatch(str(stage)) or stage.is_symlink():
        raise ValueError("worker staging directory is invalid")
    root = stage / "sandbox"
    if (not root.is_dir() or root.is_symlink()
            or stat.S_IMODE(stage.stat().st_mode) != 0o700
            or stat.S_IMODE(root.stat().st_mode) != 0o700):
        raise ValueError("sandbox root is missing or invalid")
    target_path = root / "target.txt"
    state_path = root / "fence.json"
    lock_path = root / "fence.lock"
    if any(path.is_symlink() for path in (target_path, state_path, lock_path)):
        raise ValueError("sandbox files cannot be symlinks")
    operation = request["operation"]

    with lock_path.open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if operation == "initialize":
            if set(request) != {"operation", "content"}:
                raise ValueError("initialize fields are invalid")
            if target_path.exists() or state_path.exists():
                raise ValueError("sandbox is already initialized")
            content = request["content"]
            if not isinstance(content, str) or len(content.encode("utf-8")) > 1024:
                raise ValueError("initial content is invalid")
            body = content.encode("utf-8")
            digest = hashlib.sha256(body).hexdigest()
            _atomic_write(target_path, body)
            _atomic_write(state_path, _json_bytes({"generation": 1,
                                                   "sha256": digest}))
            return {"ok": True, "generation": 1, "sha256": digest}

        generation, digest = _read_state(state_path, target_path)
        if operation == "advance":
            if set(request) != {"operation", "expected_generation"}:
                raise ValueError("advance fields are invalid")
            expected = request["expected_generation"]
            if isinstance(expected, bool) or not isinstance(expected, int):
                raise ValueError("expected generation is invalid")
            if expected != generation:
                raise ValueError("generation compare-and-swap failed")
            generation += 1
            _atomic_write(state_path, _json_bytes({"generation": generation,
                                                   "sha256": digest}))
            return {"ok": True, "generation": generation, "sha256": digest}

        if operation == "replace":
            if set(request) != {"operation", "generation", "base_sha256",
                                "content"}:
                raise ValueError("replace fields are invalid")
            expected_generation = request["generation"]
            base_sha256 = request["base_sha256"]
            content = request["content"]
            if (isinstance(expected_generation, bool)
                    or not isinstance(expected_generation, int)
                    or expected_generation != generation):
                raise ValueError("stale generation")
            if (not isinstance(base_sha256, str)
                    or not _HASH_RE.fullmatch(base_sha256)
                    or base_sha256 != digest):
                raise ValueError("base hash conflict")
            if not isinstance(content, str) or len(content.encode("utf-8")) > 1024:
                raise ValueError("replacement content is invalid")
            body = content.encode("utf-8")
            new_digest = hashlib.sha256(body).hexdigest()
            _atomic_write(target_path, body)
            _atomic_write(state_path, _json_bytes({
                "generation": generation, "sha256": new_digest}))
            return {"ok": True, "generation": generation,
                    "sha256": new_digest}

        if operation == "inspect":
            if set(request) != {"operation"}:
                raise ValueError("inspect fields are invalid")
            return {"ok": True, "generation": generation,
                    "sha256": digest,
                    "content": target_path.read_text(encoding="utf-8")}

        raise ValueError("operation is not allowlisted")


def main() -> int:
    raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
    if len(raw) > MAX_REQUEST:
        print("request exceeds byte bound", file=sys.stderr)
        return 2
    try:
        request = json.loads(raw.decode("utf-8"))
        response = handle(request)
        encoded = _json_bytes(response)
        if len(encoded) > MAX_RESPONSE:
            raise ValueError("response exceeds byte bound")
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        print("fence request refused", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(encoded + b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
