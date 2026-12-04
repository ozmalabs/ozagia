"""A loopback-first project console over Ozagia reports and journal operations.

The console is a thin local shell.  It composes:

* ``core.status.status`` for the repository snapshot;
* ``core.apertures`` and ``core.view`` for graph projections;
* ``core.worktree.check`` for worktree, branch and drift checks;
* ``core.resources.status`` for host observation;
* ``core.testing.plan`` for a deterministic test-selection plan;
* ``core.research_ui`` for recorded research views;
* ``core.files`` for the created-file ledger;
* ``core.actions`` for a list and preview of process actions.

It can append reviewed project-scoped work and operator-confirmed evidence
through the canonical outcomes journal. It never edits repository files, applies host actions, builds
or refreshes the graph, calls a model or makes a network request. By default
the only listener is a loopback HTTP server. A token (or the cookie
set after a token-authenticated request) is required for every ``/api/*``
endpoint.

Usage::

    python -m ozagia.console --root . --port 0 --open
    python -m ozagia.console --root . --host 127.0.0.1 --port 8765

The console deliberately has no static-file route.  Unknown paths are 404s;
there is no directory traversal surface.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import re
import secrets
import socket
import sys
import threading
import time
import urllib.parse
import webbrowser
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable, Mapping

from ozagia.config import repo_root, state_path
from ozagia.core import actions as core_actions
from ozagia.core import apertures as core_apertures
from ozagia.core import files as core_files
from ozagia.core import research_ui as core_research_ui
from ozagia.core import resources as core_resources
from ozagia.core import status as core_status
from ozagia.core import testing as core_testing
from ozagia.core import view as core_view
from ozagia.core import worktree as core_worktree
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeError,
    OutcomeIntegrityError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.project_workspace import (
    MAX_INTENTS_PER_PROJECT,
    ProjectRegistration,
    project_workspace,
)
from ozagia.core.outcomes.store import OutcomeStore

LOGGER = logging.getLogger("ozagia.console")

SCHEMA = 1
COOKIE_NAME = "ozagia_console"
COOKIE_MAX_AGE = 12 * 60 * 60
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 0
DEFAULT_TOP = 10
DEFAULT_FILES_LIMIT = 200
MAX_FILES_LIMIT = 1000
MAX_ORPHANS = 200
MAX_QUERY_BYTES = 4_096
MAX_QUERY_PARAMS = 32
MAX_PARAM_KEY = 64
MAX_PARAM_VALUE = 1_024
MAX_REQUEST_TARGET = 8_192
MAX_MUTATION_BODY = 16_384
MAX_VIEW_DEPTH = 32
MAX_TOP = 50
RATE_LIMIT_REQUESTS = 240
RATE_LIMIT_WINDOW_S = 10.0
SERVER_TIMEOUT_S = 20.0

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_INVESTIGATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@{}~^-]{0,127}$")
_TASK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_APERTURE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$")
_NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,128}$")
_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_CLASSIFICATION_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_STATUS_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
_TOKEN_QUERY_RE = re.compile(r"(token=)[^&\s\"']+")
_LOOPBACK_NAMES = frozenset({"localhost", "localhost.", "127.0.0.1", "::1"})


class ConsoleError(ValueError):
    """The console request or configuration is invalid."""


class RequestError(Exception):
    """An HTTP-facing error with a stable JSON code."""

    def __init__(self, status: int, code: str, message: str, *,
                 headers: Mapping[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


@dataclass
class _RateLimiter:
    """A small per-client sliding-window limiter."""

    limit: int = RATE_LIMIT_REQUESTS
    window_s: float = RATE_LIMIT_WINDOW_S
    _hits: dict[str, deque[float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            queue = self._hits.get(key)
            if queue is None:
                queue = deque()
                self._hits[key] = queue
            cutoff = now - self.window_s
            while queue and queue[0] <= cutoff:
                queue.popleft()
            if len(queue) >= self.limit:
                return False
            queue.append(now)
            if len(self._hits) > 1_024:
                for old_key, old_queue in list(self._hits.items()):
                    if not old_queue or old_queue[-1] <= cutoff:
                        self._hits.pop(old_key, None)
            return True


@dataclass(frozen=True)
class ConsoleState:
    root: Path
    token: str
    host: str
    display_host: str
    remote: bool
    projects: tuple[ProjectRegistration, ...] = ()
    manage_registry: bool = True
    limiter: _RateLimiter = field(default_factory=_RateLimiter)


class ConsoleServer(ThreadingHTTPServer):
    """A threaded HTTP server carrying the console's immutable state."""

    daemon_threads = True
    allow_reuse_address = True
    block_on_close = False

    def __init__(self, server_address: tuple[str, int],
                 handler_class: type[BaseHTTPRequestHandler], *,
                 state: ConsoleState) -> None:
        self.state = state
        super().__init__(server_address, handler_class)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        query = urllib.parse.urlencode({"token": self.state.token})
        host = self.state.display_host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{self.port}/?{query}"


# --------------------------------------------------------------------------- #
# validation and configuration
# --------------------------------------------------------------------------- #
def _loopback_host(host: str) -> bool:
    name = host.strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    if name.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(name.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _bind_host(host: str) -> tuple[str, int]:
    name = host.strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    if name.lower() in {"localhost", "localhost."}:
        name = "127.0.0.1"
    family = socket.AF_INET
    try:
        address = ipaddress.ip_address(name.split("%", 1)[0])
        if address.version == 6:
            family = socket.AF_INET6
    except ValueError:
        pass
    return name, family


def _display_host(host: str) -> str:
    name = host.strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    if name.lower() in {"localhost", "localhost."}:
        return "127.0.0.1"
    if name in {"0.0.0.0", "::"}:
        return "127.0.0.1"
    return name


def _token(value: str | None, *, remote: bool) -> str:
    if value is None:
        if remote:
            raise ConsoleError(
                "a non-loopback host requires an explicit --token value")
        value = secrets.token_urlsafe(32)
    if not isinstance(value, str) or not _TOKEN_RE.fullmatch(value):
        raise ConsoleError(
            "token must be 1-128 characters from A-Z, a-z, 0-9, '-' and '_'")
    return value


def _port(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 65535:
        raise ConsoleError("port must be an integer between 0 and 65535")
    return value


def create_server(root: str | Path, *, host: str = DEFAULT_HOST,
                  port: int = DEFAULT_PORT, token: str | None = None,
                  allow_remote: bool = False,
                  projects: Iterable[ProjectRegistration] | None = None,
                  manage_registry: bool = True) -> ConsoleServer:
    """Create (but do not serve) a bound console server.

    Binding a non-loopback address is refused unless ``allow_remote=True`` and
    an explicit token is supplied.  No request is accepted until
    ``serve_forever`` is called.
    """
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise ConsoleError(f"repository root does not exist: {root_path}")
    project_rows = tuple(projects or ())
    if projects is None:
        project_rows = (ProjectRegistration(
            project_id="local", name=root_path.name or "Local project",
            root=root_path),)
    if not isinstance(host, str) or not host.strip():
        raise ConsoleError("host must be a non-empty string")
    if not _loopback_host(host) and not allow_remote:
        raise ConsoleError(
            f"refusing non-loopback host {host!r}; the console is loopback-only "
            "(pass --allow-remote with an explicit token to override)")
    if not _loopback_host(host) and token is None:
        raise ConsoleError(
            "a non-loopback host requires an explicit --token value")
    token_value = _token(token, remote=not _loopback_host(host))
    bind_host, family = _bind_host(host)
    limiter = _RateLimiter()
    state = ConsoleState(
        root=root_path, token=token_value, host=bind_host,
        display_host=_display_host(host), remote=not _loopback_host(host),
        projects=project_rows,
        manage_registry=manage_registry,
        limiter=limiter,
    )

    class _Server(ConsoleServer):
        address_family = family

    try:
        return _Server((bind_host, _port(port)), _ConsoleHandler, state=state)
    except OSError as exc:
        raise ConsoleError(f"cannot bind {bind_host}:{port}: {exc}") from None


def serve(root: str | Path, *, host: str = DEFAULT_HOST,
          port: int = DEFAULT_PORT, token: str | None = None,
          open_browser: bool = False,
          allow_remote: bool = False,
          projects: Iterable[ProjectRegistration] | None = None,
          manage_registry: bool = True) -> None:
    """Serve the project console until Ctrl-C or ``shutdown()``.

    The URL is printed with its token.  With ``open_browser`` the default
    browser is asked to open that exact loopback URL.
    """
    server = create_server(root, host=host, port=port, token=token,
                           allow_remote=allow_remote, projects=projects,
                           manage_registry=manage_registry)
    url = server.url
    print(f"ozagia project console: {url}", flush=True)
    print("Security: the URL and cookie are bearer credentials. Do not share "
          "them.", flush=True)
    if server.state.remote:
        print("WARNING: a non-loopback host is bound. HTTP is unencrypted; "
              "use only on a trusted network.", file=sys.stderr, flush=True)
    else:
        print("Binding: loopback only.", flush=True)
    print("Press Ctrl-C to stop.", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # pragma: no cover - browser launch is best effort
            LOGGER.warning("could not open a browser", exc_info=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\nozagia console stopped.")
    finally:
        server.server_close()


# --------------------------------------------------------------------------- #
# query parsing
# --------------------------------------------------------------------------- #
def _parse_query(raw: str) -> dict[str, str]:
    if len(raw.encode("utf-8", "replace")) > MAX_QUERY_BYTES:
        raise RequestError(HTTPStatus.REQUEST_URI_TOO_LONG, "query_too_large",
                           f"query string exceeds {MAX_QUERY_BYTES} bytes")
    if not raw:
        return {}
    pieces = raw.split("&")
    if len(pieces) > MAX_QUERY_PARAMS:
        raise RequestError(HTTPStatus.BAD_REQUEST, "too_many_parameters",
                           f"query string has more than {MAX_QUERY_PARAMS} parameters")
    params: dict[str, str] = {}
    for piece in pieces:
        if not piece:
            continue
        key, _, value = piece.partition("=")
        key = urllib.parse.unquote_plus(key)
        value = urllib.parse.unquote_plus(value)
        if not key or len(key) > MAX_PARAM_KEY:
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                               "query parameter name is empty or too long")
        if len(value) > MAX_PARAM_VALUE:
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                               f"query parameter {key!r} is too long")
        if key in params:
            raise RequestError(HTTPStatus.BAD_REQUEST, "duplicate_parameter",
                               f"query parameter {key!r} is repeated")
        params[key] = value
    return params


def _only(params: Mapping[str, str], allowed: Iterable[str]) -> None:
    unknown = sorted(set(params) - set(allowed) - {"token"})
    if unknown:
        raise RequestError(
            HTTPStatus.BAD_REQUEST, "unsupported_parameter",
            "unsupported query parameter(s): " + ", ".join(unknown))


def _text_param(params: Mapping[str, str], name: str, *, default: str | None,
                pattern: Any = None, label: str | None = None) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return default
    if pattern is not None and not pattern.fullmatch(value):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                           f"{label or name} has an invalid value")
    return value


def _int_param(params: Mapping[str, str], name: str, *, default: int,
               minimum: int, maximum: int) -> int:
    value = params.get(name)
    if value is None or value == "":
        return default
    if not value.isascii() or not value.isdigit():
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                           f"{name} must be an integer")
    number = int(value)
    if not minimum <= number <= maximum:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                           f"{name} must be between {minimum} and {maximum}")
    return number


def _float_param(params: Mapping[str, str], name: str, *,
                 minimum: float, maximum: float) -> float | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except ValueError:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                           f"{name} must be a number") from None
    if not minimum <= number <= maximum:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                           f"{name} must be between {minimum:g} and {maximum:g}")
    return number


def _bool_param(params: Mapping[str, str], name: str) -> bool:
    value = (params.get(name) or "").lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off", ""}:
        return False
    raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                       f"{name} must be a boolean")


# --------------------------------------------------------------------------- #
# API payloads
# --------------------------------------------------------------------------- #
def _status_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, {"top"})
    if params.get("top") in (None, ""):
        return core_status.status(root)
    top = _int_param(params, "top", default=DEFAULT_TOP, minimum=0,
                     maximum=MAX_TOP)
    return core_status.status(root, top=top)


def _apertures_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, set())
    return core_apertures.available_apertures(root)


def _view_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, {"aperture", "depth", "node"})
    aperture = _text_param(params, "aperture", default="architecture",
                           pattern=_APERTURE_RE, label="aperture")
    depth_raw = params.get("depth")
    depth: int | None = None
    if depth_raw not in (None, ""):
        if not depth_raw.isascii() or not depth_raw.isdigit():
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                               "depth must be an integer >= 0")
        depth = int(depth_raw)
        if depth > MAX_VIEW_DEPTH:
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                               f"depth must be <= {MAX_VIEW_DEPTH}")
    node = _text_param(params, "node", default=None)
    graph_path = state_path(root, "graph.json")
    if not graph_path.is_file():
        raise RequestError(
            HTTPStatus.NOT_FOUND, "missing_graph",
            f"graph snapshot not found: {graph_path}. Build the index first "
            "(python -m ozagia.core.memory build); the console never builds it.")
    try:
        graph = core_view.read_graph(graph_path)
    except FileNotFoundError:
        raise RequestError(HTTPStatus.NOT_FOUND, "missing_graph",
                           "graph snapshot disappeared before it could be read")
    except core_view.ViewError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_graph", str(exc)) from None
    try:
        definition = core_apertures.get_aperture(aperture, root=root)
    except core_apertures.ApertureError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "unknown_aperture",
                           str(exc)) from None
    kwargs: dict[str, Any] = {"root": root, "source": graph_path}
    if depth is not None:
        kwargs["depth"] = depth
    if node:
        kwargs["scope_root"] = node
    try:
        return core_view.build_view(graph, definition, **kwargs)
    except core_view.ViewError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_view", str(exc)) from None


def _worktree_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, {"base"})
    if params.get("base") in (None, ""):
        return core_worktree.check(root)
    base = _text_param(params, "base", default="main", pattern=_REF_RE,
                       label="base")
    return core_worktree.check(root, base=base)


def _resources_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, set())
    return core_resources.status(root)


def _testing_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, {"base", "head", "task"})
    base = _text_param(params, "base", default="HEAD", pattern=_REF_RE,
                       label="base")
    head = _text_param(params, "head", default=None, pattern=_REF_RE,
                       label="head")
    task = _text_param(params, "task", default=None, pattern=_TASK_RE,
                       label="task class")
    return core_testing.plan(root, base=base, head=head, task_class=task)


def _research_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, {"investigation", "view"})
    investigation = _text_param(
        params, "investigation", default=None, pattern=_INVESTIGATION_RE,
        label="investigation")
    if investigation is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "missing_parameter",
                           "investigation is required")
    view = _text_param(params, "view", default="library")
    if view not in core_research_ui.VIEWS:
        raise RequestError(
            HTTPStatus.BAD_REQUEST, "unknown_research_view",
            "view must be one of " + ", ".join(core_research_ui.VIEWS))
    try:
        state, graph_path = core_research_ui.load_state(
            investigation, root=root)
    except core_research_ui.ResearchUIError as exc:
        message = str(exc)
        if "not found" in message:
            raise RequestError(HTTPStatus.NOT_FOUND, "missing_investigation",
                               message) from None
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_investigation",
                           message) from None
    try:
        return core_research_ui.build_research_view(
            state, view, root=root, source=graph_path,
            investigation_id=investigation)
    except core_research_ui.ResearchUIError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_view",
                           str(exc)) from None


