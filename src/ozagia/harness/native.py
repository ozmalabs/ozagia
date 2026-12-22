"""ozagia.harness.native — a small agent loop over an OpenAI-compatible API.

The model gets six tools with OpenCode 2.3's names and input fields (read,
grep, glob, edit, write, shell; see `ozagia.harness.tools`). Two modes:

- `plain`: the built-in implementations of `ozagia.harness.tools` only.
- `graph`: each call goes first to `ozagia.intent.handle(...)` in process.
  A handled call returns the intent layer's output (a handled error is a
  tool error). A call it does not handle runs the built-in, then
  `ozagia.intent.after(...)`, whose `append` text is added to the output.

The loop: `POST {base_url}/chat/completions` with the tools and
`tool_choice: "auto"`; every tool call of the reply runs in order and its
result goes back as a `role: tool` message; repeat until the model replies
without tool calls, or `max_steps` model turns or `timeout_s` are used up.
A step is one model turn. `transcript.jsonl` (one JSON object per step, with
its tool calls) and `summary.json` go to `log_dir`. The API key is sent as
`Authorization: Bearer` and never written to a log or put in argv.

    python -m ozagia.harness.native run --workdir W --prompt-file P \\
        --mode plain|graph --base-url U --model M \\
        [--api-key-env NAME | --api-key-file F] [--dump D] [--log-dir L] \\
        [--max-steps N] [--timeout S] [--temperature T]

prints `summary.json` on stdout. See docs/native_loop.md.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import hashlib
import http.client
import json
import math
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from ozagia.core import temp_space as TS

MODES = ("plain", "graph")
MAX_STEPS = 100
DEFAULT_TIMEOUT_S = 900
MAX_TEXT_PROMPT_BYTES = 256 * 1024
MAX_HTTP_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_HTTP_ERROR_BYTES = 500
HTTP_READ_CHUNK_BYTES = 64 * 1024
# Allow for JSON escaping, redaction, request text and log metadata.
MAX_TEXT_ARTIFACT_BYTES = 32 * 1024 * 1024
# Default lifetime of the managed log directory (7 days).
DEFAULT_TMP_TTL_S = 7 * 24 * 60 * 60
# Attempts per model request; 429 and 5xx are retried.
HTTP_ATTEMPTS = 3
# Wait before the second attempt; doubled before each later one.
RETRY_BACKOFF_S = 1.0
STOP_REASONS = ("done", "max_steps", "timeout", "error", "loop")
# Loop guard (opt-in, `run(loop_guard=True)`). Two rules, chosen by `loop_rule`:
# - "window" (default): among the last LOOP_WINDOW calls, LOOP_WINDOW_WARN identical ones warn
#   once and LOOP_WINDOW_STOP identical ones end the run. One different call does not reset it.
# - "consecutive" (round 3 of the I1c eval): identical calls in a row warn once per streak at
#   LOOP_WARN_AFTER and end the run at LOOP_STOP_AFTER.
# The notice text is fixed per rule.
LOOP_RULES = ("window", "consecutive")
LOOP_WINDOW = 10
LOOP_WINDOW_WARN = 6
LOOP_WINDOW_STOP = 8
LOOP_WARN_AFTER = 5
LOOP_STOP_AFTER = 10
LOOP_NOTICE = "You have made the same tool call 5 times in a row. Change approach."
LOOP_WINDOW_NOTICE = (f"You have made the same tool call {LOOP_WINDOW_WARN} times in your last "
                      f"{LOOP_WINDOW} tool calls. Change approach.")
LOOP_NOTICES = {"window": LOOP_WINDOW_NOTICE, "consecutive": LOOP_NOTICE}

_DESCRIPTIONS = {
    "read": "Read a file (numbered lines) or list a directory.",
    "grep": "Search file contents with a regular expression (ripgrep).",
    "glob": "Find files by glob pattern, newest first.",
    "edit": "Replace an exact, unique string in a file.",
    "write": "Write a whole file (creates parent directories).",
    "shell": "Run a bash command in the working directory.",
}
GRAPH_NOTE = (" Lines that start with [ozagia] are graph context from the "
              "repository graph, not file content.")


def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


def tool_schemas(mode: str) -> list[dict[str, Any]]:
    """The `tools` array: OpenCode 2.3's input fields as JSON schemas."""
    graph = mode == "graph"
    s, i, b = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
    path = dict(s, description="File path, absolute or relative to the "
                "working directory"
                + (", or a graph node key (sym:, test:, file:, doc:, text:)"
                   if graph else ""))
    params = {
        "read": _obj({"path": path,
                      "offset": dict(i, description="First line, 1-based"),
                      "limit": dict(i, description="Number of lines")},
                     ["path"]),
        "grep": _obj({"pattern": dict(s, description="Regular expression"),
                      "path": dict(s, description="Directory or file to search"),
                      "include": dict(s, description="File glob, e.g. *.py"),
                      "caseSensitive": b}, ["pattern"]),
        "glob": _obj({"pattern": s, "path": dict(s, description="Directory")},
                     ["pattern"]),
        "edit": _obj({"path": dict(s, description="File path"),
                      "oldString": s, "newString": s,
                      "replaceAll": b}, ["path", "oldString", "newString"]),
        "write": _obj({"path": dict(s, description="File path"),
                       "content": s}, ["path", "content"]),
        "shell": _obj({"command": s,
                       "workdir": dict(s, description="Directory to run in"),
                       "timeout": dict(i, description="Timeout in milliseconds"),
                       "description": dict(s, description="What it does, briefly")},
                      ["command"]),
    }
    out = []
    for name, desc in _DESCRIPTIONS.items():
        if graph:
            desc += GRAPH_NOTE
            if name == "read":
                desc += " The path may also be a graph node key."
        out.append({"type": "function", "function": {
            "name": name, "description": desc, "parameters": params[name]}})
    return out


def default_system_prompt(workdir: str | Path) -> str:
    return (f"You are a coding agent working in the repository at {workdir}. "
            "Fix the problem the user describes by editing the code, and "
            "verify the fix by running the relevant tests. Do not make git "
            "commits or move git refs. Use the tools; when you are done, reply "
            "with a short summary and no tool call.")


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class ModelError(RuntimeError):
    """The model endpoint failed for good."""


