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

It can append reviewed project-scoped work, operator-confirmed evidence, and
operator stops through the canonical outcomes journal. It never edits repository files, applies host actions, builds
or refreshes the graph, calls a model or makes a network request. By default
the only listener is a loopback HTTP server. Local API requests require a
token or its cookie. Explicit public read-only mode permits remote GET/HEAD
requests without credentials; remote POST operations are always rejected.

Usage::

    python -m ozagia.console --root . --port 0 --open
    python -m ozagia.console --root . --host 127.0.0.1 --port 8765

The console deliberately has no static-file route.  Unknown paths are 404s;
there is no directory traversal surface.
"""
from __future__ import annotations

import argparse
import contextvars
import errno
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.parse
import webbrowser
from bisect import bisect_left
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ozagia.config import repo_root, state_path
from ozagia.core import actions as core_actions
from ozagia.core import access as core_access
from ozagia.core import agent_bridge as core_runs
from ozagia.core import attention as core_attention
from ozagia.core import auto_gates as core_auto_gates
from ozagia.core import apertures as core_apertures
from ozagia.core import files as core_files
from ozagia.core import gate_policy
from ozagia.core import instruction_map as core_instruction_map
from ozagia.core import instruction_store as core_instruction
from ozagia.core import research_index as core_research_index
from ozagia.core import research_links as core_research_links
from ozagia.core import research_ui as core_research_ui
from ozagia.core import webauthn as core_webauthn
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
from ozagia.core.outcomes.return_summary import return_to_work_summary
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.view import view as outcomes_view
from ozagia.harness.runner_activity import runner_activity
from ozagia.integrations.outcomes.tracker import comment_id

LOGGER = logging.getLogger("ozagia.console")

SCHEMA = 1
COOKIE_NAME = "ozagia_console"
COOKIE_MAX_AGE = 12 * 60 * 60
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 0
# "classic" serves the embedded console at /; "next" serves the built site
# from console_web/ at / and every app path. /classic always serves the
# embedded console.
UI_CHOICES = ("classic", "next")
DEFAULT_UI = "classic"
_WEB_DIR = Path(__file__).with_name("console_web")
# The built site loads only same-origin files; no inline script or style.
_WEB_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
            "manifest-src 'self'; base-uri 'none'; form-action 'none'; "
            "frame-ancestors 'none'")
_CLASSIC_CSP = ("default-src 'none'; style-src 'unsafe-inline'; "
                "script-src 'unsafe-inline'; img-src data:; connect-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
_WEB_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}
_WEB_FILE_RE = re.compile(r"/(?:assets/)?([A-Za-z0-9_-][A-Za-z0-9._-]{0,127})")
# App page paths have no file extension in any segment, so they never collide
# with a static file. /api and /assets are excluded before this is checked.
# Segments may be percent-encoded IDs; the site also encodes "." so page
# paths stay dot-free.
_WEB_PAGE_RE = re.compile(r"/(?:[A-Za-z0-9_~%-]{1,384}(?:/[A-Za-z0-9_~%-]{1,384}){0,15}/?)?")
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
# A run request is up to 8,000 characters. Browsers send UTF-8 (4 bytes for an
# astral character), but a JSON writer may escape every character: a
# non-BMP character then takes 12 bytes (a surrogate pair of \uXXXX escapes).
# 8,000 × 12 bytes plus the fields fits in 128 KiB.
MAX_RUN_BODY = 131_072
MAX_VIEW_DEPTH = 32
MAX_TOP = 50
MAX_PROJECT_EVENT_HISTORY = 100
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
# The outcomes store's own intent identifier grammar (records.identifier).
_INTENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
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
    token: str | None
    host: str
    display_host: str
    remote: bool
    public_read_only: bool = False
    runner_proxy: tuple[str, str] | None = None
    runner_projects: tuple[ProjectRegistration, ...] = ()
    projects: tuple[ProjectRegistration, ...] = ()
    manage_registry: bool = True
    limiter: _RateLimiter = field(default_factory=_RateLimiter)
    ui: str = DEFAULT_UI
    # Named sign-in (OpenID Connect). When set, every page and API call needs
    # a signed-in principal, and access follows the owner access registry.
    oidc: Any = None
    public_origin: str | None = None
    allow_remote_writes: bool = False
    # The Run lens's bridge to the owner's agent service, or None (no service connected).
    agent_bridge: Any = None


class ConsoleServer(ThreadingHTTPServer):
    """A threaded HTTP server carrying the console's immutable state."""

    daemon_threads = True
    allow_reuse_address = True
    block_on_close = False

    def __init__(self, server_address: tuple[str, int],
                 handler_class: type[BaseHTTPRequestHandler], *,
                 state: ConsoleState) -> None:
        self.state = state
        # Set on shutdown so live-run streams end instead of holding the process.
        self.stop_streams = threading.Event()
        # Set by create_server when --auto-decide-interval is given; started by serve().
        self.auto_decider: AutoDecider | None = None
        super().__init__(server_address, handler_class)

    def shutdown(self) -> None:
        self.stop_streams.set()
        super().shutdown()

    def server_close(self) -> None:
        self.stop_streams.set()
        super().server_close()

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        host = self.state.display_host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        base = f"http://{host}:{self.port}/"
        if self.state.public_read_only:
            return base
        if self.state.oidc is not None:
            return (self.state.public_origin or base.rstrip("/")) + "/"
        query = urllib.parse.urlencode({"token": self.state.token})
        return f"{base}?{query}"


class AutoDecider:
    """Runs the automatic gate evaluator over the console's projects every ``interval`` seconds.

    It runs only when the console can write (see ``_checked_auto_decide_interval``)
    and only while :func:`serve` runs it. Each approval is journaled and audited
    by the evaluator itself; this class only schedules passes and logs them.
    """

    def __init__(self, server: "ConsoleServer", interval: int) -> None:
        self.server = server
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> list[dict[str, Any]]:
        """One evaluation pass. A failure is logged, and the next pass tries again."""
        state_ = self.server.state
        try:
            rows = core_auto_gates.evaluate(state_.projects, state_.root)
        except Exception:
            LOGGER.exception("automatic gate evaluation failed; the next pass tries again")
            return []
        for row in rows:
            where = f"gate {row['gate_id']} in project {row['project_id']}"
            if row["error"]:
                LOGGER.warning("automatic gate evaluation could not read %s: %s", where, row["error"])
            elif row["decided"]:
                LOGGER.info("approved %s automatically by %s", where, row["policy_version"])
            else:
                LOGGER.debug("left %s pending: %s", where, "; ".join(row["unmet"]))
        return rows

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="ozagia-auto-decide", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.tick()


# --------------------------------------------------------------------------- #
# validation and configuration
# --------------------------------------------------------------------------- #
def _checked_auto_decide_interval(value: Any, state_: "ConsoleState") -> int:
    """The evaluator's interval, if this console may run it. It never runs read-only or without writes."""
    minimum = core_auto_gates.MIN_INTERVAL_S
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConsoleError(f"--auto-decide-interval must be a whole number of seconds, at least {minimum}")
    if state_.public_read_only:
        raise ConsoleError("--auto-decide-interval cannot run on a public read-only console")
    if not _server_writes(state_):
        raise ConsoleError("--auto-decide-interval needs a console that accepts writes: a local token console, "
                           "or --oidc-issuer with --allow-remote-writes")
    return value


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


def _resolve_project_state_dirs(
    owner_root: Path,
    projects: Iterable[ProjectRegistration],
) -> tuple[ProjectRegistration, ...]:
    """Keep the owner override local to the owner project.

    ``OZAGIA_STATE_DIR`` configures this console's owner repository. Applying
    it implicitly to every registered repository would alias their outcome
    journals, so projects without an explicit state directory use their own
    repository-local state unless they are the owner.
    """
    owner = Path(owner_root).expanduser().resolve()
    resolved: list[ProjectRegistration] = []
    for project in projects:
        project_root = Path(project.root).expanduser().resolve()
        state_dir = project.state_dir
        if state_dir is None and project_root != owner:
            state_dir = project_root / ".ozagia" / "outcomes"
        resolved.append(replace(project, root=project_root,
                                state_dir=state_dir))
    return tuple(resolved)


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
                  public_read_only: bool = False,
                  runner_proxy: tuple[str, str] | None = None,
                  runner_projects: Iterable[ProjectRegistration] = (),
                  projects: Iterable[ProjectRegistration] | None = None,
                  manage_registry: bool = True,
                  ui: str = DEFAULT_UI,
                  oidc: Any = None,
                  public_url: str | None = None,
                  allow_remote_writes: bool = False,
                  auto_decide_interval: int | None = None,
                  agent_service: str | Path | None = None) -> ConsoleServer:
    """Create (but do not serve) a bound console server.

    Binding a non-loopback address is refused unless ``allow_remote=True`` and
    an explicit token is supplied.  No request is accepted until
    ``serve_forever`` is called.
    """
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise ConsoleError(f"repository root does not exist: {root_path}")
    if ui not in UI_CHOICES:
        raise ConsoleError(f"ui must be one of: {', '.join(UI_CHOICES)}")
    public_origin = None
    if oidc is not None:
        if public_read_only:
            raise ConsoleError("--oidc-issuer cannot be combined with --public-read-only")
        if not public_url:
            raise ConsoleError("--oidc-issuer requires --public-url")
        parsed = urllib.parse.urlsplit(public_url)
        if parsed.scheme not in ("https", "http") or not parsed.netloc or parsed.path not in ("", "/"):
            raise ConsoleError("--public-url must be the site's origin, e.g. https://ozagia.example.org")
        if parsed.scheme == "http" and not _loopback_host(parsed.hostname or ""):
            raise ConsoleError("--public-url must use https unless it is a loopback address")
        public_origin = f"{parsed.scheme}://{parsed.netloc}".lower()
    if allow_remote_writes and oidc is None:
        raise ConsoleError("--allow-remote-writes requires --oidc-issuer")
    project_rows = tuple(projects or ())
    if projects is None:
        project_rows = (ProjectRegistration(
            project_id="local", name=root_path.name or "Local project",
            root=root_path),)
    project_rows = _resolve_project_state_dirs(root_path, project_rows)
    runner_rows = _resolve_project_state_dirs(root_path, tuple(runner_projects))
    if {p.project_id for p in project_rows} & {p.project_id for p in runner_rows}:
        raise ConsoleError("runner project IDs must not duplicate regular project IDs")
    if not isinstance(host, str) or not host.strip():
        raise ConsoleError("host must be a non-empty string")
    remote = not _loopback_host(host)
    if remote and not allow_remote:
        raise ConsoleError(
            f"refusing non-loopback host {host!r}; the console is loopback-only "
            "(pass --allow-remote with an explicit token to override)")
    if public_read_only and not remote:
        raise ConsoleError("--public-read-only requires a non-loopback bind")
    if public_read_only and token is not None:
        raise ConsoleError("--public-read-only cannot be combined with --token")
    bridge = None
    if agent_service is not None:
        if public_read_only:
            raise ConsoleError("--agent-service cannot be combined with --public-read-only")
        if not str(agent_service).strip():
            raise ConsoleError("--agent-service needs the path of the service socket")
        bridge = core_runs.RunBridge(root_path, Path(agent_service).expanduser())
    if runner_proxy is not None:
        if not public_read_only:
            raise ConsoleError("--runner-proxy requires --public-read-only")
        try:
            peer = str(ipaddress.ip_address(runner_proxy[0]))
            authority = runner_proxy[1].lower()
            if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", authority):
                raise ValueError
        except (ValueError, IndexError) as exc:
            raise ConsoleError("--runner-proxy requires IP|HOSTNAME") from exc
        runner_proxy = peer, authority
    if remote and token is None and not public_read_only and oidc is None:
        raise ConsoleError(
            "a non-loopback host requires an explicit --token value")
    token_value = (None if public_read_only or oidc is not None
                   else _token(token, remote=remote))
    bind_host, family = _bind_host(host)
    limiter = _RateLimiter()
    state = ConsoleState(
        root=root_path, token=token_value, host=bind_host,
        display_host=_display_host(host), remote=remote,
        public_read_only=public_read_only,
        runner_proxy=runner_proxy,
        runner_projects=runner_rows,
        projects=project_rows,
        manage_registry=manage_registry,
        limiter=limiter,
        ui=ui,
        oidc=oidc,
        public_origin=public_origin,
        allow_remote_writes=allow_remote_writes,
        agent_bridge=bridge,
    )

    interval = (None if auto_decide_interval is None
                else _checked_auto_decide_interval(auto_decide_interval, state))

    class _Server(ConsoleServer):
        address_family = family

    try:
        server = _Server((bind_host, _port(port)), _ConsoleHandler, state=state)
    except OSError as exc:
        raise ConsoleError(f"cannot bind {bind_host}:{port}: {exc}") from None
    if interval is not None:
        server.auto_decider = AutoDecider(server, interval)
    return server


def serve(root: str | Path, *, host: str = DEFAULT_HOST,
          port: int = DEFAULT_PORT, token: str | None = None,
          open_browser: bool = False,
          allow_remote: bool = False,
          public_read_only: bool = False,
          runner_proxy: tuple[str, str] | None = None,
          runner_projects: Iterable[ProjectRegistration] = (),
          projects: Iterable[ProjectRegistration] | None = None,
          manage_registry: bool = True,
          ui: str = DEFAULT_UI,
          oidc: Any = None,
          public_url: str | None = None,
          allow_remote_writes: bool = False,
          auto_decide_interval: int | None = None,
          agent_service: str | Path | None = None) -> None:
    """Serve the project console until Ctrl-C or ``shutdown()``.

    The URL is printed with its token.  With ``open_browser`` the default
    browser is asked to open that exact loopback URL.  With
    ``auto_decide_interval`` the automatic gate evaluator runs in a background
    thread until the server stops.
    """
    server = create_server(root, host=host, port=port, token=token,
                           allow_remote=allow_remote,
                           public_read_only=public_read_only, runner_proxy=runner_proxy, projects=projects,
                           runner_projects=runner_projects,
                           manage_registry=manage_registry, ui=ui, oidc=oidc,
                           public_url=public_url, allow_remote_writes=allow_remote_writes,
                           auto_decide_interval=auto_decide_interval,
                           agent_service=agent_service)
    url = server.url
    print(f"ozagia project console: {url}", flush=True)
    if server.state.public_read_only:
        print("Access: public read-only mode; all POST writes are disabled.",
              flush=True)
    elif server.state.oidc is not None:
        print("Access: OpenID Connect sign-in; roles come from the owner "
              "access registry.", flush=True)
    else:
        print("Security: the URL and cookie are bearer credentials. Do not "
              "share them.", flush=True)
    if server.state.remote:
        print("WARNING: a non-loopback host is bound. HTTP is unencrypted; "
              "use only on a trusted network.", file=sys.stderr, flush=True)
    else:
        print("Binding: loopback only.", flush=True)
    decider = server.auto_decider
    if decider is not None:
        print(f"Automatic gate decisions: every {decider.interval} seconds, when a gate's automatic-v1 "
              "conditions hold. Each decision is journaled and audited.", flush=True)
        decider.start()
    if server.state.agent_bridge is not None:
        print(f"Agent service: {server.state.agent_bridge.socket}. It is used on request; "
              "the console never starts it.", flush=True)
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
        if decider is not None:
            decider.stop()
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


# The journal actor for this request's writes: the local operator in token
# mode, the signed-in principal otherwise, so the journal itself records who
# made each change.
_ACTOR: contextvars.ContextVar[str] = contextvars.ContextVar(
    "console_actor", default="local-console-operator")
_AUDIT_LOCK = threading.Lock()
SESSION_COOKIE = "ozagia_session"
MAX_AUDIT_BYTES = 10 * 1024 * 1024
LOGIN_COOKIE = "ozagia_login"
CSRF_HEADER = "X-Ozagia-CSRF"


@dataclass(frozen=True)
class _Caller:
    """Who is asking and what they may do, resolved once per request."""

    mode: str  # "token", "oidc", "public" or "anonymous"
    grants: core_access.Grants
    key: str | None = None  # stable principal key for logs and limits
    session: Any = None

    @property
    def signed_in(self) -> bool:
        return self.mode in {"token", "oidc"}


def _journal_actor(caller: "_Caller") -> str:
    if caller.mode != "oidc" or caller.session is None:
        return "local-console-operator"
    actor = f"oidc:{caller.session.subject}@{caller.session.issuer}"
    printable = actor.isprintable() and len(actor) <= 200
    return actor if printable else f"oidc:{caller.key}"


def _principal_key(issuer: str, subject: str) -> str:
    digest = hashlib.sha256(f"{issuer}\n{subject}".encode()).hexdigest()[:32]
    return f"oidc-{digest}"


def _server_writes(state: ConsoleState) -> bool:
    """Whether this console accepts any write at all, before roles."""
    if state.public_read_only:
        return False
    if state.oidc is not None:
        # Behind a TLS proxy a signed-in console is usually bound to loopback,
        # so the bind says nothing about who can reach it: the flag decides.
        return state.allow_remote_writes
    return not state.remote


def _visible_projects(state: ConsoleState, caller: _Caller) -> tuple[ProjectRegistration, ...]:
    return tuple(p for p in state.projects if caller.grants.role(p.project_id) is not None)


def _require_role(caller: _Caller, project_id: Any, role: str) -> None:
    if not isinstance(project_id, str) or not caller.grants.allows(project_id, role):
        # Same answer whether the project exists or not, so access does not
        # reveal which projects are registered.
        raise RequestError(HTTPStatus.FORBIDDEN, "forbidden",
                           f"this needs the {role} role on the project")


def _require_system(caller: _Caller) -> None:
    if not caller.grants.system_allowed:
        raise RequestError(HTTPStatus.FORBIDDEN, "forbidden",
                           "this needs operator (system) access")


# Roles needed for each write. Personal attention state needs only a
# signed-in principal; project registry changes need system access.
_WRITE_ROLES = {
    "/api/intent/create": "contributor", "/api/intent/revise": "contributor",
    "/api/project-link": "contributor", "/api/work/add": "contributor",
    "/api/research/link": "contributor", "/api/research/unlink": "contributor",
    "/api/instruction/confirm": "contributor",
    "/api/work/cancel": "contributor", "/api/work/interrupt": "contributor",
    "/api/work/start": "contributor", "/api/work/queue-attempt": "contributor",
    "/api/work/finish": "contributor", "/api/evidence/record": "contributor",
    "/api/evidence/assurance": "contributor",
    "/api/approval/request": "contributor", "/api/decision/record": "approver",
    "/api/gate/policy": "owner", "/api/gate/policy/preview": "owner",
}


def _research_audit_facts(extra: dict[str, Any] | None, result: Any, status: int) -> dict[str, Any]:
    """The intent and investigation a link write names, and what it changed.

    ``outcome`` is ``recorded`` when the journal gained an event, ``duplicate``
    when nothing changed, and ``refused`` for an error reply.
    """
    facts: dict[str, Any] = {}
    for key in ("intent_id", "investigation_id"):
        if extra and isinstance(extra.get(key), str):
            facts[key] = extra[key]
    if isinstance(result, dict) and isinstance(result.get("changed"), bool):
        facts["changed"] = result["changed"]
        facts["outcome"] = "recorded" if result["changed"] else "duplicate"
    elif status >= 400:
        facts["outcome"] = "refused"
    return facts


def _audit(state: ConsoleState, caller: _Caller, route: str, project_id: Any,
           status: int, result: Any = None, extra: Mapping[str, Any] | None = None) -> None:
    """Append one line per signed-in write attempt to the owner audit log."""
    if caller.mode != "oidc" or caller.session is None or route in _UNAUDITED_ROUTES:
        return
    if status >= 400 and not caller.grants.roles and not caller.grants.system_allowed:
        # A principal with no grant at all cannot change anything; recording
        # each refusal would only let them flush the log of real changes.
        return
    entry = {"at": int(time.time() * 1000), "issuer": caller.session.issuer,
             "subject": caller.session.subject, "route": route,
             "project_id": project_id if isinstance(project_id, str) else None,
             "status": int(status)}
    if isinstance(result, dict):
        for key in ("record_id", "intent_id", "work_id", "attempt_id", "gate_id", "policy_version",
                    "investigation_id"):
            if isinstance(result.get(key), str):
                entry[key] = result[key]
    if route in _RESEARCH_LINK_ROUTES:
        entry.update(_research_audit_facts(extra, result, status))
    if route in _INSTRUCTION_ROUTES:
        entry.update(_instruction_audit_facts(extra, result, status))
    for key in ("assurance_level", "assurance_policy_version", "binding_digest", "credential_id"):
        if extra and isinstance(extra.get(key), str):
            entry[key] = extra[key]
    run = extra.get("run") if extra else None
    if isinstance(run, dict):
        entry["run"] = {key: run[key] for key in _RUN_AUDIT_FIELDS if key in run}
        if entry["project_id"] is None and isinstance(run.get("project_id"), str):
            entry["project_id"] = run["project_id"]
    if extra and "assurance_level" in extra:
        # A retry returns the earlier record without checking a grant; say so.
        entry["reauth_grant_used"] = bool(extra.get("reauth_grant_used"))
        if isinstance(result, dict) and isinstance(result.get("duplicate"), bool):
            entry["duplicate"] = result["duplicate"]
    path = state_path(state.root, "access", "audit.jsonl")
    try:
        with _AUDIT_LOCK:
            if path.exists() and path.stat().st_size > MAX_AUDIT_BYTES:
                # Keep one previous file. The journal records each change's
                # actor too, so rotation never loses who made a change.
                os.replace(path, path.with_suffix(".jsonl.1"))
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n")
    except OSError:
        LOGGER.exception("could not append to the access audit log")


def _session_payload(state: ConsoleState, caller: _Caller) -> dict[str, Any]:
    roles = {p.project_id: caller.grants.role(p.project_id) for p in state.projects
             if caller.grants.role(p.project_id) is not None}
    session = caller.session
    return {
        "schema": "ozagia.console.session.v1", "mode": caller.mode,
        "signed_in": caller.signed_in,
        "principal": ({"issuer": session.issuer, "subject": session.subject,
                       "name": session.name, "email": session.email} if session else None),
        "roles": roles, "system": caller.grants.system_allowed,
        "writes": _server_writes(state) and caller.signed_in,
        "csrf": session.csrf if session else None,
        "signin": state.oidc is not None,
    }


# The local console has one operator and no identity provider, so its
# personal attention log belongs to this fixed principal. Named principals
# arrive with authenticated sessions.
LOCAL_PRINCIPAL = "local-operator"


def _attention_log(state: ConsoleState, caller: _Caller | None = None) -> core_attention.AttentionLog | None:
    """The caller's personal log, or None where there is no signed-in principal."""
    caller = caller or _Caller("token", core_access.LOCAL_OPERATOR)
    if not _server_writes(state) or not caller.signed_in:
        return None
    if caller.mode == "oidc":
        return core_attention.AttentionLog(state_path(state.root), caller.key)
    return core_attention.AttentionLog(state_path(state.root), LOCAL_PRINCIPAL)


def _attention_payload(state: ConsoleState, caller: _Caller | None = None) -> dict[str, Any]:
    caller = caller or _Caller("token", core_access.LOCAL_OPERATOR)
    log = _attention_log(state, caller)
    occurrences, titles = _run_request_occurrences(state, caller)
    try:
        payload = core_attention.inbox(_visible_projects(state, caller), log,
                                       extra_occurrences=occurrences, extra_titles=titles,
                                       owner_root=state.root)
    except core_attention.AttentionError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "attention_unavailable", str(exc)) from None
    payload["personal"] = log is not None
    return payload


def _attention_write(state: ConsoleState, path: str, payload: Any,
                     caller: _Caller | None = None) -> dict[str, Any]:
    log = _attention_log(state, caller)
    if log is None:
        raise RequestError(HTTPStatus.FORBIDDEN, "remote_write_disabled",
                           "personal attention state is local only")
    now = int(time.time() * 1000)
    if not isinstance(payload, dict):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attention_request", "a JSON object is required")
    try:
        if path.endswith("/snooze"):
            if set(payload) != {"occurrences", "until"}:
                raise core_attention.AttentionError("snooze takes occurrences and until")
            log.snooze(payload["occurrences"], payload["until"], now)
            return {"schema": "ozagia.attention.snooze_result.v1",
                    "occurrences": payload["occurrences"], "until": payload["until"]}
        if not set(payload) <= {"occurrence", "surface", "replay_of"} or "occurrence" not in payload:
            raise core_attention.AttentionError("presented takes occurrence, surface and replay_of")
        presentation = log.presented(payload["occurrence"], payload.get("surface", "notification"),
                                     now, payload.get("replay_of"))
        return {"schema": "ozagia.attention.presented_result.v1", "presentation": presentation}
    except core_attention.AttentionError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attention_request", str(exc)) from None


def _site_summary(state: ConsoleState, caller: _Caller | None = None) -> dict[str, Any]:
    """Registered projects and whether each journal exists, without reading it.

    The site paints its shell from this before any journal is replayed. It
    reports no repository paths, so it is safe for public read-only mode.
    """
    caller = caller or _Caller("token", core_access.LOCAL_OPERATOR)
    rows = []
    for project in _visible_projects(state, caller):
        try:
            journal = OutcomeStore(project.root, state_dir=project.state_dir).journal
            present = journal.is_file()
            status = "present" if present else ("absent" if not journal.exists() else "unavailable")
        except (OutcomeError, OSError, ValueError):
            status = "unavailable"
        rows.append({"id": project.project_id, "name": project.name, "journal": status,
                     "role": caller.grants.role(project.project_id)})
    return {"schema": "ozagia.console.site_summary.v1", "projects": rows,
            "writes": _server_writes(state) and caller.signed_in}


MAX_GOAL_WORK = 500


