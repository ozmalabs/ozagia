from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
from typing import Any

from ozagia.core.outcomes.effects import EffectAdapter, EffectRequest
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.view import VIEW_SCHEMA
from ozagia.integrations.mcp.outcomes import outcomes_tools
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter
from ozagia.integrations.outcomes.settings_skill import (
    TRUSTED_SETTINGS_POLICY_REF,
)


def _tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def _tools(store: OutcomeStore) -> dict[str, tuple[dict[str, Any], Any]]:
    return {
        spec["name"]: (spec, handler)
        for spec, handler in outcomes_tools(store)
    }


def _git_init(root: Path) -> None:
    commands = [
        ["git", "init", "-q", "-b", "main"],
        ["git", "config", "user.name", "Ozagia MCP Test"],
        ["git", "config", "user.email", "mcp@example.invalid"],
        ["git", "add", "module.py"],
        ["git", "commit", "-qm", "validation base"],
    ]
    for command in commands:
        subprocess.run(command, cwd=root, check=True, capture_output=True)


def test_outcomes_mcp_reads_versioned_list_view_and_events_without_writes(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    created = store.submit_intent(
        "Add a bounded local change",
        criteria=["validation passes"],
        context_refs=["workspace:fixture"],
        project_ref="project:fixture",
        interpretation="one-file change",
        principal="local-user",
        intent_id="intent-mcp-1",
    )
    before = _tree(root)
    tools = _tools(store)

    listed = tools["outcomes_list"][1]({"limit": 10})
    detail = tools["outcomes_show"][1](
        {"intent_id": created["intent_id"], "events_limit": 20})
    events = tools["outcomes_events"][1](
        {"intent_id": created["intent_id"], "after": 0, "limit": 20})

    assert listed["schema"] == VIEW_SCHEMA
    assert listed["kind"] == "list"
    assert listed["intents"][0]["intent_id"] == created["intent_id"]
    assert detail["schema"] == VIEW_SCHEMA
    assert detail["kind"] == "intent"
    assert any(item["id"] == "work.add" for item in detail["operations"])
    assert events["records"]
    assert events["records"][0]["intent_id"] == created["intent_id"]
    assert _tree(root) == before


def test_outcomes_mcp_bounds_inputs_and_returns_versioned_errors(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    tools = _tools(store)

    bad_limit = tools["outcomes_list"][1]({"limit": 0})
    bad_cursor = tools["outcomes_events"][1](
        {"intent_id": "intent-mcp-1", "after": -1})
    missing_intent = tools["outcomes_show"][1]({"intent_id": "missing"})

    assert bad_limit == {
        "ok": False, "code": "outcomes.invalid_request",
        "error": "limit must be between 1 and 500",
    }
    assert bad_cursor == {
        "ok": False, "code": "outcomes.invalid_request",
        "error": "after must be between 0 and 9223372036854775807",
    }
    assert missing_intent["ok"] is False
    assert missing_intent["code"] == "outcomes.not_found"
    assert "does not exist" in missing_intent["error"].lower()


def test_outcomes_mcp_specs_are_versioned_and_mutations_are_idempotent(
        tmp_path: Path) -> None:
    from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA, NODE_SCHEMA

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    tools = _tools(store)

    assert {"outcomes_list", "outcomes_show", "outcomes_events",
            "outcomes_return_to_work",
            "outcomes_forecasts",
            "outcomes_quota",
            "outcomes_settings_preview",
            "outcomes_settings_gate",
            "outcomes_settings_apply",
            "outcomes_settings_rollback",
            "outcomes_expertise_check",
            "outcomes_evidence_record",
            "outcomes_work_add",
            "outcomes_work_interrupt",
            "outcomes_work_cancel_request",
            "outcomes_work_cancel_finalize",
            "outcomes_work_retry",
            "outcomes_workflow_set",
            "outcomes_attempt_queue", "outcomes_attempt_start",
            "outcomes_attempt_finish",
            "outcomes_validate_python_effect",
            "outcomes_branch_gate", "outcomes_branch_select",
            "outcomes_consultation_gate", "outcomes_consultation_status",
            "outcomes_consultation_resolve"} == set(tools)
    assert tools["outcomes_show"][0]["inputSchema"]["required"] == ["intent_id"]
    assert all(spec["inputSchema"]["additionalProperties"] is False
               for spec, _handler in tools.values())
    assert "outcomes_decision_record" not in tools

    assert tools["outcomes_work_cancel_request"][0]["inputSchema"]["required"] == [
        "intent_id", "work_id", "attempt_id", "effect_ref", "cause",
        "reason", "expected_revision_hash", "lease_generation",
        "idempotency_key",
    ]
    assert tools["outcomes_work_cancel_finalize"][0]["inputSchema"]["required"] == [
        "intent_id", "request_ref",
    ]

    calls = []
    store.request_work_cancellation = (
        lambda *args, **kwargs: calls.append((args, kwargs))
        or {"request_ref": "mcp-request", "state": "pending"})
    store.finalize_work_cancellation = (
        lambda *args, **kwargs: calls.append((args, kwargs))
        or {"request_ref": args[1], "state": "cancelled"})
    requested = tools["outcomes_work_cancel_request"][1]({
        "intent_id": "intent-mcp", "work_id": "work-mcp",
        "attempt_id": "attempt-mcp", "effect_ref": "effect-record-mcp",
        "cause": "operator_stop",
        "reason": "operator requested stop",
        "expected_revision_hash": "a" * 64,
        "lease_generation": 13,
        "idempotency_key": "mcp-cancel-once",
    })
    assert requested == {
        "ok": True,
        "schema": "ozagia.outcomes.cancellation_request_result.v1",
        "request_ref": "mcp-request", "state": "pending",
    }
    assert calls[0] == (("intent-mcp", "work-mcp", "attempt-mcp"), {
        "cause": "operator_stop", "effect_ref": "effect-record-mcp",
        "reason": "operator requested stop",
        "expected_revision_hash": "a" * 64, "lease_generation": 13,
        "actor": "mcp", "idempotency_key": "mcp-cancel-once",
    })
    finalized = tools["outcomes_work_cancel_finalize"][1]({
        "intent_id": "intent-mcp", "request_ref": "mcp-request",
    })
    assert finalized == {
        "ok": True,
        "schema": "ozagia.outcomes.cancellation_finalization_result.v1",
        "request_ref": "mcp-request", "state": "cancelled",
    }
    assert calls[1] == (("intent-mcp", "mcp-request"), {"actor": "mcp"})

    intent = store.submit_intent(
        "Choose one local route", criteria=["route selected"],
        intent_id="intent-mcp-branch")
    store.add_work(intent["intent_id"], "Choose route", work_id="branch")
    store.add_work(intent["intent_id"], "Review", work_id="review")
    store.add_work(intent["intent_id"], "Direct", work_id="direct")
    store.set_workflow_graph(intent["intent_id"], {
        "branch": {"schema": NODE_SCHEMA, "node_type": "branch",
                   "branch_group": "route",
                   "branch_outcomes": ["review", "direct"],
                   "children_by_outcome": {"review": ["review"],
                                           "direct": ["direct"]}},
        "review": {"schema": NODE_SCHEMA, "node_type": "task"},
        "direct": {"schema": NODE_SCHEMA, "node_type": "task"},
    }, [
        {"schema": EDGE_SCHEMA, "parent_id": "branch", "child_id": "review",
         "edge_type": "branch_outcome", "branch_outcome": "review"},
        {"schema": EDGE_SCHEMA, "parent_id": "branch", "child_id": "direct",
         "edge_type": "branch_outcome", "branch_outcome": "direct"},
    ])
    key = "mcp-branch-gate-request"
    gate = tools["outcomes_branch_gate"][1]({
        "intent_id": "intent-mcp-branch", "branch_id": "branch",
        "outcome": "review", "gate_id": "gate-review",
        "idempotency_key": key})
    assert gate["ok"] is True
    assert gate["required"] is True
    assert tools["outcomes_branch_gate"][1]({
        "intent_id": "intent-mcp-branch", "branch_id": "branch",
        "outcome": "review", "gate_id": "gate-review",
        "idempotency_key": key})["duplicate"] is True

    gate_record = store.materialize().gates["gate-review"].payload
    decision = store.record_decision(
        "intent-mcp-branch", "gate-review", "approved",
        revision_hash=gate_record["revision_hash"],
        action_digest=gate_record["action_digest"],
        target=gate_record["target"],
        idempotency_key="operator-decision-request", actor="operator")
    selected = tools["outcomes_branch_select"][1]({
        "intent_id": "intent-mcp-branch", "branch_id": "branch",
        "outcome": "review", "decision_ref": decision["record_id"],
        "idempotency_key": "mcp-selection-request"})
    assert selected["ok"] is True
    assert selected["selected_children"] == ["review"]
    assert selected["skipped_children"] == ["direct"]
    replay = OutcomeStore(root, state_dir=root / "state").materialize()
    assert replay.branch_selections["branch"].payload["outcome"] == "review"


def test_settings_transaction_is_available_on_mcp_and_manual_but_not_approval(
        tmp_path: Path) -> None:
    root = tmp_path / "settings-repo"
    root.mkdir()
    config = root / "ozagia" / "config.toml"
    config.parent.mkdir()
    config.write_text('[ui]\ntheme = "auto"\n', encoding="utf-8")
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent(
        "Change a repository setting", intent_id="intent-mcp-settings")
    manual = ManualOutcomesAdapter(store)
    tools = _tools(store)
    values = {"models.local_only": True}

    prepared = manual.settings_preview(
        intent["intent_id"], "settings-one", values)
    preview = tools["outcomes_settings_preview"][1]({
        "intent_id": intent["intent_id"],
        "transaction_id": "settings-one", "values": values,
    })
    assert preview["ok"] is True and preview["duplicate"] is True
    assert preview["artifact_ref"] == prepared["artifact_ref"]
    assert b"models.local_only" not in store.journal.read_bytes()

    gate = tools["outcomes_settings_gate"][1]({
        "intent_id": intent["intent_id"], "transaction_id": "settings-one",
        "gate_id": "settings-apply", "operation": "apply",
    })
    assert gate["ok"] is True
    assert manual.settings_gate(
        intent["intent_id"], "settings-one", "settings-apply",
        operation="apply")["duplicate"] is True
    cursor = store.materialize().cursor
    denied = tools["outcomes_settings_apply"][1]({
        "intent_id": intent["intent_id"], "transaction_id": "settings-one",
        "decision_ref": "not-an-approved-decision",
    })
    assert denied["ok"] is False
    assert store.materialize().cursor == cursor
    assert 'local_only = true' not in config.read_text(encoding="utf-8")

    apply_decision = store.record_decision(
        intent["intent_id"], "settings-apply", "approved",
        action_digest=gate["action_digest"],
        target="settings:settings-one:apply",
        expected_base=gate["expected_base"],
        policy_version=TRUSTED_SETTINGS_POLICY_REF,
        revision_hash=intent["revision_hash"])
    applied = tools["outcomes_settings_apply"][1]({
        "intent_id": intent["intent_id"], "transaction_id": "settings-one",
        "decision_ref": apply_decision["decision_ref"],
    })
    assert applied["ok"] is True and applied["state"] == "applied"
    assert "local_only = true" in config.read_text(encoding="utf-8")

    rollback_gate = manual.settings_gate(
        intent["intent_id"], "settings-one", "settings-rollback",
        operation="rollback")
    rollback_decision = store.record_decision(
        intent["intent_id"], "settings-rollback", "approved",
        action_digest=rollback_gate["action_digest"],
        target="settings:settings-one:rollback",
        expected_base=rollback_gate["expected_base"],
        policy_version=TRUSTED_SETTINGS_POLICY_REF,
        revision_hash=intent["revision_hash"])
    rolled_back = tools["outcomes_settings_rollback"][1]({
        "intent_id": intent["intent_id"], "transaction_id": "settings-one",
        "decision_ref": rollback_decision["decision_ref"],
    })
    assert rolled_back["ok"] is True and rolled_back["state"] == "rolled_back"
    assert config.read_text(encoding="utf-8") == '[ui]\ntheme = "auto"\n'


def test_outcomes_mcp_expertise_check_is_read_only_and_reports_gaps(
        tmp_path: Path) -> None:
    from ozagia.core.outcomes.expertise import define_expertise

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Check expertise readiness", intent_id="intent-mcp-expertise")[
            "intent_id"]
    work = store.add_work(intent_id, "Review change", work_id="review-work")
    define_expertise(
        store, intent_id, "review-basics", 1,
        "Check the current gate.", scope_ref=intent_id,
        provenance_refs=["source:review-check"])
    before = store.materialize().cursor

    tools = _tools(store)
    result = tools["outcomes_expertise_check"][1]({
        "intent_id": intent_id,
        "work_id": work["work_id"],
        "expertise_ids": ["review-basics"],
    })

    assert result["ready"] is False
    assert result["gaps"][0]["code"] == "inactive"
    assert store.materialize().cursor == before


def test_outcomes_mcp_requests_consultation_gate_and_resolution_only(
        tmp_path: Path) -> None:
    from ozagia.core.outcomes.consultations import record_consultation_response
    from ozagia.core.outcomes.workflow_contracts import (
        CONSULTATION_POLICY_SCHEMA, EDGE_SCHEMA, NODE_SCHEMA)

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    tools = _tools(store)
    intent_id = store.submit_intent(
        "Review and continue", intent_id="intent-mcp-consult")["intent_id"]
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
    revision_hash = store.materialize().intent(intent_id).revision_hash
    policy_snapshot = {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "review-policy",
        "required_responses": 2,
        "outcomes": ["accept", "revise"],
    }
    pending_call = tools["outcomes_consultation_status"][1]({
        "intent_id": intent_id,
        "work_id": "consult",
        "revision_hash": revision_hash,
        "policy_snapshot": policy_snapshot,
    })
    assert pending_call["ok"] is True
    assert pending_call["status"] == "pending"
    seq_before_read = store.materialize().cursor
    assert tools["outcomes_consultation_status"][1]({
        "intent_id": intent_id,
        "work_id": "consult",
        "revision_hash": revision_hash,
        "policy_snapshot": policy_snapshot,
    }) == pending_call
    assert store.materialize().cursor == seq_before_read
    for response_id, respondent in (("resp-a", "reviewer-a"),
                                    ("resp-b", "reviewer-b")):
        record_consultation_response(
            store, intent_id, "consult", policy,
            response_id=response_id, respondent_ref=respondent,
            outcome="accept", observed_at_ms=10,
            revision_hash=revision_hash)

    proposed_call = tools["outcomes_consultation_status"][1]({
        "intent_id": intent_id, "work_id": "consult",
        "revision_hash": revision_hash,
    })
    assert proposed_call["ok"] is True
    assert proposed_call["status"] == "proposed"

    request = {
        "intent_id": intent_id, "work_id": "consult", "outcome": "accept",
        "gate_id": "mcp-consult-gate", "idempotency_key": "mcp-consult-gate",
    }
    gate = tools["outcomes_consultation_gate"][1](request)
    assert gate["ok"] is True
    assert gate["required"] is True
    gate_record = store.materialize().gates["mcp-consult-gate"].payload
    decision = store.record_decision(
        intent_id, "mcp-consult-gate", "approved",
        revision_hash=gate_record["revision_hash"],
        action_digest=gate_record["action_digest"], target="consult",
        policy_version="consultation-resolution.v1",
        idempotency_key="external-operator-decision")
    resolved = tools["outcomes_consultation_resolve"][1]({
        "intent_id": intent_id, "work_id": "consult", "outcome": "accept",
        "gate_id": "mcp-consult-gate",
        "decision_ref": decision["decision_ref"],
        "idempotency_key": "mcp-consult-resolve",
    })
    assert resolved["ok"] is True
    assert resolved["completed"] is True
    reopened_tools = _tools(OutcomeStore(root, state_dir=root / "state"))
    resolved_call = reopened_tools["outcomes_consultation_status"][1]({
        "intent_id": intent_id, "work_id": "consult",
        "revision_hash": revision_hash,
    })
    assert resolved_call["ok"] is True
    assert resolved_call["status"] == "resolved"
    assert "outcomes_decision_record" not in tools
    replay = OutcomeStore(root, state_dir=root / "state").materialize()
    assert replay.work["consult"].state == "completed"
    assert [item["work_id"] for item in
            OutcomeStore(root, state_dir=root / "state").ready_work(
                intent_id)["items"]] == ["continue"]


def test_outcomes_mcp_adds_work_only_to_canonical_journal(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    first = store.submit_intent("Build a local workflow",
                                intent_id="intent-mcp-add")
    store.add_work(first["intent_id"], "Prepare inputs", work_id="prepare")
    tools = _tools(store)
    request = {
        "intent_id": first["intent_id"], "title": "Run validation",
        "work_id": "validate", "kind": "check",
        "depends_on": ["prepare"],
        "context_refs": ["test:local"],
        "idempotency_key": "mcp-add-validation",
    }

    added = tools["outcomes_work_add"][1](request)
    duplicate = tools["outcomes_work_add"][1](request)

    assert added["ok"] is True
    assert added["schema"] == "ozagia.outcomes.work_result.v1"
    assert added["work_id"] == "validate"
    assert added["depends_on"] == ["prepare"]
    assert duplicate["duplicate"] is True
    assert "outcomes_decision_record" not in tools
    replay = OutcomeStore(root, state_dir=root / "state").materialize()
    assert replay.work["validate"].state == "queued"
    assert replay.work["validate"].depends_on == ["prepare"]
    assert replay.cursor == store.materialize().cursor

    rejected = tools["outcomes_work_add"][1]({
        **request, "work_id": "invalid", "title": "Cross-intent edge",
        "depends_on": ["foreign-work"],
        "idempotency_key": "mcp-add-invalid",
    })
    assert rejected["ok"] is False
    assert rejected["code"] == "outcomes.invalid_request"
    assert "invalid" not in OutcomeStore(
        root, state_dir=root / "state").materialize().work


def test_outcomes_mcp_sets_typed_workflow_with_replay_and_stale_refusal(
        tmp_path: Path) -> None:
    from ozagia.core.outcomes.workflow_contracts import (
        EDGE_SCHEMA, NODE_SCHEMA)

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    created = store.submit_intent("Persist a typed workflow",
                                  intent_id="intent-mcp-graph")
    store.add_work(created["intent_id"], "Prepare", work_id="prepare")
    store.add_work(created["intent_id"], "Validate", work_id="validate",
                   depends_on=["prepare"])
    revision = store.materialize().intent(created["intent_id"]).revision_hash
    tools = _tools(store)
    request = {
        "intent_id": created["intent_id"], "revision_hash": revision,
        "nodes": {
            "prepare": {"schema": NODE_SCHEMA, "node_type": "task"},
            "validate": {"schema": NODE_SCHEMA,
                         "node_type": "verification",
                         "verification_profile_ref": "profile:basic"},
        },
        "edges": [{"schema": EDGE_SCHEMA, "parent_id": "prepare",
                   "child_id": "validate", "edge_type": "depends_on"}],
        "idempotency_key": "mcp-graph-set",
    }
    saved = tools["outcomes_workflow_set"][1](request)
    duplicate = tools["outcomes_workflow_set"][1](request)
    assert saved["ok"] is True
    assert saved["schema"] == "ozagia.outcomes.workflow_graph.v1"
    assert set(saved["nodes"]) == {"prepare", "validate"}
    assert duplicate["duplicate"] is True
    reopened = OutcomeStore(root, state_dir=root / "state").materialize()
    assert reopened.workflow_revision_hash[created["intent_id"]] == revision
    assert reopened.work["validate"].workflow_node["node_type"] == "verification"
    assert "outcomes_decision_record" not in tools

    invalid_graph = tools["outcomes_workflow_set"][1]({
        **request, "idempotency_key": "mcp-graph-invalid",
        "edges": [{"schema": EDGE_SCHEMA, "parent_id": "missing",
                   "child_id": "validate", "edge_type": "depends_on"}],
    })
    assert invalid_graph["ok"] is False
    assert invalid_graph["code"] == "outcomes.invalid_request"
    assert reopened.cursor == OutcomeStore(
        root, state_dir=root / "state").materialize().cursor

    store.revise_intent(created["intent_id"], "A revised graph intent",
                        idempotency_key="revise-after-graph")
    stale = tools["outcomes_workflow_set"][1]({
        **request, "idempotency_key": "mcp-graph-stale"})
    assert stale["ok"] is False
    assert stale["code"] == "outcomes.stale"


def test_outcomes_mcp_return_to_work_is_read_only_and_cursored(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent(
        "Resume after a review wait", intent_id="intent-mcp-return")
    work = store.add_work(intent["intent_id"], "Wait for review",
                          work_id="review")
    store.transition_work(intent["intent_id"], work["work_id"], "running")
    store.transition_work(intent["intent_id"], work["work_id"], "waiting",
                          reason="reviewer unavailable")
    tools = _tools(store)
    before = _tree(root)
    cursor_before = store.materialize().cursor

    first = tools["outcomes_return_to_work"][1]({
        "intent_id": intent["intent_id"], "after_seq": 0, "limit": 2})
    remainder = tools["outcomes_return_to_work"][1]({
        "intent_id": intent["intent_id"],
        "after_seq": first["next_cursor"], "limit": 10})

    assert first["schema"] == "ozagia.outcomes.return_to_work.v1"
    assert first["next_cursor"] > first["cursor"]
    assert first["more"] is True
    assert remainder["cursor"] == first["next_cursor"]
    assert remainder["blocked_steps"][0]["state"] == "waiting"
    assert "outcomes_decision_record" not in tools
    assert store.materialize().cursor == cursor_before
    assert _tree(root) == before


def test_outcomes_mcp_forecasts_are_replay_valid_bounded_and_read_only(
        tmp_path: Path) -> None:
    from ozagia.core.outcomes.forecast import project_forecasts, record_forecast

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent("Inspect saved forecasts",
                                 intent_id="intent-mcp-forecasts")
    revision = store.materialize().intent(intent["intent_id"]).revision_hash
    for forecast_id, run_id, elapsed in (
            ("forecast-a", "run-a", 10),
            ("forecast-b", "run-b", 20),
            ("forecast-c", "run-c", 30)):
        record_forecast(
            store, intent["intent_id"], forecast_id=forecast_id,
            revision_hash=revision,
            observations=[{"run_id": run_id, "status": "verified",
                           "elapsed_ms": elapsed}],
            deadline_ms=100, minimum_sample_size=1)
    tools = _tools(store)
    before = _tree(root)
    cursor_before = store.materialize().cursor

    first = tools["outcomes_forecasts"][1]({
        "intent_id": intent["intent_id"], "after_seq": 0, "limit": 2})
    second = tools["outcomes_forecasts"][1]({
        "intent_id": intent["intent_id"],
        "after_seq": first["next_cursor"], "limit": 2})
    expected = project_forecasts(store, intent["intent_id"])

    assert first["schema"] == "ozagia.outcomes.forecast_projection.v1"
    assert first["count"] == 3
    assert first["replay_validated"] is True
    assert first["more"] is True
    assert [row["forecast_id"] for row in first["forecasts"]] == [
        "forecast-a", "forecast-b"]
    assert second["more"] is False
    assert second["forecasts"] == expected[2:]
    assert first["forecasts"] == expected[:2]
    assert store.materialize().cursor == cursor_before
    assert _tree(root) == before


def test_outcomes_mcp_attempt_lifecycle_requires_current_evidence_for_success(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    created = store.submit_intent(
        "Run and verify local work", intent_id="intent-mcp-attempt")
    store.add_work(created["intent_id"], "Prepare", work_id="prepare")
    store.add_work(created["intent_id"], "Validate", work_id="validate",
                   depends_on=["prepare"])
    tools = _tools(store)
    blocked_cursor = store.materialize().cursor
    blocked = tools["outcomes_attempt_start"][1]({
        "intent_id": created["intent_id"], "work_id": "validate",
        "idempotency_key": "blocked-start",
    })
    assert blocked["ok"] is False
    assert blocked["code"] == "outcomes.invalid_state"
    assert store.materialize().cursor == blocked_cursor

    started = tools["outcomes_attempt_start"][1]({
        "intent_id": created["intent_id"], "work_id": "prepare",
        "attempt_id": "attempt-prepare", "lease_generation": 2,
        "revision_hash": created["revision_hash"],
        "idempotency_key": "start-prepare",
    })
    assert started["ok"] is True
    assert started["revision_hash"] == created["revision_hash"]
    evidence = store.record_evidence(
        created["intent_id"], evidence_id="prepare-evidence",
        source="operator-review", method="acceptance-check",
        freshness="current", revision_hash=created["revision_hash"],
        require_current_revision=True, refs=["artifact:prepare-report"],
        idempotency_key="evidence-prepare")
    finish_request = {
        "intent_id": created["intent_id"],
        "attempt_id": "attempt-prepare", "outcome": "succeeded",
        "detail": "Validation checks completed",
        "evidence_refs": [evidence["evidence_ref"]],
        "lease_generation": 2, "idempotency_key": "finish-prepare",
    }
    finished = tools["outcomes_attempt_finish"][1](finish_request)
    duplicate = tools["outcomes_attempt_finish"][1](finish_request)
    assert finished["ok"] is True
    assert finished["state"] == "terminal"
    assert finished["outcome"] == "succeeded"
    assert finished["record"]["payload"]["evidence_refs"] == [
        evidence["evidence_ref"]]
    assert duplicate["ok"] is True
    assert duplicate["duplicate"] is True
    replay = OutcomeStore(root, state_dir=root / "state").materialize()
    assert replay.attempts["attempt-prepare"].evidence_refs == [
        evidence["evidence_ref"]]
    assert replay.work["prepare"].state == "completed"
    assert "outcomes_decision_record" not in tools


def test_mcp_runs_fixed_effect_validation_and_records_canonical_evidence(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "module.py"
    target.write_text("def value():\n    return 1\n", encoding="utf-8")
    _git_init(root)
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent(
        "Make and verify a bounded Python change",
        criteria=["the Python file passes Ozagia validation"],
        intent_id="intent-mcp-validation")
    work = store.add_work(intent["intent_id"], "Update module",
                          work_id="update-module")
    attempt = store.start_attempt(
        intent["intent_id"], work["work_id"], attempt_id="attempt-module")
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent["intent_id"], attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=before,
        new_text="def value():\n    return 2\n", effect_key="effect-module"))
    tools = _tools(store)
    request = {
        "intent_id": intent["intent_id"],
        "effect_key": effect.effect_key,
        "idempotency_key": "mcp-validate-module",
    }

    validated = tools["outcomes_validate_python_effect"][1](request)
    duplicate = tools["outcomes_validate_python_effect"][1](request)
    manual = ManualOutcomesAdapter(store).validate_python_effect(
        intent["intent_id"], effect.effect_key,
        idempotency_key="manual-validate-module")
    manual_duplicate = ManualOutcomesAdapter(store).validate_python_effect(
        intent["intent_id"], effect.effect_key,
        idempotency_key="manual-validate-module")
    assert validated["ok"] is True
    assert validated["passed"] is True, validated
    assert validated["freshness"] == "current"
    assert validated["evidence_ref"]
    assert manual["schema"] == validated["schema"]
    assert manual["passed"] == validated["passed"]
    assert manual["freshness"] == validated["freshness"]
    assert manual["evidence_ref"]
    assert manual_duplicate["duplicate"] is True
    assert manual_duplicate["evidence_ref"] == manual["evidence_ref"]
    assert duplicate["ok"] is True
    assert duplicate["duplicate"] is True

    finished = tools["outcomes_attempt_finish"][1]({
        "intent_id": intent["intent_id"],
        "attempt_id": attempt["attempt_id"],
        "outcome": "succeeded",
        "detail": "Ozagia's fixed validation passed",
        "evidence_refs": [validated["evidence_ref"]],
        "idempotency_key": "mcp-finish-module",
    })
    assert finished["ok"] is True
    assert finished["outcome"] == "succeeded"


def test_mcp_python_effect_validation_records_stale_artifact_as_failed(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "module.py"
    target.write_text("def value():\n    return 1\n", encoding="utf-8")
    _git_init(root)
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent(
        "Validate a bounded Python change", intent_id="intent-mcp-stale")
    work = store.add_work(intent["intent_id"], "Update module",
                          work_id="update-module")
    attempt = store.start_attempt(
        intent["intent_id"], work["work_id"], attempt_id="attempt-module")
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent["intent_id"], attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=before,
        new_text="def value():\n    return 2\n", effect_key="effect-module"))
    target.write_text("def value():\n    return 3\n", encoding="utf-8")
    tools = _tools(store)
    validated = tools["outcomes_validate_python_effect"][1]({
        "intent_id": intent["intent_id"],
        "effect_key": effect.effect_key,
        "idempotency_key": "mcp-validate-stale",
    })
    assert validated["ok"] is True
    assert validated["passed"] is False
    assert validated["freshness"] == "stale"
    refused = tools["outcomes_attempt_finish"][1]({
        "intent_id": intent["intent_id"],
        "attempt_id": attempt["attempt_id"],
        "outcome": "succeeded",
        "detail": "Must not succeed on a stale artifact",
        "evidence_refs": [validated["evidence_ref"]],
        "idempotency_key": "mcp-finish-stale-module",
    })
    assert refused["ok"] is False


def test_mcp_python_validation_rechecks_digest_after_fixed_checks(
        tmp_path: Path, monkeypatch) -> None:
    from ozagia.core.outcomes import validation as validation_module

    root = tmp_path / "repo"
    root.mkdir()
    target = root / "module.py"
    target.write_text("def value():\n    return 1\n", encoding="utf-8")
    _git_init(root)
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent(
        "Validate an edit against concurrent changes",
        intent_id="intent-mcp-race")
    work = store.add_work(intent["intent_id"], "Update module",
                          work_id="update-module")
    attempt = store.start_attempt(
        intent["intent_id"], work["work_id"], attempt_id="attempt-module")
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent["intent_id"], attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=before,
        new_text="def value():\n    return 2\n", effect_key="effect-module"))

    parse = validation_module._python_ast_check

    def edit_after_parse(check_root, check_target, *, timeout_s):
        result = parse(check_root, check_target, timeout_s=timeout_s)
        target.write_text("def value():\n    return 3\n", encoding="utf-8")
        return result

    monkeypatch.setattr(validation_module, "_python_ast_check", edit_after_parse)
    tools = _tools(store)
    validated = tools["outcomes_validate_python_effect"][1]({
        "intent_id": intent["intent_id"],
        "effect_key": effect.effect_key,
        "idempotency_key": "mcp-validate-race",
    })
    assert validated["ok"] is True
    assert validated["passed"] is False
    assert validated["freshness"] == "stale"
    assert any(check["name"] == "target_unchanged_after_validation"
               and check["state"] == "failed"
               for check in validated["checks"])