class ModelTimeout(ModelError):
    """The run's time ran out during a model request."""


class _ModelResponseTooLarge(ModelError):
    """The endpoint response exceeds the transport's byte limit."""


def _response_socket(response: Any) -> Any | None:
    """Find urllib/http.client's socket without assuming one wrapper depth."""
    current = response
    seen: set[int] = set()
    for _ in range(6):
        if current is None or id(current) in seen:
            break
        seen.add(id(current))
        sock = getattr(current, "_sock", None)
        if callable(getattr(sock, "shutdown", None)):
            return sock
        next_value = getattr(current, "fp", None)
        if next_value is None:
            next_value = getattr(current, "raw", None)
        current = next_value
    return None


def _interrupt_http_read(response: Any, sock: Any | None,
                         expired: threading.Event) -> None:
    """Break a response read at the absolute deadline, even while paced."""
    expired.set()
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RD)
        except OSError:
            pass
        return
    # urllib responses always expose their socket. This fallback also makes
    # file-like transports and test doubles cancellable without an unbounded
    # worker thread.
    close = getattr(response, "close", None)
    if callable(close):
        try:
            close()
        except OSError:
            pass


class _HTTPDeadline:
    """Cancellation state shared by urllib's connection and open worker."""

    def __init__(self) -> None:
        self.expired = threading.Event()
        self._lock = threading.Lock()
        self._connection: Any | None = None
        self._response: Any | None = None

    def attach_connection(self, connection: Any) -> None:
        with self._lock:
            self._connection = connection
            expired = self.expired.is_set()
        if expired:
            self._close_connection(connection)

    def attach_response(self, response: Any) -> None:
        with self._lock:
            self._response = response
            expired = self.expired.is_set()
        if expired:
            _interrupt_http_read(
                response, _response_socket(response), self.expired)

    def expire(self) -> None:
        self.expired.set()
        with self._lock:
            connection, response = self._connection, self._response
        if response is not None:
            _interrupt_http_read(
                response, _response_socket(response), self.expired)
        if connection is not None:
            self._close_connection(connection)

    @staticmethod
    def _close_connection(connection: Any) -> None:
        close = getattr(connection, "close", None)
        if callable(close):
            try:
                close()
            except OSError:
                pass

    def connection_class(self, base: type) -> type:
        deadline = self

        class TrackedConnection(base):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **kwargs)
                deadline.attach_connection(self)

            def connect(self) -> None:
                if deadline.expired.is_set():
                    raise ModelTimeout("run timed out while opening the model connection")
                super().connect()
                if deadline.expired.is_set():
                    self.close()
                    raise ModelTimeout("run timed out while opening the model connection")

            def getresponse(self, *args: Any, **kwargs: Any) -> Any:
                if deadline.expired.is_set():
                    raise ModelTimeout("run timed out while reading model response headers")
                response = super().getresponse(*args, **kwargs)
                deadline.attach_response(response)
                if deadline.expired.is_set():
                    _interrupt_http_read(
                        response, _response_socket(response), deadline.expired)
                    raise ModelTimeout("run timed out while reading model response headers")
                return response

        return TrackedConnection


class _DeadlineHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, deadline: _HTTPDeadline) -> None:
        super().__init__()
        self._deadline = deadline

    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(
            self._deadline.connection_class(http.client.HTTPConnection), req)


class _DeadlineHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, deadline: _HTTPDeadline) -> None:
        super().__init__()
        self._deadline = deadline

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(
            self._deadline.connection_class(http.client.HTTPSConnection), req,
            context=self._context)


def _open_with_deadline(request: urllib.request.Request, *, timeout_s: float,
                        deadline: float, allow_redirects: bool,
                        allow_proxies: bool) -> Any:
    """Open in a bounded caller thread and close urllib sockets at deadline.

    urllib's timeout is an inactivity timeout. The handler subclasses expose
    the active connection while DNS/connect/request/header processing runs, so
    the timer can close a socket even if a peer paces response headers. The
    worker is daemonized because platform DNS resolution itself is not
    interruptible through the standard-library resolver; the caller still
    returns at the absolute deadline, and the connection checks the expired
    flag before using a late resolver result.
    """
    deadline_remaining = deadline - time.monotonic()
    remaining = min(timeout_s, deadline_remaining)
    if deadline_remaining <= 0:
        raise ModelTimeout("run timed out before the model answered")
    guard = _HTTPDeadline()
    handlers: list[Any] = [
        _DeadlineHTTPHandler(guard), _DeadlineHTTPSHandler(guard)]
    if not allow_redirects:
        handlers.append(_NoRedirects())
    if not allow_proxies:
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    result: dict[str, Any] = {}
    ready = threading.Event()

    def open_request() -> None:
        try:
            result["response"] = opener.open(request, timeout=remaining)
        except BaseException as exc:
            result["error"] = exc
        finally:
            response = result.get("response")
            if response is not None:
                guard.attach_response(response)
            ready.set()

    timer = threading.Timer(deadline_remaining, guard.expire)
    timer.daemon = True
    worker = threading.Thread(target=open_request, daemon=True,
                              name="ozagia-http-open")
    timer.start()
    worker.start()
    finished = ready.wait(max(0.0, deadline_remaining))
    timer.cancel()
    if not finished or guard.expired.is_set() or time.monotonic() >= deadline:
        guard.expire()
        response = result.get("response")
        if response is not None:
            _interrupt_http_read(response, _response_socket(response), guard.expired)
        raise ModelTimeout("run timed out while opening the model response")
    if "error" in result:
        raise result["error"]
    return result["response"]


