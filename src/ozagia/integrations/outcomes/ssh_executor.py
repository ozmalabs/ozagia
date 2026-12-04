"""Bounded SSH transport for an explicit, non-authoritative worker executor.

The coordinator keeps the outcomes journal and all gate/effect writes. A
request is JSON on SSH stdin; the remote command is fixed and carries no task
data. The response is bounded, typed and tied to the dispatched attempt,
revision and lease generation. Transport failures are exceptions so
``run_once`` records uncertainty instead of success.
"""

from __future__ import annotations

import json
import os
import re
import selectors
import secrets
import signal
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from ozagia.core.outcomes.worker import WorkerResult

REQUEST_SCHEMA = "ozagia.remote_worker.request.v1"
RESPONSE_SCHEMA = "ozagia.remote_worker.response.v1"
MAX_REQUEST_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 64 * 1024
MAX_TIMEOUT_S = 300.0

_TARGET_RE = re.compile(
    r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?"
    r"(?:[A-Za-z0-9][A-Za-z0-9_.:-]{0,252})\Z")
_REMOTE_PROGRAM_RE = re.compile(
    r"/tmp/ozagia-worker-[A-Za-z0-9_-]{8,64}/worker\.py\Z")
_HASH_RE = re.compile(r"[0-9a-f]{64}\Z")
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}\Z")
_OUTCOMES = frozenset({"succeeded", "failed", "cancelled", "uncertain"})


class SSHExecutorError(RuntimeError):
    """SSH request failed or did not return a matching typed result."""


def _json_bytes(value: Any, label: str, limit: int) -> bytes:
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, allow_nan=False,
            separators=(",", ":"), sort_keys=True).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise SSHExecutorError(f"{label} is not bounded JSON data") from exc
    if len(encoded) > limit:
        raise SSHExecutorError(f"{label} exceeds {limit} bytes")
    return encoded


def _attempt_identity(
        attempt: Mapping[str, Any], configured_worker_ref: str | None = None
        ) -> dict[str, Any]:
    required = ("intent_id", "work_id", "attempt_id", "revision_hash",
                "lease_generation", "worker_ref")
    identity: dict[str, Any] = {}
    for name in required:
        value = attempt.get(name)
        if name == "worker_ref" and value is None:
            value = configured_worker_ref
        if name == "revision_hash":
            if not isinstance(value, str) or not _HASH_RE.fullmatch(value):
                raise SSHExecutorError("attempt revision_hash is invalid")
        elif name == "lease_generation":
            if (isinstance(value, bool)
                    or not isinstance(value, (str, int))
                    or (isinstance(value, str)
                        and (not value or len(value) > 128))
                    or (isinstance(value, int) and value < 0)):
                raise SSHExecutorError("attempt lease_generation is invalid")
        elif not isinstance(value, str) or not value or len(value) > 256:
            raise SSHExecutorError(f"attempt {name} is invalid")
        identity[name] = value
    return identity


