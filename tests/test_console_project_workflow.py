"""Canonical journal mutations exposed by the local project console."""
from __future__ import annotations

import http.client
import json
import subprocess
import threading
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlencode
from typing import Any

import pytest

from ozagia import console
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import operator_confirmation
from ozagia.core.outcomes.effects import EffectAdapter, EffectRequest, sha256_file
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.outcomes.validation import validate_effect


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


def _get(server: console.ConsoleServer, path: str,
         params: dict[str, str] | None = None, *,
         authenticated: bool = True) -> tuple[int, dict[str, str], dict[str, Any]]:
    target = path + ("?" + urlencode(params) if params else "")
    headers = {}
    if authenticated:
        headers["Cookie"] = f"{console.COOKIE_NAME}={server.state.token}"
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_port, timeout=5)
    try:
        connection.request("GET", target, headers=headers)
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


def test_tracker_post_history_is_scoped_to_the_project(project_server):
    status, _, created = _post(project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    intent = created["intent_id"]
    store = OutcomeStore(project_server.state.root)
    url = "https://github.com/example/app/pull/42"
    other_link = store.link_project(intent, "other")
    for project in ("local", "other"):
        store.bind_project_backend(intent, project, "github", "example/app#42", "rev1",
                                   mapping_id=f"mapping-{project}", capabilities={"url": url})
    comment = url + "#issuecomment-1"
    for mapping, source, coverage in (
            ("mapping-local", "manual-tracker-post", "operator report; remote content not verified"),
            ("mapping-local", "tracker-comment-check", "matched saved draft"),
            ("mapping-local", "tracker-comment-check", "differs from saved draft"),
            ("mapping-other", "manual-tracker-post", "operator report")):
        store.record_evidence(intent, source=source, coverage=coverage,
                              refs=["draft:abc", f"mapping:{mapping}", comment])
    store.record_evidence(intent, source="manual-tracker-post", refs=["draft:legacy", comment])
    store.record_evidence(intent, source="manual-tracker-post",
                          refs=["draft:ambiguous", "mapping:mapping-local", "mapping:mapping-other", comment])
    store.record_evidence(intent, source="manual-tracker-post",
                          refs=["draft:invalid", "mapping:mapping-local", url + "#other"])
    jira = "https://example.atlassian.net/browse/APP-1"
    store.bind_project_backend(intent, "local", "jira", "APP-1", "rev2",
                               mapping_id="mapping-jira", capabilities={"url": jira})
    for n in range(1, 13):
        receipt = store.record_evidence(intent, source="manual-tracker-post",
                                        refs=[f"draft:legacy{n}", f"{jira}?focusedCommentId={n}"])
        if n == 1:
            oldest_receipt = receipt["record_id"]
    for n in range(52):
        store.record_evidence(intent, source="test", refs=[f"later:{n}"])
    before = store.journal.read_bytes()
    status, _, detail = _get(project_server, "/api/intent/revision-detail",
                             {"project_id": "local", "intent_id": intent})
    assert status == 200
    reference, jira_reference = detail["tracker_references"]
    assert reference["post_history_count"] == 4
    assert [post["source"] for post in reference["post_history"]] == [
        "manual-tracker-post", "tracker-comment-check", "tracker-comment-check", "manual-tracker-post"]
    assert [post["result"] for post in reference["post_history"][1:3]] == [
        "matched saved draft", "differs from saved draft"]
    assert all(post["permalink"] == comment and post["comment_id"] == "1"
               for post in reference["post_history"][:3])
    assert reference["post_history"][-1]["comment_id"] is None
    assert jira_reference["post_history_count"] == 12
    assert len(jira_reference["post_history"]) == 10
    assert jira_reference["post_history"][0]["draft"] == "legacy3"
    assert [post["comment_id"] for post in jira_reference["post_history"]] == [
        str(n) for n in range(3, 13)]

    params = {"project_id": "local", "intent_id": intent, "limit": "50"}
    status, _, recent = _get(project_server, "/api/project/intent-events", params)
    assert status == 200
    assert recent["truncated"]
    assert oldest_receipt not in {record["record_id"] for record in recent["events"]}
    status, _, older = _get(project_server, "/api/project/intent-events", {
        **params, "before_seq": str(recent["next_before_seq"]),
    })
    assert status == 200
    assert older["next_before_seq"] is None
    assert older["returned"] + recent["returned"] == recent["event_count"]
    assert older["events"][-1]["seq"] < recent["events"][0]["seq"]
    assert oldest_receipt in {record["record_id"] for record in older["events"]}
    assert store.journal.read_bytes() == before

    store.unlink_project(intent, other_link["link_id"])
    status, _, detail = _get(project_server, "/api/intent/revision-detail",
                             {"project_id": "local", "intent_id": intent})
    assert status == 200
    assert detail["tracker_references"][0]["post_history"] == reference["post_history"]


def _validated_project_effect(
        store: OutcomeStore, intent_id: str, revision_hash: str,
        project_link_id: str) -> tuple[Any, Any]:
    root = store.root
    target = root / "app" / "base.py"
    target.parent.mkdir(parents=True)
    target.write_text("def base():\n    return 1\n", encoding="utf-8")
    for args in (
            ("init", "-q"),
            ("config", "user.email", "test@example.invalid"),
            ("config", "user.name", "Project workflow test"),
            ("add", "app/base.py"),
            ("commit", "-qm", "initial")):
        subprocess.run(["git", *args], cwd=root, check=True,
                       capture_output=True)
    work = store.add_work(
        intent_id, "Apply a validated disposable change",
        revision_hash=revision_hash, project_ref="local",
        project_link_id=project_link_id,
        idempotency_key="add-approval-validation-work")
    attempt = store.start_attempt(intent_id, work["work_id"])
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent_id, attempt_id=attempt["attempt_id"],
        target="app/base.py", expected_base=sha256_file(target),
        new_text='"""Validated change."""\n\ndef base():\n    return 1\n',
        effect_key="approval-validation-effect"))
    validation = validate_effect(store, effect)
    return effect, validation


