from __future__ import annotations

import json

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA, NODE_SCHEMA
from ozagia.integrations.mcp.outcomes import outcomes_tools
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter
from ozagia import outcomes_cli


def test_invalid_workflow_graph_has_same_error_code_on_supported_surfaces(
        tmp_path, capsys):
    """All local workflow entry points map the same store refusal consistently."""
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent("Keep workflow surfaces consistent",
                                 intent_id="parity-intent")["intent_id"]
    store.add_work(intent, "Prepare", work_id="prepare")
    invalid_nodes = {}  # The persisted graph must cover every current work item.
    invalid_edges = []

    with pytest.raises(OutcomeValidationError) as direct:
        store.set_workflow_graph(intent, invalid_nodes, invalid_edges,
                                 idempotency_key="parity-store")
    with pytest.raises(OutcomeValidationError) as manual:
        ManualOutcomesAdapter(store).set_workflow(
            intent, invalid_nodes, invalid_edges,
            idempotency_key="parity-manual")

    nodes_file = tmp_path / "nodes.json"
    edges_file = tmp_path / "edges.json"
    nodes_file.write_text(json.dumps(invalid_nodes), encoding="utf-8")
    edges_file.write_text(json.dumps(invalid_edges), encoding="utf-8")
    cli_exit = outcomes_cli.main([
        "workflow-set", "--intent", intent,
        "--nodes-file", str(nodes_file), "--edges-file", str(edges_file),
        "--idempotency-key", "parity-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err

    mcp_tools = {spec["name"]: handler
                 for spec, handler in outcomes_tools(store)}
    mcp = mcp_tools["outcomes_workflow_set"]({
        "intent_id": intent, "nodes": invalid_nodes, "edges": invalid_edges,
        "idempotency_key": "parity-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.invalid_request"
    assert cli_exit == 2
    assert "outcomes.invalid_request" in cli_error
    assert mcp["ok"] is False
    assert mcp["code"] == direct.value.code
    assert store.materialize().workflow_revision_hash.get(intent) is None


def test_stale_work_add_precondition_has_same_error_across_surfaces(
        tmp_path, capsys):
    root = tmp_path / "stale-work"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent("Reject stale queued work",
                                 intent_id="stale-work-intent")
    stale_revision = intent["revision_hash"]
    store.revise_intent(intent["intent_id"], "Updated workflow intent")
    current_cursor = store.materialize().cursor

    with pytest.raises(OutcomeStaleError) as direct:
        store.add_work(intent["intent_id"], "Stale item", work_id="direct-stale",
                       revision_hash=stale_revision,
                       idempotency_key="stale-direct")
    with pytest.raises(OutcomeStaleError) as manual:
        ManualOutcomesAdapter(store).add_work(
            intent["intent_id"], "Stale item", work_id="manual-stale",
            revision_hash=stale_revision, idempotency_key="stale-manual")

    cli_exit = outcomes_cli.main([
        "work-add", "--intent", intent["intent_id"], "--title", "Stale item",
        "--work-id", "cli-stale", "--revision-hash", stale_revision,
        "--idempotency-key", "stale-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_work_add"]({
        "intent_id": intent["intent_id"], "title": "Stale item",
        "work_id": "mcp-stale", "revision_hash": stale_revision,
        "idempotency_key": "stale-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.stale"
    assert cli_exit == 2
    assert "outcomes.stale" in cli_error
    assert mcp["ok"] is False
    assert mcp["code"] == "outcomes.stale"
    assert store.materialize().cursor == current_cursor
    assert not {"direct-stale", "manual-stale", "cli-stale", "mcp-stale"} & set(
        store.materialize().work)


def test_stale_workflow_set_precondition_has_same_error_across_surfaces(
        tmp_path, capsys):
    root = tmp_path / "stale-workflow"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    submitted = store.submit_intent("Reject stale workflow graphs",
                                    intent_id="stale-workflow-intent")
    intent_id = submitted["intent_id"]
    stale_revision = submitted["revision_hash"]
    store.add_work(intent_id, "Prepare", work_id="prepare")
    store.revise_intent(intent_id, "Updated graph requirements")
    cursor = store.materialize().cursor
    nodes, edges = {}, []

    with pytest.raises(OutcomeStaleError) as direct:
        store.set_workflow_graph(intent_id, nodes, edges,
                                 revision_hash=stale_revision,
                                 idempotency_key="workflow-direct")
    with pytest.raises(OutcomeStaleError) as manual:
        ManualOutcomesAdapter(store).set_workflow(
            intent_id, nodes, edges, revision_hash=stale_revision,
            idempotency_key="workflow-manual")

    nodes_file = tmp_path / "workflow-nodes.json"
    edges_file = tmp_path / "workflow-edges.json"
    nodes_file.write_text(json.dumps(nodes), encoding="utf-8")
    edges_file.write_text(json.dumps(edges), encoding="utf-8")
    cli_exit = outcomes_cli.main([
        "workflow-set", "--intent", intent_id,
        "--nodes-file", str(nodes_file), "--edges-file", str(edges_file),
        "--revision-hash", stale_revision,
        "--idempotency-key", "workflow-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_workflow_set"]({
        "intent_id": intent_id, "nodes": nodes, "edges": edges,
        "revision_hash": stale_revision,
        "idempotency_key": "workflow-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.stale"
    assert cli_exit == 2
    assert "outcomes.stale" in cli_error
    assert mcp["ok"] is False
    assert mcp["code"] == "outcomes.stale"
    assert store.materialize().cursor == cursor


def test_stale_work_interruption_precondition_has_same_error_across_surfaces(
        tmp_path, capsys):
    root = tmp_path / "stale-interrupt"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    submitted = store.submit_intent(
        "Reject stale work interruption", intent_id="stale-interrupt-intent")
    intent_id = submitted["intent_id"]
    stale_revision = submitted["revision_hash"]
    store.revise_intent(intent_id, "Updated interruption criteria")
    store.add_work(intent_id, "Prepare", work_id="prepare")
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeStaleError) as direct:
        store.interrupt_work(
            intent_id, "prepare", "operator_stop", reason="stale stop",
            expected_revision_hash=stale_revision,
            idempotency_key="interrupt-direct")
    with pytest.raises(OutcomeStaleError) as manual:
        ManualOutcomesAdapter(store).interrupt_work(
            intent_id, "prepare", "operator_stop", reason="stale stop",
            expected_revision_hash=stale_revision,
            idempotency_key="interrupt-manual")

    cli_exit = outcomes_cli.main([
        "work-interrupt", "--intent", intent_id, "--work-id", "prepare",
        "--cause", "operator_stop", "--reason", "stale stop",
        "--expected-revision-hash", stale_revision,
        "--idempotency-key", "interrupt-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_work_interrupt"]({
        "intent_id": intent_id, "work_id": "prepare",
        "cause": "operator_stop", "reason": "stale stop",
        "expected_revision_hash": stale_revision,
        "idempotency_key": "interrupt-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.stale"
    assert cli_exit == 2
    assert "outcomes.stale" in cli_error
    assert mcp["ok"] is False
    assert mcp["code"] == "outcomes.stale"
    assert store.materialize().cursor == cursor
    assert store.materialize().work["prepare"].state == "queued"


def test_retry_failed_work_is_exposed_on_all_local_surfaces(
        tmp_path, capsys):
    root = tmp_path / "retry-work"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent(
        "Retry failed work through every local surface",
        intent_id="retry-work-intent")["intent_id"]
    work_ids = ["direct-retry", "manual-retry", "cli-retry", "mcp-retry"]
    attempts = {}
    for work_id in work_ids:
        store.add_work(intent, "Retryable item", work_id=work_id)
        attempt = store.start_attempt(
            intent, work_id, attempt_id=f"attempt-{work_id}",
            worker_ref="test-worker")
        attempts[work_id] = attempt["attempt_id"]
        store.finish_attempt(
            intent, attempt["attempt_id"], "failed", detail="test failure")

    direct = store.retry_work(
        intent, "direct-retry", reason="retry after repair",
        idempotency_key="retry-direct")
    manual = ManualOutcomesAdapter(store).retry_work(
        intent, "manual-retry", reason="retry after repair",
        idempotency_key="retry-manual")
    cli_exit = outcomes_cli.main([
        "work-retry", "--intent", intent, "--work-id", "cli-retry",
        "--reason", "retry after repair", "--idempotency-key", "retry-cli",
        "--root", str(root), "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_out = capsys.readouterr().out
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_work_retry"]({
        "intent_id": intent, "work_id": "mcp-retry",
        "reason": "retry after repair", "idempotency_key": "retry-mcp",
    })

    assert direct["state"] == manual["state"] == "queued"
    assert cli_exit == 0
    assert json.loads(cli_out)["state"] == "queued"
    assert mcp["ok"] is True and mcp["state"] == "queued"
    state = store.materialize()
    for work_id in work_ids:
        assert state.work[work_id].state == "queued"
        assert attempts[work_id] in state.attempts
        assert state.attempts[attempts[work_id]].outcome == "failed"


def test_retry_superseded_work_refuses_consistently_on_all_local_surfaces(
        tmp_path, capsys):
    root = tmp_path / "stale-retry"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent_id = store.submit_intent(
        "Do not retry work from a superseded revision",
        intent_id="stale-retry-intent")["intent_id"]
    store.add_work(intent_id, "Retry candidate", work_id="retry-me")
    attempt = store.start_attempt(intent_id, "retry-me")
    store.finish_attempt(
        intent_id, attempt["attempt_id"], "failed", detail="test failure")
    store.revise_intent(intent_id, "Updated retry requirements")
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeStaleError) as direct:
        store.retry_work(intent_id, "retry-me", idempotency_key="retry-stale-direct")
    with pytest.raises(OutcomeStaleError) as manual:
        ManualOutcomesAdapter(store).retry_work(
            intent_id, "retry-me", idempotency_key="retry-stale-manual")

    cli_exit = outcomes_cli.main([
        "work-retry", "--intent", intent_id, "--work-id", "retry-me",
        "--idempotency-key", "retry-stale-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_work_retry"]({
        "intent_id": intent_id, "work_id": "retry-me",
        "idempotency_key": "retry-stale-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.stale"
    assert cli_exit == 2 and "outcomes.stale" in cli_error
    assert mcp["ok"] is False and mcp["code"] == "outcomes.stale"
    state = store.materialize()
    assert state.cursor == cursor
    assert state.work["retry-me"].state == "failed"


def test_successful_finish_of_superseded_attempt_refuses_on_all_surfaces(
        tmp_path, capsys):
    root = tmp_path / "stale-finish"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent_id = store.submit_intent(
        "Do not accept success from a superseded attempt",
        intent_id="stale-finish-intent")["intent_id"]
    surfaces = ("direct", "manual", "cli", "mcp")
    attempt_ids = {}
    for surface in surfaces:
        work_id = f"work-{surface}"
        store.add_work(intent_id, f"Run for {surface}", work_id=work_id)
        started = store.start_attempt(
            intent_id, work_id, attempt_id=f"attempt-{surface}")
        attempt_ids[surface] = started["attempt_id"]
    store.revise_intent(intent_id, "Updated outcome requirements")
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeStaleError) as direct:
        store.finish_attempt(
            intent_id, attempt_ids["direct"], "succeeded",
            require_current_evidence=True,
            idempotency_key="finish-stale-direct")
    with pytest.raises(OutcomeStaleError) as manual:
        ManualOutcomesAdapter(store).finish_attempt(
            intent_id, attempt_ids["manual"], "succeeded",
            idempotency_key="finish-stale-manual")

    cli_exit = outcomes_cli.main([
        "attempt", "finish", "--intent", intent_id,
        "--attempt-id", attempt_ids["cli"], "--outcome", "succeeded",
        "--detail", "Attempt stale success",
        "--idempotency-key", "finish-stale-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_attempt_finish"]({
        "intent_id": intent_id, "attempt_id": attempt_ids["mcp"],
        "outcome": "succeeded", "detail": "Attempt stale success",
        "idempotency_key": "finish-stale-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.stale"
    assert cli_exit == 2 and "outcomes.stale" in cli_error
    assert mcp["ok"] is False and mcp["code"] == "outcomes.stale"
    state = store.materialize()
    assert state.cursor == cursor
    assert all(state.attempts[attempt_id].state == "running"
               for attempt_id in attempt_ids.values())


def test_stale_attempt_start_revision_precondition_is_atomic_across_surfaces(
        tmp_path, capsys):
    root = tmp_path / "stale-attempt-start"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    submitted = store.submit_intent(
        "Start work only under the revision the caller observed",
        intent_id="stale-start-intent")
    intent_id = submitted["intent_id"]
    stale_revision = submitted["revision_hash"]
    current = store.revise_intent(intent_id, "Updated start requirements")
    store.add_work(intent_id, "Current revision work", work_id="current-work")
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeStaleError) as direct:
        store.start_attempt(
            intent_id, "current-work", revision_hash=stale_revision,
            idempotency_key="stale-start-direct")
    with pytest.raises(OutcomeStaleError) as manual:
        ManualOutcomesAdapter(store).start_attempt(
            intent_id, "current-work", revision_hash=stale_revision,
            idempotency_key="stale-start-manual")

    cli_exit = outcomes_cli.main([
        "attempt", "start", "--intent", intent_id,
        "--work-id", "current-work", "--revision-hash", stale_revision,
        "--idempotency-key", "stale-start-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_attempt_start"]({
        "intent_id": intent_id, "work_id": "current-work",
        "revision_hash": stale_revision,
        "idempotency_key": "stale-start-mcp",
    })

    assert current["revision_hash"] != stale_revision
    assert direct.value.code == manual.value.code == "outcomes.stale"
    assert cli_exit == 2 and "outcomes.stale" in cli_error
    assert mcp["ok"] is False and mcp["code"] == "outcomes.stale"
    state = store.materialize()
    assert state.cursor == cursor
    assert state.work["current-work"].state == "queued"
    assert state.attempts == {}


def test_dependency_blocked_attempt_start_refuses_equally_across_surfaces(
        tmp_path, capsys):
    """A blocked item cannot be started through any local write adapter."""
    root = tmp_path / "blocked-attempt-start"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent_id = store.submit_intent(
        "Keep dependent work behind its prerequisite",
        intent_id="blocked-start-intent")["intent_id"]
    store.add_work(intent_id, "Prepare", work_id="prepare")
    store.add_work(intent_id, "Deliver", work_id="deliver",
                   depends_on=["prepare"])
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeTransitionError) as direct:
        store.start_attempt(intent_id, "deliver", attempt_id="direct-blocked",
                            idempotency_key="blocked-start-direct")
    with pytest.raises(OutcomeTransitionError) as manual:
        ManualOutcomesAdapter(store).start_attempt(
            intent_id, "deliver", attempt_id="manual-blocked",
            idempotency_key="blocked-start-manual")

    cli_exit = outcomes_cli.main([
        "attempt", "start", "--intent", intent_id,
        "--work-id", "deliver", "--attempt-id", "cli-blocked",
        "--idempotency-key", "blocked-start-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_attempt_start"]({
        "intent_id": intent_id, "work_id": "deliver",
        "attempt_id": "mcp-blocked", "idempotency_key": "blocked-start-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.invalid_state"
    assert cli_exit == 2 and "outcomes.invalid_state" in cli_error
    assert mcp["ok"] is False and mcp["code"] == direct.value.code
    state = store.materialize()
    assert state.cursor == cursor
    assert state.work["deliver"].state == "queued"
    assert state.attempts == {}


def test_rejected_branch_decision_cannot_select_on_any_local_surface(
        tmp_path, capsys):
    """An existing rejected decision must not route work via any adapter."""
    root = tmp_path / "branch-denial"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent(
        "Do not select a rejected workflow route",
        intent_id="branch-denial-intent")["intent_id"]
    store.add_work(intent, "Choose route", work_id="branch")
    store.add_work(intent, "Verify", work_id="verify")
    store.add_work(intent, "Revise", work_id="revise")
    store.set_workflow_graph(intent, {
        "branch": {
            "schema": NODE_SCHEMA, "node_type": "branch",
            "branch_group": "review-route",
            "branch_outcomes": ["verify", "revise"],
            "children_by_outcome": {
                "verify": ["verify"], "revise": ["revise"],
            },
        },
        "verify": {"schema": NODE_SCHEMA, "node_type": "task"},
        "revise": {"schema": NODE_SCHEMA, "node_type": "task"},
    }, [
        {"schema": EDGE_SCHEMA, "parent_id": "branch", "child_id": child,
         "edge_type": "branch_outcome", "branch_outcome": child}
        for child in ("verify", "revise")
    ], idempotency_key="branch-denial-graph")

    manual_adapter = ManualOutcomesAdapter(store)
    gate = manual_adapter.branch_gate(
        intent, "branch", "verify", "gate-denied",
        idempotency_key="branch-denial-gate")
    rejected = store.record_decision(
        intent, gate["gate_id"], "rejected",
        idempotency_key="branch-denial-decision")
    before = store.materialize()
    before_cursor = before.cursor

    with pytest.raises(OutcomeTransitionError) as direct:
        store.select_workflow_branch(
            intent, "branch", "verify",
            decision_ref=rejected["decision_ref"],
            idempotency_key="branch-denial-store")
    with pytest.raises(OutcomeTransitionError) as manual:
        manual_adapter.select_branch(
            intent, "branch", "verify",
            decision_ref=rejected["decision_ref"],
            idempotency_key="branch-denial-manual")

    cli_exit = outcomes_cli.main([
        "workflow-branch-select", "--intent", intent,
        "--branch", "branch", "--outcome", "verify",
        "--decision-ref", rejected["decision_ref"],
        "--idempotency-key", "branch-denial-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_branch_select"]({
        "intent_id": intent, "branch_id": "branch", "outcome": "verify",
        "decision_ref": rejected["decision_ref"],
        "idempotency_key": "branch-denial-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.invalid_state"
    assert "approved decision" in str(direct.value).lower()
    assert cli_exit == 2 and "outcomes.invalid_state" in cli_error
    assert mcp["ok"] is False and mcp["code"] == direct.value.code

    after = store.materialize()
    assert after.cursor == before_cursor
    assert not after.branch_selections
    assert after.work["branch"].state == before.work["branch"].state == "queued"
    assert after.work["verify"].state == before.work["verify"].state == "queued"
    assert after.work["revise"].state == before.work["revise"].state == "queued"


def test_mcp_read_errors_include_stable_codes_like_cli_and_manual(
        tmp_path, capsys):
    root = tmp_path / "read-error-parity"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent(
        "Keep read errors stable", intent_id="read-errors")
    cursor = store.materialize().cursor
    adapter = ManualOutcomesAdapter(store)
    with pytest.raises(OutcomeNotFoundError) as manual:
        adapter.show("missing-intent")

    cli_exit = outcomes_cli.main([
        "show", "missing-intent", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    missing = tools["outcomes_show"]({"intent_id": "missing-intent"})
    invalid_page = tools["outcomes_events"]({
        "intent_id": intent["intent_id"], "after": True,
    })
    invalid_list = tools["outcomes_list"]({"limit": True})

    assert manual.value.code == "outcomes.not_found"
    assert cli_exit == 2 and "outcomes.not_found" in cli_error
    assert missing["ok"] is False
    assert missing["code"] == "outcomes.not_found"
    assert invalid_page["code"] == "outcomes.invalid_request"
    assert invalid_list["code"] == "outcomes.invalid_request"
    assert store.materialize().cursor == cursor


def test_work_revocation_must_match_pinned_project_on_all_local_surfaces(
        tmp_path, capsys):
    """A different project's valid revoke receipt cannot stop this work."""
    root = tmp_path / "revocation-link-parity"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent_id = store.submit_intent(
        "Keep revocation scoped to its exact project link",
        intent_id="revocation-link-intent")["intent_id"]
    link_a = store.link_project(intent_id, "project-a", link_id="link-a")
    link_b = store.link_project(intent_id, "project-b", link_id="link-b")
    store.grant_project_scope(intent_id, link_a["link_id"], ["read", "write"])
    store.grant_project_scope(intent_id, link_b["link_id"], ["read", "write"])
    work = store.add_work(
        intent_id, "Update project A", work_id="work-a",
        project_ref="project-a", project_link_id=link_a["link_id"])
    revoked_b = store.revoke_project_scope(
        intent_id, link_b["link_id"], reason="unrelated project cleanup",
        idempotency_key="revoke-project-b")
    before = store.materialize()
    before_cursor = before.cursor

    with pytest.raises(OutcomeStaleError) as direct:
        store.interrupt_work(
            intent_id, work["work_id"], "revocation",
            reason="wrong project revocation", revocation_ref=revoked_b["record_id"],
            idempotency_key="wrong-revocation-direct")
    with pytest.raises(OutcomeStaleError) as manual:
        ManualOutcomesAdapter(store).interrupt_work(
            intent_id, work["work_id"], "revocation",
            reason="wrong project revocation", revocation_ref=revoked_b["record_id"],
            idempotency_key="wrong-revocation-manual")

    cli_exit = outcomes_cli.main([
        "work-interrupt", "--intent", intent_id, "--work-id", work["work_id"],
        "--cause", "revocation", "--reason", "wrong project revocation",
        "--revocation-ref", revoked_b["record_id"],
        "--idempotency-key", "wrong-revocation-cli", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ])
    cli_error = capsys.readouterr().err
    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_work_interrupt"]({
        "intent_id": intent_id, "work_id": work["work_id"],
        "cause": "revocation", "reason": "wrong project revocation",
        "revocation_ref": revoked_b["record_id"],
        "idempotency_key": "wrong-revocation-mcp",
    })

    assert direct.value.code == manual.value.code == "outcomes.stale"
    assert "does not match this work's project" in str(direct.value)
    assert cli_exit == 2 and "outcomes.stale" in cli_error
    assert mcp["ok"] is False and mcp["code"] == direct.value.code

    after = store.materialize()
    assert after.cursor == before_cursor
    assert after.work[work["work_id"]].state == "queued"
    assert not any(record.event == "work.interrupted"
                   and record.payload.get("work_id") == work["work_id"]
                   for record in after.records)