@dataclass(frozen=True)
class SSHExecutor:
    """Call a configured remote worker with a scoped task and checkpoint.

    ``task_for_attempt`` is local coordinator code and must return only the
    data intended for remote processing. It does not gain access to the
    journal, effect adapter or approval APIs. ``checkpoint_for_attempt`` can
    select an explicit checkpoint; otherwise a replacement attempt's
    ``portable_checkpoint`` is forwarded, or an empty object for new work.
    """

    target: str
    remote_program: str
    task_for_attempt: Callable[[Mapping[str, Any]], Mapping[str, Any]]
    checkpoint_for_attempt: (
        Callable[[Mapping[str, Any]], Mapping[str, Any]] | None
    ) = None
    timeout_s: float = 30.0
    max_request_bytes: int = MAX_REQUEST_BYTES
    max_response_bytes: int = MAX_RESPONSE_BYTES
    ssh_executable: str = "ssh"
    worker_ref: str | None = None

    def __post_init__(self) -> None:
        if not _TARGET_RE.fullmatch(self.target):
            raise SSHExecutorError("SSH target has unsupported characters")
        if not _REMOTE_PROGRAM_RE.fullmatch(self.remote_program):
            raise SSHExecutorError("remote program must be a scoped /tmp worker path")
        if not callable(self.task_for_attempt):
            raise SSHExecutorError("task_for_attempt must be callable")
        if (self.checkpoint_for_attempt is not None
                and not callable(self.checkpoint_for_attempt)):
            raise SSHExecutorError("checkpoint_for_attempt must be callable")
        if (isinstance(self.timeout_s, bool)
                or not isinstance(self.timeout_s, (int, float))
                or not 0 < self.timeout_s <= MAX_TIMEOUT_S):
            raise SSHExecutorError("timeout_s must be >0 and <=300")
        if (isinstance(self.max_request_bytes, bool)
                or not isinstance(self.max_request_bytes, int)
                or not 1 <= self.max_request_bytes <= MAX_REQUEST_BYTES):
            raise SSHExecutorError("max_request_bytes is outside its supported bound")
        if (isinstance(self.max_response_bytes, bool)
                or not isinstance(self.max_response_bytes, int)
                or not 1 <= self.max_response_bytes <= MAX_RESPONSE_BYTES):
            raise SSHExecutorError("max_response_bytes is outside its supported bound")
        if (not isinstance(self.ssh_executable, str) or not self.ssh_executable
                or "\x00" in self.ssh_executable):
            raise SSHExecutorError("ssh_executable is invalid")
        if (self.worker_ref is not None
                and (not isinstance(self.worker_ref, str)
                     or not _ID_RE.fullmatch(self.worker_ref))):
            raise SSHExecutorError("worker_ref is invalid")

    def __call__(self, attempt: dict[str, Any]) -> WorkerResult:
        if not isinstance(attempt, Mapping):
            raise SSHExecutorError("attempt context must be a mapping")
        identity = _attempt_identity(attempt, self.worker_ref)
        task = self.task_for_attempt(attempt)
        if not isinstance(task, Mapping):
            raise SSHExecutorError("remote task must be a mapping")
        if self.checkpoint_for_attempt is None:
            checkpoint = attempt.get("portable_checkpoint", {})
        else:
            checkpoint = self.checkpoint_for_attempt(attempt)
        if not isinstance(checkpoint, Mapping):
            raise SSHExecutorError("remote checkpoint must be a mapping")
        request = {
            "schema": REQUEST_SCHEMA,
            **identity,
            # This per-attempt nonce is only remote process-control metadata;
            # the authoritative workflow state remains in the coordinator.
            "cancel_token": secrets.token_hex(16),
            "task": dict(task),
            "checkpoint": dict(checkpoint),
        }
        request_bytes = _json_bytes(
            request, "remote request", self.max_request_bytes)
        remote_command = f"python3 -I -S {self.remote_program}"
        cancel_token = request["cancel_token"]
        command = [
            self.ssh_executable, "-T",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-o", "ClearAllForwardings=yes",
            "-o", "PermitLocalCommand=no",
            "-o", "RequestTTY=no",
            "-o", "ConnectTimeout=5",
            "--", self.target, remote_command,
        ]
        cancel_event = attempt.get("cancel_event")
        (stdout, stderr, returncode, cancellation_acknowledged,
         timeout_stopped) = _bounded_process(
            command, request_bytes, timeout_s=float(self.timeout_s),
            max_output_bytes=self.max_response_bytes,
            cancel_event=cancel_event,
            cancel_command=[
                self.ssh_executable, "-T",
                "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=yes",
                "-o", "ClearAllForwardings=yes",
                "-o", "PermitLocalCommand=no",
                "-o", "RequestTTY=no",
                "-o", "ConnectTimeout=5",
                "--", self.target,
                f"python3 -I -S {self.remote_program} --cancel {cancel_token}",
            ], cancel_token=cancel_token)
        if returncode != 0:
            # Do not reflect remote stderr into journals or user-facing output.
            raise SSHExecutorError("SSH worker disconnected or returned nonzero")
        if stderr:
            raise SSHExecutorError("SSH worker returned unexpected stderr")
        response = _decode_response(stdout, identity)
        if cancellation_acknowledged and response["outcome"] != "cancelled":
            raise SSHExecutorError(
                "remote cancellation acknowledgment did not match its result")
        if timeout_stopped:
            return WorkerResult(
                "failed", tuple(response["evidence_refs"]),
                "remote worker timed out and acknowledged stop")
        return WorkerResult(
            response["outcome"], tuple(response["evidence_refs"]),
            response["detail"])


def _decode_response(raw: bytes, identity: Mapping[str, Any]) -> dict[str, Any]:
    try:
        response = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SSHExecutorError("SSH worker returned malformed JSON") from exc
    required = {
        "schema", "intent_id", "work_id", "attempt_id", "revision_hash",
        "lease_generation", "worker_ref", "outcome", "evidence_refs",
        "detail",
    }
    if not isinstance(response, dict) or set(response) != required:
        raise SSHExecutorError("SSH worker response fields are invalid")
    if response["schema"] != RESPONSE_SCHEMA:
        raise SSHExecutorError("SSH worker response schema is unsupported")
    for key, expected in identity.items():
        if response.get(key) != expected:
            raise SSHExecutorError(f"SSH worker {key} does not match the attempt")
    if (not isinstance(response["outcome"], str)
            or response["outcome"] not in _OUTCOMES):
        raise SSHExecutorError("SSH worker outcome is unsupported")
    refs = response["evidence_refs"]
    if (not isinstance(refs, list) or len(refs) > 64
            or any(not isinstance(ref, str) or not ref or len(ref) > 512
                   for ref in refs)):
        raise SSHExecutorError("SSH worker evidence_refs are invalid")
    detail = response["detail"]
    if detail is not None and (not isinstance(detail, str) or len(detail) > 4096):
        raise SSHExecutorError("SSH worker detail is invalid")
    return response


