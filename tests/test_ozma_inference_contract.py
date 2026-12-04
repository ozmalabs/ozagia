from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ozagia.integrations.ozma.inference_contract import (
    ContractError,
    RESULT_SCHEMA,
    REQUEST_SCHEMA,
    replay_disposition,
    request_digest,
    validate_request,
    validate_result,
)

ROOT = Path(__file__).parents[1]
CONTRACT = ROOT / "docs/contracts/ozagia-ozma-inference-v1"
VECTORS = json.loads((CONTRACT / "conformance-vectors.json").read_text())


def _result(status: str, answer: str | None, evidence_refs: list[str]) -> dict:
    request = VECTORS["request"]
    return {
        "schema": RESULT_SCHEMA,
        "request_id": request["request_id"],
        "request_digest": request_digest(request),
        "view_digest": request["view"]["digest"],
        "status": status,
        "fulfillment_mode": "graph_only",
        "answer": answer,
        "evidence_refs": evidence_refs,
        "usage": {"model_calls": 0, "cost_microusd": 0, "elapsed_ms": 20},
    }


def test_shared_fixture_request_schema_digest_and_version() -> None:
    assert VECTORS["fixture_schema"] == "ozagia.ozma.inference.conformance.v1"
    assert VECTORS["contract_version"] == "1"
    assert VECTORS["request"]["schema"] == REQUEST_SCHEMA
    assert request_digest(VECTORS["request"]) == VECTORS["expected_request_digest"]
    assert validate_request(VECTORS["request"]) == VECTORS["request"]
    request_schema = json.loads((CONTRACT / "request.schema.json").read_text())
    result_schema = json.loads((CONTRACT / "result.schema.json").read_text())
    assert request_schema["properties"]["schema"]["const"] == REQUEST_SCHEMA
    assert result_schema["properties"]["schema"]["const"] == RESULT_SCHEMA
    assert request_schema["additionalProperties"] is False
    assert result_schema["additionalProperties"] is False


@pytest.mark.parametrize("name", ["complete", "partial", "denied", "unavailable"])
def test_shared_fixture_result_vectors(name: str) -> None:
    vector = VECTORS["results"][name]
    result = _result(vector["status"], vector["answer"], vector["evidence_refs"])
    assert validate_result(result, request=VECTORS["request"]) == result


@pytest.mark.parametrize("vector", VECTORS["invalid_requests"], ids=lambda v: v["name"])
def test_shared_fixture_rejects_forbidden_requests(vector: dict) -> None:
    request = copy.deepcopy(VECTORS["request"])
    target = request
    for key in vector["path"][:-1]:
        target = target[key]
    target[vector["path"][-1]] = vector["value"]
    with pytest.raises(ContractError, match=vector["expected_error"]):
        validate_request(request)


@pytest.mark.parametrize("vector", VECTORS["replay_vectors"], ids=lambda v: v["name"])
def test_shared_fixture_duplicate_and_replay_vectors(vector: dict) -> None:
    assert vector["request_id"] == VECTORS["request"]["request_id"]
    assert replay_disposition(vector["digest"], VECTORS["request"]) == vector["expected"]


def test_result_is_bound_to_request_and_zero_model_usage() -> None:
    result = _result("complete", "work-1 is queued.", ["work-1"])
    result["request_id"] = "req:other"
    with pytest.raises(ContractError, match="request_id"):
        validate_result(result, request=VECTORS["request"])
    result["request_id"] = VECTORS["request"]["request_id"]
    result["usage"]["model_calls"] = 1
    with pytest.raises(ContractError, match="reports model calls"):
        validate_result(result, request=VECTORS["request"])


def test_result_obeys_output_and_deadline_limits() -> None:
    result = _result("complete", "x" * 4097, [])
    with pytest.raises(ContractError, match="max_output_bytes"):
        validate_result(result, request=VECTORS["request"])
    result = _result("complete", "ok", [])
    result["usage"]["elapsed_ms"] = 4001
    with pytest.raises(ContractError, match="deadline"):
        validate_result(result, request=VECTORS["request"])


def test_request_freshness_is_explicit_and_checked_at_use() -> None:
    request = VECTORS["request"]
    assert validate_request(request, now_ms=1200) == request
    with pytest.raises(ContractError, match="stale at request validation"):
        validate_request(request, now_ms=1500)
    expired = copy.deepcopy(request)
    expired["deadline_ms"] = 1300
    with pytest.raises(ContractError, match="deadline has expired"):
        validate_request(expired, now_ms=1300)
    stale = copy.deepcopy(request)
    stale["freshness"]["snapshot_at_ms"] = 0
    with pytest.raises(ContractError, match="stale when the request was created"):
        validate_request(stale)
