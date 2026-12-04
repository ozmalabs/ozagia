from __future__ import annotations

import multiprocessing
import os
from pathlib import Path
from queue import Empty
from typing import Any

import pytest

from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.peer_dispatch import run_graph_peer
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA, NODE_SCHEMA
from ozagia.core.outcomes.worker import WorkerResult


def _peer_process(
        root: str, intent_id: str, worker_ref: str, *,
        barrier: Any, result_queue: Any, before_gate: bool = False) -> None:
    executed: list[dict[str, Any]] = []

    def execute(context: dict[str, Any]) -> WorkerResult:
        work_id = context["work_id"]
        parents_complete = None
        if work_id == "join":
            state = OutcomeStore(root).materialize()
            parents_complete = all(
                state.work[parent_id].state == "completed"
                for parent_id in ("first", "second"))
        executed.append({
            "work_id": work_id,
            "worker_ref": worker_ref,
            "pid": os.getpid(),
            "parents_complete": parents_complete,
        })
        if not before_gate and work_id in {"first", "second"}:
            barrier.wait(timeout=15)
        return WorkerResult("succeeded", detail="deterministic graph peer")

    try:
        result = run_graph_peer(
            root, intent_id, worker_ref=worker_ref, executor=execute,
            wait_timeout_s=20, poll_interval_s=0.005, max_attempts=10)
        result_queue.put({
            "ok": True, "worker_ref": worker_ref, "pid": os.getpid(),
            "executed": executed, "result": result,
        })
    except BaseException as exc:
        result_queue.put({
            "ok": False, "worker_ref": worker_ref, "pid": os.getpid(),
            "error": f"{type(exc).__name__}: {exc}",
        })


def _run_two_peers(root: Path, intent_id: str, *, before_gate: bool = False):
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    result_queue = context.Queue()
    peers = [
        context.Process(
            target=_peer_process,
            args=(str(root), intent_id, f"peer-{index}"),
            kwargs={"barrier": barrier, "result_queue": result_queue,
                    "before_gate": before_gate},
        )
        for index in (1, 2)
    ]
    for peer in peers:
        peer.start()
    for peer in peers:
        peer.join(timeout=25)
    stuck = [peer for peer in peers if peer.is_alive()]
    for peer in stuck:
        peer.terminate()
        peer.join(timeout=2)
    assert not stuck, "local graph peers did not finish within the test bound"
    assert [peer.exitcode for peer in peers] == [0, 0]
    results = []
    for _ in peers:
        try:
            results.append(result_queue.get(timeout=5))
        except Empty as exc:
            pytest.fail(f"peer exited without returning its result: {exc}")
    result_queue.close()
    assert all(result["ok"] for result in results), results
    return results


def _graph(root: Path) -> tuple[OutcomeStore, str]:
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Run a graph-only parallel check", intent_id="peer-graph")[
            "intent_id"]
    for work_id in ("route", "first", "second", "join"):
        store.add_work(intent_id, f"Graph node {work_id}", work_id=work_id)
    store.set_workflow_graph(intent_id, {
        "route": {
            "schema": NODE_SCHEMA, "node_type": "branch",
            "branch_group": "peer-route", "branch_outcomes": ["parallel"],
            "children_by_outcome": {"parallel": ["first", "second"]},
        },
        "first": {"schema": NODE_SCHEMA, "node_type": "task"},
        "second": {"schema": NODE_SCHEMA, "node_type": "task"},
        "join": {"schema": NODE_SCHEMA, "node_type": "join",
                 "join_policy": "all"},
    }, [
        {"schema": EDGE_SCHEMA, "parent_id": "route", "child_id": "first",
         "edge_type": "branch_outcome", "branch_outcome": "parallel"},
        {"schema": EDGE_SCHEMA, "parent_id": "route", "child_id": "second",
         "edge_type": "branch_outcome", "branch_outcome": "parallel"},
        {"schema": EDGE_SCHEMA, "parent_id": "first", "child_id": "join",
         "edge_type": "depends_on"},
        {"schema": EDGE_SCHEMA, "parent_id": "second", "child_id": "join",
         "edge_type": "depends_on"},
    ])
    return store, intent_id