def _files_payload(root: Path, params: Mapping[str, str]) -> dict[str, Any]:
    _only(params, {"classification", "status", "limit"})
    classification = _text_param(
        params, "classification", default=None,
        pattern=_CLASSIFICATION_RE, label="classification")
    status = _text_param(params, "status", default="active",
                         pattern=_STATUS_RE, label="status")
    limit = _int_param(params, "limit", default=DEFAULT_FILES_LIMIT,
                       minimum=1, maximum=MAX_FILES_LIMIT)
    filters: dict[str, Any] = {}
    if "classification" in params:
        filters["classification"] = (
            None if classification in (None, "all") else classification)
    if "status" in params:
        filters["status"] = None if status in (None, "all") else status
    if "limit" in params:
        filters["limit"] = limit
    records = (core_files.list_files(root, **filters) if filters
               else core_files.list_files(root))
    orphan_rows = core_files.orphans(root)
    ledger = core_files.ledger_path(root)
    return {
        "schema": SCHEMA,
        "read_only": True,
        "ledger": {
            "path": str(ledger),
            "present": ledger.is_file(),
        },
        "records": records,
        "list": records,
        "orphans": orphan_rows[:MAX_ORPHANS],
        "counts": {
            "records": len(records),
            "records_limit": limit,
            "orphans": len(orphan_rows),
            "orphans_shown": min(len(orphan_rows), MAX_ORPHANS),
        },
        "omitted": {
            "records": "at most the requested limit are returned",
            "orphans": (f"orphans are capped at {MAX_ORPHANS}"
                        if len(orphan_rows) > MAX_ORPHANS else "none"),
        },
    }


def _action_preview(root: Path, action: str, args: Mapping[str, Any]) -> dict[str, Any]:
    """Describe an action without issuing a one-time apply token.

    ``core.actions.preview`` is deliberately not called: it writes a pending
    token under the state directory.  The console is read-only, so it uses the
    same canonical argument validation and preview dispatch but skips token
    issuance entirely. Host-action apply is not exposed by this server.
    """
    canonical = core_actions._canonical(action, args)  # noqa: SLF001
    result = core_actions._dispatch_preview(  # noqa: SLF001
        root, action, canonical, core_actions.ActionContext())
    payload = result.to_dict()
    payload["mode"] = "preview"
    payload["confirmation"] = None
    payload["apply_available"] = False
    payload["read_only"] = True
    payload["note"] = (
        "Console preview only. No confirmation token was issued and this "
        "server has no host-action apply endpoint.")
    return payload


def _actions_payload(root: Path, params: Mapping[str, str]) -> Any:
    _only(params, {
        "action", "name", "scope", "max_bytes", "wait", "idle_timeout",
        "live", "network",
    })
    action = _text_param(params, "action", default=None)
    if action is None:
        # The list mode mirrors ``core.actions.list_actions`` directly. This
        # server has no host-action apply endpoint; preview is requested separately.
        return core_actions.list_actions()
    name = _text_param(params, "name", default=None, pattern=_NAME_RE,
                       label="name")
    scope = _text_param(params, "scope", default=None)
    if scope not in (None, "project", "user"):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter",
                           "scope must be project or user")
    args: dict[str, Any] = {}
    if name is not None:
        args["name"] = name
    if scope is not None:
        args["scope"] = scope
    if params.get("max_bytes") not in (None, ""):
        args["max_bytes"] = _int_param(
            params, "max_bytes", default=4_096, minimum=0, maximum=65_536)
    wait = _float_param(params, "wait", minimum=0.0, maximum=600.0)
    if wait is not None:
        args["wait_s"] = wait
    idle = _float_param(params, "idle_timeout", minimum=0.0, maximum=86_400.0)
    if idle is not None:
        args["idle_timeout_s"] = idle
    if "live" in params:
        args["live"] = _bool_param(params, "live")
    if "network" in params:
        args["network"] = _bool_param(params, "network")
    return _action_preview(root, action, args)


def _projects_payload(projects: tuple[ProjectRegistration, ...],
                      params: Mapping[str, str]) -> dict[str, Any]:
    _only(params, {"project_id", "limit"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    limit = _int_param(params, "limit", default=MAX_INTENTS_PER_PROJECT,
                       minimum=1, maximum=MAX_INTENTS_PER_PROJECT)
    try:
        return project_workspace(projects, project_id=project_id, limit=limit)
    except KeyError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           str(exc).strip("'")) from None
    except ValueError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_request",
                           str(exc)) from None


def _link_project_intent(projects: tuple[ProjectRegistration, ...],
                         payload: Any) -> dict[str, Any]:
    if (not isinstance(payload, dict)
            or set(payload) != {"project_id", "intent_id", "idempotency_key"}):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_link",
                           "project link requires project_id, intent_id and idempotency_key")
    project_id = payload.get("project_id")
    intent_id = payload.get("intent_id")
    idempotency_key = payload.get("idempotency_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_link",
                           "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_link",
                           "intent_id is invalid")
    if (not isinstance(idempotency_key, str)
            or not _IDEMPOTENCY_RE.fullmatch(idempotency_key)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_link",
                           "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    try:
        result = store.link_project(
            intent_id, project_id, primary=True, provenance="local-console",
            actor="local-console-operator", idempotency_key=idempotency_key)
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "project_link_conflict",
                           str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "project_link_target_not_found",
                           str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                           str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_link",
                           str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE,
                           "project_link_operation_failed", str(exc)) from None
    return {"schema": "ozagia.console.project_link_result.v1",
            "project_id": project_id, **result}


def _create_project_intent(projects: tuple[ProjectRegistration, ...],
                           payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "requested_outcome", "criteria",
                "submit_key", "link_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_intent",
                           "project intent request requires the documented fields")
    project_id, intent_id = payload.get("project_id"), payload.get("intent_id")
    requested, criteria = payload.get("requested_outcome"), payload.get("criteria")
    submit_key, link_key = payload.get("submit_key"), payload.get("link_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_intent", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_intent", "intent_id is invalid")
    if not isinstance(requested, str) or not requested.strip() or len(requested) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_intent", "requested_outcome must contain 1-4000 characters")
    if (not isinstance(criteria, list) or len(criteria) > 32
            or any(not isinstance(item, str) or not item.strip() or len(item) > 300
                   for item in criteria)
            or len(set(criteria)) != len(criteria)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_intent", "criteria must be a unique list of at most 32 non-empty strings (300 characters each)")
    if any(not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key)
           for key in (submit_key, link_key)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_intent", "idempotency keys are invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    try:
        submitted = store.submit_intent(
            requested.strip(), criteria=[item.strip() for item in criteria],
            project_ref=project_id, intent_id=intent_id,
            actor="local-console-operator", idempotency_key=submit_key)
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "project_intent_conflict", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_intent", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "project_intent_failed", str(exc)) from None
    try:
        linked = store.link_project(
            intent_id, project_id, primary=True, provenance="local-console",
            actor="local-console-operator", idempotency_key=link_key)
    except OutcomeError as exc:
        raise RequestError(
            HTTPStatus.SERVICE_UNAVAILABLE, "project_intent_link_pending",
            f"intent {intent_id} was submitted at {submitted['record_id']}, but its project link is pending: {exc}; retry the same request or link it from the standalone intents list") from None
    return {"schema": "ozagia.console.project_intent_result.v1",
            "project_id": project_id, "read_only": False,
            "intent_id": intent_id, "submit_record_id": submitted["record_id"],
            "link_record_id": linked["record_id"],
            "duplicate": submitted["duplicate"] and linked["duplicate"]}


def _record_project_decision(projects: tuple[ProjectRegistration, ...],
                             payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "gate_id", "revision_hash",
                "decision", "detail", "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision",
                           "decision request requires the documented fields")
    project_id, intent_id, gate_id = (payload.get("project_id"),
                                      payload.get("intent_id"),
                                      payload.get("gate_id"))
    revision, decision = payload.get("revision_hash"), payload.get("decision")
    detail, key = payload.get("detail"), payload.get("idempotency_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision", "intent_id is invalid")
    if not isinstance(gate_id, str) or not _REF_RE.fullmatch(gate_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision", "gate_id is invalid")
    if not isinstance(revision, str) or not _HASH_RE.fullmatch(revision):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision", "revision_hash is invalid")
    if not isinstance(decision, str) or decision not in {"approved", "rejected"}:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision", "decision must be approved or rejected")
    if not isinstance(detail, str) or not detail.strip() or len(detail) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision", "decision detail is required")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision", "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    from ozagia.core.outcomes.gates import decide_gate, gate_status
    from ozagia.core.outcomes.operator_confirmation import (
        confirm_local_gate_decision,
    )
    try:
        state = store.materialize()
        intent = state.intent(intent_id)
        gate = state.gates.get(gate_id)
        if gate is None or gate.intent_id != intent_id:
            raise OutcomeNotFoundError(f"gate {gate_id!r} does not exist for this intent")
        if intent.revision_hash != revision:
            raise OutcomeStaleError("intent revision changed; review the current gate")
        active_project_link = any(
            link.intent_id == intent_id
            and link.payload.get("project_id") == project_id
            for link in state.project_links.values())
        if not active_project_link:
            raise OutcomeTransitionError("intent is not actively linked to this project")
        status = gate_status(store, intent_id, gate_id)
        if status.status == decision:
            operator = "local-console-operator"
        elif status.status == "pending":
            operator = confirm_local_gate_decision(gate_id, decision, gate.payload)
        else:
            raise OutcomeTransitionError(
                f"gate is {status.status}; only a pending current gate can be decided")
        result = decide_gate(
            store, intent_id, gate_id, decision,
            revision_hash=revision, detail=detail.strip(), actor=operator,
            idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_project_decision", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "project_decision_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "project_decision_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "project_decision_refused", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "project_decision_failed", str(exc)) from None
    return {"schema": "ozagia.console.project_decision_result.v1",
            "project_id": project_id, "read_only": False,
            "record_id": result["decision_ref"], **result}


def _record_project_evidence(projects: tuple[ProjectRegistration, ...],
                             payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "revision_hash", "evidence_id",
                "source", "method", "freshness", "refs", "artifact_digest",
                "coverage", "detail", "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence",
                           "evidence request requires the documented fields")
    project_id, intent_id = payload["project_id"], payload["intent_id"]
    revision, evidence_id = payload["revision_hash"], payload["evidence_id"]
    source, method, freshness = (payload["source"], payload["method"],
                                 payload["freshness"])
    refs, artifact = payload["refs"], payload["artifact_digest"]
    coverage, detail, key = (payload["coverage"], payload["detail"],
                             payload["idempotency_key"])
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "intent_id is invalid")
    if not isinstance(revision, str) or not _HASH_RE.fullmatch(revision):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "revision_hash is invalid")
    if evidence_id is not None and (
            not isinstance(evidence_id, str) or not _REF_RE.fullmatch(evidence_id)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "evidence_id is invalid")
    if not isinstance(source, str) or not source.strip() or len(source) > 128:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "source is required")
    if method is not None and (not isinstance(method, str) or len(method) > 128):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "method is invalid")
    if (not isinstance(freshness, str)
            or freshness not in {"current", "stale", "unknown", "absent"}):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "freshness is invalid")
    if (not isinstance(refs, list) or not refs or len(refs) > 32
            or any(not isinstance(ref, str) or not _REF_RE.fullmatch(ref)
                   for ref in refs)
            or len(set(refs)) != len(refs)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence",
                           "refs must be a unique non-empty list of at most 32 references")
    if artifact is not None and (
            not isinstance(artifact, str) or not _REF_RE.fullmatch(artifact)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "artifact_digest is invalid")
    if coverage is not None and (not isinstance(coverage, str) or len(coverage) > 512):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "coverage is invalid")
    if detail is not None and (not isinstance(detail, str) or len(detail) > 4000):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "detail is invalid")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    from ozagia.core.outcomes.operator_confirmation import confirm_local_evidence
    try:
        state = store.materialize()
        intent = state.intent(intent_id)
        if intent.revision_hash != revision:
            raise OutcomeStaleError("intent revision changed; review current evidence context")
        if not any(
                link.intent_id == intent_id
                and link.payload.get("project_id") == project_id
                for link in state.project_links.values()):
            raise OutcomeTransitionError("intent is not actively linked to this project")
        actor = confirm_local_evidence(
            intent_id=intent_id, evidence_id=evidence_id, source=source.strip(),
            method=method.strip() if method else None, freshness=freshness,
            revision_hash=revision, refs=refs, artifact_digest=artifact,
            coverage=coverage.strip() if coverage else None,
            detail=detail.strip() if detail else None)
        result = store.record_evidence(
            intent_id, evidence_id=evidence_id, source=source.strip(),
            method=method.strip() if method else None, freshness=freshness,
            revision_hash=revision, refs=refs, artifact_digest=artifact,
            coverage=coverage.strip() if coverage else None,
            detail=detail.strip() if detail else None,
            require_current_revision=True, actor=actor,
            idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_project_evidence", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "project_evidence_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "project_evidence_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "project_evidence_refused", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "project_evidence_failed", str(exc)) from None
    return {"schema": "ozagia.console.project_evidence_result.v1",
            "project_id": project_id, "read_only": False, **result}


def _project_registry_payload(root: Path) -> dict[str, Any]:
    from ozagia.core.project_registry import read_registry
    data = read_registry(root)
    return {"schema": "ozagia.project_registry_view.v1",
            "managed": True, "present": data["present"],
            "revision": data["revision"],
            "projects": data["projects"],
            "history": data["history"][-50:]}


def _mutate_project_registry(root: Path, payload: Any) -> dict[str, Any]:
    from ozagia.core.project_registry import (
        ProjectRegistryError,
        add_project,
        archive_project,
        restore_project,
        update_project,
    )
    if not isinstance(payload, dict) or not isinstance(payload.get("action"), str):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_request",
                           "project registry request requires an action")
    action = payload["action"]
    project_id = payload.get("project_id")

    def repository_path(value: Any) -> Path:
        if not isinstance(value, str) or not value.strip():
            raise ProjectRegistryError("repository must be a non-empty path")
        path = Path(value).expanduser()
        return path if path.is_absolute() else root / path

    try:
        if action == "add":
            if set(payload) != {"action", "project_id", "name", "repository",
                                "state_dir"}:
                raise ProjectRegistryError("add requires project_id, name, repository and state_dir")
            result = add_project(root, project_id, payload["name"],
                                 repository_path(payload["repository"]),
                                 state_dir=payload["state_dir"])
        elif action == "update":
            if set(payload) != {"action", "project_id", "name", "repository",
                                "state_dir", "use_default_state_dir"}:
                raise ProjectRegistryError("update requires the complete project metadata fields")
            if not isinstance(payload["use_default_state_dir"], bool):
                raise ProjectRegistryError("use_default_state_dir must be boolean")
            result = update_project(
                root, project_id, name=payload["name"],
                repository=repository_path(payload["repository"]),
                state_dir=payload["state_dir"],
                use_default_state_dir=payload["use_default_state_dir"])
        elif action in {"archive", "restore"}:
            if set(payload) != {"action", "project_id"}:
                raise ProjectRegistryError(f"{action} requires only project_id")
            operation = archive_project if action == "archive" else restore_project
            result = operation(root, project_id)
        else:
            raise ProjectRegistryError("unsupported project registry action")
    except ProjectRegistryError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_request",
                           str(exc)) from None
    return {"schema": "ozagia.project_registry_mutation.v1",
            "action": action, "project": result}


