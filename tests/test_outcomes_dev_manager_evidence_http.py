"""End-to-end evidence import through the actual operator-guarded DM routes.

Run with ``DEV_MANAGER_APP_SRC=/path/to/dev-manager/app-src`` and
``PYTHONPATH=src pytest -q tests/test_outcomes_dev_manager_evidence_http.py``.
All databases and the HTTP listener are temporary; no live service is used.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import socket
import sys
from threading import Thread

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.integrations.outcomes.dev_manager import resolve_and_pin_host_work
from ozagia.integrations.outcomes.evidence_import import import_dev_manager_context
from ozagia.integrations.outcomes.host_client import (
    DevManagerEvidenceHttpClient,
    HostBindingHttpResolver,
)


HOST_SRC = Path(os.environ.get("DEV_MANAGER_APP_SRC", ""))
if not (HOST_SRC / "app" / "routers" / "execution.py").is_file():
    pytest.skip("set DEV_MANAGER_APP_SRC to the staged Dev Manager app source",
                allow_module_level=True)
sys.path.insert(0, str(HOST_SRC))


class _Response:
    status = 200

    def __init__(self, body: bytes):
        self.body = body

    def read(self, _size: int) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


class _SignedBindingOpener:
    def __init__(self, private_key, binding, intent_id):
        self.private_key = private_key
        self.binding = binding
        self.intent_id = intent_id

    def open(self, _request, timeout):
        from cryptography.hazmat.primitives import serialization

        now = datetime.now(timezone.utc)
        payload = {
            "schema": "ozagia.outcomes.dev_manager_binding.v1",
            "signature_algorithm": "Ed25519",
            "intent_id": self.intent_id,
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=60)).isoformat(),
            "binding": self.binding,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True).encode()
        payload["signature"] = base64.urlsafe_b64encode(
            self.private_key.sign(canonical)).decode().rstrip("=")
        return _Response(json.dumps(payload).encode())


@contextmanager
def _serve(app):
    uvicorn = importlib.import_module("uvicorn")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    address = sock.getsockname()
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical",
                                           access_log=False))
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    import time
    deadline = time.monotonic() + 5
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=2)
        raise RuntimeError("temporary Dev Manager API did not start")
    try:
        yield f"http://127.0.0.1:{address[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_import_reads_real_authenticated_attempt_validation_and_review_routes(
        tmp_path, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from fastapi import Depends, FastAPI

    execution_module = importlib.import_module("app.execution_store")
    reviews_module = importlib.import_module("app.attempt_review_store")
    decision_module = importlib.import_module("app.services.review_decision")
    execution_router = importlib.import_module("app.routers.execution")
    decision_router = importlib.import_module("app.routers.review_decisions")
    security_module = importlib.import_module("app.security")

    token = "temporary-evidence-read-token"
    monkeypatch.setenv("DEV_MANAGER_OPERATOR_TOKEN_SHA256",
                       hashlib.sha256(token.encode()).hexdigest())
    attempt_id = "evidence-http-attempt"
    intent_id = "evidence-http-intent"
    task_id = "332"
    repository_revision = "a" * 40
    diff = hashlib.sha256(b"source diff").hexdigest()
    head = hashlib.sha256(b"source head").hexdigest()
    finalized_at = 1_800_000_000_000

    # Create a local intent and pin the exact signed host context before the
    # local attempt starts, matching the production dispatch contract.
    outcome_root = tmp_path / "outcomes"
    outcome_root.mkdir()
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw)
    outcome_store = OutcomeStore(
        outcome_root, host_binding_verification_key=public)
    intent = outcome_store.submit_intent(
        "Import host review context", criteria=["record source provenance"],
        intent_id=intent_id)
    work = outcome_store.add_work(intent_id, "Pinned host work", work_id="work-1")
    binding = {
        "schema": "ozagia.outcomes.dev_manager_binding.v1",
        "intent": {"intent_id": intent_id,
                   "revision_hash": intent["revision_hash"]},
        "work_item": {"work_id": work["work_id"], "task_id": task_id,
                       "intent_id": intent_id,
                       "revision_hash": intent["revision_hash"],
                       "attempt_id": attempt_id},
        "project": {"project_id": "ozagia", "registered": True},
        "workspace": {"workspace_id": "workspace-1",
                       "repository_id": "ozagia",
                       "component_id": "integrations",
                       "project_id": "ozagia", "registered": True,
                       "repository_revision": repository_revision},
        "authority": {"principal": "operator", "decision_id": "decision-1",
                      "intent_id": intent_id, "operation": "outcomes.apply",
                      "visible": True, "authorized": True, "revoked": False,
                      "intent_revision_hash": intent["revision_hash"],
                      "project_id": "ozagia", "workspace_id": "workspace-1"},
    }
    resolver = HostBindingHttpResolver(
        "https://review.example", task_id=task_id, attempt_id=attempt_id,
        operator_token=token, verification_key=public,
        opener=_SignedBindingOpener(private, binding, intent_id))
    pin = resolve_and_pin_host_work(
        outcome_store, resolver, intent_id, task_id=task_id,
        attempt_id=attempt_id, component_id="integrations",
        repository_revision=repository_revision)
    outcome_store.start_attempt(intent_id, work["work_id"],
                                attempt_id=attempt_id,
                                baseline_ref=pin.pin_ref)

    database = str(tmp_path / "review.db")
    execution = execution_module.ExecutionStore(database)
    reviews = reviews_module.AttemptReviewStore(database)
    execution.create_attempt(profile_id=None, attempt_id=attempt_id)
    result = {
        "contract_snapshot": {"task_id": int(task_id)},
        "workspace_id": "workspace-1", "workspace_path": str(tmp_path),
        "repository": "ozagia", "commit": repository_revision,
        "review_evidence": {"diff_sha256": diff, "head_sha256": head,
            "base_commit": repository_revision, "scope_violation_count": 0,
            "no_changes": False},
        "finalization": {"state": "passed", "finalized_at_ms": finalized_at},
        "validation": {"status": "passed"},
        "recipe_validation": {"state": "passed", "started_at": "start",
            "finished_at": "finish", "diff_sha256": diff, "head_sha256": head,
            "results": [{"id": "lint", "status": "passed"}]},
    }
    execution.update_attempt(attempt_id, status="ready_for_review", result=result)
    current_attempt = execution.get_attempt(attempt_id)
    current_binding = decision_module.binding_of(current_attempt)
    with reviews.transaction(attempt_id) as txn:
        txn.add_decision(decision="accept", note="temporary", binding=current_binding,
                         verdict_id=None, reviewer="operator")

    app = FastAPI()
    app.state.review_execution_store = execution
    app.include_router(execution_router.router,
                       dependencies=[Depends(security_module.require_operator)])
    app.include_router(decision_router.router,
                       dependencies=[Depends(security_module.require_operator)])

    with _serve(app) as base_url:
        reader = DevManagerEvidenceHttpClient(base_url, operator_token=token)
        imported = import_dev_manager_context(
            outcome_store, pin, resolver=resolver, reader=reader)

    assert imported["gate_eligible"] is False
    assert imported["summary"]["attempt"]["attempt_id"] == attempt_id
    assert imported["summary"]["recipe_validation"]["state"] == "passed"
    assert imported["summary"]["review_context"]["decision"]["decision"] == "accept"
    assert len(imported["summary"]["source_response_sha256"]) == 3