def _read_bounded_http_body(response: Any, limit: int, *,
                            deadline: float | None,
                            probe_overflow: bool = True) -> bytes:
    """Read a bounded body and interrupt paced reads at its deadline."""
    maximum = limit + 1 if probe_overflow else limit
    if deadline is None:
        return response.read(maximum)

    expired = threading.Event()
    timer: threading.Timer | None = None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ModelTimeout("run timed out before the model response arrived")
    timer = threading.Timer(
        remaining, _interrupt_http_read,
        args=(response, _response_socket(response), expired))
    timer.daemon = True
    timer.start()

    chunks = bytearray()
    try:
        while len(chunks) < maximum:
            if expired.is_set() or time.monotonic() >= deadline:
                raise ModelTimeout("run timed out while reading the model response")
            size = min(HTTP_READ_CHUNK_BYTES, maximum - len(chunks))
            try:
                part = response.read(size)
            except (OSError, http.client.HTTPException):
                if expired.is_set() or time.monotonic() >= deadline:
                    raise ModelTimeout(
                        "run timed out while reading the model response") from None
                raise
            if expired.is_set() or time.monotonic() >= deadline:
                raise ModelTimeout("run timed out while reading the model response")
            if not part:
                break
            chunks.extend(part)
            if len(chunks) > limit:
                break
        return bytes(chunks)
    finally:
        if timer is not None:
            timer.cancel()
            if expired.is_set() or time.monotonic() >= deadline:
                raise ModelTimeout(
                    "run timed out while reading the model response")


def _headers(api_key: str | None) -> dict[str, str]:
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    return h


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(method: str, url: str, *, body: Any = None,
              api_key: str | None = None, timeout_s: float = 60,
              attempts: int = HTTP_ATTEMPTS,
              deadline: float | None = None, allow_redirects: bool = True,
              allow_proxies: bool = True) -> Any:
    """One JSON request with retries on 429 and 5xx (`attempts` in all,
    backoff RETRY_BACKOFF_S doubling). Raises ModelTimeout when `deadline`
    (time.monotonic) passes, ModelError otherwise."""
    data = None if body is None else _json_request_bytes(body)
    open_url = urllib.request.urlopen
    if not allow_redirects or not allow_proxies:
        handlers = []
        if not allow_redirects:
            handlers.append(_NoRedirects())
        if not allow_proxies:
            handlers.append(urllib.request.ProxyHandler({}))
        open_url = urllib.request.build_opener(*handlers).open
    wait = RETRY_BACKOFF_S
    last = ""
    for attempt in range(1, attempts + 1):
        remaining = timeout_s
        if deadline is not None:
            remaining = min(remaining, deadline - time.monotonic())
            if remaining <= 0:
                raise ModelTimeout("run timed out before the model answered")
        req = urllib.request.Request(url, data=data, method=method,
                                     headers=_headers(api_key))
        try:
            response = (
                _open_with_deadline(
                    req, timeout_s=remaining, deadline=deadline,
                    allow_redirects=allow_redirects,
                    allow_proxies=allow_proxies)
                if deadline is not None else open_url(req, timeout=remaining))
            with response as resp:
                raw = _read_bounded_http_body(
                    resp, MAX_HTTP_RESPONSE_BYTES, deadline=deadline)
                if len(raw) > MAX_HTTP_RESPONSE_BYTES:
                    raise _ModelResponseTooLarge(
                        f"response exceeds {MAX_HTTP_RESPONSE_BYTES} bytes")
                # Sized reads don't raise on early EOF with a Content-Length.
                if isinstance(resp, http.client.HTTPResponse) and resp.length:
                    raise http.client.IncompleteRead(raw, resp.length)
            try:
                return json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError):
                raise ModelError(f"response is not JSON: {raw[:200]!r}") from None
        except urllib.error.HTTPError as e:
            with e:
                detail = _read_bounded_http_body(
                    e, MAX_HTTP_ERROR_BYTES, deadline=deadline,
                    probe_overflow=False,
                ).decode("utf-8", errors="replace")
            last = f"HTTP {e.code}: {detail}"
            if e.code in (401, 403):
                raise ModelError(f"authentication failed ({last})") from None
            if e.code != 429 and e.code < 500:
                raise ModelError(last) from None
        except ModelTimeout:
            raise
        except (TimeoutError, socket.timeout):
            if deadline is not None and time.monotonic() >= deadline - 0.05:
                raise ModelTimeout("run timed out waiting for the model") from None
            last = "request timed out"
        except urllib.error.URLError as e:
            if isinstance(e.reason, (TimeoutError, socket.timeout)):
                if deadline is not None and time.monotonic() >= deadline - 0.05:
                    raise ModelTimeout("run timed out waiting for the model") from None
                last = "request timed out"
            else:
                raise ModelError(f"cannot reach {url}: {e.reason}") from None
        except OSError:
            if deadline is not None and time.monotonic() >= deadline - 0.05:
                raise ModelTimeout("run timed out waiting for the model") from None
            raise
        if attempt < attempts:
            if deadline is not None and time.monotonic() + wait >= deadline:
                raise ModelTimeout(f"run timed out while retrying ({last})")
            time.sleep(wait)
            wait *= 2
    raise ModelError(f"giving up after {attempts} attempts: {last}")


def _json_request_bytes(body: Any) -> bytes:
    """Serialize a transport body exactly as :func:`http_json` sends it."""
    return json.dumps(body).encode("utf-8")


def list_models(base_url: str, api_key: str | None, *,
                timeout_s: float = 30, allow_redirects: bool = True,
                allow_proxies: bool = True) -> list[str]:
    """Model ids from `GET {base_url}/models` (OpenAI's `data[].id`)."""
    doc = http_json("GET", base_url.rstrip("/") + "/models", api_key=api_key,
                    timeout_s=timeout_s, allow_redirects=allow_redirects,
                    allow_proxies=allow_proxies)
    items = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        raise ModelError("models response has no data list")
    return [str(m.get("id")) for m in items if isinstance(m, dict)]


