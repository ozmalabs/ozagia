"""One-shot, effect-free local inference fallback.

The public runner is pinned to the local HyperQwen alias and loopback route.
Its private resolver seam exists so tests can bind a temporary loopback server;
callers cannot provide an endpoint through the public API.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import socket
import stat
import time
from threading import Event, Lock, Timer
from typing import Any, Callable
from urllib.parse import urlsplit
import uuid

from .errors import (OutcomeNotFoundError, OutcomeStaleError,
                     OutcomeTransitionError, OutcomeValidationError)
from .store import OutcomeStore

MODEL_ALIAS = "qwen3.8-27b"
ENDPOINT_REF = "local:hyperqwen"
LOCAL_BASE_URL = "http://127.0.0.1:18020/v1"
HYPERQWEN_API_KEY_PATH = Path.home() / ".config/opencode/hyperqwen-api-key"
MAX_INPUT_BYTES = 256 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024
MAX_RESPONSE_OVERHEAD_BYTES = 64 * 1024
_READ_CHUNK = 16 * 1024


class _DeadlineHTTPConnection(http.client.HTTPConnection):
    """HTTP connection that closes immediately if its absolute deadline fired."""

    def __init__(self, host: str, port: int, *, timeout: float,
                 expired: Event) -> None:
        super().__init__(host, port, timeout=timeout)
        self._deadline_expired = expired

    def connect(self) -> None:
        super().connect()
        if self._deadline_expired.is_set():
            self.close()
            raise TimeoutError("inference request deadline expired")


def _resolve_local_endpoint(model_ref: str) -> str:
    if model_ref != MODEL_ALIAS:
        raise OutcomeValidationError("inference model alias is not permitted")
    return LOCAL_BASE_URL


def _require_live(live: bool) -> None:
    if live is not True or os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        raise OutcomeValidationError(
            "local model calls require live=True and OZAGIA_EVAL_LIVE=1")


def _load_api_key() -> str:
    try:
        if HYPERQWEN_API_KEY_PATH.is_symlink():
            raise ValueError("key file cannot be a symlink")
        metadata = HYPERQWEN_API_KEY_PATH.stat()
        if (not stat.S_ISREG(metadata.st_mode)
                or stat.S_IMODE(metadata.st_mode) & 0o077):
            raise ValueError("key file permissions are too broad")
        if (hasattr(os, "getuid") and metadata.st_uid != os.getuid()):
            raise ValueError("key file is not owned by this user")
        key = HYPERQWEN_API_KEY_PATH.read_text(encoding="utf-8").strip()
        if not key:
            raise ValueError("key is empty")
        return key
    except (OSError, ValueError):
        # Never include a path or key value in errors or logs.
        raise OutcomeValidationError(
            "local inference API key is unavailable or not private") from None


def _check_endpoint(url: str) -> tuple[str, int, str]:
    parts = urlsplit(url)
    if (parts.scheme != "http" or parts.hostname != "127.0.0.1"
            or parts.port is None or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment):
        raise OutcomeValidationError("inference endpoint must be a loopback HTTP URL")
    path = parts.path.rstrip("/")
    if not path.endswith("/v1"):
        raise OutcomeValidationError("inference endpoint must end in /v1")
    return parts.hostname, parts.port, path + "/chat/completions"


def _proposal_path(store: OutcomeStore, content: bytes, digest: str) -> str:
    relative = Path("proposals") / "sha256" / f"{digest}.txt"
    directory = store.directory / relative.parent
    directory.mkdir(parents=True, exist_ok=True)
    if not directory.resolve().is_relative_to(store.directory):
        raise OutcomeStaleError("proposal directory escaped the outcomes store")
    destination = store.directory / relative
    try:
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if destination.is_symlink() or not destination.resolve().is_relative_to(
                store.directory):
            raise OutcomeStaleError("proposal path escaped the outcomes store")
        existing = destination.read_bytes()
        if hashlib.sha256(existing).hexdigest() != digest or existing != content:
            raise OutcomeStaleError("content-addressed inference proposal is corrupt")
    else:
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            try:
                destination.unlink()
            except OSError:
                pass
            raise
    return relative.as_posix()


def _uncertain(store: OutcomeStore, intent_id: str, authorization_id: str,
               *, http_status: int | None = None) -> dict[str, Any]:
    state = store.materialize()
    current = state.inference_receipts.get(authorization_id)
    if current is not None:
        return {"status": current.payload["status"],
                "receipt_ref": current.record_id,
                "proposal_ref": None, "duplicate": True}
    receipt = store.record_inference_receipt(
        intent_id, authorization_id, status="uncertain", tokens_used=0,
        http_status=http_status)
    return {"status": "uncertain", "receipt_ref": receipt["record_id"],
            "proposal_ref": None, "duplicate": receipt["duplicate"]}


def _run_with_resolver(
        store: OutcomeStore, intent_id: str, authorization_id: str,
        prompt: str, *, endpoint_resolver: Callable[[str], str],
        timeout_s: float | None = None,
        live: bool = False) -> dict[str, Any]:
    """Internal runner; resolver is a private test seam, not public config."""
    _require_live(live)
    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    if not isinstance(prompt, str):
        raise OutcomeValidationError("prompt must be text")
    try:
        prompt_bytes = prompt.encode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise OutcomeValidationError("prompt is not valid UTF-8 text") from exc

    state = store.materialize()
    auth = state.inference_authorizations.get(authorization_id)
    if auth is None or auth.intent_id != intent_id:
        raise OutcomeNotFoundError("inference authorization does not exist")
    fields = auth.payload
    if fields.get("model_ref") != MODEL_ALIAS:
        raise OutcomeValidationError("inference model alias is not permitted")
    if fields.get("endpoint_ref") != ENDPOINT_REF:
        raise OutcomeValidationError("inference endpoint reference is not permitted")
    if hashlib.sha256(prompt_bytes).hexdigest() != fields.get("input_digest"):
        raise OutcomeStaleError("prompt does not match the authorized input digest")
    # UTF-8 bytes are bounded by the token cap itself. This tokenizer-free
    # bound may reject some valid prompts, but cannot admit more prompt bytes
    # than authorized input tokens.
    input_limit = min(MAX_INPUT_BYTES, fields["max_input_tokens"])
    if len(prompt_bytes) > input_limit:
        raise OutcomeValidationError("prompt exceeds authorized input byte limit")
    output_limit = min(MAX_OUTPUT_BYTES, fields["max_output_tokens"])
    response_limit = output_limit + MAX_RESPONSE_OVERHEAD_BYTES

    allowed_timeout = fields["max_duration_ms"] / 1000.0
    selected_timeout = allowed_timeout if timeout_s is None else timeout_s
    if (isinstance(selected_timeout, bool)
            or not isinstance(selected_timeout, (int, float))
            or not math.isfinite(selected_timeout) or selected_timeout <= 0
            or selected_timeout > allowed_timeout):
        raise OutcomeValidationError("timeout must be finite and within authorization")

    host, port, path = _check_endpoint(
        endpoint_resolver(fields["model_ref"]))
    # Resolve credentials before journaling dispatch so missing/unsafe local
    # configuration cannot leave a request-start record behind.
    api_key = _load_api_key()
    # Never reuse a previously started or completed request. A crash after
    # request_started is deliberately non-retryable.
    refreshed = store.materialize()
    if (authorization_id in refreshed.inference_requests
            or authorization_id in refreshed.inference_receipts):
        raise OutcomeTransitionError("inference request was already started")

    request_id = uuid.uuid4().hex
    store.start_inference_request(intent_id, authorization_id,
                                  request_id=request_id)
    http_status: int | None = None
    started = time.monotonic()
    deadline_expired = Event()
    connection = _DeadlineHTTPConnection(
        host, port, timeout=float(selected_timeout), expired=deadline_expired)
    connection_lock = Lock()
    response_ref: list[http.client.HTTPResponse] = []

    def expire_request() -> None:
        deadline_expired.set()
        with connection_lock:
            active_socket = connection.sock
            if active_socket is not None:
                try:
                    active_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            connection.close()
            if response_ref:
                response_ref[0].close()

    deadline_timer = Timer(float(selected_timeout), expire_request)
    deadline_timer.daemon = True
    deadline_timer.start()
    try:
        try:
            body = json.dumps({
                "model": MODEL_ALIAS,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": fields["max_output_tokens"],
                "stream": False,
            }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            connection.request("POST", path, body=body, headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
                "Connection": "close",
            })
            response = connection.getresponse()
            with connection_lock:
                response_ref.append(response)
                if deadline_expired.is_set():
                    response.close()
            http_status = int(response.status)
            if not 200 <= http_status < 300:
                return _uncertain(store, intent_id, authorization_id,
                                  http_status=http_status)
            raw = response.read(response_limit + 1)
            if (len(raw) > response_limit or deadline_expired.is_set()
                    or time.monotonic() - started > selected_timeout):
                return _uncertain(store, intent_id, authorization_id,
                                  http_status=http_status)
        finally:
            deadline_timer.cancel()
            deadline_timer.join()
            with connection_lock:
                connection.close()
        if (deadline_expired.is_set()
                or time.monotonic() - started > selected_timeout):
            return _uncertain(store, intent_id, authorization_id,
                              http_status=http_status)
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("response must be an object")
        choices = parsed.get("choices")
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError("response must contain exactly one choice")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict) or message.get("tool_calls"):
            raise ValueError("tool calls are not permitted")
        text = message.get("content")
        if not isinstance(text, str):
            raise ValueError("response content must be plain text")
        output = text.encode("utf-8", errors="strict")
        if len(output) > output_limit:
            raise ValueError("response content exceeds authorized byte limit")
        usage = parsed.get("usage")
        if not isinstance(usage, dict):
            raise ValueError("response usage is missing")
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        if (isinstance(prompt_tokens, bool) or not isinstance(prompt_tokens, int)
                or isinstance(completion_tokens, bool)
                or not isinstance(completion_tokens, int)
                or prompt_tokens < 0 or completion_tokens < 0
                or prompt_tokens > fields["max_input_tokens"]
                or completion_tokens > fields["max_output_tokens"]):
            raise ValueError("response token usage is outside authorization")
        used = prompt_tokens + completion_tokens
        if used > fields["max_input_tokens"] + fields["max_output_tokens"]:
            raise ValueError("response token usage exceeds authorization")
        output_digest = hashlib.sha256(output).hexdigest()
        proposal_ref = _proposal_path(store, output, output_digest)
        receipt = store.record_inference_receipt(
            intent_id, authorization_id, status="complete",
            output_digest=output_digest, tokens_used=used,
            http_status=http_status)
        return {"status": "complete", "receipt_ref": receipt["record_id"],
                "proposal_ref": proposal_ref, "output_digest": output_digest,
                "tokens_used": used, "duplicate": receipt["duplicate"]}
    except (TimeoutError, OSError, ValueError, TypeError, UnicodeError,
            http.client.HTTPException):
        return _uncertain(store, intent_id, authorization_id,
                          http_status=http_status)
    except Exception:
        # The request has already been journaled as started. Treat any other
        # post-dispatch failure conservatively; never convert it to a retry.
        return _uncertain(store, intent_id, authorization_id,
                          http_status=http_status)


def run_local_inference_fallback(
        store: OutcomeStore, intent_id: str, authorization_id: str,
        prompt: str, *, timeout_s: float | None = None,
        live: bool = False) -> dict[str, Any]:
    """Run once against HyperQwen; requires live=True and OZAGIA_EVAL_LIVE=1."""
    _require_live(live)
    return _run_with_resolver(
        store, intent_id, authorization_id, prompt,
        endpoint_resolver=_resolve_local_endpoint, timeout_s=timeout_s,
        live=live)