def _add_project_work(projects: tuple[ProjectRegistration, ...],
                      payload: Any) -> dict[str, Any]:
    """Append one explicitly scoped work item using the journal operation."""
    allowed = {"project_id", "intent_id", "project_link_id", "title",
               "kind", "revision_hash", "depends_on", "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != allowed:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "work request must contain exactly the documented fields")
    project_id = payload.get("project_id")
    intent_id = payload.get("intent_id")
    project_link_id = payload.get("project_link_id")
    title = payload.get("title")
    kind = payload.get("kind")
    revision_hash = payload.get("revision_hash")
    idempotency_key = payload.get("idempotency_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "intent_id is invalid")
    if not isinstance(project_link_id, str) or not _REF_RE.fullmatch(project_link_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "project_link_id is required and invalid")
    if not isinstance(title, str) or not title.strip() or len(title) > 256:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "title must contain 1-256 characters")
    if not isinstance(kind, str) or not kind.strip() or len(kind) > 128:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "kind must contain 1-128 characters")
    if not isinstance(revision_hash, str) or not _HASH_RE.fullmatch(revision_hash):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "revision_hash must be a SHA-256 hex digest")
    if (not isinstance(idempotency_key, str)
            or not _IDEMPOTENCY_RE.fullmatch(idempotency_key)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "idempotency_key is invalid")
    dependencies = payload.get("depends_on")
    if (not isinstance(dependencies, list) or len(dependencies) > 64
            or any(not isinstance(item, str) or not _REF_RE.fullmatch(item)
                   for item in dependencies)
            or len(set(dependencies)) != len(dependencies)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "depends_on must be a unique list of at most 64 work IDs")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    try:
        result = store.add_work(
            intent_id, title.strip(), kind=kind.strip(),
            revision_hash=revision_hash, project_ref=project_id,
            project_link_id=project_link_id, depends_on=dependencies,
            actor="local-console-operator", idempotency_key=idempotency_key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_revision", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "work_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "work_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                           str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "outcome_operation_failed",
                           str(exc)) from None
    return {"schema": "ozagia.console.work_add_result.v1",
            "project_id": project_id, "read_only": False, **result}


def _require_project_work_scope(store: OutcomeStore, project_id: str,
                                intent_id: str, work_id: str) -> None:
    """Ensure a project route only operates on work linked to that project."""
    state = store.materialize()
    state.intent(intent_id)
    work = state.work.get(work_id)
    if work is None or work.intent_id != intent_id:
        raise OutcomeNotFoundError(f"work {work_id!r} does not exist for this intent")
    link = state.project_links.get(work.project_link_id or "")
    if (link is None or work.project_ref != project_id
            or link.payload.get("project_id") != project_id
            or work.project_link_id not in state.project_link_ids):
        raise OutcomeTransitionError("work is not actively linked to this project")


def _cancel_queued_project_work(projects: tuple[ProjectRegistration, ...],
                                payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "work_id", "revision_hash",
                "reason", "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition",
                           "queued-work cancellation requires the documented fields")
    project_id, intent_id, work_id = (payload.get("project_id"),
                                      payload.get("intent_id"),
                                      payload.get("work_id"))
    revision_hash, reason, key = (payload.get("revision_hash"),
                                  payload.get("reason"),
                                  payload.get("idempotency_key"))
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition", "intent_id is invalid")
    if not isinstance(work_id, str) or not _REF_RE.fullmatch(work_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition", "work_id is invalid")
    if not isinstance(revision_hash, str) or not _HASH_RE.fullmatch(revision_hash):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition", "revision_hash is invalid")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition", "reason is required")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition", "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    try:
        _require_project_work_scope(store, project_id, intent_id, work_id)
        result = store.transition_work(
            intent_id, work_id, "cancelled", reason=reason.strip(),
            expected_state="queued", expected_revision_hash=revision_hash,
            actor="local-console-operator", idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_work", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "work_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "work_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_transition", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "work_transition_failed", str(exc)) from None
    return {"schema": "ozagia.console.work_transition_result.v1",
            "project_id": project_id, "read_only": False, **result}


def _start_project_attempt(projects: tuple[ProjectRegistration, ...],
                           payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "work_id", "revision_hash",
                "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start",
                           "attempt start requires the documented fields")
    project_id, intent_id, work_id = (payload.get("project_id"),
                                      payload.get("intent_id"),
                                      payload.get("work_id"))
    revision, key = payload.get("revision_hash"), payload.get("idempotency_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start", "intent_id is invalid")
    if not isinstance(work_id, str) or not _REF_RE.fullmatch(work_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start", "work_id is invalid")
    if not isinstance(revision, str) or not _HASH_RE.fullmatch(revision):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start", "revision_hash is invalid")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start", "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    try:
        _require_project_work_scope(store, project_id, intent_id, work_id)
        result = store.start_attempt(
            intent_id, work_id, revision_hash=revision,
            actor="local-console-operator", idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_work", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "attempt_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "attempt_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "attempt_not_startable", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "attempt_start_failed", str(exc)) from None
    return {"schema": "ozagia.console.attempt_start_result.v1",
            "project_id": project_id, "read_only": False, **result}


def _finish_project_attempt(projects: tuple[ProjectRegistration, ...],
                            payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "attempt_id", "outcome",
                "detail", "evidence_refs", "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish",
                           "attempt finish requires the documented fields")
    project_id, intent_id, attempt_id = (payload.get("project_id"),
                                         payload.get("intent_id"),
                                         payload.get("attempt_id"))
    outcome, detail = payload.get("outcome"), payload.get("detail")
    refs, key = payload.get("evidence_refs"), payload.get("idempotency_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "intent_id is invalid")
    if not isinstance(attempt_id, str) or not _REF_RE.fullmatch(attempt_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "attempt_id is invalid")
    if not isinstance(outcome, str) or outcome not in {
            "succeeded", "failed", "cancelled", "uncertain"}:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "outcome is invalid")
    if not isinstance(detail, str) or not detail.strip() or len(detail) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "detail is required")
    if (not isinstance(refs, list) or len(refs) > 64
            or any(not isinstance(ref, str) or not _REF_RE.fullmatch(ref) for ref in refs)
            or len(set(refs)) != len(refs)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "evidence_refs must be a unique list of at most 64 references")
    if outcome == "succeeded" and not refs:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "success requires current-revision evidence")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_finish", "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor="local-console-operator")
    try:
        state = store.materialize()
        attempt_state = state.attempts.get(attempt_id)
        if attempt_state is None or attempt_state.intent_id != intent_id:
            raise OutcomeNotFoundError(
                f"attempt {attempt_id!r} does not exist for this intent")
        _require_project_work_scope(store, project_id, intent_id,
                                    attempt_state.work_id)
        result = store.finish_attempt(
            intent_id, attempt_id, outcome, detail=detail.strip(),
            evidence_refs=refs, require_current_evidence=(outcome == "succeeded"),
            actor="local-console-operator", idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_attempt", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "attempt_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "attempt_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "attempt_not_finishable", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "attempt_finish_failed", str(exc)) from None
    return {"schema": "ozagia.console.attempt_finish_result.v1",
            "project_id": project_id, "read_only": False, **result}


_ROUTES = {
    "/api/status": _status_payload,
    "/api/apertures": _apertures_payload,
    "/api/view": _view_payload,
    "/api/worktree": _worktree_payload,
    "/api/resources": _resources_payload,
    "/api/testing/plan": _testing_payload,
    "/api/research": _research_payload,
    "/api/files": _files_payload,
    "/api/actions": _actions_payload,
}


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #
def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"object of type {type(value).__name__} is not JSON serializable")


def _json_bytes(payload: Any) -> bytes:
    try:
        text = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                          allow_nan=False, separators=(",", ":"),
                          default=_json_default)
    except (TypeError, ValueError) as exc:
        raise RequestError(HTTPStatus.INTERNAL_SERVER_ERROR, "json_error",
                           "the report could not be serialised") from exc
    return text.encode("utf-8")


def _error_payload(code: str, message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error": {"code": code, "message": message},
    }


class _ConsoleHandler(BaseHTTPRequestHandler):
    server: ConsoleServer
    server_version = "ozagia-console"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = SERVER_TIMEOUT_S
    max_headers = 64

    # -- routing -------------------------------------------------------- #
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._handle()

    def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._handle()

    def do_POST(self) -> None:  # noqa: N802
        self._handle_mutation_post()

    def do_PUT(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_TRACE(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_CONNECT(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def _method_not_allowed(self) -> None:
        self.close_connection = True
        self._send_error(
            HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed",
            "this route does not support the requested method",
            headers={"Allow": "GET, HEAD"})

    def _handle_mutation_post(self) -> None:
        if len(self.requestline) > MAX_REQUEST_TARGET:
            self.close_connection = True
            self._send_error(HTTPStatus.REQUEST_URI_TOO_LONG,
                             "uri_too_long", "request target is too long")
            return
        client = str(self.client_address[0]) if self.client_address else "unknown"
        if not self.server.state.limiter.allow(client):
            self.close_connection = True
            self._send_error(HTTPStatus.TOO_MANY_REQUESTS, "rate_limited",
                             "too many requests; retry shortly",
                             headers={"Retry-After": "1"})
            return
        try:
            split = urllib.parse.urlsplit(self.path)
            params = _parse_query(split.query)
            if split.path not in ("/api/intent/create", "/api/decision/record",
                                  "/api/work/add", "/api/work/cancel",
                                  "/api/work/start", "/api/work/finish",
                                  "/api/project-registry", "/api/project-link",
                                  "/api/evidence/record"):
                self._method_not_allowed()
                return
            if set(params) - {"token"}:
                raise RequestError(HTTPStatus.BAD_REQUEST,
                                   "unsupported_parameter",
                                   "mutations accept no query parameters except token")
            if self.server.state.remote:
                raise RequestError(HTTPStatus.FORBIDDEN, "remote_write_disabled",
                                   "project, work and decision writes are available only on loopback")
            token = params.get("token")
            cookie = self._cookie()
            token_ok = ((token is not None and self._token_ok(token))
                        or (cookie is not None and self._token_ok(cookie)))
            if not token_ok:
                raise RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized",
                                   "missing or invalid token")
            origin = self.headers.get("Origin")
            host = self.headers.get("Host")
            try:
                parsed_origin = urllib.parse.urlsplit(origin or "")
            except ValueError:
                parsed_origin = urllib.parse.SplitResult("", "", "", "", "")
            if (not host or parsed_origin.scheme != "http"
                    or parsed_origin.netloc.lower() != host.lower()
                    or parsed_origin.path not in ("", "/")
                    or parsed_origin.query or parsed_origin.fragment
                    or parsed_origin.username or parsed_origin.password):
                raise RequestError(HTTPStatus.FORBIDDEN, "cross_origin_write",
                                   "mutations require a same-origin browser request")
            if self.headers.get("Transfer-Encoding"):
                raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                                   "invalid_request_body",
                                   "chunked request bodies are not accepted")
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_content_length",
                                   "a valid Content-Length is required") from None
            if length < 1 or length > MAX_MUTATION_BODY:
                raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                                   "invalid_request_body",
                                   f"request body must be 1-{MAX_MUTATION_BODY} bytes")
            if self.headers.get_content_type() != "application/json":
                raise RequestError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                                   "invalid_content_type",
                                   "Content-Type must be application/json")
            raw = self.rfile.read(length)
            if len(raw) != length:
                self.close_connection = True
                raise RequestError(HTTPStatus.BAD_REQUEST, "incomplete_request_body",
                                   "request body ended early")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_json",
                                   "request body must be UTF-8 JSON") from None
            if split.path == "/api/intent/create":
                result = _create_project_intent(self.server.state.projects, payload)
            elif split.path == "/api/decision/record":
                result = _record_project_decision(self.server.state.projects, payload)
            elif split.path == "/api/work/add":
                result = _add_project_work(self.server.state.projects, payload)
            elif split.path == "/api/work/cancel":
                result = _cancel_queued_project_work(self.server.state.projects, payload)
            elif split.path == "/api/work/start":
                result = _start_project_attempt(self.server.state.projects, payload)
            elif split.path == "/api/work/finish":
                result = _finish_project_attempt(self.server.state.projects, payload)
            elif split.path == "/api/project-link":
                result = _link_project_intent(self.server.state.projects, payload)
            elif split.path == "/api/evidence/record":
                result = _record_project_evidence(
                    self.server.state.projects, payload)
            else:
                state = self.server.state
                if not state.manage_registry:
                    raise RequestError(HTTPStatus.FORBIDDEN,
                                       "project_override_active",
                                       "project registry changes are disabled while --project overrides are active")
                result = _mutate_project_registry(state.root, payload)
                from ozagia.core.project_registry import active_registrations
                self.server.state = replace(
                    state, projects=active_registrations(state.root))
            self._send_json(HTTPStatus.CREATED, result)
        except RequestError as exc:
            # A rejected mutation may not have consumed the request body.
            # Do not reuse this HTTP/1.1 connection with unread bytes.
            self.close_connection = True
            self._send_error(exc.status, exc.code, exc.message,
                             headers=exc.headers)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # pragma: no cover - defensive boundary
            LOGGER.exception("unhandled project mutation error")
            self.close_connection = True
            self._send_error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error",
                             "the work item could not be added")

    def _handle(self) -> None:
        if len(self.requestline) > MAX_REQUEST_TARGET:
            self.close_connection = True
            self._send_error(HTTPStatus.REQUEST_URI_TOO_LONG,
                             "uri_too_long", "request target is too long")
            return
        client = str(self.client_address[0]) if self.client_address else "unknown"
        if not self.server.state.limiter.allow(client):
            self.close_connection = True
            self._send_error(
                HTTPStatus.TOO_MANY_REQUESTS, "rate_limited",
                "too many requests; retry shortly",
                headers={"Retry-After": "1"})
            return
        try:
            self._reject_body()
            split = urllib.parse.urlsplit(self.path)
            params = _parse_query(split.query)
            path = split.path
            supplied = params.get("token")
            cookie = self._cookie()
            token_ok = ((supplied is not None and self._token_ok(supplied))
                        or (cookie is not None and self._token_ok(cookie)))
            if path == "/api" or path.startswith("/api/"):
                if not token_ok:
                    raise RequestError(
                        HTTPStatus.UNAUTHORIZED, "unauthorized",
                        "missing or invalid token")
            elif path == "/" and supplied is not None and not token_ok:
                raise RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized",
                                   "invalid token")
            cookie_header = None
            if supplied is not None and token_ok:
                cookie_header = self._cookie_header()

            if path == "/":
                self._send_html(_HTML_APP, headers=(
                    {"Set-Cookie": cookie_header} if cookie_header else None))
                return
            if path == "/api/projects":
                payload = _projects_payload(self.server.state.projects, params)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/project-registry":
                if not self.server.state.manage_registry:
                    raise RequestError(HTTPStatus.FORBIDDEN,
                                       "project_override_active",
                                       "project registry is unavailable while --project overrides are active")
                _only(params, set())
                payload = _project_registry_payload(self.server.state.root)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            handler = _ROUTES.get(path)
            if handler is None:
                raise RequestError(HTTPStatus.NOT_FOUND, "not_found",
                                   "unknown endpoint")
            payload = handler(self.server.state.root, params)
            extra = {"Set-Cookie": cookie_header} if cookie_header else None
            self._send_json(HTTPStatus.OK, payload, headers=extra)
        except RequestError as exc:
            # A rejected body, an oversized target or a rate-limit response
            # cannot safely share this connection. Other errors have no
            # unread body and may keep HTTP/1.1 keep-alive.
            if exc.status >= 500 or exc.status in {
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    HTTPStatus.REQUEST_URI_TOO_LONG,
                    HTTPStatus.TOO_MANY_REQUESTS}:
                self.close_connection = True
            self._send_error(exc.status, exc.code, exc.message,
                             headers=exc.headers)
        except core_apertures.ApertureError as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, "unknown_aperture", str(exc))
        except core_view.ViewError as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, "invalid_view", str(exc))
        except core_testing.TestPolicyError as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, "invalid_test_plan", str(exc))
        except core_worktree.WorktreeError as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, "worktree_error", str(exc))
        except core_files.FileLedgerError as exc:
            self._send_error(HTTPStatus.INTERNAL_SERVER_ERROR, "ledger_error",
                             str(exc))
        except core_research_ui.ResearchUIError as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, "research_error", str(exc))
        except core_actions.RuntimeStateError as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, "action_error", str(exc))
        except core_actions.ActionError as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, "action_error", str(exc))
        except core_actions.ActionRefused as exc:
            self._send_error(HTTPStatus.CONFLICT, "action_refused", str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # pragma: no cover - defensive boundary
            LOGGER.exception("unhandled console request error")
            self.close_connection = True
            self._send_error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error",
                             "the report could not be produced")

    # -- request helpers ------------------------------------------------- #
    def _reject_body(self) -> None:
        length = self.headers.get("Content-Length")
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                               "request_body_not_allowed",
                               "request bodies are not accepted")
        if length is None:
            return
        try:
            size = int(length)
        except ValueError:
            self.close_connection = True
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_content_length",
                               "invalid Content-Length") from None
        if size > 0:
            self.close_connection = True
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                               "request_body_not_allowed",
                               "request bodies are not accepted")

    def _token_ok(self, value: str) -> bool:
        try:
            return secrets.compare_digest(value, self.server.state.token)
        except TypeError:
            # compare_digest rejects non-ASCII text; a malformed credential is
            # simply not the token rather than an internal error.
            return False

    def _cookie(self) -> str | None:
        raw = self.headers.get("Cookie")
        if not raw or len(raw) > 4_096:
            return None
        try:
            jar = SimpleCookie()
            jar.load(raw)
        except CookieError:
            return None
        morsel = jar.get(COOKIE_NAME)
        return morsel.value if morsel is not None else None

    def _cookie_header(self) -> str:
        return (f"{COOKIE_NAME}={self.server.state.token}; Path=/; "
                f"Max-Age={COOKIE_MAX_AGE}; HttpOnly; SameSite=Strict")

    # -- responses ------------------------------------------------------- #
    def _send_json(self, status: int, payload: Any, *,
                   headers: Mapping[str, str] | None = None) -> None:
        try:
            body = _json_bytes(payload)
        except RequestError:
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            self.close_connection = True
            body = _json_bytes(_error_payload(
                "json_error", "the report could not be serialised"))
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _send_error(self, status: int, code: str, message: str, *,
                    headers: Mapping[str, str] | None = None) -> None:
        self._send_json(status, _error_payload(code, message), headers=headers)

    def _send_html(self, text: str, *,
                   headers: Mapping[str, str] | None = None) -> None:
        self._send(HTTPStatus.OK, text.encode("utf-8"),
                   "text/html; charset=utf-8", headers)

    def _send(self, status: int, body: bytes, content_type: str,
              headers: Mapping[str, str] | None = None) -> None:
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Ozagia-Workflow-Mutation",
                         "reviewed-local-project-workflow")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'; img-src data:; connect-src 'self'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header("Permissions-Policy",
                         "camera=(), microphone=(), geolocation=()")
        if self.close_connection:
            self.send_header("Connection", "close")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    # -- logging --------------------------------------------------------- #
    def log_message(self, fmt: str, *args: Any) -> None:
        message = fmt % args
        message = _TOKEN_QUERY_RE.sub(r"\1[redacted]", message)
        LOGGER.info("%s %s", self.address_string(), message)