def _goal_payload(state_: ConsoleState, params: Mapping[str, str],
                  caller: _Caller | None = None) -> dict[str, Any]:
    """Everything the site's goal page reads, from one validated snapshot.

    Visibility matches the history route: a goal linked only to other
    projects is not visible here; an unlinked goal in this journal is.
    """
    _only(params, {"project_id", "intent_id"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    intent_id = _text_param(params, "intent_id", default=None,
                            pattern=_INTENT_ID_RE, label="intent_id")
    if project_id is None or intent_id is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_goal_request",
                           "project_id and intent_id are required")
    caller = caller or _Caller("token", core_access.LOCAL_OPERATOR)
    _require_role(caller, project_id, "viewer")
    project = next((row for row in state_.projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir)
    try:
        state = store.read_snapshot()
        intent = state.intent(intent_id)
        links = state.project_links_for(intent_id)
        own_links = [link for link in links if link.payload.get("project_id") == project_id]
        if links and not own_links:
            raise RequestError(HTTPStatus.NOT_FOUND, "goal_not_found",
                               "this goal is not visible in this project")
        detail = outcomes_view(intent_id, store, events_limit=1)
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "goal_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "goal_unavailable", str(exc)) from None
    current = intent.revision_hash
    work_items = sorted(state.work_for(intent_id), key=lambda item: item.created_at)
    completed = {item.work_id for item in work_items if item.state == "completed"}
    attempts: dict[str, list[dict[str, Any]]] = {}
    for attempt in sorted(state.attempts_for(intent_id), key=lambda item: item.created_at):
        attempts.setdefault(attempt.work_id, []).append({
            "attempt_id": attempt.attempt_id, "state": attempt.state, "outcome": attempt.outcome,
            "worker_ref": attempt.worker_ref, "assignment_ref": attempt.assignment_ref,
            "created_at": attempt.created_at, "started_at": attempt.started_at,
            "finished_at": attempt.finished_at, "detail": attempt.detail,
            "evidence_refs": list(attempt.evidence_refs)})
    work = [{
        "work_id": item.work_id, "title": item.title, "kind": item.kind, "state": item.state,
        "revision": item.revision, "revision_hash": item.revision_hash,
        "revision_current": item.revision_hash == current,
        "description": (item.details.get("description", "")[:4000]
                        if isinstance(item.details.get("description"), str) else ""),
        "milestone_id": item.details.get("milestone_id") if isinstance(
            item.details.get("milestone_id"), str) else None,
        "depends_on": list(item.depends_on),
        "blocked_by": [dep for dep in item.depends_on if dep not in completed],
        "stale_reason": item.stale_reason, "created_at": item.created_at,
        "updated_at": item.updated_at, "attempts": attempts.get(item.work_id, [])[-20:],
    } for item in work_items[-MAX_GOAL_WORK:]]
    keep = ("status", "intent", "revision", "criteria", "criteria_summary", "evidence",
            "current_work", "current_attempt", "work_summary", "pending_decision",
            "blocker", "operations", "gates", "decisions", "outcome", "latest_outcome",
            "last_event", "cursor")
    tracker = []
    if own_links:
        tracker = _project_intent_revision_detail(
            state_.projects, {"project_id": project_id, "intent_id": intent_id})["tracker_references"]
    writes = bool(_server_writes(state_) and caller.signed_in and caller.grants.allows(project_id, "contributor"))
    return {
        "schema": "ozagia.console.goal.v1", "read_only": True,
        "project_id": project_id, "project_name": project.name, "intent_id": intent_id,
        **{key: detail.get(key) for key in keep},
        "linked": bool(own_links),
        "project_link_ids": [link.payload.get("link_id") for link in own_links
                             if isinstance(link.payload.get("link_id"), str)],
        "work": work, "work_total": len(work_items),
        "work_truncated": len(work_items) > MAX_GOAL_WORK,
        "tracker_references": tracker,
        "instruction": _instruction_panel(store, state, intent_id, writes),
        "writes": writes,
        "role": caller.grants.role(project_id),
        "investigations": _goal_investigations(state_, project, state, intent_id),
        "console_writes": bool(_server_writes(state_) and caller.signed_in),
    }


MAX_GOAL_INVESTIGATIONS = 50
MAX_INVESTIGATION_LIST_PROJECTS = 32
RESEARCH_LIST_SCHEMA = "ozagia.console.research_investigations.v1"
RESEARCH_ITEM_SCHEMA = "ozagia.console.research_investigation.v1"
_RESEARCH_LINK_ROUTES = frozenset({"/api/research/link", "/api/research/unlink"})


def _research_location(state_: ConsoleState,
                       project: ProjectRegistration) -> core_research_index.Location:
    """A project's investigation folders. ``OZAGIA_STATE_DIR`` applies to the owner's repository only."""
    return core_research_index.location(project.root, owner_root=state_.root)


def _goal_investigations(state_: ConsoleState, project: ProjectRegistration, state: Any,
                         intent_id: str) -> list[dict[str, Any]]:
    """Investigations linked to one goal, with their question wording.

    A linked investigation whose file is missing, too large, a symlink or
    malformed is still listed, with ``available: false`` and the reason, so the
    link can be undone.
    """
    out: list[dict[str, Any]] = []
    location = _research_location(state_, project)
    links = core_research_links.replay(state.records, intent_id, project.project_id)
    for link in links[:MAX_GOAL_INVESTIGATIONS]:
        investigation_id = link["investigation_id"]
        row: dict[str, Any] = {
            "investigation_id": investigation_id,
            "project_id": project.project_id,
            "linked_at": link["linked_at"],
            "linked_by": link["linked_by"],
            "link_record_id": link["link_record_id"],
        }
        try:
            summary = core_research_index.describe(location, investigation_id)
        except core_research_index.InvestigationError as exc:
            row.update({"available": False, "reason": exc.code, "question": None,
                        "mode": None, "counts": None})
        else:
            row.update({"available": True, "reason": None, "question": summary["question"],
                        "mode": summary["mode"], "counts": summary["counts"]})
        out.append(row)
    return out


def _research_project(state_: ConsoleState, project_id: str) -> ProjectRegistration:
    project = next((row for row in state_.projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    return project


def _research_request_error(exc: core_research_index.InvestigationError) -> RequestError:
    if exc.code == "not_found":
        return RequestError(HTTPStatus.NOT_FOUND, "missing_investigation", str(exc))
    if exc.code == "invalid_id":
        return RequestError(HTTPStatus.BAD_REQUEST, "invalid_investigation", str(exc))
    if exc.code == "too_large":
        return RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "investigation_too_large", str(exc))
    if exc.code == "invalid_graph":
        return RequestError(HTTPStatus.CONFLICT, "invalid_graph", str(exc))
    return RequestError(HTTPStatus.CONFLICT, "investigation_unavailable", str(exc))


def _project_goal_links(project: ProjectRegistration) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Current investigation links of one project's goals, from its journal.

    Returns ``("current" | "absent" | "unavailable", {investigation_id: goals})``.
    A journal that cannot be read is reported, not guessed at.
    """
    store = OutcomeStore(project.root, state_dir=project.state_dir)
    try:
        if not store.journal.exists():
            return "absent", {}
        snapshot = store.read_snapshot()
    except (OutcomeError, OSError, ValueError):
        return "unavailable", {}
    by_investigation: dict[str, list[dict[str, Any]]] = {}
    for intent_id, links in core_research_links.replay_by_intent(
            snapshot.records, project.project_id).items():
        intent = snapshot.intents.get(intent_id)
        title = (intent.current_revision.requested_outcome[:300]
                 if intent is not None else intent_id)
        for link in links:
            by_investigation.setdefault(link["investigation_id"], []).append(
                {"intent_id": intent_id, "title": title})
    return "current", by_investigation


def _research_investigations_payload(state_: ConsoleState, params: Mapping[str, str],
                                     caller: _Caller) -> dict[str, Any]:
    """Investigations per visible project, with the goals each one is linked to."""
    _only(params, {"project_id"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    truncated = False
    if project_id is not None:
        _require_role(caller, project_id, "viewer")
        projects: tuple[ProjectRegistration, ...] = (_research_project(state_, project_id),)
    else:
        visible = _visible_projects(state_, caller)
        truncated = len(visible) > MAX_INVESTIGATION_LIST_PROJECTS
        projects = visible[:MAX_INVESTIGATION_LIST_PROJECTS]
    rows = []
    for project in projects:
        listing = core_research_index.list_project(_research_location(state_, project))
        links_state, links = _project_goal_links(project)
        for item in listing["investigations"]:
            item["project_id"] = project.project_id
            item["linked_goals"] = links.get(item["investigation_id"], [])
        rows.append({
            "project_id": project.project_id,
            "project_name": project.name,
            "role": caller.grants.role(project.project_id),
            "can_link": bool(_server_writes(state_) and caller.signed_in
                             and caller.grants.allows(project.project_id, "contributor")),
            "links": links_state,
            **listing,
        })
    return {"schema": RESEARCH_LIST_SCHEMA, "read_only": True, "projects": rows,
            "projects_truncated": truncated, "projects_limit": MAX_INVESTIGATION_LIST_PROJECTS}


def _research_investigation_payload(state_: ConsoleState, params: Mapping[str, str],
                                    caller: _Caller) -> dict[str, Any]:
    """One investigation's header: its summary and goal links, without listing the project."""
    _only(params, {"project_id", "investigation"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    investigation = _text_param(params, "investigation", default=None,
                                pattern=_INVESTIGATION_RE, label="investigation")
    if project_id is None or investigation is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_request",
                           "project_id and investigation are required")
    _require_role(caller, project_id, "viewer")
    project = _research_project(state_, project_id)
    try:
        summary = core_research_index.summarise(_research_location(state_, project), investigation)
    except core_research_index.InvestigationError as exc:
        raise _research_request_error(exc) from None
    _links_state, links = _project_goal_links(project)
    item = {key: value for key, value in summary.items() if key not in ("conditions", "conditions_truncated")}
    item.update(project_id=project_id, linked_goals=links.get(investigation, []))
    return {"schema": RESEARCH_ITEM_SCHEMA, "read_only": True, "project_id": project_id,
            "project_name": project.name, "role": caller.grants.role(project_id), "investigation": item}


def _research_view_payload(state_: ConsoleState, params: Mapping[str, str],
                           caller: _Caller) -> dict[str, Any]:
    _only(params, {"project_id", "investigation", "view"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    investigation = _text_param(params, "investigation", default=None,
                                pattern=_INVESTIGATION_RE, label="investigation")
    view = _text_param(params, "view", default="library")
    if project_id is None or investigation is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_request",
                           "project_id and investigation are required")
    if view not in core_research_ui.VIEWS:
        raise RequestError(HTTPStatus.BAD_REQUEST, "unknown_research_view",
                           "view must be one of " + ", ".join(core_research_ui.VIEWS))
    _require_role(caller, project_id, "viewer")
    project = _research_project(state_, project_id)
    location = _research_location(state_, project)
    try:
        loaded = core_research_index.load(location, investigation)
        model = core_research_ui.build_research_view(
            loaded.state, view, root=project.root, source=loaded.relative,
            investigation_id=investigation, cache_dir=location.cache)
    except core_research_index.InvestigationError as exc:
        raise _research_request_error(exc) from None
    except core_research_ui.ResearchUIError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_view", str(exc)) from None
    except (AttributeError, IndexError, KeyError, TypeError) as exc:
        raise RequestError(HTTPStatus.CONFLICT, "invalid_graph",
                           f"the investigation cannot be projected ({exc.__class__.__name__})") from None
    model["project_id"] = project_id
    model["project_name"] = project.name
    model["read_only"] = True
    return model


def _research_node_payload(state_: ConsoleState, params: Mapping[str, str],
                           caller: _Caller) -> dict[str, Any]:
    _only(params, {"project_id", "investigation", "node"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    investigation = _text_param(params, "investigation", default=None,
                                pattern=_INVESTIGATION_RE, label="investigation")
    node = _text_param(params, "node", default=None, pattern=_REF_RE, label="node")
    if project_id is None or investigation is None or node is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_request",
                           "project_id, investigation and node are required")
    _require_role(caller, project_id, "viewer")
    project = _research_project(state_, project_id)
    try:
        loaded = core_research_index.load(_research_location(state_, project), investigation)
        model = core_research_ui.build_node_detail(
            loaded.state, node, source=loaded.relative, investigation_id=investigation)
    except core_research_index.InvestigationError as exc:
        raise _research_request_error(exc) from None
    except core_research_ui.ResearchNodeNotFound as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "research_node_not_found", str(exc)) from None
    except core_research_ui.ResearchUIError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_view", str(exc)) from None
    except (AttributeError, IndexError, KeyError, TypeError) as exc:
        raise RequestError(HTTPStatus.CONFLICT, "invalid_graph",
                           f"the investigation cannot be read ({exc.__class__.__name__})") from None
    model["project_id"] = project_id
    model["read_only"] = True
    return model


def _research_audit_ids(payload: Any) -> dict[str, str]:
    """The intent and investigation a link request names, for its audit line.

    Taken from the raw request before any role check, so a refused attempt is
    still attributable. Only strings are kept.
    """
    if not isinstance(payload, dict):
        return {}
    return {key: payload[key] for key in ("intent_id", "investigation_id")
            if isinstance(payload.get(key), str)}


def _instruction_panel(store: OutcomeStore, state: Any, intent_id: str, can_write: bool) -> dict[str, Any]:
    """A goal's instruction map for the goal page: the map shown, its status, digests and checks.

    The shown map is the pending proposal when there is one, else the confirmed map, else a map
    carried forward from an earlier revision (status ``carried``, not recorded yet). ``effective_digest``
    is the map that runs and gate decisions bind to. A proposal or a carry is not in effect until it is
    confirmed. Reading this panel writes nothing. ``findings`` are the dispatch checks of the shown map.
    """
    current = core_instruction.status_for_state(state, intent_id)
    shown = current.pending or current.confirmed
    carried = current.carry if shown is None else None
    panel: dict[str, Any] = {
        "revision_hash": current.revision_hash, "effective_digest": current.effective_digest,
        "effective": current.confirmed.public() if current.confirmed else None,
        "pending": current.pending.public() if current.pending else None,
        "carry": current.carry.public() if current.carry else None,
        "shown": None, "can_confirm": False}
    if shown is None and carried is None:
        return panel
    if shown is not None:
        status = "proposal" if shown is current.pending else "confirmed"
        digest, by, at = shown.digest, shown.actor, shown.at
    else:
        status, digest, by, at = "carried", carried.digest, None, None
    try:
        doc = core_instruction.read_map(store, digest)
        prose = core_instruction_map.render_prose(doc)
        error = None
        incomplete = core_instruction_map.incomplete_acceptance(doc)
        findings = core_instruction_map.dispatch_check(doc, scope_root=str(store.root))
    except (core_instruction.InstructionError, core_instruction_map.InstructionMapError) as exc:
        prose, error, incomplete, findings = None, getattr(exc, "code", "instruction_content_invalid"), [], []
    blocked = bool(core_instruction_map.blocking(findings))
    panel["shown"] = {"digest": digest, "status": status, "by": by, "at": at, "prose": prose,
                      "error": error, "incomplete_acceptance": incomplete, "findings": findings}
    panel["can_confirm"] = bool(can_write and status in ("proposal", "carried") and error is None
                                and not blocked and not incomplete)
    return panel


def _gate_instruction(status: Any) -> dict[str, Any]:
    """What a gate decision says about the goal's map: the digest it binds to, or that it binds to none."""
    if status.confirmed is not None:
        return {"state": "confirmed", "digest": status.effective_digest, "carried_digest": None}
    if status.carry is not None:
        return {"state": "carried", "digest": None, "carried_digest": status.carry.digest}
    return {"state": "none", "digest": None, "carried_digest": None}


_INSTRUCTION_ROUTES = frozenset({"/api/instruction/confirm"})
_INSTRUCTION_CONFIRM_KEYS = frozenset({"project_id", "intent_id", "digest", "expected_revision_hash",
                                       "idempotency_key"})


def _instruction_confirm_write(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    """Confirm the pending instruction map of a goal, as the signed-in principal, fenced to its revision."""
    name = "/api/instruction/confirm"
    if not isinstance(payload, dict) or set(payload) != _INSTRUCTION_CONFIRM_KEYS:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_instruction_confirm",
                           f"{name} requires project_id, intent_id, digest, expected_revision_hash "
                           "and idempotency_key")
    project_id, intent_id = payload["project_id"], payload["intent_id"]
    digest, revision, key = payload["digest"], payload["expected_revision_hash"], payload["idempotency_key"]
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_instruction_confirm", "project_id is invalid")
    if not isinstance(intent_id, str) or not _INTENT_ID_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_instruction_confirm", "intent_id is invalid")
    if not isinstance(digest, str) or not _HASH_RE.fullmatch(digest):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_instruction_confirm", "digest is invalid")
    if not isinstance(revision, str) or not _HASH_RE.fullmatch(revision):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_instruction_confirm",
                           "expected_revision_hash is invalid")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_instruction_confirm", "idempotency_key is invalid")
    _require_role(caller, project_id, "contributor")
    project = _research_project(state_, project_id)
    try:
        store = OutcomeStore(project.root, state_dir=project.state_dir, actor=_ACTOR.get())
        links = store.read_snapshot().project_links_for(intent_id)
        if links and not any(link.payload.get("project_id") == project_id for link in links):
            raise RequestError(HTTPStatus.NOT_FOUND, "goal_not_found",
                               "this goal is not visible in this project")
        return core_instruction.confirm(store, intent_id, digest=digest, expected_revision_hash=revision,
                                        idempotency_key=key, actor=_ACTOR.get(),
                                        scope_root=str(project.root))
    except core_instruction.InstructionError as exc:
        raise RequestError(HTTPStatus(exc.status), exc.code, str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "goal_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
            raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_read_only",
                               "this project's journal is read-only; the confirmation was not recorded") from None
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                           "this project's journal could not be written") from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "instruction_failed", str(exc)) from None


def _instruction_audit_facts(extra: dict[str, Any] | None, result: Any, status: int) -> dict[str, Any]:
    """The goal and map digest a confirmation names, and whether it changed the journal."""
    facts: dict[str, Any] = {}
    if extra and isinstance(extra.get("intent_id"), str):
        facts["intent_id"] = extra["intent_id"]
    if isinstance(result, dict) and isinstance(result.get("digest"), str):
        facts["instruction_digest"] = result["digest"]
    if isinstance(result, dict) and isinstance(result.get("changed"), bool):
        facts["outcome"] = "recorded" if result["changed"] else "duplicate"
    elif status >= 400:
        facts["outcome"] = "refused"
    return facts


def _research_link_write(state_: ConsoleState, payload: Any, caller: _Caller,
                         *, unlink: bool) -> dict[str, Any]:
    """Link or unlink an investigation on a goal, as the signed-in principal."""
    name = "/api/research/unlink" if unlink else "/api/research/link"
    required = {"project_id", "intent_id", "investigation_id", "expected_revision_hash",
                "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_link",
                           f"{name} requires project_id, intent_id, investigation_id, "
                           "expected_revision_hash and idempotency_key")
    project_id = payload["project_id"]
    intent_id = payload["intent_id"]
    investigation = payload["investigation_id"]
    revision = payload["expected_revision_hash"]
    key = payload["idempotency_key"]
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_link", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_link", "intent_id is invalid")
    if not isinstance(investigation, str) or not _INVESTIGATION_RE.fullmatch(investigation):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_link",
                           "investigation_id is invalid")
    if not isinstance(revision, str) or not _HASH_RE.fullmatch(revision):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_link",
                           "expected_revision_hash is invalid")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_research_link",
                           "idempotency_key is invalid")
    _require_role(caller, project_id, "contributor")
    project = _research_project(state_, project_id)
    try:
        store = OutcomeStore(project.root, state_dir=project.state_dir, actor=_ACTOR.get())
        return core_research_links.set_link(
            store, _research_location(state_, project), project_id=project_id,
            intent_id=intent_id, investigation_id=investigation,
            expected_revision_hash=revision, idempotency_key=key, unlink=unlink,
            actor=_ACTOR.get())
    except core_research_links.ResearchLinkError as exc:
        raise RequestError(HTTPStatus(exc.status), exc.code, str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except OSError as exc:
        # A journal folder the console cannot write: the link is not recorded.
        if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
            raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_read_only",
                               "this project's journal is read-only; the link was not recorded") from None
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                           "this project's journal could not be written") from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "research_link_failed", str(exc)) from None


def _project_intent_revision_detail(
        projects: tuple[ProjectRegistration, ...],
        params: Mapping[str, str]) -> dict[str, Any]:
    _only(params, {"project_id", "intent_id"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    intent_id = _text_param(params, "intent_id", default=None,
                            pattern=_REF_RE, label="intent_id")
    if project_id is None or intent_id is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_detail",
                           "project_id and intent_id are required")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        state = store.materialize()
        intent = state.intent(intent_id)
        active_project_link = any(
            link.intent_id == intent_id
            and link.payload.get("project_id") == project_id
            for link in state.project_links.values())
        if not active_project_link:
            raise OutcomeTransitionError(
                "intent is not actively linked to this project")
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "intent_detail_not_found",
                           str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                           str(exc)) from None
    except OutcomeTransitionError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "intent_detail_refused",
                           str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE,
                           "intent_detail_failed", str(exc)) from None
    except OSError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE,
                           "intent_detail_storage_failed", str(exc)) from None
    revision = intent.current_revision
    intent_mappings = [item.payload for item in state.backend_mappings_for(intent_id)]
    mappings = [mapping for mapping in intent_mappings if mapping["project_id"] == project_id]
    after_post: dict[str, list[dict[str, Any]]] = {}
    destinations: dict[str, list[str]] = {}
    # An unlinked project's mapping can still make a legacy receipt ambiguous.
    for record in state.backend_mappings.values():
        if record.intent_id != intent_id:
            continue
        mapping = record.payload
        url = mapping["capabilities"].get("url")
        if isinstance(url, str):
            destinations.setdefault(url.rstrip("/"), []).append(mapping["mapping_id"])
    local_mappings = {mapping["mapping_id"]: mapping for mapping in mappings}
    for evidence in sorted(state.evidence.values(), key=lambda row: row.seq):
        if evidence.intent_id != intent_id:
            continue
        payload = evidence.payload
        refs = payload.get("refs", [])
        if len(refs) < 2 or not refs[0].startswith("draft:"):
            continue
        if payload.get("source") not in {"manual-tracker-post", "tracker-comment-check"}:
            continue
        permalink = refs[-1]
        item_url = permalink.split("#", 1)[0].split("?", 1)[0].rstrip("/")
        candidates = destinations.get(item_url, [])
        explicit = [ref.removeprefix("mapping:") for ref in refs if ref.startswith("mapping:")]
        if len(explicit) == 1 and explicit[0] in candidates:
            mapping_id = explicit[0]
        elif not explicit and len(candidates) == 1:
            mapping_id = candidates[0]
        else:
            continue
        mapping = local_mappings.get(mapping_id)
        if mapping is None:
            continue
        try:
            comment = comment_id(mapping["backend_id"], mapping["capabilities"]["url"], permalink)
        except ValueError:  # TrackerError and malformed URL parsing errors.
            comment = None
        after_post.setdefault(mapping_id, []).append({
            "record_id": evidence.record_id, "draft": refs[0].removeprefix("draft:"),
            "source": payload["source"], "result": payload.get("coverage"),
            "permalink": permalink, "comment_id": comment, "timestamp": evidence.timestamp,
        })
    return {
        "schema": "ozagia.console.project_intent_revision_detail.v1",
        "read_only": True,
        "project_id": project_id,
        "intent_id": intent_id,
        "revision": revision.revision,
        "revision_hash": revision.revision_hash,
        "requested_outcome": revision.requested_outcome,
        "criteria": list(revision.criteria),
        "tracker_references": [
            {"tracker": mapping["backend_id"], "item": mapping["backend_ref"],
             "revision": mapping["backend_revision"], "status": mapping["sync_status"],
             "title": mapping["capabilities"].get("title"),
             "item_state": mapping["capabilities"].get("state"),
             "url": mapping["capabilities"].get("url"),
             "post_history": after_post.get(mapping["mapping_id"], [])[-10:],
             "post_history_count": len(after_post.get(mapping["mapping_id"], []))}
            for mapping in mappings
        ],
        "state": intent.state,
        "cursor": state.cursor,
    }


def _project_intent_event_history(
        projects: tuple[ProjectRegistration, ...],
        params: Mapping[str, str], *, resume: bool = False) -> dict[str, Any]:
    """Load a bounded history or resume summary from a registered journal."""
    _only(params, {"project_id", "intent_id", "limit", "after" if resume else "before_seq"})
    project_id = _text_param(params, "project_id", default=None,
                             pattern=_PROJECT_ID_RE, label="project_id")
    intent_id = _text_param(params, "intent_id", default=None,
                            pattern=_REF_RE, label="intent_id")
    limit = _int_param(params, "limit", default=50, minimum=1,
                       maximum=MAX_PROJECT_EVENT_HISTORY)
    before_seq = _int_param(params, "before_seq", default=0, minimum=1,
                            maximum=2**53 - 1)
    if project_id is None or intent_id is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_history",
                           "project_id and intent_id are required")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        state = store.materialize()
        intent = state.intent(intent_id)
        links = state.project_links_for(intent_id)
        if links and not any(link.payload.get("project_id") == project_id for link in links):
            raise RequestError(HTTPStatus.NOT_FOUND, "intent_history_not_found",
                               "intent is not visible in this project")
        if resume:
            after = _int_param(params, "after", default=0, minimum=0, maximum=2**53 - 1)
            if after > state.cursor:
                raise RequestError(HTTPStatus.CONFLICT, "journal_cursor_ahead",
                                   "The checkpoint is ahead of this journal. Refresh the project before resuming.")
            return {"read_only": True, "project_id": project_id,
                    **return_to_work_summary(store, intent_id, after_seq=after, limit=limit)}
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "intent_history_not_found",
                           str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                           str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE,
                           "intent_history_failed", str(exc)) from None
    intent_events = [record for record in state.records if record.intent_id == intent_id]
    end = (bisect_left(intent_events, before_seq, key=lambda record: record.seq)
           if before_seq else len(intent_events))
    start = max(0, end - limit)
    events = [{key: record[key] for key in (
        "seq", "record_id", "event", "intent_id", "actor", "timestamp", "payload")}
        for record in (item.to_dict() for item in intent_events[start:end])]
    return {
        "schema": "ozagia.console.project_intent_event_history.v1",
        "read_only": True,
        "project_id": project_id,
        "intent_id": intent_id,
        "requested_outcome": intent.current_revision.requested_outcome,
        "state": intent.state,
        "cursor": state.cursor,
        "event_count": len(intent_events),
        "returned": len(events),
        "truncated": start > 0,
        "next_before_seq": events[0]["seq"] if start else None,
        "events": events,
    }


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
                         actor=_ACTOR.get())
    try:
        result = store.link_project(
            intent_id, project_id, primary=True, provenance="local-console",
            actor=_ACTOR.get(), idempotency_key=idempotency_key)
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
                         actor=_ACTOR.get())
    try:
        submitted = store.submit_intent(
            requested.strip(), criteria=[item.strip() for item in criteria],
            project_ref=project_id, intent_id=intent_id,
            actor=_ACTOR.get(), idempotency_key=submit_key)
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
            actor=_ACTOR.get(), idempotency_key=link_key)
    except OutcomeError as exc:
        raise RequestError(
            HTTPStatus.SERVICE_UNAVAILABLE, "project_intent_link_pending",
            f"intent {intent_id} was submitted at {submitted['record_id']}, but its project link is pending: {exc}; retry the same request or link it from the standalone intents list") from None
    return {"schema": "ozagia.console.project_intent_result.v1",
            "project_id": project_id, "read_only": False,
            "intent_id": intent_id, "submit_record_id": submitted["record_id"],
            "link_record_id": linked["record_id"],
            "duplicate": submitted["duplicate"] and linked["duplicate"]}