def test_outcomes_mcp_refuses_missing_foreign_and_stale_success_evidence(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    first = store.submit_intent("Original evidence scope",
                                intent_id="intent-evidence-owner")
    foreign = store.submit_intent("Different evidence scope",
                                  intent_id="intent-evidence-foreign")
    foreign_evidence = store.record_evidence(
        foreign["intent_id"], source="reviewer", method="manual",
        freshness="current", revision_hash=foreign["revision_hash"],
        require_current_revision=True, refs=["artifact:foreign"],
        idempotency_key="foreign-evidence")
    stale_evidence = store.record_evidence(
        first["intent_id"], source="reviewer", method="manual",
        freshness="current", revision_hash=first["revision_hash"],
        require_current_revision=True, refs=["artifact:old"],
        idempotency_key="old-evidence")
    store.revise_intent(first["intent_id"], "Revised evidence scope",
                        idempotency_key="revise-evidence-owner")
    store.add_work(first["intent_id"], "Run after revision", work_id="run")
    store.start_attempt(first["intent_id"], "run", attempt_id="attempt-run",
                        idempotency_key="start-run")
    tools = _tools(store)

    for label, evidence_ref, expected_code in (
            ("missing", "evidence:forged", "outcomes.not_found"),
            ("foreign", foreign_evidence["evidence_ref"],
             "outcomes.not_found"),
            ("stale", stale_evidence["evidence_ref"], "outcomes.stale"),
    ):
        before = store.materialize().cursor
        result = tools["outcomes_attempt_finish"][1]({
            "intent_id": first["intent_id"], "attempt_id": "attempt-run",
            "outcome": "succeeded", "detail": f"Try {label} evidence",
            "evidence_refs": [evidence_ref],
            "idempotency_key": f"finish-{label}",
        })
        assert result["ok"] is False
        assert result["code"] == expected_code
        assert store.materialize().cursor == before


def test_outcomes_mcp_revision_race_is_rechecked_inside_finish_transaction(
        tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent(
        "Close the revision check race", intent_id="intent-mcp-race")
    store.add_work(intent["intent_id"], "Run check", work_id="check")
    evidence = store.record_evidence(
        intent["intent_id"], source="operator", method="review",
        freshness="current", revision_hash=intent["revision_hash"],
        require_current_revision=True, refs=["artifact:check"],
        idempotency_key="record-race-evidence")
    tools = _tools(store)
    started = tools["outcomes_attempt_start"][1]({
        "intent_id": intent["intent_id"], "work_id": "check",
        "attempt_id": "attempt-race", "idempotency_key": "start-race",
    })
    assert started["ok"] is True

    original_finish = store.finish_attempt

    def revise_before_finish(intent_id, attempt_id, outcome, **kwargs):
        store.revise_intent(
            intent_id, "Revision changed before finish admission",
            idempotency_key="race-revision")
        return original_finish(intent_id, attempt_id, outcome, **kwargs)

    monkeypatch.setattr(store, "finish_attempt", revise_before_finish)
    before = store.materialize().cursor
    result = tools["outcomes_attempt_finish"][1]({
        "intent_id": intent["intent_id"], "attempt_id": "attempt-race",
        "outcome": "succeeded", "detail": "Check passed",
        "evidence_refs": [evidence["evidence_ref"]],
        "idempotency_key": "finish-race",
    })

    assert result["ok"] is False
    assert result["code"] == "outcomes.stale"
    state = store.materialize()
    assert state.cursor > before  # the injected revision was recorded
    assert not any(record.event == "attempt.finished"
                   and record.payload.get("attempt_id") == "attempt-race"
                   for record in state.records)
def test_outcomes_mcp_branch_mutations_enforce_decision_and_idempotency(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    tools = _tools(store)
    rejected = tools["outcomes_branch_select"][1]({
        "intent_id": "missing", "branch_id": "branch", "outcome": "yes",
        "decision_ref": "unapproved", "idempotency_key": "selection-1"})
    assert rejected["ok"] is False
    assert rejected["code"] == "outcomes.not_found"
    assert "outcomes_decision_record" not in tools


def test_outcomes_mcp_refuses_caller_asserted_evidence(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    intent = store.submit_intent(
        "Record evidence through MCP", intent_id="evidence-intent")
    store.revise_intent(intent["intent_id"], "Updated evidence requirement")
    tools = _tools(store)
    start = tools["outcomes_work_add"][1]({
        "intent_id": intent["intent_id"], "title": "Verify", "work_id": "verify",
        "idempotency_key": "evidence-work",
    })
    assert start["ok"]
    attempt = tools["outcomes_attempt_start"][1]({
        "intent_id": intent["intent_id"], "work_id": "verify",
        "attempt_id": "evidence-attempt", "worker_ref": "test",
        "idempotency_key": "evidence-attempt-start",
    })
    assert attempt["ok"]

    cursor = store.materialize().cursor
    recorded = tools["outcomes_evidence_record"][1]({
        "intent_id": intent["intent_id"], "revision_hash": "current-revision",
        "source": "test-run", "method": "fixed regression",
        "freshness": "current", "refs": ["artifact://test-run"],
        "idempotency_key": "current-evidence",
    })
    assert recorded["ok"] is False
    assert recorded["code"] == "outcomes.invalid_request"
    assert "cannot record caller-asserted evidence" in recorded["error"]
    assert store.materialize().cursor == cursor

    refused_finish = tools["outcomes_attempt_finish"][1]({
        "intent_id": intent["intent_id"], "attempt_id": "evidence-attempt",
        "outcome": "succeeded", "detail": "checked",
        "evidence_refs": ["caller-asserted-evidence"],
        "idempotency_key": "evidence-attempt-finish",
    })
    assert refused_finish["ok"] is False
    assert refused_finish["code"] == "outcomes.not_found"
    assert store.materialize().cursor == cursor
    assert store.materialize().attempts["evidence-attempt"].outcome is None
