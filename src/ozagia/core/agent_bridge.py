"""The console's bridge to the owner's agent service (protocol 1).

The console never starts a service. It talks to the service's Unix socket,
keeps a map of which principal started each session in the owner state
directory, and decides what each signed-in principal may see and control.
Browsers receive only the views built here, never a raw service record.

Who may start a run is set per project in the gate policy (``runs``, see
:mod:`ozagia.core.gate_policy`). The bridge enforces it:

- ``runs.start`` is the lowest role that may start or continue a run.
  System access does not stand in for it.
- ``runs.approval`` ``approver``: a start creates a request in
  :mod:`ozagia.core.run_requests` instead. An approver other than the
  requester approves it, and only then does the service receive it.
- ``runs.quota_required``: a start needs an active quota window.

The local token console is the single owner. Its runs are not governed by the
policy; it has no identity to bind a digest to.

Visibility, for one service (one workspace, one registered project):

- A session the site started belongs to its creator (issuer and subject).
- A session without a map entry, or one the owner continued from the site,
  is an owner session.
- View, continue and cancel follow one rule. Own session: contributor on the
  project. Anyone else's session, or an owner session: owner on the project
  or system access. Viewers see no session contents.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import stat
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from ozagia.config import state_path
from ozagia.core import access as core_access
from ozagia.core import attention as core_attention
from ozagia.core import gate_policy
from ozagia.core import instruction_store as core_instruction
from ozagia.core import run_requests as requests_store
from ozagia.core.outcomes.errors import OutcomeError, OutcomeNotFoundError
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.outcomes.quota import active_hard_window_ids
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.harness.agent_service import PROTOCOL, call as service_call
from ozagia.core.inference_profiles import MODEL_ROLES
from ozagia.harness.coordinator import Plan, useful_goal

LOGGER = logging.getLogger(__name__)

SCHEMA_MAP = "ozagia.agent_sessions.v1"
SCHEMA_STATUS = "ozagia.console.runs.v1"
SCHEMA_RUN = "ozagia.console.run.v1"
SCHEMA_SUBMIT = "ozagia.console.run_submit.v1"
SCHEMA_CANCEL = "ozagia.console.run_cancel.v1"
SCHEMA_PREVIEW = "ozagia.console.run_preview.v1"
SCHEMA_REQUESTS = "ozagia.console.run_requests.v1"
SCHEMA_REQUEST_CREATED = "ozagia.console.run_request_created.v1"
SCHEMA_DECISION = "ozagia.console.run_decision.v1"
SCHEMA_REQUEST_CANCEL = "ozagia.console.run_request_cancel.v1"

MAX_SESSIONS = 2_000
MAX_TURNS = 20
MAP_BYTES = 16 * 1024 * 1024
RPC_TIMEOUT_S = 2.0
LOCK_WAIT_S = requests_store.LOCK_WAIT_S
REQUEST_MAX = 8_000
TIMEOUT_DEFAULT_S = 1_800
TIMEOUT_MAX_S = 3_600
SUBMIT_LIMIT = 6
SUBMIT_WINDOW_S = 3_600
REQUEST_STORED_MAX = 4 * REQUEST_MAX  # UTF-8 bytes of the longest storable text, escapes included
MAX_PENDING_PER_REQUESTER = requests_store.MAX_PENDING_PER_REQUESTER
IDEMPOTENCY_TTL_S = 600
LIST_LIMIT = 50
RECORD_MAX_BYTES = 1024 * 1024
MESSAGE_MAX = 2_000
TITLE_MAX = 120
WORKER_LIMIT = 50
CHANGE_LIMIT = 3
POLL_S = 0.5
HEARTBEAT_S = 15.0
STREAM_MAX_S = 600.0
AUTH_RECHECK_S = 60.0
STREAMS_PER_PRINCIPAL = 4
STREAMS_PER_PRINCIPAL_UNDER_PRESSURE = 2
STREAMS_TOTAL = 32
STREAMS_RESERVED_FOR_OWNERS = 4
# Run outcomes in the inbox reuse the run list's bound and the Aware window of the attention module.
ATTENTION_RUNS = LIST_LIMIT
ATTENTION_REQUESTS = LIST_LIMIT
ATTENTION_WINDOW_MS = core_attention.AWARE_WINDOW_MS
RECORD_CACHE_MAX = LIST_LIMIT

LOCAL_ISSUER = "local"
LOCAL_SUBJECT = "local-token"
LOCAL_LABEL = "Local operator"
LOCAL_POLICY_VERSION = "local"
NOT_CONNECTED = "No agent service is connected to this console"
ROLE_TEXT = {"contributor": "contributors and above", "approver": "approvers and owners", "owner": "owners"}

_SESSION_RE = re.compile(r"[0-9a-f]{32}")
_KEY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_RECORD_RE = re.compile(r"([0-9a-f]{32})\.json")
_HASH_RE = re.compile(r"[0-9a-f]{64}")
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
# Absolute paths reach the browser only as a placeholder; lines the TUI prints for terminal use are dropped.
_PATH_RE = re.compile(r"(?<![\w.:])/(?:[^\s/]+/)+[^\s]*")
_TERMINAL_ONLY_RE = re.compile(r"Ctrl\+|Workspace:|Journal:")
# Control characters other than tab and newline, and bidirectional embedding,
# override and isolate characters. They hide or reorder text on screen, so a
# request that contains any is refused.
HIDDEN_CHARS_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")

# Message roles the TUI never shows in its transcript, and the ones its
# Project worklog hides as well.
HIDDEN_ROLES = frozenset({"Backend", "Ozagia", "Tool report", "Turn result", "Task activity"})
WORKLOG_HIDDEN_ROLES = frozenset({"Agent-reported changes"})
PLAN_ROLES = frozenset({"Plan", "Revised plan"})
ROLE_LABELS = {
    "implementation": "Implementation agent", "investigation": "Investigation agent",
    "estimate": "Estimate agent", "project-plan": "Planning agent",
    "roadmap-review": "Roadmap review agent",
}
_SUBMIT_KEYS = frozenset({"request", "session", "timeout_seconds", "idempotency_key",
                          "binding_digest", "assurance_policy_version", "webauthn", "intent_id",
                          "omit_instruction"})
_INTENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_DECIDE_KEYS = frozenset({"id", "decision", "binding_digest", "assurance_policy_version", "webauthn"})
_CANCEL_REQUEST_KEYS = frozenset({"id"})


class RunError(Exception):
    """A refusal or an unavailable service, with the HTTP status and a stable code."""

    def __init__(self, status: int, code: str, message: str, *, reason: str | None = None,
                 headers: dict[str, str] | None = None, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.reason = reason
        self.headers = dict(headers or {})
        # Structured facts for the site (for example the length of an instruction map), never secrets.
        self.details = details


@dataclass(frozen=True)
class Actor:
    """Who is asking. ``grants`` is the caller's access registry result."""

    issuer: str
    subject: str
    label: str
    grants: core_access.Grants

    def owns(self, entry: dict[str, Any] | None) -> bool:
        return (entry is not None and entry.get("issuer") is not None
                and entry.get("issuer") == self.issuer and entry.get("subject") == self.subject)

    @property
    def governed(self) -> bool:
        """Whether the run policy applies: every named principal, never the local token operator."""
        return self.issuer != LOCAL_ISSUER


def local_actor(grants: core_access.Grants = core_access.LOCAL_OPERATOR) -> Actor:
    return Actor(LOCAL_ISSUER, LOCAL_SUBJECT, LOCAL_LABEL, grants)


def may_use(actor: Actor, project_id: str, entry: dict[str, Any] | None) -> bool:
    """The one rule for view, continue and cancel (see the module docstring)."""
    if actor.owns(entry):
        return actor.grants.allows(project_id, "contributor")
    return actor.grants.system_allowed or actor.grants.allows(project_id, "owner")


def run_binding(project_id: str, session: str | None, text_sha: str, timeout: int,
                policy_version: str, instruction_digest: str | None = None,
                inference: dict[str, Any] | None = None) -> dict[str, Any]:
    """What a run start is bound to. A change to any field makes the digest stale.

    ``instruction_digest`` is the goal's confirmed instruction map. It is included only when the
    run's goal has one, so the binding of a run without a map is unchanged.
    """
    binding = {"kind": "run_start", "purpose": "start", "project_id": project_id,
               "session": session or "new", "request_sha256": text_sha, "timeout_seconds": timeout,
               "runs_policy_version": policy_version}
    if instruction_digest is not None:
        binding["instruction_digest"] = instruction_digest
    if inference is not None:
        binding["inference"] = inference
    return binding


def decision_binding(record: dict[str, Any], decision: str, project_id: str, policy_version: str) -> dict[str, Any]:
    """What an approve or reject is bound to: the decision, the request, its requester and the run it starts.

    A digest for one decision never equals the digest for the other, or the
    digest of a direct start of the same text.
    """
    run = run_binding(project_id, record["session"], record["text_sha256"], record["timeout_seconds"],
                      policy_version, instruction_digest=record.get("instruction_digest"), inference=record.get("inference"))
    return {"kind": "run_decision", "purpose": decision, "request_id": record["id"],
            "requester_key": record["requester_key"], "run": run}


def decision_digest(record: dict[str, Any], decision: str, project_id: str, policy_version: str) -> str:
    return gate_policy.digest(decision_binding(record, decision, project_id, policy_version))


def _now_ms() -> int:
    return int(time.time() * 1000)


def browser_text(value: str) -> str:
    """Text the browser may show: no terminal key hints, no workspace or journal lines, no host paths."""
    lines = []
    for line in value.splitlines():
        if _TERMINAL_ONLY_RE.search(line):
            continue
        lines.append(_PATH_RE.sub("<path>", line))
    return "\n".join(lines).strip()


def _text(value: Any, limit: int) -> str:
    return browser_text(value)[:limit] if isinstance(value, str) else ""


def _session_id(value: Any) -> str:
    if not isinstance(value, str) or not _SESSION_RE.fullmatch(value):
        raise RunError(400, "invalid_run_session", "the run ID is not valid")
    return value


def _empty_map() -> dict[str, Any]:
    return {"schema": SCHEMA_MAP, "sessions": {}, "history_floor": 0}


def _check_map(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_MAP or not isinstance(data.get("sessions"), dict):
        raise RunError(503, "session_map_unavailable", "the run ownership record has an unknown schema",
                       reason="session_map")
    for key, entry in data["sessions"].items():
        if (not isinstance(entry, dict) or entry.get("session") != key or not isinstance(entry.get("project_id"), str)
                or not isinstance(entry.get("turns"), list)):
            raise RunError(503, "session_map_unavailable", "the run ownership record is malformed",
                           reason="session_map")
    return data


def _stat_key(path: Path) -> tuple[Any, ...] | None:
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_ino, info.st_dev, info.st_size, info.st_mtime_ns)


def _read_map(path: Path) -> dict[str, Any]:
    try:
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW)
    except FileNotFoundError:
        return _empty_map()
    except OSError as exc:
        raise RunError(503, "session_map_unavailable", "the run ownership record cannot be read",
                       reason="session_map") from exc
    try:
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise RunError(503, "session_map_unavailable",
                               "the run ownership record must be a private file", reason="session_map")
            raw = handle.read(MAP_BYTES + 1)
    except OSError as exc:
        raise RunError(503, "session_map_unavailable", "the run ownership record cannot be read",
                       reason="session_map") from exc
    if len(raw) > MAP_BYTES:
        raise RunError(503, "session_map_unavailable", "the run ownership record is too large",
                       reason="session_map")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise RunError(503, "session_map_unavailable", "the run ownership record is not valid JSON",
                       reason="session_map") from exc
    return _check_map(data)


