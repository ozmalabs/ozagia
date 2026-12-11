"""Shared fixtures for the agent-service tests: a real protocol-1 service on a temp socket.

Registered for every test by conftest.py. Only the model workflow is replaced.
"""

from __future__ import annotations

import json
import shutil
import socketserver
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest

from ozagia.core import access as core_access
from ozagia.core.agent_bridge import Actor
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.harness import agent_service as service_module
from ozagia.harness.agent_service import call
from ozagia.harness.coordinator import Assignment, Plan

ISSUER = "https://idp.example/"
PROJECT = "proj"


# --------------------------------------------------------------------------- #
# fixtures: a real protocol-1 service with a fake model workflow
# --------------------------------------------------------------------------- #
class Turns:
    """Controls the fake workflow. A turn waits until the test finishes it or it is cancelled."""

    def __init__(self) -> None:
        self.gates: dict[str, threading.Event] = {}
        self.started: list[tuple[str, str]] = []
        self.actors: list[tuple[str, str]] = []  # (session, journal actor the workflow was given)
        self.fail_next = False
        self.lock = threading.Lock()

    def finish(self, session: str) -> None:
        self.gates[session].set()

    def release_all(self) -> None:
        for gate in list(self.gates.values()):
            gate.set()

    def count(self, session: str | None = None) -> int:
        return sum(1 for sid, _ in self.started if session is None or sid == session)


def _workflow(turns: Turns):
    class FakeWorkflow:
        def __init__(self, workspace, exe, options, emit, *, session_id=None, cancellation=None,
                     messages=(), **_kwargs):
            self.emit, self.session_id, self.cancellation = emit, session_id, cancellation
            with turns.lock:
                turns.actors.append((session_id, workspace.store.actor))
            self.gate = threading.Event()
            with turns.lock:
                turns.gates[session_id] = self.gate

        def submit(self, request, prompt=None, follow_up=None):
            with turns.lock:
                turns.started.append((self.session_id, request))
                fail = turns.fail_next
                turns.fail_next = False
            self.cancellation.bind(self.gate.set)
            worker = uuid.uuid4().hex
            self.emit("project_status", {"intent_id": "goal-1", "state": "open",
                                         "requested_outcome": "Ship the fix", "interpretation": None})
            self.emit("activity_phase", "Checking scope")
            self.emit("worker", (worker, "Survey code", "Running", "reading the repo", uuid.uuid4().hex))
            self.emit("worker_role", (worker, "investigation"))
            self.emit("worker_counts", (worker, 3, 1))
            self.emit("edit_report", (worker, "scorer.py"))
            self.emit("plan", Plan("Ship the fix", (Assignment("Survey code", "read the repo"),), None))
            self.emit("message", ("Backend", "transport detail"))
            self.emit("message", ("Coordinator", f"Working on: {request[:40]}"))
            self.gate.wait(15)
            if fail:
                raise ValueError("model unavailable")
            self.emit("worker", (worker, "Survey code", "Finished", "read the repo", None))

    return FakeWorkflow


class Service:
    def __init__(self, root: Path, socket_path: Path, turns: Turns, agent, server) -> None:
        self.root, self.socket, self.turns, self.agent, self.server = root, socket_path, turns, agent, server
        self.record_dir = socket_path.parent

    def send(self, op: str, **data):
        return call(self.socket, op, timeout=5, **data)

    def record_path(self, session: str) -> Path:
        return self.record_dir / f"{session}.json"

    def wait_idle(self, timeout: float = 10.0) -> None:
        wait_for(lambda: self.send("status")["active_session"] is None, timeout)