# --------------------------------------------------------------------------- #
# tool dispatch
# --------------------------------------------------------------------------- #
class _Executor:
    """Runs one tool call in the run's mode and keeps the counts."""

    def __init__(self, workdir: Path, mode: str, memory: Any,
                 shell_env: dict[str, str], deadline: float) -> None:
        self.workdir = workdir
        self.mode = mode
        self.memory = memory
        self.shell_env = shell_env
        self.deadline = deadline
        self.captured = 0
        self.passthrough = 0   # not handled by design
        self.fallbacks = 0     # the intent layer raised: the built-in ran

    def _plain(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        from ozagia.harness.tools import ToolError, run_tool
        from ozagia.intent.run import refusal
        from ozagia.intent.shell import classify
        if name == "shell" and isinstance(args.get("command"), str):
            # The same refusal as graph mode, so both arms keep the refs.
            if classify(args["command"])["class"] == "git_refs":
                return refusal(args["command"]), True
        try:
            return run_tool(self.workdir, name, args, env=self.shell_env,
                            max_timeout_s=self.deadline - time.monotonic()
                            ), False
        except ToolError as e:
            return str(e), True

    def _intent_input(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """`args` plus what the plain shell would apply: its default timeout,
        the run's deadline and the agent's shell environment (the intent
        layer's reserved fields; the transcript keeps `args`)."""
        if name != "shell":
            return args
        from ozagia.harness.tools import DEFAULT_SHELL_TIMEOUT_MS
        inp = dict(args)
        if not inp.get("timeout"):
            inp["timeout"] = DEFAULT_SHELL_TIMEOUT_MS
        inp["_deadline_s_remaining"] = self.deadline - time.monotonic()
        inp["_test_env"] = dict(self.shell_env)
        return inp

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        rec: dict[str, Any] = {}
        if self.mode != "graph":
            out, err = self._plain(name, args)
            rec.update(output=out, is_error=err)
            return rec
        from ozagia import intent
        res = intent.handle(self.memory, name, self._intent_input(name, args),
                            harness="native")
        meta = res.get("meta") or {}
        rec["intent"] = meta.get("intent")
        if res.get("handled"):
            self.captured += 1
            rec.update(output=str(res.get("output", "")),
                       is_error=bool(res.get("is_error")),
                       handled=True, fallback=False)
            return rec
        failed = bool(meta.get("error"))
        if failed:
            self.fallbacks += 1
        else:
            self.passthrough += 1
        out, err = self._plain(name, args)
        after = intent.after(self.memory, name, args, out, harness="native")
        append = after.get("append") or ""
        if append:
            out = out + "\n" + append
        rec.update(output=out, is_error=err, handled=False, fallback=failed,
                   reason=res.get("reason"),
                   after_intent=(after.get("meta") or {}).get("intent"))
        return rec


def _shell_env(api_key: str | None) -> dict[str, str]:
    """The agent's shell environment: this process's, without PYTHONPATH
    (it points at ozagia, not the target), without the eval's
    `OZAGIA_NATIVE_*` settings (one names the key file) and without any
    variable that holds the API key. Graph mode's captured pytest gets the
    same environment."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("OZAGIA_NATIVE_")}
    env.pop("PYTHONPATH", None)
    if api_key:
        for k in [k for k, v in env.items() if api_key in v]:
            env.pop(k)
    return env


def _parse_args(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    if isinstance(raw, dict):
        return raw, None
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}, None
    try:
        from ozagia.harness.structured_output import loads_model_json
        value = loads_model_json(raw) if isinstance(raw, str) else json.loads(raw)
    except (TypeError, ValueError) as e:
        return None, f"tool arguments are not valid JSON: {e}"
    if not isinstance(value, dict):
        return None, "tool arguments must be a JSON object"
    return value, None


def load_graph(workdir: Path, dump: str | Path | None) -> Any:
    """`DevMemory` for `workdir` from `dump` (built there when missing).
    Reingests do not rewrite the snapshot (`defer_writes`); `run` writes it
    once at the end."""
    from ozagia.daemon.server import load_memory
    memory = load_memory(Path(workdir).resolve(), dump)
    memory.defer_writes = True
    return memory


def _plain_http_warning(base_url: str) -> str | None:
    """A warning for a base URL that sends the key unencrypted to another
    host (`http://` to anything but loopback)."""
    from urllib.parse import urlsplit
    parts = urlsplit(base_url)
    if parts.scheme != "http":
        return None
    host = (parts.hostname or "").lower()
    if host == "localhost" or host.startswith("127.") or host in ("::1", "[::1]"):
        return None
    return (f"warning: {base_url} is plain http to a non-loopback host; the "
            "API key and the conversation are sent unencrypted")


# --------------------------------------------------------------------------- #
# the loop
# --------------------------------------------------------------------------- #
def _number(v: Any) -> float | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def run(workdir: str | Path, prompt: str, *, mode: str, base_url: str,
        model: str, api_key: str | None = None, max_steps: int = MAX_STEPS,
        timeout_s: float = DEFAULT_TIMEOUT_S, temperature: float | None = None,
        system_prompt: str | None = None, log_dir: str | Path | None = None,
        dump: str | Path | None = None, memory: Any = None,
        chat_template_kwargs: dict[str, Any] | None = None,
        allowed_tools: set[str] | None = None, transactional_edits: bool = False,
        fulfill_search: bool = False, fulfill_definition_excerpt: bool = False,
        dedupe_fulfilled_source: bool = False, fulfill_focused_context: bool = False,
        verify_edit_batch: Any = None, run_tests: Any = None,
        loop_guard: bool = False, loop_rule: str = "window") -> dict[str, Any]:
    """Run the agent on `workdir` until it stops. Returns the summary (also
    written to `log_dir/summary.json`). `memory` (graph mode) is a loaded
    `DevMemory`; without it the graph is loaded from `dump`.

    `loop_guard` (default off; off leaves the summary and transcript unchanged) watches for
    identical tool calls (same name and canonical arguments). With `loop_rule` "window", once
    LOOP_WINDOW_WARN of the last LOOP_WINDOW calls are identical a user message with
    LOOP_WINDOW_NOTICE is added, and at LOOP_WINDOW_STOP the run ends with stopped == "loop".
    With "consecutive", the same happens at LOOP_WARN_AFTER and LOOP_STOP_AFTER calls in a row
    (notice LOOP_NOTICE), and a different call resets the streak."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    if loop_rule not in LOOP_RULES:
        raise ValueError(f"loop_rule must be one of {LOOP_RULES}, got {loop_rule!r}")
    started = time.monotonic()
    deadline = started + timeout_s
    workdir = Path(workdir).resolve()
    tmp_id: str | None = None
    tmp_path: str | None = None
    if log_dir:
        log = Path(log_dir)
    else:
        try:
            entry = TS.create(workdir, kind="agent", reason="native agent run",
                              ttl_s=DEFAULT_TMP_TTL_S)
            log, tmp_id, tmp_path = Path(entry["path"]), entry["id"], entry["path"]
        except Exception:  # noqa: BLE001 - managed tmp is best effort
            log = Path(tempfile.mkdtemp(prefix="ozagia-native-"))
    log.mkdir(parents=True, exist_ok=True)
    transcript = log / "transcript.jsonl"
    transcript.write_text("", encoding="utf-8")

    def scrub(text: str) -> str:
        return text.replace(api_key, "***") if api_key else text

    summary: dict[str, Any] = {
        "exit_code": 0, "steps": 0, "tokens_in": 0, "tokens_out": 0,
        "cost_usd": None, "tool_calls": 0, "tools_by_name": {},
        "captured_calls": None, "passthrough_calls": None, "fallbacks": None,
        "stopped": None,
        "error": None, "final_text": "", "mode": mode, "model": model,
        "wall_s": 0.0, "log_dir": str(log),
        "tmp_id": tmp_id, "tmp_path": tmp_path}
    warn = _plain_http_warning(base_url)
    if warn:
        print(warn, file=sys.stderr, flush=True)
    if loop_guard:
        summary.update(loop_guard=True, loop_rule=loop_rule, loop_notice=LOOP_NOTICES[loop_rule],
                       loop_warned=False, loop_warn_steps=[], loop_stopped=False, loop_stop_step=None)
    guard = (_WindowLoopGuard() if loop_rule == "window" else _LoopGuard()) if loop_guard else None
    notice = LOOP_NOTICES[loop_rule]
    try:
        if mode == "graph" and memory is None:
            memory = load_graph(workdir, dump)
        elif mode == "graph":
            with contextlib.suppress(AttributeError):  # a stand-in object
                memory.defer_writes = True
    except Exception as e:  # noqa: BLE001 - reported in the summary
        summary.update(stopped="error", exit_code=1,
                       error=f"graph load failed: {type(e).__name__}: {e}")
        return _finish(summary, log, started, scrub)
    ex = _Executor(workdir, mode, memory, _shell_env(api_key), deadline)
    url = base_url.rstrip("/") + "/chat/completions"
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt or default_system_prompt(workdir)},
        {"role": "user", "content": prompt}]
    tools = tool_schemas(mode)
    if allowed_tools is not None:
        tools = [tool for tool in tools if tool['function']['name'] in allowed_tools]
    if run_tests is not None:
        tools.append({'type': 'function', 'function': {
            'name': 'run_tests', 'description': 'Run the documented developer unittest suite in the sandbox.',
            'parameters': {**_obj({}, []), 'additionalProperties': False},
        }})
    enabled_tools = {tool['function']['name'] for tool in tools}
    delivered_source: dict[str, set[str]] = {}
    from ozagia.harness.search_fulfillment import evidence_lines, source_evidence, transaction_edit
    cost = 0.0
    saw_cost = False
    by_name: dict[str, int] = {}
    from ozagia.harness.tools import TOOL_NAMES
    from ozagia.harness.tool_recovery import structured_read
    stopped = "max_steps"
    for step in range(1, max_steps + 1):
        if time.monotonic() >= deadline:
            stopped = "timeout"
            break
        body: dict[str, Any] = {"model": model, "messages": messages,
                                "tools": tools, "tool_choice": "auto"}
        if chat_template_kwargs is not None:
            body["chat_template_kwargs"] = chat_template_kwargs
        if temperature is not None:
            body["temperature"] = temperature
        t0 = time.perf_counter()
        try:
            resp = http_json("POST", url, body=body, api_key=api_key,
                             timeout_s=max(deadline - time.monotonic(), 0.01),
                             deadline=deadline)
        except ModelTimeout as e:
            stopped = "timeout"
            summary["error"] = str(e)
            break
        except ModelError as e:
            stopped = "error"
            summary["error"] = str(e)
            break
        model_ms = round((time.perf_counter() - t0) * 1000, 1)
        summary["steps"] = step
        usage = resp.get("usage") if isinstance(resp, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        summary["tokens_in"] += int(_number(usage.get("prompt_tokens")) or 0)
        summary["tokens_out"] += int(_number(usage.get("completion_tokens")) or 0)
        c = _number(usage.get("cost"))
        if c is None and isinstance(resp, dict):
            c = _number(resp.get("cost"))
        if c is not None:
            cost += float(c)
            saw_cost = True
        choices = resp.get("choices") if isinstance(resp, dict) else None
        msg = (choices[0].get("message") if isinstance(choices, list) and choices
               and isinstance(choices[0], dict) else None)
        if not isinstance(msg, dict):
            stopped = "error"
            summary["error"] = "response has no choices[0].message"
            _record(transcript, {"step": step, "ms": model_ms, "usage": usage,
                                 "error": summary["error"]}, scrub)
            break
        content = msg.get("content") if isinstance(msg.get("content"), str) else ""
        calls = msg.get("tool_calls") if isinstance(msg.get("tool_calls"), list) else []
        fingerprint = resp.get("system_fingerprint")
        entry: dict[str, Any] = {"step": step, "ms": model_ms, "usage": usage,
                                 "finish_reason": choices[0].get("finish_reason"),
                                 "system_fingerprint": fingerprint if isinstance(fingerprint, str) else None,
                                 "content": content, "tools": []}
        finish_reason = choices[0].get("finish_reason")
        if finish_reason in ("length", "content_filter"):
            stopped = "error"
            summary["error"] = f"model response ended with finish_reason={finish_reason}"
            _record(transcript, entry | {"error": summary["error"]}, scrub)
            break
        if not calls:
            if finish_reason in ("tool_calls", "function_call"):
                stopped = "error"
                summary["error"] = f"finish_reason={finish_reason} but response has no tool calls"
                _record(transcript, entry | {"error": summary["error"]}, scrub)
                break
            summary["final_text"] = content
            _record(transcript, entry, scrub)
            stopped = "done"
            break
        norm_calls = []
        for call in calls:
            fn = call.get("function") if isinstance(call, dict) else None
            fn = fn if isinstance(fn, dict) else {}
            if 'read' in enabled_tools and isinstance(call, dict) and call.get('type') == 'function':
                recovered = structured_read(fn.get('name'), fn.get('arguments'))
                if recovered is not None:
                    fn = {'name': 'read', 'arguments': recovered}
                    entry.setdefault('recovered_reads', []).append(len(norm_calls))
            norm_calls.append({"id": str((call or {}).get("id") or
                                         f"call_{uuid.uuid4().hex[:12]}"),
                               "type": "function",
                               "function": {"name": str(fn.get("name") or ""),
                                            "arguments": fn.get("arguments")
                                            if isinstance(fn.get("arguments"), str)
                                            else json.dumps(fn.get("arguments") or {})}})
        messages.append({"role": "assistant", "content": content or None,
                         "tool_calls": norm_calls})
        loop_warnings = 0
        stop = False
        interrupted = False
        for call in norm_calls:
            name = call["function"]["name"]
            summary["tool_calls"] += 1
            by_name[name] = by_name.get(name, 0) + 1
            args, bad = _parse_args(call["function"]["arguments"])
            t1 = time.perf_counter()
            try:
                if name == 'run_tests' and run_tests is not None:
                    rec = ({'output': 'run_tests takes no arguments', 'is_error': True} if bad or args else
                           run_tests(max(0, deadline - time.monotonic())))
                elif name not in TOOL_NAMES:
                    rec = {
                        "output": f"unknown tool: {name}; available: "
                                  + ", ".join(TOOL_NAMES), "is_error": True}
                elif allowed_tools is not None and name not in enabled_tools:
                    rec = {"output": f"tool not enabled: {name}", "is_error": True}
                elif bad is not None:
                    rec = {"output": bad, "is_error": True}
                elif transactional_edits and name == 'edit':
                    rec = transaction_edit(workdir, args or {})
                else:
                    rec = ex.call(name, args or {})
            except KeyboardInterrupt:
                out = "Interrupted during tool execution; the effect may have occurred. " \
                      "Reconcile the workspace before retrying."
                rec = {"is_error": True, "effect_uncertain": True,
                       "interrupted": True}
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": f"Error: {out}"})
                entry["tools"].append({
                    "id": call["id"], "name": name,
                    "input": args if args is not None else call["function"]["arguments"],
                    "output_chars": len(f"Error: {out}"),
                    "ms": round((time.perf_counter() - t1) * 1000, 1),
                    **rec, "output": f"Error: {out}"})
                interrupted = True
                stopped = "interrupted"
                break
            out = rec.pop("output")
            if not rec.get('is_error') and name in ('edit', 'write'):
                delivered_source.clear()
            if fulfill_search and name == 'grep' and not rec.get('is_error'):
                evidence = source_evidence(workdir, out, definition_excerpt=fulfill_definition_excerpt,
                                           focused_context=fulfill_focused_context)
                if evidence:
                    fragment = evidence_lines(evidence) if dedupe_fulfilled_source else None
                    if fragment and fragment[1] <= delivered_source.setdefault(fragment[0], set()):
                        rec['fulfillment_suppressed'] = True
                    else:
                        if fragment:
                            delivered_source[fragment[0]].update(fragment[1])
                        out += '\n\n' + evidence
                        rec['fulfilled_search'] = True
            text = f"Error: {out}" if rec.get("is_error") else out
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": text})
            entry["tools"].append({
                "id": call["id"], "name": name,
                "input": args if args is not None else call["function"]["arguments"],
                "output_chars": len(text),
                "ms": round((time.perf_counter() - t1) * 1000, 1),
                **rec, "output": text})
            if guard is not None:
                warn_now, stop = guard.observe(_call_key(
                    name, args, call["function"]["arguments"]))
                loop_warnings += int(warn_now)
                if stop:
                    break
        if verify_edit_batch is not None and any(
                tool.get('edit_receipt', {}).get('applied')
                or (tool['name'] == 'write' and not tool.get('is_error')) for tool in entry['tools']):
            receipt = verify_edit_batch(step, max(0, deadline - time.monotonic()))
            if receipt:
                entry['verification_receipt'] = receipt
                observation = '\n\n[ozagia] External verification of the current workspace: ' + json.dumps(receipt)
                messages[-1]['content'] += observation
                entry['tools'][-1]['output'] += observation
                entry['tools'][-1]['output_chars'] += len(observation)
        if guard is not None:
            # The notice follows every tool result of this turn, as the chat format requires.
            for _ in range(loop_warnings):
                messages.append({"role": "user", "content": notice})
            if loop_warnings:
                entry["loop_notice"] = notice
                summary["loop_warned"] = True
                summary["loop_warn_steps"].extend([step] * loop_warnings)
        _record(transcript, entry, scrub)
        if interrupted:
            break
        if stop:
            summary.update(loop_stopped=True, loop_stop_step=step)
            stopped = "loop"
            break
    summary["stopped"] = stopped
    if stopped in ("error", "interrupted"):
        summary["exit_code"] = 1
    summary["cost_usd"] = round(cost, 6) if saw_cost else None
    summary["tools_by_name"] = dict(sorted(by_name.items()))
    if mode == "graph":
        summary["captured_calls"] = ex.captured
        summary["passthrough_calls"] = ex.passthrough
        summary["fallbacks"] = ex.fallbacks
        if getattr(memory, "snapshot_dirty", False):
            # Once, after the loop (the reingests only marked it dirty).
            try:
                summary["snapshot_write_s"] = round(memory.write_snapshot(), 3)
                memory.snapshot_dirty = False
            except OSError as e:
                summary["snapshot_error"] = f"{type(e).__name__}: {e}"
    return _finish(summary, log, started, scrub)


def _call_key(name: str, args: dict[str, Any] | None, raw: Any) -> str:
    """Identity of a tool call for the loop guard: its name and its canonical arguments (sorted
    keys). Arguments that are not a JSON object compare by their raw text."""
    body = (json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
            if args is not None else json.dumps(raw, default=str))
    return json.dumps([name, body])


class _LoopGuard:
    """Counts identical consecutive tool calls. A call that differs from the previous one starts
    a new streak at 1."""

    def __init__(self) -> None:
        self.key: str | None = None
        self.streak = 0

    def observe(self, key: str) -> tuple[bool, bool]:
        """Records one call. Returns (warn, stop): warn on the call that makes the streak
        LOOP_WARN_AFTER long, stop on the call that makes it LOOP_STOP_AFTER long."""
        if key == self.key:
            self.streak += 1
        else:
            self.key, self.streak = key, 1
        return self.streak == LOOP_WARN_AFTER, self.streak == LOOP_STOP_AFTER


class _WindowLoopGuard:
    """Counts identical tool calls among the last LOOP_WINDOW. A key warns once when its count
    reaches LOOP_WINDOW_WARN, and can warn again only after its count has fallen below that."""

    def __init__(self) -> None:
        self.recent: collections.deque[str] = collections.deque(maxlen=LOOP_WINDOW)
        self.warned: set[str] = set()

    def observe(self, key: str) -> tuple[bool, bool]:
        """Records one call. Returns (warn, stop): warn on the call that brings its key to
        LOOP_WINDOW_WARN in the window, stop on the call that brings it to LOOP_WINDOW_STOP."""
        self.recent.append(key)
        counts = collections.Counter(self.recent)
        self.warned = {k for k in self.warned if counts[k] >= LOOP_WINDOW_WARN}
        warn = counts[key] >= LOOP_WINDOW_WARN and key not in self.warned
        if warn:
            self.warned.add(key)
        return warn, counts[key] >= LOOP_WINDOW_STOP


def _record(path: Path, entry: dict[str, Any], scrub: Any) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(scrub(json.dumps(entry, ensure_ascii=False, default=str)) + "\n")


def _text_artifact_sha256(path: Path) -> str:
    """Hash a bounded tools-off log without following a file symlink."""
    if not hasattr(os, "O_NOFOLLOW"):
        raise ModelError("no-follow text artifact reads are unavailable")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            limit = MAX_TEXT_ARTIFACT_BYTES
            if not stat.S_ISREG(info.st_mode):
                raise ModelError("text artifact is not a regular file")
            if info.st_size > limit:
                raise ModelError(f"text artifact exceeds {limit} bytes")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(limit + 1)
        finally:
            os.close(fd)
    except OSError:
        raise ModelError("could not read text artifact as a regular file") from None
    if len(data) > limit:
        raise ModelError(f"text artifact exceeds {limit} bytes")
    return hashlib.sha256(data).hexdigest()


def _finish(summary: dict[str, Any], log: Path, started: float,
            scrub: Any) -> dict[str, Any]:
    if summary["stopped"] is None:
        summary["stopped"] = "error"
    summary["wall_s"] = round(time.monotonic() - started, 3)
    text = scrub(json.dumps(summary, indent=2, sort_keys=True, default=str))
    (log / "summary.json").write_text(text + "\n", encoding="utf-8")
    return json.loads(text)


def _text_answer(response: Any) -> str:
    choices = response.get("choices") if isinstance(response, dict) else None
    if (not isinstance(choices, list) or len(choices) != 1
            or not isinstance(choices[0], dict)):
        raise ModelError("text session requires exactly one response choice")
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict):
        raise ModelError("text session response has no assistant message")
    if (message.get("tool_calls") not in (None, [])
            or message.get("function_call") is not None
            or message.get("role") in ("tool", "function")
            or choice.get("finish_reason") in ("tool_calls", "function_call")):
        raise ModelError("text session refused a tool-call response")
    content = message.get("content")
    if (message.get("role") not in (None, "assistant")
            or not isinstance(content, str) or not content.strip()):
        raise ModelError("text session response has no nonempty text")
    if choice.get("finish_reason") in ("length", "content_filter"):
        raise ModelError("text session response is incomplete")
    try:
        content.encode("utf-8")
    except UnicodeEncodeError:
        raise ModelError("text session response is not valid UTF-8 text") from None
    return content


