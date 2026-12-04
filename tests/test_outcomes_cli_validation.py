from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from threading import Thread

import pytest

from ozagia import outcomes_cli
from ozagia.core.evidence_store import read_store as read_evidence_store
from ozagia.core.outcomes import EffectRequest, OutcomeStore, revoke_pilot
from ozagia.core.outcomes.calendar_notifications import (
    record_notification_intent,
    record_notification_result,
    project_notifications,
)
from ozagia.core.outcomes.effects import EffectAdapter, action_digest_for
from ozagia.edit import txn
from ozagia.integrations.outcomes.dev_manager import EFFECT_RESULT_SCHEMA


class _TTYInput(io.StringIO):
    def isatty(self) -> bool:
        return True


class _TTYOutput(io.StringIO):
    def isatty(self) -> bool:
        return True

    def write(self, value):
        self.wrapped.write(value)
        return len(value)

    def flush(self):
        self.wrapped.flush()

    def __init__(self, wrapped=None):
        super().__init__()
        self.wrapped = wrapped if wrapped is not None else sys.stderr


def test_cli_evidence_record_requires_exact_tty_confirmation(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "evidence-tty"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = "operator-evidence"
    submitted = store.submit_intent(
        "Record verified outcome", intent_id=intent_id)
    refs = ["test-run:acceptance-1"]
    refs_file = tmp_path / "evidence-refs.json"
    refs_file.write_text(json.dumps(refs), encoding="utf-8")
    common = [
        "evidence", "record", "--intent", intent_id,
        "--source", "operator-verification", "--method", "acceptance-check",
        "--freshness", "current", "--revision-hash",
        submitted["revision_hash"], "--refs-file", str(refs_file),
        "--idempotency-key", "operator-evidence-once",
        "--root", str(root), "--state-dir", str(state_dir), "--json",
    ]

    cursor = store.materialize().cursor
    monkeypatch.setattr(outcomes_cli.sys, "stdin", io.StringIO(""))
    exit_code = outcomes_cli.main(common)
    error = capsys.readouterr().err
    assert exit_code == 2
    assert "requires an interactive terminal" in error
    assert store.materialize().cursor == cursor
    assert not store.materialize().evidence

    evidence_args = argparse.Namespace(
        intent=intent_id, evidence_id=None,
        source="operator-verification", method="acceptance-check",
        freshness="current", revision_hash=submitted["revision_hash"],
        artifact_digest=None, coverage=None, detail=None,
    )
    confirmation = outcomes_cli._evidence_confirmation_digest(
        evidence_args, refs)
    phrase = f"RECORD EVIDENCE {intent_id} {confirmation}"
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(phrase + "\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr", _TTYOutput(io.StringIO()))
    assert outcomes_cli.main(common) == 0
    capsys.readouterr()
    recorded = OutcomeStore(root, state_dir=state_dir).materialize()
    assert len(recorded.evidence) == 1
    evidence = next(iter(recorded.evidence.values()))
    expected_actor = (f"local-tty-uid:{os.getuid()}" if hasattr(os, "getuid")
                      else f"local-tty-user:{outcomes_cli.getuser()}")
    assert evidence.actor == expected_actor
    assert evidence.payload["refs"] == refs


def test_calendar_notification_reconcile_queries_exact_local_cache_and_is_idempotent(
        tmp_path, monkeypatch, capsys):
    root = tmp_path / "notify-reconcile"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = store.submit_intent(
        "Review notice", intent_id="notify-reconcile-intent")["intent_id"]
    store.add_work(intent_id, "Review", work_id="notify-reconcile-work")
    from ozagia.core.outcomes.calendar_events import (
        admit_occurrence, record_occurrence_reevaluation,
    )
    admit_occurrence(store, intent_id, occurrence_id="notice-reconcile",
                     revision=1, scheduled_at_ms=100, policy="notify")
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id="notice-reconcile",
        schedule_revision=1, policy_outcome="notify",
        work_id="notify-reconcile-work", decision="hold",
        evaluated_at_ms=101)
    title = "Review"
    message = "Please review this item."
    digest = hashlib.sha256((title + "\0" + message).encode()).hexdigest()
    notification = record_notification_intent(
        store, intent_id, occurrence_id="notice-reconcile",
        schedule_revision=1, topic="local_review", content_sha256=digest,
        now_ms=102)
    record_notification_result(
        store, intent_id, notification_id=notification["notification_id"],
        state_value="uncertain", topic="local_review", message_id=None,
        published_at=None)
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            payload = {"event": "message", "topic": "local_review",
                       "id": "cached-notice", "time": 456,
                       "sequence_id": notification["notification_id"],
                       "title": title, "message": message}
            raw = (json.dumps(payload) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    class TTYInput(io.StringIO):
        def isatty(self):
            return True

    class TTYOutput:
        def isatty(self):
            return True

        def write(self, value):
            return len(value)

        def flush(self):
            pass

    try:
        phrase = (f"RECONCILE CACHED NOTICE {notification['notification_id']} "
                  "cached-notice 456")
        monkeypatch.setattr(outcomes_cli.sys, "stdin", TTYInput(phrase + "\n"))
        monkeypatch.setattr(outcomes_cli.sys, "stderr", TTYOutput())
        args = ["calendar-notification-reconcile", "--intent", intent_id,
                "--notification-id", notification["notification_id"],
                "--message-id", "cached-notice", "--base-url",
                f"http://127.0.0.1:{server.server_port}", "--root", str(root),
                "--state-dir", str(state_dir), "--json"]
        assert outcomes_cli.main(args) == 0
        output = capsys.readouterr().out
        result = json.loads(output)
        assert result["state"] == "server_observed"
        assert result["message_id"] == "cached-notice"
        assert requests == ["/local_review/json?poll=1&id=cached-notice"]

        replay = OutcomeStore(root, state_dir=state_dir)
        projected = project_notifications(replay, intent_id)[
            notification["notification_id"]]
        assert projected["state"] == "uncertain"
        assert projected["effective_delivery"] == "server_observed"
        cursor = replay.materialize().cursor

        # Exact CLI replay is read-only and remains available after cache expiry.
        monkeypatch.setattr(outcomes_cli.sys, "stdin", io.StringIO(""))
        assert outcomes_cli.main(args) == 0
        repeated = json.loads(capsys.readouterr().out)
        assert repeated["duplicate"] is True
        assert replay.materialize().cursor == cursor
        assert requests == ["/local_review/json?poll=1&id=cached-notice"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_calendar_notification_reconcile_refuses_noninteractive_before_lookup(
        tmp_path, monkeypatch, capsys):
    root = tmp_path / "notify-reconcile-tty"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = store.submit_intent(
        "Review notice", intent_id="notify-reconcile-tty")["intent_id"]
    store.add_work(intent_id, "Review", work_id="notify-reconcile-tty-work")
    from ozagia.core.outcomes.calendar_events import (
        admit_occurrence, record_occurrence_reevaluation,
    )
    admit_occurrence(store, intent_id, occurrence_id="notice-tty", revision=1,
                     scheduled_at_ms=100, policy="notify")
    record_occurrence_reevaluation(
        store, intent_id, occurrence_id="notice-tty", schedule_revision=1,
        policy_outcome="notify", work_id="notify-reconcile-tty-work",
        decision="hold", evaluated_at_ms=101)
    digest = hashlib.sha256(b"Review\0Please.").hexdigest()
    notification = record_notification_intent(
        store, intent_id, occurrence_id="notice-tty", schedule_revision=1,
        topic="local_review", content_sha256=digest, now_ms=102)
    cursor = store.materialize().cursor
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    requests = []

    def record_request(_request):
        requests.append(True)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            record_request(self)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server.RequestHandlerClass = Handler
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(outcomes_cli.sys, "stdin", io.StringIO(""))
        args = ["calendar-notification-reconcile", "--intent", intent_id,
                "--notification-id", notification["notification_id"],
                "--message-id", "cached-notice", "--base-url",
                f"http://127.0.0.1:{server.server_port}", "--root", str(root),
                "--state-dir", str(state_dir), "--json"]
        assert outcomes_cli.main(args) == 2
        assert "requires an interactive terminal" in capsys.readouterr().err
        assert requests == []
        assert OutcomeStore(root, state_dir=state_dir).materialize().cursor == cursor
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class _HostServer:
    def __init__(self, target, intent_id, attempt_id, grant_id, base, new_text):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(
                    int(self.headers.get("Content-Length", "0"))))
                assert self.path == f"/api/outcomes-host/capabilities/{grant_id}/apply"
                assert body["intent_id"] == intent_id
                assert body["attempt_id"] == attempt_id
                assert body["target"] == "src/module.py"
                assert body["expected_base"] == base
                assert body["new_text"] == new_text
                target.write_text(new_text, encoding="utf-8")
                effect = {
                    "intent_id": intent_id,
                    "attempt_id": attempt_id,
                    "effect_key": grant_id,
                    "revision_hash": body["intent_revision_hash"],
                    "state": "applied",
                    "target": "src/module.py",
                    "expected_base": base,
                    "observed_base": base,
                    "new_hash": hashlib.sha256(new_text.encode()).hexdigest(),
                    "action_digest": body["action_digest"],
                    "applied": True,
                    "needs_reconciliation": False,
                }
                raw = json.dumps({
                    "schema": EFFECT_RESULT_SCHEMA,
                    "grant_id": grant_id,
                    "state": "claimed",
                    "claim_id": "claim-validation-test",
                    "binding_digest": "a" * 64,
                    "effect": effect,
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.httpd.shutdown()
        self.thread.join(timeout=2)
        self.httpd.server_close()


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


def test_cli_applies_local_effect_without_host_capability(
        tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    store = OutcomeStore(root)
    intent_id = "local-cli-effect"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    base = hashlib.sha256(target.read_bytes()).hexdigest()
    replacement = tmp_path / "replacement.py"
    replacement.write_text("value = 2\n", encoding="utf-8")
    monkeypatch.delenv("OZAGIA_OUTCOMES_HOST_GRANT", raising=False)

    argv = [
        "effect-local", "--intent", intent_id,
        "--attempt", attempt["attempt_id"], "--target", "module.py",
        "--expected-base", base, "--new-text-file", str(replacement),
        "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(argv) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schema"] == "ozagia.outcomes.local_effect_result.v1"
    assert result["effect"]["state"] == "applied"
    assert target.read_text(encoding="utf-8") == "value = 2\n"
    assert outcomes_cli.main(argv) == 0
    replay = json.loads(capsys.readouterr().out)
    assert replay["effect"]["duplicate"] is True
    assert target.read_text(encoding="utf-8") == "value = 2\n"


def test_cli_adds_work_and_sets_complete_current_revision_graph(
        tmp_path, capsys):
    root = tmp_path / "workflow-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "workflow-cli"
    store.submit_intent("Complete the reviewed workflow", intent_id=intent_id)

    assert outcomes_cli.main([
        "work-add", "--intent", intent_id, "--title", "Review change",
        "--work-id", "review", "--root", str(root), "--json",
    ]) == 0
    review = json.loads(capsys.readouterr().out)
    assert review["schema"] == "ozagia.outcomes.work_result.v1"
    assert review["work_id"] == "review"

    assert outcomes_cli.main([
        "work-add", "--intent", intent_id, "--title", "Verify change",
        "--work-id", "verify", "--depends-on", "review",
        "--root", str(root), "--json",
    ]) == 0
    json.loads(capsys.readouterr().out)

    nodes_file = tmp_path / "nodes.json"
    nodes_file.write_text(json.dumps({
        "review": {
            "schema": "ozagia.outcomes.workflow_node.v1",
            "node_type": "task",
        },
        "verify": {
            "schema": "ozagia.outcomes.workflow_node.v1",
            "node_type": "verification",
            "verification_profile_ref": "default-python",
        },
    }), encoding="utf-8")
    edges_file = tmp_path / "edges.json"
    edges_file.write_text(json.dumps([{
        "schema": "ozagia.outcomes.workflow_edge.v1",
        "parent_id": "review",
        "child_id": "verify",
        "edge_type": "depends_on",
    }]), encoding="utf-8")

    assert outcomes_cli.main([
        "workflow-set", "--intent", intent_id,
        "--nodes-file", str(nodes_file), "--edges-file", str(edges_file),
        "--root", str(root), "--json",
    ]) == 0
    graph = json.loads(capsys.readouterr().out)
    assert graph["schema"] == "ozagia.outcomes.workflow_graph.v1"
    assert set(graph["nodes"]) == {"review", "verify"}
    assert graph["edges"][0]["parent_id"] == "review"
    assert store.materialize().work["verify"].workflow_node["node_type"] == "verification"


def test_cli_workflow_set_requires_object_and_array_json_files(
        tmp_path, capsys):
    root = tmp_path / "workflow-cli-invalid"
    root.mkdir()
    store = OutcomeStore(root)
    store.submit_intent("Define the workflow", intent_id="workflow-invalid")
    work = store.add_work("workflow-invalid", "Review")
    nodes_file = tmp_path / "bad-nodes.json"
    nodes_file.write_text("[]", encoding="utf-8")
    edges_file = tmp_path / "edges.json"
    edges_file.write_text("[]", encoding="utf-8")

    assert outcomes_cli.main([
        "workflow-set", "--intent", "workflow-invalid",
        "--nodes-file", str(nodes_file), "--edges-file", str(edges_file),
        "--root", str(root), "--json",
    ]) == 2
    assert "workflow nodes JSON must be an object" in capsys.readouterr().err
    assert store.materialize().work[work["work_id"]].workflow_node is None


def test_cli_grants_and_revokes_scope_on_exact_project_link(
        tmp_path, capsys):
    root = tmp_path / "project-scope-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "project-scope-cli"
    store.submit_intent("Use one linked project", intent_id=intent_id)
    link = store.link_project(intent_id, "linked-project", link_id="link-one")

    grant_argv = [
        "project-scope-grant", "--intent", intent_id, "--link", "link-one",
        "--capability", "read", "--capability", "write",
        "--actor", "local-reviewer", "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(grant_argv) == 0
    granted = json.loads(capsys.readouterr().out)
    assert granted["schema"] == "ozagia.outcomes.project_scope_grant_result.v1"
    assert granted["link_id"] == link["link_id"]
    assert granted["capabilities"] == ["read", "write"]
    assert granted["epoch"] == 1
    state = store.materialize()
    scope = state.project_scopes["link-one"].payload
    assert scope["principal"].startswith("local-user:")
    assert "principal" not in granted

    assert outcomes_cli.main([
        "project-scope-revoke", "--intent", intent_id, "--link", "link-one",
        "--reason", "Access is no longer needed", "--actor", "local-reviewer",
        "--root", str(root), "--json",
    ]) == 0
    revoked = json.loads(capsys.readouterr().out)
    assert revoked["schema"] == "ozagia.outcomes.project_scope_revoke_result.v1"
    assert revoked["epoch"] == 2
    assert "link-one" not in store.materialize().project_scopes


def test_cli_project_scope_revoke_requires_reason(tmp_path):
    root = tmp_path / "project-scope-reason"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "scope-reason"
    store.submit_intent("Use linked project", intent_id=intent_id)
    store.link_project(intent_id, "linked-project", link_id="link-one")
    store.grant_project_scope(intent_id, "link-one", ["read"])

    with pytest.raises(SystemExit):
        outcomes_cli.main([
            "project-scope-revoke", "--intent", intent_id, "--link", "link-one",
            "--root", str(root),
        ])
    assert "link-one" in store.materialize().project_scopes


def _branch_cli_fixture(root: Path, intent_id: str) -> OutcomeStore:
    store = OutcomeStore(root)
    store.submit_intent("Choose the reviewed implementation path",
                        intent_id=intent_id)
    store.add_work(intent_id, "Select a review outcome", work_id="review")
    store.add_work(intent_id, "Verify approved path", work_id="verify")
    store.add_work(intent_id, "Revise rejected path", work_id="revise")
    store.set_workflow_graph(intent_id, {
        "review": {
            "schema": "ozagia.outcomes.workflow_node.v1",
            "node_type": "branch",
            "branch_group": "review-result",
            "branch_outcomes": ["approve", "revise"],
            "children_by_outcome": {
                "approve": ["verify"],
                "revise": ["revise"],
            },
        },
        "verify": {
            "schema": "ozagia.outcomes.workflow_node.v1",
            "node_type": "task",
        },
        "revise": {
            "schema": "ozagia.outcomes.workflow_node.v1",
            "node_type": "task",
        },
    }, [
        {
            "schema": "ozagia.outcomes.workflow_edge.v1",
            "parent_id": "review", "child_id": "verify",
            "edge_type": "branch_outcome", "branch_outcome": "approve",
        },
        {
            "schema": "ozagia.outcomes.workflow_edge.v1",
            "parent_id": "review", "child_id": "revise",
            "edge_type": "branch_outcome", "branch_outcome": "revise",
        },
    ])
    return store


def _create_branch_gate(root: Path, intent_id: str,
                        capsys) -> dict[str, object]:
    assert outcomes_cli.main([
        "workflow-branch-gate", "--intent", intent_id,
        "--branch", "review", "--outcome", "approve",
        "--gate-id", "review-approval", "--root", str(root), "--json",
    ]) == 0
    return json.loads(capsys.readouterr().out)


def _record_branch_decision(root: Path, intent_id: str, decision: str,
                            capsys, monkeypatch) -> dict[str, object]:
    gate_id = "review-approval"
    phrase = ("APPROVE " if decision == "approved" else "REJECT ") + gate_id

    class TTYInput(io.StringIO):
        def isatty(self) -> bool:
            return True

    class TTYOutput:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def isatty(self) -> bool:
            return True

        def write(self, value):
            return self.wrapped.write(value)

        def flush(self):
            return self.wrapped.flush()

    monkeypatch.setattr(outcomes_cli.sys, "stdin", TTYInput(phrase + "\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        TTYOutput(outcomes_cli.sys.stderr))
    assert outcomes_cli.main([
        "decision-record", "--intent", intent_id,
        "--gate-id", gate_id, "--decision", decision,
        "--root", str(root), "--json",
    ]) == 0
    return json.loads(capsys.readouterr().out)


def test_cli_records_and_selects_branch_through_three_explicit_steps(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "branch-approved"
    root.mkdir()
    store = _branch_cli_fixture(root, "branch-approved")

    gate = _create_branch_gate(root, "branch-approved", capsys)
    assert gate["required"] is True
    assert gate["action_digest"]
    assert gate["target"] == "review"
    decision = _record_branch_decision(
        root, "branch-approved", "approved", capsys, monkeypatch)
    assert decision["decision"] == "approved"
    decision_ref = decision["decision_ref"]

    assert outcomes_cli.main([
        "workflow-branch-select", "--intent", "branch-approved",
        "--branch", "review", "--outcome", "approve",
        "--decision-ref", decision_ref, "--root", str(root), "--json",
    ]) == 0
    selection = json.loads(capsys.readouterr().out)
    assert selection["selected_children"] == ["verify"]
    assert selection["skipped_children"] == ["revise"]
    state = store.materialize()
    assert state.branch_selections["review"].payload["decision_ref"] == decision_ref
    assert state.decisions[decision_ref].actor.startswith("local-tty-")


def test_cli_refuses_gate_decision_without_interactive_terminal(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "branch-noninteractive-decision"
    root.mkdir()
    store = _branch_cli_fixture(root, "branch-noninteractive-decision")
    _create_branch_gate(root, "branch-noninteractive-decision", capsys)
    before = store.materialize().cursor
    monkeypatch.setattr(outcomes_cli.sys, "stdin", io.StringIO("APPROVE\n"))

    assert outcomes_cli.main([
        "decision-record", "--intent", "branch-noninteractive-decision",
        "--gate-id", "review-approval", "--decision", "approved",
        "--root", str(root), "--json",
    ]) == 2
    assert "requires an interactive terminal" in capsys.readouterr().err
    after = store.materialize()
    assert after.cursor == before
    assert not after.decisions


def test_cli_wrong_gate_confirmation_does_not_record_any_decision(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "branch-wrong-confirmation"
    root.mkdir()
    store = _branch_cli_fixture(root, "branch-wrong-confirmation")
    _create_branch_gate(root, "branch-wrong-confirmation", capsys)
    before = store.materialize().cursor

    class TTYInput(io.StringIO):
        def isatty(self) -> bool:
            return True

    class TTYOutput:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def isatty(self) -> bool:
            return True

        def write(self, value):
            return self.wrapped.write(value)

        def flush(self):
            return self.wrapped.flush()

    monkeypatch.setattr(outcomes_cli.sys, "stdin",
                        TTYInput("APPROVE another-gate\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        TTYOutput(outcomes_cli.sys.stderr))

    assert outcomes_cli.main([
        "decision-record", "--intent", "branch-wrong-confirmation",
        "--gate-id", "review-approval", "--decision", "approved",
        "--root", str(root), "--json",
    ]) == 2
    assert "confirmation did not match" in capsys.readouterr().err
    after = store.materialize()
    assert after.cursor == before
    assert not after.decisions


def test_cli_branch_gate_validates_choice_before_appending_gate(
        tmp_path, capsys):
    root = tmp_path / "branch-invalid-outcome"
    root.mkdir()
    store = _branch_cli_fixture(root, "branch-invalid-outcome")
    before = store.materialize().cursor

    assert outcomes_cli.main([
        "workflow-branch-gate", "--intent", "branch-invalid-outcome",
        "--branch", "review", "--outcome", "not-declared",
        "--gate-id", "bad-gate", "--root", str(root), "--json",
    ]) == 2
    assert "outcomes.invalid_request" in capsys.readouterr().err
    after = store.materialize()
    assert after.cursor == before
    assert "bad-gate" not in after.gates


def test_cli_consultation_gate_decision_and_resolution_releases_dependency(
        tmp_path, capsys, monkeypatch):
    from ozagia.core.outcomes.workflow_contracts import (
        CONSULTATION_POLICY_SCHEMA, EDGE_SCHEMA, NODE_SCHEMA)

    root = tmp_path / "consultation-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Review and continue", intent_id="consultation-cli")
    intent_id = intent["intent_id"]
    store.add_work(intent_id, "Review", work_id="consult")
    store.add_work(intent_id, "Continue", work_id="continue",
                   depends_on=["consult"])
    policy = {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "review-policy",
        "required_responses": 2,
        "outcomes": ["accept", "revise"],
    }
    store.set_workflow_graph(intent_id, {
        "consult": {"schema": NODE_SCHEMA, "node_type": "consultation",
                    "consultation_policy_ref": "review-policy"},
        "continue": {"schema": NODE_SCHEMA, "node_type": "task"},
    }, [{"schema": EDGE_SCHEMA, "parent_id": "consult",
         "child_id": "continue", "edge_type": "depends_on"}])
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(json.dumps(policy), encoding="utf-8")
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(
        "RESPOND consultation-cli consult response-a accept\n"))
    consultation_tty_stderr = _TTYOutput()
    monkeypatch.setattr(outcomes_cli.sys, "stderr", consultation_tty_stderr)
    for response_id, respondent in (("response-a", "local"),
                                    ("response-b", "reviewer-b")):
        if respondent == "reviewer-b":
            from ozagia.core.outcomes.consultations import (
                record_consultation_response)
            record_consultation_response(
                store, intent_id, "consult", policy,
                response_id=response_id, respondent_ref=respondent,
                outcome="revise", observed_at_ms=1)
            continue
        assert outcomes_cli.main([
            "consultation-respond", "--intent", intent_id,
            "--work-id", "consult", "--policy-file", str(policy_file),
            "--response-id", response_id,
            "--outcome", "accept",
            "--observed-at-ms", "1", "--root", str(root), "--json",
        ]) == 0
        assert json.loads(capsys.readouterr().out)["response_id"] == response_id
    response_record = next(
        item for item in store._scan().records
        if item.payload.get("data", {}).get("schema")
        == "ozagia.outcomes.consultation_response.v1")
    local_principal = f"local-tty-uid:{os.getuid()}"
    assert response_record.actor == local_principal
    assert response_record.payload["data"]["respondent_ref"] == local_principal

    assert outcomes_cli.main([
        "consultation-gate", "--intent", intent_id, "--work-id", "consult",
        "--outcome", "accept", "--gate-id", "consult-gate",
        "--root", str(root), "--json",
    ]) == 0
    gate = json.loads(capsys.readouterr().out)
    assert gate["required"] is True
    assert gate["action_digest"]

    class TTYInput(io.StringIO):
        def isatty(self) -> bool:
            return True

    class TTYOutput:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def isatty(self) -> bool:
            return True

        def write(self, value):
            return self.wrapped.write(value)

        def flush(self):
            return self.wrapped.flush()

    monkeypatch.setattr(outcomes_cli.sys, "stdin",
                        TTYInput("APPROVE consult-gate\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        TTYOutput(outcomes_cli.sys.stderr))
    assert outcomes_cli.main([
        "decision-record", "--intent", intent_id,
        "--gate-id", "consult-gate", "--decision", "approved",
        "--root", str(root), "--json",
    ]) == 0
    decision_capture = capsys.readouterr()
    decision = json.loads(decision_capture.out)
    assert decision["decision"] == "approved"
    assert decision_capture.err

    assert outcomes_cli.main([
        "consultation-resolve", "--intent", intent_id,
        "--work-id", "consult", "--outcome", "accept",
        "--gate-id", "consult-gate", "--decision-ref",
        decision["decision_ref"], "--root", str(root), "--json",
    ]) == 0
    resolved = json.loads(capsys.readouterr().out)
    assert resolved["completed"] is True
    assert OutcomeStore(root).materialize().work["continue"].state == "queued"
    assert [item["work_id"] for item in
            OutcomeStore(root).ready_work(intent_id)["items"]] == ["continue"]


def _consultation_cli_fixture(root, tmp_path, intent_id="identity-check"):
    from ozagia.core.outcomes.workflow_contracts import (
        CONSULTATION_POLICY_SCHEMA, NODE_SCHEMA)

    root.mkdir()
    store = OutcomeStore(root)
    store.submit_intent("Review", intent_id=intent_id)
    store.add_work(intent_id, "Consult", work_id="consult")
    policy = {"schema": CONSULTATION_POLICY_SCHEMA,
              "policy_ref": "review-policy", "required_responses": 2,
              "outcomes": ["accept", "revise"]}
    store.set_workflow_graph(intent_id, {
        "consult": {"schema": NODE_SCHEMA, "node_type": "consultation",
                    "consultation_policy_ref": "review-policy"},
    }, [])
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(json.dumps(policy), encoding="utf-8")
    return store, policy_file


def test_cli_consultation_respond_refuses_without_tty_or_exact_confirmation(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "no-tty"
    store, policy_file = _consultation_cli_fixture(root, tmp_path)
    command = ["consultation-respond", "--intent", "identity-check",
               "--work-id", "consult", "--policy-file", str(policy_file),
               "--response-id", "response-a", "--outcome", "accept",
               "--observed-at-ms", "1", "--root", str(root), "--json"]
    before = len(store._scan().records)
    assert outcomes_cli.main(command) == 2
    assert "interactive terminal" in capsys.readouterr().err
    assert len(store._scan().records) == before

    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput("wrong phrase\n"))
    tty_stderr = _TTYOutput()
    monkeypatch.setattr(outcomes_cli.sys, "stderr", tty_stderr)
    assert outcomes_cli.main(command) == 2
    assert len(store._scan().records) == before
    assert not store.materialize().consultation_resolutions


def test_cli_consultation_response_binds_local_identity_and_rejects_duplicate(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "identity"
    store, policy_file = _consultation_cli_fixture(root, tmp_path)
    principal = f"local-tty-uid:{os.getuid()}"
    tty_stderr = _TTYOutput()
    monkeypatch.setattr(outcomes_cli.sys, "stderr", tty_stderr)
    command = ["consultation-respond", "--intent", "identity-check",
               "--work-id", "consult", "--policy-file", str(policy_file),
               "--response-id", "response-a", "--outcome", "accept",
               "--observed-at-ms", "1", "--root", str(root), "--json"]
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(
        "RESPOND identity-check consult response-a accept\n"))
    assert outcomes_cli.main(command) == 0
    capsys.readouterr()
    response_record = store._scan().records[-1]
    assert response_record.actor == principal
    assert response_record.payload["data"]["respondent_ref"] == principal

    before = len(store._scan().records)
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(
        "RESPOND identity-check consult response-b accept\n"))
    duplicate_command = list(command)
    duplicate_command[duplicate_command.index("response-a")] = "response-b"
    assert outcomes_cli.main(duplicate_command) == 2
    assert "already answered" in capsys.readouterr().err
    assert len(store._scan().records) == before


def test_cli_consultation_response_requires_the_named_local_uid(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "named-consultation-approver"
    from ozagia.core.outcomes.workflow_contracts import (
        CONSULTATION_POLICY_SCHEMA, NODE_SCHEMA)

    root.mkdir()
    store = OutcomeStore(root)
    store.submit_intent("Review", intent_id="identity-check")
    store.add_work("identity-check", "Consult", work_id="consult")
    principal = f"local-tty-uid:{os.getuid()}"
    policy = {"schema": CONSULTATION_POLICY_SCHEMA,
              "policy_ref": "review-policy", "required_responses": 2,
              "outcomes": ["accept", "revise"],
              "allowed_respondents": [principal]}
    store.set_workflow_graph("identity-check", {
        "consult": {"schema": NODE_SCHEMA, "node_type": "consultation",
                    "consultation_policy_ref": "review-policy",
                    "consultation_approvers": [principal]},
    }, [])
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(json.dumps(policy), encoding="utf-8")
    command = ["consultation-respond", "--intent", "identity-check",
               "--work-id", "consult", "--policy-file", str(policy_file),
               "--response-id", "response-named", "--outcome", "accept",
               "--observed-at-ms", "1", "--root", str(root), "--json"]

    monkeypatch.setattr(outcomes_cli.sys, "stdin",
                        _TTYInput("RESPOND identity-check consult response-named accept\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr", _TTYOutput())
    monkeypatch.setattr(outcomes_cli, "_local_tty_principal",
                        lambda: "local-tty-uid:1002")
    before = len(store._scan().records)
    assert outcomes_cli.main(command) == 2
    assert "not an allowed consultation approver" in capsys.readouterr().err
    assert len(store._scan().records) == before

    monkeypatch.setattr(outcomes_cli, "_local_tty_principal",
                        lambda: principal)
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(
        "RESPOND identity-check consult response-named accept\n"))
    assert outcomes_cli.main(command) == 0
    capsys.readouterr()
    from ozagia.core.outcomes.consultations import project_consultation
    response = project_consultation(store, "identity-check", "consult")
    assert response["responses"][0]["respondent_ref"] == principal


@pytest.mark.parametrize("decision,revise_first", [
    ("rejected", False),
    ("approved", True),
])
def test_cli_branch_selection_refuses_rejected_or_stale_decision(
        tmp_path, capsys, monkeypatch, decision, revise_first):
    root = tmp_path / f"branch-{decision}-{revise_first}"
    root.mkdir()
    store = _branch_cli_fixture(root, f"branch-{decision}-{revise_first}")
    _create_branch_gate(root, f"branch-{decision}-{revise_first}", capsys)
    recorded = _record_branch_decision(
        root, f"branch-{decision}-{revise_first}", decision, capsys,
        monkeypatch)
    if revise_first:
        store.revise_intent(f"branch-{decision}-{revise_first}",
                            "Choose a different review path")

    assert outcomes_cli.main([
        "workflow-branch-select", "--intent",
        f"branch-{decision}-{revise_first}", "--branch", "review",
        "--outcome", "approve", "--decision-ref", recorded["decision_ref"],
        "--root", str(root), "--json",
    ]) == 2
    assert "outcomes." in capsys.readouterr().err
    assert not store.materialize().branch_selections


@pytest.mark.parametrize("refusal", ["stale_base", "revoked"])
def test_cli_local_effect_refuses_stale_or_revoked_request(
        tmp_path, capsys, refusal):
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    store = OutcomeStore(root)
    intent_id = f"local-cli-{refusal}"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    base = hashlib.sha256(target.read_bytes()).hexdigest()
    replacement = tmp_path / "replacement.py"
    replacement.write_text("value = 2\n", encoding="utf-8")
    if refusal == "stale_base":
        target.write_text("value = 9\n", encoding="utf-8")
        expected_error = "outcomes.stale"
    else:
        revoke_pilot(store, intent_id, targets=["module.py"])
        expected_error = "outcomes.effect_revoked"

    exit_code = outcomes_cli.main([
        "effect-local", "--intent", intent_id,
        "--attempt", attempt["attempt_id"], "--target", "module.py",
        "--expected-base", base, "--new-text-file", str(replacement),
        "--root", str(root), "--json",
    ])
    assert exit_code == 2
    assert expected_error in capsys.readouterr().err
    assert target.read_text(encoding="utf-8") == (
        "value = 9\n" if refusal == "stale_base" else "value = 1\n")
    states = [row["state"] for row in store.inspect(intent_id)["effects"]]
    assert states == (["intended", "failed"]
                      if refusal == "stale_base" else [])

def test_cli_validates_exact_applied_host_receipt(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "src" / "module.py"
    target.parent.mkdir()
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "src/module.py")
    _git(root, "commit", "-qm", "validation base")

    state_dir = tmp_path / "outcomes-state"
    state_dir.mkdir()
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = "validate-host-effect"
    store.submit_intent(
        "Update module", criteria=["value is two"], intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    attempt_id = attempt["attempt_id"]
    old_bytes = target.read_bytes()
    expected = hashlib.sha256(old_bytes).hexdigest()
    new_text = "value = 2\n"
    replacement = tmp_path / "replacement.py"
    replacement.write_text(new_text, encoding="utf-8")
    grant_id, epoch = "host-validation-grant", 3
    monkeypatch.setenv("OZAGIA_OUTCOMES_HOST_GRANT", json.dumps({
        "grant_id": grant_id, "grant_epoch": epoch,
    }))

    with _HostServer(target, intent_id, attempt_id, grant_id,
                     expected, new_text) as server:
        monkeypatch.setenv("OZAGIA_OUTCOMES_HOST_URL", server.url)
        effect_exit = outcomes_cli.main([
            "effect", "--intent", intent_id, "--attempt", attempt_id,
            "--target", "src/module.py", "--expected-base", expected,
            "--new-text-file", str(replacement), "--root", str(root),
            "--state-dir", str(state_dir), "--json",
        ])
        assert effect_exit == 0
        effect_result = json.loads(capsys.readouterr().out)
        assert effect_result["effect"]["state"] == "applied"

    validation_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", grant_id,
        "--root", str(root), "--state-dir", str(state_dir),
        "--idempotency-key", "validation-attempt-1", "--observed-at",
        "1800000000000", "--json",
    ])
    assert validation_exit == 0
    validation = json.loads(capsys.readouterr().out)
    assert validation["schema"] == "ozagia.outcomes.validation_result.v1"
    assert validation["intent_id"] == intent_id
    assert validation["target"] == "src/module.py"
    assert validation["passed"] is True
    assert validation["freshness"] == "current"
    assert validation["artifact_digest"] == hashlib.sha256(
        new_text.encode()).hexdigest()
    assert [check["name"] for check in validation["checks"]] == [
        "git_diff_check", "python_ast_parse",
        "target_unchanged_after_validation"]

    retry_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", grant_id,
        "--root", str(root), "--state-dir", str(state_dir),
        "--idempotency-key", "validation-attempt-1", "--observed-at",
        "1800000000000", "--json",
    ])
    assert retry_exit == 0
    retry = json.loads(capsys.readouterr().out)
    assert retry["duplicate"] is True
    assert retry["evidence_ref"] == validation["evidence_ref"]

    evidence = read_evidence_store(root, kind="validation")
    assert evidence["counts"]["total"] == 1
    assert evidence["records"][0]["validation"]["passed"] is True
    outcome = store.inspect(intent_id)
    assert any(row["record_id"] == validation["evidence_ref"]
               and row["source"] == "ozagia.outcomes.validation"
               for row in outcome["evidence"])


def test_cli_validation_refuses_missing_or_unapplied_receipt(
        tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "validate-no-effect"
    store.submit_intent("Do nothing", intent_id=intent_id)

    exit_code = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "missing",
        "--root", str(root), "--json",
    ])
    assert exit_code == 2
    assert "outcomes.not_found" in capsys.readouterr().err
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 0

    work = store.add_work(intent_id, "Do nothing")
    attempt = store.start_attempt(intent_id, work["work_id"])
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    store.record_effect(
        intent_id, attempt["attempt_id"], "uncertain-effect",
        state_name="uncertain", target="module.py",
        expected_base=hashlib.sha256(b"before\n").hexdigest(),
        observed_receipt={"action_digest": "a" * 64},
        lease_generation=attempt["lease_generation"],
        revision_hash=attempt["revision_hash"],
    )
    exit_code = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "uncertain-effect",
        "--root", str(root), "--json",
    ])
    assert exit_code == 2
    assert "outcomes.invalid_state" in capsys.readouterr().err
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 0


def test_cli_accepts_reconciled_applied_and_rejects_stale_revision(
        tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "module.py")
    _git(root, "commit", "-qm", "validation base")

    store = OutcomeStore(root)
    intent_id = "validate-reconciled-effect"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    base = hashlib.sha256(target.read_bytes()).hexdigest()
    new_text = "value = 2\n"
    target.write_text(new_text, encoding="utf-8")
    new_hash = hashlib.sha256(new_text.encode()).hexdigest()
    store.record_effect(
        intent_id, attempt["attempt_id"], "reconciled-grant",
        state_name="reconciled", target="module.py", expected_base=base,
        observed_receipt={
            "action_digest": action_digest_for("module.py", base, new_text),
            "observed_base": base, "new_hash": new_hash,
            "resolution": "applied",
        },
        lease_generation=attempt["lease_generation"],
        revision_hash=attempt["revision_hash"],
    )

    validation_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "reconciled-grant",
        "--root", str(root), "--json",
    ])
    assert validation_exit == 0
    validation = json.loads(capsys.readouterr().out)
    assert validation["passed"] is True
    assert validation["revision_hash"] == attempt["revision_hash"]

    store.revise_intent(intent_id, "A different request")
    stale_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "reconciled-grant",
        "--root", str(root), "--json",
    ])
    assert stale_exit == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 1


def test_validation_journal_append_rechecks_revision_after_checks(
        tmp_path, monkeypatch, capsys):
    from ozagia.core.outcomes import EffectAdapter, EffectRequest
    from ozagia.core.outcomes import validation as validation_module

    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "module.py")
    _git(root, "commit", "-qm", "validation base")

    store = OutcomeStore(root)
    intent_id = "validate-revision-race"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    expected = hashlib.sha256(target.read_bytes()).hexdigest()
    new_text = "value = 2\n"
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent_id, attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=expected, new_text=new_text))

    args = [
        "validate", "--intent", intent_id, "--effect-key", effect.effect_key,
        "--root", str(root), "--idempotency-key", "validation-race-retry",
        "--observed-at", "1800000000000", "--json",
    ]
    assert outcomes_cli.main(args) == 0
    first_result = json.loads(capsys.readouterr().out)
    assert first_result["passed"] is True
    prior_evidence_ids = [
        row["record_id"] for row in store.inspect(intent_id)["evidence"]]
    assert prior_evidence_ids

    record_validation = validation_module.ES.record_validation

    def record_then_steer(*args, **kwargs):
        evidence = record_validation(*args, **kwargs)
        store.revise_intent(intent_id, "A newer request during validation")
        return evidence

    monkeypatch.setattr(validation_module.ES, "record_validation", record_then_steer)
    exit_code = outcomes_cli.main(args)
    assert exit_code == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert [row["record_id"] for row in store.inspect(intent_id)["evidence"]] == (
        prior_evidence_ids)
    assert store.inspect(intent_id)["intent"]["revision"] == 2
    evidence = read_evidence_store(root, kind="validation")
    assert evidence["counts"]["total"] == 1
    assert evidence["records"][0]["validation"]["artifact_digest"] == (
        hashlib.sha256(new_text.encode()).hexdigest())