def _revise_project_intent(projects: tuple[ProjectRegistration, ...],
                           payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "expected_revision",
                "requested_outcome", "criteria", "reason",
                "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "intent revision request requires the documented fields")
    project_id, intent_id = payload.get("project_id"), payload.get("intent_id")
    expected_revision = payload.get("expected_revision")
    requested, criteria = payload.get("requested_outcome"), payload.get("criteria")
    reason, key = payload.get("reason"), payload.get("idempotency_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "intent_id is invalid")
    if (isinstance(expected_revision, bool) or not isinstance(expected_revision, int)
            or expected_revision < 1):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "expected_revision must be a positive integer")
    if not isinstance(requested, str) or not requested.strip() or len(requested) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "requested_outcome must contain 1-4000 characters")
    if (not isinstance(criteria, list) or len(criteria) > 32
            or any(not isinstance(item, str) or not item.strip() or len(item) > 300
                   for item in criteria)
            or len(set(criteria)) != len(criteria)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "criteria must be unique, with at most 32 non-empty strings of 300 characters each")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 300:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "reason must contain 1-300 characters")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_intent_revision",
                           "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        state = store.materialize()
        state.intent(intent_id)
        active_project_link = any(
            link.intent_id == intent_id
            and link.payload.get("project_id") == project_id
            for link in state.project_links.values())
        if not active_project_link:
            raise OutcomeTransitionError(
                "intent is not actively linked to this project")
        result = store.revise_intent(
            intent_id, requested.strip(), criteria=[item.strip() for item in criteria],
            reason=reason.strip(), expected_revision=expected_revision,
            actor=_ACTOR.get(), idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_intent_revision",
                           str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "intent_revision_conflict",
                           str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "intent_revision_target_not_found",
                           str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                           str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "intent_revision_refused",
                           str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE,
                           "intent_revision_failed", str(exc)) from None
    except OSError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE,
                           "intent_revision_storage_failed", str(exc)) from None
    _carry_forward_after_revision(store, intent_id)
    return {"schema": "ozagia.console.project_intent_revision_result.v1",
            "project_id": project_id, "read_only": False, **result}


def _carry_forward_after_revision(store: OutcomeStore, intent_id: str) -> None:
    """Journal the carried-forward instruction map for a goal revised here, when an earlier revision had one.

    The revision is already recorded and is not undone by a failure here. The goal page still offers
    the carry, and a confirmation records it, so a failure is logged and not raised.
    """
    try:
        core_instruction.record_carry_forward(store, intent_id, actor=_ACTOR.get())
    except (core_instruction.InstructionError, OutcomeError, OSError):
        LOGGER.warning("the carried-forward instruction map for goal %s was not recorded", intent_id,
                       exc_info=True)


# --------------------------------------------------------------------------- #
# Gate assurance (R4b-1): levels, bindings, previews and policy changes
# --------------------------------------------------------------------------- #
# A signed-in console records at automatic, confirm and reauthenticate. The
# other levels are refused with the reason below. Automatic gates are decided
# by the policy evaluator (ozagia.core.auto_gates); a person may still decide
# them at Confirm, which is stronger, so the write path treats automatic like
# confirm. Evidence has no automatic form, so people record it at Confirm.
# A local token console is not bound by the policy: its decisions and evidence
# keep the typed terminal phrase. Physical is signed-in only when a security key
# is registered and the WebAuthn library is present; see _physical_refusal.
_SIGNED_IN_LEVELS = frozenset({"automatic", "confirm", "reauthenticate"})
_LEVEL_REFUSALS = {
    "terminal": ("terminal_confirmation_unavailable",
                 "this gate needs the owner's typed confirmation at the console's terminal, "
                 "which a signed-in console cannot ask for"),
}
_CREDENTIAL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,1366}$")
_ASSURANCE_FIELDS = frozenset({"assurance_policy_version", "binding_digest"})
_DECISION_FIELDS = frozenset({"project_id", "intent_id", "gate_id", "revision_hash",
                              "decision", "detail", "idempotency_key"})
_EVIDENCE_FIELDS = frozenset({"project_id", "intent_id", "revision_hash", "evidence_id",
                              "source", "method", "freshness", "refs", "artifact_digest",
                              "coverage", "detail"})
_POLICY_FIELDS = frozenset({"project_id", "policy", "expected_policy_version"})
# Previews describe what would happen; they change nothing, so they are not audited.
_UNAUDITED_ROUTES = frozenset({"/api/evidence/assurance", "/api/gate/policy/preview",
                               "/api/assurance/physical/begin", "/api/webauthn/register/begin",
                               "/api/runs/preview"})
_AUDIT_EXTRA: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "ozagia_audit_extra", default=None)
# Run facts for the audit line. The request text is never among them: only its length and hash.
_RUN_AUDIT_FIELDS = ("project_id", "session", "request_id", "decision", "outcome", "approval", "level",
                     "policy_version", "binding_digest", "request_length", "request_sha256", "attributed")


def _note_assurance(**facts: Any) -> None:
    """Attach assurance facts to this request's audit line."""
    extra = _AUDIT_EXTRA.get()
    if extra is not None:
        extra.update(facts)


def _note_run(**facts: Any) -> None:
    """Attach the Run lens facts of this request to its audit line."""
    extra = _AUDIT_EXTRA.get()
    if extra is not None:
        extra["run"] = dict(facts)


def _run_actor(caller: "_Caller") -> core_runs.Actor:
    if caller.mode == "token":
        return core_runs.local_actor(caller.grants)
    if caller.mode == "oidc" and caller.session is not None:
        session = caller.session
        return core_runs.Actor(session.issuer, session.subject,
                               (session.name or session.subject)[:120], caller.grants)
    raise RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized", "sign in to use the run lens")


def _run_call(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return function(*args, **kwargs)
    except core_runs.RunError as exc:
        raise RequestError(exc.status, exc.code, exc.message, headers=exc.headers) from None


def _bridge_or_404(state_: ConsoleState) -> core_runs.RunBridge:
    if state_.agent_bridge is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "agent_service_not_connected", core_runs.NOT_CONNECTED)
    return state_.agent_bridge


def _runs_payload(state_: ConsoleState, caller: "_Caller", params: Mapping[str, str]) -> dict[str, Any]:
    _only(params, set())
    if state_.agent_bridge is None:
        return {"schema": core_runs.SCHEMA_STATUS, "available": False, "reason": "not_configured",
                "message": core_runs.NOT_CONNECTED, "role": None, "runs": [], "runs_truncated": False}
    return _run_call(state_.agent_bridge.overview, _run_actor(caller), state_.projects)


def _run_view_payload(state_: ConsoleState, caller: "_Caller", params: Mapping[str, str]) -> dict[str, Any]:
    _only(params, {"id"})
    bridge = _bridge_or_404(state_)
    session = params.get("id")
    if session is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_run_session", "the run ID is required")
    return _run_call(bridge.view, _run_actor(caller), state_.projects, session)


def _runs_payload_requests(state_: ConsoleState, caller: "_Caller") -> dict[str, Any]:
    if state_.agent_bridge is None:
        return {"schema": core_runs.SCHEMA_REQUESTS, "project": None, "can_approve": False,
                "requests": [], "truncated": False}
    return _run_call(state_.agent_bridge.requests, _run_actor(caller), state_.projects)


def _verify_run_assurance(state_: ConsoleState, caller: "_Caller", level: str, digest: str,
                          payload: Any) -> None:
    """Meet the run policy's level for one run binding, or refuse. Token mode never gets here.

    Confirm is the echo of the binding digest the preview returned. Re-authenticate
    spends a single-use grant for that digest. Physical checks a security key's
    assertion over it.
    """
    _note_assurance(assurance_level=level, binding_digest=digest)
    _level_allowed(level, state_, caller)
    claimed = payload.get("binding_digest") if isinstance(payload, dict) else None
    if claimed is None:
        raise RequestError(HTTPStatus.FORBIDDEN, "assurance_required",
                           f"review the run first: it needs the {LEVEL_NAMES.get(level, level)} level")
    if claimed != digest:
        raise RequestError(HTTPStatus.CONFLICT, "stale_assurance",
                           "the run differs from the one you reviewed; review it again")
    assertion = _check_assertion_field(level, payload)
    if level == "reauthenticate":
        _require_reauth(state_, caller, level, digest)
    elif level == "physical":
        _require_physical(state_, caller, digest, assertion)


LEVEL_NAMES = {"confirm": "Confirm", "reauthenticate": "Re-authenticate", "physical": "Physical"}


def _run_write(state_: ConsoleState, caller: "_Caller", path: str, payload: Any) -> dict[str, Any]:
    bridge = _bridge_or_404(state_)
    actor = _run_actor(caller)
    facts: dict[str, Any] = {}
    try:
        if path == "/api/runs/submit":
            assured = None
            if actor.governed:
                # The policy decides whether the starter's assurance is needed, and at what level.
                plan = _run_call(bridge.plan_start, actor, state_.projects, payload)
                if not plan.requested:
                    _verify_run_assurance(state_, caller, plan.level, plan.digest, payload)
                    assured = plan.digest
            return _run_call(bridge.submit, actor, state_.projects, payload, facts, assured_digest=assured)
        if path == "/api/runs/requests/decide":
            _record, _decision, level, digest = _run_call(bridge.decision_plan, actor, state_.projects, payload)
            if actor.governed:
                _verify_run_assurance(state_, caller, level, digest, payload)
            # The digest the browser sent is checked against the decision as it is now, in token mode too.
            # The local operator is the single user, so no assurance is asked; the digest still is.
            claimed = payload.get("binding_digest") if isinstance(payload, dict) else None
            return _run_call(bridge.decide, actor, state_.projects, payload, facts, assured_digest=claimed)
        if path == "/api/runs/requests/cancel":
            return _run_call(bridge.cancel_request, actor, state_.projects, payload, facts)
        return _run_call(bridge.cancel, actor, state_.projects, payload, facts)
    finally:
        _note_run(**facts)


def _run_preview_payload(state_: ConsoleState, caller: "_Caller", payload: Any) -> dict[str, Any]:
    """What a run start needs: its level, its binding digest and whether it may be sent now."""
    bridge = _bridge_or_404(state_)
    actor = _run_actor(caller)
    result = _run_call(bridge.preview, actor, state_.projects, payload)
    result["reauth_ready"] = False
    if result["available"] and actor.governed and result["requires"] == "starter":
        refusal = _level_refusal(result["level"], state_, caller)
        if refusal is not None:
            result.update(available=False, reason=refusal[0], message=refusal[1])
        elif result["level"] == "reauthenticate" and state_.oidc is not None:
            result["reauth_ready"] = state_.oidc.has_reauth(caller.session.session_id, result["binding_digest"])
    return result


def _run_request_occurrences(state_: ConsoleState, caller: "_Caller") -> tuple[list[Any], dict[tuple[str, str], str]]:
    """Run items for the inbox: pending requests this caller may decide, and the caller's own run outcomes."""
    if state_.agent_bridge is None or not caller.signed_in:
        return [], {}
    actor = _run_actor(caller)
    items = state_.agent_bridge.attention_items(actor, state_.projects)
    occurrences = [core_attention.Occurrence(
        occurrence_id=f"run_request:{item['id']}", kind="run_request", rank=core_attention.RANK_DECISION,
        project_id=item["project_id"], intent_id=item["id"],
        label=f"Run request from {item['requester'] or 'a contributor'} is waiting for your decision",
        since=item["created_at"]) for item in items]
    titles = {(item["project_id"], item["id"]): "Run request" for item in items}
    run_items, run_titles = state_.agent_bridge.run_attention(actor, state_.projects)
    for item in run_items:
        occurrences.append(core_attention.Occurrence(
            occurrence_id=item["occurrence_id"], kind=item["kind"],
            rank=core_attention.RANK_ACTION if item["rank"] == "action" else core_attention.RANK_AWARE,
            project_id=item["project_id"], intent_id=item["intent_id"], label=item["label"],
            since=item["since"]))
    titles.update(run_titles)
    return occurrences, titles


def _gate_policy_for(state_: ConsoleState, project_id: str) -> gate_policy.Effective:
    try:
        return gate_policy.effective(state_.root, project_id)
    except (gate_policy.GatePolicyIntegrityError, OSError) as exc:
        LOGGER.error("the gate policy cannot be verified: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "gate_policy_unavailable",
                           "the gate policy cannot be verified, so decisions and evidence are paused; "
                           "the owner can run 'ozagia access policy repair'") from None


def _gate_level(policy: gate_policy.Effective, store: OutcomeStore, gate_id: str) -> str:
    """The level for ``gate_id``, counting overrides on other gates for the same action."""
    try:
        gates = store.materialize().gates
    except (OutcomeError, OSError):
        # The decision path reads the journal again and refuses; never guess lower.
        return "terminal"
    return policy.level_for_gate_in(gates, gate_id)


def _level_refusal(level: str, state_: "ConsoleState | None" = None,
                    caller: "_Caller | None" = None) -> tuple[str, str] | None:
    """Why a signed-in console cannot record at ``level``, or None. Never downgrades."""
    if level in _SIGNED_IN_LEVELS:
        return None
    if level == "physical":
        if state_ is None or caller is None:
            return ("physical_unavailable", "Physical approval needs a named sign-in.")
        return _physical_refusal(state_, caller)
    return _LEVEL_REFUSALS[level]


def _level_allowed(level: str, state_: "ConsoleState", caller: "_Caller") -> None:
    refusal = _level_refusal(level, state_, caller)
    if refusal is not None:
        raise RequestError(HTTPStatus.FORBIDDEN, refusal[0], refusal[1])


def _now_ms() -> int:
    return int(time.time() * 1000)


def _named_principal(caller: "_Caller") -> Any:
    """The session of a named sign-in. Security keys belong to a principal, not a token."""
    if caller.mode != "oidc" or caller.session is None:
        raise RequestError(HTTPStatus.FORBIDDEN, "assurance_unavailable",
                           "security keys need a named sign-in")
    return caller.session


def _user_handle(session: Any) -> bytes:
    """The WebAuthn user handle for a principal: a digest of (issuer, subject), never the subject itself."""
    return hashlib.sha256(f"{session.issuer}\n{session.subject}".encode()).digest()


def _require_webauthn_available(state_: "ConsoleState") -> None:
    unavailable = core_webauthn.availability(state_.public_origin)
    if unavailable is not None:
        raise RequestError(HTTPStatus.FORBIDDEN, unavailable[0], unavailable[1])


def _physical_refusal(state_: "ConsoleState", caller: "_Caller") -> tuple[str, str] | None:
    """Why Physical cannot be recorded for this principal right now, or None."""
    session = _named_principal(caller) if caller.mode == "oidc" else None
    if session is None or state_.oidc is None:
        return ("physical_unavailable", "Physical approval needs a named sign-in.")
    unavailable = core_webauthn.availability(state_.public_origin)
    if unavailable is not None:
        return unavailable
    try:
        registered = core_webauthn.credentials_for(state_.root, session.issuer, session.subject)
    except core_webauthn.WebAuthnStoreError as exc:
        LOGGER.error("the security key registry cannot be read: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "webauthn_unavailable",
                           "the security key registry cannot be read, so Physical approval is paused") from None
    if not registered:
        return ("no_security_key", "Add a security key on your account page, then approve again.")
    return None


def _require_physical(state_: "ConsoleState", caller: "_Caller", digest: str, assertion: Any) -> None:
    """Verify the security key assertion for ``digest`` and spend the challenge issued for it.

    The challenge is taken in one step, before the write, so a second request
    cannot reuse it. The stored signature counter advances only when the
    assertion verifies.
    """
    if not isinstance(assertion, dict):
        raise RequestError(HTTPStatus.FORBIDDEN, "webauthn_required",
                           "approve with your security key; it signs this gate, its revision and your decision")
    session = _named_principal(caller)
    pending = state_.oidc.take_webauthn(session.session_id)
    if pending is None or pending.purpose != "assert":
        raise RequestError(HTTPStatus.FORBIDDEN, "webauthn_challenge_missing",
                           "the security key challenge has expired or was already used; approve again")
    if pending.digest != digest:
        raise RequestError(HTTPStatus.FORBIDDEN, "webauthn_challenge_mismatch",
                           "the security key challenge was issued for a different request; approve again")
    try:
        rp = core_webauthn.relying_party(state_.public_origin)
        claimed = assertion.get("id")
        record = (core_webauthn.find_credential(state_.root, session.issuer, session.subject, claimed)
                  if isinstance(claimed, str) else None)
        if record is None:
            raise core_webauthn.WebAuthnError("webauthn_credential",
                                              "this security key is not registered for this account")
        sign_count = core_webauthn.verify_assertion(
            assertion, rp=rp, challenge=core_webauthn.physical_challenge(digest, pending.nonce),
            record=record, user_handle=_user_handle(session))
        core_webauthn.record_use(state_.root, session.issuer, session.subject, record["credential_id"],
                                 sign_count=sign_count, now_ms=_now_ms())
    except core_webauthn.WebAuthnStoreError as exc:
        LOGGER.error("the security key registry cannot be used: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "webauthn_unavailable",
                           "the security key registry cannot be used, so Physical approval is paused") from None
    except core_webauthn.WebAuthnError as exc:
        raise RequestError(HTTPStatus.FORBIDDEN, exc.code, exc.message) from None
    _note_assurance(credential_id=record["credential_id"])


def _check_assertion_field(level: str, payload: Mapping[str, Any]) -> Any:
    """The ``webauthn`` field belongs to the Physical level only."""
    if "webauthn" not in payload:
        return None
    if level != "physical":
        raise RequestError(HTTPStatus.BAD_REQUEST, "unexpected_webauthn",
                           "a security key approval is used only at the Physical level")
    return payload["webauthn"]


def _require_reauth(state_: ConsoleState, caller: _Caller, level: str, digest: str) -> None:
    """Spend the re-authentication grant for ``digest`` before the write.

    The grant is taken in one step under the client lock, so two concurrent
    requests cannot both use it. If the write then fails, the grant is gone
    and the person signs in again.
    """
    if level != "reauthenticate":
        return
    if state_.oidc is None or not state_.oidc.consume_reauth(caller.session.session_id, digest):
        raise RequestError(HTTPStatus.FORBIDDEN, "reauthentication_required",
                           "sign in again to make this change; the sign-in lasts five minutes and works once")
    _note_assurance(reauth_grant_used=True)


def _decision_binding(intent: Any, gate: Any, project_id: str, intent_id: str, gate_id: str,
                      decision: str, policy_version: str,
                      instruction_digest: str | None = None) -> dict[str, Any]:
    """What a gate decision is bound to. A change to any field makes the digest stale.

    The automatic evaluator computes the same binding, so the audit line of an
    automatic decision carries the digest a person would have confirmed.
    """
    return gate_policy.decision_binding(intent.revision_hash, gate.payload, project_id, intent_id,
                                        gate_id, decision, policy_version,
                                        instruction_digest=instruction_digest)


def _evidence_binding(claim: Mapping[str, Any], policy_version: str) -> dict[str, Any]:
    return {"project_id": claim["project_id"], "intent_id": claim["intent_id"],
            "revision_hash": claim["revision_hash"],
            "evidence_claim_digest": _evidence_claim_digest(claim),
            "assurance_policy_version": policy_version}


def _evidence_claim_digest(claim: Mapping[str, Any]) -> str:
    from ozagia.core.outcomes.operator_confirmation import evidence_confirmation_digest
    return evidence_confirmation_digest(
        intent_id=claim["intent_id"], evidence_id=claim["evidence_id"], source=claim["source"],
        method=claim["method"], freshness=claim["freshness"], revision_hash=claim["revision_hash"],
        refs=list(claim["refs"]), artifact_digest=claim["artifact_digest"],
        coverage=claim["coverage"], detail=claim["detail"])


def _assurance_fields(payload: Any, *, expected: frozenset[str], code: str) -> tuple[str, str]:
    """Validate the assurance fields a signed-in write must carry."""
    if not isinstance(payload, dict) or not expected <= set(payload):
        raise RequestError(HTTPStatus.BAD_REQUEST, code, "assurance_policy_version and binding_digest are required")
    version, digest = payload["assurance_policy_version"], payload["binding_digest"]
    if not isinstance(version, str) or not _PROJECT_ID_RE.fullmatch(version):
        raise RequestError(HTTPStatus.BAD_REQUEST, code, "assurance_policy_version is invalid")
    if not isinstance(digest, str) or not _HASH_RE.fullmatch(digest):
        raise RequestError(HTTPStatus.BAD_REQUEST, code, "binding_digest is invalid")
    return version, digest


def _assurance_reply(schema: str, caller: _Caller, level: str, policy_version: str,
                     binding: Mapping[str, Any], digest: str, state_: ConsoleState,
                     *, reason_extra: str | None = None) -> dict[str, Any]:
    """The shape the site reads before it asks for a write."""
    if caller.mode == "oidc":
        refusal = _level_refusal(level, state_, caller)
        reason = refusal[0] if refusal else reason_extra
        reauth_ready = (level == "reauthenticate" and state_.oidc is not None
                        and state_.oidc.has_reauth(caller.session.session_id, digest))
    else:
        # A local token console confirms in its terminal, whatever the policy says.
        level, reason, reauth_ready = "terminal", None, False
    return {"schema": schema, "level": level, "available": reason is None, "reason": reason,
            "reauth_ready": reauth_ready, "assurance_policy_version": policy_version,
            "binding": dict(binding), "binding_digest": digest}


