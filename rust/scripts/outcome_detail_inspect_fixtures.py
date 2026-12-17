#!/usr/bin/env python3
"""Build deterministic detail cases from disposable OutcomeStore.inspect pages."""

import json
import tempfile
from pathlib import Path

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.view import _build_view

FIXTURE_PATH = (
    Path(__file__).parents[1]
    / "crates/ozagia-report/fixtures/outcome-detail/cases.json"
)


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
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_inspect_uncertain_attempt",
            "page": page,
            "expected": _build_view(page),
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
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_satisfied_inspect",
            "page": page,
            "expected": _build_view(page),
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
        page["journal"]["path"] = "<temporary-journal>"
        cases.append({
            "name": "materialized_revised_inspect",
            "page": page,
            "expected": _build_view(page),
        })
    return cases


def refresh_fixture() -> None:
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    cases = materialized_cases()
    names = {case["name"] for case in cases}
    fixture["cases"] = [case for case in fixture["cases"] if case["name"] not in names]
    fixture["cases"].extend(cases)
    FIXTURE_PATH.write_text(json.dumps(fixture, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    refresh_fixture()