def test_registered_projects_keep_outcome_state_isolated_with_owner_override(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = tmp_path / "owner"
    other = tmp_path / "other"
    owner.mkdir()
    other.mkdir()
    owner_state = tmp_path / "owner-state"
    explicit_state = tmp_path / "explicit-state"
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(owner_state))

    server = console.create_server(
        owner,
        projects=(
            ProjectRegistration("owner", "Owner", owner),
            ProjectRegistration("other", "Other", other),
            ProjectRegistration("explicit", "Explicit", other, explicit_state),
        ),
        port=0,
    )
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        registrations = {row.project_id: row for row in server.state.projects}
        assert registrations["owner"].state_dir is None
        assert registrations["other"].state_dir == other / ".ozagia" / "outcomes"
        assert registrations["explicit"].state_dir == explicit_state

        owner_store = OutcomeStore(owner, state_dir=registrations["owner"].state_dir)
        other_store = OutcomeStore(other, state_dir=registrations["other"].state_dir)
        explicit_store = OutcomeStore(
            other, state_dir=registrations["explicit"].state_dir)
        assert owner_store.directory == owner_state / "outcomes"
        assert other_store.directory == other / ".ozagia" / "outcomes"
        assert explicit_store.directory == explicit_state
        assert len({owner_store.directory, other_store.directory,
                    explicit_store.directory}) == 3

        registered = tmp_path / "registered"
        registered.mkdir()
        status, _, result = _post(server, "/api/project-registry", {
            "action": "add", "project_id": "registered",
            "name": "Registered", "repository": str(registered),
            "state_dir": None,
        })
        assert status == 201
        assert result["project"]["state_dir"] is None
        refreshed = {row.project_id: row for row in server.state.projects}
        assert refreshed["registered"].state_dir == (
            registered / ".ozagia" / "outcomes")

        replacement = tmp_path / "replacement"
        replacement.mkdir()
        registry_before = console._project_registry_payload(owner)
        status, _, error = _post(server, "/api/project-registry", {
            "action": "update", "project_id": "registered",
            "name": "Registered", "repository": str(replacement),
            "state_dir": None, "use_default_state_dir": False,
        })
        assert status == 400
        assert error["error"]["code"] == "invalid_project_request"
        assert console._project_registry_payload(owner) == registry_before
        assert {row.project_id: row for row in server.state.projects}["registered"].root == registered
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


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
    assert projected["local_writes"] is True
    rows = projected["projects"][0]["linked_intents"]
    assert [row["intent_id"] for row in rows] == ["intent-console"]


