"""Canonical journal mutations exposed by the local project console."""
from __future__ import annotations

import http.client
import json
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from ozagia import console
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import operator_confirmation
from ozagia.core.outcomes.project_workspace import ProjectRegistration


@pytest.fixture()
def project_server(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    server = console.create_server(root, port=0)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _post(server: console.ConsoleServer, path: str,
          payload: dict[str, Any], *, authenticated: bool = True,
          origin: str | None = None) -> tuple[int, dict[str, str], dict[str, Any]]:
    host = f"{server.server_address[0]}:{server.server_port}"
    headers = {
        "Content-Type": "application/json",
        "Origin": origin or f"http://{host}",
        "Connection": "close",
    }
    if authenticated:
        headers["Cookie"] = f"{console.COOKIE_NAME}={server.state.token}"
    raw = json.dumps(payload, separators=(",", ":")).encode()
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_port, timeout=5)
    try:
        connection.request("POST", path, body=raw, headers=headers)
        response = connection.getresponse()
        body = response.read()
        return response.status, dict(response.getheaders()), json.loads(body)
    finally:
        connection.close()


def _intent_payload(intent_id: str = "intent-console") -> dict[str, Any]:
    return {
        "project_id": "local",
        "intent_id": intent_id,
        "requested_outcome": "Exercise the project workflow API",
        "criteria": ["canonical state is recorded"],
        "submit_key": f"submit-{intent_id}",
        "link_key": f"link-{intent_id}",
    }


def test_intent_create_requires_auth_and_same_origin_before_writing(
        project_server: console.ConsoleServer) -> None:
    root = project_server.state.root
    payload = _intent_payload()
    status, _, error = _post(
        project_server, "/api/intent/create", payload, authenticated=False)
    assert status == 401
    assert error["error"]["code"] == "unauthorized"
    assert not (root / ".ozagia").exists()

    status, _, error = _post(
        project_server, "/api/intent/create", payload,
        origin="https://attacker.invalid")
    assert status == 403
    assert error["error"]["code"] == "cross_origin_write"
    assert not (root / ".ozagia").exists()


def test_intent_creation_retry_and_project_list_use_canonical_journal(
        project_server: console.ConsoleServer) -> None:
    status, _, created = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    assert created["intent_id"] == "intent-console"
    assert created["submit_record_id"] != created["link_record_id"]

    status, _, retry = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    assert retry["submit_record_id"] == created["submit_record_id"]
    assert retry["link_record_id"] == created["link_record_id"]
    assert retry["duplicate"] is True

    store = OutcomeStore(project_server.state.root)
    state = store.materialize()
    assert state.cursor == 2
    assert state.intent("intent-console").current_revision.project_ref == "local"
    links = [link for link in state.project_links.values()
             if link.intent_id == "intent-console"
             and link.payload.get("project_id") == "local"]
    assert len(links) == 1

    connection = http.client.HTTPConnection(
        project_server.server_address[0], project_server.server_port, timeout=5)
    try:
        connection.request("GET", "/api/projects", headers={
            "Cookie": f"{console.COOKIE_NAME}={project_server.state.token}"})
        response = connection.getresponse()
        projected = json.loads(response.read())
    finally:
        connection.close()
    assert response.status == 200
    rows = projected["projects"][0]["linked_intents"]
    assert [row["intent_id"] for row in rows] == ["intent-console"]


def test_work_start_failure_finish_and_queued_cancel_are_journaled(
        project_server: console.ConsoleServer) -> None:
    status, _, created = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    state = store.materialize()
    intent = state.intent("intent-console")
    project_link = next(link for link in state.project_links.values()
                        if link.intent_id == intent.intent_id)
    common = {
        "project_id": "local", "intent_id": intent.intent_id,
        "revision_hash": intent.revision_hash,
    }

    first_payload = {
        **common, "project_link_id": project_link.payload["link_id"],
        "title": "Prerequisite", "kind": "task", "depends_on": [],
        "idempotency_key": "add-prerequisite",
    }
    status, _, first = _post(
        project_server, "/api/work/add", first_payload)
    assert status == 201

    second_payload = {
        **common, "project_link_id": project_link.payload["link_id"],
        "title": "Follow-up", "kind": "task",
        "depends_on": [first["work_id"]],
        "idempotency_key": "add-follow-up",
    }
    status, _, second = _post(
        project_server, "/api/work/add", second_payload)
    assert status == 201

    blocked_start = {
        **common, "work_id": second["work_id"],
        "idempotency_key": "start-follow-up-early",
    }
    status, _, error = _post(
        project_server, "/api/work/start", blocked_start)
    assert status == 400
    assert error["error"]["code"] == "attempt_not_startable"

    status, _, started = _post(project_server, "/api/work/start", {
        **common, "work_id": first["work_id"],
        "idempotency_key": "start-prerequisite",
    })
    assert status == 201
    status, _, finished = _post(project_server, "/api/work/finish", {
        "project_id": "local", "intent_id": intent.intent_id,
        "attempt_id": started["attempt_id"], "outcome": "failed",
        "detail": "Synthetic API test failure", "evidence_refs": [],
        "idempotency_key": "finish-prerequisite",
    })
    assert status == 201
    assert finished["outcome"] == "failed"

    cancel_payload = {
        **common, "work_id": second["work_id"],
        "reason": "Synthetic API test cleanup",
        "idempotency_key": "cancel-follow-up",
    }
    status, _, cancelled = _post(
        project_server, "/api/work/cancel", cancel_payload)
    assert status == 201
    assert cancelled["state"] == "cancelled"

    status, _, error = _post(project_server, "/api/work/cancel", {
        **{key: value for key, value in cancel_payload.items()
           if key != "idempotency_key"},
        "idempotency_key": "cancel-follow-up-again",
    })
    assert status == 409
    assert error["error"]["code"] == "stale_work"

    replayed = store.materialize()
    assert replayed.work[first["work_id"]].state == "failed"
    assert replayed.work[second["work_id"]].state == "cancelled"
    assert len([item for item in replayed.attempts.values()
                if item.work_id == first["work_id"]]) == 1