def _gate_assurance_payload(state_: ConsoleState, params: Mapping[str, str],
                            caller: _Caller) -> dict[str, Any]:
    """Level, availability and binding for one gate decision, before the person confirms."""
    _only(params, {"project_id", "intent_id", "gate_id", "decision"})
    project_id = _text_param(params, "project_id", default=None, pattern=_PROJECT_ID_RE, label="project_id")
    intent_id = _text_param(params, "intent_id", default=None, pattern=_REF_RE, label="intent_id")
    gate_id = _text_param(params, "gate_id", default=None, pattern=_REF_RE, label="gate_id")
    decision = _text_param(params, "decision", default=None, label="decision")
    if None in (project_id, intent_id, gate_id, decision) or decision not in {"approved", "rejected"}:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_gate_assurance_request",
                           "project_id, intent_id, gate_id and decision (approved or rejected) are required")
    _require_role(caller, project_id, "approver")
    project = next((row for row in state_.projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    policy = _gate_policy_for(state_, project_id)
    store = OutcomeStore(project.root, state_dir=project.state_dir)
    level = _gate_level(policy, store, gate_id)
    from ozagia.core.outcomes.gates import gate_status
    try:
        snapshot = store.materialize()
        intent = snapshot.intent(intent_id)
        gate = snapshot.gates.get(gate_id)
        if gate is None or gate.intent_id != intent_id:
            raise OutcomeNotFoundError(f"gate {gate_id!r} does not exist for this intent")
        linked = any(link.intent_id == intent_id and link.payload.get("project_id") == project_id
                     for link in snapshot.project_links.values())
        if not linked:
            raise OutcomeNotFoundError("this goal is not linked to this project")
        status = gate_status(store, intent_id, gate_id).status
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "project_decision_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "gate_unavailable", str(exc)) from None
    binding = _decision_binding(intent, gate, project_id, intent_id, gate_id, decision, policy.policy_version,
                                instruction_digest=core_instruction.effective_digest(store, intent_id))
    digest = gate_policy.digest(binding)
    reason = None if status in ("pending", decision) else "gate_not_pending"
    reply = _assurance_reply("ozagia.console.gate_assurance.v1", caller, level, policy.policy_version,
                             binding, digest, state_, reason_extra=reason)
    reply.update(gate_status=status, gate_id=gate_id, intent_id=intent_id, project_id=project_id,
                 instruction=_gate_instruction(core_instruction.status_for_state(snapshot, intent_id)))
    return reply


def _evidence_claim(payload: Any, extra: frozenset[str]) -> dict[str, Any]:
    """Validate an evidence claim and return its normalised form."""
    required = _EVIDENCE_FIELDS | extra
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence",
                           "evidence request requires the documented fields")
    project_id, intent_id = payload["project_id"], payload["intent_id"]
    revision, evidence_id = payload["revision_hash"], payload["evidence_id"]
    source, method, freshness = payload["source"], payload["method"], payload["freshness"]
    refs, artifact = payload["refs"], payload["artifact_digest"]
    coverage, detail = payload["coverage"], payload["detail"]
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
    from ozagia.core.outcomes.validation import VALIDATION_SOURCE
    if source.strip() == VALIDATION_SOURCE:
        # Validation evidence comes from the validator, bound to an applied
        # change. Accepting it here would let anyone attach a passing
        # validation to their own goal.
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence",
                           f"{VALIDATION_SOURCE!r} evidence is recorded by the validator, not from the console")
    if method is not None and (not isinstance(method, str) or len(method) > 128):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "method is invalid")
    if (not isinstance(freshness, str)
            or freshness not in {"current", "stale", "unknown", "absent"}):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "freshness is invalid")
    if (not isinstance(refs, list) or not refs or len(refs) > 32
            or any(not isinstance(ref, str) or not _REF_RE.fullmatch(ref) for ref in refs)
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
    return {
        "project_id": project_id, "intent_id": intent_id, "revision_hash": revision,
        "evidence_id": evidence_id, "source": source.strip(),
        "method": method.strip() if method else None, "freshness": freshness,
        "refs": list(refs), "artifact_digest": artifact,
        "coverage": coverage.strip() if coverage else None,
        "detail": detail.strip() if detail else None,
    }


def _evidence_assurance_payload(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    """Level, availability and binding for an evidence claim, before the person confirms."""
    # The preview takes the record's body; its key is not part of the claim.
    claim = _evidence_claim(payload, frozenset({"idempotency_key"}))
    project_id = claim["project_id"]
    if not any(row.project_id == project_id for row in state_.projects):
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    policy = _gate_policy_for(state_, project_id)
    binding = _evidence_binding(claim, policy.policy_version)
    digest = gate_policy.digest(binding)
    reply = _assurance_reply("ozagia.console.evidence_assurance.v1", caller, policy.evidence_level,
                             policy.policy_version, binding, digest, state_)
    reply.update(project_id=project_id, intent_id=claim["intent_id"])
    return reply


def _record_project_decision(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    signed = caller.mode == "oidc"
    required = _DECISION_FIELDS | (_ASSURANCE_FIELDS if signed else frozenset())
    allowed = required | ({"webauthn"} if signed else frozenset())
    if not isinstance(payload, dict) or not required <= set(payload) or set(payload) - allowed:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_decision",
                           "decision request requires the documented fields")
    projects = state_.projects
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
    claimed_version, claimed_digest = (
        _assurance_fields(payload, expected=_ASSURANCE_FIELDS, code="invalid_project_decision")
        if signed else (None, None))
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    from ozagia.core.outcomes.gates import decide_gate, gate_status
    from ozagia.core.outcomes.operator_confirmation import (
        confirm_local_gate_decision,
    )
    policy = None
    level = digest = None
    assertion = None
    if signed:
        policy = _gate_policy_for(state_, project_id)
        level = _gate_level(policy, store, gate_id)
        # A person deciding an automatic gate confirms it; audit what they did.
        _note_assurance(assurance_level="confirm" if level == "automatic" else level,
                        assurance_policy_version=policy.policy_version)
        _level_allowed(level, state_, caller)
        assertion = _check_assertion_field(level, payload)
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
        if signed:
            digest = gate_policy.digest(_decision_binding(
                intent, gate, project_id, intent_id, gate_id, decision, policy.policy_version,
                instruction_digest=core_instruction.effective_digest(store, intent_id)))
            _note_assurance(binding_digest=digest)
            if claimed_version != policy.policy_version or claimed_digest != digest:
                raise RequestError(HTTPStatus.CONFLICT, "stale_assurance",
                                   "the gate, its revision or its assurance policy changed since you reviewed it; "
                                   "review it again")
        status = gate_status(store, intent_id, gate_id)
        if status.status == decision:
            # A retry of a recorded decision: no new authority is exercised.
            operator = _ACTOR.get() if signed else "local-console-operator"
        elif status.status == "pending":
            if signed:
                _require_reauth(state_, caller, level, digest)
                if level == "physical":
                    _require_physical(state_, caller, digest, assertion)
                operator = _ACTOR.get()
            else:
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
    response = {"schema": "ozagia.console.project_decision_result.v1",
                "project_id": project_id, "read_only": False,
                "record_id": result["decision_ref"], **result}
    if signed:
        response.update(assurance_level="confirm" if level == "automatic" else level, assurance_policy_version=policy.policy_version,
                        binding_digest=digest)
    return response


def _record_project_evidence(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    signed = caller.mode == "oidc"
    # The security key assertion is not part of the evidence claim itself.
    body = ({key: value for key, value in payload.items() if key != "webauthn"}
            if signed and isinstance(payload, dict) else payload)
    claim = _evidence_claim(body, frozenset({"idempotency_key"})
                            | (_ASSURANCE_FIELDS if signed else frozenset()))
    key = payload["idempotency_key"]
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_project_evidence", "idempotency_key is invalid")
    claimed_version, claimed_digest = (
        _assurance_fields(payload, expected=_ASSURANCE_FIELDS, code="invalid_project_evidence")
        if signed else (None, None))
    project_id = claim["project_id"]
    project = next((row for row in state_.projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    from ozagia.core.outcomes.operator_confirmation import confirm_local_evidence
    policy = None
    level = digest = None
    assertion = None
    if signed:
        policy = _gate_policy_for(state_, project_id)
        level = policy.evidence_level
        # A person deciding an automatic gate confirms it; audit what they did.
        _note_assurance(assurance_level="confirm" if level == "automatic" else level,
                        assurance_policy_version=policy.policy_version)
        _level_allowed(level, state_, caller)
        assertion = _check_assertion_field(level, payload)
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        state = store.materialize()
        intent = state.intent(claim["intent_id"])
        if intent.revision_hash != claim["revision_hash"]:
            raise OutcomeStaleError("intent revision changed; review current evidence context")
        if not any(
                link.intent_id == claim["intent_id"]
                and link.payload.get("project_id") == project_id
                for link in state.project_links.values()):
            raise OutcomeTransitionError("intent is not actively linked to this project")
        if signed:
            digest = gate_policy.digest(_evidence_binding(claim, policy.policy_version))
            _note_assurance(binding_digest=digest)
            if claimed_version != policy.policy_version or claimed_digest != digest:
                raise RequestError(HTTPStatus.CONFLICT, "stale_assurance",
                                   "the evidence, its revision or its assurance policy changed since you "
                                   "reviewed it; review it again")
            # A retry of a recorded request: the store returns the same record.
            if key not in state.idempotency:
                _require_reauth(state_, caller, level, digest)
                if level == "physical":
                    _require_physical(state_, caller, digest, assertion)
            actor = _ACTOR.get()
        else:
            actor = confirm_local_evidence(
                intent_id=claim["intent_id"], evidence_id=claim["evidence_id"], source=claim["source"],
                method=claim["method"], freshness=claim["freshness"],
                revision_hash=claim["revision_hash"], refs=claim["refs"],
                artifact_digest=claim["artifact_digest"], coverage=claim["coverage"],
                detail=claim["detail"])
        result = store.record_evidence(
            claim["intent_id"], evidence_id=claim["evidence_id"], source=claim["source"],
            method=claim["method"], freshness=claim["freshness"],
            revision_hash=claim["revision_hash"], refs=claim["refs"],
            artifact_digest=claim["artifact_digest"], coverage=claim["coverage"],
            detail=claim["detail"], require_current_revision=True, actor=actor,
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
    response = {"schema": "ozagia.console.project_evidence_result.v1",
                "project_id": project_id, "read_only": False, **result}
    if signed:
        response.update(assurance_level="confirm" if level == "automatic" else level, assurance_policy_version=policy.policy_version,
                        binding_digest=digest)
    return response


def _gate_policy_payload(state_: ConsoleState, params: Mapping[str, str], caller: _Caller) -> dict[str, Any]:
    """The project's gate policy and version, for anyone who can see the project."""
    _only(params, {"project_id"})
    project_id = _text_param(params, "project_id", default=None, pattern=_PROJECT_ID_RE, label="project_id")
    if project_id is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_parameter", "project_id is required")
    _require_role(caller, project_id, "viewer")
    project = next((row for row in state_.projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    current = _gate_policy_for(state_, project_id)
    return {"schema": "ozagia.console.gate_policy.v1", "project_id": project_id,
            "project_name": project.name, "policy_version": current.policy_version,
            "policy": current.policy.to_dict(), "at": current.at, "levels": list(gate_policy.LEVELS),
            "editable": (caller.mode == "oidc" and _server_writes(state_)
                         and caller.grants.allows(project_id, "owner")),
            # Owners see how many people have a role, so the site can offer
            # team runs when a single-user project gains a second person.
            "people": (_project_people(state_.root, project_id)
                       if caller.grants.allows(project_id, "owner") else None)}


def _project_people(root: Path, project_id: str) -> int | None:
    try:
        data = core_access.read_registry(root)
    except core_access.AccessError:
        return None
    return len({(row["issuer"], row["subject"]) for row in data["principals"]
                if project_id in row["projects"]})


def _policy_fields(payload: Any, *, with_binding: bool) -> tuple[str, gate_policy.Policy, str, str | None]:
    allowed = _POLICY_FIELDS | ({"binding_digest", "webauthn"} if with_binding else frozenset())
    if not isinstance(payload, dict) or not _POLICY_FIELDS <= set(payload) or set(payload) - allowed:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_gate_policy_request",
                           "a gate policy request needs project_id, policy and expected_policy_version")
    try:
        project_id = gate_policy.check_project_id(payload["project_id"])
        proposed = gate_policy.normalize_policy(payload["policy"])
    except gate_policy.GatePolicyError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_gate_policy", str(exc)) from None
    expected = payload["expected_policy_version"]
    if not isinstance(expected, str) or not _PROJECT_ID_RE.fullmatch(expected):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_gate_policy_request",
                           "expected_policy_version is invalid")
    claimed = payload.get("binding_digest")
    if claimed is not None and (not isinstance(claimed, str) or not _HASH_RE.fullmatch(claimed)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_gate_policy_request", "binding_digest is invalid")
    return project_id, proposed, expected, claimed


def _policy_refusal(state_: ConsoleState, caller: _Caller, level: str) -> str | None:
    if caller.mode != "oidc":
        return "policy_change_requires_cli"
    refusal = _level_refusal(level, state_, caller)
    return refusal[0] if refusal else None


def _gate_policy_preview(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    """What a policy change needs before it is made: the level, the digest and the reason it may not be made."""
    project_id, proposed, expected, _ = _policy_fields(payload, with_binding=False)
    _require_role(caller, project_id, "owner")
    if not any(row.project_id == project_id for row in state_.projects):
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    current = _gate_policy_for(state_, project_id)
    required = gate_policy.required_level(current.policy, proposed)
    digest = gate_policy.policy_change_digest(project_id, expected, proposed)
    unchanged = current.policy == proposed
    reason = "policy_unchanged" if unchanged else _policy_refusal(state_, caller, required)
    reauth_ready = (required == "reauthenticate" and caller.mode == "oidc" and state_.oidc is not None
                    and state_.oidc.has_reauth(caller.session.session_id, digest))
    return {"schema": "ozagia.console.gate_policy_preview.v1", "project_id": project_id,
            "policy_version": current.policy_version, "expected_policy_version": expected,
            "current_policy": current.policy.to_dict(), "proposed_policy": proposed.to_dict(),
            "required_level": required, "available": reason is None, "reason": reason,
            "reauth_ready": reauth_ready, "binding_digest": digest}


def _gate_policy_change(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    project_id, proposed, expected, claimed = _policy_fields(payload, with_binding=True)
    _require_role(caller, project_id, "owner")
    if caller.mode != "oidc":
        raise RequestError(HTTPStatus.FORBIDDEN, "policy_change_requires_cli",
                           "a local console changes gate policy from a terminal: "
                           "ozagia access policy set --project PROJECT")
    if not any(row.project_id == project_id for row in state_.projects):
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    current = _gate_policy_for(state_, project_id)
    if expected != current.policy_version:
        raise RequestError(HTTPStatus.CONFLICT, "stale_policy_version",
                           f"the policy is now {current.policy_version}; review it again")
    required = gate_policy.required_level(current.policy, proposed)
    digest = gate_policy.policy_change_digest(project_id, expected, proposed)
    _note_assurance(assurance_level=required, binding_digest=digest)
    if claimed is not None and claimed != digest:
        raise RequestError(HTTPStatus.CONFLICT, "stale_assurance",
                           "the policy change differs from the one you reviewed; review it again")
    _level_allowed(required, state_, caller)
    assertion = _check_assertion_field(required, payload)
    _require_reauth(state_, caller, required, digest)
    if required == "physical":
        _require_physical(state_, caller, digest, assertion)
    try:
        result = gate_policy.change(
            state_.root, project_id, proposed.to_dict(), changed_by=_journal_actor(caller),
            assurance=required, expected_policy_version=expected)
    except gate_policy.GatePolicyConflict as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_policy_version", str(exc)) from None
    except gate_policy.AssuranceTooWeak as exc:
        raise RequestError(HTTPStatus.FORBIDDEN, "assurance_unavailable", str(exc)) from None
    except (gate_policy.GatePolicyIntegrityError, OSError) as exc:
        LOGGER.error("the gate policy cannot be verified: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "gate_policy_unavailable",
                           "the gate policy cannot be verified; the owner can run 'ozagia access policy repair'") from None
    except gate_policy.GatePolicyError as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_gate_policy", str(exc)) from None
    _note_assurance(assurance_policy_version=result["policy_version"])
    return {"schema": "ozagia.console.gate_policy_result.v1", "project_id": project_id,
            "read_only": False, "policy_version": result["policy_version"],
            "policy": result["policy"], "required_level": required}


def _physical_begin(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    """Issue the challenge a Physical assertion must sign for one binding digest."""
    if not isinstance(payload, dict) or set(payload) != {"binding_digest"}:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_physical_request", "binding_digest is required")
    digest = payload["binding_digest"]
    if not isinstance(digest, str) or not _HASH_RE.fullmatch(digest):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_physical_request", "binding_digest is invalid")
    session = _named_principal(caller)
    if not caller.grants.roles:
        raise RequestError(HTTPStatus.FORBIDDEN, "forbidden",
                           "you have no role on any project, so there is nothing to approve")
    refusal = _physical_refusal(state_, caller)
    if refusal is not None:
        raise RequestError(HTTPStatus.FORBIDDEN, refusal[0], refusal[1])
    rp = core_webauthn.relying_party(state_.public_origin)
    records = core_webauthn.credentials_for(state_.root, session.issuer, session.subject)
    nonce = core_webauthn.new_challenge()
    state_.oidc.begin_webauthn(session.session_id, "assert", digest, nonce)
    return {"schema": "ozagia.console.physical_options.v1", "binding_digest": digest,
            "publicKey": core_webauthn.assertion_options(
                rp=rp, allow=records, challenge=core_webauthn.physical_challenge(digest, nonce))}


def _register_digest(session: Any) -> str:
    return gate_policy.digest(["webauthn-register", session.issuer, session.subject])


def _remove_digest(session: Any, credential_id: str) -> str:
    return gate_policy.digest(["webauthn-remove", session.issuer, session.subject, credential_id])


def _credentials_payload(state_: ConsoleState, caller: _Caller) -> dict[str, Any]:
    """The principal's security keys, and whether this console can use them."""
    session = _named_principal(caller)
    if state_.oidc is None:
        raise RequestError(HTTPStatus.FORBIDDEN, "assurance_unavailable", "security keys need a named sign-in")
    try:
        records = core_webauthn.credentials_for(state_.root, session.issuer, session.subject)
    except core_webauthn.WebAuthnStoreError as exc:
        LOGGER.error("the security key registry cannot be read: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "webauthn_unavailable",
                           "the security key registry cannot be read") from None
    unavailable = core_webauthn.availability(state_.public_origin)
    return {"schema": "ozagia.console.webauthn_credentials.v1",
            "credentials": [core_webauthn.public_view(record) for record in records],
            "max_credentials": core_webauthn.MAX_CREDENTIALS,
            "physical": {"available": unavailable is None, "reason": unavailable[0] if unavailable else None}}


def _binding_payload(state_: ConsoleState, params: Mapping[str, str], caller: _Caller) -> dict[str, Any]:
    """The digest a re-authentication must cover before adding or removing a key, and whether it is ready."""
    _only(params, {"purpose", "credential_id"})
    session = _named_principal(caller)
    purpose = _text_param(params, "purpose", default=None, label="purpose")
    if purpose == "register":
        digest = _register_digest(session)
    elif purpose == "remove":
        credential_id = _text_param(params, "credential_id", default=None,
                                    pattern=_CREDENTIAL_ID_RE, label="credential_id")
        if credential_id is None:
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_webauthn_request", "credential_id is required")
        digest = _remove_digest(session, credential_id)
    else:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_webauthn_request",
                           "purpose must be register or remove")
    ready = state_.oidc is not None and state_.oidc.has_reauth(session.session_id, digest)
    return {"schema": "ozagia.console.webauthn_binding.v1", "purpose": purpose,
            "binding_digest": digest, "reauth_ready": ready}


def _register_begin(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    """Options for navigator.credentials.create().

    Adding a key needs a fresh sign-in first. Once the account has a key,
    it also needs a signature from one of them over this addition, so an
    identity-provider sign-in alone cannot enrol a software key and then
    approve at Physical. A person who lost every key asks the owner to
    remove them at the terminal (``ozagia access keys remove``).
    """
    if not isinstance(payload, dict) or set(payload) - {"webauthn"}:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_webauthn_request",
                           "only a security key approval may be sent here")
    session = _named_principal(caller)
    _require_webauthn_available(state_)
    try:
        existing = core_webauthn.credentials_for(state_.root, session.issuer, session.subject)
    except core_webauthn.WebAuthnStoreError as exc:
        LOGGER.error("the security key registry cannot be read: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "webauthn_unavailable",
                           "the security key registry cannot be read") from None
    if len(existing) >= core_webauthn.MAX_CREDENTIALS:
        raise RequestError(HTTPStatus.CONFLICT, "too_many_security_keys",
                           f"each account may register at most {core_webauthn.MAX_CREDENTIALS} security keys")
    digest = _register_digest(session)
    if not state_.oidc.has_reauth(session.session_id, digest):
        raise RequestError(HTTPStatus.FORBIDDEN, "reauthentication_required",
                           "sign in again to add a security key; the sign-in lasts five minutes and works once")
    if existing:
        _require_physical(state_, caller, digest, payload.get("webauthn"))
    rp = core_webauthn.relying_party(state_.public_origin)
    challenge = core_webauthn.new_challenge()
    state_.oidc.begin_webauthn(session.session_id, "register", digest, challenge)
    name = session.email or session.subject
    options = core_webauthn.registration_options(
        rp=rp, user_id=_user_handle(session), user_name=name[:200],
        display_name=(session.name or name)[:200],
        exclude=[record["credential_id"] for record in existing], challenge=challenge)
    return {"schema": "ozagia.console.webauthn_register_options.v1", "publicKey": options}


def _register_finish(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    """Store a verified security key. The re-authentication grant is spent here, once."""
    session = _named_principal(caller)
    _require_webauthn_available(state_)
    label = payload.get("label") if isinstance(payload, dict) else None
    label = core_webauthn.DEFAULT_LABEL if label is None else core_webauthn.check_label(label)
    pending = state_.oidc.take_webauthn(session.session_id)
    digest = _register_digest(session)
    if pending is None or pending.purpose != "register":
        raise RequestError(HTTPStatus.FORBIDDEN, "webauthn_challenge_missing",
                           "the registration expired or was already used; start again")
    if pending.digest != digest:
        raise RequestError(HTTPStatus.FORBIDDEN, "webauthn_challenge_mismatch",
                           "the registration was started for a different account; start again")
    rp = core_webauthn.relying_party(state_.public_origin)
    try:
        record = core_webauthn.verify_registration(payload, rp=rp, challenge=pending.nonce)
        if not state_.oidc.consume_reauth(session.session_id, digest):
            raise RequestError(HTTPStatus.FORBIDDEN, "reauthentication_required",
                               "sign in again to add a security key; the sign-in lasts five minutes and works once")
        view = core_webauthn.add_credential(state_.root, session.issuer, session.subject, record,
                                            label=label, now_ms=_now_ms())
    except core_webauthn.WebAuthnStoreError as exc:
        LOGGER.error("the security key registry cannot be written: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "webauthn_unavailable",
                           "the security key registry cannot be written") from None
    except core_webauthn.WebAuthnError as exc:
        status = (HTTPStatus.CONFLICT if exc.code in {"security_key_exists", "too_many_security_keys",
                                                      "security_key_registry_full"}
                  else HTTPStatus.FORBIDDEN)
        raise RequestError(status, exc.code, exc.message) from None
    _note_assurance(credential_id=view["credential_id"])
    return {"schema": "ozagia.console.webauthn_credential.v1", "credential": view}


def _remove_credential(state_: ConsoleState, payload: Any, caller: _Caller) -> dict[str, Any]:
    """Remove one security key. Needs a fresh sign-in for this removal, and it is audited."""
    if (not isinstance(payload, dict) or "credential_id" not in payload
            or set(payload) - {"credential_id", "webauthn"}):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_webauthn_request", "credential_id is required")
    credential_id = payload["credential_id"]
    if not isinstance(credential_id, str) or not _CREDENTIAL_ID_RE.fullmatch(credential_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_webauthn_request", "credential_id is invalid")
    session = _named_principal(caller)
    try:
        if core_webauthn.find_credential(state_.root, session.issuer, session.subject, credential_id) is None:
            raise RequestError(HTTPStatus.NOT_FOUND, "security_key_not_found",
                               "no such security key is registered for this account")
        digest = _remove_digest(session, credential_id)
        if not state_.oidc.has_reauth(session.session_id, digest):
            raise RequestError(HTTPStatus.FORBIDDEN, "reauthentication_required",
                               "sign in again to remove a security key; the sign-in lasts five minutes and works once")
        # Any of the account's keys may approve the removal, including the
        # one being removed. With none left, the owner removes it at the terminal.
        _require_physical(state_, caller, digest, payload.get("webauthn"))
        if not state_.oidc.consume_reauth(session.session_id, digest):
            raise RequestError(HTTPStatus.FORBIDDEN, "reauthentication_required",
                               "sign in again to remove a security key; the sign-in lasts five minutes and works once")
        remaining = core_webauthn.remove_credential(state_.root, session.issuer, session.subject, credential_id)
    except core_webauthn.WebAuthnStoreError as exc:
        LOGGER.error("the security key registry cannot be written: %s", exc)
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "webauthn_unavailable",
                           "the security key registry cannot be written") from None
    except core_webauthn.WebAuthnError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, exc.code, exc.message) from None
    _note_assurance(credential_id=credential_id)
    return {"schema": "ozagia.console.webauthn_removed.v1", "credential_id": credential_id,
            "remaining": remaining}


def _request_project_approval(projects: tuple[ProjectRegistration, ...],
                              payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "gate_id", "revision_hash",
                "target", "action_digest", "expected_base", "policy_version",
                "evidence_refs", "detail", "idempotency_key"}
    allowed = required
    if (not isinstance(payload, dict) or not required <= set(payload)
            or set(payload) - allowed):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request",
                           "approval request must contain the documented fields")
    project_id, intent_id, gate_id = (payload.get("project_id"),
                                      payload.get("intent_id"),
                                      payload.get("gate_id"))
    revision, target = payload.get("revision_hash"), payload.get("target")
    action_digest, policy = (payload.get("action_digest"),
                             payload.get("policy_version"))
    detail, key = payload.get("detail"), payload.get("idempotency_key")
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request", "project_id is invalid")
    for value, label in ((intent_id, "intent_id"), (gate_id, "gate_id"),
                         (target, "target"), (action_digest, "action_digest")):
        if not isinstance(value, str) or not _REF_RE.fullmatch(value):
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request",
                               f"{label} is invalid")
    if not isinstance(revision, str) or not _HASH_RE.fullmatch(revision):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request", "revision_hash is invalid")
    if not isinstance(policy, str) or not policy.strip() or len(policy) > 128:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request", "policy_version is invalid")
    if not isinstance(detail, str) or not detail.strip() or len(detail) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request", "detail is required")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request", "idempotency_key is invalid")
    expected_base = payload.get("expected_base")
    if (not isinstance(expected_base, str)
            or not _REF_RE.fullmatch(expected_base)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request", "expected_base is invalid")
    evidence_refs = payload.get("evidence_refs")
    if (not isinstance(evidence_refs, list) or len(evidence_refs) > 32
            or any(not isinstance(ref, str) or not _REF_RE.fullmatch(ref)
                   for ref in evidence_refs)
            or len(set(evidence_refs)) != len(evidence_refs)
            or not evidence_refs):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_approval_request",
                           "evidence_refs must contain 1-32 unique validation evidence references")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        state = store.materialize()
        intent = state.intent(intent_id)
        if intent.revision_hash != revision:
            raise OutcomeStaleError("intent revision changed; review the current intent")
        if not any(
                link.intent_id == intent_id
                and link.payload.get("project_id") == project_id
                and link_ref in state.project_link_ids
                for link_ref, link in state.project_links.items()):
            raise OutcomeTransitionError("intent is not actively linked to this project")
        from ozagia.core.outcomes.gates import create_gate
        result = create_gate(
            store, intent_id, gate_id, required=True,
            expected_revision_hash=revision,
            target=target, action_digest=action_digest,
            expected_base=expected_base, policy_version=policy.strip(),
            evidence_refs=evidence_refs, detail=detail.strip(),
            actor=_ACTOR.get(), idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_approval_request", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "approval_request_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "approval_request_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "approval_request_refused", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "approval_request_failed", str(exc)) from None
    return {"schema": "ozagia.console.approval_request_result.v1",
            "project_id": project_id, "read_only": False,
            "record_id": result["gate_ref"], **result}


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
    if not isinstance(payload, dict) or not allowed <= set(payload) <= allowed | {"description"}:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "work request must contain exactly the documented fields")
    project_id = payload.get("project_id")
    intent_id = payload.get("intent_id")
    project_link_id = payload.get("project_link_id")
    title = payload.get("title")
    kind = payload.get("kind")
    description = payload.get("description", "")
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
    if not isinstance(description, str) or len(description) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_request",
                           "description must contain at most 4000 characters")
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
                         actor=_ACTOR.get())
    try:
        result = store.add_work(
            intent_id, title.strip(), kind=kind.strip(),
            revision_hash=revision_hash, project_ref=project_id,
            project_link_id=project_link_id, depends_on=dependencies,
            details={"description": description.strip()} if description.strip() else None,
            actor=_ACTOR.get(), idempotency_key=idempotency_key)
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
                         actor=_ACTOR.get())
    try:
        _require_project_work_scope(store, project_id, intent_id, work_id)
        result = store.transition_work(
            intent_id, work_id, "cancelled", reason=reason.strip(),
            expected_state="queued", expected_revision_hash=revision_hash,
            actor=_ACTOR.get(), idempotency_key=key)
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


def _interrupt_project_work(projects: tuple[ProjectRegistration, ...],
                            payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "work_id", "revision_hash",
                "reason", "idempotency_key"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption",
                           "work interruption requires the documented fields")
    project_id, intent_id, work_id = (payload.get("project_id"),
                                      payload.get("intent_id"),
                                      payload.get("work_id"))
    revision_hash, reason, key = (payload.get("revision_hash"),
                                  payload.get("reason"),
                                  payload.get("idempotency_key"))
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption", "intent_id is invalid")
    if not isinstance(work_id, str) or not _REF_RE.fullmatch(work_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption", "work_id is invalid")
    if not isinstance(revision_hash, str) or not _HASH_RE.fullmatch(revision_hash):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption", "revision_hash is invalid")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 4000:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption", "reason is required")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption", "idempotency_key is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        _require_project_work_scope(store, project_id, intent_id, work_id)
        result = store.interrupt_work(
            intent_id, work_id, "operator_stop", reason=reason.strip(),
            expected_revision_hash=revision_hash,
            actor=_ACTOR.get(), idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_work", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "work_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "work_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_work_interruption", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE,
                           "work_interruption_failed", str(exc)) from None
    return {"schema": "ozagia.console.work_interruption_result.v1",
            "project_id": project_id, "read_only": False, **result}


def _start_project_attempt(projects: tuple[ProjectRegistration, ...],
                           payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "work_id", "revision_hash",
                "idempotency_key"}
    allowed = required | {"attempt_id"}
    if (not isinstance(payload, dict) or not required <= set(payload)
            or set(payload) - allowed):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start",
                           "attempt start requires the documented fields")
    project_id, intent_id, work_id = (payload.get("project_id"),
                                      payload.get("intent_id"),
                                      payload.get("work_id"))
    revision, key = payload.get("revision_hash"), payload.get("idempotency_key")
    attempt_id = payload.get("attempt_id")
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
    if attempt_id is not None and (
            not isinstance(attempt_id, str) or not _REF_RE.fullmatch(attempt_id)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_start", "attempt_id is invalid")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        _require_project_work_scope(store, project_id, intent_id, work_id)
        result = store.start_attempt(
            intent_id, work_id, attempt_id=attempt_id, revision_hash=revision,
            actor=_ACTOR.get(), idempotency_key=key)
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


def _queue_project_attempt(projects: tuple[ProjectRegistration, ...],
                           payload: Any) -> dict[str, Any]:
    required = {"project_id", "intent_id", "work_id", "revision_hash",
                "worker_ref", "assignment_ref", "idempotency_key"}
    allowed = required | {"baseline_ref", "lease_generation", "lease_ref"}
    if (not isinstance(payload, dict) or not required <= set(payload)
            or set(payload) - allowed):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue",
                           "worker assignment requires the documented fields")
    project_id, intent_id, work_id = (payload.get("project_id"),
                                      payload.get("intent_id"),
                                      payload.get("work_id"))
    revision, worker_ref = payload.get("revision_hash"), payload.get("worker_ref")
    assignment_ref, key = (payload.get("assignment_ref"),
                           payload.get("idempotency_key"))
    if not isinstance(project_id, str) or not _PROJECT_ID_RE.fullmatch(project_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "project_id is invalid")
    if not isinstance(intent_id, str) or not _REF_RE.fullmatch(intent_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "intent_id is invalid")
    if not isinstance(work_id, str) or not _REF_RE.fullmatch(work_id):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "work_id is invalid")
    if not isinstance(revision, str) or not _HASH_RE.fullmatch(revision):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "revision_hash is invalid")
    if not isinstance(worker_ref, str) or not _REF_RE.fullmatch(worker_ref):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "worker_ref is invalid")
    if not isinstance(assignment_ref, str) or not _REF_RE.fullmatch(assignment_ref):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "assignment_ref is invalid")
    if not isinstance(key, str) or not _IDEMPOTENCY_RE.fullmatch(key):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "idempotency_key is invalid")
    baseline_ref, lease_ref = payload.get("baseline_ref"), payload.get("lease_ref")
    if baseline_ref is not None and (
            not isinstance(baseline_ref, str) or not _REF_RE.fullmatch(baseline_ref)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "baseline_ref is invalid")
    if lease_ref is not None and (
            not isinstance(lease_ref, str) or not _REF_RE.fullmatch(lease_ref)):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "lease_ref is invalid")
    generation = payload.get("lease_generation", 1)
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 1:
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_attempt_queue", "lease_generation must be a positive integer")
    project = next((row for row in projects if row.project_id == project_id), None)
    if project is None:
        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project",
                           f"unknown project_id: {project_id}")
    store = OutcomeStore(project.root, state_dir=project.state_dir,
                         actor=_ACTOR.get())
    try:
        _require_project_work_scope(store, project_id, intent_id, work_id)
        result = store.queue_attempt(
            intent_id, work_id, worker_ref=worker_ref,
            assignment_ref=assignment_ref, baseline_ref=baseline_ref,
            lease_generation=generation, lease_ref=lease_ref,
            expected_revision_hash=revision,
            actor=_ACTOR.get(), idempotency_key=key)
    except OutcomeStaleError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "stale_work", str(exc)) from None
    except OutcomeConflictError as exc:
        raise RequestError(HTTPStatus.CONFLICT, "attempt_conflict", str(exc)) from None
    except OutcomeNotFoundError as exc:
        raise RequestError(HTTPStatus.NOT_FOUND, "attempt_target_not_found", str(exc)) from None
    except OutcomeIntegrityError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable", str(exc)) from None
    except (OutcomeValidationError, OutcomeTransitionError) as exc:
        raise RequestError(HTTPStatus.BAD_REQUEST, "attempt_not_queueable", str(exc)) from None
    except OutcomeError as exc:
        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "attempt_queue_failed", str(exc)) from None
    return {"schema": "ozagia.console.attempt_queue_result.v1",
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
                         actor=_ACTOR.get())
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
            actor=_ACTOR.get(), idempotency_key=key)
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
        if not self.server.state.limiter.allow(self._limit_key(client)):
            self.close_connection = True
            self._send_error(HTTPStatus.TOO_MANY_REQUESTS, "rate_limited",
                             "too many requests; retry shortly",
                             headers={"Retry-After": "1"})
            return
        try:
            split = urllib.parse.urlsplit(self.path)
            params = _parse_query(split.query)
            if split.path not in ("/api/intent/create", "/api/decision/record",
                                  "/api/intent/revise",
                                  "/api/approval/request",
                                  "/api/work/add", "/api/work/cancel",
                                  "/api/work/interrupt",
                                  "/api/work/start", "/api/work/queue-attempt",
                                  "/api/work/finish",
                                  "/api/project-registry", "/api/project-link",
                                  "/api/evidence/record", "/api/evidence/assurance",
                                  "/api/gate/policy", "/api/gate/policy/preview",
                                  "/api/assurance/reauth",
                                  "/api/assurance/physical/begin",
                                  "/api/webauthn/register/begin", "/api/webauthn/register/finish",
                                  "/api/webauthn/credentials/remove",
                                  "/api/attention/snooze", "/api/attention/presented",
                                  "/api/runs/submit", "/api/runs/cancel", "/api/runs/preview",
                                  "/api/runs/requests/decide", "/api/runs/requests/cancel",
                                  "/api/research/link", "/api/research/unlink",
                                  "/api/instruction/confirm",
                                  "/auth/logout"):
                self._method_not_allowed()
                return
            if set(params) - {"token"}:
                raise RequestError(HTTPStatus.BAD_REQUEST,
                                   "unsupported_parameter",
                                   "mutations accept no query parameters except token")
            state = self.server.state
            token = params.get("token")
            cookie = self._cookie()
            token_ok = ((token is not None and self._token_ok(token))
                        or (cookie is not None and self._token_ok(cookie)))
            caller = self._caller(token_ok)
            if state.oidc is None and not _server_writes(state):
                raise RequestError(HTTPStatus.FORBIDDEN, "remote_write_disabled",
                                   "project, work and decision writes are available only on loopback")
            if not caller.signed_in:
                if state.oidc is not None:
                    raise RequestError(HTTPStatus.UNAUTHORIZED, "signin_required",
                                       "sign in to make changes")
                raise RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized",
                                   "missing or invalid token")
            origin = self.headers.get("Origin")
            host = self.headers.get("Host")
            try:
                parsed_origin = urllib.parse.urlsplit(origin or "")
            except ValueError:
                parsed_origin = urllib.parse.SplitResult("", "", "", "", "")
            if state.public_origin is not None:
                # Behind a TLS proxy the Host header may not be the public
                # name, so compare with the configured public origin exactly.
                same_origin = (isinstance(origin, str)
                               and origin.lower() == state.public_origin)
            else:
                same_origin = not (not host or parsed_origin.scheme != "http"
                                   or parsed_origin.netloc.lower() != host.lower()
                                   or parsed_origin.path not in ("", "/")
                                   or parsed_origin.query or parsed_origin.fragment
                                   or parsed_origin.username or parsed_origin.password)
            if not same_origin:
                raise RequestError(HTTPStatus.FORBIDDEN, "cross_origin_write",
                                   "mutations require a same-origin browser request")
            if caller.mode == "oidc":
                sent = self.headers.get(CSRF_HEADER) or ""
                if not sent.isascii() or not secrets.compare_digest(sent, caller.session.csrf):
                    raise RequestError(HTTPStatus.FORBIDDEN, "csrf_failed",
                                       "the request is missing this session's CSRF token")
            if split.path == "/auth/logout" and caller.mode == "oidc":
                # Signing out is allowed even where writes are not.
                state.oidc.end(caller.session.session_id)
                post_logout = (state.public_origin or "") + "/"
                self._send_json(HTTPStatus.OK, {
                    "schema": "ozagia.console.logout.v1",
                    "redirect": state.oidc.logout_url(post_logout) or "/"},
                    headers={"Set-Cookie": self._expired_cookie(self._session_cookie_name(), "/")})
                return
            if not _server_writes(state):
                raise RequestError(HTTPStatus.FORBIDDEN, "remote_write_disabled",
                                   "this console does not accept writes")

            if self.headers.get("Transfer-Encoding"):
                raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                                   "invalid_request_body",
                                   "chunked request bodies are not accepted")
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_content_length",
                                   "a valid Content-Length is required") from None
            limit = MAX_RUN_BODY if split.path.startswith("/api/runs/") else MAX_MUTATION_BODY
            if length < 1 or length > limit:
                raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                                   "invalid_request_body",
                                   f"request body must be 1-{limit} bytes")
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
            project_id = payload.get("project_id") if isinstance(payload, dict) else None
            token = _ACTOR.set(_journal_actor(caller))
            audit_extra: dict[str, Any] = {}
            audit_token = _AUDIT_EXTRA.set(audit_extra)
            if split.path in _RESEARCH_LINK_ROUTES:
                audit_extra.update(_research_audit_ids(payload))
            if split.path in _INSTRUCTION_ROUTES and isinstance(payload, dict):
                audit_extra.update(intent_id=payload.get("intent_id"))
            extra_headers: dict[str, str] | None = None
            try:
                if split.path == "/api/assurance/reauth":
                    result, extra_headers = self._start_reauth(caller, payload)
                else:
                    result = self._dispatch_write(split.path, payload, caller)
            except RequestError as exc:
                _audit(state, caller, split.path, project_id, exc.status, extra=audit_extra)
                raise
            finally:
                _AUDIT_EXTRA.reset(audit_token)
                _ACTOR.reset(token)
            # Previews change nothing and answer 200; every other write answers 201.
            success = HTTPStatus.OK if split.path in _UNAUDITED_ROUTES else HTTPStatus.CREATED
            _audit(state, caller, split.path, project_id, success, result, extra=audit_extra)
            self._send_json(success, result, headers=extra_headers)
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

    def _dispatch_write(self, path: str, payload: Any, caller: _Caller) -> Any:
        state = self.server.state
        if path == "/auth/logout":
            raise RequestError(HTTPStatus.NOT_FOUND, "not_found", "sign-in is not enabled")
        if path in _WRITE_ROLES:
            _require_role(caller, payload.get("project_id") if isinstance(payload, dict) else None,
                          _WRITE_ROLES[path])
        elif path == "/api/project-registry":
            _require_system(caller)
        if path == "/api/intent/create":
            result = _create_project_intent(self.server.state.projects, payload)
        elif path == "/api/intent/revise":
            result = _revise_project_intent(self.server.state.projects, payload)
        elif path == "/api/decision/record":
            result = _record_project_decision(state, payload, caller)
        elif path == "/api/approval/request":
            result = _request_project_approval(self.server.state.projects, payload)
        elif path == "/api/work/add":
            result = _add_project_work(self.server.state.projects, payload)
        elif path == "/api/work/cancel":
            result = _cancel_queued_project_work(self.server.state.projects, payload)
        elif path == "/api/work/interrupt":
            result = _interrupt_project_work(self.server.state.projects, payload)
        elif path == "/api/work/start":
            result = _start_project_attempt(self.server.state.projects, payload)
        elif path == "/api/work/queue-attempt":
            result = _queue_project_attempt(self.server.state.projects, payload)
        elif path == "/api/work/finish":
            result = _finish_project_attempt(self.server.state.projects, payload)
        elif path == "/api/project-link":
            result = _link_project_intent(self.server.state.projects, payload)
        elif path in ("/api/research/link", "/api/research/unlink"):
            result = _research_link_write(state, payload, caller,
                                          unlink=path.endswith("/unlink"))
        elif path == "/api/instruction/confirm":
            result = _instruction_confirm_write(state, payload, caller)
        elif path == "/api/evidence/record":
            result = _record_project_evidence(state, payload, caller)
        elif path == "/api/evidence/assurance":
            result = _evidence_assurance_payload(state, payload, caller)
        elif path == "/api/gate/policy/preview":
            result = _gate_policy_preview(state, payload, caller)
        elif path == "/api/gate/policy":
            result = _gate_policy_change(state, payload, caller)
        elif path == "/api/assurance/physical/begin":
            result = _physical_begin(state, payload, caller)
        elif path == "/api/webauthn/register/begin":
            result = _register_begin(state, payload, caller)
        elif path == "/api/webauthn/register/finish":
            result = _register_finish(state, payload, caller)
        elif path == "/api/webauthn/credentials/remove":
            result = _remove_credential(state, payload, caller)
        elif path in ("/api/attention/snooze", "/api/attention/presented"):
            result = _attention_write(self.server.state, path, payload, caller)
        elif path == "/api/runs/preview":
            result = _run_preview_payload(self.server.state, caller, payload)
        elif path in ("/api/runs/submit", "/api/runs/cancel", "/api/runs/requests/decide",
                      "/api/runs/requests/cancel"):
            result = _run_write(self.server.state, caller, path, payload)
        else:
            if not state.manage_registry:
                raise RequestError(HTTPStatus.FORBIDDEN,
                                   "project_override_active",
                                   "project registry changes are disabled while --project overrides are active")
            result = _mutate_project_registry(state.root, payload)
            from ozagia.core.project_registry import active_registrations
            self.server.state = replace(
                state, projects=_resolve_project_state_dirs(
                    state.root, active_registrations(state.root)))
        return result

    def _handle(self) -> None:
        if len(self.requestline) > MAX_REQUEST_TARGET:
            self.close_connection = True
            self._send_error(HTTPStatus.REQUEST_URI_TOO_LONG,
                             "uri_too_long", "request target is too long")
            return
        client = str(self.client_address[0]) if self.client_address else "unknown"
        if not self.server.state.limiter.allow(self._limit_key(client)):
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
            supplied = params.pop("token", None)
            cookie = self._cookie()
            token_ok = ((supplied is not None and self._token_ok(supplied))
                        or (cookie is not None and self._token_ok(cookie)))
            public_read = self.server.state.public_read_only
            oidc = self.server.state.oidc
            if oidc is not None and path.startswith("/auth/"):
                self._handle_auth(path, params)
                return
            caller = self._caller(token_ok)
            page = self._page_kind(path)
            if path == "/api" or path.startswith("/api/"):
                if not caller.signed_in and not public_read:
                    if oidc is not None:
                        raise RequestError(HTTPStatus.UNAUTHORIZED, "signin_required",
                                           "sign in to use this console")
                    raise RequestError(
                        HTTPStatus.UNAUTHORIZED, "unauthorized",
                        "missing or invalid token")
            if (page in {"classic", "web"} and supplied is not None
                    and not token_ok and not public_read and oidc is None):
                raise RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized",
                                   "invalid token")
            if page in {"classic", "web"} and oidc is not None and not caller.signed_in:
                from ozagia.core.oidc import safe_return
                self._redirect("/auth/login?" + urllib.parse.urlencode({"return": safe_return(path)}))
                return
            if page == "classic" and oidc is not None:
                _require_system(caller)
            cookie_header = None
            if supplied is not None and token_ok:
                cookie_header = self._cookie_header()

            if path == "/api/session":
                _only(params, set())
                self._send_json(HTTPStatus.OK, _session_payload(self.server.state, caller))
                return
            if page == "classic":
                self._send_html(_HTML_APP, headers=(
                    {"Set-Cookie": cookie_header} if cookie_header else None))
                return
            if page == "web":
                self._send_web_index(headers=(
                    {"Set-Cookie": cookie_header} if cookie_header else None))
                return
            if page == "static":
                self._send_web_file(path)
                return
            if path == "/api/projects":
                if params.get("project_id") is not None:
                    _require_role(caller, params.get("project_id"), "viewer")
                payload = _projects_payload(_visible_projects(self.server.state, caller), params)
                payload["local_writes"] = _server_writes(self.server.state) and caller.signed_in
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/goal":
                payload = _goal_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/attention":
                _only(params, set())
                payload = _attention_payload(self.server.state, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path in {"/api/runs", "/api/runs/session", "/api/runs/events", "/api/runs/requests"}:
                if not caller.signed_in:
                    raise RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized", "sign in to use the run lens")
                if path == "/api/runs/events":
                    self._stream_run(caller, params, token_ok)
                    return
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                if path == "/api/runs":
                    payload = _runs_payload(self.server.state, caller, params)
                elif path == "/api/runs/requests":
                    _only(params, set())
                    payload = _runs_payload_requests(self.server.state, caller)
                else:
                    payload = _run_view_payload(self.server.state, caller, params)
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/gate/assurance":
                payload = _gate_assurance_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/gate/policy":
                payload = _gate_policy_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/webauthn/credentials":
                _only(params, set())
                payload = _credentials_payload(self.server.state, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/webauthn/binding":
                payload = _binding_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/site/summary":
                _only(params, set())
                payload = _site_summary(self.server.state, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/runner-activity":
                # Only the observed TCP peer, not forwarded identity headers,
                # may exercise this grant. The named proxy vhost must enforce SSO.
                proxy_ok = self.server.state.runner_proxy == (client, self.headers.get("Host", "").lower())
                if oidc is not None:
                    _require_system(caller)
                elif not token_ok and not proxy_ok:
                    raise RequestError(HTTPStatus.UNAUTHORIZED, "unauthorized",
                                       "live runner activity requires a console token or the authenticated proxy")
                _only(params, {"project_id"})
                project_id = _text_param(params, "project_id", default=None,
                                         pattern=_PROJECT_ID_RE, label="project_id")
                # A hosted console must not treat every portfolio journal as a
                # live runner source. Only explicit runner registrations are
                # eligible there; local token-based consoles keep both sets.
                projects = (self.server.state.runner_projects if public_read else
                            (*self.server.state.runner_projects, *self.server.state.projects))
                if project_id is None:
                    payload = {"projects": [{"id": p.project_id, "name": p.name} for p in projects]}
                else:
                    project = next((p for p in projects if p.project_id == project_id), None)
                    if project is None:
                        raise RequestError(HTTPStatus.NOT_FOUND, "unknown_project", "unknown project")
                    try:
                        payload = runner_activity(OutcomeStore(project.root, state_dir=project.state_dir), project_id,
                                                  observe_controller=not public_read)
                    except (OutcomeError, OSError):
                        raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "journal_unavailable",
                                           "unable to read runner activity") from None
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path in {"/api/intent/revision-detail", "/api/project/intent-events",
                        "/api/project/return-to-work"}:
                _require_role(caller, params.get("project_id"), "viewer")
            if path == "/api/intent/revision-detail":
                payload = _project_intent_revision_detail(
                    self.server.state.projects, params)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path in {"/api/project/intent-events", "/api/project/return-to-work"}:
                payload = _project_intent_event_history(
                    self.server.state.projects, params, resume=path.endswith("/return-to-work"))
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/project-registry":
                _require_system(caller)
                if not self.server.state.manage_registry:
                    raise RequestError(HTTPStatus.FORBIDDEN,
                                       "project_override_active",
                                       "project registry is unavailable while --project overrides are active")
                _only(params, set())
                payload = _project_registry_payload(self.server.state.root)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/research/investigations":
                payload = _research_investigations_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/research/view":
                payload = _research_view_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/research/investigation":
                payload = _research_investigation_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            if path == "/api/research/node":
                payload = _research_node_payload(self.server.state, params, caller)
                extra = {"Set-Cookie": cookie_header} if cookie_header else None
                self._send_json(HTTPStatus.OK, payload, headers=extra)
                return
            handler = _ROUTES.get(path)
            if handler is None:
                raise RequestError(HTTPStatus.NOT_FOUND, "not_found",
                                   "unknown endpoint")
            _require_system(caller)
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

    def _page_kind(self, path: str) -> str | None:
        """Classify a non-API path: classic page, site page, static file or none."""
        if path == "/api" or path.startswith("/api/"):
            return None
        if path == "/classic":
            return "classic"
        next_ui = self.server.state.ui == "next"
        if path == "/":
            return "web" if next_ui else "classic"
        if _WEB_FILE_RE.fullmatch(path) and "." in path.rsplit("/", 1)[-1]:
            return "static"
        if next_ui and not path.startswith("/assets/") and _WEB_PAGE_RE.fullmatch(path):
            return "web"
        return None

    def _send_web_index(self, *, headers: Mapping[str, str] | None = None) -> None:
        try:
            body = (_WEB_DIR / "index.html").read_bytes()
        except OSError:
            raise RequestError(
                HTTPStatus.SERVICE_UNAVAILABLE, "web_ui_unavailable",
                "the site is not built; run `npm --prefix web ci && npm --prefix web "
                "run build`, or start the console with --ui classic") from None
        self._send(HTTPStatus.OK, body, "text/html; charset=utf-8", headers,
                   csp=_WEB_CSP)

    def _send_web_file(self, path: str) -> None:
        match = _WEB_FILE_RE.fullmatch(path)
        name = match.group(1) if match else ""
        suffix = Path(name).suffix.lower()
        content_type = _WEB_TYPES.get(suffix)
        if not match or name == "index.html" or content_type is None:
            raise RequestError(HTTPStatus.NOT_FOUND, "not_found", "unknown file")
        hashed = path.startswith("/assets/")
        base = (_WEB_DIR / "assets") if hashed else _WEB_DIR
        target = base / name
        try:
            # The name pattern has no separators; still refuse anything that
            # resolves outside the built directory, such as a symlink.
            resolved = target.resolve(strict=True)
            if resolved.parent != base.resolve(strict=True) or not resolved.is_file():
                raise FileNotFoundError(name)
            body = resolved.read_bytes()
        except OSError:
            raise RequestError(HTTPStatus.NOT_FOUND, "not_found", "unknown file") from None
        # Hashed asset names change with content, so they can be cached for good.
        cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
        self._send(HTTPStatus.OK, body, content_type, csp=_WEB_CSP, cache=cache)

    # -- callers and sign-in -------------------------------------------- #
    def _cookie_value(self, name: str) -> str | None:
        raw = self.headers.get("Cookie")
        if not raw or len(raw) > 4_096:
            return None
        try:
            jar = SimpleCookie()
            jar.load(raw)
        except CookieError:
            return None
        morsel = jar.get(name)
        return morsel.value if morsel is not None else None

    def _limit_key(self, client: str) -> str:
        """Signed-in principals get their own limit; others share their address."""
        oidc = self.server.state.oidc
        if oidc is not None:
            session = oidc.session(self._cookie_value(self._session_cookie_name()))
            if session is not None:
                return _principal_key(session.issuer, session.subject)
        return client

    def _caller(self, token_ok: bool) -> _Caller:
        state = self.server.state
        if state.oidc is not None:
            session = state.oidc.session(self._cookie_value(self._session_cookie_name()))
            if session is None:
                return _Caller("anonymous", core_access.NOBODY)
            try:
                grants = core_access.grants_for(state.root, session.issuer, session.subject)
            except core_access.AccessError:
                LOGGER.exception("the access registry could not be read; denying access")
                grants = core_access.NOBODY
            return _Caller("oidc", grants, _principal_key(session.issuer, session.subject), session)
        if token_ok:
            return _Caller("token", core_access.LOCAL_OPERATOR, LOCAL_PRINCIPAL)
        if state.public_read_only:
            return _Caller("public", core_access.Grants(
                roles={p.project_id: "viewer" for p in state.projects}, system=True))
        return _Caller("anonymous", core_access.NOBODY)

    def _login_cookie(self) -> tuple[str, str]:
        """Name and path of the sign-in binding cookie (``__Host-`` needs Path=/)."""
        if self._secure_cookies():
            return f"__Host-{LOGIN_COOKIE}", "/"
        return LOGIN_COOKIE, "/auth"

    def _session_cookie_name(self) -> str:
        # The __Host- prefix makes browsers refuse the cookie unless it is
        # Secure, host-only and Path=/, so a sibling host cannot plant one.
        return f"__Host-{SESSION_COOKIE}" if self._secure_cookies() else SESSION_COOKIE

    def _secure_cookies(self) -> bool:
        return bool(self.server.state.public_origin
                    and self.server.state.public_origin.startswith("https://"))

    def _make_cookie(self, name: str, value: str, path: str, max_age: int) -> str:
        secure = "; Secure" if self._secure_cookies() else ""
        return f"{name}={value}; Path={path}; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}"

    def _expired_cookie(self, name: str, path: str) -> str:
        return self._make_cookie(name, "", path, 0)

    def _redirect(self, location: str, cookies: Iterable[str] = ()) -> None:
        if any(char in location for char in "\r\n\\") or not location.isascii():
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_redirect", "refusing an unsafe redirect")
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def _start_reauth(self, caller: _Caller, payload: Any) -> tuple[dict[str, Any], dict[str, str]]:
        """Start a fresh sign-in (max_age=0) bound to one binding digest.

        The callback stores a single-use grant for that digest on the new
        session. Only the same principal may complete it.
        """
        from ozagia.core.oidc import LOGIN_TTL_S, REAUTH_TTL_S, OidcError, safe_return
        state = self.server.state
        if caller.mode != "oidc" or state.oidc is None or caller.session is None:
            raise RequestError(HTTPStatus.FORBIDDEN, "assurance_unavailable",
                               "re-authentication needs a named sign-in")
        if not caller.grants.roles:
            raise RequestError(HTTPStatus.FORBIDDEN, "forbidden",
                               "you have no role on any project, so there is nothing to approve")
        if (not isinstance(payload, dict) or set(payload) - {"binding_digest", "return"}
                or "binding_digest" not in payload):
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_reauth_request",
                               "binding_digest is required")
        digest = payload["binding_digest"]
        if not isinstance(digest, str) or not _HASH_RE.fullmatch(digest):
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_reauth_request", "binding_digest is invalid")
        grant = {"session_id": caller.session.session_id, "issuer": caller.session.issuer,
                 "subject": caller.session.subject, "digest": digest}
        try:
            browser, url = state.oidc.begin(safe_return(payload.get("return")), max_age=0, reauth=grant)
        except OidcError as exc:
            raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "signin_busy", str(exc)) from None
        name, cookie_path = self._login_cookie()
        result = {"schema": "ozagia.console.reauth_start.v1", "login_url": url,
                  "grant_ttl_s": REAUTH_TTL_S, "binding_digest": digest}
        return result, {"Set-Cookie": self._make_cookie(name, browser, cookie_path, LOGIN_TTL_S)}

    def _handle_auth(self, path: str, params: Mapping[str, str]) -> None:
        from ozagia.core.oidc import LOGIN_TTL_S, SESSION_MAX_S, OidcError, OidcUnavailable
        oidc = self.server.state.oidc
        if path == "/auth/login":
            from ozagia.core.oidc import safe_return
            try:
                browser, url = oidc.begin(safe_return(params.get("return")))
            except OidcUnavailable as exc:
                self._auth_page(HTTPStatus.SERVICE_UNAVAILABLE, "Sign-in is unavailable", str(exc))
                return
            except OidcError as exc:
                self._auth_page(HTTPStatus.SERVICE_UNAVAILABLE, "Sign-in is busy", str(exc))
                return
            name, cookie_path = self._login_cookie()
            self._redirect(url, [self._make_cookie(name, browser, cookie_path, LOGIN_TTL_S)])
            return
        if path == "/auth/callback":
            if params.get("error"):
                self._auth_page(HTTPStatus.FORBIDDEN, "Sign-in was not completed",
                                f"The identity provider said: {params.get('error')[:200]}.")
                return
            try:
                session, return_to = oidc.complete(params.get("state", ""), params.get("code", ""),
                                                   self._cookie_value(self._login_cookie()[0]))
            except OidcError as exc:
                self._auth_page(HTTPStatus.BAD_REQUEST, "Sign-in failed", str(exc))
                return
            self._redirect(return_to, [
                self._make_cookie(self._session_cookie_name(), session.session_id, "/", SESSION_MAX_S),
                self._expired_cookie(*self._login_cookie())])
            return
        raise RequestError(HTTPStatus.NOT_FOUND, "not_found", "unknown endpoint")

    def _auth_page(self, status: int, title: str, message: str) -> None:
        import html
        body = (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
                f"<title>{html.escape(title)}</title></head><body>"
                f"<main><h1>{html.escape(title)}</h1><p>{html.escape(message)}</p>"
                f"<p><a href=\"/auth/login\">Sign in again</a></p></main></body></html>")
        self._send(status, body.encode(), "text/html; charset=utf-8", csp=_WEB_CSP)

    def _token_ok(self, value: str) -> bool:
        token = self.server.state.token
        if token is None:
            return False
        try:
            return secrets.compare_digest(value, token)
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
        if self.server.state.token is None:
            return ""
        return (f"{COOKIE_NAME}={self.server.state.token}; Path=/; "
                f"Max-Age={COOKIE_MAX_AGE}; HttpOnly; SameSite=Strict")

    # -- live run output ------------------------------------------------- #
    def _stream_run(self, caller: "_Caller", params: Mapping[str, str], token_ok: bool) -> None:
        """Server-Sent Events for one run. Access is checked before any byte is sent."""
        bridge = _bridge_or_404(self.server.state)
        _only(params, {"id"})
        session = params.get("id")
        if session is None:
            raise RequestError(HTTPStatus.BAD_REQUEST, "invalid_run_session", "the run ID is required")

        def context() -> tuple[core_runs.Actor, tuple[ProjectRegistration, ...]] | None:
            # Re-resolved on every check, so a revoked grant or a sign-out ends the stream.
            fresh = self._caller(token_ok)
            if not fresh.signed_in:
                return None
            return _run_actor(fresh), self.server.state.projects

        current = context()
        if current is None:
            raise RequestError(HTTPStatus.UNAUTHORIZED, "signin_required", "sign in to watch a run")
        actor, projects = current
        _run_call(bridge.view, actor, projects, session)
        principal = caller.key or LOCAL_PRINCIPAL
        if not bridge.streams.acquire(principal, owner=bridge.may_control_others(actor, self.server.state.projects)):
            raise RequestError(HTTPStatus.TOO_MANY_REQUESTS, "too_many_streams",
                               "too many live runs are open; close one and retry",
                               headers={"Retry-After": "5"})
        try:
            self.close_connection = True
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy", _WEB_CSP)
            self.send_header("Connection", "close")
            self.end_headers()
            frames = bridge.events(session, context, self.server.stop_streams)
            try:
                for kind, data in frames:
                    if kind == "heartbeat":
                        frame = b": heartbeat\n\n"
                    else:
                        body = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                        frame = f"event: {kind}\ndata: {body}\n\n".encode("utf-8")
                    self.wfile.write(frame)
                    self.wfile.flush()
            finally:
                frames.close()  # leaves the shared poll now, not when the generator is collected
        except OSError:
            pass  # the browser went away
        except Exception:  # pragma: no cover - defensive boundary; headers are already sent
            LOGGER.exception("live run stream failed")
        finally:
            bridge.streams.release(principal)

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
              headers: Mapping[str, str] | None = None, *,
              csp: str = _CLASSIC_CSP, cache: str = "no-store") -> None:
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Ozagia-Workflow-Mutation",
                         "reviewed-local-project-workflow")
        self.send_header("Content-Security-Policy", csp)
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
.skip-link {
  position: absolute;
  z-index: 10;
  top: -48px;
  left: 12px;
  padding: 8px 12px;
  border-radius: 6px;
  background: var(--card);
  color: var(--ink);
}
.skip-link:focus { top: 12px; }
:focus-visible {
  outline: 3px solid #075fcc;
  outline-offset: 2px;
}
.lead { color: var(--muted); }
.banner {
  margin: 10px 0 0;
  padding: 9px 12px;
  border-left: 4px solid var(--warn);
  background: var(--warn-bg);
  color: #4d3a16;
  font-size: .92rem;
}
.tabs { margin-bottom: 14px; }
.tabs [role="tablist"] { display: flex; flex-wrap: wrap; gap: 6px; }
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
.notice { margin: 8px 0; padding: 8px 10px; border-radius: 6px; font-size: .9rem; overflow-wrap: anywhere; }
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
<a class="skip-link" href="#main-content">Skip to content</a>
<header>
  <h1>Ozagia workspace</h1>
  <p class="lead">Plan work, see what changed, and review the results.</p>
  <details><summary>What can this workspace change?</summary>
  <p class="banner"><strong>Operator boundary:</strong> project administration updates owner-local metadata. Project work additions require an exact revision review and append to the canonical outcomes journal. Other views are read-only. This console does not edit repository files, apply host actions, call a model or make network requests. Freshness, provenance, omissions and truncation are shown when the source reports them.</p>
  </details>