def test_two_process_peers_finish_gated_graph_without_model_calls(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _graph(root)

    # With no independent approval and route selection, neither local peer can
    # start the children. The executor has no opportunity to do work.
    blocked = _run_two_peers(root, intent_id, before_gate=True)
    assert all(item["executed"] == [] for item in blocked)
    assert not store.materialize().attempts

    state = store.materialize()
    revision_hash = state.intent(intent_id).revision_hash
    action = R.workflow_branch_action_digest(
        intent_id, revision_hash, "route", "parallel")
    store.record_gate(
        intent_id, "gate-parallel", required=True,
        revision_hash=revision_hash, action_digest=action, target="route",
        detail="Approve the exact parallel graph route",
        idempotency_key="peer-gate-request")
    gate = store.materialize().gates["gate-parallel"].payload
    decision = store.record_decision(
        intent_id, "gate-parallel", "approved",
        revision_hash=revision_hash, action_digest=gate["action_digest"],
        target=gate["target"], idempotency_key="peer-gate-decision",
        actor="operator")
    store.select_workflow_branch(
        intent_id, "route", "parallel", decision_ref=decision["record_id"],
        idempotency_key="peer-route-selection")

    results = _run_two_peers(root, intent_id)
    executed = [event for result in results for event in result["executed"]]
    by_work: dict[str, list[dict[str, Any]]] = {}
    for event in executed:
        by_work.setdefault(event["work_id"], []).append(event)

    # The two roots were held concurrently at a process barrier. This proves
    # they were taken by separate processes and finished before the all-parent
    # join executor could observe them.
    root_events = [by_work[work_id][0] for work_id in ("first", "second")]
    assert len({event["pid"] for event in root_events}) == 2
    assert len({event["worker_ref"] for event in root_events}) == 2
    assert by_work["join"][0]["parents_complete"] is True

    final = OutcomeStore(root).materialize()
    assert final.work["route"].state == "completed"
    assert final.work["first"].state == "completed"
    assert final.work["second"].state == "completed"
    assert final.work["join"].state == "completed"
    attempts = [item for item in final.attempts.values()
                if item.intent_id == intent_id]
    assert {item.work_id for item in attempts} == {"first", "second", "join"}
    assert {item.revision_hash for item in attempts} == {revision_hash}
    assert all(item.outcome == "succeeded" for item in attempts)


def test_graph_peer_bounds_are_validated(tmp_path: Path) -> None:
    with pytest.raises(OutcomeValidationError, match="max_attempts"):
        run_graph_peer(
            tmp_path, "intent", worker_ref="peer",
            executor=lambda _context: WorkerResult("succeeded"),
            max_attempts=0)


def test_graph_peer_does_not_retry_uncertain_work_as_an_implicit_fallback(
        tmp_path: Path) -> None:
    root = tmp_path / "uncertain-repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Do not implicitly fall back after uncertainty",
        intent_id="uncertain-peer-intent")["intent_id"]
    work = store.add_work(intent_id, "Run one bounded worker",
                          work_id="uncertain-peer-work")
    calls: list[str] = []

    def executor(context: dict[str, Any]) -> WorkerResult:
        calls.append(context["work_id"])
        return WorkerResult("uncertain", detail="worker response was lost")

    result = run_graph_peer(
        root, intent_id, worker_ref="peer-one", executor=executor,
        wait_timeout_s=0.1, poll_interval_s=0.001, max_attempts=2)

    replayed = OutcomeStore(root).materialize()
    attempts = [item for item in replayed.attempts.values()
                if item.work_id == work["work_id"]]
    assert calls == [work["work_id"]]
    assert len(attempts) == 1
    assert attempts[0].outcome == "uncertain"
    assert replayed.work[work["work_id"]].state == "waiting"
    assert result["completed"] == [{
        "work_id": work["work_id"],
        "attempt_id": attempts[0].attempt_id,
        "outcome": "uncertain",
    }]