def test_project_intent_history_is_bounded_scoped_and_read_only(
        project_server: console.ConsoleServer) -> None:
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    state = store.materialize()
    link = next(row for row in state.project_links.values()
                if row.intent_id == "intent-console")
    intent = state.intent("intent-console")
    store.add_work(
        "intent-console", "Review the current state",
        revision_hash=intent.revision_hash, project_ref="local",
        project_link_id=link.payload["link_id"],
        idempotency_key="history-work")
    store.submit_intent("Keep this work unassigned", intent_id="intent-standalone")
    journal = store.journal
    before = journal.read_bytes()

    status, _, error = _get(project_server, "/api/project/intent-events", {
        "project_id": "local", "intent_id": "intent-console",
    }, authenticated=False)
    assert status == 401
    assert error["error"]["code"] == "unauthorized"

    status, _, history = _get(project_server, "/api/project/intent-events", {
        "project_id": "local", "intent_id": "intent-console", "limit": "10",
    })
    assert status == 200, history
    assert history["read_only"] is True
    assert history["event_count"] == 3
    assert history["returned"] == 3
    assert history["truncated"] is False
    assert [row["event"] for row in history["events"]] == [
        "intent.submitted", "project.linked", "work.added"]

    status, _, standalone = _get(
        project_server, "/api/project/intent-events", {
            "project_id": "local", "intent_id": "intent-standalone",
        })
    assert status == 200
    assert standalone["event_count"] == standalone["returned"] == 1
    assert standalone["events"][0]["event"] == "intent.submitted"

    status, _, partial = _get(project_server, "/api/project/intent-events", {
        "project_id": "local", "intent_id": "intent-console", "limit": "1",
    })
    assert status == 200
    assert partial["event_count"] == 3
    assert partial["returned"] == 1
    assert partial["truncated"] is True
    assert partial["events"][0]["event"] == "work.added"

    resume_path = "/api/project/return-to-work"
    params = {"project_id": "local", "intent_id": "intent-console", "after": "1", "limit": "1"}
    assert _get(project_server, resume_path, params, authenticated=False)[0] == 401
    status, _, page = _get(project_server, resume_path, params)
    assert status == 200, page
    assert page["read_only"] and page["more"]
    assert page["next_cursor"] == 2
    status, _, page = _get(project_server, resume_path, {**params, "after": "2"})
    assert status == 200, page
    assert [row["event"] for row in page["milestones"]] == ["work.added"]
    assert page["milestones"][0]["summary"] == "Work added: Review the current state"
    assert page["next_cursor"] == 3 and not page["more"]
    assert _get(project_server, resume_path, {**params, "after": "999"})[0] == 409

    project_server.state = replace(
        project_server.state,
        projects=project_server.state.projects + (ProjectRegistration(
            "other", "Other", project_server.state.root),))
    status, _, refused = _get(project_server, "/api/project/intent-events", {
        "project_id": "other", "intent_id": "intent-console", "before_seq": "3",
    })
    assert status == 404
    assert refused["error"]["code"] == "intent_history_not_found"
    assert _get(project_server, resume_path, {**params, "project_id": "other"})[0] == 404
    assert journal.read_bytes() == before