</header>

<nav class="tabs" aria-label="Console sections">
<div role="tablist" aria-label="Select a console section">
  <button class="tab" id="tab-projects" data-tab="projects" role="tab" aria-selected="true" aria-controls="panel-projects" tabindex="0">Projects</button>
  <button class="tab" id="tab-live-runs" data-tab="live-runs" role="tab" aria-selected="false" aria-controls="panel-live-runs" tabindex="-1">Live Runs</button>
  <button class="tab" id="tab-graph" data-tab="graph" role="tab" aria-selected="false" aria-controls="panel-graph" tabindex="-1">Graph</button>
  <button class="tab" id="tab-status" data-tab="status" role="tab" aria-selected="false" aria-controls="panel-status" tabindex="-1">Status</button>
  <button class="tab" id="tab-worktree" data-tab="worktree" role="tab" aria-selected="false" aria-controls="panel-worktree" tabindex="-1">Worktree</button>
  <button class="tab" id="tab-testing" data-tab="testing" role="tab" aria-selected="false" aria-controls="panel-testing" tabindex="-1">Testing</button>
  <button class="tab" id="tab-research" data-tab="research" role="tab" aria-selected="false" aria-controls="panel-research" tabindex="-1">Research</button>
  <button class="tab" id="tab-actions" data-tab="actions" role="tab" aria-selected="false" aria-controls="panel-actions" tabindex="-1">Actions</button>