# --------------------------------------------------------------------------- #
# self-contained HTML app
# --------------------------------------------------------------------------- #
_HTML_APP = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'">
<title>ozagia project console</title>
<style>
:root {
  color-scheme: light;
  --ink: #1d2733;
  --muted: #52616f;
  --line: #d9e1e8;
  --bg: #f5f7f9;
  --card: #ffffff;
  --accent: #2f6f63;
  --warn: #8a5a14;
  --warn-bg: #fff7e6;
  --bad: #a33a32;
  --bad-bg: #fdf0ee;
  --ok: #276749;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 20px;
  color: var(--ink);
  background: var(--bg);
  font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif;
}
header, nav, main, footer { max-width: 1320px; margin-left: auto; margin-right: auto; }
header { margin-bottom: 14px; }
h1 { margin: 0 0 4px; font-size: 1.65rem; letter-spacing: -.01em; }
h2 { margin: 0 0 10px; font-size: 1.1rem; }
h3 { margin: 16px 0 6px; font-size: .98rem; }
p { margin: 6px 0; }
a { color: var(--accent); }
.lead { color: var(--muted); }
.banner {
  margin: 10px 0 0;
  padding: 9px 12px;
  border-left: 4px solid var(--warn);
  background: var(--warn-bg);
  color: #4d3a16;
  font-size: .92rem;
}
.tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.tab {
  border: 1px solid var(--line);
  background: var(--card);
  color: var(--ink);
  padding: 8px 13px;
  border-radius: 7px;
  font: inherit;
  cursor: pointer;
}
.tab[aria-selected="true"] {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}
.panel { display: none; }
.panel.active { display: block; }
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 14px 16px;
  margin-bottom: 14px;
}
.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 10px;
  margin-bottom: 10px;
}
label { display: grid; gap: 4px; color: var(--muted); font-size: .82rem; }
input, select, button { font: inherit; }
input, select {
  min-width: 130px;
  padding: 6px 8px;
  border: 1px solid #becbd5;
  border-radius: 6px;
  background: #fff;
  color: var(--ink);
}
button {
  padding: 7px 12px;
  border: 1px solid var(--accent);
  border-radius: 6px;
  background: var(--accent);
  color: #fff;
  cursor: pointer;
}
button:disabled { opacity: .55; cursor: default; }
button.secondary { background: #fff; color: var(--accent); }
.notice { margin: 8px 0; padding: 8px 10px; border-radius: 6px; font-size: .9rem; }
.notice.info { background: #eef5f3; color: #245247; }
.notice.warn { background: var(--warn-bg); color: var(--warn); }
.notice.error { background: var(--bad-bg); color: var(--bad); }
.grid {
  display: grid;
  grid-template-columns: minmax(150px, 220px) 1fr;
  gap: 3px 12px;
  margin: 8px 0 0;
  font-size: .9rem;
}
.grid dt { color: var(--muted); }
.grid dd { margin: 0; overflow-wrap: anywhere; }
.table-wrap { overflow: auto; max-height: 560px; border: 1px solid var(--line); border-radius: 7px; }
table { border-collapse: collapse; width: 100%; font-size: .84rem; }
th, td {
  text-align: left;
  vertical-align: top;
  padding: 6px 9px;
  border-bottom: 1px solid #e7edf2;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
th { position: sticky; top: 0; background: #f2f5f7; color: var(--muted); font-weight: 600; }
tbody tr:hover { background: #f8fafb; }
code, pre { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
pre {
  margin: 8px 0;
  padding: 10px;
  border-radius: 6px;
  background: #f3f6f8;
  font-size: .8rem;
  max-height: 420px;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
details { margin: 8px 0; }
summary { cursor: pointer; color: var(--accent); }
.legend { display: flex; flex-wrap: wrap; gap: 10px; margin: 8px 0; font-size: .86rem; }
.legend span.swatch {
  display: inline-block;
  width: 11px;
  height: 11px;
  border-radius: 3px;
  margin-right: 4px;
  vertical-align: -1px;
}
.graph {
  overflow: auto;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: #fbfcfd;
  margin: 8px 0;
}
.graph svg { display: block; }
.graph .node { cursor: pointer; }
.warnings ul { margin: 4px 0 0; padding-left: 20px; }
footer { color: var(--muted); font-size: .8rem; padding: 8px 2px 24px; }
.muted { color: var(--muted); }
.bad { color: var(--bad); }
.ok { color: var(--ok); }
@media (max-width: 720px) {
  body { padding: 12px; }
  .grid { grid-template-columns: 1fr; }
  .grid dt { margin-top: 5px; }
}
</style>
</head>
<body>
<header>
  <h1>ozagia console</h1>
  <p class="lead">A local project workspace over Ozagia's canonical outcomes journals and repository reports.</p>
  <p class="banner"><strong>Operator boundary:</strong> project administration updates owner-local metadata. Project work additions require an exact revision review and append to the canonical outcomes journal. Other views are read-only. This console does not edit repository files, apply host actions, call a model or make network requests. Freshness, provenance, omissions and truncation are shown when the source reports them.</p>
</header>

<nav class="tabs" role="tablist" aria-label="Console sections">
  <button class="tab" id="tab-projects" data-tab="projects" role="tab" aria-selected="false" aria-controls="panel-projects" tabindex="-1">Projects</button>
  <button class="tab" id="tab-graph" data-tab="graph" role="tab" aria-selected="true" aria-controls="panel-graph" tabindex="0">Graph</button>
  <button class="tab" id="tab-status" data-tab="status" role="tab" aria-selected="false" aria-controls="panel-status" tabindex="-1">Status</button>
  <button class="tab" id="tab-worktree" data-tab="worktree" role="tab" aria-selected="false" aria-controls="panel-worktree" tabindex="-1">Worktree</button>
  <button class="tab" id="tab-testing" data-tab="testing" role="tab" aria-selected="false" aria-controls="panel-testing" tabindex="-1">Testing</button>
  <button class="tab" id="tab-research" data-tab="research" role="tab" aria-selected="false" aria-controls="panel-research" tabindex="-1">Research</button>
  <button class="tab" id="tab-actions" data-tab="actions" role="tab" aria-selected="false" aria-controls="panel-actions" tabindex="-1">Actions</button>
</nav>

<main>
  <section class="panel" id="panel-projects" role="tabpanel" aria-labelledby="tab-projects">
    <div class="card">
      <h2>Project workspace</h2>
      <p class="muted">Project and standalone work from registered repositories. Workflow status and evidence come from each repository's canonical outcomes journal; source state and cursor are shown per repository.</p>
      <div class="toolbar"><button id="projects-refresh" class="secondary">Refresh projects</button></div>
      <div id="projects-notice"></div>
      <div id="project-admin"></div>
      <div id="projects-content"></div>
    </div>
  </section>

  <section class="panel active" id="panel-graph" role="tabpanel" aria-labelledby="tab-graph">
    <div class="card">
      <h2>Graph</h2>
      <p class="muted">A deterministic projection of the recorded graph. It is not a truth claim and does not establish that the index is fresh.</p>
      <div class="toolbar">
        <label>Aperture<select id="graph-aperture"><option value="architecture">architecture</option></select></label>
        <label>Depth (optional)<input id="graph-depth" type="number" min="0" max="32" step="1" placeholder="aperture default"></label>
        <label>Node id (optional)<input id="graph-node" type="text" placeholder="e.g. 12 or claim-0001"></label>
        <button id="graph-load">Load view</button>
      </div>
      <div id="graph-notice"></div>
      <div id="graph-meta"></div>
      <div id="graph-legend" class="legend"></div>
      <div id="graph-svg" class="graph"></div>
      <div id="graph-selected"></div>
      <div id="graph-tables"></div>
    </div>
  </section>

  <section class="panel" id="panel-status" role="tabpanel" aria-labelledby="tab-status">
    <div class="card">
      <h2>Status</h2>
      <p class="muted">Composed read-only snapshot. A configured service is not running; an absent daemon is not an error.</p>
      <div class="toolbar"><button id="status-refresh" class="secondary">Refresh status</button></div>
      <div id="status-notice"></div>
      <div id="status-summary"></div>
      <div id="status-issues"></div>
      <div id="status-sections"></div>
    </div>
    <div class="card">
      <h2>Created-file ledger</h2>
      <div id="files-notice"></div>
      <div id="files-summary"></div>
      <div id="files-tables"></div>
    </div>
  </section>

  <section class="panel" id="panel-worktree" role="tabpanel" aria-labelledby="tab-worktree">
    <div class="card">
      <h2>Worktree</h2>
      <p class="muted">Deterministic git checks only. A wrong branch, detached HEAD or unresolved drift is reported, not worked around.</p>
      <div class="toolbar">
        <label>Base branch<input id="worktree-base" type="text" value="main"></label>
        <button id="worktree-load">Check worktrees</button>
      </div>
      <div id="worktree-notice"></div>
      <div id="worktree-summary"></div>
      <div id="worktree-tables"></div>
    </div>
  </section>

  <section class="panel" id="panel-testing" role="tabpanel" aria-labelledby="tab-testing">
    <div class="card">
      <h2>Testing</h2>
      <p class="muted">A deterministic test-selection plan. <strong>No test is executed</strong> and no truth about coverage is claimed.</p>
      <div class="toolbar">
        <label>Base<input id="testing-base" type="text" value="HEAD"></label>
        <label>Head (optional)<input id="testing-head" type="text" placeholder="working tree"></label>
        <label>Task class (optional)<input id="testing-task" type="text" placeholder="e.g. code_review"></label>
        <button id="testing-load">Build plan</button>
      </div>
      <div id="testing-notice"></div>
      <div id="testing-summary"></div>
      <div id="testing-tables"></div>
    </div>
  </section>

  <section class="panel" id="panel-research" role="tabpanel" aria-labelledby="tab-research">
    <div class="card">
      <h2>Research</h2>
      <p class="muted">Projects an existing investigation. Recorded support is shown as recorded; it is not assessed here.</p>
      <div class="toolbar">
        <label>Investigation id<input id="research-id" type="text" placeholder="research-20261116-..."></label>
        <label>View<select id="research-view">
          <option value="library">library</option>
          <option value="fetch">fetch</option>
          <option value="screening">screening</option>
          <option value="evidence">evidence</option>
          <option value="consensus">consensus</option>
          <option value="citation">citation</option>
        </select></label>
        <button id="research-load">Load view</button>
      </div>
      <div id="research-notice"></div>
      <div id="research-summary"></div>
      <div id="research-tables"></div>
    </div>
  </section>

  <section class="panel" id="panel-actions" role="tabpanel" aria-labelledby="tab-actions">
    <div class="card">
      <h2>Actions</h2>
      <p class="muted">List and preview only. <strong>The console cannot apply a host action:</strong> no confirmation token is issued and no action-apply endpoint exists.</p>
      <div id="actions-notice"></div>
      <div id="actions-list"></div>
    </div>
    <div class="card">
      <h3>Preview an action</h3>
      <div class="toolbar">
        <label>Action<select id="actions-action"></select></label>
        <label>Name<input id="actions-name" type="text" placeholder="service, tunnel or integration"></label>
        <label>Scope<select id="actions-scope"><option value="">default</option><option value="project">project</option><option value="user">user</option></select></label>
        <label>Max bytes<input id="actions-max-bytes" type="number" min="0" max="65536" step="1" placeholder="4096"></label>
        <label>Wait (s)<input id="actions-wait" type="number" min="0" max="600" step="0.1" placeholder="default"></label>
        <label>Idle timeout (s)<input id="actions-idle" type="number" min="0" max="86400" step="1" placeholder="default"></label>
        <label>Live<input id="actions-live" type="checkbox"></label>
        <label>Network<input id="actions-network" type="checkbox"></label>
        <button id="actions-preview">Preview</button>
      </div>
      <div id="actions-preview-result"></div>
    </div>
  </section>
</main>

<footer>
  <p>Endpoints: <code>/api/projects</code>, <code>/api/project-registry</code>, <code>/api/intent/create</code>, <code>/api/decision/record</code>, <code>/api/evidence/record</code>, <code>/api/work/add</code>, <code>/api/work/start</code>, <code>/api/work/finish</code>, <code>/api/work/cancel</code>, <code>/api/status</code>, <code>/api/apertures</code>, <code>/api/view</code>, <code>/api/worktree</code>, <code>/api/resources</code>, <code>/api/testing/plan</code>, <code>/api/research</code>, <code>/api/files</code>, <code>/api/actions</code>. Every API request needs the token or cookie. GET and HEAD are read-only; POST is limited to project metadata and reviewed canonical intent, evidence, decision and work operations.</p>
  <p>No external assets, fonts, scripts or network calls. The token is a bearer credential; keep it local.</p>
</footer>

<script>
"use strict";

const $ = (id) => document.getElementById(id);
const TEXT = (value) => {
  if (value === null || value === undefined) return "\u2014";
  if (typeof value === "object") {
    try { return JSON.stringify(value); } catch (err) { return String(value); }
  }
  return String(value);
};

function clear(node) { if (node) node.replaceChildren(); }
function make(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child !== null && child !== undefined) {
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
  }
  return node;
}
function notice(target, message, kind) {
  if (!target) return;
  clear(target);
  if (!message) return;
  target.append(make("div", {class: "notice " + (kind || "info"), text: message}));
}
function factGrid(target, pairs) {
  clear(target);
  const dl = make("dl", {class: "grid"});
  for (const [key, value] of pairs) {
    dl.append(make("dt", {text: key}), make("dd", {text: TEXT(value)}));
  }
  target.append(dl);
}
function table(headers, rows) {
  const wrap = make("div", {class: "table-wrap"});
  const node = make("table");
  const thead = make("thead");
  const headRow = make("tr");
  for (const header of headers) headRow.append(make("th", {text: header}));
  thead.append(headRow);
  const body = make("tbody");
  if (!rows.length) {
    const row = make("tr");
    const cell = make("td", {text: "No rows.", colspan: String(Math.max(1, headers.length))});
    row.append(cell);
    body.append(row);
  }
  for (const values of rows) {
    const row = make("tr");
    for (const value of values) row.append(make("td", {text: TEXT(value)}));
    body.append(row);
  }
  node.append(thead, body);
  wrap.append(node);
  return wrap;
}
function detailsJson(summaryText, value) {
  const details = make("details");
  details.append(make("summary", {text: summaryText}));
  details.append(make("pre", {text: JSON.stringify(value, null, 2)}));
  return details;
}
function compareIds(left, right) {
  const a = String(left), b = String(right);
  return a < b ? -1 : (a > b ? 1 : 0);
}
function setBusy(button, busy, label) {
  if (!button) return;
  button.disabled = busy;
  if (busy) {
    button.dataset.label = button.textContent;
    button.textContent = label || "Loading\u2026";
  } else if (button.dataset.label) {
    button.textContent = button.dataset.label;
  }
}

async function api(path, params, options = {}) {
  const url = new URL(path, window.location.origin);
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== null && value !== undefined && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }
  }
  const headers = {"Accept": "application/json"};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(url, {
    method: options.method || "GET",
    credentials: "same-origin",
    cache: "no-store",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const raw = await response.text();
  let data = null;
  if (raw) {
    try { data = JSON.parse(raw); }
    catch (err) { throw new Error("The console returned malformed JSON."); }
  }
  if (!response.ok) {
    const detail = data && data.error && data.error.message
      ? data.error.message : ("HTTP " + response.status);
    const error = new Error(detail);
    error.status = response.status;
    error.code = data && data.error ? data.error.code : null;
    throw error;
  }
  return data;
}

function errorText(error) {
  if (error && error.status === 401) {
    return "Unauthorized. Open the exact URL printed by python -m ozagia.console (it contains the token); the console sets an HttpOnly cookie for this page.";
  }
  return error && error.message ? error.message : String(error);
}

/* ---------------- graph ---------------- */
const graphState = {loadedApertures: false};

async function loadApertures() {
  if (graphState.loadedApertures) return;
  try {
    const data = await api("/api/apertures");
    const select = $("graph-aperture");
    const current = select.value;
    clear(select);
    for (const id of Object.keys(data).sort()) {
      const item = data[id] || {};
      const option = make("option", {value: id, text: (item.title ? item.title + " \u2014 " : "") + id});
      select.append(option);
    }
    if (data[current]) select.value = current;
    else if (data["architecture"]) select.value = "architecture";
    graphState.loadedApertures = true;
  } catch (error) {
    notice($("graph-notice"), "Apertures could not be loaded: " + errorText(error), "error");
  }
}

function renderGraphMeta(view) {
  const snapshot = view.snapshot || {};
  const provenance = view.provenance || {};
  const layout = view.layout || {};
  const omitted = view.omitted || {};
  const pairs = [
    ["aperture", view.aperture],
    ["layout", layout.kind + (layout.seed !== undefined ? " (seed " + layout.seed + ")" : "")],
    ["snapshot root", snapshot.root],
    ["snapshot head", snapshot.head],
    ["freshness", snapshot.freshness === null || snapshot.freshness === undefined ? "not recorded" : snapshot.freshness],
    ["generated at", snapshot.generated_at],
    ["provenance", Array.isArray(provenance.sources) && provenance.sources.length ? provenance.sources.join(", ") : "no source paths recorded"],
    ["graph", provenance.graph ? provenance.graph + " (schema " + TEXT(provenance.graph_schema) + ")" : null],
    ["nodes", (view.nodes || []).length],
    ["edges", (view.edges || []).length],
    ["omitted", (omitted.nodes || 0) + " node(s), " + (omitted.edges || 0) + " edge(s)"],
    ["omission reason", omitted.reason],
  ];
  factGrid($("graph-meta"), pairs);
  if (omitted && ((omitted.nodes || 0) > 0 || (omitted.edges || 0) > 0)) {
    const extra = omitted.by && Object.keys(omitted.by).length
      ? " Breakdown: " + JSON.stringify(omitted.by) + "." : "";
    return "Some graph material was omitted by the aperture or its caps." + extra;
  }
  return "";
}

function renderGraphLegend(view) {
  const target = $("graph-legend");
  clear(target);
  const colors = (view.legend && view.legend.color) || {};
  const groups = view.groups || [];
  for (const group of groups) {
    const span = make("span");
    span.append(make("span", {class: "swatch"}));
    span.lastChild.style.background = colors[group.id] || "#9aa7b4";
    span.append(document.createTextNode(group.label || group.id));
    if (group.count !== undefined) span.append(document.createTextNode(" (" + group.count + (group.collapsed ? ", " + group.collapsed + " collapsed" : "") + ")"));
    target.append(span);
  }
  if (!groups.length) target.append(make("span", {class: "muted", text: "No groups."}));
}

function renderGraphSvg(view) {
  const target = $("graph-svg");
  clear(target);
  const nodes = [...(view.nodes || [])].sort((a, b) => compareIds(a.id, b.id));
  const edges = [...(view.edges || [])].sort((a, b) => compareIds(a.id, b.id));
  if (!nodes.length) {
    target.append(make("p", {class: "muted", text: "No nodes in this view."}));
    return;
  }
  if (nodes.length > 250) {
    target.append(make("p", {class: "notice warn", text: "SVG omitted for " + nodes.length + " nodes; the node and edge tables below contain the complete view."}));
    return;
  }
  const width = Math.max(620, Math.min(2600, 90 + Math.ceil(Math.sqrt(nodes.length)) * 145));
  const cols = Math.max(1, Math.ceil(Math.sqrt(nodes.length)));
  const spacingX = 135;
  const spacingY = 82;
  const margin = 42;
  const rows = Math.ceil(nodes.length / cols);
  const height = margin * 2 + Math.max(0, rows - 1) * spacingY;
  const positions = new Map();
  nodes.forEach((node, index) => {
    positions.set(String(node.id), {
      x: margin + (index % cols) * spacingX,
      y: margin + Math.floor(index / cols) * spacingY,
    });
  });
  // A namespace identifier, not a network fetch. Kept concatenated so the
  // self-contained check does not mistake it for an external asset URL.
  const ns = "http:" + "//www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  svg.setAttribute("width", String(width));
  svg.setAttribute("height", String(height));
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Graph nodes and edges for aperture " + TEXT(view.aperture));
  const edgeLayer = document.createElementNS(ns, "g");
  edgeLayer.setAttribute("stroke", "#aab6c1");
  edgeLayer.setAttribute("stroke-width", "1");
  edgeLayer.setAttribute("fill", "none");
  let dangling = 0;
  for (const edge of edges) {
    const from = positions.get(String(edge.src));
    const to = positions.get(String(edge.tgt));
    if (!from || !to) { dangling += 1; continue; }
    const line = document.createElementNS(ns, "line");
    line.setAttribute("x1", String(from.x));
    line.setAttribute("y1", String(from.y));
    line.setAttribute("x2", String(to.x));
    line.setAttribute("y2", String(to.y));
    const title = document.createElementNS(ns, "title");
    title.textContent = TEXT(edge.type) + ": " + TEXT(edge.src) + " \u2192 " + TEXT(edge.tgt);
    line.append(title);
    edgeLayer.append(line);
  }
  if (dangling) {
    target.append(make("p", {class: "notice warn", text: dangling + " edge(s) have a missing endpoint and are not drawn; they remain in the edge table."}));
  }
  svg.append(edgeLayer);
  const colors = (view.legend && view.legend.color) || {};
  const nodeLayer = document.createElementNS(ns, "g");
  nodeLayer.setAttribute("class", "nodes");
  for (const node of nodes) {
    const position = positions.get(String(node.id));
    const group = document.createElementNS(ns, "g");
    group.setAttribute("class", "node");
    group.setAttribute("tabindex", "0");
    const circle = document.createElementNS(ns, "circle");
    circle.setAttribute("cx", String(position.x));
    circle.setAttribute("cy", String(position.y));
    const weight = Number(node.weight);
    const radius = Number.isFinite(weight) ? 7 + Math.min(8, weight * 7) : 9;
    circle.setAttribute("r", String(radius));
    circle.setAttribute("fill", colors[node.group] || "#5b6b73");
    circle.setAttribute("stroke", "#ffffff");
    circle.setAttribute("stroke-width", "1.5");
    const title = document.createElementNS(ns, "title");
    title.textContent = TEXT(node.label || node.id) + " \u2014 " + TEXT(node.type) + " [" + TEXT(node.id) + "]";
    circle.append(title);
    group.append(circle);
    if (nodes.length <= 80) {
      const label = document.createElementNS(ns, "text");
      label.setAttribute("x", String(position.x));
      label.setAttribute("y", String(position.y + radius + 13));
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("font-size", "9.5");
      label.setAttribute("fill", "#33424f");
      const raw = TEXT(node.label || node.id);
      label.textContent = raw.length > 22 ? raw.slice(0, 21) + "\u2026" : raw;
      group.append(label);
    }
    const select = () => {
      const panel = $("graph-selected");
      clear(panel);
      panel.append(make("h3", {text: "Selected node"}));
      panel.append(make("pre", {text: JSON.stringify(node, null, 2)}));
    };
    group.addEventListener("click", select);
    group.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(); }
    });
    nodeLayer.append(group);
  }
  svg.append(nodeLayer);
  target.append(svg);
}

function renderGraphTables(view) {
  const target = $("graph-tables");
  clear(target);
  const nodes = [...(view.nodes || [])].sort((a, b) => compareIds(a.id, b.id));
  const edges = [...(view.edges || [])].sort((a, b) => compareIds(a.id, b.id));
  target.append(make("h3", {text: "Nodes"}));
  target.append(table(
    ["id", "type", "raw type", "label", "group", "weight", "key"],
    nodes.map((node) => [node.id, node.type, node.raw_type, node.label, node.group, node.weight, node.key])
  ));
  target.append(make("h3", {text: "Edges"}));
  target.append(table(
    ["id", "src", "tgt", "type", "raw type"],
    edges.map((edge) => [edge.id, edge.src, edge.tgt, edge.type, edge.raw_type])
  ));
  target.append(detailsJson("Raw view JSON", view));
}

async function loadGraphView() {
  const button = $("graph-load");
  setBusy(button, true, "Loading\u2026");
  notice($("graph-notice"), "Loading graph view\u2026", "info");
  try {
    const data = await api("/api/view", {
      aperture: $("graph-aperture").value,
      depth: $("graph-depth").value,
      node: $("graph-node").value,
    });
    const omitted = renderGraphMeta(data);
    renderGraphLegend(data);
    renderGraphSvg(data);
    clear($("graph-selected"));
    renderGraphTables(data);
    if (omitted) {
      notice($("graph-notice"), "View loaded. " + omitted, "warn");
    } else {
      notice($("graph-notice"), "View loaded. No nodes or edges were omitted by the view. Freshness is reported by the graph; this console does not verify it.", "info");
    }
  } catch (error) {
    notice($("graph-notice"), "Graph view failed: " + errorText(error), "error");
    clear($("graph-meta"));
    clear($("graph-legend"));
    clear($("graph-svg"));
    clear($("graph-selected"));
    clear($("graph-tables"));
  } finally {
    setBusy(button, false);
  }
}

/* ---------------- status ---------------- */
function renderStatus(data) {
  const snapshot = data.doctor && data.doctor.report
    ? data.doctor.report.snapshot : null;
  factGrid($("status-summary"), [
    ["checked at", data.checked_at],
    ["root", data.root],
    ["ok", data.ok],
    ["errors", (data.errors || []).length],
    ["degraded", (data.degraded || []).length],
    ["graph snapshot", snapshot && snapshot.state],
    ["daemon", data.daemon && data.daemon.state],
  ]);
  const issues = $("status-issues");
  clear(issues);
  for (const [label, rows] of [["Errors", data.errors || []], ["Degraded", data.degraded || []]]) {
    if (!rows.length) continue;
    issues.append(make("h3", {text: label}));
    issues.append(table(["component", "code", "message"], rows.map((row) => [row.component, row.code, row.message])));
  }
  const sections = ["workspace", "resources", "files", "runtime", "daemon", "doctor", "config"];
  const rows = sections.map((name) => {
    const section = data[name] || {};
    return [name, section.state, section.error, section.report ? "present" : "null"];
  });
  const target = $("status-sections");
  clear(target);
  target.append(make("h3", {text: "Sections"}));
  target.append(table(["section", "state", "error", "report"], rows));
  for (const name of sections) {
    if (data[name] !== undefined) target.append(detailsJson(name + " report", data[name]));
  }
  target.append(detailsJson("Raw status JSON", data));
}

async function loadStatus() {
  const button = $("status-refresh");
  setBusy(button, true, "Loading\u2026");
  notice($("status-notice"), "Reading status\u2026", "info");
  try {
    const data = await api("/api/status");
    renderStatus(data);
    notice($("status-notice"), "Status loaded. A configured service or tunnel is not running and a missing daemon is reported, not guessed.", "info");
    await loadFiles();
  } catch (error) {
    notice($("status-notice"), "Status failed: " + errorText(error), "error");
    clear($("status-summary"));
    clear($("status-issues"));
    clear($("status-sections"));
  } finally {
    setBusy(button, false);
  }
}

async function loadFiles() {
  notice($("files-notice"), "Reading the created-file ledger\u2026", "info");
  try {
    const data = await api("/api/files");
    factGrid($("files-summary"), [
      ["ledger", data.ledger && data.ledger.path],
      ["present", data.ledger && data.ledger.present],
      ["records returned", data.counts && data.counts.records],
      ["orphans", data.counts && data.counts.orphans],
      ["orphans shown", data.counts && data.counts.orphans_shown],
    ]);
    const target = $("files-tables");
    clear(target);
    target.append(make("h3", {text: "Ledger records"}));
    target.append(table(
      ["path", "classification", "status", "created at", "reason", "session", "hash"],
      (data.records || []).map((row) => [row.path, row.classification, row.status, row.created_at, row.reason, row.session, row.hash])
    ));
    target.append(make("h3", {text: "Orphans"}));
    target.append(table(
      ["path", "classification", "status", "created at", "reason"],
      (data.orphans || []).map((row) => [row.path, row.classification, row.status, row.created_at, row.reason])
    ));
    notice($("files-notice"), "The ledger is metadata only. Orphans are listed, never deleted.", "info");
  } catch (error) {
    notice($("files-notice"), "Ledger read failed: " + errorText(error), "error");
    clear($("files-summary"));
    clear($("files-tables"));
  }
}

/* ---------------- worktree ---------------- */
async function loadWorktree() {
  const button = $("worktree-load");
  setBusy(button, true, "Checking\u2026");
  notice($("worktree-notice"), "Running read-only git checks\u2026", "info");
  try {
    const data = await api("/api/worktree", {base: $("worktree-base").value});
    factGrid($("worktree-summary"), [
      ["ok", data.ok],
      ["root", data.root],
      ["base", data.base],
      ["checked at", data.checked_at],
      ["worktrees", (data.worktrees || []).length],
      ["findings", (data.findings || []).length],
    ]);
    const target = $("worktree-tables");
    clear(target);
    target.append(make("h3", {text: "Worktrees"}));
    target.append(table(
      ["path", "branch", "expected", "head", "ahead", "behind", "dirty", "operation",
       "mount", "fstype", "free GB", "tmpfs", "error"],
      (data.worktrees || []).map((row) => {
        const expected = row.expected || {};
        const dirty = row.dirty || {};
        const filesystem = row.filesystem || {};
        return [
          row.path, row.branch, expected.branch, row.head, row.base && row.base.ahead,
          row.base && row.base.behind,
          "staged=" + TEXT(dirty.staged) + ", unstaged=" + TEXT(dirty.unstaged) +
            ", untracked=" + TEXT(dirty.untracked) + ", conflicted=" + TEXT(dirty.conflicted),
          row.operation, filesystem.mount, filesystem.fstype, filesystem.free_gb,
          filesystem.is_tmpfs, row.error
        ];
      })
    ));
    target.append(make("h3", {text: "Findings"}));
    target.append(table(["level", "code", "message", "path"],
      (data.findings || []).map((row) => [row.level, row.code, row.message, row.path || row.worktree])));
    target.append(detailsJson("Raw worktree report", data));
    notice($("worktree-notice"), "Worktree results are observations. This console never commits, merges, pushes, switches or prunes.", "info");
  } catch (error) {
    notice($("worktree-notice"), "Worktree check failed: " + errorText(error), "error");
    clear($("worktree-summary"));
    clear($("worktree-tables"));
  } finally {
    setBusy(button, false);
  }
}

/* ---------------- testing ---------------- */
async function loadTesting() {
  const button = $("testing-load");
  setBusy(button, true, "Planning\u2026");
  notice($("testing-notice"), "Building a test-selection plan\u2026", "info");
  try {
    const data = await api("/api/testing/plan", {
      base: $("testing-base").value,
      head: $("testing-head").value,
      task: $("testing-task").value,
    });
    const counts = data.counts || {};
    factGrid($("testing-summary"), [
      ["mode", data.mode],
      ["requested mode", data.requested_mode],
      ["fallback", data.fallback],
      ["fallback used", data.fallback_used],
      ["refused", data.refused],
      ["executed", data.executed],
      ["truth assessed", data.truth_assessed],
      ["claim", data.claim],
      ["changed files", counts.changed_files],
      ["selected files", counts.selected_files],
      ["selected node ids", counts.selected_node_ids],
      ["omitted files", counts.omitted_files],
      ["max tests", counts.max_tests],
      ["cap exceeded", counts.cap_exceeded],
      ["graph freshness", data.graph && data.graph.freshness],
      ["graph usable", data.graph && data.graph.usable],
      ["graph reason", data.graph && data.graph.reason],
    ]);
    const target = $("testing-tables");
    clear(target);
    target.append(make("h3", {text: "Changed files"}));
    target.append(table(["file"],
      (data.changed_files || []).map((path) => [path])));
    target.append(make("h3", {text: "Selected tests"}));
    target.append(table(["file", "node ids", "sources"],
      (data.selected_tests || []).map((row) => [row.file, (row.node_ids || []).join(", "), (row.sources || []).join(", ")])));
    target.append(make("h3", {text: "Omitted"}));
    target.append(table(["file", "reason"],
      (data.omitted || []).map((row) => [row.file || row.path || row.id, row.reason])));
    target.append(make("h3", {text: "Not assessed"}));
    target.append(table(["item"], (data.not_assessed || []).map((item) => [item])));
    target.append(detailsJson("Raw test plan", data));
    const warning = (data.not_assessed || []).length
      ? "Plan only. No test was executed. " + data.not_assessed[0]
      : "Plan only. No test was executed.";
    notice($("testing-notice"), warning, "warn");
  } catch (error) {
    notice($("testing-notice"), "Test plan failed: " + errorText(error), "error");
    clear($("testing-summary"));
    clear($("testing-tables"));
  } finally {
    setBusy(button, false);
  }
}

/* ---------------- research ---------------- */
async function loadResearch() {
  const button = $("research-load");
  const investigation = $("research-id").value.trim();
  if (!investigation) {
    notice($("research-notice"), "An investigation id is required.", "error");
    return;
  }
  setBusy(button, true, "Loading\u2026");
  notice($("research-notice"), "Loading a recorded research view\u2026", "info");
  try {
    const data = await api("/api/research", {
      investigation: investigation,
      view: $("research-view").value,
    });
    factGrid($("research-summary"), [
      ["view", data.view],
      ["title", data.title],
      ["investigation", data.investigation_id],
      ["schema", data.schema],
      ["truth assessed", data.truth_assessed],
      ["note", data.note],
      ["summary", data.summary],
      ["provenance", data.provenance],
      ["omitted", data.omitted],
      ["not assessed", data.not_assessed],
    ]);
    const target = $("research-tables");
    clear(target);
    const columns = (data.columns || []).map((column) => (
      typeof column === "string" ? {key: column, label: column} : column
    ));
    target.append(make("h3", {text: "Rows"}));
    target.append(table(
      columns.map((column) => column.label || column.key),
      (data.rows || []).map((row) => columns.map((column) => row[column.key]))
    ));
    const extraKeys = Object.keys(data).filter((key) => ![
      "schema", "schema_name", "view", "title", "investigation_id", "columns",
      "nodes", "rows", "summary", "provenance", "omitted", "not_assessed",
      "truth_assessed", "note", "graph"
    ].includes(key));
    for (const key of extraKeys) target.append(detailsJson(key, data[key]));
    target.append(detailsJson("Raw research JSON", data));
    notice($("research-notice"), "This is a projection of recorded data. A support edge is not a truth verdict.", "info");
  } catch (error) {
    notice($("research-notice"), "Research view failed: " + errorText(error), "error");
    clear($("research-summary"));
    clear($("research-tables"));
  } finally {
    setBusy(button, false);
  }
}

/* ---------------- actions ---------------- */
async function loadActions() {
  notice($("actions-notice"), "Listing supported actions\u2026", "info");
  try {
    const data = await api("/api/actions");
    const actions = Array.isArray(data) ? data : (data.actions || []);
    const target = $("actions-list");
    clear(target);
    target.append(table(
      ["action", "description", "mutating", "destructive", "live gated"],
      actions.map((row) => [row.name, row.description, row.mutating, row.destructive, row.live_gated])
    ));
    const select = $("actions-action");
    clear(select);
    for (const row of actions) {
      select.append(make("option", {value: row.name, text: row.name}));
    }
    notice($("actions-notice"), "Preview only. No host-action apply endpoint exists and no confirmation token is issued by this console.", "warn");
  } catch (error) {
    notice($("actions-notice"), "Actions could not be listed: " + errorText(error), "error");
  }
}

async function previewAction() {
  const action = $("actions-action").value;
  const params = {action: action};
  const name = $("actions-name").value.trim();
  const usesName = ["service.status", "service.start", "service.run", "service.stop",
    "service.restart", "service.logs", "tunnel.status", "tunnel.start",
    "integration.status"].includes(action);
  if (usesName && name) params.name = name;
  if (action === "service.logs") {
    if ($("actions-max-bytes").value) params.max_bytes = $("actions-max-bytes").value;
  }
  if (action === "integration.status") {
    if ($("actions-scope").value) params.scope = $("actions-scope").value;
  }
  if (action === "daemon.ensure" || action === "daemon.restart") {
    if ($("actions-wait").value) params.wait = $("actions-wait").value;
    if ($("actions-idle").value) params.idle_timeout = $("actions-idle").value;
  }
  if (action === "tunnel.start") {
    params.live = $("actions-live").checked ? "1" : "0";
    params.network = $("actions-network").checked ? "1" : "0";
  }
  const button = $("actions-preview");
  setBusy(button, true, "Previewing\u2026");
  notice($("actions-notice"), "Rendering a preview; nothing is started, stopped or signalled\u2026", "info");
  try {
    const data = await api("/api/actions", params);
    const target = $("actions-preview-result");
    clear(target);
    const pairs = [
      ["action", data.action],
      ["mode", data.mode],
      ["state", data.state],
      ["operation", data.operation],
      ["manager call", data.manager_call],
      ["argv", (data.argv || []).join(" ")],
      ["expected effect", data.expected_effect],
      ["current state", data.current_state],
      ["applicable", data.applicable],
      ["live", data.live],
      ["gated", data.gated],
      ["confirmation", "not issued (host-action preview only)"],
      ["apply available", data.apply_available],
      ["note", data.note],
    ];
    factGrid(target, pairs);
    for (const [label, key] of [["Preconditions", "preconditions"], ["Risks", "risks"], ["Notes", "notes"]]) {
      target.append(make("h3", {text: label}));
      target.append(table(["item"], (data[key] || []).map((item) => [item])));
    }
    target.append(detailsJson("Current observation", data.current));
    target.append(detailsJson("Raw preview JSON", data));
    notice($("actions-notice"), "Host-action apply is intentionally unavailable in this console.", "warn");
  } catch (error) {
    notice($("actions-notice"), "Preview failed: " + errorText(error), "error");
    clear($("actions-preview-result"));
  } finally {
    setBusy(button, false);
  }
}

function projectIntentTable(rows) {
  const headers = ["Intent", "State", "Current work", "Attempt", "Blocker", "Decision", "Evidence", "Updated", "Journal seq"];
  const body = rows.map((row) => {
    const evidence = row.evidence || {};
    const verified = (evidence.verified || []).length;
    const pending = (evidence.pending || []).length;
    return [
      row.requested_outcome || row.intent_id,
      row.state,
      row.current_work && row.current_work.title,
      row.current_attempt && (row.current_attempt.outcome || row.current_attempt.state),
      row.blocker && (row.blocker.summary || row.blocker.reason || row.blocker.kind),
      row.pending_decision && (row.pending_decision.label || row.pending_decision.gate_id),
      verified + " verified / " + pending + " pending",
      row.updated_at,
      row.source_cursor,
    ];
  });
  return table(headers, body);
}

function projectIntentDetails(rows, project = null) {
  const target = document.createElement("div");
  for (const row of rows) {
    const linkedToProject = project && (row.project_links || []).some(
      (link) => link.project_id === project.project_id);
    const details = make("details", {class: "card"});
    details.append(make("summary", {text: (row.requested_outcome || row.intent_id) + " [" + row.state + "]"}));
    const facts = document.createElement("div");
    factGrid(facts, [
      ["Intent ID", row.intent_id], ["Revision", row.revision],
      ["Current work", row.current_work && row.current_work.title],
      ["Current attempt", row.current_attempt && row.current_attempt.attempt_id],
      ["Blocker", row.blocker], ["Pending decision", row.pending_decision],
      ["Project links", row.project_links], ["Source journal", row.source_journal],
      ["Journal cursor", row.source_cursor], ["Source state", row.source_state],
    ]);
    details.append(facts);
    details.append(make("h3", {text: "Work and dependencies"}));
    details.append(table(["Work", "State", "Latest attempt", "Dependencies", "Blocked by", "Current revision"],
      (row.current_revision_work || row.work || []).map((item) => {
        const attempts = item.attempts || [];
        const latest = attempts.length ? attempts[attempts.length - 1] : null;
        return [item.title || item.work_id, item.state,
          latest && (latest.outcome || latest.state) + " (" + latest.attempt_id + ")" +
            (item.attempt_count > 1 ? "; " + item.attempt_count + " attempts" : "") +
            (item.attempts_truncated ? "; earlier attempts omitted" : ""),
          item.depends_on, item.blocked_by,
          item.revision_hash || item.revision_current];
      })));
    const cancellable = linkedToProject
      ? (row.current_revision_work || row.work || []).filter(
          (item) => item.state === "queued" && item.revision_hash)
      : [];
    for (const item of cancellable) {
      const action = make("button", {type: "button", class: "secondary",
        text: "Cancel queued: " + (item.title || item.work_id)});
      const actionStatus = make("div", {class: "notice", "aria-live": "polite"});
      details.append(action, actionStatus);
      action.addEventListener("click", async () => {
        const reason = window.prompt("Why cancel this queued work item?");
        if (!reason || !reason.trim()) return;
        if (!window.confirm("Append a cancellation for " + item.work_id + " to its canonical journal?")) return;
        const request = {project_id: project.project_id, intent_id: row.intent_id,
          work_id: item.work_id, revision_hash: item.revision_hash,
          reason: reason.trim(), idempotency_key: "console-" + crypto.randomUUID()};
        setBusy(action, true, "Cancelling…");
        try {
          const result = await api("/api/work/cancel", null,
            {method: "POST", body: request});
          notice(actionStatus, "Cancelled at journal record " + result.record_id + ".", "ok");
          await loadProjects();
        } catch (error) {
          notice(actionStatus, "Cancellation was not recorded: " + errorText(error) +
            (error.status === 409 ? " Refresh and review the current state." : ""), "error");
          setBusy(action, false);
        }
      });
    }
    if (linkedToProject) {
      for (const item of (row.current_revision_work || row.work || [])) {
        if (item.state === "queued") {
          const start = make("button", {type: "button", class: "secondary",
            text: "Start: " + (item.title || item.work_id)});
          const startStatus = make("div", {class: "notice", "aria-live": "polite"});
          const startKey = "console-start-" + crypto.randomUUID();
          details.append(start, startStatus);
          start.addEventListener("click", async () => {
            if (!window.confirm("Start a journaled attempt for " + item.work_id + " at revision " + item.revision_hash + "?")) return;
            setBusy(start, true, "Starting…");
            try {
              const result = await api("/api/work/start", null, {method: "POST", body: {
                project_id: project.project_id, intent_id: row.intent_id,
                work_id: item.work_id, revision_hash: item.revision_hash,
                idempotency_key: startKey}});
              notice(startStatus, "Attempt " + result.attempt_id + " started at journal record " + result.record_id + ".", "ok");
              await loadProjects();
            } catch (error) {
              notice(startStatus, "Attempt was not started: " + errorText(error) +
                (error.status === 409 ? " Refresh the project view and review again." : ""), "error");
              setBusy(start, false);
            }
          });
        }
        const running = (item.attempts || []).find((attempt) => attempt.state === "running");
        if (running) {
          const finish = make("button", {type: "button", class: "secondary",
            text: "Finish attempt: " + running.attempt_id});
          const finishStatus = make("div", {class: "notice", "aria-live": "polite"});
          const finishKey = "console-finish-" + crypto.randomUUID();
          details.append(finish, finishStatus);
          finish.addEventListener("click", async () => {
            const outcome = window.prompt("Outcome: succeeded, failed, cancelled, or uncertain");
            if (!["succeeded", "failed", "cancelled", "uncertain"].includes(outcome)) return;
            const detail = window.prompt("Record a short completion note");
            if (!detail || !detail.trim()) return;
            const evidenceText = outcome === "succeeded"
              ? window.prompt("Current-revision evidence references (comma separated)") : "";
            if (outcome === "succeeded" && !evidenceText) return;
            const evidenceRefs = evidenceText ? evidenceText.split(",").map((ref) => ref.trim()).filter(Boolean) : [];
            if (!window.confirm("Record " + outcome + " for attempt " + running.attempt_id +
                "?\nNote: " + detail.trim() +
                "\nEvidence: " + (evidenceRefs.length ? evidenceRefs.join(", ") : "none") +
                (outcome === "succeeded" ? "\nSuccess requires current-revision evidence." : ""))) return;
            setBusy(finish, true, "Finishing…");
            try {
              const result = await api("/api/work/finish", null, {method: "POST", body: {
                project_id: project.project_id, intent_id: row.intent_id,
                attempt_id: running.attempt_id, outcome, detail: detail.trim(),
                evidence_refs: evidenceRefs, idempotency_key: finishKey}});
              notice(finishStatus, "Attempt recorded at journal record " + result.record_id + ".", "ok");
              await loadProjects();
            } catch (error) {
              notice(finishStatus, "Attempt was not finished: " + errorText(error) +
                (error.status === 409 ? " Refresh the project view and reconcile the current attempt." : ""), "error");
              setBusy(finish, false);
            }
          });
        }
      }
    }
    details.append(make("h3", {text: "Decisions"}));
    details.append(table(["Decision", "Gate", "Recorded", "Revision"],
      (row.decisions || []).map((item) => [item.decision, item.gate_id,
        item.record_id, item.revision_hash])));
    const gates = row.gates || [];
    details.append(make("h3", {text: "Approval gates"}));
    details.append(table(["Gate", "Status", "Target", "Action digest", "Base", "Revision", "Evidence", "Expires"],
      gates.map((gate) => [gate.gate_id, gate.status, gate.target,
        gate.action_digest, gate.expected_base,
        gate.revision_hash + (gate.revision_current ? " (current)" : " (stale)"),
        gate.evidence_refs, gate.expires_at])));
    if (linkedToProject) {
      for (const gate of gates.filter((item) => item.requires_decision
          && item.status === "pending" && item.revision_current)) {
        details.append(projectDecisionForm(project, row, gate));
      }
    }
    details.append(make("h3", {text: "Evidence"}));
    const evidence = row.evidence || {};
    details.append(table(["Class", "Reference", "Status", "Freshness"],
      [...(evidence.verified || []).map((item) => ["Verified", item.reference,
        item.status, item.freshness]), ...(evidence.pending || []).map((item) => ["Pending", item.reference,
        item.status, item.freshness])]));
    if (linkedToProject) details.append(projectEvidenceForm(project, row));
    if (project) {
      const links = row.project_links || [];
      if (links.some((link) => link.project_id === project.project_id)) {
        details.append(projectWorkForm(project, row));
      } else if (!links.length) {
        details.append(projectLinkForm(project, row));
      }
    }
    details.append(detailsJson("Journal references", row));
    target.append(details);
  }
  return target;
}

function projectLinkForm(project, intent) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Link this intent to the project"}));
  section.append(make("p", {class: "muted", text: "This appends a primary project-link record to the intent's canonical outcomes journal."}));
  const button = make("button", {type: "button", text: "Link intent to project"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const idempotencyKey = "console-link-" + crypto.randomUUID();
  section.append(button, status);
  button.addEventListener("click", async () => {
    if (!window.confirm("Link intent " + intent.intent_id + " to " + project.name + " (" + project.project_id + ")?")) return;
    const payload = {project_id: project.project_id, intent_id: intent.intent_id,
      idempotency_key: idempotencyKey};
    setBusy(button, true, "Linking…");
    try {
      const result = await api("/api/project-link", null,
        {method: "POST", body: payload});
      notice(status, "Linked with journal record " + result.record_id + ".", "ok");
      await loadProjects();
    } catch (error) {
      notice(status, "Project link was not recorded: " + errorText(error), "error");
      setBusy(button, false);
    }
  });
  return section;
}

function projectIntentForm(project) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Create project intent"}));
  section.append(make("p", {class: "muted", text: "A new intent is submitted to this repository's canonical outcomes journal, then linked to this project. If the link step is interrupted, retry the same reviewed request or link the visible standalone intent."}));
  const form = make("div", {class: "form-grid"});
  const outcomeId = "intent-outcome-" + crypto.randomUUID();
  const outcomeLabel = make("label", {for: outcomeId, text: "Requested outcome"});
  const outcome = make("textarea", {id: outcomeId, maxlength: "4000", required: "required"});
  const criteriaId = "intent-criteria-" + crypto.randomUUID();
  const criteriaLabel = make("label", {for: criteriaId, text: "Success criteria (one per line, optional)"});
  const criteria = make("textarea", {id: criteriaId, maxlength: "10000"});
  const review = make("button", {type: "button", class: "secondary", text: "Review intent"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const preview = make("div", {});
  form.append(outcomeLabel, outcome, criteriaLabel, criteria, review, status, preview);
  section.append(form);
  review.addEventListener("click", () => {
    if (!outcome.reportValidity()) return;
    const criteriaRows = criteria.value.split("\n").map((value) => value.trim()).filter(Boolean);
    if (criteriaRows.length > 32 || criteriaRows.some((value) => value.length > 300)
        || new Set(criteriaRows).size !== criteriaRows.length) {
      notice(status, "Criteria must be unique, with at most 32 lines of 300 characters each.", "error");
      return;
    }
    const request = {
      project_id: project.project_id,
      intent_id: "console-intent-" + crypto.randomUUID(),
      requested_outcome: outcome.value.trim(), criteria: criteriaRows,
      submit_key: "console-submit-" + crypto.randomUUID(),
      link_key: "console-link-" + crypto.randomUUID(),
    };
    clear(preview);
    const facts = document.createElement("div");
    factGrid(facts, [["Project", project.name + " (" + project.project_id + ")"],
      ["Intent ID", request.intent_id], ["Requested outcome", request.requested_outcome],
      ["Success criteria", request.criteria.length ? request.criteria : "none"]]);
    const confirm = make("button", {type: "button", text: "Submit and link intent"});
    preview.append(facts, confirm);
    notice(status, "Review the project and intent text before appending both records.", "info");
    confirm.addEventListener("click", async () => {
      setBusy(confirm, true, "Submitting…");
      try {
        const result = await api("/api/intent/create", null,
          {method: "POST", body: request});
        notice(status, "Intent created and linked. Journal records: " +
          result.submit_record_id + ", " + result.link_record_id + ".", "ok");
        clear(preview);
        outcome.value = "";
        criteria.value = "";
        await loadProjects();
      } catch (error) {
        notice(status, "Intent operation needs attention: " + errorText(error) +
          (error.status === 503 ? " The intent may already exist; refresh and retry the same request or link the standalone intent." : ""), "error");
        setBusy(confirm, false);
      }
    });
  });
  return section;
}

function projectDecisionForm(project, intent, gate) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Review gate " + gate.gate_id}));
  section.append(make("p", {class: "muted", text: "A decision request uses the canonical gate operation. The console terminal requires the existing exact TTY confirmation phrase before recording."}));
  const form = make("div", {class: "form-grid"});
  const choiceId = "gate-choice-" + crypto.randomUUID();
  const choiceLabel = make("label", {for: choiceId, text: "Decision"});
  const choice = make("select", {id: choiceId});
  choice.append(make("option", {value: "approved", text: "Approve"}),
    make("option", {value: "rejected", text: "Reject"}));
  const detailId = "gate-detail-" + crypto.randomUUID();
  const detailLabel = make("label", {for: detailId, text: "Decision rationale"});
  const detail = make("textarea", {id: detailId, maxlength: "4000", required: "required"});
  const review = make("button", {type: "button", class: "secondary", text: "Review decision"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const preview = make("div", {});
  form.append(choiceLabel, choice, detailLabel, detail, review, status, preview);
  section.append(form);
  review.addEventListener("click", () => {
    if (!detail.reportValidity()) return;
    const decision = choice.value;
    const request = {
      project_id: project.project_id, intent_id: intent.intent_id,
      gate_id: gate.gate_id, revision_hash: gate.revision_hash,
      decision, detail: detail.value.trim(),
      idempotency_key: "console-decision-" + crypto.randomUUID(),
    };
    clear(preview);
    const facts = document.createElement("div");
    factGrid(facts, [["Project", project.name + " (" + project.project_id + ")"],
      ["Intent", intent.requested_outcome || intent.intent_id],
      ["Revision", request.revision_hash], ["Gate", gate.gate_id],
      ["Target", gate.target], ["Action digest", gate.action_digest],
      ["Expected base", gate.expected_base], ["Policy", gate.policy_version],
      ["Required evidence", gate.evidence_refs], ["Expires", gate.expires_at],
      ["Decision", decision], ["Rationale", request.detail]]);
    const phrase = (decision === "approved" ? "APPROVE " : "REJECT ") + gate.gate_id;
    const confirm = make("button", {type: "button", text: "Request terminal confirmation"});
    preview.append(facts, make("p", {class: "muted",
      text: "After confirming here, type exactly " + phrase + " in the terminal running Ozagia."}), confirm);
    notice(status, "Review the exact gate context and decision before continuing.", "info");
    confirm.addEventListener("click", async () => {
      if (!window.confirm("Request " + decision + " for gate " + gate.gate_id +
          "? You will also need to confirm " + phrase + " in the Ozagia terminal.")) return;
      setBusy(confirm, true, "Waiting for terminal confirmation…");
      notice(status, "Waiting for exact TTY confirmation in the terminal running Ozagia.", "info");
      try {
        const result = await api("/api/decision/record", null,
          {method: "POST", body: request});
        notice(status, "Decision recorded at journal record " + result.record_id + ".", "ok");
        clear(preview);
        await loadProjects();
      } catch (error) {
        notice(status, "Decision was not recorded: " + errorText(error) +
          (error.status === 409 ? " Refresh and review the current gate." : ""), "error");
        setBusy(confirm, false);
      }
    });
  });
  return section;
}

function projectEvidenceForm(project, intent) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Record evidence"}));
  section.append(make("p", {class: "muted", text: "This records an operator-supplied evidence claim against the current intent revision. The console terminal requires exact digest-bound confirmation; this form does not independently verify evidence."}));
  const form = make("div", {class: "form-grid"});
  const field = (labelText, tag, options = {}) => {
    const id = "evidence-" + crypto.randomUUID();
    const label = make("label", {for: id, text: labelText});
    const control = make(tag, {id, ...options});
    form.append(label, control);
    return control;
  };
  const source = field("Evidence source", "input", {maxlength: "128", required: "required"});
  const method = field("Method", "input", {maxlength: "128"});
  const freshness = field("Freshness", "select");
  for (const value of ["current", "stale", "unknown", "absent"]) {
    freshness.append(make("option", {value, text: value}));
  }
  const evidenceId = field("Evidence ID (optional)", "input", {maxlength: "128"});
  const refs = field("References (one per line)", "textarea", {required: "required", rows: "4"});
  const artifact = field("Artifact digest/reference (optional)", "input", {maxlength: "512"});
  const coverage = field("Coverage (optional)", "textarea", {maxlength: "512", rows: "2"});
  const detail = field("Detail (optional)", "textarea", {maxlength: "4000", rows: "2"});
  const review = make("button", {type: "button", class: "secondary", text: "Review evidence claim"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const preview = make("div", {});
  form.append(review, status, preview);
  section.append(form);
  review.addEventListener("click", () => {
    const refRows = refs.value.split("\n").map((value) => value.trim()).filter(Boolean);
    if (!source.reportValidity() || !refs.reportValidity()) return;
    if (!refRows.length || refRows.length > 32 || new Set(refRows).size !== refRows.length
        || refRows.some((ref) => !/^[A-Za-z0-9][A-Za-z0-9._/@{}~^-]{0,127}$/.test(ref))) {
      notice(status, "Provide 1-32 unique references using valid reference characters.", "error");
      return;
    }
    const request = {
      project_id: project.project_id, intent_id: intent.intent_id,
      revision_hash: intent.revision_hash, evidence_id: evidenceId.value.trim() || null,
      source: source.value.trim(), method: method.value.trim() || null,
      freshness: freshness.value, refs: refRows,
      artifact_digest: artifact.value.trim() || null,
      coverage: coverage.value.trim() || null, detail: detail.value.trim() || null,
      idempotency_key: "console-evidence-" + crypto.randomUUID(),
    };
    clear(preview);
    const facts = document.createElement("div");
    factGrid(facts, [["Project", project.name + " (" + project.project_id + ")"],
      ["Intent", intent.intent_id], ["Current revision", intent.revision_hash],
      ["Evidence ID", request.evidence_id], ["Source / method", request.source + " / " + (request.method || "-")],
      ["Freshness", request.freshness], ["References", request.refs],
      ["Artifact", request.artifact_digest], ["Coverage", request.coverage],
      ["Detail", request.detail]]);
    const confirm = make("button", {type: "button", text: "Record reviewed evidence"});
    preview.append(facts, confirm);
    notice(status, "Review the complete claim. The console terminal will request a digest-bound confirmation before writing.", "info");
    confirm.addEventListener("click", async () => {
      if (!window.confirm("Send this exact evidence claim to the console terminal for confirmation?")) return;
      setBusy(confirm, true, "Waiting for terminal confirmation…");
      notice(status, "Check the terminal running Ozagia and type its exact RECORD EVIDENCE phrase. No record is written until it matches.", "info");
      try {
        const result = await api("/api/evidence/record", null,
          {method: "POST", body: request});
        notice(status, "Evidence recorded at journal record " + result.record_id + ".", "ok");
        clear(preview);
        await loadProjects();
      } catch (error) {
        notice(status, "Evidence was not confirmed or recorded: " + errorText(error) +
          (error.status === 409 ? " Refresh and review the current revision." : ""), "error");
        setBusy(confirm, false);
      }
    });
  });
  return section;
}

function projectWorkForm(project, intent) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Add planned work"}));
  section.append(make("p", {class: "muted", text: "This appends a queued work item to the canonical outcomes journal. The current intent revision and this project's active link are required."}));
  const form = make("div", {class: "form-grid"});
  const titleId = "work-title-" + crypto.randomUUID();
  const titleLabel = make("label", {for: titleId, text: "Work title"});
  const title = make("input", {id: titleId, type: "text", maxlength: "256", required: "required"});
  const kindId = "work-kind-" + crypto.randomUUID();
  const kindLabel = make("label", {for: kindId, text: "Work kind"});
  const kind = make("select", {id: kindId});
  for (const value of ["task", "review", "testing", "planning"]) {
    kind.append(make("option", {value, text: value}));
  }
  const links = (intent.project_links || []).filter(
    (link) => link.project_id === project.project_id && link.link_id);
  const linkId = "work-link-" + crypto.randomUUID();
  const linkLabel = make("label", {for: linkId, text: "Project link"});
  const linkSelect = make("select", {id: linkId, required: "required"});
  for (const link of links) {
    linkSelect.append(make("option", {value: link.link_id,
      text: link.link_id + (link.scope ? " (" + link.scope + ")" : "")}));
  }
  const dependencyId = "work-dependencies-" + crypto.randomUUID();
  const dependencyLabel = make("label", {for: dependencyId,
    text: "Dependencies (optional; select same-intent work items)"});
  const dependencies = make("select", {id: dependencyId, multiple: "multiple", size: "4"});
  const dependencyCandidates = intent.current_revision_work || [];
  for (const item of dependencyCandidates) {
    dependencies.append(make("option", {value: item.work_id,
      text: item.title + " [" + item.state + "]"}));
  }
  const review = make("button", {type: "button", class: "secondary", text: "Review work item"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const preview = make("div", {});
  form.append(titleLabel, title, kindLabel, kind, linkLabel, linkSelect,
    dependencyLabel, dependencies,
    review, status, preview);
  section.append(form);
  if (!intent.revision_hash || !links.length) {
    review.disabled = true;
    notice(status, "Cannot add work: this intent has no current revision hash or active project link.", "warn");
    return section;
  }
  review.addEventListener("click", () => {
    if (!title.reportValidity() || !linkSelect.reportValidity()) return;
    const request = {
      project_id: project.project_id,
      intent_id: intent.intent_id,
      project_link_id: linkSelect.value,
      title: title.value.trim(),
      kind: kind.value,
      revision_hash: intent.revision_hash,
      depends_on: [...dependencies.selectedOptions].map((option) => option.value),
      idempotency_key: "console-" + crypto.randomUUID(),
    };
    clear(preview);
    const reviewFacts = document.createElement("div");
    factGrid(reviewFacts, [
      ["Project", project.name + " (" + project.project_id + ")"],
      ["Intent", intent.requested_outcome || intent.intent_id],
      ["Work title", request.title], ["Kind", request.kind],
      ["Project link", request.project_link_id],
      ["Intent revision", request.revision_hash],
      ["Dependencies", request.depends_on.length
        ? request.depends_on.map((id) => {
          const item = dependencyCandidates.find((candidate) => candidate.work_id === id);
          return item ? item.title + " (" + id + ")" : id;
        }).join(", ") : "none"],
    ]);
    const confirm = make("button", {type: "button", text: "Confirm and add work"});
    preview.append(reviewFacts, make("p", {class: "muted",
      text: "The journal will reject this request if the intent revision or project link has changed."}), confirm);
    notice(status, "Review the exact journal operation before confirming.", "info");
    confirm.addEventListener("click", async () => {
      setBusy(confirm, true, "Adding work…");
      try {
        const result = await api("/api/work/add", null,
          {method: "POST", body: request});
        notice(status, "Added " + result.work_id + " at journal record " + result.record_id + ".", "ok");
        clear(preview);
        title.value = "";
        await loadProjects();
      } catch (error) {
        notice(status, "Work was not confirmed: " + errorText(error) +
          (error.status === 409 ? " Refresh the project view and review again." : " Retry uses the same idempotency key."), "error");
        setBusy(confirm, false);
      }
    });
  });
  return section;
}

function registryRequest(payload) {
  return api("/api/project-registry", null, {method: "POST", body: payload});
}

function projectAdminForm(registry) {
  const root = $("project-admin");
  clear(root);
  const section = make("section", {class: "card"});
  section.append(make("h2", {text: "Project administration"}));
  section.append(make("p", {class: "muted", text: "Registrations are local operator metadata. Relative repository paths use the Ozagia owner root; relative outcomes state paths use the project repository. Workflow state remains in each project's outcomes journal."}));
  const form = make("div", {class: "toolbar"});
  const fields = [
    ["Project ID", "project-id", "text"],
    ["Name", "project-name", "text"],
    ["Repository path", "project-root", "text"],
    ["Outcomes state directory (optional)", "project-state-dir", "text"],
  ];
  const inputs = {};
  for (const [labelText, key, type] of fields) {
    const id = "registry-" + key;
    const label = make("label", {for: id, text: labelText});
    const input = make("input", {id, type});
    if (key !== "project-state-dir") input.required = true;
    inputs[key] = input;
    form.append(label, input);
  }
  const addButton = make("button", {type: "button", text: "Register project"});
  const adminNotice = make("div", {class: "notice", "aria-live": "polite"});
  form.append(addButton);
  section.append(form, adminNotice);
  addButton.addEventListener("click", async () => {
    if (!inputs["project-id"].reportValidity() || !inputs["project-name"].reportValidity()
        || !inputs["project-root"].reportValidity()) return;
    const payload = {
      action: "add", project_id: inputs["project-id"].value.trim(),
      name: inputs["project-name"].value.trim(),
      repository: inputs["project-root"].value.trim(),
      state_dir: inputs["project-state-dir"].value.trim() || null,
    };
    if (!window.confirm("Register " + payload.name + " (" + payload.project_id + ") at " + payload.repository + "?")) return;
    setBusy(addButton, true, "Registering…");
    try {
      await registryRequest(payload);
      await loadProjects();
    } catch (error) {
      notice(adminNotice, "Project was not registered: " + errorText(error), "error");
      setBusy(addButton, false);
    }
  });
  const rows = registry.projects || [];
  if (rows.length) {
    section.append(make("h3", {text: "Registered projects"}));
    for (const row of rows) {
      const details = make("details", {class: "card"});
      details.append(make("summary", {text: row.name + " [" + row.state + "]"}));
      const info = document.createElement("div");
      factGrid(info, [["Project ID", row.project_id], ["Repository", row.root],
        ["Outcomes state directory", row.state_dir || "repository default"]]);
      const actions = make("div", {class: "toolbar"});
      const stateAction = make("button", {type: "button",
        text: row.state === "active" ? "Archive" : "Restore"});
      stateAction.addEventListener("click", async () => {
        const action = row.state === "active" ? "archive" : "restore";
        if (!window.confirm(action + " project " + row.project_id + " (" + row.name + ")?")) return;
        setBusy(stateAction, true, action === "archive" ? "Archiving…" : "Restoring…");
        try { await registryRequest({action, project_id: row.project_id}); await loadProjects(); }
        catch (error) { notice(adminNotice, "Project update failed: " + errorText(error), "error"); setBusy(stateAction, false); }
      });
      const edit = make("details", {class: "card"});
      edit.append(make("summary", {text: "Edit metadata"}));
      const name = make("input", {type: "text", maxlength: "128", value: row.name});
      const repository = make("input", {type: "text", value: row.root});
      const stateDir = make("input", {type: "text", value: row.state_dir || ""});
      const useDefault = make("input", {type: "checkbox"});
      const save = make("button", {type: "button", text: "Save metadata"});
      const nameLabel = make("label", {text: "Name"}); nameLabel.append(name);
      const repositoryLabel = make("label", {text: "Repository path"}); repositoryLabel.append(repository);
      const stateDirLabel = make("label", {text: "Outcomes state directory"}); stateDirLabel.append(stateDir);
      const defaultLabel = make("label", {text: "Use repository default state directory"}); defaultLabel.append(useDefault);
      edit.append(nameLabel, repositoryLabel, stateDirLabel, defaultLabel, save);
      save.addEventListener("click", async () => {
        const payload = {action: "update", project_id: row.project_id,
          name: name.value.trim(), repository: repository.value.trim(),
          state_dir: stateDir.value.trim() || null,
          use_default_state_dir: useDefault.checked};
        if (!payload.name || !payload.repository) {
          notice(adminNotice, "Name and repository path are required.", "warn"); return;
        }
        if (!window.confirm("Save metadata for " + row.project_id + ": " + payload.name + " at " + payload.repository + "?")) return;
        setBusy(save, true, "Saving…");
        try { await registryRequest(payload); await loadProjects(); }
        catch (error) { notice(adminNotice, "Metadata was not saved: " + errorText(error), "error"); setBusy(save, false); }
      });
      actions.append(stateAction, edit);
      details.append(info, actions);
      section.append(details);
    }
  }
  if (registry.history && registry.history.length) {
    section.append(detailsJson("Recent registry audit history", registry.history));
  }
  root.append(section);
}

async function loadProjects() {
  const button = $("projects-refresh");
  setBusy(button, true);
  notice($("projects-notice"), "Reading registered project journals…", "info");
  clear($("projects-content"));
  try {
    const data = await api("/api/projects");
    try {
      projectAdminForm(await api("/api/project-registry"));
    } catch (adminError) {
      clear($("project-admin"));
      if (adminError.status !== 403) throw adminError;
    }
    const target = $("projects-content");
    if (!data.projects || !data.projects.length) {
      notice($("projects-notice"), "No active projects are registered. Add one with the project form above, use ozagia project add, or start with a --project override.", "warn");
      return;
    }
    notice($("projects-notice"), "Loaded " + data.project_count + " registered project(s). Project and work changes are journaled; per-project cursors are not globally ordered.", "info");
    for (const entry of data.projects) {
      const project = entry.project || {};
      const card = make("section", {class: "card"});
      card.append(make("h2", {text: project.name || project.project_id || "Project"}));
      const facts = document.createElement("div");
      factGrid(facts, [
        ["Project ID", project.project_id], ["Repository", project.repository],
        ["Journal state", entry.source && entry.source.journal_state],
        ["Cursor", entry.source && entry.source.cursor],
        ["Torn bytes", entry.source && entry.source.torn_bytes],
        ["Read at", entry.source && entry.source.checked_at],
        ["Snapshot consistent", entry.snapshot_consistent],
      ]);
      card.append(facts);
      const source = entry.source || {};
      if (entry.stale_snapshot || source.stale_snapshot) {
        card.append(noticeElement("This project snapshot changed while it was being read. Refresh before making a decision."));
      }
      if (source.tail_truncated) {
        card.append(noticeElement("The outcomes journal has a torn final record (" +
          (source.torn_bytes || 0) + " byte(s)). The projection may omit the final event; inspect with the recovery preview before writing."));
      }
      if (source.journal_state === "absent") {
        card.append(noticeElement("No outcomes journal exists at this registered project state path. The empty work list does not establish that the project has no work."));
      }
      if (entry.error) {
        card.append(make("div", {class: "notice error", text: "Project unavailable: " + entry.error}));
      } else {
        card.append(projectIntentForm(project));
        card.append(make("h3", {text: "Project work"}));
        card.append(projectIntentTable(entry.linked_intents || []));
        card.append(projectIntentDetails(entry.linked_intents || [], project));
        card.append(make("h3", {text: "Standalone work"}));
        card.append(projectIntentTable(entry.standalone_intents || []));
        card.append(projectIntentDetails(entry.standalone_intents || [], project));
        if (source.journal_state === "current"
            && !(entry.linked_intents || []).length
            && !(entry.standalone_intents || []).length) {
          card.append(noticeElement("This outcomes journal has no project-linked or standalone intents."));
        }
        const omitted = entry.omitted || {};
        if (omitted.intents || omitted.scan_truncated
            || (entry.linked_intents || []).some((row) => row.dependency_candidates_truncated)
            || (entry.standalone_intents || []).some((row) => row.dependency_candidates_truncated)) {
          card.append(noticeElement("Some journal rows were omitted or could not be inspected; see the projection details for bounds and errors."));
          card.append(detailsJson("Projection diagnostics", omitted));
        }
      }
      target.append(card);
    }
  } catch (error) {
    notice($("projects-notice"), "Project workspace unavailable: " + errorText(error), "error");
  } finally {
    setBusy(button, false);
  }
}

function noticeElement(message) {
  return make("div", {class: "notice warn", text: message});
}

/* ---------------- tabs ---------------- */
const loaders = {
  projects: loadProjects,
  graph: async () => { await loadApertures(); await loadGraphView(); },
  status: loadStatus,
  worktree: loadWorktree,
  testing: loadTesting,
  research: loadResearch,
  actions: loadActions,
};
const loaded = {};

function activate(tab) {
  for (const button of document.querySelectorAll(".tab")) {
    const selected = button.dataset.tab === tab;
    button.setAttribute("aria-selected", selected ? "true" : "false");
    button.tabIndex = selected ? 0 : -1;
  }
  for (const panel of document.querySelectorAll(".panel")) {
    panel.classList.toggle("active", panel.id === "panel-" + tab);
  }
  if (!loaded[tab] && loaders[tab]) {
    loaded[tab] = true;
    loaders[tab]();
  }
}

for (const button of document.querySelectorAll(".tab")) {
  button.addEventListener("click", () => activate(button.dataset.tab));
  button.addEventListener("keydown", (event) => {
    const tabs = [...document.querySelectorAll(".tab")];
    const index = tabs.indexOf(button);
    let next = null;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      next = tabs[(index + 1) % tabs.length];
    } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      next = tabs[(index + tabs.length - 1) % tabs.length];
    } else if (event.key === "Home") {
      next = tabs[0];
    } else if (event.key === "End") {
      next = tabs[tabs.length - 1];
    }
    if (next) {
      event.preventDefault();
      activate(next.dataset.tab);
      next.focus();
    }
  });
}
$("graph-load").addEventListener("click", loadGraphView);
$("projects-refresh").addEventListener("click", loadProjects);
$("status-refresh").addEventListener("click", loadStatus);
$("worktree-load").addEventListener("click", loadWorktree);
$("testing-load").addEventListener("click", loadTesting);
$("research-load").addEventListener("click", loadResearch);
$("actions-preview").addEventListener("click", previewAction);
$("graph-aperture").addEventListener("change", loadGraphView);
activate("graph");
</script>
</body>
</html>
"""


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ozagia.console",
        description="serve a loopback-first Ozagia project console")
    parser.add_argument("--root", default=None,
                        help="repository root (default: the current checkout)")
    parser.add_argument("--host", default=DEFAULT_HOST,
                        help=f"bind host (default: {DEFAULT_HOST}; loopback only)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help="bind port (default: 0, an ephemeral port)")
    parser.add_argument("--open", action="store_true", dest="open_browser",
                        help="open the token URL in the default browser")
    parser.add_argument("--token", default=None,
                        help="explicit URL-safe token (default: a random token)")
    parser.add_argument("--allow-remote", action="store_true",
                        help="allow a non-loopback bind; requires --token "
                             "(not recommended)")
    parser.add_argument(
        "--project", action="append", default=[], metavar="ID|NAME|ROOT[|STATE_DIR]",
        help="override projects for this console process (repeatable); "
             "STATE_DIR is optional and relative paths are rooted at ROOT")
    return parser


def _parse_project(value: str) -> ProjectRegistration:
    parts = value.split("|", 3)
    if len(parts) not in (3, 4) or not all(parts[:3]):
        raise ConsoleError(
            "--project must be ID|NAME|ROOT or ID|NAME|ROOT|STATE_DIR")
    root = Path(parts[2]).expanduser()
    if not root.is_absolute():
        root = Path.cwd() / root
    state_dir = Path(parts[3]).expanduser() if len(parts) == 4 and parts[3] else None
    return ProjectRegistration(parts[0], parts[1], root, state_dir)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser() if args.root else repo_root()
    try:
        if not root.is_dir():
            print(f"error: repository root does not exist: {root}", file=sys.stderr)
            return 2
        if args.project:
            projects = tuple(_parse_project(value) for value in args.project)
        else:
            from ozagia.core.project_registry import active_registrations, read_registry
            registry = read_registry(root)
            projects = (active_registrations(root) if registry["present"] else None)
        print("ozagia console: project metadata updates are local; reviewed "
              "intent, decision and work operations append to outcomes journals. No repository-file writes, model "
              "calls or outbound network requests.", flush=True)
        serve(root, host=args.host, port=args.port, token=args.token,
              open_browser=args.open_browser, allow_remote=args.allow_remote,
              projects=projects, manage_registry=not bool(args.project))
        return 0
    except ConsoleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nozagia console stopped.")
        return 0


__all__ = [
    "COOKIE_NAME", "ConsoleError", "ConsoleServer", "ConsoleState",
    "build_parser", "create_server", "main", "serve",
]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