def _bounded_process(
        command: list[str], input_bytes: bytes, *, timeout_s: float,
        max_output_bytes: int, cancel_event: Any = None,
        cancel_command: list[str] | None = None,
        cancel_token: str | None = None,
) -> tuple[bytes, bytes, int, bool, bool]:
    """Run SSH with bounded pipe reads, a deadline and cooperative stop."""
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, bufsize=0,
            start_new_session=(os.name == "posix"))
    except OSError as exc:
        raise SSHExecutorError("could not start SSH worker") from exc
    assert process.stdin is not None
    assert process.stdout is not None
    assert process.stderr is not None
    selector = selectors.DefaultSelector()
    stdin_fd = process.stdin.fileno()
    stdout_fd = process.stdout.fileno()
    stderr_fd = process.stderr.fileno()
    for fd in (stdin_fd, stdout_fd, stderr_fd):
        os.set_blocking(fd, False)
    selector.register(process.stdout, selectors.EVENT_READ, "stdout")
    selector.register(process.stderr, selectors.EVENT_READ, "stderr")
    view = memoryview(input_bytes)
    written = 0
    if view:
        selector.register(process.stdin, selectors.EVENT_WRITE, "stdin")
    else:
        process.stdin.close()
    stdout = bytearray()
    stderr = bytearray()
    deadline = time.monotonic() + timeout_s
    cancellation_requested = False
    cancellation_acknowledged = False
    timeout_stopped = False
    try:
        while selector.get_map() or process.poll() is None:
            cancelled = cancel_event is not None and cancel_event.is_set()
            timed_out = time.monotonic() >= deadline
            if (cancelled or timed_out) and not cancellation_requested:
                cancellation_requested = True
                cancel_status: str | None = None
                if cancel_command is not None and cancel_token is not None:
                    cancel_status = _request_remote_cancel(
                        cancel_command, cancel_token, timeout_s=5.0)
                    cancellation_acknowledged = cancel_status == "cancelled"
                timeout_stopped = timed_out and cancel_status != "completed"
                if cancel_status == "completed":
                    # The worker crossed its atomic point of effect before
                    # cancellation acquired the shared control lock. Let its
                    # original response carry the applied receipt.
                    deadline = time.monotonic() + 5.0
                elif not cancellation_acknowledged:
                    _terminate(process)
                    if cancelled:
                        raise SSHExecutorError(
                            "remote worker cancellation was not acknowledged")
                    raise SSHExecutorError(
                        "SSH worker timed out; remote cancellation was not acknowledged")
                # Give the acknowledged worker a bounded interval to return its
                # typed terminal response over the original SSH session.
                deadline = time.monotonic() + 5.0
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _terminate(process)
                raise SSHExecutorError(
                    "remote worker acknowledged cancellation but returned no response")
            events = selector.select(min(remaining, 0.1))
            if not events and not selector.get_map() and process.poll() is None:
                time.sleep(min(0.01, remaining))
            for key, _mask in events:
                kind = key.data
                if kind == "stdin":
                    try:
                        written += os.write(stdin_fd, view[written:written + 16_384])
                    except BrokenPipeError as exc:
                        _terminate(process)
                        raise SSHExecutorError(
                            "SSH worker closed its request stream") from exc
                    if written >= len(view):
                        selector.unregister(process.stdin)
                        process.stdin.close()
                    continue
                target = stdout if kind == "stdout" else stderr
                try:
                    chunk = os.read(key.fd, 16_384)
                except BlockingIOError:
                    continue
                if not chunk:
                    selector.unregister(key.fileobj)
                    key.fileobj.close()
                    continue
                target.extend(chunk)
                if len(stdout) + len(stderr) > max_output_bytes:
                    _terminate(process)
                    raise SSHExecutorError("SSH worker response exceeded its byte limit")
        try:
            returncode = process.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired as exc:
            _terminate(process)
            raise SSHExecutorError("SSH worker timed out") from exc
        return (bytes(stdout), bytes(stderr), returncode,
                cancellation_acknowledged, timeout_stopped)
    finally:
        selector.close()
        for stream in (process.stdin, process.stdout, process.stderr):
            if not stream.closed:
                stream.close()
        if process.poll() is None:
            _terminate(process)


def _request_remote_cancel(command: list[str], token: str, *, timeout_s: float
                           ) -> str | None:
    """Return the worker's lock-linearized terminal state, if confirmed."""
    try:
        stdout, stderr, returncode, _ack, _timeout = _bounded_process(
            command, b"", timeout_s=timeout_s, max_output_bytes=4096)
    except SSHExecutorError:
        return None
    if returncode not in {0, 1} or stderr:
        return None
    try:
        result = json.loads(stdout.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return None
    if (isinstance(result, dict) and set(result) == {"status", "token"}
            and result.get("token") == token
            and result.get("status") in {"cancelled", "completed"}):
        return result["status"]
    return None


def _terminate(process: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
    except (OSError, ProcessLookupError):
        pass
    try:
        process.wait(timeout=0.25)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except (OSError, ProcessLookupError):
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass


__all__ = ["SSHExecutor", "SSHExecutorError", "REQUEST_SCHEMA",
           "RESPONSE_SCHEMA", "MAX_REQUEST_BYTES", "MAX_RESPONSE_BYTES"]
