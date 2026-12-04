from __future__ import annotations

from pathlib import Path

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.quota import admit_work
from ozagia.core.outcomes.records import inference_authorization_action_digest
from ozagia.core.outcomes.store import OutcomeStore


def _window(observed: int = 950) -> list[dict[str, object]]:
    return [{
        "window_id": "tokens-daily", "starts_at_ms": 0,
        "ends_at_ms": 10_000, "limit_units": 2_000,
        "consumed_units": 0, "uncertainty_units": 0,
        "settled_units_included": 0, "observed_at_ms": observed,
        "source_ref": "reading:tokens", "unit": "tokens", "mode": "hard",
        "enforcement": "local_admission",
    }]


def _running_fallback_world(root: Path):
    store = OutcomeStore(root, clock=lambda: 1000)
    intent = store.submit_intent("Produce a bounded analysis",
                                 intent_id="intent-inference")["intent_id"]
    work = store.add_work(intent, "Analyze the authorized input",
                          work_id="work-inference")["work_id"]
    admit_work(store, intent, work, "quota-first", 400, unit="tokens",
               windows=_window(), required_window_ids=["tokens-daily"],
               now_ms=1000)
    first = store.start_attempt(intent, work, attempt_id="attempt-first",
                                quota_reservation_id="quota-first",
                                now_ms=1000)
    store.finish_attempt(intent, first["attempt_id"], "failed", now_ms=1000)
    store.retry_work(intent, work, now_ms=1000)
    admit_work(store, intent, work, "quota-fallback", 400, unit="tokens",
               windows=_window(), required_window_ids=["tokens-daily"],
               now_ms=1000)
    second = store.start_attempt(intent, work, attempt_id="attempt-fallback",
                                 quota_reservation_id="quota-fallback",
                                 now_ms=1000)
    state = store.materialize()
    revision = state.intent(intent).revision_hash
    input_digest = "a" * 64
    model = "qwen3.8-27b"
    endpoint = "local:hyperqwen"
    action = inference_authorization_action_digest(
        intent, revision, second["attempt_id"], "attempt-first", model,
        endpoint, input_digest, 100, 300, 30_000, "quota-fallback", None,
        None)
    store.record_gate(intent, "inference-gate", action_digest=action,
                      required=True, revision_hash=revision, now_ms=1000)
    decision = store.record_decision(
        intent, "inference-gate", "approved", revision_hash=revision,
        action_digest=action, now_ms=1000)
    return store, intent, second["attempt_id"], decision["decision_ref"], action


def _authorize(store: OutcomeStore, intent: str, attempt: str,
               decision_ref: str, *, action_digest: str | None = None):
    return store.authorize_inference_fallback(
        intent, attempt_id=attempt, failed_attempt_id="attempt-first",
        gate_id="inference-gate", decision_ref=decision_ref,
        model_ref="qwen3.8-27b", endpoint_ref="local:hyperqwen",
        input_digest="a" * 64, max_input_tokens=100,
        max_output_tokens=300, max_duration_ms=30_000,
        quota_reservation_id="quota-fallback",
        now_ms=1000)


def test_gate_approved_exact_fallback_auth_request_and_receipt_replay(
        tmp_path: Path) -> None:
    store, intent, attempt, decision, action = _running_fallback_world(tmp_path)
    authorized = _authorize(store, intent, attempt, decision)
    auth_id = authorized["authorization_id"]
    request = store.start_inference_request(
        intent, auth_id, request_id="request-1", now_ms=1000)
    receipt = store.record_inference_receipt(
        intent, auth_id, status="complete", output_digest="b" * 64,
        tokens_used=250, http_status=200, now_ms=1000)

    reopened = OutcomeStore(tmp_path, clock=lambda: 1000).materialize()
    assert reopened.inference_authorizations[auth_id].payload["action_digest"] == action
    assert reopened.inference_requests[auth_id].payload["request_id"] == "request-1"
    assert reopened.inference_receipts[auth_id].payload["output_digest"] == "b" * 64
    assert request["record_id"] and receipt["record_id"]
    assert reopened.attempts[attempt].state == "running"
    assert reopened.evidence == {}  # model receipt is not validation evidence


def test_one_request_and_one_receipt_per_authorization(tmp_path: Path) -> None:
    store, intent, attempt, decision, _ = _running_fallback_world(tmp_path)
    auth_id = _authorize(store, intent, attempt, decision)["authorization_id"]
    store.start_inference_request(intent, auth_id, request_id="once", now_ms=1000)
    with pytest.raises(OutcomeConflictError, match="already has a request"):
        store.start_inference_request(intent, auth_id, request_id="twice", now_ms=1000)
    store.record_inference_receipt(intent, auth_id, status="uncertain",
                                   tokens_used=0, now_ms=1000)
    with pytest.raises(OutcomeConflictError, match="already has a receipt"):
        store.record_inference_receipt(
            intent, auth_id, status="complete", output_digest="b" * 64,
            tokens_used=1, http_status=200, now_ms=1000)


def test_authorization_requires_approved_exact_gate_and_failed_attempt(
        tmp_path: Path) -> None:
    store, intent, attempt, decision, _ = _running_fallback_world(tmp_path)
    state = store.materialize()
    store.record_decision(intent, "inference-gate", "rejected",
                          revision_hash=state.intent(intent).revision_hash,
                          now_ms=1000)
    with pytest.raises(OutcomeStaleError, match="latest gate decision"):
        _authorize(store, intent, attempt, decision)


def test_receipt_cannot_claim_success_without_digest_or_over_budget(
        tmp_path: Path) -> None:
    store, intent, attempt, decision, _ = _running_fallback_world(tmp_path)
    auth_id = _authorize(store, intent, attempt, decision)["authorization_id"]
    store.start_inference_request(intent, auth_id, request_id="request-1",
                                  now_ms=1000)
    with pytest.raises(OutcomeValidationError, match="output digest"):
        store.record_inference_receipt(
            intent, auth_id, status="complete", tokens_used=1,
            http_status=200, now_ms=1000)


def test_fallback_authorization_rejects_wrong_gate_digest(tmp_path: Path) -> None:
    store, intent, attempt, decision, _ = _running_fallback_world(tmp_path)
    with pytest.raises(OutcomeStaleError, match="approved inference action digest"):
        store.authorize_inference_fallback(
            intent, attempt_id=attempt, failed_attempt_id="attempt-first",
            gate_id="inference-gate", decision_ref=decision,
            model_ref="wrong-model", endpoint_ref="local:hyperqwen",
            input_digest="a" * 64, max_input_tokens=100,
            max_output_tokens=300, max_duration_ms=30_000,
            quota_reservation_id="quota-fallback", now_ms=1000)