def test_project_approval_request_is_revision_pinned_and_idempotent(
        project_server: console.ConsoleServer) -> None:
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    intent = store.materialize().intent("intent-console")
    project_link = next(
        link for link in store.materialize().project_links.values()
        if link.intent_id == intent.intent_id
        and link.payload.get("project_id") == "local")
    payload = {
        "project_id": "local", "intent_id": intent.intent_id,
        "gate_id": "gate-console-review",
        "revision_hash": intent.revision_hash,
        "target": "release", "action_digest": "sha256-release-plan",
        "expected_base": "main", "policy_version": "console-test.v1",
        "evidence_refs": [], "detail": "Review the release plan",
        "idempotency_key": "request-release-review",
    }

    unauthenticated, _, error = _post(
        project_server, "/api/approval/request", payload,
        authenticated=False)
    assert unauthenticated == 401
    assert error["error"]["code"] == "unauthorized"
    cross_origin, _, error = _post(
        project_server, "/api/approval/request", payload,
        origin="https://attacker.invalid")
    assert cross_origin == 403
    assert error["error"]["code"] == "cross_origin_write"
    assert store.materialize().cursor == 2

    stale, _, error = _post(project_server, "/api/approval/request", {
        **payload, "revision_hash": "0" * 64,
        "evidence_refs": ["or-00000001-000000000000"],
        "idempotency_key": "request-release-review-stale",
    })
    assert stale == 409
    assert error["error"]["code"] == "stale_approval_request"
    assert store.materialize().cursor == 2

    missing_validation, _, error = _post(
        project_server, "/api/approval/request", payload)
    assert missing_validation == 400
    assert error["error"]["code"] == "invalid_approval_request"
    assert store.materialize().cursor == 2

    effect, validation = _validated_project_effect(
        store, intent.intent_id, intent.revision_hash,
        project_link.payload["link_id"])
    payload = {
        **payload,
        "target": effect.target,
        "action_digest": effect.action_digest,
        "expected_base": effect.expected_base,
        "evidence_refs": [validation.evidence_ref],
    }
    status, _, recorded = _post(
        project_server, "/api/approval/request", payload)
    assert status == 201, recorded
    assert recorded["gate_id"] == "gate-console-review"
    assert recorded["status"] == "pending"
    assert recorded["duplicate"] is False
    gate = store.materialize().gates["gate-console-review"]
    assert gate.payload["required"] is True
    assert gate.payload["revision_hash"] == intent.revision_hash
    assert gate.payload["target"] == effect.target
    assert gate.payload["action_digest"] == effect.action_digest
    assert gate.payload["expected_base"] == effect.expected_base
    assert gate.payload["evidence_refs"] == [validation.evidence_ref]
    assert store.materialize().intent(intent.intent_id).state == "waiting_decision"
    final_cursor = store.materialize().cursor

    status, _, retry = _post(
        project_server, "/api/approval/request", payload)
    assert status == 201
    assert retry["record_id"] == recorded["record_id"]
    assert retry["duplicate"] is True
    final = store.materialize()
    assert final.cursor == final_cursor


def test_project_approval_request_rejects_revision_race(
        project_server: console.ConsoleServer,
        monkeypatch: pytest.MonkeyPatch) -> None:
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    state = store.materialize()
    intent = state.intent("intent-console")
    project_link = next(
        link for link in state.project_links.values()
        if link.intent_id == intent.intent_id)
    effect, validation = _validated_project_effect(
        store, intent.intent_id, intent.revision_hash,
        project_link.payload["link_id"])
    payload = {
        "project_id": "local", "intent_id": intent.intent_id,
        "gate_id": "gate-raced-review",
        "revision_hash": intent.revision_hash,
        "target": effect.target, "action_digest": effect.action_digest,
        "expected_base": effect.expected_base,
        "policy_version": "console-test.v1",
        "evidence_refs": [validation.evidence_ref],
        "detail": "Review the release plan",
        "idempotency_key": "request-raced-review",
    }

    from ozagia.core.outcomes import gates
    create_gate = gates.create_gate

    def revise_before_gate(*args: Any, **kwargs: Any) -> dict[str, Any]:
        store.revise_intent(
            intent.intent_id, "Ship the revised release plan",
            expected_revision=intent.revision,
            idempotency_key="revise-before-gate")
        return create_gate(*args, **kwargs)

    monkeypatch.setattr(gates, "create_gate", revise_before_gate)
    status, _, error = _post(
        project_server, "/api/approval/request", payload)
    assert status == 409
    assert error["error"]["code"] == "stale_approval_request"
    final = store.materialize()
    assert final.intent(intent.intent_id).revision == intent.revision + 1
    assert "gate-raced-review" not in final.gates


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
        "title": "Follow-up", "kind": "research",
        "description": "Compare the two observations and record the result.",
        "depends_on": [first["work_id"]],
        "idempotency_key": "add-follow-up",
    }
    status, _, second = _post(
        project_server, "/api/work/add", second_payload)
    assert status == 201
    assert store.materialize().work[second["work_id"]].details == {
        "description": second_payload["description"]}
    status, _, workspace = _get(project_server, "/api/projects", {"project_id": "local"})
    assert status == 200
    goal, = workspace["projects"][0]["linked_intents"]
    research = next(item for item in goal["current_revision_work"]
                    if item["work_id"] == second["work_id"])
    assert research["kind"] == "research"
    assert research["description"] == second_payload["description"]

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


