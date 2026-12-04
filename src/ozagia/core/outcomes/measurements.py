"""Bounded operator measurements stored in the canonical outcome journal."""

from __future__ import annotations

from typing import Any

from . import records as R
from .errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from .store import MAX_FOLLOW, OutcomeStore

EVENT_TYPE = "pilot.operator_measurement"
SCHEMA = "ozagia.outcomes.operator_measurement.v1"
KINDS = frozenset({
    "run_started", "run_finished", "decision_requested", "decision_recorded",
    "interruption", "resume", "rescue_steering", "run_verified",
    "first_useful_action", "operator_attention", "perceived_cognitive_load",
})
COGNITIVE_LOAD_CONTEXTS = frozenset({
    "planning", "implementation", "review", "recovery", "other",
})
MAX_DURATION_MS = 30 * 24 * 60 * 60 * 1000
MAX_OPERATOR_ATTENTION_MS = 24 * 60 * 60 * 1000
MAX_TOKENS = 10_000_000
MAX_COST_MICROUSD = 10_000_000_000


def record_measurement(
    store: OutcomeStore,
    intent_id: str,
    *,
    kind: str,
    measurement_id: str,
    observed_at_ms: int,
    revision_hash: str,
    run_id: str,
    duration_ms: int | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cost_microusd: int | None = None,
    related_id: str | None = None,
    rating: int | None = None,
    work_context: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Append one typed measurement, pinned to the current intent revision.

    Identical retries with the same ``measurement_id`` are idempotent. Payloads
    contain only enums, opaque IDs, timestamps and bounded numeric values.
    """
    if not isinstance(kind, str) or kind not in KINDS:
        raise OutcomeValidationError("kind is not a supported measurement kind")
    measurement_id = R.identifier(measurement_id, "measurement_id")
    run_id = R.identifier(run_id, "run_id")
    revision_hash = R._hash(revision_hash, "revision_hash")
    observed_at_ms = R.timestamp(observed_at_ms, "observed_at_ms")
    if related_id is not None:
        related_id = R.identifier(related_id, "related_id")
    if kind == "perceived_cognitive_load":
        if rating is None:
            raise OutcomeValidationError(
                "perceived_cognitive_load requires a 1–7 rating")
        rating = R.integer(rating, "rating", minimum=1)
        if rating > 7:
            raise OutcomeValidationError("rating must be between 1 and 7")
        if (not isinstance(work_context, str)
                or work_context not in COGNITIVE_LOAD_CONTEXTS):
            raise OutcomeValidationError(
                "work_context is not a supported cognitive-load context")
        if related_id is None:
            raise OutcomeValidationError(
                "perceived_cognitive_load requires a related work or attempt ID")
        state = store.materialize()
        work = state.work.get(related_id)
        attempt = state.attempts.get(related_id)
        if not ((work is not None and work.intent_id == intent_id)
                or (attempt is not None and attempt.intent_id == intent_id)):
            raise OutcomeNotFoundError(
                "cognitive-load related_id must name work or an attempt for this intent")
    elif rating is not None or work_context is not None:
        raise OutcomeValidationError(
            "rating and work_context apply only to perceived_cognitive_load")
    data: dict[str, Any] = {
        "schema": SCHEMA,
        "kind": kind,
        "measurement_id": measurement_id,
        "run_id": run_id,
        "observed_at_ms": observed_at_ms,
        "revision_hash": revision_hash,
    }
    if related_id is not None:
        data["related_id"] = related_id
    if kind == "perceived_cognitive_load":
        data["rating"] = rating
        data["work_context"] = work_context
    numeric = {
        "duration_ms": (duration_ms, MAX_DURATION_MS),
        "input_tokens": (input_tokens, MAX_TOKENS),
        "output_tokens": (output_tokens, MAX_TOKENS),
        "cost_microusd": (cost_microusd, MAX_COST_MICROUSD),
    }
    for name, (value, maximum) in numeric.items():
        if value is not None:
            checked = R.integer(value, name)
            if checked > maximum:
                raise OutcomeValidationError(f"{name} exceeds its supported bound")
            data[name] = checked
    if kind in {"run_started", "decision_requested", "interruption", "resume",
                "first_useful_action"}:
        if any(data.get(key) is not None for key in
               ("duration_ms", "input_tokens", "output_tokens", "cost_microusd")):
            raise OutcomeValidationError(f"{kind} does not accept run result metrics")
    if kind == "run_finished" and duration_ms is None:
        raise OutcomeValidationError("run_finished requires duration_ms")
    if kind == "operator_attention" and duration_ms is None:
        raise OutcomeValidationError(
            "operator_attention requires a directly observed duration_ms")
    if (kind == "operator_attention"
            and duration_ms > MAX_OPERATOR_ATTENTION_MS):
        raise OutcomeValidationError(
            "operator_attention duration exceeds 24 hours")
    if kind == "perceived_cognitive_load" and any(
            data.get(key) is not None for key in
            ("duration_ms", "input_tokens", "output_tokens", "cost_microusd")):
        raise OutcomeValidationError(
            "perceived_cognitive_load accepts a rating, not duration or cost metrics")
    if kind == "first_useful_action":
        if related_id is None:
            raise OutcomeValidationError(
                "first_useful_action requires the resume measurement_id")
        state = store.materialize()
        intent = state.intent(intent_id)
        revision = intent.revision_for(revision_hash)
        if revision is None:
            raise OutcomeStaleError("measurement revision does not exist")
        revision_record = next(
            (record for record in state.records
             if record.record_id == revision.record_id), None)
        if revision_record is None:
            raise OutcomeValidationError("measurement revision record is missing")
        revision_index = intent.revisions.index(revision)
        next_revision_seq = None
        if revision_index + 1 < len(intent.revisions):
            next_revision_id = intent.revisions[revision_index + 1].record_id
            next_revision_record = next(
                (record for record in state.records
                 if record.record_id == next_revision_id), None)
            if next_revision_record is None:
                raise OutcomeValidationError(
                    "next measurement revision record is missing")
            next_revision_seq = next_revision_record.seq
        resume_event = None
        for record in state.records:
            if (record.intent_id != intent_id
                    or record.seq <= revision_record.seq
                    or (next_revision_seq is not None
                        and record.seq >= next_revision_seq)
                    or record.event != R.EVENT_APPENDED
                    or record.payload.get("kind") != EVENT_TYPE):
                continue
            prior = record.payload.get("data")
            if not isinstance(prior, dict):
                raise OutcomeValidationError(
                    "journaled measurement data must be an object")
            if (prior.get("schema") == SCHEMA
                    and prior.get("kind") == "resume"
                    and prior.get("measurement_id") == related_id
                    and prior.get("run_id") == run_id):
                prior_revision = (R._hash(prior["revision_hash"], "revision_hash")
                                  if "revision_hash" in prior else revision_hash)
                if prior_revision == revision_hash:
                    resume_event = prior
                    break
        if resume_event is None:
            raise OutcomeNotFoundError(
                "first_useful_action must reference an earlier resume measurement "
                "for the same run and revision")
        resume_at = R.timestamp(resume_event.get("observed_at_ms"),
                                "resume observed_at_ms")
        if observed_at_ms < resume_at:
            raise OutcomeValidationError(
                "first_useful_action cannot precede its resume event")
        for record in state.records:
            if (record.intent_id != intent_id
                    or record.seq <= revision_record.seq
                    or (next_revision_seq is not None
                        and record.seq >= next_revision_seq)
                    or record.event != R.EVENT_APPENDED
                    or record.payload.get("kind") != EVENT_TYPE):
                continue
            prior = record.payload.get("data")
            if not isinstance(prior, dict):
                raise OutcomeValidationError(
                    "journaled measurement data must be an object")
            if (prior.get("schema") != SCHEMA
                    or prior.get("kind") != "first_useful_action"
                    or prior.get("related_id") != related_id):
                continue
            prior_revision = (R._hash(prior["revision_hash"], "revision_hash")
                              if "revision_hash" in prior else revision_hash)
            if (prior_revision == revision_hash
                    and prior.get("measurement_id") != measurement_id):
                raise OutcomeConflictError(
                    "resume already has a first useful action measurement")
    if kind in {"decision_recorded", "rescue_steering"}:
        if related_id is None:
            raise OutcomeValidationError(f"{kind} requires related_id")
        state = store.materialize()
        intent = state.intent(intent_id)
        revision = intent.revision_for(revision_hash)
        if revision is None:
            raise OutcomeStaleError("measurement revision does not exist")
        revision_record = next(
            (record for record in state.records
             if record.record_id == revision.record_id), None)
        if revision_record is None:
            raise OutcomeValidationError("measurement revision record is missing")
        revision_index = intent.revisions.index(revision)
        next_revision_record = None
        if revision_index + 1 < len(intent.revisions):
            next_revision_id = intent.revisions[revision_index + 1].record_id
            next_revision_record = next(
                (record for record in state.records
                 if record.record_id == next_revision_id), None)
            if next_revision_record is None:
                raise OutcomeValidationError(
                    "next measurement revision record is missing")
        linked_request = False
        for record in state.records:
            if (record.intent_id != intent_id
                    or record.seq <= revision_record.seq
                    or (next_revision_record is not None
                        and record.seq >= next_revision_record.seq)
                    or record.event != R.EVENT_APPENDED
                    or record.payload.get("kind") != EVENT_TYPE):
                continue
            request_data = record.payload.get("data")
            if not isinstance(request_data, dict):
                raise OutcomeValidationError(
                    "journaled measurement data must be an object")
            if (request_data.get("schema") != SCHEMA
                    or request_data.get("kind") != "decision_requested"):
                continue
            if "revision_hash" in request_data:
                request_revision = R._hash(
                    request_data["revision_hash"], "revision_hash")
                if request_revision != revision_hash:
                    continue
            if (request_data.get("run_id") == run_id
                    and request_data.get("related_id") == related_id):
                linked_request = True
                break
        if not linked_request:
            raise OutcomeNotFoundError(
                f"{kind} must reference an earlier decision_requested event "
                "for the same run and related ID")
    if kind == "run_verified":
        if related_id is None:
            raise OutcomeValidationError(
                "run_verified requires related_id containing a journal evidence reference")
        state = store.materialize()
        intent = state.intent(intent_id)
        if intent.current_revision.revision_hash != revision_hash:
            raise OutcomeStaleError("verification must use the current revision")
        evidence = state.evidence.get(related_id)
        if evidence is None or evidence.intent_id != intent_id:
            raise OutcomeNotFoundError(
                "run_verified evidence reference does not exist for this intent")
        if (evidence.payload.get("revision_hash") != revision_hash
                or evidence.payload.get("freshness") != "current"):
            raise OutcomeStaleError(
                "run_verified evidence must be current on the intent revision")
        revision_record = next(
            (record for record in state.records
             if record.record_id == intent.current_revision.record_id), None)
        if revision_record is None:
            raise OutcomeValidationError("current revision record is missing")
        starts = [record for record in state.records
                  if record.intent_id == intent_id
                  and record.event == R.EVENT_APPENDED
                  and record.payload.get("kind") == EVENT_TYPE
                  and record.payload.get("data", {}).get("schema") == SCHEMA
                  and record.payload.get("data", {}).get("kind") == "run_started"
                  and record.payload.get("data", {}).get("run_id") == run_id
                  and record.seq > revision_record.seq]
        finishes = [record for record in state.records
                    if record.intent_id == intent_id
                    and record.event == R.EVENT_APPENDED
                    and record.payload.get("kind") == EVENT_TYPE
                    and record.payload.get("data", {}).get("schema") == SCHEMA
                    and record.payload.get("data", {}).get("kind") == "run_finished"
                    and record.payload.get("data", {}).get("run_id") == run_id
                    and record.seq > revision_record.seq]
        if len(starts) != 1 or len(finishes) != 1:
            raise OutcomeValidationError(
                "run_verified requires exactly one run_started and one "
                "run_finished measurement on the current revision")
        if finishes[0].record_id not in evidence.payload.get("refs", []):
            raise OutcomeValidationError(
                "run_verified evidence must reference this run's "
                "run_finished measurement")
        if any(record.payload.get("kind") == EVENT_TYPE
               and record.payload.get("data", {}).get("schema") == SCHEMA
               and record.payload.get("data", {}).get("kind") == "run_verified"
               and record.payload.get("data", {}).get("run_id") == run_id
               and record.payload.get("data", {}).get("measurement_id")
               != measurement_id
               for record in state.records if record.intent_id == intent_id):
            raise OutcomeConflictError("run already has a verification record")
        data["evidence_ref"] = related_id
    return store.append_event(
        intent_id, EVENT_TYPE, data,
        expected_revision_hash=revision_hash,
        idempotency_key=f"operator-measurement:{measurement_id}",
        now_ms=now_ms,
    )


def derive_forecast_observations(
    store: OutcomeStore,
    intent_id: str,
    run_ids: list[str] | tuple[str, ...],
    *,
    followup_at_ms: int,
    revision_hash: str | None = None,
) -> dict[str, Any]:
    """Derive selected run outcomes from revision-current journal measurements.

    Cohort membership remains an explicit caller choice. Starts, verification
    status, elapsed-to-verification, and provenance references are derived
    from the canonical journal. Unverified runs are censored at the supplied
    follow-up time; duration-only finish measurements never imply success.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    selected = R.ref_list(run_ids, "run_ids", limit=10_000)
    if not selected or len(selected) != len(set(selected)):
        raise OutcomeValidationError("run_ids must be nonempty and unique")
    cutoff = R.timestamp(followup_at_ms, "followup_at_ms")
    state = store.materialize()
    intent = state.intent(intent_value)
    revision = (intent.current_revision if revision_hash is None
                else intent.revision_for(R._hash(revision_hash, "revision_hash")))
    if revision is None:
        raise OutcomeStaleError("forecast measurement revision does not exist")
    revision_hash = revision.revision_hash
    revision_record = next(
        (record for record in state.records
         if record.record_id == revision.record_id), None)
    if revision_record is None:
        raise OutcomeValidationError("forecast revision record is missing")
    revision_index = intent.revisions.index(revision)
    next_revision_record = None
    if revision_index + 1 < len(intent.revisions):
        next_revision_id = intent.revisions[revision_index + 1].record_id
        next_revision_record = next(
            (record for record in state.records
             if record.record_id == next_revision_id), None)
        if next_revision_record is None:
            raise OutcomeValidationError("next revision record is missing")

    grouped: dict[str, list[Any]] = {run_id: [] for run_id in selected}
    for record in state.records:
        if (record.intent_id != intent_value
                or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") != EVENT_TYPE):
            continue
        data = record.payload.get("data", {})
        if data.get("schema") != SCHEMA:
            raise OutcomeValidationError("journaled measurement schema is invalid")
        run_id = R.identifier(data.get("run_id"), "run_id")
        R.identifier(data.get("measurement_id"), "measurement_id")
        R.timestamp(data.get("observed_at_ms"), "observed_at_ms")
        if run_id not in grouped:
            continue
        kind = data.get("kind")
        if not isinstance(kind, str) or kind not in KINDS:
            raise OutcomeValidationError("journaled measurement kind is invalid")
        if kind == "run_finished":
            duration = R.integer(data.get("duration_ms"), "duration_ms")
            if duration > MAX_DURATION_MS:
                raise OutcomeValidationError(
                    "journaled measurement duration exceeds its bound")
        if (record.seq > revision_record.seq
                and (next_revision_record is None
                     or record.seq < next_revision_record.seq)):
            grouped[run_id].append(record)

    observations: list[dict[str, Any]] = []
    measurement_refs: list[str] = []
    evidence_refs: list[str] = []
    for run_id in selected:
        run_records = grouped[run_id]
        starts = [row for row in run_records
                  if row.payload["data"]["kind"] == "run_started"]
        finishes = [row for row in run_records
                    if row.payload["data"]["kind"] == "run_finished"]
        verified = [row for row in run_records
                    if row.payload["data"]["kind"] == "run_verified"]
        if len(starts) != 1:
            raise OutcomeValidationError(
                f"run {run_id!r} must have exactly one current-revision start")
        if len(finishes) > 1:
            raise OutcomeConflictError(
                f"run {run_id!r} has multiple completion measurements")
        start = starts[0]
        start_at = R.timestamp(start.payload["data"].get("observed_at_ms"),
                               "observed_at_ms")
        if cutoff < start_at:
            raise OutcomeValidationError(
                f"follow-up time precedes run {run_id!r}")
        measurement_refs.append(start.record_id)
        if finishes:
            finish = finishes[0]
            finish_at = R.timestamp(
                finish.payload["data"].get("observed_at_ms"), "observed_at_ms")
            if finish_at < start_at or finish_at > cutoff:
                raise OutcomeValidationError(
                    f"run {run_id!r} finish time is outside follow-up")
            measurement_refs.append(finish.record_id)
        if verified:
            if len(verified) != 1:
                raise OutcomeConflictError(
                    f"run {run_id!r} has multiple verification records")
            if not finishes:
                raise OutcomeValidationError(
                    f"run {run_id!r} verification has no completion measurement")
            confirmation = verified[0]
            data = confirmation.payload["data"]
            if (data.get("revision_hash") != revision_hash
                    or data.get("related_id") != data.get("evidence_ref")
                    or confirmation.seq <= finishes[0].seq):
                raise OutcomeStaleError(
                    f"run {run_id!r} verification revision is stale")
            evidence_ref = R.ref(data.get("evidence_ref"), "evidence_ref")
            evidence = state.evidence.get(evidence_ref)
            if (evidence is None or evidence.intent_id != intent_value
                    or evidence.payload.get("revision_hash") != revision_hash
                    or evidence.payload.get("freshness") != "current"
                    or finishes[0].record_id not in evidence.payload.get("refs", [])
                    or evidence.seq <= finishes[0].seq):
                raise OutcomeStaleError(
                    f"run {run_id!r} verification evidence is unavailable, "
                    "stale, or not linked to completion")
            verified_at = R.timestamp(data.get("observed_at_ms"),
                                      "observed_at_ms")
            if verified_at < finish_at or verified_at > cutoff:
                raise OutcomeValidationError(
                    f"run {run_id!r} verification time is outside follow-up")
            observations.append({
                "run_id": run_id,
                "status": "verified",
                "elapsed_ms": verified_at - start_at,
            })
            measurement_refs.append(confirmation.record_id)
            evidence_refs.append(evidence_ref)
        else:
            observations.append({
                "run_id": run_id,
                "status": "in_progress",
                "elapsed_ms": cutoff - start_at,
            })
    return {
        "intent_id": intent_value,
        "revision_hash": revision_hash,
        "followup_at_ms": cutoff,
        "run_ids": list(selected),
        "observations": observations,
        "measurement_refs": measurement_refs,
        "evidence_refs": sorted(set(evidence_refs)),
    }


def derive_attempt_forecast_observations(
    store: OutcomeStore,
    intent_id: str,
    attempt_ids: list[str] | tuple[str, ...],
    *,
    followup_at_ms: int,
    revision_hash: str | None = None,
) -> dict[str, Any]:
    """Derive forecast outcomes directly from canonical work attempts.

    A successful attempt counts as verified only when every attached evidence
    reference resolves to current, same-revision evidence recorded during that
    attempt. Success without qualifying evidence is classified as partial.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    selected = R.ref_list(attempt_ids, "attempt_ids", limit=10_000)
    if not selected or len(selected) != len(set(selected)):
        raise OutcomeValidationError("attempt_ids must be nonempty and unique")
    cutoff = R.timestamp(followup_at_ms, "followup_at_ms")
    state = store.materialize()
    intent = state.intent(intent_value)
    revision = (intent.current_revision if revision_hash is None
                else intent.revision_for(R._hash(revision_hash, "revision_hash")))
    if revision is None:
        raise OutcomeStaleError("forecast attempt revision does not exist")
    revision_hash = revision.revision_hash
    revision_record = next(
        (record for record in state.records
         if record.record_id == revision.record_id), None)
    if revision_record is None:
        raise OutcomeValidationError("forecast revision record is missing")
    revision_index = intent.revisions.index(revision)
    next_revision_record = None
    if revision_index + 1 < len(intent.revisions):
        next_revision_id = intent.revisions[revision_index + 1].record_id
        next_revision_record = next(
            (record for record in state.records
             if record.record_id == next_revision_id), None)
        if next_revision_record is None:
            raise OutcomeValidationError("next revision record is missing")

    observations: list[dict[str, Any]] = []
    attempt_refs: list[str] = []
    evidence_refs: list[str] = []
    for attempt_id in selected:
        attempt = state.attempts.get(attempt_id)
        if attempt is None or attempt.intent_id != intent_value:
            raise OutcomeNotFoundError(f"attempt {attempt_id!r} does not exist")
        if attempt.revision_hash != revision_hash:
            raise OutcomeStaleError(
                f"attempt {attempt_id!r} is bound to another revision")
        starts = [record for record in state.records
                  if record.intent_id == intent_value
                  and record.event == R.ATTEMPT_STARTED
                  and record.payload.get("attempt_id") == attempt_id]
        if len(starts) != 1:
            raise OutcomeValidationError(
                f"attempt {attempt_id!r} must have exactly one start record")
        start = starts[0]
        if (start.seq <= revision_record.seq
                or (next_revision_record is not None
                    and start.seq >= next_revision_record.seq)):
            raise OutcomeStaleError(
                f"attempt {attempt_id!r} is outside its revision interval")
        start_at = R.timestamp(start.timestamp, "attempt.started_at")
        if cutoff < start_at:
            raise OutcomeValidationError(
                f"follow-up time precedes attempt {attempt_id!r}")
        attempt_refs.append(start.record_id)

        finish = None
        if attempt.finish_record_id is not None:
            finish = next((record for record in state.records
                           if record.record_id == attempt.finish_record_id), None)
            if (finish is None or finish.event != R.ATTEMPT_FINISHED
                    or finish.payload.get("attempt_id") != attempt_id):
                raise OutcomeValidationError(
                    f"attempt {attempt_id!r} finish record is invalid")
        if finish is None or finish.timestamp > cutoff:
            observations.append({
                "run_id": attempt_id, "status": "in_progress",
                "elapsed_ms": cutoff - start_at,
            })
            continue

        finish_at = R.timestamp(finish.timestamp, "attempt.finished_at")
        if finish_at < start_at:
            raise OutcomeValidationError(
                f"attempt {attempt_id!r} finished before it started")
        attempt_refs.append(finish.record_id)
        outcome = attempt.outcome
        if outcome == "succeeded":
            attached = list(attempt.evidence_refs)
            current_evidence = [state.evidence.get(reference)
                                for reference in attached]
            valid = bool(attached) and all(
                evidence is not None
                and evidence.intent_id == intent_value
                and evidence.payload.get("revision_hash") == revision_hash
                and evidence.payload.get("freshness") == "current"
                and evidence.seq > start.seq
                and evidence.seq <= finish.seq
                for evidence in current_evidence)
            if valid:
                verified_at = max(evidence.timestamp
                                  for evidence in current_evidence
                                  if evidence is not None)
                observations.append({
                    "run_id": attempt_id, "status": "verified",
                    "elapsed_ms": verified_at - start_at,
                })
                evidence_refs.extend(attached)
                continue
            observations.append({
                "run_id": attempt_id, "status": "partial",
                "elapsed_ms": finish_at - start_at,
            })
        elif outcome in {"failed", "cancelled"}:
            observations.append({
                "run_id": attempt_id, "status": outcome,
                "elapsed_ms": finish_at - start_at,
            })
        else:
            observations.append({
                "run_id": attempt_id, "status": "partial",
                "elapsed_ms": finish_at - start_at,
            })
    return {
        "intent_id": intent_value,
        "revision_hash": revision_hash,
        "followup_at_ms": cutoff,
        "attempt_ids": list(selected),
        "observations": observations,
        "attempt_refs": attempt_refs,
        "evidence_refs": sorted(set(evidence_refs)),
    }


def summarize_measurements(store: OutcomeStore, intent_id: str) -> dict[str, Any]:
    """Summarize the bounded measurement journal for one intent."""
    page = store.follow(intent_id=intent_id, event_type="event.appended", limit=MAX_FOLLOW)
    state = store.materialize()
    intent = state.intent(intent_id)
    revision_points: list[tuple[str, int]] = []
    for revision in intent.revisions:
        revision_record = next(
            (record for record in state.records
             if record.record_id == revision.record_id), None)
        if revision_record is None:
            raise OutcomeValidationError(
                "measurement revision record is missing")
        revision_points.append((revision.revision_hash, revision_record.seq))

    def revision_at(sequence: int) -> str:
        matches = [index for index, (_, start) in enumerate(revision_points)
                   if start < sequence
                   and (index + 1 == len(revision_points)
                        or sequence < revision_points[index + 1][1])]
        if len(matches) != 1:
            raise OutcomeValidationError(
                "journaled measurement is outside an intent revision interval")
        return revision_points[matches[0]][0]

    counts = {kind: 0 for kind in sorted(KINDS)}
    totals = {name: 0 for name in
              ("duration_ms", "input_tokens", "output_tokens", "cost_microusd")}
    operator_attention_ms = 0
    cognitive_load_observations: list[dict[str, Any]] = []
    cognitive_load_distribution = {str(value): 0 for value in range(1, 8)}
    cognitive_load_contexts = {context: 0
                               for context in sorted(COGNITIVE_LOAD_CONTEXTS)}
    seen: set[str] = set()
    requested_decisions: set[tuple[str, str, str]] = set()
    resumes: dict[str, tuple[str, str, int]] = {}
    completed_resumes: set[str] = set()
    resume_observations: list[dict[str, Any]] = []
    for record in page["records"]:
        payload = record.get("payload")
        if not isinstance(payload, dict):
            raise OutcomeValidationError(
                "journaled measurement event payload must be an object")
        if payload.get("kind") != EVENT_TYPE:
            continue
        data = payload.get("data")
        if not isinstance(data, dict):
            raise OutcomeValidationError(
                "journaled measurement data must be an object")
        if data.get("schema") != SCHEMA:
            raise OutcomeValidationError(
                "journaled measurement schema is invalid")
        kind = data.get("kind")
        if not isinstance(kind, str) or kind not in KINDS:
            raise OutcomeValidationError(
                "journaled measurement kind is invalid")
        measurement_id = R.identifier(data.get("measurement_id"),
                                      "measurement_id")
        run_id = R.identifier(data.get("run_id"), "run_id")
        observed_at = R.timestamp(data.get("observed_at_ms"), "observed_at_ms")
        sequence = R.integer(record.get("seq"), "measurement.seq", minimum=1)
        inferred_revision = revision_at(sequence)
        if "revision_hash" in data:
            explicit_revision = R._hash(data.get("revision_hash"),
                                        "revision_hash")
            matching_point = next(
                (index for index, (revision_hash, _) in enumerate(revision_points)
                 if revision_hash == explicit_revision), None)
            if matching_point is None:
                raise OutcomeValidationError(
                    "journaled measurement revision_hash is not in the intent revision graph")
            next_start = (revision_points[matching_point + 1][1]
                          if matching_point + 1 < len(revision_points) else None)
            revision_start = revision_points[matching_point][1]
            if (sequence <= revision_start
                    or (next_start is not None and sequence >= next_start)
                    or explicit_revision != inferred_revision):
                raise OutcomeValidationError(
                    "journaled measurement revision_hash does not match its revision interval")
        else:
            explicit_revision = inferred_revision
        common_fields = {
            "schema", "kind", "measurement_id", "run_id", "observed_at_ms",
            "related_id", "revision_hash",
        }
        if kind == "perceived_cognitive_load":
            allowed_fields = common_fields | {"rating", "work_context"}
        elif kind == "first_useful_action":
            allowed_fields = common_fields
        else:
            allowed_fields = common_fields | {
                "duration_ms", "input_tokens", "output_tokens", "cost_microusd",
            }
            if kind == "run_verified":
                allowed_fields |= {"evidence_ref"}
        extra_fields = set(data) - allowed_fields
        if extra_fields:
            raise OutcomeValidationError(
                "journaled measurement contains unsupported fields")
        if "related_id" in data:
            R.identifier(data["related_id"], "related_id")
        if kind in {"decision_recorded", "rescue_steering"}:
            related_id = R.identifier(data.get("related_id"), "related_id")
            if (run_id, related_id, explicit_revision) not in requested_decisions:
                raise OutcomeValidationError(
                    f"journaled {kind} lacks a matching earlier decision_requested event")
        elif kind == "decision_requested" and "related_id" in data:
            requested_decisions.add(
                (run_id, data["related_id"], explicit_revision))
        if kind == "resume":
            resumes[measurement_id] = (run_id, explicit_revision, observed_at)
        elif kind == "first_useful_action":
            resume_id = R.identifier(data.get("related_id"), "related_id")
            linked_resume = resumes.get(resume_id)
            if (linked_resume is None
                    or linked_resume[:2] != (run_id, explicit_revision)):
                raise OutcomeValidationError(
                    "journaled first_useful_action lacks a preceding same-run, "
                    "same-revision resume")
            if resume_id in completed_resumes:
                raise OutcomeConflictError(
                    "resume has multiple first useful action measurements")
            if observed_at < linked_resume[2]:
                raise OutcomeValidationError(
                    "journaled first_useful_action precedes its resume")
            completed_resumes.add(resume_id)
            resume_observations.append({
                "run_id": run_id,
                "resume_measurement_id": resume_id,
                "first_useful_action_measurement_id": measurement_id,
                "elapsed_ms": observed_at - linked_resume[2],
            })
        if kind == "run_verified":
            evidence_ref = R.identifier(data.get("evidence_ref"), "evidence_ref")
            if data.get("related_id") != evidence_ref:
                raise OutcomeValidationError(
                    "journaled run_verified related_id must match evidence_ref")
        if measurement_id in seen:
            raise OutcomeConflictError(
                "journal contains duplicate measurement_id values")
        seen.add(measurement_id)
        counts[kind] += 1
        for name, maximum in (
                ("duration_ms", MAX_DURATION_MS),
                ("input_tokens", MAX_TOKENS),
                ("output_tokens", MAX_TOKENS),
                ("cost_microusd", MAX_COST_MICROUSD)):
            if name in data:
                number = R.integer(data[name], name)
                if number > maximum:
                    raise OutcomeValidationError(
                        f"journaled measurement {name} exceeds its bound")
        if kind == "run_finished" and "duration_ms" not in data:
            raise OutcomeValidationError(
                "journaled run_finished measurement lacks duration_ms")
        if kind == "operator_attention":
            if "duration_ms" not in data:
                raise OutcomeValidationError(
                    "journaled operator_attention lacks duration_ms")
            if data["duration_ms"] > MAX_OPERATOR_ATTENTION_MS:
                raise OutcomeValidationError(
                    "journaled operator_attention exceeds 24 hours")
            # Keep directly observed human attention separate from run wall
            # time; combining the two would make the headline duration unclear.
            operator_attention_ms += data["duration_ms"]
        if kind == "perceived_cognitive_load":
            R.identifier(data.get("related_id"), "related_id")
            rating = R.integer(data.get("rating"), "rating", minimum=1)
            context = data.get("work_context")
            related_id = R.identifier(data.get("related_id"), "related_id")
            run_id = R.identifier(data.get("run_id"), "run_id")
            observed_at = R.timestamp(data.get("observed_at_ms"),
                                      "observed_at_ms")
            if rating > 7:
                raise OutcomeValidationError(
                    "journaled cognitive-load rating must be between 1 and 7")
            if (not isinstance(context, str)
                    or context not in COGNITIVE_LOAD_CONTEXTS):
                raise OutcomeValidationError(
                    "journaled cognitive-load context is invalid")
            cognitive_load_distribution[str(rating)] += 1
            cognitive_load_contexts[context] += 1
            cognitive_load_observations.append({
                "measurement_id": measurement_id,
                "run_id": run_id,
                "related_id": related_id,
                "observed_at_ms": observed_at,
                "work_context": context,
                "rating": rating,
            })
        for name in totals:
            value = data.get(name)
            if (name == "duration_ms" and kind == "operator_attention"):
                continue
            if isinstance(value, int) and not isinstance(value, bool):
                totals[name] += value
    return {"intent_id": intent_id, "counts": counts, "totals": totals,
            "operator_attention_ms": operator_attention_ms,
            "perceived_cognitive_load": {
                "count": len(cognitive_load_observations),
                "rating_distribution": cognitive_load_distribution,
                "context_counts": cognitive_load_contexts,
                "observations": cognitive_load_observations,
                "interpretation": (
                    "descriptive self-ratings linked to work context; no mean, "
                    "causal or productivity estimate is implied"),
            },
            "resume_to_first_useful_action": {
                "count": len(resume_observations),
                "observations": resume_observations,
                "interpretation": (
                    "elapsed wall time from operator-recorded resume to first "
                    "useful action; not active attention time"),
            },
            "truncated": bool(page["more"] or page["gap"])}