</div>
</nav>

<main id="main-content" tabindex="-1">
  <section class="panel active" id="panel-projects" role="tabpanel" aria-labelledby="tab-projects">
    <div class="card">
      <h2>Your projects</h2>
      <p>Choose a project to see its work or describe a new goal.</p>
      <div id="projects-notice" role="status"></div>
      <div class="toolbar" role="group" aria-label="Project navigation">
        <label for="project-jump">Go to project<select id="project-jump">
          <option value="">Choose a registered project</option>
        </select></label>
        <button id="project-jump-button" class="secondary" type="button" disabled>Open project</button>
        <button id="project-show-all" class="secondary" type="button" hidden>Show all projects</button>
        <button id="projects-refresh" class="secondary">Refresh projects</button>
      </div>
      <div class="toolbar" role="group" aria-label="Goal filters">
        <label>Find a goal <kbd>/</kbd><input id="goal-search" type="search" placeholder="Goal title or ID" aria-keyshortcuts="/"></label>
        <label>Show goals<select id="goal-filter">
          <option value="all">All goals</option><option value="active">Active work</option>
          <option value="attention">Needs attention</option><option value="terminal">Closed</option>
        </select></label>
        <span id="goal-count" role="status"></span>
      </div>
      <div id="project-admin"></div>
      <div id="projects-summary"></div>
      <div id="projects-content"></div>
    </div>
  </section>

  <section class="panel" id="panel-live-runs" role="tabpanel" aria-labelledby="tab-live-runs">
    <div class="card">
      <h2>Live Runs</h2>
      <p>Follow dedicated runner phases and ordinary Outcomes attempts. Refreshes every five seconds while visible.</p>
      <div class="toolbar">
        <label>Project<select id="live-runs-project"></select></label>
        <button id="live-runs-refresh" class="secondary" type="button">Refresh now</button>
      </div>
      <div id="live-runs-status" role="status"></div>
      <div id="live-runs-content"></div>
    </div>
  </section>

  <section class="panel" id="panel-graph" role="tabpanel" aria-labelledby="tab-graph">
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
  <p>Endpoints: <code>/api/projects</code>, <code>/api/project-registry</code>, <code>/api/project/intent-events</code>, <code>/api/intent/revision-detail</code>, <code>/api/intent/create</code>, <code>/api/intent/revise</code>, <code>/api/approval/request</code>, <code>/api/decision/record</code>, <code>/api/evidence/record</code>, <code>/api/work/add</code>, <code>/api/work/queue-attempt</code>, <code>/api/work/start</code>, <code>/api/work/finish</code>, <code>/api/work/cancel</code>, <code>/api/work/interrupt</code>, <code>/api/status</code>, <code>/api/apertures</code>, <code>/api/view</code>, <code>/api/worktree</code>, <code>/api/resources</code>, <code>/api/testing/plan</code>, <code>/api/research</code>, <code>/api/files</code>, <code>/api/actions</code>. Every API request needs the token or cookie. GET and HEAD are read-only; POST is limited to project metadata and reviewed canonical intent, evidence, approval-gate, decision and work operations.</p>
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

