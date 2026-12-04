"""Offline mixed-domain Stage 2 conformance across scopes, effects and views."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.view import view
from ozagia.edit import txn
from ozagia.integrations.mcp.outcomes import outcomes_tools
from ozagia.integrations.outcomes.backend_adapter import LocalJsonBackendAdapter
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter
import ozagia.outcomes_cli as outcomes_cli
from ozagia.outcomes_cli import main as outcomes_main


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _document(path: Path, value: dict[str, str]) -> str:
    encoded = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    path.write_bytes(encoded)
    return _digest(encoded)


def _views(root: Path, state_dir: Path, intent_id: str,
           capsys) -> tuple[dict, dict, dict, dict]:
    store = OutcomeStore(root, state_dir=state_dir)
    via_store = view(intent_id, store)
    via_manual = ManualOutcomesAdapter(store).show(intent_id)
    tools = {spec["name"]: handler for spec, handler
             in outcomes_tools(store)}
    via_mcp = tools["outcomes_show"]({"intent_id": intent_id})
    code = outcomes_main([
        "show", intent_id, "--root", str(root), "--state-dir",
        str(state_dir), "--json",
    ])
    assert code == 0
    via_cli = json.loads(capsys.readouterr().out)
    return via_store, via_manual, via_mcp, via_cli


def _assert_view_parity(views: tuple[dict, dict, dict, dict]) -> None:
    store_view, manual_view, mcp_view, cli_view = views
    assert [v["schema"] for v in views] == [
        "ozagia.outcomes.view.v1"] * 4
    for value in views[1:]:
        for key in ("status", "blocker", "pending_decision", "evidence",
                    "operations", "last_updated_seq", "cursor"):
            assert value[key] == store_view[key], key


def test_mixed_domain_scopes_cas_gate_recovery_and_surface_view_parity(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    root = tmp_path / "ozagia"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent = store.submit_intent(
        "Update project A and route for human review",
        criteria=["backend update is verified", "review route is selected"],
        project_ref="project-a", intent_id="intent-mixed-domain")
    intent_id = intent["intent_id"]
    link_a = store.link_project(intent_id, "project-a", link_id="link-a")
    link_b = store.link_project(intent_id, "project-b", link_id="link-b")
    store.grant_project_scope(intent_id, link_a["link_id"], ["read", "write"])
    store.grant_project_scope(intent_id, link_b["link_id"], ["read"])

    backend_root = tmp_path / "backend"
    backend_root.mkdir()
    target_a = backend_root / "project-a.json"
    base_a = _document(target_a, {"status": "open"})
    mapping_a = store.bind_project_backend(
        intent_id, "project-a", "local-json", target_a.name, base_a,
        capabilities={"write": True})
    target_b = backend_root / "project-b.json"
    base_b = _document(target_b, {"status": "open"})
    mapping_b = store.bind_project_backend(
        intent_id, "project-b", "local-json", target_b.name, base_b,
        capabilities={"write": True})

    work_a = store.add_work(intent_id, "Update project A",
                            work_id="work-a", project_ref="project-a")
    attempt_a = store.start_attempt(intent_id, work_a["work_id"])
    work_b = store.add_work(intent_id, "Update project B",
                            work_id="work-b", project_ref="project-b")
    attempt_b = store.start_attempt(intent_id, work_b["work_id"])
    work_a_conflict = store.add_work(
        intent_id, "Competing project A edit", work_id="work-a-conflict",
        project_ref="project-a")
    attempt_a_conflict = store.start_attempt(
        intent_id, work_a_conflict["work_id"])

    adapter = LocalJsonBackendAdapter(backend_root)
    applied = adapter.apply(
        store, intent_id, attempt_a["attempt_id"], mapping_a["mapping_id"],
        1, link_a["link_id"], "effect-project-a",
        {"status": "updated"})
    assert applied["state"] == "applied"

    # Project B has a write-capable backend mapping, but this intent only has
    # read scope. A's broader grant cannot be borrowed through either link.
    before_b = target_b.read_bytes()
    with pytest.raises(OutcomeStaleError, match="project link"):
        adapter.apply(
            store, intent_id, attempt_b["attempt_id"], mapping_b["mapping_id"],
            1, link_a["link_id"], "effect-wrong-link",
            {"status": "must-not-write"})
    with pytest.raises(OutcomeStaleError, match="write scope"):
        adapter.apply(
            store, intent_id, attempt_b["attempt_id"], mapping_b["mapping_id"],
            1, link_b["link_id"], "effect-read-only-link",
            {"status": "must-not-write"})
    assert target_b.read_bytes() == before_b

    # A concurrently observed change on a separately mapped A target survives
    # the CAS conflict. No text-patch or overwrite fallback is used.
    conflict_target = backend_root / "project-a-conflict.json"
    conflict_base = _document(conflict_target, {"status": "open"})
    conflict_mapping = store.bind_project_backend(
        intent_id, "project-a", "local-json", conflict_target.name,
        conflict_base, capabilities={"write": True})
    concurrent = b'{"status":"external-edit"}\n'
    original_current = txn._current_bytes
    first_read = True

    def concurrent_edit(path: Path) -> bytes:
        nonlocal first_read
        if path == conflict_target and first_read:
            first_read = False
            path.write_bytes(concurrent)
        return original_current(path)

    monkeypatch.setattr(txn, "_current_bytes", concurrent_edit)
    with pytest.raises(OutcomeStaleError, match="stale base"):
        adapter.apply(
            store, intent_id, attempt_a_conflict["attempt_id"],
            conflict_mapping["mapping_id"], 1, link_a["link_id"],
            "effect-concurrent-edit", {"status": "agent-edit"})
    assert conflict_target.read_bytes() == concurrent
    assert store.inspect(intent_id)["effects"][-1]["state"] == "failed"

    revision_hash = store.materialize().intent(intent_id).revision_hash
    evidence = store.record_evidence(
        intent_id, evidence_id="project-a-write",
        source="local-json-backend", artifact_digest=applied["backend_revision"],
        method="compare-and-swap", refs=[applied["effect_key"]],
        revision_hash=revision_hash, require_current_revision=True,
        idempotency_key="evidence-project-a-write")
    assert evidence["record_id"]

    # Store the typed route, then request a gate through MCP. No approval can
    # be recorded by MCP; a local operator CLI decision is required.
    from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA, NODE_SCHEMA

    branch = store.add_work(intent_id, "Choose review route", work_id="branch")
    store.add_work(intent_id, "Review backend receipt", work_id="review")
    store.add_work(intent_id, "Revise backend change", work_id="revise")
    nodes = {
        work_item.work_id: {"schema": NODE_SCHEMA, "node_type": "task"}
        for work_item in store.materialize().work_for(intent_id)
    }
    nodes.update({
        branch["work_id"]: {
            "schema": NODE_SCHEMA, "node_type": "branch",
            "branch_group": "review-route",
            "branch_outcomes": ["review", "revise"],
            "children_by_outcome": {"review": ["review"], "revise": ["revise"]},
        },
        "review": {"schema": NODE_SCHEMA, "node_type": "task"},
        "revise": {"schema": NODE_SCHEMA, "node_type": "task"},
    })
    edges = [
        {"schema": EDGE_SCHEMA, "parent_id": "branch", "child_id": child,
         "edge_type": "branch_outcome", "branch_outcome": outcome}
        for outcome, child in (("review", "review"), ("revise", "revise"))
    ]
    store.set_workflow_graph(intent_id, nodes, edges)
    tools = {spec["name"]: handler for spec, handler
             in outcomes_tools(store)}
    gate = tools["outcomes_branch_gate"]({
        "intent_id": intent_id, "branch_id": "branch", "outcome": "review",
        "gate_id": "gate-review", "idempotency_key": "mcp-gate-review"})
    assert gate["ok"] is True and gate["required"] is True
    pending_views = _views(root, state_dir, intent_id, capsys)
    _assert_view_parity(pending_views)
    assert pending_views[0]["pending_decision"]["gate_id"] == "gate-review"
    assert pending_views[0]["evidence"]["verified"]

    # Crash/reopen while approval is pending. All read surfaces reconstruct
    # the same status, evidence, pending decision and operation proposals.
    reopened = OutcomeStore(root, state_dir=state_dir)
    _assert_view_parity(_views(root, state_dir, intent_id, capsys))
    assert reopened.materialize().gates["gate-review"]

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
                        TTYInput("APPROVE gate-review\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        TTYOutput(outcomes_cli.sys.stderr))

    decision_exit = outcomes_main([
        "decision-record", "--intent", intent_id, "--gate-id", "gate-review",
        "--decision", "approved", "--idempotency-key", "operator-review",
        "--root", str(root), "--state-dir",
        str(state_dir), "--json",
    ])
    assert decision_exit == 0
    decision = json.loads(capsys.readouterr().out)
    selected = {spec["name"]: handler for spec, handler in
                outcomes_tools(OutcomeStore(root, state_dir=state_dir))}[
                    "outcomes_branch_select"]({
        "intent_id": intent_id, "branch_id": "branch", "outcome": "review",
        "decision_ref": decision["decision_ref"],
        "idempotency_key": "mcp-select-review"})
    assert selected["ok"] is True
    assert selected["selected_children"] == ["review"]
    assert selected["skipped_children"] == ["revise"]
    final_views = _views(root, state_dir, intent_id, capsys)
    _assert_view_parity(final_views)
    assert final_views[0]["pending_decision"] is None
    assert final_views[0]["evidence"]["verified"]
