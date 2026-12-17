#!/usr/bin/env python3
"""Build deterministic detail cases from disposable OutcomeStore.inspect pages."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.backend_effects import (
    BackendEffectRequest,
    prepare_backend_effect,
)
from ozagia.core.outcomes.view import _build_view

FIXTURE_PATH = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/outcome-detail/cases.json"
)
HISTORY_FIXTURE_PATH = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/outcome-history/cases.json"
)

_REPLAYED_EVENTS = {
    "intent.submitted", "intent.revised", "intent.transitioned",
    "gate.created", "decision.recorded", "evidence.recorded",
    "outcome.recorded",
}
_UNREPLAYED_EVENT_FIELDS = {
    "seq", "record_id", "event",
}


def history_projection(page: dict) -> dict:
    """Python inspect oracle for the opt-in Rust decision/evidence reducer."""
    intent = page["intent"]
    revision_hash = intent["revision_hash"]

    def rows(items: list[dict], fields: tuple[str, ...]) -> list[dict]:
        return [
            {key: item[key] for key in ("seq", "record_id", "timestamp", *fields)
             if key in item}
            for item in items
        ]

    outcome_rows = []
    for record in page["events"]:
        if record["event"] != "outcome.recorded":
            continue
        payload = record["payload"]
        outcome_rows.append({
            **{key: record[key] for key in ("seq", "record_id", "timestamp")},
            **{key: payload[key] for key in (
                "status", "summary", "revision_hash", "criteria_satisfied",
                "evidence_refs", "decision_ref",
            ) if key in payload},
        })
    current = None
    historical = []
    for outcome in outcome_rows:
        if outcome.get("revision_hash") == revision_hash:
            current = outcome
        else:
            historical.append(outcome)

    warnings = []
    for record in page["events"]:
        payload = record["payload"]
        if record["event"] == "decision.recorded" and payload["decision"] != "approved":
            warnings.append({
                "kind": "non_approved_decision",
                "seq": record["seq"],
                "record_id": record["record_id"],
                "gate_id": payload["gate_id"],
                "decision": payload["decision"],
            })
        elif record["event"] == "evidence.recorded" and payload["freshness"] != "current":
            warnings.append({
                "kind": "evidence_not_current",
                "seq": record["seq"],
                "record_id": record["record_id"],
                "freshness": payload["freshness"],
                "revision_hash": payload["revision_hash"],
            })

    unreplayed = [
        {key: record[key] for key in _UNREPLAYED_EVENT_FIELDS}
        for record in page["events"]
        if record["event"] not in _REPLAYED_EVENTS
    ]
    return {
        "schema": "ozagia.outcomes.history.v1",
        "intent_id": intent["intent_id"],
        "cursor": page["cursor"],
        "tail_truncated": page["journal"]["torn_bytes"] > 0,
        "torn_bytes": page["journal"]["torn_bytes"],
        "state": intent["state"],
        "state_complete": not unreplayed,
        "current_revision": intent["revision"],
        "current_revision_hash": revision_hash,
        "work": page["work"],
        "attempts": page["attempts"],
        "current_outcome": current,
        "historical_outcomes": historical,
        "evidence": rows(page["evidence"], (
            "evidence_id", "source", "revision_hash", "freshness",
            "artifact_digest", "coverage", "refs",
        )),
        "effects": page["effects"],
        "gates": rows(page["gates"], (
            "gate_id", "revision_hash", "required", "target", "action_digest",
            "expected_base", "expires_at",
        )),
        "decisions": rows(page["decisions"], (
            "gate_id", "decision", "revision_hash", "detail", "evidence_refs",
        )),
        "warnings": warnings,
        "unreplayed_events": unreplayed,
    }


def materialized_cases() -> list[dict]:
    cases = []
    with tempfile.TemporaryDirectory(prefix="ozagia-detail-inspect-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")

        intent = store.submit_intent(
            "Apply a reviewed change",
            criteria=["change applied", "effect observed"],
            context_refs=["workspace:fixture"], project_ref="project:fixture",
            interpretation="single-file change", principal="fixture",
            conversation_ref="conversation:fixture", intent_id="inspect-fixture",
            idempotency_key="inspect-submit", now_ms=1000,
        )["intent_id"]
        work = store.add_work(
            intent, "Update module", work_id="inspect-work",
            idempotency_key="inspect-work-add", now_ms=1100,
        )
        attempt = store.start_attempt(
            intent, work["work_id"], attempt_id="inspect-attempt",
            idempotency_key="inspect-attempt-start", now_ms=1200,
        )
        store.finish_attempt(
            intent, attempt["attempt_id"], "uncertain",
            detail="acknowledgement lost; effect unknown",
            evidence_refs=["recipient:receipt-missing"],
            idempotency_key="inspect-attempt-finish", now_ms=1300,
        )
        store.record_evidence(
            intent, evidence_id="inspect-stale-evidence", source="local-check",
            artifact_digest="sha256:" + "a" * 64,
            method="manual-inspection", coverage="src/module.rs",
            freshness="stale", refs=["workspace:fixture"],
            idempotency_key="inspect-evidence", now_ms=1400,
        )
        store.record_gate(
            intent, "inspect-review-gate", required=True,
            target="src/module.rs", action_digest="sha256:" + "b" * 64,
            expected_base="git:base", idempotency_key="inspect-gate",
            now_ms=1500,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_inspect_uncertain_attempt",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })

    with tempfile.TemporaryDirectory(prefix="ozagia-detail-satisfied-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent(
            "Apply the reviewed change", criteria=["change applied"],
            context_refs=["workspace:fixture"], project_ref="project:fixture",
            interpretation="verified one-file change", principal="fixture",
            conversation_ref="conversation:fixture", intent_id="satisfied-inspect",
            idempotency_key="satisfied-submit", now_ms=2000,
        )["intent_id"]
        work = store.add_work(
            intent, "Update module", work_id="satisfied-work",
            idempotency_key="satisfied-work-add", now_ms=2100,
        )
        attempt = store.start_attempt(
            intent, work["work_id"], attempt_id="satisfied-attempt",
            idempotency_key="satisfied-attempt-start", now_ms=2200,
        )
        store.finish_attempt(
            intent, attempt["attempt_id"], "succeeded", detail="check passed",
            idempotency_key="satisfied-attempt-finish", now_ms=2300,
        )
        evidence = store.record_evidence(
            intent, evidence_id="satisfied-evidence", source="cargo test",
            artifact_digest="sha256:" + "c" * 64, method="test-run",
            coverage="src/module.rs", freshness="current",
            refs=["workspace:fixture"], idempotency_key="satisfied-evidence-key",
            now_ms=2400,
        )
        store.record_gate(
            intent, "satisfied-review-gate", required=True,
            target="src/module.rs", action_digest="sha256:" + "d" * 64,
            expected_base="git:base", idempotency_key="satisfied-gate",
            now_ms=2500,
        )
        decision = store.record_decision(
            intent, "satisfied-review-gate", "approved", detail="review passed",
            idempotency_key="satisfied-decision", now_ms=2600,
        )
        outcome = store.record_outcome(
            intent, status="satisfied", evidence_refs=[evidence["evidence_ref"]],
            criteria_satisfied=["change applied"],
            decision_ref=decision["decision_ref"], summary="verified",
            idempotency_key="satisfied-outcome", now_ms=2700,
        )
        store.transition_intent(
            intent, "satisfied", outcome_ref=outcome["outcome_ref"],
            idempotency_key="satisfied-transition", now_ms=2800,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_satisfied_inspect",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })

    with tempfile.TemporaryDirectory(prefix="ozagia-detail-revised-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent(
            "Investigate the current behavior", criteria=["evidence gathered"],
            context_refs=["workspace:fixture"], project_ref="project:fixture",
            interpretation="read-only investigation", principal="fixture",
            conversation_ref="conversation:fixture", intent_id="revised-inspect",
            idempotency_key="revised-submit", now_ms=3000,
        )["intent_id"]
        store.add_work(
            intent, "Queued on old revision", work_id="stale-queued-work",
            idempotency_key="revised-stale-work", now_ms=3100,
        )
        running_work = store.add_work(
            intent, "Still running on old revision", work_id="old-running-work",
            idempotency_key="revised-running-work", now_ms=3200,
        )
        store.start_attempt(
            intent, running_work["work_id"], attempt_id="old-running-attempt",
            idempotency_key="revised-old-attempt", now_ms=3300,
        )
        store.record_outcome(
            intent, status="partial", summary="initial evidence was incomplete",
            idempotency_key="revised-prior-outcome", now_ms=3350,
        )
        store.revise_intent(
            intent, "Investigate the failure mode", criteria=["failure explained"],
            reason="new evidence changed the question", expected_revision=1,
            idempotency_key="revised-steering", now_ms=3400,
        )
        current_work = store.add_work(
            intent, "Current revision investigation", work_id="current-work",
            idempotency_key="revised-current-work", now_ms=3500,
        )
        store.start_attempt(
            intent, current_work["work_id"], attempt_id="current-attempt",
            idempotency_key="revised-current-attempt", now_ms=3600,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_revised_inspect",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })

    with tempfile.TemporaryDirectory(prefix="ozagia-detail-reopened-history-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent(
            "Review the current project state", criteria=["current state checked"],
            context_refs=["workspace:fixture"], project_ref="project:fixture",
            interpretation="read-only review", principal="fixture",
            conversation_ref="conversation:fixture", intent_id="history-inspect",
            idempotency_key="history-submit", now_ms=4000,
        )["intent_id"]
        first_revision = store.inspect(intent)["intent"]["revision_hash"]
        old_evidence = store.record_evidence(
            intent, evidence_id="shared-evidence", source="first-review",
            artifact_digest="sha256:" + "e" * 64, method="manual-review",
            coverage="src/old.rs", freshness="current",
            idempotency_key="history-old-evidence", now_ms=4100,
        )
        store.record_gate(
            intent, "old-review-gate", required=True, target="src/old.rs",
            action_digest="sha256:" + "f" * 64, expected_base="git:old",
            idempotency_key="history-old-gate", now_ms=4200,
        )
        store.record_decision(
            intent, "old-review-gate", "rejected", detail="old basis rejected",
            evidence_refs=[old_evidence["evidence_ref"]],
            idempotency_key="history-old-decision", now_ms=4300,
        )
        store.record_outcome(
            intent, status="partial", summary="prior revision remains historical",
            evidence_refs=[old_evidence["evidence_ref"]],
            idempotency_key="history-old-outcome", now_ms=4400,
        )
        store.revise_intent(
            intent, "Review the changed project state",
            criteria=["changed state checked"],
            reason="the reviewed base changed", expected_revision=1,
            idempotency_key="history-revision", now_ms=4500,
        )
        store.record_evidence(
            intent, evidence_id="shared-evidence", source="old-revision-check",
            artifact_digest="sha256:" + "e" * 64, method="manual-review",
            coverage="src/old.rs", freshness="stale",
            revision_hash=first_revision,
            idempotency_key="history-stale-evidence", now_ms=4600,
        )
        current_evidence = store.record_evidence(
            intent, evidence_id="current-evidence", source="current-review",
            artifact_digest="sha256:" + "1" * 64, method="test-run",
            coverage="src/current.rs", freshness="current",
            idempotency_key="history-current-evidence", now_ms=4700,
        )
        store.record_gate(
            intent, "current-review-gate", required=True,
            target="src/current.rs", action_digest="sha256:" + "2" * 64,
            expected_base="git:current", idempotency_key="history-current-gate",
            now_ms=4800,
        )
        store.record_decision(
            intent, "current-review-gate", "approved", detail="current basis approved",
            evidence_refs=[current_evidence["evidence_ref"]],
            idempotency_key="history-current-decision", now_ms=4900,
        )
        store.record_outcome(
            intent, status="partial", summary="current revision is still incomplete",
            evidence_refs=[current_evidence["evidence_ref"]],
            idempotency_key="history-current-outcome", now_ms=5000,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_reopened_competing_history_inspect",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })

    with tempfile.TemporaryDirectory(prefix="ozagia-detail-effect-history-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent(
            "Apply and reconcile one effect", criteria=["effect reconciled"],
            principal="fixture", conversation_ref="conversation:fixture",
            intent_id="effect-history-inspect", idempotency_key="effect-submit",
            now_ms=6000,
        )["intent_id"]
        work = store.add_work(
            intent, "Apply one change", work_id="effect-work",
            idempotency_key="effect-work-add", now_ms=6100,
        )
        attempt = store.start_attempt(
            intent, work["work_id"], attempt_id="effect-attempt",
            idempotency_key="effect-attempt-start", now_ms=6200,
        )
        revision_hash = store.inspect(intent)["intent"]["revision_hash"]
        common_effect = {
            "intent_id": intent,
            "attempt_id": attempt["attempt_id"],
            "effect_key": "effect-key",
            "target": "src/module.rs",
            "expected_base": "sha256:" + "3" * 64,
            "lease_generation": 1,
            "revision_hash": revision_hash,
        }
        store.record_effect(
            **common_effect, state_name="intended",
            observed_receipt={"action_digest": "sha256:" + "4" * 64},
            detail="effect intent recorded", idempotency_key="effect-intended",
            now_ms=6300,
        )
        store.record_effect(
            **common_effect, state_name="uncertain",
            observed_receipt={
                "action_digest": "sha256:" + "4" * 64,
                "observed_base": "sha256:" + "3" * 64,
                "new_hash": "sha256:" + "5" * 64,
            },
            evidence_refs=["recipient:receipt-unknown"],
            detail="effect acknowledgement was lost",
            idempotency_key="effect-uncertain", now_ms=6400,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_uncertain_effect_inspect",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })

    with tempfile.TemporaryDirectory(prefix="ozagia-detail-interruption-history-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent(
            "Stop a running task", criteria=["task stopped"], principal="fixture",
            conversation_ref="conversation:fixture",
            intent_id="interruption-history-inspect",
            idempotency_key="interruption-submit", now_ms=7000,
        )["intent_id"]
        work = store.add_work(
            intent, "Interrupt this task", work_id="interrupted-work",
            idempotency_key="interruption-work-add", now_ms=7100,
        )
        store.start_attempt(
            intent, work["work_id"], attempt_id="interrupted-attempt",
            idempotency_key="interruption-attempt-start", now_ms=7200,
        )
        store.interrupt_work(
            intent, work["work_id"], "operator_stop", reason="operator requested stop",
            idempotency_key="interruption-stop", now_ms=7300,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_interrupted_work_and_attempt_inspect",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })

    with tempfile.TemporaryDirectory(prefix="ozagia-detail-revocation-history-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent(
            "Stop work after project scope revocation",
            criteria=["revoked work stopped"], principal="fixture",
            conversation_ref="conversation:fixture",
            intent_id="revocation-interruption-history",
            idempotency_key="revocation-submit", now_ms=8000,
        )["intent_id"]
        link = store.link_project(
            intent, "project:revocation", link_id="revocation-link",
            idempotency_key="revocation-link", now_ms=8100,
        )
        store.grant_project_scope(
            intent, link["link_id"], ["read", "write"],
            idempotency_key="revocation-grant", now_ms=8200,
        )
        work = store.add_work(
            intent, "Read revoked project", work_id="revocation-work",
            project_ref="project:revocation", project_link_id=link["link_id"],
            idempotency_key="revocation-work-add", now_ms=8300,
        )
        store.start_attempt(
            intent, work["work_id"], attempt_id="revocation-attempt",
            idempotency_key="revocation-attempt-start", now_ms=8400,
        )
        revoked = store.revoke_project_scope(
            intent, link["link_id"], reason="scope withdrawn",
            idempotency_key="revocation-revoke", now_ms=8500,
        )
        store.interrupt_work(
            intent, work["work_id"], "revocation", reason="scope withdrawn",
            revocation_ref=revoked["record_id"],
            idempotency_key="revocation-interrupt", now_ms=8600,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_revoked_project_interruption_inspect",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })

    with tempfile.TemporaryDirectory(prefix="ozagia-detail-reconciled-backend-history-") as temp:
        root = Path(temp)
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent(
            "Reconcile a project effect before revoking scope",
            criteria=["effect resolved", "scope revoked"], principal="fixture",
            conversation_ref="conversation:fixture",
            intent_id="reconciled-backend-history",
            idempotency_key="reconciled-backend-submit", now_ms=9000,
        )["intent_id"]
        project_id = "project:reconciled-backend"
        link = store.link_project(
            intent, project_id, link_id="reconciled-backend-link",
            idempotency_key="reconciled-backend-link", now_ms=9100,
        )
        scope = store.grant_project_scope(
            intent, link["link_id"], ["read", "write"],
            idempotency_key="reconciled-backend-scope", now_ms=9200,
        )
        base_revision = hashlib.sha256(b"backend-base").hexdigest()
        mapping = store.bind_project_backend(
            intent, project_id, "reconciled-backend",
            "issues.json", base_revision,
            capabilities={"write": True},
            idempotency_key="reconciled-backend-map", now_ms=9300,
        )
        work = store.add_work(
            intent, "Write one project update", work_id="reconciled-backend-work",
            project_ref=project_id, project_link_id=link["link_id"],
            idempotency_key="reconciled-backend-work-add", now_ms=9400,
        )
        attempt = store.start_attempt(
            intent, work["work_id"], attempt_id="reconciled-backend-attempt",
            idempotency_key="reconciled-backend-attempt-start", now_ms=9500,
        )
        effect = prepare_backend_effect(
            store,
            BackendEffectRequest(
                intent, attempt["attempt_id"], mapping["mapping_id"],
                "issues.json", 1,
                {"operation": "replace_json", "document": {"state": "closed"}},
                "reconciled-backend-effect", link["link_id"],
                lease_generation=attempt["lease_generation"],
            ),
            now_ms=9550,
        )
        receipt = {
            **effect["record"]["payload"]["observed_receipt"],
            "expected_backend_revision": base_revision,
            "observed_backend_revision": base_revision,
            "new_backend_revision": None,
        }
        store.complete_backend_effect(
            intent, attempt["attempt_id"], effect["effect_key"],
            mapping["mapping_id"], mapping_revision=1,
            link_id=link["link_id"], scope_ref=scope["scope_ref"],
            scope_epoch=scope["epoch"], principal=f"local-user:{os.getuid()}",
            expected_backend_revision=base_revision, state_name="failed",
            observed_receipt=receipt, no_write=True,
            idempotency_key="reconciled-backend-terminal", now_ms=9600,
        )
        revoked = store.revoke_project_scope(
            intent, link["link_id"], reason="effect is resolved",
            idempotency_key="reconciled-backend-revoke", now_ms=9700,
        )
        store.interrupt_work(
            intent, work["work_id"], "revocation", reason="scope withdrawn",
            revocation_ref=revoked["record_id"],
            idempotency_key="reconciled-backend-interrupt", now_ms=9800,
        )
        page = store.inspect(intent)
        journal_bytes = Path(page["journal"]["path"]).read_text(encoding="utf-8")
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_reconciled_backend_before_revocation_inspect",
            "page": page,
            "expected": _build_view(page),
            "journal_bytes": journal_bytes,
            "history_expected": history_projection(page),
        })
    return cases


def refresh_fixture() -> None:
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    cases = materialized_cases()
    names = {case["name"] for case in cases}
    fixture["cases"] = [case for case in fixture["cases"] if case["name"] not in names]
    fixture["cases"].extend({
        "name": case["name"], "page": case["page"], "expected": case["expected"],
    } for case in cases)
    FIXTURE_PATH.write_text(json.dumps(fixture, indent=2, ensure_ascii=False) + "\n")
    HISTORY_FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FIXTURE_PATH.write_text(json.dumps({
        "schema": "ozagia.outcomes.history-fixtures.v1",
        "cases": [{
            "name": case["name"],
            "intent_id": case["page"]["intent"]["intent_id"],
            "journal_bytes": case["journal_bytes"],
            "expected": case["history_expected"],
        } for case in cases],
    }, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    refresh_fixture()