def _bounded_text_finish_reason(response: Any) -> str | None:
    """Return only a bounded completion status for diagnostics and replay."""
    if not isinstance(response, dict):
        return None
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    reason = choices[0].get("finish_reason")
    if reason is None:
        return None
    if not isinstance(reason, str):
        return "other"
    if reason in ("stop", "length", "content_filter", "tool_calls", "function_call"):
        return reason
    return "other"


def _text_session(prompt: str, *, base_url: str, model: str, api_key: str | None,
                  log_dir: Path, timeout_s: float, temperature: float | None,
                  max_tokens: int, allow_proxies: bool = True,
                  system_prompt: str | None = None,
                  chat_template_kwargs: dict[str, Any] | None = None
                  ) -> dict[str, Any]:
    """Single-request transport for the guarded NativeDriver text session."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("text session needs a nonempty prompt")
    prompt_bytes = prompt.encode("utf-8", errors="strict")
    if len(prompt_bytes) > MAX_TEXT_PROMPT_BYTES:
        raise ValueError(f"text session prompt exceeds {MAX_TEXT_PROMPT_BYTES} UTF-8 bytes")
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens <= 0:
        raise ValueError("max_tokens must be a positive integer")
    if _number(timeout_s) is None or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout_s must be finite and positive")
    if temperature is not None and (_number(temperature) is None
                                    or not math.isfinite(temperature) or temperature < 0):
        raise ValueError("temperature must be finite and nonnegative")
    custom_system_prompt = system_prompt is not None
    if system_prompt is None:
        system_prompt = "Answer the user's task in plain text using the supplied context."
    if not isinstance(system_prompt, str) or not system_prompt.strip():
        raise ValueError("system_prompt must be nonempty text")

    def scrub(value: str) -> str:
        return value.replace(api_key, "***") if api_key else value

    log_dir.mkdir(parents=True, exist_ok=True)
    transcript = log_dir / "transcript.jsonl"
    transcript.touch(exist_ok=False)
    started = time.monotonic()
    deadline = started + timeout_s
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "stream": False,
    }
    if temperature is not None:
        body["temperature"] = temperature
    if chat_template_kwargs is not None:
        if not isinstance(chat_template_kwargs, dict):
            raise ValueError("chat_template_kwargs must be an object")
        body["chat_template_kwargs"] = chat_template_kwargs
    request_body_sha256 = hashlib.sha256(_json_request_bytes(body)).hexdigest()
    # Redact values before JSON escaping without rewriting keys or digests.
    recorded_body = {**body, "model": scrub(model), "messages": [
        {**message, "content": scrub(message["content"])} for message in body["messages"]]}
    _record(transcript, {"request": recorded_body}, str)
    summary: dict[str, Any] = {
        "mode": "text", "model": scrub(model),
        "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
        "stopped": "done", "exit_code": 0, "error": None, "final_text": "",
        "tokens_in": None, "tokens_out": None, "finish_reason": None,
        "cost_usd": None, "steps": 0,
    }
    if custom_system_prompt:
        summary["request_body_sha256"] = request_body_sha256
    raw_final_text: str | None = None
    model_started = time.monotonic()
    try:
        try:
            response = http_json("POST", base_url.rstrip("/") + "/chat/completions",
                                 body=body, api_key=api_key, timeout_s=timeout_s,
                                 deadline=deadline, attempts=1,
                                 allow_redirects=False,
                                 allow_proxies=allow_proxies)
        except ModelTimeout:
            raise ModelTimeout("text session request timed out") from None
        except _ModelResponseTooLarge:
            raise
        except (ModelError, OSError, ValueError, http.client.HTTPException):
            # Endpoint error bodies and HTTP exceptions may contain credentials.
            raise ModelError("text session request failed") from None
        if time.monotonic() >= deadline:
            raise ModelTimeout("run timed out waiting for the model")
        summary["steps"] = 1
        summary["finish_reason"] = _bounded_text_finish_reason(response)
        usage = response.get("usage") if isinstance(response, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        for summary_key, usage_key in (("tokens_in", "prompt_tokens"),
                                       ("tokens_out", "completion_tokens")):
            count = usage.get(usage_key)
            if type(count) is int and count >= 0:
                summary[summary_key] = count
        if custom_system_prompt and summary["finish_reason"] != "stop":
            raise ModelError(
                "text study response requires an explicit stop finish reason")
        raw_final_text = _text_answer(response)
        if custom_system_prompt and api_key and api_key in raw_final_text:
            raw_final_text = None
            raise ModelError("text session response contains a configured secret")
        summary["final_text"] = scrub(raw_final_text)
    except ModelError as exc:
        summary.update(stopped="timeout" if isinstance(exc, ModelTimeout) else "error",
                       exit_code=1, error=scrub(str(exc)))
    summary["model_wall_s"] = round(time.monotonic() - model_started, 3)
    summary_fields = (
        "final_text", "tokens_in", "tokens_out", "finish_reason", "stopped",
        "error", "model_wall_s")
    if custom_system_prompt:
        summary_fields += ("request_body_sha256",)
    _record(transcript, {key: summary[key] for key in summary_fields}, str)
    summary["artifact_sha256"] = {
        transcript.name: _text_artifact_sha256(transcript)}
    finished = _finish(summary, log_dir, started, str)
    # V4 needs the exact continuation bytes for hashing and request assembly.
    # Keep that value in memory only; persisted logs and summary remain scrubbed.
    if custom_system_prompt and raw_final_text is not None:
        finished["raw_final_text"] = raw_final_text
    return finished


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def read_api_key(*, env_name: str | None = None,
                 file: str | Path | None = None) -> str | None:
    """The API key from an environment variable name or a file (stripped)."""
    if env_name and file:
        raise ValueError("give either an env var name or a key file, not both")
    if env_name:
        value = os.environ.get(env_name)
        if not value:
            raise ValueError(f"environment variable {env_name} is not set")
        return value.strip()
    if file:
        value = Path(file).read_text(encoding="utf-8").strip()
        if not value:
            raise ValueError(f"key file {file} is empty")
        return value
    return None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m ozagia.harness.native",
                                description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="run the agent loop on a workdir")
    r.add_argument("--workdir", required=True)
    r.add_argument("--prompt-file", required=True)
    r.add_argument("--mode", required=True, choices=MODES)
    r.add_argument("--base-url", required=True,
                   help="OpenAI-compatible API root, e.g. http://host:port/v1")
    r.add_argument("--model", required=True)
    key = r.add_mutually_exclusive_group()
    key.add_argument("--api-key-env", default=None,
                     help="name of the environment variable holding the key")
    key.add_argument("--api-key-file", default=None,
                     help="file holding the key")
    r.add_argument("--dump", default=None,
                   help="graph snapshot (graph mode; built there if missing)")
    r.add_argument("--log-dir", default=None)
    r.add_argument("--max-steps", type=int, default=MAX_STEPS)
    r.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S,
                   help="wall-clock limit in seconds")
    r.add_argument("--temperature", type=float, default=None)
    r.add_argument("--system-prompt-file", default=None)
    r.add_argument("--chat-template-kwargs-json", default=None,
                   help="JSON object passed as chat_template_kwargs")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    workdir = Path(args.workdir).resolve()
    # ozagia.core.memory reads its layout from $OZAGIA_ROOT on import.
    os.environ["OZAGIA_ROOT"] = str(workdir)
    try:
        api_key = read_api_key(env_name=args.api_key_env, file=args.api_key_file)
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
        system = (Path(args.system_prompt_file).read_text(encoding="utf-8")
                  if args.system_prompt_file else None)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:
        template_kwargs = (json.loads(args.chat_template_kwargs_json)
                           if args.chat_template_kwargs_json is not None else None)
        if template_kwargs is not None and not isinstance(template_kwargs, dict):
            raise ValueError("chat template kwargs must be a JSON object")
    except (ValueError, json.JSONDecodeError) as e:
        print(f"error: invalid chat template kwargs: {e}", file=sys.stderr)
        return 2
    summary = run(workdir, prompt, mode=args.mode, base_url=args.base_url,
                  model=args.model, api_key=api_key, max_steps=args.max_steps,
                  timeout_s=args.timeout, temperature=args.temperature,
                  system_prompt=system, log_dir=args.log_dir, dump=args.dump,
                  chat_template_kwargs=template_kwargs)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return int(summary["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
