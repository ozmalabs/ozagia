"""Deterministic scoring for a caller-supplied held-out expertise comparison.

This module never runs a model or chooses cases. It accepts paired, independently
verified case outcomes so a future experiment can be scored consistently.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from ozagia.core import contracts as C

from . import records as R
from .errors import (
    OutcomeError,
    OutcomeIntegrityError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)

_EXPECTED = frozenset({"verified", "escalation_required"})
_OBSERVED = frozenset({"verified", "escalated", "failed"})
_ARMS = frozenset({"baseline", "with_expertise"})
_MAX_CASES = 10_000
_MAX_METRIC = 10**12
SOURCE_EVIDENCE = "expertise.held_out_source"
COMPARISON_EVIDENCE = "expertise.held_out_comparison"
SOURCE_SCHEMA = "ozagia.outcomes.expertise_held_out_source.v1"
COMPARISON_SCHEMA = "ozagia.outcomes.expertise_held_out_comparison.v1"
SOURCE_METHOD = "held_out_case_evidence_v1"
COMPARISON_METHOD = "paired_descriptive_v3"
PUBLISHER_REF_PREFIX = "expertise-publisher-ed25519-sha256:"
PACKAGE_REF_PREFIX = "expertise-package-sha256:"
MAX_JOURNALED_CASES = 4


def score_held_out_comparison(
    cases: Sequence[Mapping[str, Any]],
    *,
    expertise_authoring_ms: int = 0,
    expertise_review_ms: int = 0,
    expertise_maintenance_ms: int = 0,
    expertise_authoring_cost_microusd: int | None = None,
    expertise_review_cost_microusd: int | None = None,
    expertise_maintenance_cost_microusd: int | None = None,
) -> dict[str, Any]:
    """Score paired held-out runs; caller supplies all independent evidence.

    Each case has ``case_id``, ``held_out=True``, an independently established
    ``expected`` value (``verified`` or ``escalation_required``), and two arm
    mappings. Each arm has ``observed`` (``verified``, ``escalated`` or
    ``failed``), ``duration_ms``, ``cost_microusd`` (or ``None`` when unmetered)
    and a nonempty
    ``evidence_ref``. Expertise preparation overhead is reported separately
    and amortized over the supplied paired cases for the with-expertise arm.
    This is a descriptive fixture, not a causal estimate or significance test.
    Per-verified-outcome duration/cost includes all supplied case execution
    plus the expertise preparation overhead, divided by the number of cases
    whose independently expected outcome was verified and was observed as
    verified. It is ``None`` when there are no such cases.
    """
    if (not isinstance(cases, Sequence) or isinstance(cases, (str, bytes))
            or not cases or len(cases) > _MAX_CASES):
        raise OutcomeValidationError("cases must be a nonempty bounded sequence")
    overhead = {
        "duration_ms": _metrics((expertise_authoring_ms, expertise_review_ms,
                                  expertise_maintenance_ms), "expertise time"),
        "cost_microusd": _optional_metrics((expertise_authoring_cost_microusd,
                                             expertise_review_cost_microusd,
                                             expertise_maintenance_cost_microusd),
                                            "expertise cost"),
    }
    normalized = []
    seen: set[str] = set()
    for index, item in enumerate(cases):
        if not isinstance(item, Mapping):
            raise OutcomeValidationError(f"case {index} must be an object")
        case_id = _text(item.get("case_id"), f"case {index} case_id")
        if case_id in seen:
            raise OutcomeValidationError("case_id values must be unique")
        seen.add(case_id)
        if item.get("held_out") is not True:
            raise OutcomeValidationError("all comparison cases must be held out")
        expected = item.get("expected")
        if not isinstance(expected, str) or expected not in _EXPECTED:
            raise OutcomeValidationError(f"case {case_id!r} expected value is invalid")
        expected_evidence_ref = _text(
            item.get("expected_evidence_ref"),
            f"case {case_id!r} expected_evidence_ref")
        arms = item.get("arms")
        if not isinstance(arms, Mapping) or set(arms) != _ARMS:
            raise OutcomeValidationError(
                f"case {case_id!r} must provide baseline and with_expertise arms")
        row = {"case_id": case_id, "expected": expected,
               "expected_evidence_ref": expected_evidence_ref, "arms": {}}
        for arm_name in sorted(_ARMS):
            arm = arms[arm_name]
            if not isinstance(arm, Mapping):
                raise OutcomeValidationError(f"case {case_id!r} arm must be an object")
            observed = arm.get("observed")
            if not isinstance(observed, str) or observed not in _OBSERVED:
                raise OutcomeValidationError(f"case {case_id!r} observed value is invalid")
            evidence_ref = _text(arm.get("evidence_ref"), "evidence_ref")
            row["arms"][arm_name] = {
                "observed": observed,
                "duration_ms": _metric(arm.get("duration_ms"), "duration_ms"),
                "cost_microusd": _optional_metric(
                    arm.get("cost_microusd"), "cost_microusd"),
                "evidence_ref": evidence_ref,
            }
        normalized.append(row)

    arm_results = {}
    for arm_name in sorted(_ARMS):
        runs = [row["arms"][arm_name] for row in normalized]
        correct = sum(_is_correct(row["expected"], run["observed"])
                      for row, run in zip(normalized, runs))
        verified = sum(run["observed"] == "verified" for run in runs)
        escalated = sum(run["observed"] == "escalated" for run in runs)
        duration = sum(run["duration_ms"] for run in runs)
        run_costs = [run["cost_microusd"] for run in runs]
        cost = (sum(run_costs) if all(value is not None for value in run_costs)
                else None)
        if arm_name == "with_expertise":
            duration += overhead["duration_ms"]
            if cost is not None and overhead["cost_microusd"] is not None:
                cost += overhead["cost_microusd"]
            else:
                cost = None
        verified_cases = sum(
            row["expected"] == "verified" and run["observed"] == "verified"
            for row, run in zip(normalized, runs))
        arm_results[arm_name] = {
            "cases": len(runs), "correct_expected_outcome": correct,
            "verified": verified, "escalated": escalated,
            "execution_duration_ms": sum(run["duration_ms"] for run in runs),
            "execution_cost_microusd": (
                sum(run_costs) if all(value is not None for value in run_costs)
                else None),
            "total_duration_including_expertise_overhead_ms": duration,
            "total_cost_including_expertise_overhead_microusd": cost,
            "verified_outcome_cases": verified_cases,
            "total_duration_per_verified_outcome_ms": (
                duration // verified_cases if verified_cases else None),
            "total_cost_per_verified_outcome_microusd": (
                cost // verified_cases if cost is not None and verified_cases
                else None),
            "evidence_refs": [run["evidence_ref"] for run in runs],
        }
    paired_correctness = {
        "both_correct": 0,
        "baseline_only_correct": 0,
        "with_expertise_only_correct": 0,
        "neither_correct": 0,
    }
    paired_duration_deltas = []
    paired_cost_deltas = []
    paired_case_results = []
    for row in normalized:
        baseline = row["arms"]["baseline"]
        expertise = row["arms"]["with_expertise"]
        baseline_correct = _is_correct(row["expected"], baseline["observed"])
        expertise_correct = _is_correct(row["expected"], expertise["observed"])
        if baseline_correct and expertise_correct:
            paired_correctness["both_correct"] += 1
        elif baseline_correct:
            paired_correctness["baseline_only_correct"] += 1
        elif expertise_correct:
            paired_correctness["with_expertise_only_correct"] += 1
        else:
            paired_correctness["neither_correct"] += 1
        paired_duration_deltas.append(
            expertise["duration_ms"] - baseline["duration_ms"])
        if (baseline["cost_microusd"] is not None
                and expertise["cost_microusd"] is not None):
            paired_cost_deltas.append(
                expertise["cost_microusd"] - baseline["cost_microusd"])
            cost_delta = expertise["cost_microusd"] - baseline["cost_microusd"]
        else:
            cost_delta = None
        paired_case_results.append({
            "case_id": row["case_id"],
            "expected": row["expected"],
            "expected_evidence_ref": row["expected_evidence_ref"],
            "baseline": {
                "observed": baseline["observed"],
                "correct": baseline_correct,
                "duration_ms": baseline["duration_ms"],
                "cost_microusd": baseline["cost_microusd"],
                "evidence_ref": baseline["evidence_ref"],
            },
            "with_expertise": {
                "observed": expertise["observed"],
                "correct": expertise_correct,
                "duration_ms": expertise["duration_ms"],
                "cost_microusd": expertise["cost_microusd"],
                "evidence_ref": expertise["evidence_ref"],
            },
            "duration_delta_ms": expertise["duration_ms"] - baseline["duration_ms"],
            "cost_delta_microusd": cost_delta,
        })
    return {
        "schema": "ozagia.outcomes.expertise_held_out_comparison.v3",
        "method": "paired_descriptive_comparison_v3",
        "case_count": len(normalized),
        "escalation_required_cases": sum(
            row["expected"] == "escalation_required" for row in normalized),
        "expertise_overhead": overhead,
        "arms": arm_results,
        "paired": {
            "correctness_cases": paired_correctness,
            "cases": paired_case_results,
            "execution_duration_delta_ms_by_case": paired_duration_deltas,
            "execution_cost_delta_microusd_by_case": (
                paired_cost_deltas if len(paired_cost_deltas) == len(normalized)
                else None),
            "interpretation": (
                "Per-case with-expertise minus baseline differences; negative "
                "duration/cost means lower observed use. Expertise setup overhead "
                "is excluded here and included in the with-expertise arm totals."),
        },
        "delta_with_expertise_minus_baseline": {
            "correct_expected_outcome": (
                arm_results["with_expertise"]["correct_expected_outcome"]
                - arm_results["baseline"]["correct_expected_outcome"]),
            "total_duration_ms": (
                arm_results["with_expertise"]["total_duration_including_expertise_overhead_ms"]
                - arm_results["baseline"]["total_duration_including_expertise_overhead_ms"]),
            "total_cost_microusd": _delta_cost(
                arm_results["with_expertise"]["total_cost_including_expertise_overhead_microusd"],
                arm_results["baseline"]["total_cost_including_expertise_overhead_microusd"]),
        },
        "interpretation_limit": (
            "descriptive paired results only; case selection, independent expected "
            "outcomes, evidence quality, assignment and causal inference are not validated"),
    }


def record_held_out_case_evidence(
    store: Any,
    intent_id: str,
    *,
    case_id: str,
    role: str,
    artifact_digest: str,
    refs: Sequence[str],
    expected: str | None = None,
    observed: str | None = None,
    duration_ms: int | None = None,
    cost_microusd: int | None = None,
    package_sha256: str | None = None,
    expertise_id: str | None = None,
    expertise_version: int | None = None,
    expertise_definition_ref: str | None = None,
    actor: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Record compact, revision-bound evidence for a held-out comparison arm.

    The referenced artifact remains caller-supplied and its authority is not
    authenticated here. This helper gives it a typed journal shape so a later
    package-bound comparison can resolve and replay-check the exact evidence.
    """
    intent = R.identifier(intent_id, "intent_id")
    case = R.identifier(case_id, "case_id")
    role_value = R.text(role, "role", limit=32)
    if role_value not in {"expected", "baseline", "with_expertise"}:
        raise OutcomeValidationError("role must be expected, baseline or with_expertise")
    artifact = R.ref(artifact_digest, "artifact_digest")
    if (not isinstance(artifact, str) or not artifact.startswith("sha256:")
            or len(artifact) != 71
            or any(char not in "0123456789abcdef" for char in artifact[7:])):
        raise OutcomeValidationError(
            "artifact_digest must be a sha256:<hex> reference")
    references = R.ref_list(refs, "refs")
    if not references:
        raise OutcomeValidationError("held-out source evidence requires source refs")

    detail: dict[str, Any] = {
        "schema": SOURCE_SCHEMA,
        "case_id": case,
        "role": role_value,
    }
    if role_value == "expected":
        if expected not in _EXPECTED:
            raise OutcomeValidationError("expected must be verified or escalation_required")
        detail.update({"held_out": True, "expected": expected})
    else:
        if observed not in _OBSERVED:
            raise OutcomeValidationError("observed must be verified, escalated or failed")
        detail.update({
            "observed": observed,
            "duration_ms": _metric(duration_ms, "duration_ms"),
            "cost_microusd": _optional_metric(cost_microusd, "cost_microusd"),
        })
        if role_value == "with_expertise":
            digest = R._hash(package_sha256, "package_sha256")
            detail.update({
                "package_sha256": digest,
                "expertise_id": R.identifier(expertise_id, "expertise_id"),
                "expertise_version": R.integer(
                    expertise_version, "expertise_version", minimum=1),
                "expertise_definition_ref": R.ref(
                    expertise_definition_ref, "expertise_definition_ref"),
            })
        elif any(value is not None for value in (
                package_sha256, expertise_id, expertise_version,
                expertise_definition_ref)):
            raise OutcomeValidationError(
                "baseline evidence cannot pin expertise package fields")

    encoded = C.canonical_json(detail)
    result = store.record_evidence(
        intent, source=SOURCE_EVIDENCE, artifact_digest=artifact,
        method=SOURCE_METHOD, coverage=role_value, freshness="current",
        refs=references, detail=encoded,
        revision_hash=store.materialize().intent(intent).revision_hash,
        require_current_revision=True, actor=actor,
        idempotency_key=idempotency_key)
    return result