def test_worker_assignment_is_revision_pinned_project_scoped_and_startable(
        project_server: console.ConsoleServer) -> None:
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    intent = store.materialize().intent("intent-console")
    link = next(value for value in store.materialize().project_links.values()
                if value.intent_id == intent.intent_id)
    status, _, work = _post(project_server, "/api/work/add", {
        "project_id": "local", "intent_id": intent.intent_id,
        "project_link_id": link.payload["link_id"],
        "title": "Assigned task", "kind": "task",
        "revision_hash": intent.revision_hash, "depends_on": [],
        "idempotency_key": "add-assigned-task",
    })
    assert status == 201
    queued_payload = {
        "project_id": "local", "intent_id": intent.intent_id,
        "work_id": work["work_id"], "revision_hash": intent.revision_hash,
        "worker_ref": "worker-codex", "assignment_ref": "assignment-1",
        "idempotency_key": "queue-assigned-task",
    }
    stale_status, _, stale_error = _post(project_server, "/api/work/queue-attempt", {
        **queued_payload, "revision_hash": "0" * 64,
        "idempotency_key": "queue-assigned-task-stale",
    })
    assert stale_status == 409
    assert stale_error["error"]["code"] == "stale_work"
    assert not store.materialize().attempts

    status, _, queued = _post(
        project_server, "/api/work/queue-attempt", queued_payload)
    assert status == 201
    assert queued["state"] == "queued"
    assert queued["record"]["payload"]["worker_ref"] == "worker-codex"
    assert queued["record"]["payload"]["assignment_ref"] == "assignment-1"

    # A retry returns the same journaled assignment instead of adding another.
    status, _, retry = _post(
        project_server, "/api/work/queue-attempt", queued_payload)
    assert status == 201
    assert retry["attempt_id"] == queued["attempt_id"]
    assert retry["duplicate"] is True

    status, _, started = _post(project_server, "/api/work/start", {
        "project_id": "local", "intent_id": intent.intent_id,
        "work_id": work["work_id"], "attempt_id": queued["attempt_id"],
        "revision_hash": intent.revision_hash,
        "idempotency_key": "start-assigned-task",
    })
    assert status == 201
    assert started["attempt_id"] == queued["attempt_id"]
    active = store.materialize().attempts[queued["attempt_id"]]
    assert active.state == "running"
    assert active.worker_ref == "worker-codex"
    assert active.assignment_ref == "assignment-1"


def test_project_interrupt_cancels_queued_assignment_and_is_idempotent(
        project_server: console.ConsoleServer) -> None:
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    intent = store.materialize().intent("intent-console")
    link = next(value for value in store.materialize().project_links.values()
                if value.intent_id == intent.intent_id)
    status, _, work = _post(project_server, "/api/work/add", {
        "project_id": "local", "intent_id": intent.intent_id,
        "project_link_id": link.payload["link_id"],
        "title": "Assigned task", "kind": "task",
        "revision_hash": intent.revision_hash, "depends_on": [],
        "idempotency_key": "add-interrupt-task",
    })
    assert status == 201
    status, _, assignment = _post(project_server, "/api/work/queue-attempt", {
        "project_id": "local", "intent_id": intent.intent_id,
        "work_id": work["work_id"], "revision_hash": intent.revision_hash,
        "worker_ref": "worker-codex", "assignment_ref": "assignment-stop",
        "idempotency_key": "queue-interrupt-task",
    })
    assert status == 201
    payload = {
        "project_id": "local", "intent_id": intent.intent_id,
        "work_id": work["work_id"], "revision_hash": intent.revision_hash,
        "reason": "Operator is changing the plan",
        "idempotency_key": "interrupt-queued-assignment",
    }

    status, _, stopped = _post(project_server, "/api/work/interrupt", payload)
    assert status == 201
    assert stopped["state"] == "cancelled"
    assert stopped["attempt_id"] == assignment["attempt_id"]
    assert stopped["duplicate"] is False

    replay = store.materialize()
    assert replay.work[work["work_id"]].state == "cancelled"
    closed = replay.attempts[assignment["attempt_id"]]
    assert closed.state == "terminal"
    assert closed.outcome == "cancelled"
    assert closed.worker_ref == "worker-codex"

    status, _, retried = _post(project_server, "/api/work/interrupt", payload)
    assert status == 201
    assert retried["record_id"] == stopped["record_id"]
    assert retried["duplicate"] is True
    assert store.materialize().cursor == replay.cursor


