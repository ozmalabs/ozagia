"""Run deterministic local peers over one canonical outcomes journal.

This is a small local placement primitive. It starts no model, provider or
network client. Peers share the one ``OutcomeStore`` journal; admission remains
owned by ``run_once`` and therefore rechecks the current graph frontier,
revision, gate selections and prerequisites under the journal lock.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .errors import OutcomeValidationError
from .store import OutcomeStore
from .worker import WorkerResult, run_once


def run_graph_peer(
    store_root: str | Path,
    intent_id: str,
    *,
    worker_ref: str,
    executor: Callable[[dict[str, Any]], WorkerResult],
    wait_timeout_s: float = 30.0,
    poll_interval_s: float = 0.01,
    max_attempts: int = 100,
) -> dict[str, Any]:
    """Consume eligible graph work until the frontier is drained or blocked.

    A peer executes only through the caller-supplied deterministic executor;
    it has no model client or implicit effect adapter. A temporary empty
    frontier is retried while another journaled attempt is active so one peer
    does not abandon downstream work while another process is completing a
    prerequisite. ``max_attempts`` and ``wait_timeout_s`` bound the loop.

    This intentionally supports local peers sharing one journal. It is not a
    transport or a multi-host replication protocol.
    """
    if not callable(executor):
        raise OutcomeValidationError("executor must be callable")
    if (isinstance(wait_timeout_s, bool)
            or not isinstance(wait_timeout_s, (int, float))
            or not 0 < wait_timeout_s <= 3600):
        raise OutcomeValidationError(
            "wait_timeout_s must be greater than zero and at most 3600")
    if (isinstance(poll_interval_s, bool)
            or not isinstance(poll_interval_s, (int, float))
            or not 0 < poll_interval_s <= 10):
        raise OutcomeValidationError(
            "poll_interval_s must be greater than zero and at most 10")
    if (isinstance(max_attempts, bool) or not isinstance(max_attempts, int)
            or not 1 <= max_attempts <= 10_000):
        raise OutcomeValidationError(
            "max_attempts must be between 1 and 10000")

    store = OutcomeStore(store_root)
    completed: list[dict[str, str]] = []
    deadline = time.monotonic() + wait_timeout_s
    while len(completed) < max_attempts:
        result = run_once(
            store, intent_id, worker_ref=worker_ref, executor=executor)
        if result is not None:
            attempt = result["attempt"]
            finished = result["finished"]
            completed.append({
                "work_id": attempt["work_id"],
                "attempt_id": attempt["attempt_id"],
                "outcome": finished["outcome"],
            })
            continue

        state = store.materialize()
        active = any(
            attempt.intent_id == intent_id and attempt.state in {"queued", "running"}
            for attempt in state.attempts.values())
        if not active:
            # A competing peer can have admitted work after this peer's
            # frontier read. Check once more before concluding the graph is
            # blocked or complete.
            if store.ready_work(intent_id, limit=1)["items"]:
                continue
            break
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"peer {worker_ref!r} waited for active graph work to settle")
        time.sleep(float(poll_interval_s))
    final = store.materialize()
    active_attempts = sorted(
        attempt.attempt_id for attempt in final.attempts.values()
        if attempt.intent_id == intent_id
        and attempt.state in {"queued", "running"})
    remaining_ready = [
        item["work_id"]
        for item in store.ready_work(intent_id)["items"]
    ]
    if len(completed) >= max_attempts and (active_attempts or remaining_ready):
        raise TimeoutError(
            f"peer {worker_ref!r} reached its {max_attempts}-attempt bound")
    return {
        "intent_id": intent_id,
        "worker_ref": worker_ref,
        "completed": completed,
        "remaining_ready": remaining_ready,
        "active_attempts": active_attempts,
    }