def record_fetched_package_comparison(
    store: Any,
    intent_id: str,
    *,
    package_sha256: str,
    expertise_id: str,
    expertise_version: int,
    cases: Sequence[Mapping[str, Any]],
    expertise_authoring_ms: int = 0,
    expertise_review_ms: int = 0,
    expertise_maintenance_ms: int = 0,
    expertise_authoring_cost_microusd: int | None = None,
    expertise_review_cost_microusd: int | None = None,
    expertise_maintenance_cost_microusd: int | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Score an exact signed import and journal replayable evidence for it.

    Each case names three prior ``record_held_out_case_evidence`` records;
    expected values and arm metrics are derived from those records. The signed
    package import must still be inactive. This is descriptive evidence, not
    authentication of the cited source artifacts, a model run, or approval to
    activate the imported version.
    """
    intent = R.identifier(intent_id, "intent_id")
    package_digest = R._hash(package_sha256, "package_sha256")
    identifier = R.identifier(expertise_id, "expertise_id")
    version = R.integer(expertise_version, "expertise_version", minimum=1)
    if (not isinstance(cases, Sequence) or isinstance(cases, (str, bytes))
            or not 1 <= len(cases) <= MAX_JOURNALED_CASES):
        raise OutcomeValidationError(
            f"cases must contain 1..{MAX_JOURNALED_CASES} bounded entries")
    overhead = {
        "authoring_ms": _metric(expertise_authoring_ms, "expertise_authoring_ms"),
        "review_ms": _metric(expertise_review_ms, "expertise_review_ms"),
        "maintenance_ms": _metric(
            expertise_maintenance_ms, "expertise_maintenance_ms"),
        "authoring_cost_microusd": _optional_metric(
            expertise_authoring_cost_microusd,
            "expertise_authoring_cost_microusd"),
        "review_cost_microusd": _optional_metric(
            expertise_review_cost_microusd,
            "expertise_review_cost_microusd"),
        "maintenance_cost_microusd": _optional_metric(
            expertise_maintenance_cost_microusd,
            "expertise_maintenance_cost_microusd"),
    }
    refs = []
    seen_cases: set[str] = set()
    seen_sources: set[str] = set()
    case_refs = []
    for index, raw in enumerate(cases):
        if not isinstance(raw, Mapping) or set(raw) != {
                "case_id", "expected_evidence_ref", "baseline_evidence_ref",
                "with_expertise_evidence_ref"}:
            raise OutcomeValidationError(f"case {index} reference fields are invalid")
        case_id = R.identifier(raw.get("case_id"), f"case {index} case_id")
        if case_id in seen_cases:
            raise OutcomeValidationError("case IDs must be unique")
        seen_cases.add(case_id)
        row = {"case_id": case_id}
        for role, field in (
                ("expected", "expected_evidence_ref"),
                ("baseline", "baseline_evidence_ref"),
                ("with_expertise", "with_expertise_evidence_ref")):
            reference = R.ref(raw.get(field), field)
            if reference in seen_sources:
                raise OutcomeValidationError(
                    "each held-out case source must have a unique evidence ref")
            seen_sources.add(reference)
            row[f"{role}_evidence_ref"] = reference
            refs.append(reference)
        case_refs.append(row)

    state = store.materialize()
    current_revision = state.intent(intent).revision_hash
    definition = state.expertise_definitions.get((intent, identifier, version))
    if definition is None:
        raise OutcomeNotFoundError("imported expertise definition does not exist")
    package_ref = f"{PACKAGE_REF_PREFIX}{package_digest}"
    provenance = definition.payload.get("provenance_refs", [])
    publisher_refs = [item for item in provenance
                      if isinstance(item, str)
                      and item.startswith(PUBLISHER_REF_PREFIX)]
    if package_ref not in provenance or len(publisher_refs) != 1:
        raise OutcomeStaleError(
            "evaluation requires this exact signed package import")
    activation = state.expertise_activation_latest.get((intent, identifier, version))
    if (activation is not None
            and activation.payload.get("action") == "activate"
            and activation.payload.get("revision_hash") == current_revision):
        raise OutcomeTransitionError(
            "evaluation does not activate or replace the existing approval gate")
    detail = {
        "schema": COMPARISON_SCHEMA,
        "package_sha256": package_digest,
        "expertise_id": identifier,
        "expertise_version": version,
        "expertise_content_sha256": definition.payload["content_sha256"],
        "definition_ref": definition.record_id,
        "publisher_key_ref": publisher_refs[0],
        "cases": case_refs,
        "overhead": overhead,
    }
    detail_text = C.canonical_json(detail)
    R.detail_text(detail_text, "comparison detail")
    input_digest = hashlib.sha256(detail_text.encode("utf-8")).hexdigest()
    evidence_refs = [package_ref, definition.record_id, publisher_refs[0],
                     *refs]
    # Validate exactly the same representation that replay will read before
    # appending it. This avoids writing a record that cannot be replayed.
    score = _replay_comparison(
        state, intent, current_revision, detail, evidence_refs,
        replay=False)
    evidence = store.record_evidence(
        intent, source=COMPARISON_EVIDENCE,
        artifact_digest=f"sha256:{input_digest}",
        method=COMPARISON_METHOD,
        coverage=f"{len(case_refs)} held-out case(s)", freshness="current",
        refs=evidence_refs, detail=detail_text,
        revision_hash=current_revision, require_current_revision=True,
        actor=actor, idempotency_key=f"expertise-eval:{input_digest}")
    return {
        "schema": COMPARISON_SCHEMA,
        "intent_id": intent,
        "evidence_ref": evidence["evidence_ref"],
        "package_sha256": package_digest,
        "expertise_id": identifier,
        "expertise_version": version,
        "active": False,
        "duplicate": evidence["duplicate"],
        "score": score,
    }


def project_fetched_package_comparisons(
    store: Any, intent_id: str,
) -> list[dict[str, Any]]:
    """Return replay-validated held-out scores linked to signed imports."""
    intent = R.identifier(intent_id, "intent_id")
    state = store.materialize()
    projected = []
    for record_id, evidence in sorted(
            state.evidence.items(), key=lambda item: item[1].seq):
        if evidence.intent_id != intent or evidence.payload.get("source") != COMPARISON_EVIDENCE:
            continue
        detail = _parse_comparison_detail(evidence.payload.get("detail"), replay=True)
        score = _replay_comparison(
            state, intent, evidence.payload["revision_hash"], detail,
            evidence.payload["refs"], replay=True, historical=True)
        projected.append({
            "evidence_ref": record_id,
            "revision_hash": evidence.payload["revision_hash"],
            "package_sha256": detail["package_sha256"],
            "expertise_id": detail["expertise_id"],
            "expertise_version": detail["expertise_version"],
            "active_at_evaluation": False,
            "score": score,
        })
    return projected


def validate_expertise_evidence_record(
    state: Any, record: Any, payload: Mapping[str, Any],
) -> None:
    """Apply replay-specific validation for typed held-out evidence records."""
    source = payload.get("source")
    if source not in {SOURCE_EVIDENCE, COMPARISON_EVIDENCE}:
        return
    try:
        revision = payload.get("revision_hash")
        if state.intent(record.intent_id).revision_hash != revision:
            raise OutcomeIntegrityError(
                "held-out expertise evidence must target the current revision")
        if source == SOURCE_EVIDENCE:
            _validate_source_payload(payload, replay=True)
            return
        detail = _parse_comparison_detail(payload.get("detail"), replay=True)
        expected_digest = hashlib.sha256(
            C.canonical_json(detail).encode("utf-8")).hexdigest()
        if payload.get("artifact_digest") != f"sha256:{expected_digest}":
            raise OutcomeIntegrityError(
                "held-out comparison detail digest does not match its evidence")
        _replay_comparison(
            state, record.intent_id, revision, detail,
            payload.get("refs"), replay=True)
    except OutcomeIntegrityError:
        raise
    except OutcomeError as exc:
        raise OutcomeIntegrityError(
            "held-out expertise evidence failed replay validation") from exc


def _parse_source_payload(payload: Mapping[str, Any], *, replay: bool) -> dict[str, Any]:
    value = _json_detail(payload.get("detail"), "source evidence", replay=replay)
    role = value.get("role")
    common = {"schema", "case_id", "role"}
    allowed = {
        "expected": common | {"held_out", "expected"},
        "baseline": common | {"observed", "duration_ms", "cost_microusd"},
        "with_expertise": common | {
            "observed", "duration_ms", "cost_microusd", "package_sha256",
            "expertise_id", "expertise_version", "expertise_definition_ref"},
    }
    if (not isinstance(role, str) or role not in allowed
            or set(value) != allowed[role]
            or value.get("schema") != SOURCE_SCHEMA):
        _invalid(replay, "held-out source evidence fields are invalid")
    if (payload.get("source") != SOURCE_EVIDENCE
            or payload.get("method") != SOURCE_METHOD
            or payload.get("coverage") != role
            or payload.get("freshness") != "current"
            or not payload.get("artifact_digest")
            or not payload.get("refs")):
        _invalid(replay, "held-out source evidence metadata is invalid")
    R.identifier(value.get("case_id"), "case_id")
    if role == "expected":
        if value.get("held_out") is not True or value.get("expected") not in _EXPECTED:
            _invalid(replay, "held-out expected outcome is invalid")
    else:
        if value.get("observed") not in _OBSERVED:
            _invalid(replay, "held-out observed outcome is invalid")
        _metric(value.get("duration_ms"), "duration_ms")
        _optional_metric(value.get("cost_microusd"), "cost_microusd")
        if role == "with_expertise":
            R._hash(value.get("package_sha256"), "package_sha256")
            R.identifier(value.get("expertise_id"), "expertise_id")
            R.integer(value.get("expertise_version"), "expertise_version", minimum=1)
            R.ref(value.get("expertise_definition_ref"), "expertise_definition_ref")
    return value


def _validate_source_payload(payload: Mapping[str, Any], *, replay: bool) -> None:
    _parse_source_payload(payload, replay=replay)


def _parse_comparison_detail(value: Any, *, replay: bool) -> dict[str, Any]:
    detail = _json_detail(value, "comparison detail", replay=replay)
    if set(detail) != {
            "schema", "package_sha256", "expertise_id", "expertise_version",
            "expertise_content_sha256", "definition_ref", "publisher_key_ref",
            "cases", "overhead"} or detail.get("schema") != COMPARISON_SCHEMA:
        _invalid(replay, "held-out comparison detail fields are invalid")
    R._hash(detail.get("package_sha256"), "package_sha256")
    R.identifier(detail.get("expertise_id"), "expertise_id")
    R.integer(detail.get("expertise_version"), "expertise_version", minimum=1)
    R._hash(detail.get("expertise_content_sha256"), "expertise_content_sha256")
    R.ref(detail.get("definition_ref"), "definition_ref")
    publisher = R.ref(detail.get("publisher_key_ref"), "publisher_key_ref")
    if not publisher.startswith(PUBLISHER_REF_PREFIX):
        _invalid(replay, "held-out evaluation lacks its signed publisher pin")
    cases = detail.get("cases")
    if (not isinstance(cases, list)
            or not 1 <= len(cases) <= MAX_JOURNALED_CASES):
        _invalid(replay, "held-out evaluation case count is invalid")
    overhead = detail.get("overhead")
    if not isinstance(overhead, Mapping) or set(overhead) != {
            "authoring_ms", "review_ms", "maintenance_ms",
            "authoring_cost_microusd", "review_cost_microusd",
            "maintenance_cost_microusd"}:
        _invalid(replay, "held-out expertise overhead is invalid")
    for name in ("authoring_ms", "review_ms", "maintenance_ms"):
        _metric(overhead[name], name)
    for name in ("authoring_cost_microusd", "review_cost_microusd",
                 "maintenance_cost_microusd"):
        _optional_metric(overhead[name], name)
    return detail


def _replay_comparison(
    state: Any,
    intent_id: str,
    revision_hash: str,
    detail: Mapping[str, Any],
    evidence_refs: Any,
    *,
    replay: bool,
    historical: bool = False,
) -> dict[str, Any]:
    intent = state.intent(intent_id)
    if historical:
        try:
            state.revision(intent_id, revision_hash)
        except OutcomeNotFoundError:
            _invalid(replay, "held-out comparison revision is unknown")
    elif intent.revision_hash != revision_hash:
        _invalid(replay, "held-out comparison revision is stale")
    identifier = detail["expertise_id"]
    version = detail["expertise_version"]
    definition = state.expertise_definitions.get((intent_id, identifier, version))
    if (definition is None or definition.record_id != detail["definition_ref"]
            or definition.payload.get("content_sha256")
            != detail["expertise_content_sha256"]):
        _invalid(replay, "held-out comparison definition pin is invalid")
    package_ref = f"{PACKAGE_REF_PREFIX}{detail['package_sha256']}"
    publisher_ref = detail["publisher_key_ref"]
    provenance = definition.payload.get("provenance_refs", [])
    publisher_refs = [item for item in provenance
                      if isinstance(item, str)
                      and item.startswith(PUBLISHER_REF_PREFIX)]
    if package_ref not in provenance or publisher_refs != [publisher_ref]:
        _invalid(replay, "held-out comparison does not match a signed package import")
    activation = state.expertise_activation_latest.get(
        (intent_id, identifier, version))
    if (not historical and activation is not None
            and activation.payload.get("action") == "activate"
            and activation.payload.get("revision_hash") == revision_hash):
        _invalid(replay, "held-out comparison was recorded after activation")

    expected_refs = {package_ref, detail["definition_ref"], publisher_ref}
    score_cases = []
    case_ids: set[str] = set()
    source_refs: set[str] = set()
    for index, case_ref in enumerate(detail["cases"]):
        if not isinstance(case_ref, Mapping) or set(case_ref) != {
                "case_id", "expected_evidence_ref", "baseline_evidence_ref",
                "with_expertise_evidence_ref"}:
            _invalid(replay, f"held-out case {index} refs are invalid")
        case_id = R.identifier(case_ref.get("case_id"), "case_id")
        if case_id in case_ids:
            _invalid(replay, "held-out case IDs are not unique")
        case_ids.add(case_id)
        values = {}
        for role in ("expected", "baseline", "with_expertise"):
            field = f"{role}_evidence_ref"
            source_ref = R.ref(case_ref.get(field), field)
            if source_ref in source_refs:
                _invalid(replay, "held-out source evidence refs are not unique")
            source_refs.add(source_ref)
            expected_refs.add(source_ref)
            item = state.evidence.get(source_ref)
            if item is None or item.intent_id != intent_id:
                _invalid(replay, "held-out source evidence ref is missing or cross-intent")
            payload = item.payload
            if payload.get("revision_hash") != revision_hash:
                _invalid(replay, "held-out source evidence revision is stale")
            if payload.get("source") != SOURCE_EVIDENCE:
                _invalid(replay, "held-out source evidence kind is invalid")
            source = _parse_source_payload(payload, replay=replay)
            if source.get("case_id") != case_id or source.get("role") != role:
                _invalid(replay, "held-out source evidence role or case does not match")
            values[role] = source
        expertise = values["with_expertise"]
        if (expertise.get("package_sha256") != detail["package_sha256"]
                or expertise.get("expertise_id") != identifier
                or expertise.get("expertise_version") != version
                or expertise.get("expertise_definition_ref") != detail["definition_ref"]):
            _invalid(replay, "with-expertise evidence is not bound to the signed import")
        baseline = values["baseline"]
        scored = {
            "case_id": case_id,
            "held_out": True,
            "expected": values["expected"]["expected"],
            "expected_evidence_ref": case_ref["expected_evidence_ref"],
            "arms": {
                "baseline": {
                    "observed": baseline["observed"],
                    "duration_ms": baseline["duration_ms"],
                    "cost_microusd": baseline["cost_microusd"],
                    "evidence_ref": case_ref["baseline_evidence_ref"],
                },
                "with_expertise": {
                    "observed": expertise["observed"],
                    "duration_ms": expertise["duration_ms"],
                    "cost_microusd": expertise["cost_microusd"],
                    "evidence_ref": case_ref["with_expertise_evidence_ref"],
                },
            },
        }
        score_cases.append(scored)
    normalized_refs = R.ref_list(evidence_refs, "evidence_refs")
    if set(normalized_refs) != expected_refs:
        _invalid(replay, "held-out comparison evidence refs do not match its cases/import")
    overhead = detail["overhead"]
    return score_held_out_comparison(
        score_cases,
        expertise_authoring_ms=overhead["authoring_ms"],
        expertise_review_ms=overhead["review_ms"],
        expertise_maintenance_ms=overhead["maintenance_ms"],
        expertise_authoring_cost_microusd=overhead["authoring_cost_microusd"],
        expertise_review_cost_microusd=overhead["review_cost_microusd"],
        expertise_maintenance_cost_microusd=overhead["maintenance_cost_microusd"],
    )


def _json_detail(value: Any, name: str, *, replay: bool) -> dict[str, Any]:
    try:
        if not isinstance(value, str) or len(value.encode("utf-8")) > R.MAX_DETAIL:
            _invalid(replay, f"{name} exceeds the journal detail limit")
        result = json.loads(value)
        if not isinstance(result, dict) or C.canonical_json(result) != value:
            _invalid(replay, f"{name} is not canonical JSON")
        return result
    except (UnicodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
        _invalid(replay, f"{name} is invalid JSON ({type(exc).__name__})")
    raise AssertionError("unreachable")


def _invalid(replay: bool, message: str) -> None:
    if replay:
        raise OutcomeIntegrityError(message)
    raise OutcomeValidationError(message)


def _is_correct(expected: str, observed: str) -> bool:
    return ((expected == "verified" and observed == "verified")
            or (expected == "escalation_required" and observed == "escalated"))


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise OutcomeValidationError(f"{name} must be nonempty text of at most 512 chars")
    return value


def _metrics(values: tuple[Any, ...], name: str) -> int:
    return sum(_metric(value, name) for value in values)


def _optional_metrics(values: tuple[Any, ...], name: str) -> int | None:
    normalized = [_optional_metric(value, name) for value in values]
    if any(value is None for value in normalized):
        return None
    return sum(value for value in normalized if value is not None)


def _optional_metric(value: Any, name: str) -> int | None:
    if value is None:
        return None
    return _metric(value, name)


def _delta_cost(with_expertise: int | None, baseline: int | None) -> int | None:
    if with_expertise is None or baseline is None:
        return None
    return with_expertise - baseline


def _metric(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= _MAX_METRIC:
        raise OutcomeValidationError(f"{name} must be a bounded nonnegative integer")
    return value