def test_project_interrupt_refuses_work_linked_to_another_project(
        project_server: console.ConsoleServer) -> None:
    project_server.state = replace(project_server.state, projects=(
        ProjectRegistration("local", "Local", project_server.state.root),
        ProjectRegistration("other", "Other", project_server.state.root),
    ))
    status, _, _ = _post(
        project_server, "/api/intent/create", _intent_payload())
    assert status == 201
    store = OutcomeStore(project_server.state.root)
    intent = store.materialize().intent("intent-console")
    other_link = store.link_project(
        intent.intent_id, "other", primary=False,
        idempotency_key="link-interrupt-other")
    work = store.add_work(
        intent.intent_id, "Other project's work", kind="task",
        revision_hash=intent.revision_hash, project_ref="other",
        project_link_id=other_link["link_id"],
        idempotency_key="add-interrupt-other-work")
    payload = {
        "project_id": "local", "intent_id": intent.intent_id,
        "work_id": work["work_id"], "revision_hash": intent.revision_hash,
        "reason": "Should be refused", "idempotency_key": "interrupt-wrong-project",
    }

    status, _, error = _post(project_server, "/api/work/interrupt", payload)

    assert status == 400
    assert error["error"]["code"] == "invalid_work_interruption"
    replay = store.materialize()
    assert replay.work[work["work_id"]].state == "queued"
    assert replay.cursor == 4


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

    queue_status, _, queue_error = _post(
        project_server, "/api/work/queue-attempt", {
            "project_id": "local", "intent_id": intent.intent_id,
            "work_id": work["work_id"],
            "revision_hash": intent.revision_hash,
            "worker_ref": "worker-codex", "assignment_ref": "assignment-2",
            "idempotency_key": "queue-other-project-work",
        })

    assert status == 400
    assert error["error"]["code"] == "attempt_not_startable"
    assert queue_status == 400
    assert queue_error["error"]["code"] == "attempt_not_queueable"
    replayed = store.materialize()
    assert replayed.work[work["work_id"]].state == "queued"
    assert not any(attempt.work_id == work["work_id"]
                   for attempt in replayed.attempts.values())
    other_intent = store.submit_intent(
        "Approval request for other project only", criteria=["stay scoped"],
        intent_id="intent-other-project-only",
        idempotency_key="submit-other-project-only")
    store.link_project(
        other_intent["intent_id"], "other", primary=True,
        idempotency_key="link-other-only")
    other_only_state = store.materialize().intent(other_intent["intent_id"])
    gate_status, _, gate_error = _post(
        project_server, "/api/approval/request", {
            "project_id": "local", "intent_id": other_intent["intent_id"],
            "gate_id": "gate-wrong-project",
            "revision_hash": other_only_state.revision_hash,
            "target": "other-project-action",
            "action_digest": "other-project-digest",
            "expected_base": "main",
            "policy_version": "project-operator.v1",
            "evidence_refs": ["or-00000001-000000000000"],
            "detail": "This should be refused for the wrong project",
            "idempotency_key": "request-wrong-project-gate",
        })
    assert gate_status == 400
    assert gate_error["error"]["code"] == "approval_request_refused"
    assert not store.materialize().gates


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
