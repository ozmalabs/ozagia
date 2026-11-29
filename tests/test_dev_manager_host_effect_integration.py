"""Opt-in cross-project protocol test against a staged Dev Manager host route.

Run with ``DEV_MANAGER_APP_SRC=/path/to/dev-manager/app-src`` and
``PYTHONPATH=src pytest -q tests/test_dev_manager_host_effect_integration.py``.
The test mounts the actual FastAPI capability router in-process; it creates a
temporary authority database and workspace and never contacts a live service.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
from pathlib import Path
import socket
import sys
from threading import Thread
from contextlib import contextmanager

import pytest

from ozagia.core.outcomes import EffectRequest, OutcomeStore
from ozagia.core.outcomes.effects import action_digest_for
from ozagia.integrations.outcomes.dev_manager import HostEffectCapability
from ozagia.integrations.outcomes.host_client import compose_host_backed_adapter


HOST_SRC = Path(os.environ.get("DEV_MANAGER_APP_SRC", ""))
if not (HOST_SRC / "app" / "routers" / "outcomes_host.py").is_file():
    pytest.skip("set DEV_MANAGER_APP_SRC to the staged Dev Manager app source",
                allow_module_level=True)
sys.path.insert(0, str(HOST_SRC))


@contextmanager
def _serve(app):
    uvicorn = importlib.import_module("uvicorn")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    address = sock.getsockname()
    server = uvicorn.Server(uvicorn.Config(
        app, log_level="critical", access_log=False))
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = __import__("time").monotonic() + 5
    while not server.started and thread.is_alive() and __import__("time").monotonic() < deadline:
        __import__("time").sleep(0.01)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=2)
        raise RuntimeError("staged Dev Manager route did not start")
    try:
        yield f"http://127.0.0.1:{address[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_ozagia_client_applies_and_reconciles_through_staged_host_route(tmp_path):
    FastAPI = importlib.import_module("fastapi").FastAPI
    authority_module = importlib.import_module("app.services.host_outcomes_authority")
    router_module = importlib.import_module("app.routers.outcomes_host")

    root = tmp_path / "workspace"
    target = root / "outputs" / "result.txt"
    target.parent.mkdir(parents=True)
    target.write_text("before\n", encoding="utf-8")
    base = hashlib.sha256(b"before\n").hexdigest()
    new_text = "after\n"
    intent_id, attempt_id = "cross-project-intent", "cross-project-attempt"
    state_dir = tmp_path / "ozagia-state"
    state_dir.mkdir()
    store = OutcomeStore(state_dir)
    submitted = store.submit_intent(
        "Apply the staged one-file result", criteria=["host applied exact bytes"],
        context_refs=["integration"], project_ref="staged-host",
        interpretation="one host-authorized replacement", intent_id=intent_id)
    work = store.add_work(intent_id, "Apply result")
    attempt = store.start_attempt(intent_id, work["work_id"])
    attempt_id = attempt["attempt_id"]
    assert submitted["intent_id"] == intent_id
    current = {
        "task_id": "42", "attempt_id": attempt_id, "work_id": "work-42",
        "project_id": "pilot", "repository_id": "repo", "workspace_id": "ws-42",
        "component_id": "core", "repository_revision": "a" * 40,
        "workspace_root": str(root), "dirty_state_digest": "b" * 64,
        "source_binding_digest": "c" * 64, "decision_id": "decision-42",
        "allowed_target_scopes": ["outputs/"],
    }
    HostAuthority = authority_module.HostOutcomesAuthority
    host_db = str(tmp_path / "host.db")
    host_key = b"k" * 32
    derive = lambda _registration: dict(current)
    authority = HostAuthority(host_db, host_key, derive)
    authority.register_intent(
        intent_id=intent_id, revision_hash="d" * 64, task_id=42,
        attempt_id=attempt_id, principal="integration-test",
        policy_version="test-v1", allowed_targets=["outputs/result.txt"])
    action = action_digest_for("outputs/result.txt", base, new_text)
    grant = authority.issue_grant(
        intent_id=intent_id, target="outputs/result.txt",
        expected_base=base, action_digest=action)

    def host_app(active_authority):
        app = FastAPI()
        app.state.outcomes_host_authority = active_authority
        app.include_router(router_module.capability_router)
        return app

    capability = HostEffectCapability.from_host_response(grant)
    request = EffectRequest(
        intent_id=intent_id, attempt_id=attempt_id, target="outputs/result.txt",
        expected_base=base, new_text=new_text, grant_epoch=capability.grant_epoch)
    with _serve(host_app(authority)) as host_url:
        adapter = compose_host_backed_adapter(
            store, base_url=host_url)
        first = adapter.apply(request, capability=capability)
        assert first["effect"]["state"] == "applied"
        assert target.read_text(encoding="utf-8") == new_text

    # Simulate both services restarting: re-open each durable database, retain
    # only the same one-shot capability, and let the host produce its recorded
    # duplicate receipt instead of repeating the filesystem write.
    restarted_authority = HostAuthority(host_db, host_key, derive)
    with _serve(host_app(restarted_authority)) as restarted_host_url:
        restarted_store = OutcomeStore(state_dir)
        restarted_adapter = compose_host_backed_adapter(
            restarted_store, base_url=restarted_host_url)
        second = restarted_adapter.apply(request, capability=capability)

    assert second["effect"].get("duplicate") is True
    assert second["event_duplicate"] is True
    assert target.read_text(encoding="utf-8") == new_text
    events = [event for event in store.materialize().records
              if event.payload.get("kind") == "dev_manager.effect_receipt"]
    assert len(events) == 1