let tableResizeObserver = null;
function clear(node) {
  if (!node) return;
  if (tableResizeObserver) {
    if (node.matches && node.matches(".table-wrap")) {
      tableResizeObserver.unobserve(node);
    }
    for (const tableNode of node.querySelectorAll(".table-wrap")) {
      tableResizeObserver.unobserve(tableNode);
    }
  }
  node.replaceChildren();
}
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
    dl.append(make("dt", {text: key}), make("dd", {}, value instanceof Node ? value : TEXT(value)));
  }
  target.append(dl);
}
function updateTableScrollAccessibility(wrap) {
  if (!wrap.isConnected) return;
  const scrollable = wrap.scrollWidth > wrap.clientWidth
    || wrap.scrollHeight > wrap.clientHeight;
  if (scrollable) {
    wrap.setAttribute("tabindex", "0");
    wrap.setAttribute("role", "group");
    wrap.setAttribute("aria-label", wrap.dataset.tableLabel);
  } else {
    wrap.removeAttribute("tabindex");
    wrap.removeAttribute("role");
    wrap.removeAttribute("aria-label");
  }
}
if (typeof ResizeObserver === "function") {
  tableResizeObserver = new ResizeObserver((entries) => {
    for (const entry of entries) updateTableScrollAccessibility(entry.target);
  });
}
window.addEventListener("resize", () => {
  for (const wrap of document.querySelectorAll(".table-wrap")) {
    updateTableScrollAccessibility(wrap);
  }
}, {passive: true});
function table(headers, rows) {
  const label = "Scrollable table: " + headers.join(", ");
  const wrap = make("div", {class: "table-wrap",
    "data-table-label": label});
  const node = make("table");
  const thead = make("thead");
  const headRow = make("tr");
  for (const header of headers) headRow.append(make("th", {
    scope: "col", text: header}));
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
    for (const value of values) row.append(make("td", {}, value instanceof Node ? value : TEXT(value)));
    body.append(row);
  }
  node.append(thead, body);
  wrap.append(node);
  if (tableResizeObserver) tableResizeObserver.observe(wrap);
  requestAnimationFrame(() => updateTableScrollAccessibility(wrap));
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
    if (!button.dataset.label) button.dataset.label = button.textContent;
    button.textContent = label || "Loading\u2026";
  } else if (button.dataset.label) {
    button.textContent = button.dataset.label;
    delete button.dataset.label;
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

function projectIntentTable(rows, project) {
  const headers = ["Intent", "State", "Current work", "Attempt", "Blocker", "Decision", "Evidence", "Updated", "Journal seq"];
  const body = rows.map((row) => {
    const evidence = row.evidence || {};
    const verified = (evidence.verified || []).length;
    const pending = (evidence.pending || []).length;
    const goal = make("button", {type: "button", class: "secondary", text: row.requested_outcome || row.intent_id});
    goal.addEventListener("click", () => openGoal(project.project_id, row.intent_id));
    return [
      goal,
      row.state,
      row.current_work && row.current_work.title,
      row.current_attempt && (row.current_attempt.outcome || row.current_attempt.state),
      row.blocker && (row.blocker.summary || row.blocker.reason || row.blocker.kind),
      row.pending_decision && (row.pending_decision.label || row.pending_decision.gate_id),
      verified + " current / " + pending + " pending",
      projectTimestamp(row.updated_at),
      row.source_cursor,
    ];
  });
  const result = table(headers, body);
  [...result.querySelectorAll("tbody tr")].forEach((element, index) => {
    if (rows[index]) element.dataset.goalIndexId = rows[index].intent_id;
  });
  return result;
}

function projectTimestamp(value) {
  if (value === null || value === undefined || value === "") return null;
  const raw = String(value);
  const numeric = /^\d+$/.test(raw) ? Number(raw) : null;
  const date = new Date(numeric === null ? raw : numeric < 100000000000
    ? numeric * 1000 : numeric);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function projectActivityTable(rows) {
  const activity = rows.map((row) => ({row, event: row.last_event || {}})
    ).filter((item) => item.event && (item.event.seq || item.event.event))
    .sort((a, b) => (b.event.seq || b.row.last_seq || 0) -
      (a.event.seq || a.row.last_seq || 0)).slice(0, 10);
  if (!activity.length) {
    return noticeElement("No recent activity from intents linked to this project.");
  }
  return table(["When", "Event", "Intent", "Journal seq"], activity.map(({row, event}) => [
    projectTimestamp(event.timestamp || row.updated_at),
    event.event,
    row.requested_outcome || row.intent_id,
    event.seq || row.last_seq,
  ]));
}

function projectIntentHistory(project, row) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Journal history"}));
  section.append(make("p", {class: "muted", text:
    "Browse canonical events for this intent from the selected project's journal, 50 at a time."}));
  const button = make("button", {type: "button", class: "secondary",
    text: "Load recent journal events"});
  const status = make("div", {class: "notice", "aria-live": "polite", tabindex: "-1"});
  const result = make("div", {});
  const older = make("button", {type: "button", class: "secondary", hidden: "",
    text: "Load older journal events"});
  section.append(button, status, result, older);
  let before = null;
  let loading = false;
  async function load(trigger, beforeSeq) {
    if (loading) return;
    loading = true;
    button.setAttribute("aria-disabled", "true");
    older.setAttribute("aria-disabled", "true");
    notice(status, "Loading journal events…", "info");
    try {
      const history = await api("/api/project/intent-events", {
        project_id: project.project_id, intent_id: row.intent_id, limit: 50, before_seq: beforeSeq,
      });
      clear(result);
      before = history.next_before_seq;
      const countText = "Showing " + history.returned + " of " + history.event_count +
        " intent events (journal cursor " + history.cursor + ")." +
        (before ? " More older events are available." : " No older events.");
      notice(status, countText, "info");
      result.append(table(["Sequence", "When", "Event", "Record", "Actor"],
        history.events.map((event) => [event.seq,
          projectTimestamp(event.timestamp), journalEventLabel(event), event.record_id,
          event.actor])));
      for (const event of history.events) {
        result.append(detailsJson("Record " + event.seq + ": " + journalEventLabel(event),
          event.payload));
      }
      if (trigger === older && document.activeElement === older) status.focus();
      older.hidden = !before;
    } catch (error) {
      notice(status, "Journal history is unavailable: " + errorText(error), "error");
    } finally {
      loading = false;
      button.removeAttribute("aria-disabled");
      older.removeAttribute("aria-disabled");
    }
  }
  button.addEventListener("click", () => load(button, null));
  older.addEventListener("click", () => load(older, before));
  return {section, button};
}

function trackerEvidenceLabel(source) {
  if (source === "manual-tracker-post") return "Operator-reported post";
  if (source === "tracker-comment-check") return "Comment check";
  return null;
}

function journalEventLabel(event) {
  const label = event.event === "evidence.recorded" && trackerEvidenceLabel(event.payload.source);
  if (!label) return event.event;
  const coverage = event.payload.source === "tracker-comment-check" && event.payload.coverage;
  return event.event + " · " + label + (coverage ? ": " + coverage : "");
}

function trackerLink(value, label, {comment = false, provider} = {}) {
  const plain = TEXT(value);
  // Reject browser-normalized forms, including slash, backslash and whitespace tricks.
  if (typeof value !== "string" || !/^https:\/\/[^/?#]/i.test(value) || /[\s\x00-\x1f\x7f-\x9f\\]/.test(value)) {
    return plain;
  }
  let url;
  try { url = new URL(value); } catch (error) { return plain; }
  if (url.protocol !== "https:" || !url.hostname || url.username || url.password ||
      /^https:\/\/[^/?#]*@/i.test(value) || (!comment && /[?#]/.test(value))) return plain;
  if (provider === "github" && (url.host !== "github.com" ||
      !/^\/[\w.-]+\/[\w.-]+\/(issues|pull)\/[1-9]\d*\/?$/.test(url.pathname))) return plain;
  if (provider === "jira" && (!/^[a-z0-9-]+\.atlassian\.net$/.test(url.host) ||
      !/^\/browse\/[A-Z][A-Z0-9_]*-[1-9]\d*\/?$/.test(url.pathname))) return plain;
  if (provider !== "github" && provider !== "jira") return plain;
  const destination = url.host + (comment ? "" : url.pathname);
  return make("a", {href: url.href, target: "_blank", rel: "noopener noreferrer",
    text: label + " on " + destination,
    "aria-label": label + " on " + destination + " (opens in a new tab)"});
}

function trackerReference(ref) {
  const entry = make("section", {class: "card"}, make("h4", {text: ref.title || ref.item}));
  const facts = make("div", {});
  factGrid(facts, [["Tracker", ref.tracker], ["Item", ref.item], ["Item state", ref.item_state],
    ["Observed revision", ref.revision], ["Status", ref.status === "unknown" ? "Not verified" : ref.status],
    ["Destination", trackerLink(ref.url, "Open item " + ref.item, {provider: ref.tracker})]]);
  entry.append(facts);
  const posts = ref.post_history || [];
  if (!posts.length) {
    entry.append(make("p", {class: "muted", text: "No reported posts or comment checks recorded."}));
    return entry;
  }
  entry.append(make("h5", {text: "Reported posts and checks · newest first"}));
  entry.append(table(["When", "Evidence", "Result", "Draft", "Comment permalink", "Journal record"],
    [...posts].reverse().map((post) => [projectTimestamp(post.timestamp), trackerEvidenceLabel(post.source),
      post.source === "manual-tracker-post" ? "Remote content not verified by this report" : post.result,
      post.draft, post.comment_id ? trackerLink(post.permalink, "Open comment " + post.comment_id,
        {comment: true, provider: ref.tracker}) : post.permalink, post.record_id])));
  return entry;
}

function projectIntentDetails(rows, project, localWrites) {
  const target = document.createElement("div");
  for (const row of rows) {
    const linkedToProject = (row.project_links || []).some(
      (link) => link.project_id === project.project_id);
    const canEdit = localWrites && linkedToProject;
    const details = make("details", {class: "card"});
    details.dataset.goalId = row.intent_id;
    details.dataset.goalTitle = row.requested_outcome || row.intent_id;
    details.dataset.goalState = row.state;
    details.dataset.goalAttention = String(goalNeedsAttention(row));
    details.append(make("summary", {text: (row.requested_outcome || row.intent_id) + " [" + row.state + "]"}));
    const facts = document.createElement("div");
    const workSummary = row.work_summary || {};
    const workTotals = Object.entries(workSummary.by_state || {})
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([state, count]) => count + " " + state).join(", ");
    let next = row.pending_decision ? "Review the pending decision below"
      : row.blocker ? row.blocker.summary || row.blocker.kind
      : (row.active_attempts || []).length ? "Follow the active attempts in Live Runs"
      : workSummary.queued_ready ? "Review dependency-ready work below"
      : closedGoalStates.has(row.state) ? "Review the recorded outcome and evidence"
      : "Review the goal and its work below";
    if (!row.pending_decision && !row.blocker && (row.active_attempts || []).length) {
      next = make("button", {type: "button", class: "secondary", text: "Follow active attempts in Live Runs"});
      next.addEventListener("click", () => {
        preferredLiveProject = project.project_id;
        activate("live-runs");
        $("tab-live-runs").focus();
      });
    }
    factGrid(facts, [
      ["Intent ID", row.intent_id], ["Revision", row.revision],
      ["Next step", next],
      ["Recorded outcome", row.outcome_summary],
      ["Last activity", projectTimestamp(
        row.last_event && row.last_event.timestamp || row.updated_at)],
      ["Last event", row.last_event && row.last_event.event],
      ["Recent event history", row.events_truncated
        ? "Bounded; only the latest event is summarized" : "Complete"],
      ["Current work", row.current_work && row.current_work.title],
      ["Work totals", workTotals],
      ["Queued with dependencies satisfied", workSummary.queued_ready],
      ["Queued with unfinished dependencies", workSummary.queued_blocked],
      ["Current revision work shown",
        (row.current_revision_work || []).length + " of " +
          (row.current_revision_work_total || 0)],
      ["Current revision work omitted", row.current_revision_work_omitted || 0],
      ["Current attempt", row.current_attempt && row.current_attempt.attempt_id],
      ["Blocker", row.blocker], ["Pending decision", row.pending_decision],
      ["Project links", row.project_links], ["Source journal", row.source_journal],
      ["Journal cursor", row.source_cursor], ["Source state", row.source_state],
    ]);
    details.append(facts);
    const resume = make("button", {type: "button", class: "secondary", text: "Catch up on this goal"});
    const recap = make("div", {"aria-live": "polite"});
    const resumeKey = JSON.stringify([project.project_id, row.source_journal, row.intent_id]);
    const snapshotCursor = row.source_cursor || 0;
    const savedCursor = resumeCursor(resumeKey);
    if (savedCursor === undefined || savedCursor > snapshotCursor) {
      saveResumeCursor(resumeKey, snapshotCursor);
    }
    resume.addEventListener("click", async () => {
      setBusy(resume, true, "Reading updates…");
      try {
        const update = await api("/api/project/return-to-work", {
          project_id: project.project_id, intent_id: row.intent_id, after: resumeCursor(resumeKey),
        });
        clear(recap);
        const current = update.current || {};
        const facts = document.createElement("div");
        factGrid(facts, [["Current state", current.status],
          ["Active work", (current.active_attempts || []).map((attempt) => attempt.work_id + " (" + attempt.state + ")").join(", ") || "None"],
          ["Blocker", current.blocker && (current.blocker.summary || current.blocker.reason || current.blocker.kind)],
          ["Pending decision", current.pending_decision && (current.pending_decision.label || current.pending_decision.gate_id)],
          ["Recorded outcome", current.outcome && (current.outcome.summary || current.outcome.status)]]);
        recap.append(facts);
        if (update.milestones.length) {
          recap.append(table(["Journal event", "Update"], update.milestones.map((item) => [item.seq, item.summary])));
        } else if (!update.gap && !update.tail_truncated) {
          recap.append(make("p", {text: "No newer events in this page."}));
        }
        if (update.gap || update.tail_truncated) {
          recap.append(noticeElement("Journal coverage is incomplete; the previous checkpoint was retained."));
        } else {
          saveResumeCursor(resumeKey, update.next_cursor);
          if (update.more) recap.append(make("p", {text: "More updates are available. Use Catch up again."}));
        }
      } catch (error) {
        notice(recap, "Could not read goal updates: " + errorText(error), "error");
      } finally {
        setBusy(resume, false);
      }
    });
    details.append(resume, recap);
    const history = projectIntentHistory(project, row);
    details.append(history.section);
    if (linkedToProject) {
      const references = make("details", {class: "card"});
      const entries = make("div", {"aria-live": "polite"});
      references.append(make("summary", {text: "Tracker references"}), entries);
      references.addEventListener("toggle", async () => {
        if (!references.open || entries.dataset.loading) return;
        entries.dataset.loading = "true";
        clear(entries);
        entries.textContent = "Loading tracker references…";
        try {
          const current = await api("/api/intent/revision-detail", {
            project_id: project.project_id, intent_id: row.intent_id,
          });
          const refs = current.tracker_references || [];
          entries.textContent = refs.length ? "" : "No tracker references for this goal.";
          for (const ref of refs) {
            const entry = trackerReference(ref);
            const count = (ref.post_history || []).length;
            if (ref.post_history_count > count) {
              const browse = make("button", {type: "button", class: "secondary",
                text: "Browse journal history for older records"});
              browse.addEventListener("click", () => {
                history.button.focus();
                history.button.click();
              });
              entry.append(make("p", {class: "muted", text:
                "Showing " + count + " of " + ref.post_history_count + " tracker records."}), browse);
            }
            entries.append(entry);
          }
        } catch (error) {
          entries.textContent = "Could not load references. Close and reopen to retry. " + errorText(error);
        } finally {
          delete entries.dataset.loading;
        }
      });
      details.append(references);
    }
    if (canEdit && !closedGoalStates.has(row.state)) {
      const revise = make("button", {type: "button", class: "secondary",
        text: "Revise project intent"});
      const reviseStatus = make("div", {class: "notice", "aria-live": "polite"});
      const reviseEditor = make("div", {});
      details.append(revise, reviseStatus, reviseEditor);
      revise.addEventListener("click", async () => {
        clear(reviseEditor);
        setBusy(revise, true, "Loading current revision…");
        try {
          const current = await api("/api/intent/revision-detail", {
            project_id: project.project_id, intent_id: row.intent_id,
          });
          if (["satisfied", "partial", "failed", "cancelled"].includes(current.state)) {
            notice(reviseStatus, "This intent is terminal and cannot be revised.", "warn");
            return;
          }
          reviseEditor.append(projectIntentRevisionForm(project, current));
          notice(reviseStatus, "Loaded current revision " + current.revision +
            " from this project's journal.", "info");
        } catch (error) {
          notice(reviseStatus, "Current revision is unavailable: " + errorText(error), "error");
        } finally {
          setBusy(revise, false);
        }
      });
    }
    details.append(make("h3", {text: "Work and dependencies"}));
    const workRows = row.current_revision_work || row.work || [];
    const workTitles = new Map(workRows.map((item) => [item.work_id, item.title || item.work_id]));
    const workNames = (ids) => (ids || []).map((id) => workTitles.get(id) || id).join(", ");
    details.append(table(["Work", "Kind", "State", "Latest attempt", "Prerequisites", "Blocked by", "Blocking", "Current revision"],
      workRows.map((item) => {
        const attempts = item.attempts || [];
        const latest = attempts.length ? attempts[attempts.length - 1] : null;
        const assignment = latest && [
          latest.worker_ref && "worker " + latest.worker_ref,
          latest.assignment_ref && "assignment " + latest.assignment_ref,
        ].filter(Boolean).join(" / ");
        const title = item.description ? make("details", {},
          make("summary", {text: item.title || item.work_id}), make("p", {text: item.description})) : (item.title || item.work_id);
        return [title, item.kind, item.state,
          latest && (latest.outcome || latest.state) + " (" + latest.attempt_id + ")" +
            (assignment ? "; " + assignment : "") +
            (item.attempt_count > 1 ? "; " + item.attempt_count + " attempts" : "") +
            (item.attempts_truncated ? "; earlier attempts omitted" : ""),
          workNames(item.depends_on), workNames(item.blocked_by),
          workNames(workRows.filter((other) => (other.blocked_by || []).includes(item.work_id)).map((other) => other.work_id)),
          item.revision_hash || item.revision_current];
      })));
    const cancellable = canEdit
      ? (row.current_revision_work || row.work || []).filter(
          (item) => item.state === "queued" && item.revision_hash
            && !(item.attempts || []).some((attempt) =>
              ["queued", "running"].includes(attempt.state)))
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
    const interruptible = canEdit
      ? (row.current_revision_work || row.work || []).filter(
          (item) => item.revision_hash && (
            ["running", "waiting"].includes(item.state)
            || (item.state === "queued" && (item.attempts || []).some(
              (attempt) => ["queued", "running"].includes(attempt.state)))))
      : [];
    for (const item of interruptible) {
      const queuedAssignment = item.state === "queued";
      const action = make("button", {type: "button", class: "secondary",
        text: (queuedAssignment ? "Stop queued assignment: " : "Stop active work: ")
          + (item.title || item.work_id)});
      const actionStatus = make("div", {class: "notice", "aria-live": "polite"});
      const idempotencyKey = "console-interrupt-" + crypto.randomUUID();
      details.append(action, actionStatus);
      action.addEventListener("click", async () => {
        const reason = window.prompt(queuedAssignment
          ? "Why stop this queued worker assignment?"
          : "Why stop this active work item?");
        if (!reason || !reason.trim()) return;
        if (!window.confirm("Record an operator stop for " + item.work_id +
            " at the current revision? This terminalizes any queued/running attempt " +
            "and may signal a cooperative local worker, " +
            "but it cannot forcibly terminate an external process.")) return;
        const request = {project_id: project.project_id, intent_id: row.intent_id,
          work_id: item.work_id, revision_hash: item.revision_hash,
          reason: reason.trim(), idempotency_key: idempotencyKey};
        setBusy(action, true, "Stopping…");
        try {
          const result = await api("/api/work/interrupt", null,
            {method: "POST", body: request});
          notice(actionStatus, "Work stopped at journal record " + result.record_id +
            (result.attempt_id ? " (attempt " + result.attempt_id + ")." : "."), "ok");
          await loadProjects();
        } catch (error) {
          notice(actionStatus, "Work was not stopped: " + errorText(error) +
            (error.status === 409 ? " Refresh and review the current work revision." : ""), "error");
          setBusy(action, false);
        }
      });
    }
    if (canEdit) {
      for (const item of (row.current_revision_work || row.work || [])) {
        const attempts = item.attempts || [];
        const queued = attempts.find((attempt) => attempt.state === "queued");
        const running = attempts.find((attempt) => attempt.state === "running");
        if (item.state === "queued" && item.dependencies_ready !== false && !queued && !running) {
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
          const assign = make("button", {type: "button", class: "secondary",
            text: "Queue worker assignment: " + (item.title || item.work_id)});
          const assignStatus = make("div", {class: "notice", "aria-live": "polite"});
          details.append(assign, assignStatus);
          assign.addEventListener("click", async () => {
            const workerRef = window.prompt("Worker reference (existing Ozagia worker ID)");
            if (!workerRef || !workerRef.trim()) return;
            const assignmentRef = window.prompt("Assignment reference (stable ID for this dispatch)");
            if (!assignmentRef || !assignmentRef.trim()) return;
            const request = {project_id: project.project_id, intent_id: row.intent_id,
              work_id: item.work_id, revision_hash: item.revision_hash,
              worker_ref: workerRef.trim(), assignment_ref: assignmentRef.trim(),
              idempotency_key: "console-queue-" + crypto.randomUUID()};
            if (!window.confirm("Queue this canonical worker assignment?\nWork: " + item.work_id +
                "\nRevision: " + item.revision_hash + "\nWorker: " + request.worker_ref +
                "\nAssignment: " + request.assignment_ref +
                "\nThis records a queued attempt; it does not launch a worker or model.")) return;
            setBusy(assign, true, "Queueing…");
            try {
              const result = await api("/api/work/queue-attempt", null,
                {method: "POST", body: request});
              notice(assignStatus, "Queued attempt " + result.attempt_id +
                " at journal record " + result.record_id + ".", "ok");
              await loadProjects();
            } catch (error) {
              notice(assignStatus, "Assignment was not queued: " + errorText(error) +
                (error.status === 409 ? " Refresh and review the current revision." : ""), "error");
              setBusy(assign, false);
            }
          });
        } else if (item.state === "queued" && queued && item.dependencies_ready !== false) {
          const start = make("button", {type: "button", class: "secondary",
            text: "Start queued assignment: " + queued.attempt_id});
          const startStatus = make("div", {class: "notice", "aria-live": "polite"});
          const startKey = "console-start-queued-" + crypto.randomUUID();
          details.append(start, startStatus);
          start.addEventListener("click", async () => {
            if (!window.confirm("Start the queued journal attempt " + queued.attempt_id +
                " for worker " + (queued.worker_ref || "-") + " / assignment " +
                (queued.assignment_ref || "-") + "? This records the start; it does not launch the worker.")) return;
            setBusy(start, true, "Starting…");
            try {
              const result = await api("/api/work/start", null, {method: "POST", body: {
                project_id: project.project_id, intent_id: row.intent_id,
                work_id: item.work_id, attempt_id: queued.attempt_id,
                revision_hash: item.revision_hash, idempotency_key: startKey}});
              notice(startStatus, "Attempt " + result.attempt_id +
                " started at journal record " + result.record_id + ".", "ok");
              await loadProjects();
            } catch (error) {
              notice(startStatus, "Attempt was not started: " + errorText(error) +
                (error.status === 409 ? " Refresh the project view and review again." : ""), "error");
              setBusy(start, false);
            }
          });
        }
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
    if (canEdit) {
      for (const gate of gates.filter((item) => item.requires_decision
          && item.status === "pending" && item.revision_current)) {
        details.append(projectDecisionForm(project, row, gate));
      }
      details.append(projectApprovalRequestForm(project, row));
    }
    details.append(make("h3", {text: "Evidence"}));
    const evidence = row.evidence || {};
    details.append(table(["Class", "Reference", "Status", "Freshness"],
      [...(evidence.verified || []).map((item) => ["Current journal record", item.reference,
        "Current", item.freshness]), ...(evidence.pending || []).map((item) => ["Pending", item.reference,
        item.status, item.freshness])]));
    if (canEdit) details.append(projectEvidenceForm(project, row));
    if (localWrites) {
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

function projectIntentRevisionForm(project, intent) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Revise project intent"}));
  section.append(make("p", {class: "muted", text: "Creates a new immutable revision on the canonical journal. Queued work bound to the old revision becomes stale. Terminal intents cannot be revised."}));
  const form = make("div", {class: "form-grid"});
  const outcomeId = "revision-outcome-" + crypto.randomUUID();
  const outcomeLabel = make("label", {for: outcomeId, text: "Requested outcome"});
  const outcome = make("textarea", {id: outcomeId, maxlength: "4000", required: "required"});
  outcome.value = intent.requested_outcome || "";
  const criteriaId = "revision-criteria-" + crypto.randomUUID();
  const criteriaLabel = make("label", {for: criteriaId, text: "Success criteria (one per line)"});
  const criteria = make("textarea", {id: criteriaId, maxlength: "10000"});
  criteria.value = (intent.criteria || []).join("\n");
  const reasonId = "revision-reason-" + crypto.randomUUID();
  const reasonLabel = make("label", {for: reasonId, text: "Reason for revision"});
  const reason = make("input", {id: reasonId, type: "text", maxlength: "300", required: "required"});
  const review = make("button", {type: "button", class: "secondary", text: "Review intent revision"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const preview = make("div", {});
  form.append(outcomeLabel, outcome, criteriaLabel, criteria,
    reasonLabel, reason, review, status, preview);
  section.append(form);
  review.addEventListener("click", () => {
    if (!outcome.reportValidity() || !reason.reportValidity()) return;
    const criteriaRows = criteria.value.split("\n").map((value) => value.trim()).filter(Boolean);
    if (criteriaRows.length > 32 || criteriaRows.some((value) => value.length > 300)
        || new Set(criteriaRows).size !== criteriaRows.length) {
      notice(status, "Criteria must be unique, with at most 32 lines of 300 characters each.", "error");
      return;
    }
    const request = {
      project_id: project.project_id, intent_id: intent.intent_id,
      expected_revision: intent.revision,
      requested_outcome: outcome.value.trim(), criteria: criteriaRows,
      reason: reason.value.trim(),
      idempotency_key: "console-revise-" + crypto.randomUUID(),
    };
    clear(preview);
    const facts = document.createElement("div");
    factGrid(facts, [["Project", project.name + " (" + project.project_id + ")"],
      ["Intent", intent.intent_id], ["Current revision", intent.revision],
      ["Current revision hash", intent.revision_hash],
      ["Journal cursor", intent.cursor],
      ["Current outcome", intent.requested_outcome],
      ["Revised outcome", request.requested_outcome],
      ["Current criteria", intent.criteria || []],
      ["Revised criteria", request.criteria], ["Reason", request.reason],
      ["Queued work", "Items on the old revision will be marked stale"]]);
    const confirm = make("button", {type: "button", text: "Append reviewed revision"});
    preview.append(facts, confirm);
    notice(status, "Review the complete revision and its stale-work effect before appending.", "info");
    confirm.addEventListener("click", async () => {
      if (!window.confirm("Append revision " + (intent.revision + 1) +
          " for " + intent.intent_id + " to the canonical journal?")) return;
      setBusy(confirm, true, "Revising…");
      try {
        const result = await api("/api/intent/revise", null,
          {method: "POST", body: request});
        const message = result.duplicate
          ? "The identical revision request was already recorded at journal record " + result.record_id + "."
          : "Revision " + result.revision + " recorded at journal record " +
            result.record_id + ". Staled queued work: " +
            (result.stale_work.length ? result.stale_work.join(", ") : "none") + ".";
        notice(status, message, "ok");
        await loadProjects();
      } catch (error) {
        notice(status, "Intent revision was not confirmed: " + errorText(error) +
          (error.status === 409 ? " Refresh and review the current revision." : ""), "error");
        setBusy(confirm, false);
      }
    });
  });
  return section;
}

function projectIntentForm(project) {
  const section = make("details", {class: "card"});
  section.append(make("summary", {text: "Add a goal"}));
  section.open = Boolean(goalDrafts.get(project.project_id)?.outcome || goalDrafts.get(project.project_id)?.criteria);
  section.append(make("p", {class: "muted", text: "A new intent is submitted to this repository's canonical outcomes journal, then linked to this project. If the link step is interrupted, retry the same reviewed request or link the visible standalone intent."}));
  const form = make("div", {class: "form-grid"});
  const outcomeId = "intent-outcome-" + crypto.randomUUID();
  const outcomeLabel = make("label", {for: outcomeId, text: "What would you like to achieve?"});
  const outcome = make("textarea", {id: outcomeId, maxlength: "4000", required: "required"});
  const criteriaId = "intent-criteria-" + crypto.randomUUID();
  const criteriaLabel = make("label", {for: criteriaId, text: "Success criteria (one per line, optional)"});
  const criteria = make("textarea", {id: criteriaId, maxlength: "10000"});
  const draft = goalDrafts.get(project.project_id);
  if (draft) {
    outcome.value = draft.outcome;
    criteria.value = draft.criteria;
  }
  let reviewed = draft?.reviewed;
  const review = make("button", {type: "button", class: "secondary", text: "Review intent"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const preview = make("div", {});
  function saveDraft() {
    goalDrafts.set(project.project_id, {outcome: outcome.value, criteria: criteria.value, reviewed});
  }
  for (const control of [outcome, criteria]) {
    control.addEventListener("input", () => {
      reviewed = undefined;
      saveDraft();
      clear(preview);
      notice(status, "", "info");
    });
  }
  form.append(outcomeLabel, outcome, criteriaLabel, criteria, review, status, preview);
  section.append(form);
  review.addEventListener("click", () => {
    if (!outcome.reportValidity()) return;
    if (!outcome.value.trim()) {
      notice(status, "Describe the outcome before reviewing this goal.", "error");
      outcome.focus();
      return;
    }
    const criteriaRows = criteria.value.split("\n").map((value) => value.trim()).filter(Boolean);
    if (criteriaRows.length > 32 || criteriaRows.some((value) => value.length > 300)
        || new Set(criteriaRows).size !== criteriaRows.length) {
      notice(status, "Criteria must be unique, with at most 32 lines of 300 characters each.", "error");
      return;
    }
    const request = reviewed || {
      project_id: project.project_id,
      intent_id: "console-intent-" + crypto.randomUUID(),
      requested_outcome: outcome.value.trim(), criteria: criteriaRows,
      submit_key: "console-submit-" + crypto.randomUUID(),
      link_key: "console-link-" + crypto.randomUUID(),
    };
    reviewed = request;
    saveDraft();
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
      outcome.disabled = criteria.disabled = review.disabled = true;
      try {
        const result = await api("/api/intent/create", null,
          {method: "POST", body: request});
        notice(status, "Intent created and linked. Journal records: " +
          result.submit_record_id + ", " + result.link_record_id + ".", "ok");
        clear(preview);
        outcome.value = "";
        criteria.value = "";
        if (goalDrafts.get(project.project_id)?.reviewed === request) goalDrafts.delete(project.project_id);
        focusedProject = project.project_id;
        await loadProjects({createdGoal: result.intent_id || request.intent_id, createdProject: project.project_id});
      } catch (error) {
        notice(status, "Intent operation needs attention: " + errorText(error) +
          (error.status === 503 ? " The intent may already exist; refresh and retry the same request or link the standalone intent." : ""), "error");
        setBusy(confirm, false);
      } finally {
        outcome.disabled = criteria.disabled = review.disabled = false;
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
  const choice = make("select", {id: choiceId, required: "required"});
  choice.append(make("option", {value: "", text: "Choose a decision"}),
    make("option", {value: "approved", text: "Approve"}),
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
    if (!choice.reportValidity() || !detail.reportValidity()) return;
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

function projectApprovalRequestForm(project, intent) {
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Request approval"}));
  section.append(make("p", {class: "muted", text: "This creates a required gate on the exact current intent revision. It does not approve the action; a later decision still needs the gate-specific TTY confirmation."}));
  const form = make("div", {class: "form-grid"});
  const field = (labelText, tag, options = {}) => {
    const id = "approval-request-" + crypto.randomUUID();
    const label = make("label", {for: id, text: labelText});
    const control = make(tag, {id, ...options});
    form.append(label, control);
    return control;
  };
  const gateId = field("Gate ID", "input", {maxlength: "128", required: "required"});
  gateId.value = "gate-console-" + crypto.randomUUID();
  const target = field("Approval target", "input", {maxlength: "128", required: "required"});
  const actionDigest = field("Action digest or stable reference", "input",
    {maxlength: "128", required: "required"});
  const expectedBase = field("Expected base", "input", {maxlength: "128", required: "required"});
  const policy = field("Policy version", "input", {maxlength: "128", required: "required"});
  policy.value = "project-operator.v1";
  const refs = field("Current validation evidence references (one per line, required)",
    "textarea", {maxlength: "4096", rows: "3", required: "required"});
  const detail = field("Approval request detail", "textarea",
    {maxlength: "4000", required: "required", rows: "3"});
  const review = make("button", {type: "button", class: "secondary",
    text: "Review approval request"});
  const status = make("div", {class: "notice", "aria-live": "polite"});
  const preview = make("div", {});
  form.append(review, status, preview);
  section.append(form);
  review.addEventListener("click", () => {
    if (!gateId.reportValidity() || !target.reportValidity()
        || !actionDigest.reportValidity() || !expectedBase.reportValidity()
        || !policy.reportValidity() || !refs.reportValidity()
        || !detail.reportValidity()) return;
    const evidenceRefs = refs.value.split("\n").map((value) => value.trim()).filter(Boolean);
    if (evidenceRefs.length < 1 || evidenceRefs.length > 32
        || new Set(evidenceRefs).size !== evidenceRefs.length
        || evidenceRefs.some((ref) => !/^[A-Za-z0-9][A-Za-z0-9._/@{}~^-]{0,127}$/.test(ref))) {
      notice(status, "Provide 1-32 unique validation evidence references using valid characters.", "error");
      return;
    }
    const request = {
      project_id: project.project_id, intent_id: intent.intent_id,
      gate_id: gateId.value.trim(), revision_hash: intent.revision_hash,
      target: target.value.trim(), action_digest: actionDigest.value.trim(),
      expected_base: expectedBase.value.trim() || null,
      policy_version: policy.value.trim(), evidence_refs: evidenceRefs,
      detail: detail.value.trim(), idempotency_key: "console-approval-" + crypto.randomUUID(),
    };
    clear(preview);
    const facts = document.createElement("div");
    factGrid(facts, [["Project", project.name + " (" + project.project_id + ")"],
      ["Intent", intent.requested_outcome || intent.intent_id],
      ["Revision", request.revision_hash], ["Required gate", request.gate_id],
      ["Target", request.target], ["Action digest/reference", request.action_digest],
      ["Expected base", request.expected_base], ["Policy", request.policy_version],
      ["Evidence", request.evidence_refs], ["Detail", request.detail]]);
    const confirm = make("button", {type: "button", text: "Create required gate"});
    preview.append(facts, confirm);
    notice(status, "Review the exact gate context. Creating this request does not approve it.", "info");
    confirm.addEventListener("click", async () => {
      if (!window.confirm("Append required gate " + request.gate_id +
          " to the current intent revision? A later decision requires exact terminal confirmation.")) return;
      setBusy(confirm, true, "Recording gate…");
      try {
        const result = await api("/api/approval/request", null,
          {method: "POST", body: request});
        notice(status, "Required gate " + result.gate_id +
          " recorded at journal record " + result.record_id + ".", "ok");
        await loadProjects();
      } catch (error) {
        notice(status, "Approval request was not recorded: " + errorText(error) +
          (error.status === 409 ? " Refresh and review the current revision." : ""), "error");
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
  const descriptionId = "work-description-" + crypto.randomUUID();
  const descriptionLabel = make("label", {for: descriptionId, text: "Scope and expected delivery (optional)"});
  const description = make("textarea", {id: descriptionId, maxlength: "4000", rows: "3"});
  const kindId = "work-kind-" + crypto.randomUUID();
  const kindLabel = make("label", {for: kindId, text: "Work kind"});
  const kind = make("select", {id: kindId});
  for (const value of ["task", "research", "milestone", "review", "testing", "planning"]) {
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
  form.append(titleLabel, title, descriptionLabel, description, kindLabel, kind, linkLabel, linkSelect,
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
      description: description.value.trim(),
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
      ["Scope and expected delivery", request.description || "none"],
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

let focusedProject = "";
let projectLoad = 0;
const goalDrafts = new Map();
const resumeCursors = new Map();
const closedGoalStates = new Set(["satisfied", "partial", "failed", "cancelled"]);

function resumeCursor(key) {
  if (resumeCursors.has(key)) return resumeCursors.get(key);
  try {
    const stored = sessionStorage.getItem("ozagia.resume:" + key);
    const value = Number(stored);
    if (stored !== null && Number.isSafeInteger(value) && value >= 0) return value;
  } catch (error) {
    // The in-page checkpoint still works when browser storage is disabled.
  }
}

function saveResumeCursor(key, value) {
  resumeCursors.set(key, value);
  try {
    sessionStorage.setItem("ozagia.resume:" + key, String(value));
  } catch (error) {
    // Keep the checkpoint in memory if browser storage is unavailable.
  }
}

function goalNeedsAttention(row) {
  return Boolean(row.blocker || row.pending_decision || (row.evidence || {}).pending?.length);
}

function applyGoalFilters() {
  const text = $("goal-search").value.trim().toLowerCase();
  const filter = $("goal-filter").value;
  let shown = 0;
  for (const card of $("projects-content").children) {
    const visibility = new Map();
    for (const goal of card.querySelectorAll("[data-goal-id]")) {
      const closed = closedGoalStates.has(goal.dataset.goalState);
      const matches = filter === "all" || (filter === "active" && !closed) ||
        (filter === "terminal" && closed) || (filter === "attention" && goal.dataset.goalAttention === "true");
      goal.hidden = !matches || !(goal.dataset.goalTitle + " " + goal.dataset.goalId).toLowerCase().includes(text);
      visibility.set(goal.dataset.goalId, !goal.hidden);
      if (!goal.hidden && !card.hidden) shown++;
    }
    for (const row of card.querySelectorAll("[data-goal-index-id]")) {
      row.hidden = !visibility.get(row.dataset.goalIndexId);
    }
  }
  $("goal-count").textContent = shown + (shown === 1 ? " goal shown" : " goals shown");
}

function openGoal(projectId, intentId) {
  const card = showProjects(projectId);
  const goal = card && [...card.querySelectorAll("[data-goal-id]")].find((item) => item.dataset.goalId === intentId);
  if (!goal) return;
  if (goal.hidden) {
    $("goal-search").value = "";
    $("goal-filter").value = "all";
    applyGoalFilters();
  }
  const group = goal.parentElement.closest("details");
  if (group) group.open = true;
  goal.open = true;
  goal.querySelector("summary").focus();
}

function showProjects(projectId) {
  const cards = [...$("projects-content").children];
  const selected = cards.find((card) => card.id === "project-card-" + projectId);
  focusedProject = selected ? projectId : "";
  for (const card of cards) card.hidden = Boolean(selected && card !== selected);
  $("project-show-all").hidden = !selected;
  applyGoalFilters();
  return selected;
}

async function loadProjects({createdGoal, createdProject} = {}) {
  const load = ++projectLoad;
  const button = $("projects-refresh");
  setBusy(button, true);
  notice($("projects-notice"), "Reading registered project journals…", "info");
  try {
    const data = await api("/api/projects");
    if (load !== projectLoad) return;
    let registry;
    let registryProblem;
    if (data.local_writes) {
      try {
        registry = await api("/api/project-registry");
      } catch (adminError) {
        if (adminError.status !== 403) registryProblem = errorText(adminError);
      }
    }
    if (load !== projectLoad) return;
    const target = $("projects-content");
    const openGoals = new Set([...target.querySelectorAll("[data-goal-id][open]")].map((goal) =>
      goal.closest("[id^='project-card-']").id + ":" + goal.dataset.goalId));
    clear(target);
    clear($("projects-summary"));
    if (registry && data.local_writes) projectAdminForm(registry);
    else notice($("project-admin"), registryProblem && "Project administration is unavailable: " + registryProblem, "warn");
    populateProjectNavigation(data.projects || []);
    if (!data.projects || !data.projects.length) {
      showProjects("");
      notice($("projects-notice"), data.local_writes
        ? "No active projects are registered. Use ozagia project add or start with a --project override."
        : "No active projects are registered in this read-only workspace.", "warn");
      return;
    }
    notice($("projects-notice"), data.local_writes
      ? "Loaded " + data.project_count + " registered project(s). Project and work changes are journaled."
      : "Read-only workspace. Open a loopback console to make reviewed changes.", "info");
    $("projects-summary").append(projectPortfolioSummary(data));
    for (const entry of data.projects) {
      const project = entry.project || {};
      const card = make("section", {class: "card",
        id: "project-card-" + project.project_id, tabindex: "-1"});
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
      const sourceDetails = make("details", {});
      sourceDetails.append(make("summary", {text: "Repository and journal details"}), facts);
      card.append(sourceDetails);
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
        if (data.local_writes) card.append(projectIntentForm(project));
        card.append(make("h3", {text: "Recent activity"}));
        card.append(projectActivityTable(entry.linked_intents || []));
        card.append(make("h3", {text: "Project work"}));
        card.append(projectIntentTable(entry.linked_intents || [], project));
        card.append(projectIntentDetails(entry.linked_intents || [], project, data.local_writes));
        const standalone = make("details", {class: "card"});
        standalone.append(make("summary", {text: "Standalone work (not linked to this project) · " +
          (entry.standalone_intents || []).length}));
        standalone.append(projectIntentTable(entry.standalone_intents || [], project));
        standalone.append(projectIntentDetails(entry.standalone_intents || [], project, data.local_writes));
        card.append(standalone);
        if (source.journal_state === "current"
            && !(entry.linked_intents || []).length
            && !(entry.standalone_intents || []).length) {
          card.append(noticeElement("This outcomes journal has no project-linked or standalone intents."));
        }
        const omitted = entry.omitted || {};
        if (omitted.intents || omitted.scan_truncated || omitted.gap
            || (entry.linked_intents || []).some((row) => row.events_truncated)
            || (entry.standalone_intents || []).some((row) => row.events_truncated)
            || (entry.linked_intents || []).some((row) => row.dependency_candidates_truncated)
            || (entry.standalone_intents || []).some((row) => row.dependency_candidates_truncated)) {
          const boundedIntents = [
            ...(entry.linked_intents || []), ...(entry.standalone_intents || []),
          ].filter((row) => row.events_truncated
            || row.dependency_candidates_truncated)
            .map((row) => ({
              intent_id: row.intent_id,
              requested_outcome: row.requested_outcome,
              source_cursor: row.source_cursor,
              recent_events_truncated: row.events_truncated,
              current_revision_work_total: row.current_revision_work_total,
              work_summary: row.work_summary,
              current_revision_work_omitted: row.current_revision_work_omitted,
            }));
          card.append(noticeElement("The project view bounds event history and current work candidates. Open an intent's details for its coverage and projection diagnostics for the affected rows before treating this view as complete."));
          card.append(detailsJson("Projection diagnostics", {
            source_omissions: omitted, bounded_intents: boundedIntents,
          }));
        }
      }
      target.append(card);
      for (const goal of card.querySelectorAll("[data-goal-id]")) {
        if (openGoals.has(card.id + ":" + goal.dataset.goalId)) {
          goal.open = true;
          const group = goal.parentElement.closest("details");
          if (group) group.open = true;
        }
      }
    }
    showProjects(focusedProject);
    if (createdGoal) {
      openGoal(createdProject, createdGoal);
      notice($("projects-notice"), "Goal created and linked: " + createdGoal, "ok");
    }
  } catch (error) {
    if (load === projectLoad) notice($("projects-notice"), "Refresh failed; any displayed snapshot may be stale. " + errorText(error), "error");
  } finally {
    if (load === projectLoad) setBusy(button, false);
  }
}

function noticeElement(message) {
  return make("div", {class: "notice warn", text: message});
}

function projectPortfolioSummary(data) {
  const entries = data.projects || [];
  const states = entries.map((entry) => (entry.source || {}).journal_state);
  const linked = entries.flatMap((entry) => entry.linked_intents || []);
  const currentWork = linked.flatMap((intent) => intent.current_revision_work || []);
  const activeWork = currentWork.filter((item) =>
    ["queued", "running", "waiting"].includes(item.state));
  const verifiedEvidence = linked.reduce((count, intent) =>
    count + ((intent.evidence || {}).verified || []).length, 0);
  const pendingEvidence = linked.reduce((count, intent) =>
    count + ((intent.evidence || {}).pending || []).length, 0);
  const truncatedLinkedIntents = linked.filter((intent) =>
    intent.events_truncated || intent.dependency_candidates_truncated).length;
  const incomplete = entries.filter((entry) => {
    const omitted = entry.omitted || {};
    const source = entry.source || {};
    return Boolean(entry.error || entry.stale_snapshot || source.stale_snapshot
      || source.journal_state !== "current" || source.tail_truncated
      || omitted.intents || omitted.scan_truncated
      || omitted.gap || [
        ...(entry.linked_intents || []), ...(entry.standalone_intents || []),
      ].some((intent) =>
        intent.events_truncated || intent.dependency_candidates_truncated));
  }).length;
  const omittedIntents = entries.reduce((count, entry) =>
    count + Number((entry.omitted || {}).intents || 0), 0);
  const facts = [
    ["Registered projects", entries.length],
    ["Journals present", states.filter((state) => state === "current").length],
    ["Journals missing", states.filter((state) => state === "absent").length],
    ["Sources unavailable", entries.filter((entry) => entry.error
      || (entry.source || {}).journal_state === "unavailable").length],
    ["Torn journals", entries.filter((entry) =>
      (entry.source || {}).tail_truncated).length],
    ["Stale snapshots", entries.filter((entry) => entry.stale_snapshot
      || (entry.source || {}).stale_snapshot).length],
    ["Sources with incomplete or uncertain coverage", incomplete],
    ["Intent rows omitted by bounds", omittedIntents],
    ["Linked intent projections with truncated events or work", truncatedLinkedIntents],
    ["Project-linked intents", linked.length],
    ["Active current-revision work", activeWork.length],
    ["Pending decisions", linked.filter((intent) => intent.pending_decision).length],
    ["Blocked intents", linked.filter((intent) => intent.blocker).length],
    ["Current journal evidence refs", verifiedEvidence],
    ["Pending evidence refs", pendingEvidence],
  ];
  const section = make("section", {class: "card"});
  section.append(make("h3", {text: "Project overview"}));
  const grid = document.createElement("dl");
  grid.className = "grid";
  for (const [label, value] of facts) {
    grid.append(make("dt", {text: label}), make("dd", {text: value}));
  }
  section.append(grid);
  section.append(make("p", {class: "muted", text: "Counts use project-linked intents from bounded per-project journal snapshots. Standalone intents are excluded. Check each source's warnings when coverage is incomplete or uncertain. Journal cursors are local to each project and are not globally ordered."}));
  section.append(make("h3", {text: "Active work across projects"}));
  const workRows = entries.flatMap((entry) => {
    const project = entry.project || {};
    return (entry.linked_intents || []).flatMap((intent) =>
      (intent.current_revision_work || [])
        .filter((item) => ["queued", "running", "waiting"].includes(item.state))
        .map((item) => ({
          project: project.name || project.project_id,
          project_id: project.project_id,
          intent_id: intent.intent_id,
          work: item.title || item.work_id,
          state: item.state,
          intent: intent.requested_outcome || intent.intent_id,
          dependencies: item.dependencies_ready === false
            ? "Blocked by " + ((item.blocked_by || []).join(", ") || "unfinished dependencies")
            : (item.depends_on || []).length ? "Ready; " + item.depends_on.length + " dependency item(s)"
              : "None",
          cursor: intent.source_cursor,
        })));
  }).sort((a, b) => a.project.localeCompare(b.project)
    || a.state.localeCompare(b.state) || a.work.localeCompare(b.work));
  if (workRows.length) {
    section.append(table(["Project", "Work", "State", "Intent", "Dependencies", "Journal cursor"],
      workRows.map((row) => {
        const goal = make("button", {type: "button", class: "secondary", text: row.intent});
        goal.addEventListener("click", () => openGoal(row.project_id, row.intent_id));
        return [row.project + " (" + row.project_id + ")", row.work,
          row.state, goal, row.dependencies, row.cursor];
      })));
  } else {
    section.append(noticeElement("No queued, running, or waiting work is linked to a registered project."));
  }
  if (linked.some((intent) => intent.dependency_candidates_truncated)) {
    section.append(noticeElement("Some linked intents have more current-revision work or dependency candidates than this view lists. Review the affected project cards before treating this queue as complete."));
  }
  section.append(make("h3", {text: "Project items needing review"}));
  const attentionRows = entries.flatMap((entry) => {
    const project = entry.project || {};
    return (entry.linked_intents || []).flatMap((intent) => {
      const base = {
        projectId: project.project_id, intentId: intent.intent_id,
        project: (project.name || project.project_id) + " (" + project.project_id + ")",
        intent: intent.requested_outcome || intent.intent_id,
        cursor: intent.source_cursor,
      };
      const rows = [];
      if (intent.blocker) {
        rows.push({...base, kind: "Blocked intent",
          detail: intent.blocker.summary || intent.blocker.reason || intent.blocker.kind});
      }
      if (intent.pending_decision) {
        rows.push({...base, kind: "Pending decision",
          detail: intent.pending_decision.label || intent.pending_decision.gate_id});
      }
      for (const item of (intent.evidence || {}).pending || []) {
        rows.push({...base, kind: "Pending evidence",
          detail: item.reference || item.status || "Evidence claim needs review"});
      }
      return rows;
    });
  }).sort((a, b) => a.project.localeCompare(b.project)
    || a.kind.localeCompare(b.kind) || a.intent.localeCompare(b.intent));
  if (attentionRows.length) {
    section.append(table(["Project", "Review item", "Intent", "Detail", "Journal cursor"],
      attentionRows.map((row) => {
        const action = make("button", {type: "button", class: "secondary", text: row.intent});
        action.addEventListener("click", () => openGoal(row.projectId, row.intentId));
        return [row.project, row.kind, action, row.detail, row.cursor];
      })));
  } else {
    section.append(noticeElement("No linked project blockers, pending decisions, or pending evidence claims are reported."));
  }
  return section;
}

function populateProjectNavigation(projects) {
  const select = $("project-jump");
  const selected = select.value;
  clear(select);
  select.append(make("option", {value: "", text: "Choose a registered project"}));
  for (const entry of projects) {
    const project = entry.project || {};
    if (project.project_id) {
      select.append(make("option", {value: project.project_id,
        text: project.name || project.project_id}));
    }
  }
  select.value = [...select.options].some((option) => option.value === selected) ? selected : "";
  $("project-jump-button").disabled = !select.value;
}

/* ---------------- tabs ---------------- */
let liveRequest = false;
let liveSignature = "";
let liveProjectList = false;
let preferredLiveProject = "";
function liveVisible() {
  return !document.hidden && $("panel-live-runs").classList.contains("active");
}
function liveGoalLink(projectId, intentId, title) {
  const project = $("project-card-" + projectId);
  if (!project || ![...project.querySelectorAll("[data-goal-id]")].some((goal) => goal.dataset.goalId === intentId)) {
    return title;
  }
  const button = make("button", {type: "button", class: "secondary", text: title});
  button.addEventListener("click", () => {
    activate("projects");
    openGoal(projectId, intentId);
  });
  return button;
}
async function loadLiveRuns(reloadProjects = false) {
  if (!liveVisible() || liveRequest) return;
  liveRequest = true;
  const selector = $("live-runs-project");
  const status = $("live-runs-status");
  const content = $("live-runs-content");
  let requestedLiveProject = selector.value;
  const requestedPreference = preferredLiveProject;
  const duration = (ms) => Number.isFinite(ms) ? (ms / 1000).toFixed(1) + " s" : "—";
  try {
    if (!liveProjectList || reloadProjects || preferredLiveProject) {
      const {projects} = await api("/api/runner-activity");
      const prior = preferredLiveProject || selector.value;
      selector.replaceChildren(...projects.map((p) => make("option", {value: p.id, text: p.name})));
      if (projects.some((p) => p.id === prior)) selector.value = prior;
      preferredLiveProject = "";
      liveProjectList = true;
    }
    const selected = requestedLiveProject = selector.value;
    if (!selected) {
      status.textContent = "No projects registered. Add the runner’s project and journal in Projects.";
      content.replaceChildren();
      liveSignature = "";
      return;
    }
    const snapshot = await api("/api/runner-activity", {project_id: selected});
    if (selector.value !== selected || !liveVisible()) return;
    const signature = JSON.stringify([selected, snapshot]);
    const outcomes = snapshot.outcomes_attempts || [];
    const activeOutcomes = outcomes.filter((a) => a.state === "running" || a.state === "queued").length;
    const finished = snapshot.runs.length > 0 && !snapshot.runs_omitted && snapshot.runs.every((run) =>
      run.last_status === "complete" && run.work.length && !run.work_omitted &&
      run.work.every((item) => item.state === "completed") &&
      !run.attempts.some((attempt) => attempt.finished_at == null));
    const summary = finished ? (activeOutcomes ? "Dedicated runs complete." : "Run complete. No active work recorded.")
      : snapshot.controller === "not observable from this server"
        ? "Showing recorded activity. This hosted console cannot check the controller process directly."
        : "Controller: " + snapshot.controller + ".";
    const message = summary + (activeOutcomes ? " " + activeOutcomes + " active Outcomes attempts shown." : "") +
      " Journal cursor " + snapshot.cursor + ".";
    if (status.textContent !== message) status.textContent = message;
    if (signature === liveSignature) return;
    liveSignature = signature;
    content.replaceChildren();
    if (!snapshot.runs.length) content.append(make("p", {text: "No approved unattended runs in this journal."}));
    if (snapshot.runs_omitted) content.append(make("p", {text: snapshot.runs_omitted + " earlier runs omitted."}));
    for (const run of snapshot.runs) {
      const card = make("section", {class: "card"});
      card.append(make("h3", {}, liveGoalLink(selected, run.intent_id, run.title)));
      const slots = run.inference_slots == null ? "Slot limits not recorded in this older journal."
        : run.inference_slots + " inference · " + run.verifier_slots + " verifier slots";
      const lastStatus = run.last_status ? "Last runner status: " + run.last_status + " (" +
        new Date(run.last_status_at).toLocaleString() + ")" : "";
      card.append(make("p", {text: [slots, run.paused ? "Operator paused" : "", lastStatus].filter(Boolean).join(" · ")}));
      card.append(table(["Task", "State", "Blocked by"], run.work.map((w) => [w.title, w.state, w.blocked_by.join(", ") || "—"])));
      if (run.work_omitted) card.append(make("p", {text: run.work_omitted + " work items omitted."}));
      card.append(make("h4", {text: "Attempt activity"}));
      card.append(table(["Task", "Attempt", "Phase", "Inference slot", "Verifier queue", "Verification", "Task elapsed", "Result detail"],
        run.attempts.map((a) => [a.title, a.attempt_id + " (gen " + a.generation + ")", a.phase,
          duration(a.timing.inference_slot_ms), duration(a.timing.verification_wait_ms), duration(a.timing.verification_ms),
          duration(a.timing.task_elapsed_ms), a.detail || "—"])));
      if (run.attempts_omitted) card.append(make("p", {text: run.attempts_omitted + " earlier attempts omitted."}));
      content.append(card);
    }
    if (outcomes.length) {
      const card = make("section", {class: "card"});
      card.append(make("h3", {text: "Outcomes activity"}));
      card.append(make("p", {text: "Recorded attempt states; worker liveness and independent verification are not inferred."}));
      card.append(table(["Intent", "Work", "Attempt", "State", "Result detail"], outcomes.map((a) => [
        liveGoalLink(selected, a.intent_id, a.intent_title), a.title, a.attempt_id,
        (a.outcome || a.state) + (a.revision_current ? "" : " (prior revision)"), a.detail || "—",
      ])));
      if (snapshot.outcomes_attempts_omitted) card.append(make("p", {
        text: snapshot.outcomes_attempts_omitted + " Outcomes attempts omitted.",
      }));
      content.append(card);
    }
  } catch (error) {
    status.textContent = "Live activity unavailable; any displayed snapshot may be stale. " + errorText(error);
  } finally {
    liveRequest = false;
    if (selector.value !== requestedLiveProject ||
        (preferredLiveProject && preferredLiveProject !== requestedPreference)) loadLiveRuns();
  }
}
$("live-runs-project").addEventListener("change", () => {
  $("live-runs-content").replaceChildren();
  $("live-runs-status").textContent = "Reading runner activity…";
  liveSignature = "";
  loadLiveRuns();
});
$("live-runs-refresh").addEventListener("click", () => loadLiveRuns(true));
document.addEventListener("visibilitychange", () => loadLiveRuns());
window.setInterval(() => loadLiveRuns(), 5000);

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
  if (tab === "live-runs") loadLiveRuns(true);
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
$("goal-search").addEventListener("input", applyGoalFilters);
$("goal-search").addEventListener("keydown", (event) => {
  if (event.key === "Escape" && event.currentTarget.value) {
    event.preventDefault();
    event.currentTarget.value = "";
    applyGoalFilters();
  }
});
$("goal-filter").addEventListener("change", applyGoalFilters);
document.addEventListener("keydown", (event) => {
  if (event.key !== "/" || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey ||
      event.isComposing || event.target.closest("input, textarea, select, [contenteditable]")) return;
  event.preventDefault();
  activate("projects");
  $("goal-search").focus();
});
$("project-jump").addEventListener("change", () => {
  $("project-jump-button").disabled = !$("project-jump").value;
});
$("project-jump-button").addEventListener("click", () => {
  const card = showProjects($("project-jump").value);
  if (!card) return;
  card.scrollIntoView({behavior: "smooth", block: "start"});
  card.focus({preventScroll: true});
});
$("project-show-all").addEventListener("click", () => {
  showProjects("");
  $("project-jump").focus();
});
$("status-refresh").addEventListener("click", loadStatus);
$("worktree-load").addEventListener("click", loadWorktree);
$("testing-load").addEventListener("click", loadTesting);
$("research-load").addEventListener("click", loadResearch);
$("actions-preview").addEventListener("click", previewAction);
$("graph-aperture").addEventListener("change", loadGraphView);
activate("projects");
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
    parser.add_argument("--public-read-only", action="store_true",
                        help="allow unauthenticated remote reads; all writes remain disabled")
    parser.add_argument("--runner-proxy", metavar="IP|HOSTNAME",
                        help="grant runner activity to one SSO-enforcing direct proxy peer and hostname")
    parser.add_argument("--runner-project", action="append", default=[], metavar="ID|NAME|ROOT|STATE_DIR",
                        help="register a journal only for authenticated Live Runs, not general project views")
    parser.add_argument(
        "--project", action="append", default=[], metavar="ID|NAME|ROOT[|STATE_DIR]",
        help="override projects for this console process (repeatable); "
             "STATE_DIR is optional and relative paths are rooted at ROOT")
    signin = parser.add_argument_group(
        "named sign-in", "OpenID Connect sign-in with per-project roles from "
        "`ozagia access`. The client secret is read from "
        "OZAGIA_OIDC_CLIENT_SECRET or --oidc-client-secret-file.")
    signin.add_argument("--oidc-issuer", metavar="URL", default=None,
                        help="OpenID Connect issuer, e.g. https://auth.example.org/application/o/ozagia/")
    signin.add_argument("--oidc-client-id", metavar="ID", default=None)
    signin.add_argument("--oidc-client-secret-file", metavar="PATH", default=None)
    signin.add_argument("--public-url", metavar="URL", default=None,
                        help="the site's public origin; the redirect URI is <URL>/auth/callback")
    signin.add_argument("--allow-remote-writes", action="store_true",
                        help="accept writes from signed-in principals on a non-loopback bind "
                             "(requires --oidc-issuer; roles still apply)")
    parser.add_argument(
        "--auto-decide-interval", type=int, metavar="SECONDS", default=None,
        help="let the gate policy decide pending gates whose automatic-v1 conditions hold, "
             "checking every SECONDS (at least 15). Off by default. Needs a console that accepts "
             "writes: a local token console, or --oidc-issuer with --allow-remote-writes")
    parser.add_argument(
        "--agent-service", metavar="PATH", default=None,
        help="the owner's agent service socket. The Run lens uses it on request and never starts it; "
             "refused with --public-read-only")
    parser.add_argument(
        "--ui", choices=UI_CHOICES, default=DEFAULT_UI,
        help="site served at / (default: classic). 'next' serves the new site "
             "built from web/; /classic always serves the classic console")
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


def _oidc_client(args: argparse.Namespace) -> Any:
    """Build and discover the OpenID Connect client, or None without --oidc-issuer."""
    if not args.oidc_issuer:
        if args.oidc_client_id or args.oidc_client_secret_file:
            raise ConsoleError("--oidc-client-id needs --oidc-issuer")
        return None
    from ozagia.core.oidc import OidcClient, OidcConfig, OidcError
    if not args.oidc_client_id or not args.public_url:
        raise ConsoleError("--oidc-issuer needs --oidc-client-id and --public-url")
    secret = os.environ.get("OZAGIA_OIDC_CLIENT_SECRET")
    if args.oidc_client_secret_file:
        try:
            secret = Path(args.oidc_client_secret_file).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ConsoleError(f"cannot read the client secret file: {exc}") from None
    if not secret:
        raise ConsoleError("set OZAGIA_OIDC_CLIENT_SECRET or --oidc-client-secret-file")
    issuer = urllib.parse.urlsplit(args.oidc_issuer)
    config = OidcConfig(
        issuer=args.oidc_issuer, client_id=args.oidc_client_id, client_secret=secret,
        redirect_uri=args.public_url.rstrip("/") + "/auth/callback",
        allow_loopback_http=_loopback_host(issuer.hostname or ""))
    from ozagia.core.oidc import OidcUnavailable, keep_discovering
    try:
        config.discover()
    except OidcUnavailable as exc:
        # A provider that is down at start should not take the site down:
        # serve it, refuse sign-in, and keep retrying in the background.
        print(f"warning: OpenID Connect discovery failed ({exc}); sign-in is unavailable "
              "until the identity provider answers. Retrying in the background.",
              file=sys.stderr, flush=True)
        keep_discovering(config, stop=threading.Event(), log=LOGGER)
    except OidcError as exc:
        raise ConsoleError(f"OpenID Connect discovery failed: {exc}") from None
    return OidcClient(config)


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
        outbound = ("Outbound requests go only to the OpenID Connect issuer."
                    if args.oidc_issuer else "No outbound network requests.")
        print("ozagia console: project metadata updates are local; reviewed "
              "intent, decision and work operations append to outcomes journals. No repository-file writes or model "
              f"calls. {outbound}", flush=True)
        oidc = _oidc_client(args)
        serve(root, host=args.host, port=args.port, token=args.token,
              open_browser=args.open_browser, allow_remote=args.allow_remote,
              public_read_only=args.public_read_only,
              runner_proxy=tuple(args.runner_proxy.split("|", 1)) if args.runner_proxy else None,
              runner_projects=tuple(_parse_project(value) for value in args.runner_project),
              projects=projects, manage_registry=not bool(args.project),
              ui=args.ui, oidc=oidc, public_url=args.public_url,
              allow_remote_writes=args.allow_remote_writes,
              auto_decide_interval=args.auto_decide_interval,
              agent_service=args.agent_service)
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