def _write_map(path: Path, data: dict[str, Any]) -> None:
    body = (json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(body) > MAP_BYTES:
        raise RunError(503, "session_map_full", "the run ownership record is full", reason="session_map")
    _write_private(path, body)


def _write_private(path: Path, body: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".agent_sessions.", suffix=".tmp", dir=path.parent)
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
    def __init__(self, data: dict[str, Any], path: Path) -> None:
        self.data = data
        self.path = path
        self.dirty = False

    def commit(self) -> None:
        self.dirty = True

    def flush(self) -> bool:
        """Write now, inside the transaction. Returns False when the write fails.

        Used once the service has accepted a run, so the caller can say whether
        its owner was recorded. The transaction does not write again.
        """
        if not self.dirty:
            return True
        self.dirty = False
        try:
            _write_map(self.path, self.data)
        except (RunError, OSError):
            LOGGER.exception("the run ownership record could not be written after a run started")
            return False
        return True


class SessionMap:
    """Session ownership, in ``<owner state>/access/agent_sessions.json``.

    Reads reuse the parsed map until the file's inode, size or mtime changes.
    A transaction takes a process lock and an ``flock`` on a sibling lock
    file, waiting at most LOCK_WAIT_S. Writes are atomic replacements.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._thread_lock = threading.Lock()
        self._cache_key: tuple[Any, ...] | None = None
        self._cache: dict[str, Any] | None = None

    def read(self) -> dict[str, Any]:
        key = _stat_key(self.path)
        if key is not None and key == self._cache_key and self._cache is not None:
            return self._cache
        data = _read_map(self.path)
        self._cache_key, self._cache = key, data
        return data

    @contextlib.contextmanager
    def transaction(self) -> Iterator[_Txn]:
        directory = self.path.parent
        try:
            with requests_store.file_lock(directory, ".agent_sessions.lock", self._thread_lock,
                                          code="session_map_unavailable",
                                          message="the run ownership record is busy; try again shortly"):
                txn = _Txn(_read_map(self.path), self.path)
                try:
                    yield txn
                except BaseException:
                    # A committed change is written even if the caller then raises: an
                    # unconfirmed submit keeps its turn, so a run the service did accept
                    # still has its owner.
                    if txn.dirty:
                        with contextlib.suppress(RunError, OSError):
                            _write_map(self.path, txn.data)
                    raise
                else:
                    if txn.dirty:
                        _write_map(self.path, txn.data)
        except requests_store.StoreError as exc:
            raise RunError(exc.status, exc.code, exc.message, reason="session_map") from exc


class StreamSlots:
    """Open live-output streams. Each principal gets at most STREAMS_PER_PRINCIPAL, or
    STREAMS_PER_PRINCIPAL_UNDER_PRESSURE once half of STREAMS_TOTAL are open. At most STREAMS_TOTAL in all."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._per: dict[str, int] = {}
        self._total = 0

    def acquire(self, principal: str, *, owner: bool = False) -> bool:
        """Take a stream slot. Only owners and operators may take the last STREAMS_RESERVED_FOR_OWNERS."""
        with self._lock:
            if self._total >= STREAMS_TOTAL:
                return False
            if not owner and self._total >= STREAMS_TOTAL - STREAMS_RESERVED_FOR_OWNERS:
                return False
            limit = (STREAMS_PER_PRINCIPAL_UNDER_PRESSURE if self._total >= STREAMS_TOTAL // 2
                     else STREAMS_PER_PRINCIPAL)
            if self._per.get(principal, 0) >= limit:
                return False
            self._per[principal] = self._per.get(principal, 0) + 1
            self._total += 1
            return True

    def release(self, principal: str) -> None:
        with self._lock:
            count = self._per.get(principal, 0)
            if count <= 1:
                self._per.pop(principal, None)
            else:
                self._per[principal] = count - 1
            self._total = max(0, self._total - 1)


@dataclass(frozen=True)
class _Link:
    project: ProjectRegistration
    status: dict[str, Any]


class _Poll:
    """One fetch of a session's record and status, shared by every stream that watches it."""

    def __init__(self, session: str) -> None:
        self.session = session
        self.cond = threading.Condition()
        self.generation = 0
        self.result: tuple[str, Any] | None = None  # ("ok", fetched) or ("error", RunError)
        self.watchers = 0
        self.stopped = False


class SharedPolls:
    """One poller thread per session, however many streams watch it.

    The poller fetches the session once per interval and publishes the result.
    Each stream checks its own access and renders its own view from that result,
    so a stream never sees a view its caller could not see. The thread stops when
    the last stream leaves, and a new stream starts a new one.
    """

    def __init__(self, fetch: Callable[[str], Any], *, interval: float = POLL_S) -> None:
        self._fetch = fetch
        self._interval = interval
        self._lock = threading.Lock()
        self._polls: dict[str, _Poll] = {}

    def join(self, session: str) -> _Poll:
        with self._lock:
            poll = self._polls.get(session)
            if poll is None:
                poll = _Poll(session)
                self._polls[session] = poll
                threading.Thread(target=self._run, args=(poll,), name=f"run-poll-{session[:8]}",
                                 daemon=True).start()
            poll.watchers += 1
            return poll

    def leave(self, poll: _Poll) -> None:
        with self._lock:
            poll.watchers -= 1
            if poll.watchers > 0:
                return
            if self._polls.get(poll.session) is poll:
                del self._polls[poll.session]
        with poll.cond:
            poll.stopped = True
            poll.cond.notify_all()

    def active(self) -> int:
        """Pollers running now (for tests and diagnostics)."""
        with self._lock:
            return len(self._polls)

    def _run(self, poll: _Poll) -> None:
        while True:
            try:
                result: tuple[str, Any] = ("ok", self._fetch(poll.session))
            except RunError as exc:
                result = ("error", exc)
            except Exception:  # a poller must not die silently; the streams report the problem
                LOGGER.exception("the live run poll failed")
                result = ("error", RunError(503, "agent_service_unavailable",
                                            "The agent service could not be read.", reason="service_error"))
            with poll.cond:
                if poll.stopped:
                    return
                poll.result = result
                poll.generation += 1
                poll.cond.notify_all()
                poll.cond.wait_for(lambda: poll.stopped, timeout=self._interval)
                if poll.stopped:
                    return


@dataclass(frozen=True)
class StartPlan:
    """A run start, checked against the policy, before anything is sent or recorded.

    ``requested`` is true when the policy makes this starter send a request for
    an approver: approval is ``approver`` and the starter is below approver.
    Approvers and owners start at ``level`` directly.
    """

    project_id: str
    link: _Link | None
    governed: bool
    runs: gate_policy.RunPolicy
    policy_version: str
    session: str | None
    text: str
    text_sha: str
    timeout: int
    key: str
    key_sha: str
    binding: dict[str, Any]
    digest: str
    requested: bool = False
    instruction_digest: str | None = None
    instruction: dict[str, Any] | None = None

    @property
    def approval(self) -> str:
        return self.runs.approval if self.governed else "none"

    @property
    def level(self) -> str:
        return self.runs.level


class RunBridge:
    """The Run lens's server side. Construct once per console; it holds no per-request state."""

    def __init__(self, owner_root: Path, socket_path: Path, *, map_path: Path | None = None,
                 requests_path: Path | None = None) -> None:
        self.owner_root = Path(owner_root).resolve()
        self.socket = Path(socket_path).absolute()
        self.map = SessionMap(map_path or state_path(self.owner_root, "access", "agent_sessions.json"))
        self.request_store = requests_store.RequestStore(
            requests_path or state_path(self.owner_root, "access", "agent_run_requests.json"))
        self.streams = StreamSlots()
        self.polls = SharedPolls(self._fetch)
        self._cache_lock = threading.Lock()
        self._records: dict[str, tuple[tuple[Any, ...], dict[str, Any] | None]] = {}
        self._requests: tuple[tuple[Any, ...] | None, dict[str, Any]] | None = None

    # -- service access -------------------------------------------------- #
    def _rpc(self, op: str, **data: Any) -> dict[str, Any]:
        try:
            timeout = 26 if op == "opencode_inference" else RPC_TIMEOUT_S
            reply = service_call(self.socket, op, timeout=timeout, **data)
        except FileNotFoundError as exc:
            raise RunError(503, "agent_service_unavailable",
                           "The agent service is not running: its socket is missing.",
                           reason="socket_missing") from exc
        except ConnectionRefusedError as exc:
            raise RunError(503, "agent_service_unavailable",
                           "The agent service refused the connection.", reason="refused") from exc
        except TimeoutError as exc:
            raise RunError(503, "agent_service_unavailable",
                           "The agent service did not answer in time.", reason="timeout") from exc
        except (OSError, ValueError) as exc:
            raise RunError(503, "agent_service_unavailable",
                           "The agent service sent a reply the console could not read.",
                           reason="malformed") from exc
        if not isinstance(reply, dict):
            raise RunError(503, "agent_service_unavailable", "The agent service sent a malformed reply.",
                           reason="malformed")
        return reply

    def _link(self, projects: tuple[ProjectRegistration, ...]) -> _Link:
        """Check the service is ours and map its root to the one registered project."""
        project = self._project(projects)
        return _Link(project, self._status())

    def _status(self) -> dict[str, Any]:
        """The service's status reply, checked for protocol and workspace root (one RPC)."""
        reply = self._rpc("status")
        if reply.get("ok") is not True:
            reason = "protocol" if "protocol" in str(reply.get("error", "")).lower() else "service_error"
            raise RunError(503, "agent_service_unavailable",
                           "The agent service did not answer the status check.", reason=reason)
        if type(reply.get("protocol")) is not int or reply["protocol"] != PROTOCOL:
            raise RunError(503, "agent_service_unavailable",
                           "The agent service speaks another protocol version.", reason="protocol")
        root = reply.get("root")
        if not isinstance(root, str) or Path(root).resolve() != self.owner_root:
            raise RunError(503, "agent_service_unavailable",
                           "The agent service works on another workspace.", reason="root_mismatch")
        return reply

    def inference_status(self) -> dict[str, Any]:
        status = self._status()
        inference = status.get("inference")
        model = inference.get("model_override") if isinstance(inference, dict) else None
        profiles = status.get("inference_profiles")
        return {"state": "draining" if status.get("draining") else "busy" if status.get("active_session") else "ready",
                "release": _text(status.get("release"), 120),
                "model_source": "override" if isinstance(model, str) and model else
                "backend_default" if isinstance(inference, dict) else "unreported",
                "model": _text(model, 200) if isinstance(model, str) else None,
                "active_profile": inference.get("profile_id") if isinstance(inference, dict) else None,
                "startup": _inference_view(status.get("startup_inference")),
                "mesh_settings": status.get("mesh_settings") is True,
                "selection": _inference_view(inference),
                "opencode_model_editable": status.get("opencode_model_editable") is True,
                "active_session": status.get("active_session") if isinstance(status.get("active_session"), str)
                and _SESSION_RE.fullmatch(status["active_session"]) else None,
                "catalog_reported": isinstance(profiles, list),
                "previous_profile": _text(status.get("previous_inference_profile"), 48) or None,
                "profiles": [{"id": _text(row.get("id"), 48), "label": _text(row.get("label"), 100),
                              "model": _text(row.get("model"), 200) or None,
                              "revision": _text(row.get("revision"), 64)}
                             for row in profiles[:32] if isinstance(row, dict)] if isinstance(profiles, list) else []}

    def mesh_settings(self, operation, **fields):
        reply = self._rpc(operation, **fields)
        if reply.get('ok') is not True:
            raise RunError(409, 'mesh_unavailable', 'Check mesh settings, route availability and the current revision.')
        return {k: v for k, v in reply.items() if k != 'ok'}

    def mesh_usage(self, actor: Actor) -> dict[str, Any]:
        """Operator-only principal-scoped aggregate; never returns ledger rows."""
        if not actor.grants.system_allowed:
            raise RunError(403, 'forbidden', 'this needs system access')
        reply = self._rpc('mesh_usage')
        if reply.get('ok') is not True or not isinstance(reply.get('usage'), dict):
            raise RunError(503, 'mesh_usage_unavailable', 'Mesh usage is unavailable.')
        usage = reply['usage']
        keys = ('settled', 'unknown', 'input_tokens', 'output_tokens', 'actual_micro_usd',
                'reserved_micro_usd', 'elapsed_ms')
        if any(type(usage.get(key)) is not int or usage[key] < 0 for key in keys):
            raise RunError(503, 'mesh_usage_unavailable', 'Mesh usage is unavailable.')
        return {'schema': 'ozagia.console.mesh_usage.v1', **{key: usage[key] for key in keys}}

    def opencode_inference(self) -> dict[str, Any]:
        reply = self._rpc("opencode_inference")
        if reply.get("ok") is not True:
            raise RunError(503, "opencode_unavailable", "Could not read inference configuration from OpenCode.")
        return {key: reply.get(key) for key in ("default_model", "configured_compaction_model", "models")}

    def opencode_model_plan(self, role: str, model: str | None) -> dict[str, Any]:
        if role not in MODEL_ROLES:
            raise RunError(400, "invalid_model_role", "Select a planner, reviewer, or worker role.")
        status = self._status()
        current = self._inference_binding(status)
        if current is None or status.get("opencode_model_editable") is not True:
            raise RunError(403, "opencode_model_managed", "The host manages the model selection.")
        if status.get("active_session"):
            raise RunError(409, "agent_busy", "Wait for the active turn to finish before changing the model.")
        inventory = self.opencode_inference()
        if model is not None and not any(row["id"] == model for row in inventory["models"]):
            raise RunError(400, "model_unavailable", "Select a chat model available in OpenCode.")
        return {"kind": "opencode_model", "role": role, "model": model, "current": current,
                "default_model": inventory["default_model"]}

    def set_opencode_model(self, plan: dict[str, Any]) -> dict[str, Any]:
        reply = self._rpc("set_opencode_model", role=plan["role"], model=plan["model"], expected_inference=plan["current"])
        if reply.get("ok") is not True:
            raise RunError(409, "inference_changed", "The agent refused the change. Refresh and review again.")
        return {"role": plan["role"], "model": plan["model"], "inference": _inference_view(reply.get("inference"))}

    def inference_plan(self, profile_id: str) -> dict[str, Any]:
        status = self._status()
        current = self._inference_binding(status)
        entries = status.get("inference_profiles")
        profile = next((row for row in entries if isinstance(row, dict) and row.get("id") == profile_id), None) \
            if isinstance(entries, list) else None
        if current is None or profile is None or not isinstance(profile.get("revision"), str):
            raise RunError(404, "inference_profile_unavailable", "This inference profile is not available.")
        if status.get("active_session"):
            raise RunError(409, "agent_busy", "Wait for the active turn to finish before switching profiles.")
        return {"kind": "inference_switch", "current": current, "profile_id": profile_id,
                "profile_revision": profile["revision"], "model": profile.get("model")}

    def select_inference(self, plan: dict[str, Any]) -> dict[str, Any]:
        reply = self._rpc("select_inference", profile_id=plan["profile_id"],
                          profile_revision=plan["profile_revision"], expected_inference=plan["current"])
        if reply.get("ok") is not True:
            raise RunError(409, "inference_changed", "The service refused the switch. Refresh and review again.")
        return {"active_profile": plan["profile_id"], "profile_revision": plan["profile_revision"]}

    @staticmethod
    def _inference_binding(status: dict[str, Any]) -> dict[str, Any] | None:
        if "inference_binding" not in _features(status):
            return None
        inference = status.get("inference")
        if (not isinstance(inference, dict) or set(inference) - {"selection_epoch", "role_models"} not in (
                {"model_override"}, {"model_override", "profile_id", "profile_revision"})
                or (inference["model_override"] is not None and not isinstance(inference["model_override"], str))):
            raise RunError(503, "agent_service_unavailable", "The agent service did not report its inference configuration.")
        return inference

    def _project(self, projects: tuple[ProjectRegistration, ...]) -> ProjectRegistration:
        """The one registered project whose root is the owner's workspace (no service call)."""
        matches = [p for p in projects if Path(p.root).resolve() == self.owner_root]
        if not matches:
            raise RunError(503, "agent_service_unavailable",
                           "No registered project has the agent service's workspace, so runs cannot be "
                           "mapped to a project.", reason="no_project")
        if len(matches) > 1:
            raise RunError(503, "agent_service_unavailable",
                           "More than one registered project has the agent service's workspace.",
                           reason="ambiguous_project")
        return matches[0]

    def _record(self, session: str) -> dict[str, Any]:
        reply = self._rpc("session", session=session)
        if reply.get("ok") is not True:
            error = str(reply.get("error", ""))
            if error.startswith(("Session not found", "Session belongs")):
                raise RunError(404, "run_not_found", "no such run")
            if error.startswith("Invalid session"):
                raise RunError(400, "invalid_run_session", "the run ID is not valid")
            raise RunError(503, "agent_service_unavailable", "The agent service could not read the run.",
                           reason="service_error")
        record = {k: v for k, v in reply.items() if k != "ok"}
        return record

    def _read_record(self, session: str) -> dict[str, Any] | None:
        """A record file from the service's directory, read without the socket (for listing only)."""
        path = self.socket.parent / f"{session}.json"
        try:
            fd = os.open(path, os.O_RDONLY | _NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    return None
                raw = handle.read(RECORD_MAX_BYTES + 1)
            if len(raw) > RECORD_MAX_BYTES:
                return None
            record = json.loads(raw)
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict) or record.get("session") != session:
            return None
        if not isinstance(record.get("root"), str) or Path(record["root"]).resolve() != self.owner_root:
            return None
        return record

    def _record_files(self) -> list[tuple[int, str]]:
        """Session IDs with a record file, newest first."""
        found: list[tuple[int, str]] = []
        try:
            with os.scandir(self.socket.parent) as entries:
                for entry in entries:
                    match = _RECORD_RE.fullmatch(entry.name)
                    if match is None:
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISREG(info.st_mode):
                        found.append((int(info.st_mtime * 1000), match.group(1)))
        except OSError:
            return []
        return sorted(found, reverse=True)

    # -- policy and access ----------------------------------------------- #
    def _policy(self, project_id: str) -> gate_policy.Effective:
        try:
            return gate_policy.effective(self.owner_root, project_id)
        except (gate_policy.GatePolicyIntegrityError, OSError) as exc:
            LOGGER.error("the gate policy cannot be verified: %s", exc)
            raise RunError(503, "gate_policy_unavailable",
                           "the gate policy cannot be verified, so runs are paused; the owner can run "
                           "'ozagia access policy repair'") from None

    @staticmethod
    def _admit(actor: Actor) -> None:
        """A principal with no role anywhere and no operator access learns nothing about the service."""
        if not actor.grants.roles and not actor.grants.system_allowed:
            raise RunError(403, "forbidden", "this needs a role on a project")

    def _scope(self, actor: Actor, projects: tuple[ProjectRegistration, ...]) -> ProjectRegistration:
        """The service's project, for an actor with a role on it. Anyone else gets 403 before any service call.

        A principal without a role on the service's project learns nothing about the service: not whether
        it runs, not why it cannot be used, and not whether its workspace is registered.
        """
        self._admit(actor)
        try:
            project = self._project(projects)
        except RunError:
            if actor.grants.everything:
                raise  # the local operator owns the machine and is told why the service cannot be mapped
            raise RunError(403, "forbidden", "this needs a role on this project") from None
        if actor.grants.role(project.project_id) is None:
            raise RunError(403, "forbidden", "this needs a role on this project")
        return project

    def may_control_others(self, actor: Actor, projects: tuple[ProjectRegistration, ...]) -> bool:
        """Whether the actor may see and control other principals' runs. Owners and operators only."""
        try:
            project = self._project(projects)
        except RunError:
            return False
        return actor.grants.system_allowed or actor.grants.allows(project.project_id, "owner")

    def _runs(self, actor: Actor, project_id: str) -> gate_policy.RunPolicy:
        """The run policy that applies to this actor. The local operator is not governed by it."""
        if not actor.governed:
            return gate_policy.RunPolicy()
        return self._policy(project_id).runs

    def _may_start(self, actor: Actor, project_id: str) -> bool:
        """Whether the actor's role meets the policy's start role. Unverifiable policy means no."""
        try:
            return actor.grants.allows(project_id, self._runs(actor, project_id).start)
        except RunError:
            return False

    @staticmethod
    def _entry(sessions: dict[str, Any], session: str, project_id: str) -> dict[str, Any] | None:
        entry = sessions.get(session)
        return entry if entry is not None and entry.get("project_id") == project_id else None

    def _history_floor(self) -> int:
        return int(self.map.read().get("history_floor") or 0)

    # -- overview and listing -------------------------------------------- #
    def overview(self, actor: Actor, projects: tuple[ProjectRegistration, ...]) -> dict[str, Any]:
        """Service status, the run policy in force, and the runs this actor may see, newest first."""
        try:
            project = self._scope(actor, projects)
        except RunError as exc:
            if not actor.grants.everything or exc.reason not in ("no_project", "ambiguous_project"):
                raise
            return {"schema": SCHEMA_STATUS, "available": False, "reason": exc.reason, "message": exc.message,
                    "role": "owner", "runs": [], "runs_truncated": False}
        role = actor.grants.role(project.project_id)
        try:
            link = self._link(projects)
        except RunError as exc:
            return {"schema": SCHEMA_STATUS, "available": False, "reason": exc.reason,
                    "message": exc.message, "role": role, "runs": [], "runs_truncated": False}
        active = link.status.get("active_session")
        sessions = self.map.read()["sessions"]
        active_entry = self._entry(sessions, active, project.project_id) if isinstance(active, str) else None
        active_visible = active if isinstance(active, str) and may_use(actor, project.project_id, active_entry) else None
        may_start = self._may_start(actor, project.project_id)
        try:
            runs, truncated = self._list(actor, project.project_id, sessions, active, may_start,
                                         _features(link.status))
        except RunError as exc:
            return {"schema": SCHEMA_STATUS, "available": False, "reason": exc.reason,
                    "message": exc.message, "role": role, "runs": [], "runs_truncated": False}
        policy = self._policy_summary(actor, project.project_id)
        return {
            "schema": SCHEMA_STATUS, "available": True, "reason": None, "message": None,
            "project": {"id": project.project_id, "name": project.name}, "role": role,
            "policy": policy,
            "can_start": policy["can_start"],
            "can_approve": actor.grants.allows(project.project_id, "approver"),
            "can_control_others": self.may_control_others(actor, projects),
            "service": {
                "release": _text(link.status.get("release"), 64),
                "draining": link.status.get("draining") is True,
                "busy": isinstance(active, str),
                "active_session": active_visible,
                "inference": _inference_view(link.status.get("inference")),
            },
            "limits": {"request_max": REQUEST_MAX, "timeout_default_s": TIMEOUT_DEFAULT_S,
                       "timeout_max_s": TIMEOUT_MAX_S, "submits_per_hour": SUBMIT_LIMIT},
            "runs": runs, "runs_truncated": truncated,
        }

    def _policy_summary(self, actor: Actor, project_id: str) -> dict[str, Any]:
        """The run policy as the actor sees it. Governed principals get the policy; the local operator gets the default."""
        if not actor.governed:
            runs = gate_policy.RunPolicy()
            return {"version": LOCAL_POLICY_VERSION, **runs.to_dict(), "can_start": True,
                    "sends_for_approval": False, "local": True,
                    "summary": "Local console: the operator starts runs directly."}
        try:
            effective = self._policy(project_id)
        except RunError:
            return {"version": None, "start": None, "approval": None, "level": None, "quota_required": None,
                    "can_start": False, "sends_for_approval": False, "local": False,
                    "summary": "The run policy cannot be verified."}
        runs = effective.runs
        return {"version": effective.policy_version, **runs.to_dict(),
                "can_start": actor.grants.allows(project_id, runs.start),
                # Only people below approver send requests; approvers and owners start at the level directly.
                "sends_for_approval": (runs.approval == "approver"
                                       and not actor.grants.allows(project_id, "approver")),
                "local": False, "summary": _policy_sentence(runs)}

    def _list(self, actor: Actor, project_id: str, sessions: dict[str, Any],
              active: Any, may_start: bool, features: frozenset[str] = frozenset()) -> tuple[list[dict[str, Any]], bool]:
        owner_visible = actor.grants.system_allowed or actor.grants.allows(project_id, "owner")
        rows: list[dict[str, Any]] = []
        floor = self._history_floor()
        candidates, service_truncated = self._candidates(features)
        for mtime, session, summary in candidates:
            entry = sessions.get(session)
            if entry is not None and entry.get("project_id") != project_id:
                continue
            if entry is None and not owner_visible:
                continue
            if entry is not None and not may_use(actor, project_id, entry):
                continue
            if len(rows) >= LIST_LIMIT:
                return rows, True
            if summary is None:
                record = self._read_record(session)
                if record is None:
                    continue
                summary = {"state": record.get("state"), "title": _first_request(record)}
            rows.append(self._list_row(actor, project_id, session, entry, summary, mtime, active, floor,
                                       may_start))
        return rows, service_truncated

    def _candidates(self, features: frozenset[str]) -> tuple[list[tuple[int, str, dict[str, Any] | None]], bool]:
        """Recent sessions, newest first: ``(updated_ms, session, summary)``.

        The service's ``list`` op gives each session's summary. Without it, the
        record files are read by the caller (summary None), as before protocol 1 had the op.
        """
        if "list" not in features:
            return [(mtime, session, None) for mtime, session in self._record_files()], False
        reply = self._rpc("list")
        if reply.get("ok") is not True or not isinstance(reply.get("sessions"), list):
            raise RunError(503, "agent_service_unavailable", "The agent service could not list its runs.",
                           reason="service_error")
        out: list[tuple[int, str, dict[str, Any] | None]] = []
        for item in reply["sessions"]:
            if not isinstance(item, dict) or not isinstance(item.get("session"), str):
                continue
            if not _SESSION_RE.fullmatch(item["session"]):
                continue
            updated = item.get("updated_at")
            summary = {"state": item.get("state"), "title": item.get("title") if isinstance(item.get("title"), str)
                       else "", "turns": item.get("turns")}
            out.append((updated if type(updated) is int else 0, item["session"], summary))
        return out, reply.get("truncated") is True

    def _list_row(self, actor: Actor, project_id: str, session: str, entry: dict[str, Any] | None,
                  summary: dict[str, Any], mtime: int, active: Any, floor: int,
                  may_start: bool) -> dict[str, Any]:
        busy = session == active
        state = _state_value(summary.get("state"), busy)
        creator = entry is not None and entry.get("issuer") is not None
        allowed = may_use(actor, project_id, entry)
        return {
            "session": session, "state": state, "title": _text(summary.get("title"), TITLE_MAX),
            "owner_session": not creator,
            "owner_known": creator or mtime > floor,
            "started_by": entry.get("label") if creator else None,
            "mine": actor.owns(entry), "busy": busy, "updated_at": mtime,
            "controls": {"continue": state != "running" and allowed and may_start,
                         "cancel": busy and allowed},
        }

    # -- one run -------------------------------------------------------- #
    def view(self, actor: Actor, projects: tuple[ProjectRegistration, ...], session: Any) -> dict[str, Any]:
        """The bounded view of one run, or a refusal. Used by the page and the live stream."""
        session = _session_id(session)
        project, entry = self._authorize(actor, projects, session)
        return self._render_fetched(actor, project, session, entry, self._fetch(session))

    def _authorize(self, actor: Actor, projects: tuple[ProjectRegistration, ...],
                   session: str) -> tuple[ProjectRegistration, dict[str, Any] | None]:
        """The caller's project and the session's ownership entry, or a refusal. No service call."""
        project = self._scope(actor, projects)
        entry = self._entry(self.map.read()["sessions"], session, project.project_id)
        if not may_use(actor, project.project_id, entry):
            raise RunError(403, "run_not_visible", "this run is not visible to you")
        return project, entry

    def _fetch(self, session: str) -> dict[str, Any]:
        """One read of a session from the service: its record and the active session. Not access-checked."""
        status = self._status()
        return {"record": self._record(session), "active": status.get("active_session"),
                "inference": _inference_view(status.get("inference"))}

    def _render_fetched(self, actor: Actor, project: ProjectRegistration, session: str,
                        entry: dict[str, Any] | None, fetched: dict[str, Any]) -> dict[str, Any]:
        owner_known = entry is not None or self._record_mtime(session) > self._history_floor()
        view = _render(fetched["record"], session=session, project=project, entry=entry, actor=actor,
                       busy=session == fetched["active"], owner_known=owner_known,
                       may_start=self._may_start(actor, project.project_id))
        return {**view, "inference": fetched.get("inference")}

    def _record_mtime(self, session: str) -> int:
        try:
            return int(os.stat(self.socket.parent / f"{session}.json").st_mtime * 1000)
        except OSError:
            return 0

    def events(self, session: str, context: Callable[[], tuple[Actor, tuple[ProjectRegistration, ...]] | None],
               stop: threading.Event, *, clock: Callable[[], float] = time.monotonic):
        """Yield ``(kind, data)`` for a live stream until the turn ends.

        Kinds: ``snapshot`` (a changed view), ``heartbeat``, ``problem`` (the
        service is unavailable for now, or the stream reached its time limit;
        the stream keeps trying or the browser reconnects) and ``end`` (final:
        the turn finished, access ended, or the server is stopping).

        ``context`` re-resolves the caller every AUTH_RECHECK_S seconds, and every
        tick checks this stream's access. The service is read once per interval
        for all streams on the session (see :class:`SharedPolls`); each stream
        renders its own view from that read.
        """
        started = last_sent = last_check = clock()
        current = context()
        if current is None:
            yield "end", {"reason": "access_ended"}
            return
        actor, projects = current
        previous: str | None = None
        last_error: str | None = None
        seen = 0
        poll = self.polls.join(session)
        try:
            while True:
                if stop.is_set():
                    yield "end", {"reason": "server_stopping"}
                    return
                now = clock()
                if now - last_check >= AUTH_RECHECK_S:
                    last_check = now
                    current = context()
                    if current is None:
                        yield "end", {"reason": "access_ended"}
                        return
                    actor, projects = current
                with poll.cond:
                    if poll.generation == seen and not poll.stopped:
                        poll.cond.wait_for(lambda: poll.generation != seen or poll.stopped, timeout=POLL_S)
                    generation, result = poll.generation, poll.result
                try:
                    project, entry = self._authorize(actor, projects, session)
                    if result is not None and generation != seen:
                        seen = generation
                        kind, value = result
                        if kind == "error":
                            raise value
                        last_error = None
                        view = self._render_fetched(actor, project, session, entry, value)
                        body = json.dumps(view, sort_keys=True, ensure_ascii=False)
                        if body != previous:
                            previous = body
                            last_sent = clock()
                            yield "snapshot", view
                        if view["state"] != "running":
                            yield "end", {"reason": "turn_finished", "state": view["state"]}
                            return
                except RunError as exc:
                    if exc.status in (400, 403, 404):
                        reason = "access_ended" if exc.status == 403 else "not_found"
                        yield "end", {"reason": reason, "code": exc.code}
                        return
                    if exc.code != last_error:
                        last_error = exc.code
                        yield "problem", {"code": exc.code, "reason": exc.reason}
                now = clock()
                if now - started >= STREAM_MAX_S:
                    yield "problem", {"code": "time_limit", "reason": "time_limit"}
                    return
                if now - last_sent >= HEARTBEAT_S:
                    last_sent = now
                    yield "heartbeat", None
        finally:
            self.polls.leave(poll)

    # -- start: planning, requests and sending ---------------------------- #
    def plan_start(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any, *,
                   now: int | None = None) -> StartPlan:
        """Check a start or continue against the policy and the caller's role. Writes nothing.

        Order: payload shape, then the caller's role on the project (no service
        call before it), then the service, then the role the policy requires,
        then the slash-command rule, then the quota requirement. Ownership of a
        session being continued is checked by the caller of this method.
        """
        text, requested, timeout, key = _submit_fields(payload)
        project = self._scope(actor, projects)
        link = self._link(projects)
        project_id = project.project_id
        if actor.governed:
            effective = self._policy(project_id)
            runs, version = effective.runs, effective.policy_version
        else:
            runs, version = gate_policy.RunPolicy(), LOCAL_POLICY_VERSION
        if not actor.grants.allows(project_id, runs.start):
            raise RunError(403, "forbidden",
                           f"this project lets {ROLE_TEXT[runs.start]} start and continue runs from the site")
        if not _plain_request(text) and not actor.grants.allows(project_id, "owner"):
            raise RunError(403, "owner_command_refused",
                           "only the owner can run slash commands from the site; send plain text instead")
        # A goal's confirmed instruction map is sent after the person's message. A goal whose map is
        # only carried forward says so in the text, since that map is not in effect yet.
        goal = _submit_intent(payload)
        omit = _submit_omit(payload)
        instruction = _goal_instruction(project, goal) if goal is not None else None
        instruction_digest = None
        instruction_facts: dict[str, Any] | None = None
        if instruction is not None:
            text, instruction_digest, instruction_facts = _apply_instruction(text, instruction, omit=omit)
        if actor.governed and runs.quota_required:
            _require_quota(link.project, _now_ms() if now is None else now)
        # Approvers and owners start directly; only people below approver send a request.
        requested_for_approval = (actor.governed and runs.approval == "approver"
                                  and not actor.grants.allows(project_id, "approver"))
        text_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        binding = run_binding(project_id, requested, text_sha, timeout, version,
                              instruction_digest=instruction_digest, inference=self._inference_binding(link.status))
        return StartPlan(project_id=project_id, link=link, governed=actor.governed, runs=runs,
                         policy_version=version, session=requested, text=text, text_sha=text_sha,
                         timeout=timeout, key=key, key_sha=hashlib.sha256(key.encode("utf-8")).hexdigest(),
                         binding=binding, digest=gate_policy.digest(binding),
                         requested=requested_for_approval, instruction_digest=instruction_digest,
                         instruction=instruction_facts)

    def preview(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any, *,
                now: int | None = None) -> dict[str, Any]:
        """What a start would need. Refusals come back as ``available: false`` with the reason code."""
        try:
            plan = self.plan_start(actor, projects, payload, now=now)
        except RunError as exc:
            # A map too long to send, or blocked, is a refusal the site shows with its facts, not an error.
            if exc.code in _INSTRUCTION_REFUSALS:
                return {"schema": SCHEMA_PREVIEW, "available": False, "reason": exc.code,
                        "message": exc.message, "level": None, "binding_digest": None,
                        "policy_version": None, "approval": None, "requires": None,
                        "instruction": exc.details}
            if exc.status in (400, 503) and exc.code not in ("gate_policy_unavailable",):
                raise
            return {"schema": SCHEMA_PREVIEW, "available": False, "reason": exc.code,
                    "message": exc.message, "level": None, "binding_digest": None,
                    "policy_version": None, "approval": None, "requires": None}
        if not plan.governed:
            requires = "nobody"
        elif plan.requested:
            requires = "approver"
        else:
            requires = "starter"
        if plan.session is not None:
            try:
                self._check_continue(actor, plan, self.map.read()["sessions"],
                                     plan.link.status.get("active_session"))
            except RunError as exc:
                if exc.status == 503:
                    raise
                return {"schema": SCHEMA_PREVIEW, "available": False, "reason": exc.code,
                        "message": exc.message, "level": None, "binding_digest": None,
                        "policy_version": plan.policy_version, "approval": plan.approval,
                        "requires": requires, "instruction": plan.instruction}
        return {"schema": SCHEMA_PREVIEW, "available": True, "reason": None, "message": None,
                "level": plan.level if plan.governed else None, "binding_digest": plan.digest,
                "policy_version": plan.policy_version, "approval": plan.approval, "requires": requires,
                "session": plan.session or "new", "timeout_seconds": plan.timeout,
                "instruction": plan.instruction, "inference": plan.binding.get("inference")}

    def lookup(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any, *,
               now_ms: int | None = None) -> dict[str, Any]:
        """Read-only check for an accepted idempotent start; never starts or records a run."""
        plan = self.plan_start(actor, projects, payload, now=now_ms)
        project = self._scope(actor, projects)
        now = _now_ms() if now_ms is None else now_ms
        result = {"schema": "ozagia.console.run_lookup.v1", "accepted": False}
        data = self.map.read()
        replay = _find_replay(data["sessions"], actor, plan.key_sha, now)
        if replay is None:
            return result
        session, turn = replay
        entry = data["sessions"].get(session)
        if (not isinstance(entry, dict) or entry.get("project_id") != project.project_id
                or turn.get("sha256") != plan.text_sha or turn.get("requested") != plan.session):
            return result
        if self._turn_accepted(session, turn, plan.text_sha, _features(plan.link.status)):
            return {"schema": "ozagia.console.run_lookup.v1", "accepted": True,
                    "session": session, "acceptedAtMs": turn["at"]}
        return result

    def submit(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any,
               facts: dict[str, Any], *, now_ms: int | None = None,
               assured_digest: str | None = None) -> dict[str, Any]:
        """Start a run, continue one, or (with approval) record a request for an approver.

        ``facts`` receives the audit fields. The request text is never recorded there.
        ``assured_digest`` is the binding digest the console verified at the policy's
        level for a direct start by a named principal. The bridge does not trust a
        digest from the payload; it refuses a direct start unless this matches.
        """
        now = _now_ms() if now_ms is None else now_ms
        plan = self.plan_start(actor, projects, payload, now=now)
        _note_plan(facts, plan, actor)
        if plan.requested:
            # A request is checked as the direct path checks it: ownership now, and again at approval.
            self._check_continue(actor, plan, self.map.read()["sessions"], None)
            return self._request(actor, plan, facts, now)
        if plan.governed:
            _check_assured(assured_digest, plan.digest)
        return self._start(actor, plan, facts, now, status=plan.link.status)

    def _start(self, requester: Actor, plan: StartPlan, facts: dict[str, Any], now: int, *,
               status: dict[str, Any], approved_by: Actor | None = None,
               checked: bool = False) -> dict[str, Any]:
        """Send the run to the service and record its owner. The caller has checked the policy and assurance.

        ``checked`` means the caller already confirmed that a continued run exists (approval does this outside
        the request lock).
        """
        with self.map.transaction() as txn:
            sessions = txn.data["sessions"]
            features = _features(status)
            replay = _find_replay(sessions, requester, plan.key_sha, now)
            reuse: tuple[str, str] | None = None
            if replay is not None:
                session, turn = replay
                if turn.get("sha256") != plan.text_sha or turn.get("requested") != plan.session:
                    raise RunError(409, "idempotency_conflict",
                                   "this idempotency key was used for another request")
                # A replay is reported only when the service has this turn. A run that
                # exists is not enough: a follow-up may never have reached it.
                if self._turn_accepted(session, turn, plan.text_sha, features):
                    facts.update(session=session, outcome="replayed")
                    return _submit_result(session, replayed=True, timeout=turn.get("timeout_s", plan.timeout))
                # The earlier attempt never reached the service: forget its turn and submit
                # again. With turn IDs the retry keeps the same session and turn ID, so the
                # service refuses a second start even if the first attempt lands meanwhile.
                entry = sessions.get(session)
                if entry is not None:
                    entry["turns"] = [t for t in entry["turns"] if t is not turn]
                    if not entry["turns"] and "turn_id" not in features:
                        del sessions[session]
                if "turn_id" in features and turn.get("turn_id") and entry is not None:
                    reuse = (session, turn["turn_id"])
                txn.commit()
            active = status.get("active_session")
            _check_rate(sessions, requester, now)
            self._check_continue(requester, plan, sessions, active, checked=checked)
            creator = plan.session is None
            if reuse is not None:
                session, turn_id = reuse
            else:
                session = plan.session or uuid.uuid4().hex
                turn_id = uuid.uuid4().hex if "turn_id" in features else None
            entry = sessions.get(session)
            turn = {"at": now, "issuer": requester.issuer, "subject": requester.subject,
                    "label": requester.label, "sha256": plan.text_sha, "length": len(plan.text),
                    "key": plan.key_sha, "timeout_s": plan.timeout, "requested": plan.session,
                    "approved_by": ({"label": approved_by.label} if approved_by is not None else None)}
            if turn_id is not None:
                turn["turn_id"] = turn_id
            if plan.instruction_digest is not None:
                turn["instruction_digest"] = plan.instruction_digest
            if "inference" in plan.binding:
                turn["inference"] = plan.binding["inference"]
            if entry is None:
                entry = {"session": session, "project_id": plan.project_id,
                         "issuer": requester.issuer if creator else None,
                         "subject": requester.subject if creator else None,
                         "label": requester.label if creator else "", "created_at": now,
                         "last_request_at": now, "turns": []}
                _make_room(txn.data, sessions, keep={active},
                           incoming=len(json.dumps(entry, ensure_ascii=False)) + len(json.dumps(turn, ensure_ascii=False)) + 256)
                sessions[session] = entry
            else:
                _make_room(txn.data, sessions, keep={active, session},
                           incoming=len(json.dumps(turn, ensure_ascii=False)) + 256)
            facts.update(session=session, attributed="requested_by" in features)
            extra: dict[str, Any] = {"requested_by": _requested_by(requester)}
            if turn_id is not None:
                extra["turn_id"] = turn_id
            if "inference" in plan.binding:
                extra["expected_inference"] = plan.binding["inference"]
            try:
                operation = "submit_bound" if "expected_inference" in extra else "submit"
                reply = self._rpc(operation, session=session, request=plan.text, timeout_seconds=plan.timeout,
                                  **extra)
            except RunError as exc:
                if exc.reason in {"socket_missing", "refused"}:
                    raise RunError(exc.status, exc.code, exc.message, reason=exc.reason) from exc
                # The service may have accepted the turn. Keep the turn so a
                # retry with the same key replays instead of starting a second run.
                entry["turns"] = (entry["turns"] + [turn])[-MAX_TURNS:]
                entry["last_request_at"] = now
                txn.commit()
                facts.update(outcome="unconfirmed")
                raise RunError(503, "agent_service_unavailable",
                               "The agent service did not confirm the run. Retry with the same key; the run "
                               "list shows whether it started.", reason="timeout") from exc
            if reply.get("ok") is not True:
                message = str(reply.get("error", ""))
                facts.update(outcome="refused")
                if message == "Inference configuration changed." or (operation == "submit_bound" and
                        message == "Unknown agent service operation."):
                    raise RunError(409, "inference_changed", "The model selection changed. Review and send the run again.")
                # The service's one message covers both drain and busy, so the status check decides.
                if status.get("draining") is True:
                    raise RunError(409, "agent_draining", "the agent service is draining and takes no new runs")
                if "active turn" in message:
                    raise RunError(409, "agent_busy", "the agent service is busy with another run")
                if message.startswith(("Invalid session", "Send a request", "Turn timeout")):
                    raise RunError(400, "invalid_run_request", message[:200])
                raise RunError(503, "agent_service_unavailable", "The agent service refused the run.",
                               reason="service_error")
            entry["turns"] = (entry["turns"] + [turn])[-MAX_TURNS:]
            entry["last_request_at"] = now
            txn.commit()
            recorded = txn.flush()
            duplicate = reply.get("duplicate") is True
            if duplicate:
                # The service already had this turn: an earlier attempt reached it. Nothing started now.
                outcome = "replayed"
            else:
                outcome = ("started" if creator else "continued") if recorded else "started_unrecorded"
            facts.update(outcome=outcome)
            result = _submit_result(session, replayed=duplicate, timeout=plan.timeout)
            if not recorded and not duplicate:
                result.update(recorded=False, message=(
                    "The run started, but the console could not record who started it. "
                    "The owner can see it in the run list."))
            return result

    def _check_continue(self, actor: Actor, plan: StartPlan, sessions: dict[str, Any], active: Any, *,
                        checked: bool = False) -> None:
        """Ownership and busy checks for continuing a run, the same for a direct start and a request.

        ``checked`` means the caller already confirmed with the service that the run exists.
        """
        if plan.session is None:
            return
        session = plan.session
        entry = self._entry(sessions, session, plan.project_id)
        if not _may_continue(actor, plan.project_id, entry):
            raise RunError(403, "run_not_visible", "this run is not visible to you")
        if entry is None and not checked:
            self._record(session)  # 404 if the service does not know the run
        if active == session:
            raise RunError(409, "agent_busy", "the agent service is busy with this run")

    def _turn_accepted(self, session: str, turn: dict[str, Any], text_sha: str, features: frozenset[str]) -> bool:
        """Whether the service has an earlier attempt's turn.

        With turn IDs the answer is exact: the service lists the turn ID it accepted. Services without
        them, and turns recorded before they existed, use the message check (see :meth:`_has_turn`).
        """
        if "turn_id" in features and turn.get("turn_id"):
            try:
                record = self._record(session)
            except RunError as exc:
                if exc.status == 404:
                    return False
                raise
            return any(isinstance(item, dict) and item.get("turn_id") == turn["turn_id"]
                       for item in record.get("turns") or [])
        return self._has_turn(session, text_sha)

    def _has_turn(self, session: str, text_sha: str) -> bool:
        """Whether the service has a turn with this text in the session. A run that exists is not enough."""
        try:
            record = self._record(session)
        except RunError as exc:
            if exc.status == 404:
                return False
            raise
        for item in record.get("messages") or []:
            if (isinstance(item, list) and len(item) == 2 and item[0] == "You" and isinstance(item[1], str)
                    and hashlib.sha256(item[1].encode("utf-8")).hexdigest() == text_sha):
                return True
        return False

    def _request(self, actor: Actor, plan: StartPlan, facts: dict[str, Any], now: int) -> dict[str, Any]:
        """Record the request for an approver. Nothing is sent to the service yet."""
        record = {"project_id": plan.project_id,
                  "requester": {"issuer": actor.issuer, "subject": actor.subject, "label": actor.label},
                  "text": plan.text, "timeout_seconds": plan.timeout, "session": plan.session,
                  "policy_version": plan.policy_version}
        if plan.instruction_digest is not None:
            record["instruction_digest"] = plan.instruction_digest
        if "inference" in plan.binding:
            record["inference"] = plan.binding["inference"]
        try:
            with self.request_store.transaction(now) as txn:
                row, duplicate = requests_store.create(
                    txn.data, record=record, requester_key=_principal_key(actor), key_sha=plan.key_sha,
                    text_sha=plan.text_sha, now=now, max_pending=MAX_PENDING_PER_REQUESTER,
                    recent_limit=SUBMIT_LIMIT, window_ms=SUBMIT_WINDOW_S * 1000)
                if duplicate and (row["text_sha256"] != plan.text_sha or row.get("inference") != record.get("inference")):
                    raise RunError(409, "idempotency_conflict",
                                   "this idempotency key was used for another request")
                if not duplicate:
                    txn.commit()
        except requests_store.StoreError as exc:
            raise RunError(exc.status, exc.code, exc.message, reason="run_requests",
                           headers=exc.headers) from exc
        facts.update(request_id=row["id"], outcome="request_replayed" if duplicate else "requested")
        return {"schema": SCHEMA_REQUEST_CREATED, "replayed": duplicate,
                "request": self._request_view(row, actor, now, mine=True, approver=False,
                                              sessions=self.map.read()["sessions"])}

    def _request_plan(self, record: dict[str, Any], *, governed_version: str, level: str) -> StartPlan:
        """The start a stored request describes, rebuilt from its fields."""
        project_id = record["project_id"]
        text = record["text"]
        text_sha = record["text_sha256"]
        timeout = record["timeout_seconds"]
        digest = record.get("instruction_digest")
        binding = run_binding(project_id, record["session"], text_sha, timeout, governed_version,
                              instruction_digest=digest, inference=record.get("inference"))
        # Each request is its own start: its replay key is the request ID, so two
        # requests with the same text from one requester never replay each other.
        key = f"request-{record['id']}"
        return StartPlan(project_id=project_id, link=None, governed=True,
                         runs=gate_policy.RunPolicy(approval="approver", level=level),
                         policy_version=governed_version, session=record["session"], text=text,
                         text_sha=text_sha, timeout=timeout, key=key,
                         key_sha=hashlib.sha256(key.encode("utf-8")).hexdigest(), binding=binding,
                         digest=gate_policy.digest(binding), requested=True, instruction_digest=digest)

    def requests(self, actor: Actor, projects: tuple[ProjectRegistration, ...], *,
                 now: int | None = None) -> dict[str, Any]:
        """Requests this actor may see: all pending ones (for approvers) and their own."""
        now = _now_ms() if now is None else now
        project = self._scope(actor, projects)
        project_id = project.project_id
        approver = actor.grants.allows(project_id, "approver")
        key = _principal_key(actor)
        try:
            data = self.request_store.read()
        except requests_store.StoreError as exc:
            raise RunError(exc.status, exc.code, exc.message, reason="run_requests") from exc
        effective = None
        if approver:
            try:
                effective = self._policy(project_id)
            except RunError:
                effective = None
        sessions = self.map.read()["sessions"]
        rows = []
        for record in sorted(data["requests"].values(), key=lambda item: item["created_at"], reverse=True):
            if record["project_id"] != project_id:
                continue
            mine = record["requester_key"] == key
            status = requests_store.effective_status(record, now)
            if not mine and (not approver or status != requests_store.PENDING):
                continue
            if len(rows) >= LIST_LIMIT:
                return {"schema": SCHEMA_REQUESTS, "project": {"id": project_id, "name": project.name},
                        "can_approve": approver, "requests": rows, "truncated": True}
            rows.append(self._request_view(record, actor, now, mine=mine, approver=approver, policy=effective,
                                           sessions=sessions))
        return {"schema": SCHEMA_REQUESTS, "project": {"id": project_id, "name": project.name},
                "can_approve": approver, "requests": rows, "truncated": False}

    def _request_view(self, record: dict[str, Any], actor: Actor, now: int, *, mine: bool,
                      approver: bool, policy: gate_policy.Effective | None = None,
                      sessions: dict[str, Any] | None = None) -> dict[str, Any]:
        """One request as the page shows it. Approvers also get the digest for each decision, at the current policy."""
        status = requests_store.effective_status(record, now)
        pending = status == requests_store.PENDING
        can_decide = bool(approver and not mine and pending and policy is not None)
        session = record["session"]
        target: dict[str, Any] = {"kind": "new" if session is None else "continue", "run": session,
                                  "owner_session": None, "started_by": None}
        if session is not None:
            entry = (sessions or {}).get(session)
            creator = entry is not None and entry.get("issuer") is not None
            target.update(owner_session=not creator, started_by=entry.get("label") if creator else None)
        decided_by = record.get("decided_by") or {}
        view = {
            "id": record["id"], "status": status, "project_id": record["project_id"],
            "requester": {"label": _text(record["requester"].get("label"), TITLE_MAX), "mine": mine,
                          "short_id": record["requester_key"][:8]},
            "text": record["text"], "text_sha256": record["text_sha256"],
            "hidden_characters": HIDDEN_CHARS_RE.search(record["text"]) is not None,
            "timeout_seconds": record["timeout_seconds"], "session": session or "new", "target": target,
            "inference": record.get("inference"),
            "created_at": record["created_at"], "expires_at": record["expires_at"],
            "decided_at": record["decided_at"], "run_session": record["run_session"],
            "decided_by": _text(decided_by.get("label"), TITLE_MAX) or None,
            "policy_version": record["policy_version"],
            "can_decide": can_decide, "can_cancel": bool(mine and pending),
        }
        if can_decide:
            view.update(level=policy.runs.level, policy_current=record["policy_version"] == policy.policy_version,
                        digests={decision: decision_digest(record, decision, record["project_id"],
                                                           policy.policy_version)
                                 for decision in ("approve", "reject")})
        return view

    def _pending_row(self, data: dict[str, Any], rid: str, project_id: str, now: int) -> dict[str, Any]:
        row = data["requests"].get(rid)
        if row is None or row["project_id"] != project_id:
            raise RunError(404, "run_request_not_found", "no such run request")
        if requests_store.effective_status(row, now) != requests_store.PENDING:
            raise RunError(409, "run_request_closed", "this request is no longer waiting for a decision")
        return row

    def _requester_now(self, row: dict[str, Any]) -> Actor:
        """The requester with the grants they hold now, not the ones they held when they asked."""
        issuer, subject = row["requester"]["issuer"], row["requester"]["subject"]
        try:
            grants = core_access.grants_for(self.owner_root, issuer, subject)
        except core_access.AccessError as exc:
            raise RunError(503, "runs_unavailable", "the access registry cannot be read, so the request was "
                           "not decided", reason="access") from exc
        return Actor(issuer, subject, row["requester"].get("label") or "", grants)

    def decision_plan(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any, *,
                      now: int | None = None) -> tuple[dict[str, Any], str, str, str]:
        """Check that ``actor`` may decide this request now. Returns ``(record, decision, level, digest)``.

        Writes nothing. The console asks the person for the assurance this level needs, then
        calls :meth:`decide` with the digest they confirmed; decide recomputes it under the lock.
        """
        now = _now_ms() if now is None else now
        rid, decision, _claimed = _decide_fields(payload)
        project = self._scope(actor, projects)
        project_id = project.project_id
        if not actor.grants.allows(project_id, "approver"):
            raise RunError(403, "forbidden", "this needs the approver role on the project")
        try:
            data = self.request_store.read()
        except requests_store.StoreError as exc:
            raise RunError(exc.status, exc.code, exc.message, reason="run_requests") from exc
        record = self._pending_row(data, rid, project_id, now)
        if record["requester_key"] == _principal_key(actor):
            raise RunError(403, "self_approval_refused",
                           "you cannot decide your own request; another approver must do it")
        effective = self._policy(project_id)
        digest = decision_digest(record, decision, project_id, effective.policy_version)
        return record, decision, effective.runs.level, digest

    def decide(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any,
               facts: dict[str, Any], *, now_ms: int | None = None,
               assured_digest: str | None = None) -> dict[str, Any]:
        """Approve or reject a pending request.

        ``assured_digest`` is the decision digest the approver confirmed, which
        the console checked at the level. A stale request is re-bound to the
        current policy here, so approval uses the policy as it is now. Approval
        takes three steps: the request is marked ``approving`` under the request
        lock; the service is called with no lock held beyond the map's; the row is
        then finished. A failure before the service accepts reopens the request. A
        failure after it may have accepted marks the request ``unconfirmed``.
        """
        now = _now_ms() if now_ms is None else now_ms
        rid, decision, _claimed = _decide_fields(payload)
        facts.update(request_id=rid, decision=decision)
        project = self._scope(actor, projects)
        project_id = project.project_id
        if not actor.grants.allows(project_id, "approver"):
            raise RunError(403, "forbidden", "this needs the approver role on the project")
        # The service's state is read before the request lock is taken, and no service call is made under it.
        status = self._link(projects).status if decision == "approve" else None
        decider = _decider(actor)
        try:
            with self.request_store.transaction(now) as txn:
                row = self._pending_row(txn.data, rid, project_id, now)
                if row["requester_key"] == _principal_key(actor):
                    raise RunError(403, "self_approval_refused",
                                   "you cannot decide your own request; another approver must do it")
                effective = self._policy(project_id)
                digest = decision_digest(row, decision, project_id, effective.policy_version)
                facts.update(level=effective.runs.level, policy_version=effective.policy_version,
                             request_sha256=row["text_sha256"], request_length=len(row["text"]),
                             project_id=project_id)
                _check_assured(assured_digest, digest)
                if decision == "reject":
                    row.update(status=requests_store.REJECTED, decided_by=decider, decided_at=now)
                    txn.commit()
                    facts.update(outcome="rejected")
                    return {"schema": SCHEMA_DECISION, "id": rid, "status": requests_store.REJECTED,
                            "run_session": None, "replayed": False}
                if row.get("inference") != self._inference_binding(status):
                    raise RunError(409, "inference_changed",
                                   "The model selection changed since this request was queued. Ask for a new request.")
                requester = self._requester_now(row)
                runs = effective.runs
                if (not requester.grants.allows(project_id, runs.start)
                        or (not _plain_request(row["text"]) and not requester.grants.allows(project_id, "owner"))):
                    row.update(status=requests_store.REVOKED, decided_by=decider, decided_at=now)
                    txn.commit()
                    facts.update(outcome="requester_not_allowed")
                    raise RunError(409, "requester_not_allowed",
                                   "the person who asked no longer has the role this project needs to start "
                                   "runs, so the request was closed")
                if runs.quota_required:
                    _require_quota(project, now)
                plan = self._request_plan(row, governed_version=effective.policy_version, level=runs.level)
                self._check_continue(requester, plan, self.map.read()["sessions"], None, checked=True)
                row.update(status=requests_store.APPROVING, approving_at=now, approving_by=decider,
                           policy_version=effective.policy_version)
                txn.commit()
                requester_label = row["requester"].get("label") or ""
        except requests_store.StoreError as exc:
            raise RunError(exc.status, exc.code, exc.message, reason="run_requests") from exc
        try:
            if plan.session is not None and self._entry(self.map.read()["sessions"], plan.session,
                                                        project_id) is None:
                self._record(plan.session)  # 404 if the service does not know the run
            result = self._start(requester, plan, facts, now, status=status, approved_by=actor, checked=True)
        except RunError:
            self._release_approval(rid, decider, now, facts)
            raise
        self._finish_approval(rid, decider, now, result["session"])
        facts.update(outcome="approved")
        return {"schema": SCHEMA_DECISION, "id": rid, "status": requests_store.APPROVED,
                "run_session": result["session"], "replayed": result.get("replayed", False),
                "recorded": result.get("recorded", True), "requester": requester_label}

    def _release_approval(self, rid: str, decider: dict[str, Any], now: int, facts: dict[str, Any]) -> None:
        """After a failed approval: reopen the request, or close it as unconfirmed if the service may have taken it."""
        with self.request_store.transaction(now) as txn:
            row = txn.data["requests"].get(rid)
            if row is None or row["status"] != requests_store.APPROVING:
                return
            if facts.get("outcome") == "unconfirmed":
                row.update(status=requests_store.UNCONFIRMED, decided_by=decider, decided_at=now)
            else:
                row.update(status=requests_store.PENDING, approving_at=None, approving_by=None)
            txn.commit()

    def _finish_approval(self, rid: str, decider: dict[str, Any], now: int, run_session: str) -> None:
        with self.request_store.transaction(now) as txn:
            row = txn.data["requests"].get(rid)
            if row is None:
                return
            row.update(status=requests_store.APPROVED, decided_by=decider, decided_at=now,
                       run_session=run_session, approving_at=None, approving_by=None)
            txn.commit()

    def _close_request(self, rid: str, status: str, decider: dict[str, Any], now: int,
                       facts: dict[str, Any], *, outcome: str) -> dict[str, Any]:
        try:
            with self.request_store.transaction(now) as txn:
                row = txn.data["requests"].get(rid)
                if row is None or requests_store.effective_status(row, now) != requests_store.PENDING:
                    raise RunError(409, "run_request_closed", "this request is no longer waiting for a decision")
                row.update(status=status, decided_by=decider, decided_at=now)
                txn.commit()
        except requests_store.StoreError as exc:
            raise RunError(exc.status, exc.code, exc.message, reason="run_requests") from exc
        facts.update(outcome=outcome)
        return {"schema": SCHEMA_DECISION, "id": rid, "status": status, "run_session": None,
                "replayed": False}

    def cancel_request(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any,
                       facts: dict[str, Any], *, now_ms: int | None = None) -> dict[str, Any]:
        now = _now_ms() if now_ms is None else now_ms
        if not isinstance(payload, dict) or set(payload) != _CANCEL_REQUEST_KEYS:
            raise RunError(400, "invalid_run_request", "cancel takes one field: id")
        rid = _request_id(payload["id"])
        facts["request_id"] = rid
        project = self._scope(actor, projects)
        facts["project_id"] = project.project_id
        record = self._request_record(rid, project.project_id)
        if record["requester_key"] != _principal_key(actor):
            raise RunError(403, "run_request_not_yours", "only the person who asked can cancel this request")
        if requests_store.effective_status(record, now) != requests_store.PENDING:
            raise RunError(409, "run_request_closed", "this request is no longer waiting for a decision")
        self._close_request(rid, requests_store.CANCELLED, _decider(actor), now, facts, outcome="cancelled")
        return {"schema": SCHEMA_REQUEST_CANCEL, "id": rid, "status": requests_store.CANCELLED,
                "replayed": False}

    def _request_record(self, rid: str, project_id: str) -> dict[str, Any]:
        try:
            data = self.request_store.read()
        except requests_store.StoreError as exc:
            raise RunError(exc.status, exc.code, exc.message, reason="run_requests") from exc
        record = data["requests"].get(rid)
        if record is None or record["project_id"] != project_id:
            raise RunError(404, "run_request_not_found", "no such run request")
        return record

    def attention_items(self, actor: Actor, projects: tuple[ProjectRegistration, ...], *,
                        now: int | None = None) -> list[dict[str, Any]]:
        """Pending requests this approver may decide, for the attention inbox. Reads only, never fails the inbox."""
        now = _now_ms() if now is None else now
        try:
            project = self._project(projects)
            if not actor.grants.allows(project.project_id, "approver"):
                return []
            data = self.request_store.read()
        except (RunError, requests_store.StoreError):
            return []
        key = _principal_key(actor)
        return [{"id": record["id"], "project_id": record["project_id"],
                 "requester": _text(record["requester"].get("label"), TITLE_MAX),
                 "created_at": record["created_at"]}
                for record in data["requests"].values()
                if record["project_id"] == project.project_id and record["requester_key"] != key
                and requests_store.effective_status(record, now) == requests_store.PENDING]

    def run_attention(self, actor: Actor, projects: tuple[ProjectRegistration, ...], *,
                      now: int | None = None) -> tuple[list[dict[str, Any]], dict[tuple[str, str], str]]:
        """Run items for the inbox: outcomes of the caller's own runs, turns others sent on them, and
        the outcomes of the caller's own run requests.

        Returns ``(items, titles)``. Each item has ``occurrence_id``, ``kind`` (``run`` or
        ``run_update``), ``rank`` (``action`` or ``aware``), ``project_id``, ``intent_id`` (the
        run's session, or the request's ID), ``label`` and ``since``. Read only: the ownership
        map, the service's record files and the request file, each re-read only when its stat
        changes. The service is never called, so this is cheap on every inbox poll.
        Owner sessions (started in the terminal) are not included.
        """
        now = _now_ms() if now is None else now
        try:
            project = self._project(projects)
        except RunError:
            return [], {}
        project_id = project.project_id
        if actor.grants.role(project_id) is None:
            return [], {}
        try:
            sessions = self.map.read()["sessions"]
            requests = self._requests_snapshot()["requests"]
        except (RunError, requests_store.StoreError):
            return [], {}
        items: list[dict[str, Any]] = []
        titles: dict[tuple[str, str], str] = {}
        own = [entry for entry in sessions.values()
               if entry.get("project_id") == project_id and actor.owns(entry)]
        own.sort(key=lambda entry: entry.get("last_request_at") or 0, reverse=True)
        for entry in own[:ATTENTION_RUNS]:
            session_items, title = self._run_items(entry, now)
            items.extend(session_items)
            if title is not None:
                titles[(project_id, entry["session"])] = title
        key = _principal_key(actor)
        decided = [row for row in requests.values()
                   if row.get("project_id") == project_id and row.get("requester_key") == key
                   and row.get("status") in (requests_store.APPROVED, requests_store.REJECTED)
                   and now - int(row.get("decided_at") or 0) <= ATTENTION_WINDOW_MS]
        decided.sort(key=lambda row: int(row.get("decided_at") or 0), reverse=True)
        for row in decided[:ATTENTION_REQUESTS]:
            approved = row["status"] == requests_store.APPROVED
            intent = row.get("run_session") if approved and isinstance(row.get("run_session"), str) else row["id"]
            items.append(_outcome(project_id, intent, f"runreq:{row['id']}:{row['status']}", "run_request_outcome",
                                  "aware", "Your run request was approved" if approved
                                  else "Your run request was rejected", int(row.get("decided_at") or 0)))
            titles.setdefault((project_id, intent), "Run request")
        return items, titles

    def _run_items(self, entry: dict[str, Any], now: int) -> tuple[list[dict[str, Any]], str | None]:
        """Items for one run the caller started: others' turns, and how its latest turn ended."""
        session = entry["session"]
        project_id = entry["project_id"]
        record, mtime = self._cached_record(session)
        title = _text(_first_request(record), TITLE_MAX) if record is not None else None
        items: list[dict[str, Any]] = []
        turns = [turn for turn in entry.get("turns") or [] if isinstance(turn, dict)]
        for turn in turns:
            if (turn.get("issuer"), turn.get("subject")) == (entry.get("issuer"), entry.get("subject")):
                continue
            at = int(turn.get("at") or 0)
            if now - at > ATTENTION_WINDOW_MS:
                continue
            sender = _text(turn.get("label"), TITLE_MAX) or "Someone"
            items.append(_outcome(project_id, session, f"run:{session}:{_turn_key(turn)}:continued", "run_update",
                                  "aware", f"{sender} continued your run", at))
        if record is None or not turns:
            return items, title
        last = turns[-1]
        state = record.get("state")
        key = _turn_key(last)
        if state in ("failed", "interrupted") and not last.get("cancelled_by_creator"):
            label = "The run failed" if state == "failed" else "The run was interrupted"
            items.append(_outcome(project_id, session, f"run:{session}:{key}:stopped", "run", "action", label, mtime))
        elif state == "finished":
            items.append(_outcome(project_id, session, f"run:{session}:{key}:finished", "run_update", "aware",
                                  "The run finished", mtime))
        return items, title

    def _cached_record(self, session: str) -> tuple[dict[str, Any] | None, int]:
        """The service's record for a session and its mtime in ms, re-read only when the file's stat changes."""
        key = _stat_key(self.socket.parent / f"{session}.json")
        if key is None:
            return None, 0
        with self._cache_lock:
            hit = self._records.get(session)
        if hit is None or hit[0] != key:
            hit = (key, self._read_record(session))
            with self._cache_lock:
                self._records[session] = hit
                while len(self._records) > RECORD_CACHE_MAX:
                    self._records.pop(next(iter(self._records)))
        return hit[1], int(key[3] // 1_000_000)

    def _requests_snapshot(self) -> dict[str, Any]:
        """The run request record, re-read only when the file's stat changes."""
        key = _stat_key(self.request_store.path)
        with self._cache_lock:
            cached = self._requests
        if key is not None and cached is not None and cached[0] == key:
            return cached[1]
        data = self.request_store.read()
        with self._cache_lock:
            self._requests = (key, data)
        return data

    def cancel(self, actor: Actor, projects: tuple[ProjectRegistration, ...], payload: Any,
               facts: dict[str, Any]) -> dict[str, Any]:
        project = self._scope(actor, projects)
        project_id = project.project_id
        facts["project_id"] = project_id
        if not isinstance(payload, dict) or set(payload) != {"session"}:
            raise RunError(400, "invalid_run_request", "cancel takes one field: session")
        session = _session_id(payload["session"])
        facts["session"] = session
        link = self._link(projects)
        entry = self._entry(self.map.read()["sessions"], session, project_id)
        if not may_use(actor, project_id, entry):
            raise RunError(403, "run_not_visible", "this run is not visible to you")
        if link.status.get("active_session") != session:
            raise RunError(409, "run_not_active", "this run is not running")
        reply = self._rpc("cancel", session=session)
        if reply.get("ok") is not True:
            raise RunError(503, "agent_service_unavailable", "The agent service could not cancel the run.",
                           reason="service_error")
        if reply.get("cancelled") is not True:
            facts.update(outcome="not_active")
            raise RunError(409, "run_not_active", "this run is not running")
        facts.update(outcome="cancelled")
        self._mark_cancelled(session, actor)
        return {"schema": SCHEMA_CANCEL, "session": session, "cancelled": True}

    def _mark_cancelled(self, session: str, actor: Actor) -> None:
        """Note on the run's last turn who cancelled it, so attention does not report the creator's own cancel."""
        try:
            with self.map.transaction() as txn:
                entry = txn.data["sessions"].get(session)
                if entry is None or not entry["turns"]:
                    return
                entry["turns"][-1]["cancelled_by_creator"] = actor.owns(entry)
                txn.commit()
        except RunError:
            LOGGER.warning("the cancel of run %s could not be noted in the run ownership record", session)


def _check_assured(assured: str | None, digest: str) -> None:
    if assured is None:
        raise RunError(403, "assurance_required",
                       "review the run first: the policy requires an assurance level before it is sent")
    if assured != digest:
        raise RunError(409, "stale_assurance", "the run differs from the one you reviewed; review it again")


def _decider(actor: Actor) -> dict[str, Any]:
    """Who decided a request, as stored: a label and a principal key, never the raw subject."""
    return {"label": actor.label[:TITLE_MAX], "key": _principal_key(actor)}


def _principal_key(actor: Actor) -> str:
    return hashlib.sha256(f"{actor.issuer}\n{actor.subject}".encode()).hexdigest()


def _may_continue(actor: Actor, project_id: str, entry: dict[str, Any] | None) -> bool:
    """Who may continue a run: its creator, as a contributor; anyone else only with owner or operator access.

    A run with no creator (a terminal session, or one the map does not know) needs owner or operator access.
    """
    if entry is None:
        return actor.grants.system_allowed or actor.grants.allows(project_id, "owner")
    return may_use(actor, project_id, entry)



def _plain_request(text: str) -> bool:
    """Plain text, or a coordinated request. Every other slash command runs owner-only work."""
    stripped = text.lstrip()
    return not stripped.startswith("/") or stripped.startswith("/coordinate ")


def _submit_intent(payload: Any) -> str | None:
    """The goal a run is for (``intent_id``), when the request names one."""
    value = payload.get("intent_id") if isinstance(payload, dict) else None
    if value is None:
        return None
    if not isinstance(value, str) or not _INTENT_RE.fullmatch(value):
        raise RunError(400, "invalid_run_request", "the goal ID is not valid")
    return value


def _submit_omit(payload: Any) -> bool:
    """Whether the person chose to send the request without the goal's map (``omit_instruction``)."""
    value = payload.get("omit_instruction") if isinstance(payload, dict) else None
    if value is None:
        return False
    if type(value) is not bool:
        raise RunError(400, "invalid_run_request", "omit_instruction must be true or false")
    return value


@dataclass(frozen=True)
class _RunInstruction:
    """A goal's instruction state for a run: ``confirmed`` (requirements to send), ``carried`` (a note
    only) or ``none``."""

    state: str
    digest: str | None = None
    requirements: str | None = None
    note: str | None = None
    # The digest of a carried map (not in effect, so never part of a binding); shown in the preview.
    carried_digest: str | None = None


def _goal_instruction(project: ProjectRegistration, intent_id: str) -> _RunInstruction:
    """The goal's instruction state for a run. Refuses a goal not in this project, and a map with blocking findings."""
    store = OutcomeStore(project.root, state_dir=project.state_dir)
    try:
        state = store.read_snapshot()
        state.intent(intent_id)
        links = state.project_links_for(intent_id)
        if links and not any(link.payload.get("project_id") == project.project_id for link in links):
            raise RunError(404, "goal_not_found", "this goal is not visible in this project")
        found = core_instruction.requirements_for_run(store, intent_id, scope_root=str(project.root))
        if found is not None:
            requirements, digest = found
            return _RunInstruction("confirmed", digest, requirements, None)
        carried = core_instruction.carry_for_run(store, intent_id)
        if carried is None:
            return _RunInstruction("none")
        return _RunInstruction("carried", note=carried[1], carried_digest=carried[0])
    except OutcomeNotFoundError:
        raise RunError(404, "goal_not_found", "this goal is not in this project") from None
    except core_instruction.InstructionError as exc:
        raise RunError(exc.status, exc.code, str(exc), details=_findings_facts(exc.details)) from None
    except OutcomeError:
        raise RunError(503, "goal_unavailable", "the goal could not be read") from None


def _findings_facts(details: Any) -> dict[str, Any] | None:
    """The blocking findings of a refused map, as the site shows them (code, nodes, message)."""
    if not isinstance(details, list):
        return None
    return {"findings": [{"code": item.get("code"), "nodes": item.get("nodes"), "message": item.get("message")}
                         for item in details if isinstance(item, dict)]}


def _apply_instruction(text: str, instruction: _RunInstruction, *, omit: bool) -> tuple[str, str | None, dict[str, Any]]:
    """The run text for a goal's instruction state: ``(text, instruction digest, facts for the preview)``.

    Sending without the map (``omit``) sends the person's text alone, and the preview says so. The map's
    digest is then not part of the binding, the same as a goal with no map.
    """
    if instruction.state == "confirmed" and not omit:
        requirements = instruction.requirements or ""
        combined = _with_instruction(text, requirements)
        return combined, instruction.digest, _instruction_facts("confirmed", instruction.digest, text, requirements)
    if instruction.state == "confirmed":
        return text, None, _instruction_facts("omitted", None, text, None)
    if instruction.state == "carried":
        combined = _with_instruction(text, instruction.note or "", state="carried")
        return combined, None, _instruction_facts("carried", instruction.carried_digest, text, None)
    return text, None, _instruction_facts("none", None, text, None)


def _instruction_facts(state: str, digest: str | None, text: str, requirements: str | None) -> dict[str, Any]:
    """What the preview shows about a goal's map: its state, digest and the length of what would be sent."""
    rendered = len(requirements) if requirements is not None else 0
    combined = len(text) + (2 + rendered if requirements is not None else 0)
    return {"state": state, "digest": digest, "rendered_length": rendered,
            "combined_length": combined, "limit": REQUEST_MAX,
            "fits": combined <= REQUEST_MAX and _stored_fits(text, requirements)}


def _stored_fits(text: str, requirements: str | None) -> bool:
    combined = text if requirements is None else f"{text}\n\n{requirements}"
    return len(json.dumps(combined, ensure_ascii=False).encode("utf-8")) <= REQUEST_STORED_MAX + 2


_INSTRUCTION_REFUSALS = frozenset({"instruction_too_long", "instruction_blocked"})


def _with_instruction(user_text: str, requirements: str, *, state: str = "confirmed") -> str:
    """The person's message, a blank line, then the goal's requirements or note.

    Refused when the result is too large to send. The refusal's details give the sizes, so the site
    can say how much to cut, or offer to send without a confirmed map.
    """
    combined = f"{user_text}\n\n{requirements}"
    if (len(combined) > REQUEST_MAX
            or len(json.dumps(combined, ensure_ascii=False).encode("utf-8")) > REQUEST_STORED_MAX + 2):
        raise RunError(400, "instruction_too_long",
                       "the goal's instruction map plus this request is too long to send as one run request; "
                       "shorten the request, or send it without the map",
                       details={"state": state, "rendered_length": len(requirements),
                                "message_length": len(user_text), "combined_length": len(combined),
                                "limit": REQUEST_MAX, "fits": False})
    return combined


def _require_quota(project: ProjectRegistration, now: int) -> None:
    try:
        store = OutcomeStore(project.root, state_dir=project.state_dir)
        if not store.journal.exists():
            active: set[str] = set()
        else:
            active = active_hard_window_ids(store.read_snapshot(), at_ms=now)
    except (OutcomeError, OSError, ValueError) as exc:
        raise RunError(503, "quota_unavailable", "the quota record cannot be read, so runs are paused") from exc
    if not active:
        raise RunError(409, "quota_window_required",
                       "this project requires an active quota window before runs start, and none is active")


def _policy_sentence(runs: gate_policy.RunPolicy) -> str:
    start = {"owner": "Only the owner", "approver": "Approvers and owners",
             "contributor": "Contributors and above"}[runs.start]
    level = {"confirm": "Confirm", "reauthenticate": "Re-authenticate", "physical": "Physical"}[runs.level]
    if runs.approval == "approver":
        who = (f"people below approver send a request, which an approver other than the requester decides at the "
               f"{level} level; approvers and owners start runs directly at that level")
    else:
        who = f"the person who starts a run confirms it at the {level} level"
    quota = "; a quota window must be active" if runs.quota_required else ""
    return f"{start} may start runs; {who}{quota}."


def _check_rate(sessions: dict[str, Any], actor: Actor, now: int) -> None:
    recent = [turn["at"] for entry in sessions.values() for turn in entry["turns"]
              if turn.get("issuer") == actor.issuer and turn.get("subject") == actor.subject
              and now - turn["at"] < SUBMIT_WINDOW_S * 1000]
    if len(recent) >= SUBMIT_LIMIT:
        retry = max(1, int((min(recent) + SUBMIT_WINDOW_S * 1000 - now) / 1000) + 1)
        raise RunError(429, "rate_limited", "too many runs started; try again later",
                       headers={"Retry-After": str(retry)})


def _note_plan(facts: dict[str, Any], plan: StartPlan, actor: Actor) -> None:
    facts.update(project_id=plan.project_id, request_length=len(plan.text), request_sha256=plan.text_sha,
                 approval=plan.approval, level=plan.level if plan.governed else None,
                 policy_version=plan.policy_version)
    if plan.governed:
        facts.update(binding_digest=plan.digest, assurance_policy_version=plan.policy_version)


def _submit_fields(payload: Any) -> tuple[str, str | None, int, str]:
    if (not isinstance(payload, dict) or set(payload) - _SUBMIT_KEYS
            or "request" not in payload or "idempotency_key" not in payload):
        raise RunError(400, "invalid_run_request",
                       "send request and idempotency_key; session and timeout_seconds are optional")
    text = payload["request"]
    if not isinstance(text, str) or not text.strip() or len(text) > REQUEST_MAX:
        raise RunError(400, "invalid_run_request", f"send a request of 1–{REQUEST_MAX} characters")
    if HIDDEN_CHARS_RE.search(text):
        raise RunError(400, "invalid_run_request",
                       "the request contains control or bidirectional characters; remove them and send it again")
    if len(json.dumps(text, ensure_ascii=False).encode("utf-8")) > REQUEST_STORED_MAX + 2:
        raise RunError(400, "invalid_run_request", "the request is too large to store")
    requested = payload.get("session")
    if requested is not None:
        requested = _session_id(requested)
    timeout = payload.get("timeout_seconds", TIMEOUT_DEFAULT_S)
    if isinstance(timeout, bool) or type(timeout) is not int or not 1 <= timeout <= TIMEOUT_MAX_S:
        raise RunError(400, "invalid_run_request", f"the timeout must be 1–{TIMEOUT_MAX_S} whole seconds")
    key = payload["idempotency_key"]
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        raise RunError(400, "invalid_run_request", "the idempotency key is not valid")
    digest = payload.get("binding_digest")
    if digest is not None and (not isinstance(digest, str) or not _HASH_RE.fullmatch(digest)):
        raise RunError(400, "invalid_run_request", "binding_digest is invalid")
    return text, requested, timeout, key


def _decide_fields(payload: Any) -> tuple[str, str, str | None]:
    """The request ID and decision. The digest the approver saw is checked by the caller, not here."""
    if not isinstance(payload, dict) or not {"id", "decision"} <= set(payload) or set(payload) - _DECIDE_KEYS:
        raise RunError(400, "invalid_run_request", "send id and decision: approve or reject")
    rid = _request_id(payload["id"])
    decision = payload["decision"]
    if decision not in ("approve", "reject"):
        raise RunError(400, "invalid_run_request", "decision must be approve or reject")
    claimed = payload.get("binding_digest")
    if claimed is not None and (not isinstance(claimed, str) or not _HASH_RE.fullmatch(claimed)):
        raise RunError(400, "invalid_run_request", "binding_digest is invalid")
    return rid, decision, claimed


def _request_id(value: Any) -> str:
    if not isinstance(value, str) or not _SESSION_RE.fullmatch(value):
        raise RunError(400, "invalid_run_request", "the request ID is not valid")
    return value


def _submit_result(session: str, *, replayed: bool, timeout: int) -> dict[str, Any]:
    return {"schema": SCHEMA_SUBMIT, "session": session, "state": "running", "replayed": replayed,
            "timeout_seconds": timeout}


def _find_replay(sessions: dict[str, Any], actor: Actor, key_sha: str,
                 now: int) -> tuple[str, dict[str, Any]] | None:
    for session, entry in sessions.items():
        for turn in entry["turns"]:
            if (turn.get("key") == key_sha and turn.get("issuer") == actor.issuer
                    and turn.get("subject") == actor.subject and now - turn["at"] <= IDEMPOTENCY_TTL_S * 1000):
                return session, turn
    return None


def _entry_bytes(entry: dict[str, Any]) -> int:
    return len(json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def _creator_key(entry: dict[str, Any]) -> str:
    if entry.get("issuer") is None:
        return "(owner sessions)"
    return f"{entry.get('issuer')}\n{entry.get('subject')}"


def _victim(sessions: dict[str, Any], keep: set[Any]) -> dict[str, Any] | None:
    """The oldest finished entry of the principal with the most entries. Only that principal loses a run."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for session, entry in sessions.items():
        if session not in keep:
            groups.setdefault(_creator_key(entry), []).append(entry)
    if not groups:
        return None
    biggest = max(groups.values(), key=lambda group: (len(group), -min(e["created_at"] for e in group)))
    return min(biggest, key=lambda entry: entry["created_at"])


def _make_room(data: dict[str, Any], sessions: dict[str, Any], *, keep: set[Any], incoming: int) -> None:
    """Evict finished entries until a new one fits in the entry and byte limits.

    Entries in ``keep`` (the running turn, and the run being continued) are never evicted. Eviction takes the oldest finished
    entry of the principal with the most entries, so one busy principal
    evicts its own history before anyone else's. An evicted run becomes an
    owner session, and the history floor records how far back that goes.
    """
    total = sum(_entry_bytes(entry) for entry in sessions.values())
    while len(sessions) >= MAX_SESSIONS or total + incoming > MAP_BYTES:
        victim = _victim(sessions, keep)
        if victim is None:
            raise RunError(503, "session_map_full", "the run ownership record is full", reason="session_map")
        total -= _entry_bytes(victim)
        del sessions[victim["session"]]
        data["history_floor"] = max(int(data.get("history_floor") or 0), int(victim["created_at"]))


def _state(record: dict[str, Any], busy: bool) -> str:
    return _state_value(record.get("state"), busy)


def _state_value(raw: Any, busy: bool) -> str:
    if raw not in {"running", "finished", "failed", "interrupted"}:
        return "unknown"
    if raw == "running" and not busy:
        return "interrupted"
    return raw


def _first_request(record: dict[str, Any] | None) -> str:
    """The first request sent in a run, as the browser may show it (the run's title)."""
    if record is None:
        return ""
    return next((text for role, text in _messages(record) if role == "You"), "")


def _features(status: dict[str, Any]) -> frozenset[str]:
    """The optional protocol-1 additions the service reports in its status reply. Old services report none."""
    value = status.get("features")
    if not isinstance(value, list):
        return frozenset()
    return frozenset(item for item in value if isinstance(item, str))


def _requested_by(actor: Actor) -> str:
    """The attribution text the service records on the turn and uses as the journal actor of its writes."""
    if actor.issuer == LOCAL_ISSUER:
        return "local-token"
    value = f"oidc:{actor.subject}@{actor.issuer}"
    if value.isprintable() and len(value) <= 200:
        return value
    return f"oidc:{_principal_key(actor)}"


def _turn_key(turn: dict[str, Any]) -> str:
    """A turn's stable identity: its service turn ID, or its time and text hash for turns recorded before IDs."""
    turn_id = turn.get("turn_id")
    if isinstance(turn_id, str) and _SESSION_RE.fullmatch(turn_id):
        return turn_id
    return f"{int(turn.get('at') or 0)}-{str(turn.get('sha256') or '')[:16]}"


def _outcome(project_id: str, intent_id: str, occurrence_id: str, kind: str, rank: str, label: str,
             since: int) -> dict[str, Any]:
    return {"occurrence_id": occurrence_id, "kind": kind, "rank": rank, "project_id": project_id,
            "intent_id": intent_id, "label": label[:300], "since": int(since or 0)}


def _messages(record: dict[str, Any]) -> list[tuple[str, str]]:
    rows = []
    for item in record.get("messages") or []:
        if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) and isinstance(item[1], str):
            rows.append((item[0][:40], browser_text(item[1])[:MESSAGE_MAX]))
    return rows


def _activity(record: dict[str, Any]) -> list[tuple[str, Any]]:
    raw = record.get("activity")
    if not isinstance(raw, dict):
        return []
    return [(value[0], value[1]) for value in raw.values()
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)]


def _int(value: Any) -> int:
    return value if type(value) is int and value >= 0 else 0


def _render_plan(data: Any) -> dict[str, Any] | None:
    try:
        plan = Plan.parse(json.dumps(data))
    except (TypeError, ValueError):
        return None

    def assignment(item: Any) -> dict[str, str]:
        return {"title": _text(item.title, 80), "task": _text(item.task, MESSAGE_MAX)}

    return {"goal": _text(plan.goal, 400), "kind": _text(plan.kind, 40), "boundary": _text(plan.boundary, 400),
            "workers": [assignment(item) for item in plan.workers],
            "follow_up": assignment(plan.follow_up) if plan.follow_up else None}


def _inference_view(selection: Any) -> dict[str, Any] | None:
    if not isinstance(selection, dict) or "model_override" not in selection:
        return None
    result = {"model_override": _text(selection["model_override"], 200) or None,
              "profile_id": _text(selection.get("profile_id"), 48) or None}
    roles = selection.get("role_models")
    if isinstance(roles, dict):
        result["role_models"] = {role: _text(roles[role], 200) for role in MODEL_ROLES if role in roles}
    return result


def _render(record: dict[str, Any], *, session: str, project: ProjectRegistration,
            entry: dict[str, Any] | None, actor: Actor, busy: bool, owner_known: bool = True,
            may_start: bool = True) -> dict[str, Any]:
    """The browser's view of a run. Mirrors what the TUI shows for a service session."""
    state = _state(record, busy)
    workers: dict[str, dict[str, Any]] = {}
    known: set[str] = set()
    plan = None
    phase = ""
    goal = None
    for kind, data in _activity(record):
        try:
            if kind == "worker" and isinstance(data, list) and len(data) >= 4 and isinstance(data[0], str):
                row = workers.setdefault(data[0][:64], _worker_row(data[0][:64]))
                row.update(title=_text(data[1], 80), status=_text(data[2], 40), detail=_text(data[3], 400))
                known.add(data[0][:64])
            elif kind == "worker_counts" and isinstance(data, list) and len(data) == 3 and isinstance(data[0], str):
                row = workers.setdefault(data[0][:64], _worker_row(data[0][:64]))
                row.update(calls=_int(data[1]), edits=_int(data[2]))
            elif kind == "worker_role" and isinstance(data, list) and len(data) == 2 and isinstance(data[0], str):
                row = workers.setdefault(data[0][:64], _worker_row(data[0][:64]))
                row["role"] = ROLE_LABELS.get(data[1], "Agent")
            elif kind == "edit_report" and isinstance(data, list) and len(data) == 2 and isinstance(data[0], str):
                changes = [_text(change, 300) for change in data[1] if isinstance(change, str)][-10:]
                row = workers.setdefault(data[0][:64], _worker_row(data[0][:64]))
                row["changes"] = [change for change in changes if change]
            elif kind == "activity_phase" and isinstance(data, str):
                phase = _text(data, 200)
            elif kind == "project_status" and isinstance(data, dict):
                goal = _goal(data)
            elif kind == "plan":
                plan = _render_plan(data)
        except (TypeError, ValueError):
            continue
    agents = [workers[key] for key in workers if key in known][:WORKER_LIMIT]
    for row in agents:
        row["changes"] = row["changes"][-CHANGE_LIMIT:]
    running = [row for row in agents if row["status"] == "Running"]
    turn_running = state == "running"
    messages = []
    for role, text in _messages(record):
        if role in HIDDEN_ROLES or role in WORKLOG_HIDDEN_ROLES:
            continue
        if plan is not None and role in PLAN_ROLES:
            continue
        messages.append({"role": role, "text": text})
    turns = [{"at": turn["at"], "by": _text(turn.get("label"), TITLE_MAX),
              "inference": _inference_view(turn.get("inference")),
              "mine": actor.owns({"issuer": turn.get("issuer"), "subject": turn.get("subject")}),
              "length": _int(turn.get("length")), "sha256": _text(turn.get("sha256"), 64),
              "approved_by": _text((turn.get("approved_by") or {}).get("label"), TITLE_MAX)
              if isinstance(turn.get("approved_by"), dict) else None}
             for turn in (entry["turns"] if entry else [])]
    creator = entry is not None and entry.get("issuer") is not None
    allowed = may_use(actor, project.project_id, entry)
    return {
        "schema": SCHEMA_RUN, "session": session, "state": state, "busy": busy,
        "project": {"id": project.project_id, "name": project.name},
        "started_by": ({"label": _text(entry.get("label"), TITLE_MAX), "mine": actor.owns(entry)}
                       if creator else None),
        "owner_session": not creator,
        "owner_known": owner_known,
        "turns": turns[-MAX_TURNS:],
        "controls": {"continue": allowed and state != "running" and may_start,
                     "cancel": allowed and busy},
        "goal": goal,
        "status": {
            "coordinator": (("Waiting" if running else "Working") if turn_running else "Idle"),
            "phase": phase if turn_running else "",
            "active_agent": running[0] if turn_running and running else None,
            "active_workers": len(running),
            "totals": {"calls": sum(row["calls"] for row in agents), "edits": sum(row["edits"] for row in agents)},
        },
        "plan": plan,
        "project_status": (f"{goal['state']} · {goal['label']}" if goal else None),
        "messages": messages,
        "agents": agents,
    }


def _worker_row(worker_id: str) -> dict[str, Any]:
    return {"id": worker_id, "title": "", "status": "", "detail": "", "role": "Agent",
            "calls": 0, "edits": 0, "changes": []}


def _goal(data: dict[str, Any]) -> dict[str, Any] | None:
    intent_id = _text(data.get("intent_id"), 128)
    if not intent_id:
        return None
    label = (useful_goal(data.get("interpretation")) or useful_goal(data.get("requested_outcome"))
             or "Goal summary unavailable")
    state = _text(data.get("state"), 40).replace("_", " ").capitalize() or "Unknown"
    return {"intent_id": intent_id, "state": state, "label": browser_text(label)[:400]}


__all__ = [
    "Actor", "LOCAL_LABEL", "LOCAL_SUBJECT", "NOT_CONNECTED", "RunBridge", "RunError", "SessionMap",
    "StartPlan", "StreamSlots", "browser_text", "local_actor", "may_use", "run_binding",
]