@pytest.fixture()
def tmp():
    path = Path(tempfile.mkdtemp(prefix="ozr5-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def set_runs_preset(root: Path, preset: str = "open") -> None:
    """Record a run policy preset for PROJECT, as the owner's CLI would (terminal assurance)."""
    from ozagia.core import gate_policy

    policy = {"decision": "confirm", "evidence": "confirm", "gates": {},
              "runs": gate_policy.RUN_PRESETS[preset].to_dict()}
    gate_policy.change(root, PROJECT, policy, changed_by="test-owner", assurance="terminal")


@pytest.fixture()
def service(tmp, monkeypatch, request):
    """A running service on a temp socket. Runs start under the ``open`` preset unless the test
    is marked ``runs_default`` (then the single-user default applies, with no policy record)."""
    state = tmp / "state"
    root = tmp / "repo"
    root.mkdir()
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(state))
    if request.node.get_closest_marker("runs_default") is None:
        set_runs_preset(root, "open")
    turns = Turns()
    monkeypatch.setattr(service_module, "AgentWorkflow", _workflow(turns))
    agent = service_module.AgentService(root, "fake-opencode", [])
    socket_path = service_module.service_path(root)
    service_module.private_directory(socket_path)
    server = socketserver.ThreadingUnixStreamServer(str(socket_path), service_module._Handler)
    server.daemon_threads = True
    server.block_on_close = False
    server.service = agent
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    handle = Service(root, socket_path, turns, agent, server)
    yield handle
    turns.release_all()
    server.shutdown()
    server.server_close()
    thread.join(3)


def canned_socket(path: Path, reply: dict):
    """A socket that answers every line with one fixed reply: a wrong protocol or root."""

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.rfile.readline()
            self.wfile.write(json.dumps(reply).encode() + b"\n")

    server = socketserver.ThreadingUnixStreamServer(str(path), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    return server


def wait_for(predicate, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("condition not reached")


def project(root: Path, project_id: str = PROJECT) -> ProjectRegistration:
    return ProjectRegistration(project_id, "Project", root)


# Current grants of every principal a test made, as the access registry would
# report them; the bridge re-reads a requester's grants when a request is decided.
KNOWN_GRANTS: dict[str, core_access.Grants] = {}


def actor(name: str, role: str | None = None, *, system: bool = False) -> Actor:
    roles = {PROJECT: role} if role else {}
    grants = core_access.Grants(roles=roles, system=system)
    KNOWN_GRANTS[name] = grants
    return Actor(ISSUER, name, name.title(), grants)


def known_grants(_root, issuer, subject):
    return KNOWN_GRANTS.get(subject, core_access.NOBODY) if issuer == ISSUER else core_access.NOBODY


def submit(bridge, who: Actor, service: Service, text="Fix the scorer", *, key=None, session=None,
           timeout=None, now_ms=None, facts=None):
    payload = {"request": text, "idempotency_key": key or uuid.uuid4().hex}
    if session is not None:
        payload["session"] = session
    if timeout is not None:
        payload["timeout_seconds"] = timeout
    assured = None
    if who.governed:
        # Tests stand in for the console: they meet the policy's level by echoing the digest it
        # would show. Console tests cover the assurance itself.
        assured = bridge.plan_start(who, (project(service.root),), payload, now=now_ms).digest
    return bridge.submit(who, (project(service.root),), payload, {} if facts is None else facts,
                         now_ms=now_ms, assured_digest=assured)


def run_view(bridge, who: Actor, service: Service, session: str):
    return bridge.view(who, (project(service.root),), session)


def wait_emitted(service: Service, session: str) -> None:
    """Wait until the fake workflow has emitted all its early events, so the record is stable."""
    wait_for(lambda: any(item[0] == "Coordinator" for item in service.send("session", session=session)["messages"]))


def start_and_wait(bridge, who, service, text="work", **kwargs):
    """Start a run and wait until the fake workflow has begun it. Returns the session ID."""
    session = submit(bridge, who, service, text, **kwargs)["session"]
    wait_for(lambda: service.turns.count(session) >= 1)
    wait_emitted(service, session)
    return session


def finish_and_wait(service: Service, session: str) -> None:
    service.turns.finish(session)
    service.wait_idle()


def _start_outside_the_bridge(service: Service, session: str) -> None:
    """Start a turn as the TUI would: straight to the service, with no map entry."""
    reply = service.send("submit", session=session, request="started in the terminal")
    assert reply["ok"], reply
    wait_for(lambda: service.turns.count(session) >= 1)
    wait_emitted(service, session)


