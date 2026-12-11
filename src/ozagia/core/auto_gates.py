"""Automatic gate decisions: the gate policy approves a pending gate when its stated conditions hold.

A gate whose project policy says ``automatic`` is approved by the policy when
every condition of the fixed set ``automatic-v1`` holds, read from the current
journal:

* a. the gate is required, pending and bound to the intent's current revision
  (not stale, not expired, not already decided);
* b. the intent is active (accepted, running or waiting for a decision) and
  linked to the project;
* c. every evidence reference the gate names resolves to current, passed
  validation for the current revision, using the resolution the satisfaction
  path uses (:func:`ozagia.core.outcomes.gates._validation_records`). A gate with
  no evidence references never qualifies;
* d. the goal has no unresolved effects (:func:`ozagia.core.outcomes.store._unresolved_effects`);
* e. the policy in force, read with integrity verification, still says
  ``automatic`` for this gate.

The evaluator never rejects. If a condition cannot be evaluated, the gate is
left pending and the reason is reported. Each approval is attributed to
``policy:<project>@<policy version>``, carries a deterministic idempotency key,
and is audited in the owner access log under route ``policy:auto-decide``.
Automatic evidence does not exist: people record evidence at Confirm.

Standard library only; the outcomes package is read through its public helpers
and the two private helpers named above.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from ozagia.config import state_path
from ozagia.core import gate_policy
from ozagia.core import instruction_store
from ozagia.core.outcomes.errors import OutcomeError, OutcomeNotFoundError, OutcomeStaleError, OutcomeTransitionError
from ozagia.core.outcomes.effects import recorded_effect_result
from ozagia.core.outcomes.gates import DEFAULT_POLICY_VERSION, _validation_records, decide_gate, gate_status
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.outcomes.records import ACTIVE_INTENT_STATES
from ozagia.core.outcomes.store import OutcomeStore, _unresolved_effects

CONDITIONS = "automatic-v1"
AUDIT_ROUTE = "policy:auto-decide"
MIN_INTERVAL_S = 15
# Gates the evaluator checks in full: pending ones, and those that went stale or
# expired so the owner can see why nothing happened. Decided gates are skipped.
_CANDIDATE_STATUSES = frozenset({"pending", "stale", "expired"})
# Gates whose own policy label marks an ordinary operator review. Integration
# gates (telemetry baseline reviews, consultation resolutions and the like)
# carry their own labels and are never decided automatically.
AUTOMATIC_GATE_POLICIES = frozenset({DEFAULT_POLICY_VERSION, "project-operator.v1"})


@dataclass(frozen=True)
class _Conditions:
    unmet: tuple[str, ...]
    refs: tuple[str, ...]


def _now_ms() -> int:
    return int(time.time() * 1000)


def actor_for(project_id: str, policy_version: str) -> str:
    """The journal actor of an automatic decision: the policy and its version, never a person."""
    return f"policy:{project_id}@{policy_version}"


def policy_version_of(actor: str) -> str | None:
    """The policy version a ``policy:`` actor names, or None for any other actor."""
    if not actor.startswith("policy:") or "@" not in actor:
        return None
    return actor.rsplit("@", 1)[1]


def idempotency_key(project_id: str, intent_id: str, gate_id: str, revision_hash: str,
                    policy_version: str) -> str:
    """The same inputs always give the same key, so a repeated run records one decision."""
    return "auto-" + gate_policy.digest({"schema": "ozagia.auto_gates.key.v1", "project_id": project_id,
                                         "intent_id": intent_id, "gate_id": gate_id,
                                         "revision_hash": revision_hash,
                                         "policy_version": policy_version})[:40]


def _conditions(store: OutcomeStore, project_id: str, intent_id: str, gate_id: str,
                level: str, *, now_ms: int | None) -> _Conditions:
    """Evaluate automatic-v1 for one gate against the current journal. Raises OutcomeError only."""
    state = store.materialize()
    intent = state.intent(intent_id)
    gate = state.gates[gate_id]
    unmet: list[str] = []
    refs = tuple(gate.payload.get("evidence_refs") or ())
    status = gate_status(store, intent_id, gate_id, now_ms=now_ms)
    # a. gate state and revision
    if not status.required:
        unmet.append("the gate is not required")
    if status.status != "pending":
        reason = f": {status.reason}" if status.reason else ""
        unmet.append(f"the gate is {status.status}{reason}")
    if gate.payload.get("revision_hash") != intent.revision_hash:
        unmet.append("the gate is bound to an older intent revision")
    # b. goal state and project link
    if intent.state not in ACTIVE_INTENT_STATES:
        unmet.append(f"the goal is {intent.state}")
    linked = any(link.payload.get("project_id") == project_id for link in state.project_links_for(intent_id))
    if not linked:
        unmet.append("the goal is not linked to this project")
    # c. validation evidence, resolved as the satisfaction path resolves it
    if not refs:
        unmet.append("the gate names no validation evidence, and automatic needs some")
    else:
        try:
            _validation_records(store, state, intent, refs, revision_hash=intent.revision_hash,
                                target=gate.payload.get("target"))
        except (OutcomeStaleError, OutcomeTransitionError, OutcomeNotFoundError) as exc:
            unmet.append(f"validation evidence is not current and passed: {exc}")
    # c2. an applied change on this goal that the gate is about. Evidence and
    # approval requests can come from a contributor on the site; effects only
    # from the edit and worker machinery. Without this, borrowed validation
    # plus a self-requested gate would be enough.
    if not _applied_effect_matches(store, state, intent_id, intent.revision_hash, gate.payload):
        unmet.append("no applied change on this goal matches the gate's target and action digest")
    if gate.payload.get("policy_version") not in AUTOMATIC_GATE_POLICIES:
        unmet.append(f"gates labelled {gate.payload.get('policy_version')!r} are not decided automatically")
    # d. unresolved effects
    pending_effects = _unresolved_effects(state, intent_id)
    if pending_effects:
        unmet.append(f"{len(pending_effects)} effect(s) on this goal need reconciliation")
    # e. the policy in force still says automatic for this gate
    if level != gate_policy.AUTOMATIC:
        unmet.append(f"the gate policy asks for {level}, not automatic")
    return _Conditions(tuple(unmet), refs)


def _applied_effect_matches(store: OutcomeStore, state: Any, intent_id: str, revision_hash: str,
                            gate_payload: Any) -> bool:
    target, action = gate_payload.get("target"), gate_payload.get("action_digest")
    if not isinstance(target, str) or not isinstance(action, str):
        return False
    keys = {item.payload.get("effect_key") for item in state.effects.values() if item.intent_id == intent_id}
    for key in sorted(k for k in keys if isinstance(k, str)):
        result = recorded_effect_result(store, intent_id, key)
        if (result is not None and result.applied and result.revision_hash == revision_hash
                and result.target == target and result.action_digest == action):
            return True
    return False


def _locked_check(project_id: str, intent_id: str, gate_id: str, revision_hash: str):
    """What must still hold under the journal lock, as the approval is appended."""

    def check(state: Any) -> None:
        intent = state.intent(intent_id)
        if intent.revision_hash != revision_hash:
            raise OutcomeStaleError("the goal changed revision before the approval was written")
        if intent.state not in ACTIVE_INTENT_STATES:
            raise OutcomeTransitionError(f"the goal is {intent.state}")
        if not any(link.payload.get("project_id") == project_id for link in state.project_links_for(intent_id)):
            raise OutcomeTransitionError("the goal is no longer linked to this project")
        if any(item.payload.get("gate_id") == gate_id for item in state.decisions.values()):
            # A person decided meanwhile; their decision stands.
            raise OutcomeTransitionError("the gate was decided before the approval was written")
        if _unresolved_effects(state, intent_id):
            raise OutcomeTransitionError("an effect on this goal needs reconciliation")

    return check


def _detail(policy_version: str, refs: tuple[str, ...]) -> str:
    shown = ", ".join(refs[:8]) + (f" and {len(refs) - 8} more" if len(refs) > 8 else "")
    return (f"Approved automatically by gate policy {policy_version} ({CONDITIONS}: validation current "
            f"and passed for {shown}; no unresolved effects)")


MAX_AUDIT_BYTES = 10 * 1024 * 1024


def _audit(owner_root: Any, entry: Mapping[str, Any]) -> None:
    """Append one owner audit line, under a file lock so the console and the CLI can share the log."""
    path = state_path(owner_root, "access", "audit.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(FileNotFoundError):
        if path.stat().st_size > MAX_AUDIT_BYTES:
            # The same rotation as the console: keep one previous file.
            os.replace(path, path.with_suffix(".jsonl.1"))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            handle.write(json.dumps(dict(entry), sort_keys=True, separators=(",", ":")) + "\n")
            handle.flush()
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _row(project_id: str, intent_id: str | None, gate_id: str | None, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"project_id": project_id, "intent_id": intent_id, "gate_id": gate_id,
                            "eligible": False, "unmet": [], "decided": False, "decision_ref": None,
                            "policy_version": None, "error": None}
    base.update(fields)
    return base


def _decide(owner_root: Any, project: ProjectRegistration, intent_id: str, gate_id: str,
            *, now_ms: int | None) -> dict[str, Any]:
    """Check the conditions again, then record the approval, all under the policy lock.

    Holding the policy lock across the check and the write means a policy change
    cannot land in between: either the change is first and this pass sees it, or
    this pass records first and the change applies to later decisions.
    """
    store = OutcomeStore(project.root, state_dir=project.state_dir)
    with gate_policy.held_effective(owner_root, project.project_id) as policy:
        level = policy.level_for_gate_in(store.materialize().gates, gate_id)
        # Checked at the moment of writing, so a gate that expired during a
        # long pass is not approved.
        moment = _now_ms() if now_ms is None else now_ms
        checked = _conditions(store, project.project_id, intent_id, gate_id, level, now_ms=moment)
        if checked.unmet:
            return _row(project.project_id, intent_id, gate_id, unmet=list(checked.unmet),
                        policy_version=policy.policy_version)
        state = store.materialize()
        intent = state.intent(intent_id)
        gate = state.gates[gate_id]
        actor = actor_for(project.project_id, policy.policy_version)
        key = idempotency_key(project.project_id, intent_id, gate_id, intent.revision_hash,
                              policy.policy_version)
        binding = gate_policy.digest(gate_policy.decision_binding(
            intent.revision_hash, gate.payload, project.project_id, intent_id, gate_id, "approved",
            policy.policy_version, instruction_digest=instruction_store.effective_digest(store, intent_id)))
        base = _row(project.project_id, intent_id, gate_id, eligible=True,
                    policy_version=policy.policy_version)
        audit = {"at": moment, "issuer": "ozagia-policy", "subject": policy.policy_version,
                 "route": AUDIT_ROUTE, "project_id": project.project_id, "intent_id": intent_id,
                 "gate_id": gate_id, "assurance_level": gate_policy.AUTOMATIC,
                 "assurance_policy_version": policy.policy_version, "binding_digest": binding}
        try:
            result = decide_gate(store, intent_id, gate_id, "approved", revision_hash=intent.revision_hash,
                                 detail=_detail(policy.policy_version, checked.refs), actor=actor,
                                 idempotency_key=key, now_ms=moment,
                                 precondition=_locked_check(project.project_id, intent_id, gate_id,
                                                            intent.revision_hash))
        except (OutcomeStaleError, OutcomeTransitionError) as exc:
            _audit(owner_root, {**audit, "status": 409, "error": str(exc)[:300]})
            return {**base, "error": f"stale: {exc}"}
        except OutcomeError as exc:
            _audit(owner_root, {**audit, "status": 503, "error": str(exc)[:300]})
            return {**base, "error": str(exc)}
        _audit(owner_root, {**audit, "status": 200 if result["duplicate"] else 201,
                            "record_id": result["decision_ref"], "duplicate": bool(result["duplicate"])})
        return {**base, "decided": not result["duplicate"], "decision_ref": result["decision_ref"]}


def evaluate(projects: Iterable[ProjectRegistration], owner_root: Any, *, dry_run: bool = False,
             now_ms: int | None = None) -> list[dict[str, Any]]:
    """Approve every pending gate whose automatic-v1 conditions hold, and report the others.

    ``dry_run`` reports eligibility and records nothing. Gates already decided are
    not listed. A project whose policy or journal cannot be read gets one row with
    ``gate_id`` None and the reason in ``error``.
    """
    now = int(time.time() * 1000) if now_ms is None else now_ms
    rows: list[dict[str, Any]] = []
    for project in projects:
        try:
            store = OutcomeStore(project.root, state_dir=project.state_dir)
            if not store.journal.exists():
                continue
            state = store.materialize()
            policy = gate_policy.effective(owner_root, project.project_id)
        except (OutcomeError, gate_policy.GatePolicyError, OSError, ValueError) as exc:
            rows.append(_row(project.project_id, None, None, unmet=["the project cannot be read"],
                             error=str(exc)[:300]))
            continue
        decided = {item.payload.get("gate_id") for item in state.decisions.values()}
        for gate in sorted(state.gates.values(), key=lambda item: (item.intent_id, item.seq)):
            intent_id, gate_id = gate.intent_id, gate.payload.get("gate_id")
            if not isinstance(gate_id, str) or gate_id in decided:
                continue
            if not any(link.payload.get("project_id") == project.project_id
                       for link in state.project_links_for(intent_id)):
                continue
            level = policy.level_for_gate_in(state.gates, gate_id)
            if level != gate_policy.AUTOMATIC:
                # Reading the targets is costly, and the policy alone decides this gate.
                rows.append(_row(project.project_id, intent_id, gate_id,
                                 unmet=[f"the gate policy asks for {level}, not automatic"],
                                 policy_version=policy.policy_version))
                continue
            try:
                status = gate_status(store, intent_id, gate_id, now_ms=now)
                if status.status not in _CANDIDATE_STATUSES:
                    continue
                checked = _conditions(store, project.project_id, intent_id, gate_id, level, now_ms=now)
            except OutcomeError as exc:
                rows.append(_row(project.project_id, intent_id, gate_id, unmet=["the gate cannot be read"],
                                 policy_version=policy.policy_version, error=str(exc)[:300]))
                continue
            if checked.unmet or dry_run:
                rows.append(_row(project.project_id, intent_id, gate_id, eligible=not checked.unmet,
                                 unmet=list(checked.unmet), policy_version=policy.policy_version))
                continue
            try:
                rows.append(_decide(owner_root, project, intent_id, gate_id, now_ms=now_ms))
            except (OutcomeError, gate_policy.GatePolicyError, OSError) as exc:
                rows.append(_row(project.project_id, intent_id, gate_id, unmet=["the gate cannot be decided"],
                                 policy_version=policy.policy_version, error=str(exc)[:300]))
    return rows


__all__ = ["AUDIT_ROUTE", "AUTOMATIC_GATE_POLICIES", "CONDITIONS", "MIN_INTERVAL_S", "actor_for", "evaluate", "idempotency_key",
           "policy_version_of"]