def test_strict_validation_replays_prior_fingerprint_record(
        tmp_path, capsys):
    from ozagia.core.outcomes import EffectAdapter, EffectRequest, validate_effect

    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "module.py")
    _git(root, "commit", "-qm", "validation base")

    store = OutcomeStore(root)
    intent_id = "validate-previous-fingerprint"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    expected = hashlib.sha256(target.read_bytes()).hexdigest()
    new_text = "value = 2\n"
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent_id, attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=expected, new_text=new_text))
    first = validate_effect(
        store, effect, require_current_revision=False,
        idempotency_key="historical-validation-key",
        observed_at=1_800_000_000_000)
    existing_evidence = [
        row["record_id"] for row in store.inspect(intent_id)["evidence"]]

    exit_code = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", effect.effect_key,
        "--root", str(root), "--idempotency-key", "historical-validation-key",
        "--observed-at", "1800000000000", "--json",
    ])
    assert exit_code == 0
    replay = json.loads(capsys.readouterr().out)
    assert replay["duplicate"] is True
    assert replay["evidence_ref"] == first.evidence_ref
    assert [row["record_id"] for row in store.inspect(intent_id)["evidence"]] == (
        existing_evidence)
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 1


def test_cli_records_and_summarizes_journal_measurements(tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Run the bounded pilot", intent_id="pilot-measure")
    common = [
        "--root", str(root), "--intent", "pilot-measure",
        "--revision-hash", intent["revision_hash"], "--run-id", "run-1",
        "--observed-at", "1800000000000", "--json",
    ]
    record_args = [
        "measurement", "record", *common, "--kind", "run_finished",
        "--measurement-id", "finish-1", "--duration-ms", "1250",
        "--input-tokens", "20", "--output-tokens", "30",
        "--cost-microusd", "7",
    ]

    assert outcomes_cli.main(record_args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["schema"] == "ozagia.outcomes.measurement_result.v1"
    assert first["duplicate"] is False
    assert outcomes_cli.main(record_args) == 0
    duplicate = json.loads(capsys.readouterr().out)
    assert duplicate["duplicate"] is True
    assert duplicate["event_ref"] == first["event_ref"]

    assert outcomes_cli.main([
        "measure", "summary", "--root", str(root),
        "--intent", "pilot-measure", "--json",
    ]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["schema"] == "ozagia.outcomes.measurement_summary.v1"
    assert summary["counts"]["run_finished"] == 1
    assert summary["totals"] == {
        "duration_ms": 1250, "input_tokens": 20,
        "output_tokens": 30, "cost_microusd": 7,
    }


def test_local_outcomes_work_without_optional_host_crypto(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    script = r"""
import sys

class BlockCryptography:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "cryptography" or fullname.startswith("cryptography."):
            raise ModuleNotFoundError("cryptography intentionally blocked")

sys.meta_path.insert(0, BlockCryptography())
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeStoreError
from ozagia.core.outcomes.store import _verify_pinned_envelope
from ozagia.outcomes_cli import main

root = sys.argv[1]
store = OutcomeStore(root)
store.submit_intent("Local work remains available", intent_id="local-only")
assert main(["list", "--root", root, "--json"]) == 0
try:
    _verify_pinned_envelope({
        "schema": "ozagia.outcomes.dev_manager_binding.v1",
        "signature_algorithm": "Ed25519", "intent_id": "local-only",
        "signature": "AA==", "issued_at": "2026-11-30T00:00:00+00:00",
        "expires_at": "2026-12-01T00:00:00+00:00", "binding": {},
    }, "local-only", b"k" * 32, 1_800_000_000_000)
except OutcomeStoreError as exc:
    assert "install ozagia[outcomes-host]" in str(exc)
else:
    raise AssertionError("host binding was not rejected without crypto")
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(root)], cwd=root,
        capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_cli_reconciles_uncertain_effect_after_restart_without_rewriting(
        tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    store = OutcomeStore(root)
    intent = store.submit_intent("Update the module", intent_id="reconcile-cli")
    work = store.add_work(intent["intent_id"], "Update the module")
    attempt = store.start_attempt(intent["intent_id"], work["work_id"])
    base = hashlib.sha256(target.read_bytes()).hexdigest()
    replacement = "value = 2\n"

    def write_then_lose_receipt(root_path, source, new_text, *, error_cls):
        txn.write_source(root_path, source, new_text, error_cls=error_cls)
        raise OSError("simulated process loss after atomic replace")

    uncertain = EffectAdapter(store, write=write_then_lose_receipt).apply(
        EffectRequest(intent["intent_id"], attempt["attempt_id"],
                      "module.py", base, replacement,
                      effect_key="uncertain-cli-effect"))
    assert uncertain.state == "uncertain"
    expected_new = hashlib.sha256(target.read_bytes()).hexdigest()

    argv = [
        "reconcile", "--intent", intent["intent_id"],
        "--attempt", attempt["attempt_id"], "--effect-key", uncertain.effect_key,
        "--resolution", "applied", "--new-hash", expected_new,
        "--root", str(root), "--idempotency-key", "reconcile-once",
        "--observed-at", "1800000000000", "--json",
    ]
    reopened = OutcomeStore(root)
    before = target.read_bytes()
    no_digest = [arg for arg in argv if arg not in ("--new-hash", expected_new)]
    assert outcomes_cli.main(no_digest) == 2
    assert "outcomes.invalid_request" in capsys.readouterr().err
    wrong_digest = list(argv)
    wrong_digest[wrong_digest.index("--new-hash") + 1] = "0" * 64
    assert outcomes_cli.main(wrong_digest) == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert [row["state"] for row in reopened.inspect(
        intent["intent_id"])["effects"]] == ["intended", "uncertain"]
    assert target.read_bytes() == before

    assert outcomes_cli.main(argv) == 0
    reconciled = json.loads(capsys.readouterr().out)
    assert reconciled["schema"] == "ozagia.outcomes.reconciliation_result.v1"
    assert reconciled["effect"]["state"] == "reconciled"
    assert reconciled["effect"]["resolution"] == "applied"
    assert target.read_bytes() == before
    assert [row["state"] for row in reopened.inspect(
        intent["intent_id"])["effects"]] == ["intended", "uncertain", "reconciled"]

    assert outcomes_cli.main(argv) == 0
    duplicate = json.loads(capsys.readouterr().out)
    assert duplicate["effect"]["duplicate"] is True
    assert target.read_bytes() == before


def test_return_to_work_cli_pages_read_only_and_reports_torn_tail(
        tmp_path, capsys):
    root = tmp_path / "return-to-work-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "return-to-work-cli"
    store.submit_intent("Complete the reviewed change", intent_id=intent_id)
    store.add_work(intent_id, "Implement change", work_id="implement")
    journal = store.journal
    original = journal.read_bytes()
    initial_cursor = store.materialize().cursor

    args = ["return-to-work", intent_id, "--root", str(root),
            "--limit", "1", "--json"]
    assert outcomes_cli.main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["schema"] == "ozagia.outcomes.return_to_work.v1"
    assert first["cursor"] == 0
    assert first["next_cursor"] == 1
    assert first["more"] is True
    assert len(first["milestones"]) == 1
    assert journal.read_bytes() == original

    next_args = ["return-to-work", intent_id, "--root", str(root),
                 "--after", str(first["next_cursor"]), "--limit", "1",
                 "--json"]
    assert outcomes_cli.main(next_args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["cursor"] == first["next_cursor"]
    assert second["next_cursor"] == 2
    assert second["more"] is False
    assert second["milestones"][0]["event"] == "work.added"
    assert journal.read_bytes() == original

    with journal.open("ab") as stream:
        stream.write(b'{"incomplete":')
    with_torn_tail = journal.read_bytes()
    restarted = OutcomeStore(root)
    torn_args = ["return-to-work", intent_id, "--root", str(root),
                 "--json"]
    assert outcomes_cli.main(torn_args) == 0
    torn = json.loads(capsys.readouterr().out)
    assert torn["tail_truncated"] is True
    assert torn["next_cursor"] == initial_cursor
    assert journal.read_bytes() == with_torn_tail
    assert restarted.materialize().cursor == initial_cursor


def test_advisory_timeout_cli_records_and_replays_conservative_hold(
        tmp_path, capsys):
    root = tmp_path / "advisory-timeout-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "timeout-cli"
    store.submit_intent("Review the queued change", intent_id=intent_id)
    work = store.add_work(intent_id, "Review", work_id="review")
    from ozagia.core.outcomes.calendar_events import admit_occurrence
    admit_occurrence(store, intent_id, occurrence_id="review-reminder",
                     revision=1, scheduled_at_ms=1, policy="notify")
    args = ["advisory-timeout", "--intent", intent_id,
            "--occurrence-id", "review-reminder", "--schedule-revision", "1",
            "--work-id", work["work_id"], "--timeout-ms", "50",
            "--root", str(root), "--json"]
    assert outcomes_cli.main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["schema"] == "ozagia.outcomes.advisory_timeout.v1"
    assert first["fallback"] == "hold"
    assert first["timeout_ms"] == 50
    assert first["duplicate"] is False
    assert outcomes_cli.main(args) == 0
    retry = json.loads(capsys.readouterr().out)
    assert retry["duplicate"] is True
    assert retry["event_ref"] == first["event_ref"]
    assert OutcomeStore(root).materialize().attempts_for(intent_id) == []


def test_advisory_timeout_scan_cli_catches_up_after_restart(tmp_path, capsys):
    root = tmp_path / "advisory-timeout-scan-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "timeout-scan-cli"
    store.submit_intent("Review the queued change", intent_id=intent_id)
    work = store.add_work(intent_id, "Review", work_id="review")
    from ozagia.core.outcomes.calendar_events import admit_occurrence
    for occurrence in ("review-reminder-a", "review-reminder-b"):
        admit_occurrence(store, intent_id, occurrence_id=occurrence,
                         revision=1, scheduled_at_ms=1, policy="notify")
    work_map = tmp_path / "work-map.json"
    work_map.write_text(json.dumps({
        "review-reminder-a": work["work_id"],
        "review-reminder-b": work["work_id"],
    }))
    args = ["advisory-timeout-scan", "--intent", intent_id,
            "--work-map-file", str(work_map), "--timeout-ms", "50",
            "--root", str(root), "--json"]

    assert outcomes_cli.main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["schema"] == "ozagia.outcomes.calendar_timeout_scan.v1"
    assert [item["occurrence_id"] for item in first["holds"]] == [
        "review-reminder-a", "review-reminder-b"]
    assert outcomes_cli.main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["holds"] == []
    assert len(OutcomeStore(root).materialize().records) == first["snapshot_seq"] + 2
    assert OutcomeStore(root).materialize().attempts_for(intent_id) == []


def test_cli_exposes_distinct_effect_cancellation_request_and_finalize(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "cancel-request-cli"
    root.mkdir()
    store = OutcomeStore(root)
    calls = []
    monkeypatch.setattr(outcomes_cli, "OutcomeStore",
                        lambda *_args, **_kwargs: store)
    monkeypatch.setattr(store, "request_work_cancellation",
                        lambda *args, **kwargs: calls.append((args, kwargs))
                        or {"request_ref": "cancel-request-1", "state": "pending"},
                        raising=False)
    monkeypatch.setattr(store, "finalize_work_cancellation",
                        lambda *args, **kwargs: calls.append((args, kwargs))
                        or {"request_ref": args[1], "state": "cancelled"},
                        raising=False)

    request_args = [
        "work-cancel-request", "--intent", "intent-cli", "--work-id", "work-cli",
        "--attempt-id", "attempt-cli", "--effect-ref", "effect-record-cli",
        "--lease-generation", "7", "--cause", "operator_stop",
        "--reason", "operator requested stop", "--expected-revision-hash", "a" * 64,
        "--idempotency-key", "cancel-cli-once", "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(request_args) == 0
    request = json.loads(capsys.readouterr().out)
    assert request == {
        "schema": "ozagia.outcomes.cancellation_request_result.v1",
        "request_ref": "cancel-request-1", "state": "pending",
    }
    assert calls[0] == (("intent-cli", "work-cli", "attempt-cli"), {
        "cause": "operator_stop", "reason": "operator requested stop",
        "effect_ref": "effect-record-cli", "expected_revision_hash": "a" * 64,
        "lease_generation": 7, "actor": "local-cli",
        "idempotency_key": "cancel-cli-once",
    })

    assert outcomes_cli.main([
        "work-cancel-finalize", "--intent", "intent-cli",
        "--request-ref", "cancel-request-1", "--root", str(root), "--json",
    ]) == 0
    finalized = json.loads(capsys.readouterr().out)
    assert finalized == {
        "schema": "ozagia.outcomes.cancellation_finalization_result.v1",
        "request_ref": "cancel-request-1", "state": "cancelled",
    }
    assert calls[1] == (("intent-cli", "cancel-request-1"),
                        {"actor": "local-cli"})