def test_project_route_rejects_work_linked_to_another_project(
        project_server: console.ConsoleServer) -> None:
    project_server.state = replace(project_server.state, projects=(
        ProjectRegistration("local", "Local", project_server.state.root),
        ProjectRegistration("other", "Other", project_server.state.root),
    ))
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    state = store.materialize()
    intent = state.intent("intent-console")
    other_link = store.link_project(
        intent.intent_id, "other", primary=False,
        idempotency_key="link-other-project")
    work = store.add_work(
        intent.intent_id, "Other project's work", kind="task",
        revision_hash=intent.revision_hash, project_ref="other",
        project_link_id=other_link["link_id"],
        idempotency_key="add-other-project-work")

    status, _, error = _post(project_server, "/api/work/start", {
        "project_id": "local", "intent_id": intent.intent_id,
        "work_id": work["work_id"], "revision_hash": intent.revision_hash,
        "idempotency_key": "start-other-project-work",
    })

    assert status == 400
    assert error["error"]["code"] == "attempt_not_startable"
    replayed = store.materialize()
    assert replayed.work[work["work_id"]].state == "queued"
    assert not any(attempt.work_id == work["work_id"]
                   for attempt in replayed.attempts.values())


def test_project_evidence_requires_tty_confirmation_and_records_canonically(
        project_server: console.ConsoleServer,
        monkeypatch: pytest.MonkeyPatch) -> None:
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    intent = store.materialize().intent("intent-console")
    payload = {
        "project_id": "local", "intent_id": intent.intent_id,
        "revision_hash": intent.revision_hash, "evidence_id": "check-1",
        "source": "operator", "method": "manual-check",
        "freshness": "current", "refs": ["test-run-1"],
        "artifact_digest": None, "coverage": "Acceptance criteria",
        "detail": "Reviewed local result", "idempotency_key": "record-check-1",
    }

    status, _, error = _post(
        project_server, "/api/evidence/record", payload)
    assert status == 400
    assert error["error"]["code"] == "project_evidence_refused"
    assert not store.materialize().evidence

    confirmations: list[dict[str, Any]] = []

    def confirm(**claim: Any) -> str:
        confirmations.append(claim)
        return "local-tty-uid:123"

    monkeypatch.setattr(operator_confirmation, "confirm_local_evidence", confirm)
    status, _, result = _post(
        project_server, "/api/evidence/record", payload)
    assert status == 201
    assert result["record_id"]
    assert confirmations[0]["revision_hash"] == intent.revision_hash
    evidence = store.materialize().evidence
    assert len(evidence) == 1
    record = next(iter(evidence.values()))
    assert record.payload["source"] == "operator"
    assert record.actor == "local-tty-uid:123"


def test_project_link_and_gate_decision_keep_canonical_boundaries(
        project_server: console.ConsoleServer, monkeypatch: pytest.MonkeyPatch) -> None:
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    standalone = store.submit_intent(
        "Link an existing standalone intent", criteria=["linked"],
        intent_id="intent-standalone", idempotency_key="submit-standalone")
    status, _, linked = _post(project_server, "/api/project-link", {
        "project_id": "local", "intent_id": standalone["intent_id"],
        "idempotency_key": "link-standalone",
    })
    assert status == 201
    assert linked["project_id"] == "local"
    assert store.materialize().project_links

    current = store.materialize().intent("intent-console")
    gate = store.record_gate(
        current.intent_id, "gate-console-review", required=False,
        revision_hash=current.revision_hash, target="console-review",
        policy_version="console-test.v1", detail="Exercise gate authority")

    status, _, error = _post(project_server, "/api/decision/record", {
        "project_id": "local", "intent_id": current.intent_id,
        "gate_id": gate["gate_id"], "revision_hash": current.revision_hash,
        "decision": "rejected", "detail": "No terminal attached",
        "idempotency_key": "reject-console-gate",
    })
    assert status == 400
    assert error["error"]["code"] == "project_decision_refused"
    assert not store.materialize().decisions

    class _TTY:
        def __init__(self, response: str = "") -> None:
            self.response = response
            self.output = ""

        def isatty(self) -> bool:
            return True

        def readline(self) -> str:
            return self.response

        def write(self, value: str) -> int:
            self.output += value
            return len(value)

        def flush(self) -> None:
            pass

    import sys
    stdin = _TTY("REJECT gate-console-review\n")
    stderr = _TTY()
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stderr", stderr)
    status, _, decision = _post(project_server, "/api/decision/record", {
        "project_id": "local", "intent_id": current.intent_id,
        "gate_id": gate["gate_id"], "revision_hash": current.revision_hash,
        "decision": "rejected", "detail": "Keep this gate closed",
        "idempotency_key": "reject-console-gate",
    })
    assert status == 201
    assert decision["decision"] == "rejected"
    assert "gate-console-review" in stderr.output
    assert "REJECT gate-console-review" in stderr.output
    assert len(store.materialize().decisions) == 1
