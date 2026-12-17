use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::io::{self, Read};

const MAX_JOURNAL_BYTES: u64 = 64 * 1024 * 1024;
const MAX_RECORD_BYTES: usize = 32 * 1024;
const MAX_PAYLOAD_BYTES: usize = 16 * 1024;

#[derive(Clone)]
struct AttemptRow {
    id: String,
    state: String,
    revision: u64,
    revision_hash: String,
    lease_generation: Option<u64>,
    last_seq: u64,
}

fn intent_revision_hash(payload: &Map<String, Value>) -> Result<String, String> {
    let mut semantic = Map::new();
    for key in [
        "schema",
        "intent_id",
        "revision",
        "parent",
        "requested_outcome",
        "criteria",
        "context_refs",
        "project_ref",
        "interpretation",
        "principal",
        "conversation_ref",
        "reason",
    ] {
        semantic.insert(
            key.to_owned(),
            payload
                .get(key)
                .cloned()
                .ok_or_else(|| format!("intent revision missing {key}"))?,
        );
    }
    let computed = sha256(&Value::Object(semantic))?;
    if payload.get("revision_hash").and_then(Value::as_str) != Some(computed.as_str()) {
        return Err("intent revision semantic hash mismatch".into());
    }
    Ok(computed)
}

#[derive(Clone)]
struct WorkRow {
    id: String,
    revision: u64,
    title: String,
    kind: String,
    state: String,
    last_seq: u64,
    revision_hash: String,
}

fn project_work(bytes: &[u8], intent_id: &str) -> Result<Value, String> {
    let summary = inspect_journal(bytes)?;
    if !valid_token(intent_id, 128, "_.:-") {
        return Err("intent ID is malformed".into());
    }
    let text = std::str::from_utf8(bytes).map_err(|error| error.to_string())?;
    let mut intent_seen = false;
    let mut intent_state = String::new();
    let mut current_revision = String::new();
    let mut current_revision_number = 0_u64;
    let mut known_revisions = std::collections::BTreeSet::<String>::new();
    let mut prior_records = std::collections::BTreeMap::<String, Value>::new();
    let mut work = std::collections::BTreeMap::<String, WorkRow>::new();
    let mut attempts = std::collections::BTreeMap::<String, AttemptRow>::new();
    let mut evidence = Vec::<Value>::new();
    for line in text.split_terminator('\n') {
        let record: Value = serde_json::from_str(line).map_err(|error| error.to_string())?;
        if record.get("intent_id").and_then(Value::as_str) != Some(intent_id) {
            continue;
        }
        let event = record["event"].as_str().ok_or("record event is missing")?;
        let payload = record
            .get("payload")
            .and_then(Value::as_object)
            .ok_or("record payload is missing")?;
        let data = payload;
        let seq = record["seq"].as_u64().ok_or("record sequence is invalid")?;
        match event {
            "intent.submitted" => {
                if intent_seen
                    || data.get("schema").and_then(Value::as_str)
                        != Some("ozagia.outcomes.intent_revision.v1")
                    || data.get("intent_id").and_then(Value::as_str) != Some(intent_id)
                    || data.get("revision").and_then(Value::as_u64) != Some(1)
                    || data.get("parent") != Some(&Value::Null)
                {
                    return Err("intent submission payload is unsupported or conflicting".into());
                }
                current_revision_number = 1;
                current_revision = intent_revision_hash(data)?;
                known_revisions.insert(current_revision.clone());
                intent_state = "accepted".to_owned();
                intent_seen = true;
            }
            "intent.revised" => {
                if !intent_seen {
                    return Err("intent revision precedes submission".into());
                }
                if matches!(
                    intent_state.as_str(),
                    "satisfied" | "partial" | "failed" | "cancelled"
                ) {
                    return Err("intent revision follows a terminal transition".into());
                }
                let prior = data
                    .get("parent")
                    .and_then(Value::as_str)
                    .ok_or("revision parent missing")?;
                if prior != current_revision
                    || data.get("revision").and_then(Value::as_u64)
                        != Some(current_revision_number + 1)
                {
                    return Err(
                        "intent revision number or parent does not match current projection".into(),
                    );
                }
                current_revision_number += 1;
                current_revision = intent_revision_hash(data)?;
                known_revisions.insert(current_revision.clone());
            }
            "intent.transitioned" => {
                if !intent_seen
                    || data.get("schema").and_then(Value::as_str)
                        != Some("ozagia.outcomes.intent_transition.v1")
                {
                    return Err("intent transition schema is unsupported".into());
                }
                let from = data
                    .get("from_state")
                    .and_then(Value::as_str)
                    .ok_or("intent transition source state missing")?;
                let to = data
                    .get("to_state")
                    .and_then(Value::as_str)
                    .ok_or("intent transition target state missing")?;
                let allowed = match from {
                    "accepted" => matches!(
                        to,
                        "running"
                            | "waiting_decision"
                            | "satisfied"
                            | "partial"
                            | "failed"
                            | "cancelled"
                    ),
                    "running" => matches!(
                        to,
                        "waiting_decision" | "satisfied" | "partial" | "failed" | "cancelled"
                    ),
                    "waiting_decision" => matches!(
                        to,
                        "running" | "satisfied" | "partial" | "failed" | "cancelled"
                    ),
                    _ => false,
                };
                if from != intent_state || !allowed {
                    return Err("intent transition violates canonical lifecycle rules".into());
                }
                if to == "satisfied" {
                    let outcome_ref = data
                        .get("outcome_ref")
                        .and_then(Value::as_str)
                        .ok_or("satisfied transition outcome reference missing")?;
                    let decision_ref = data
                        .get("decision_ref")
                        .and_then(Value::as_str)
                        .ok_or("satisfied transition decision reference missing")?;
                    let outcome_record = prior_records
                        .get(outcome_ref)
                        .filter(|record| {
                            record.get("event").and_then(Value::as_str) == Some("outcome.recorded")
                                && record.get("intent_id").and_then(Value::as_str) == Some(intent_id)
                        })
                        .ok_or("satisfied transition outcome is not a prior outcome record for this intent")?;
                    let outcome = outcome_record
                        .get("payload")
                        .ok_or("satisfied transition outcome payload is missing")?;
                    if outcome.get("status").and_then(Value::as_str) != Some("satisfied")
                        || outcome.get("revision_hash").and_then(Value::as_str)
                            != Some(current_revision.as_str())
                        || !valid_evidence_refs(outcome.get("evidence_refs"))
                        || outcome.get("decision_ref").and_then(Value::as_str) != Some(decision_ref)
                    {
                        return Err("satisfied transition outcome lacks current evidence or decision binding".into());
                    }
                    let decision_record = prior_records
                        .get(decision_ref)
                        .filter(|record| {
                            record.get("event").and_then(Value::as_str) == Some("decision.recorded")
                                && record.get("intent_id").and_then(Value::as_str) == Some(intent_id)
                        })
                        .ok_or("satisfied transition decision is not a prior decision record for this intent")?;
                    let outcome_seq = outcome_record
                        .get("seq")
                        .and_then(Value::as_u64)
                        .ok_or("satisfied outcome sequence is invalid")?;
                    let decision_seq = decision_record
                        .get("seq")
                        .and_then(Value::as_u64)
                        .ok_or("approved decision sequence is invalid")?;
                    if outcome_seq <= decision_seq {
                        return Err("satisfied outcome does not follow its decision".into());
                    }
                    let decision = decision_record
                        .get("payload")
                        .ok_or("satisfied transition decision payload is missing")?;
                    if decision.get("decision").and_then(Value::as_str) != Some("approved")
                        || decision.get("revision_hash").and_then(Value::as_str)
                            != Some(current_revision.as_str())
                    {
                        return Err("satisfied transition lacks a current approved decision".into());
                    }
                    let gate_id = decision
                        .get("gate_id")
                        .and_then(Value::as_str)
                        .ok_or("approved decision gate reference missing")?;
                    let decision_seq = decision_record
                        .get("seq")
                        .and_then(Value::as_u64)
                        .ok_or("approved decision sequence is invalid")?;
                    let gate_exists = prior_records.values().any(|record| {
                        record.get("event").and_then(Value::as_str) == Some("gate.created")
                            && record.get("intent_id").and_then(Value::as_str) == Some(intent_id)
                            && record
                                .get("seq")
                                .and_then(Value::as_u64)
                                .is_some_and(|seq| seq < decision_seq)
                            && record
                                .get("payload")
                                .and_then(|payload| payload.get("gate_id"))
                                .and_then(Value::as_str)
                                == Some(gate_id)
                            && record
                                .get("payload")
                                .and_then(|payload| payload.get("revision_hash"))
                                .and_then(Value::as_str)
                                == Some(current_revision.as_str())
                    });
                    if !gate_exists {
                        return Err(
                            "satisfied transition decision has no current prior gate".into()
                        );
                    }
                }
                intent_state = to.to_owned();
            }
            "work.added" => {
                if !intent_seen
                    || data.get("schema").and_then(Value::as_str) != Some("ozagia.outcomes.work.v1")
                {
                    return Err("work addition lacks a prior supported intent".into());
                }
                if !matches!(
                    intent_state.as_str(),
                    "accepted" | "running" | "waiting_decision"
                ) {
                    return Err("work addition follows an inactive intent".into());
                }
                let id = data
                    .get("work_id")
                    .and_then(Value::as_str)
                    .ok_or("work ID missing")?
                    .to_owned();
                let title = data
                    .get("title")
                    .and_then(Value::as_str)
                    .ok_or("work title missing")?
                    .to_owned();
                let kind = data
                    .get("kind")
                    .and_then(Value::as_str)
                    .ok_or("work kind missing")?
                    .to_owned();
                let revision_hash = data
                    .get("revision_hash")
                    .and_then(Value::as_str)
                    .ok_or("work revision hash missing")?
                    .to_owned();
                if data.get("revision").and_then(Value::as_u64) != Some(current_revision_number)
                    || revision_hash != current_revision
                    || data.get("state").and_then(Value::as_str) != Some("queued")
                    || work.contains_key(&id)
                {
                    return Err("work addition is not a unique queued work item".into());
                }
                work.insert(
                    id.clone(),
                    WorkRow {
                        id,
                        revision: current_revision_number,
                        title,
                        kind,
                        state: "queued".into(),
                        last_seq: seq,
                        revision_hash,
                    },
                );
            }
            "work.transitioned" | "work.stale" => {
                if !intent_seen {
                    return Err("work transition precedes intent submission".into());
                }
                if data.get("schema").and_then(Value::as_str)
                    != Some("ozagia.outcomes.work_transition.v1")
                {
                    return Err("work transition schema is unsupported".into());
                }
                let id = data
                    .get("work_id")
                    .and_then(Value::as_str)
                    .ok_or("transition work ID missing")?;
                let row = work
                    .get_mut(id)
                    .ok_or("transition references unknown work")?;
                if data.get("from_state").and_then(Value::as_str) != Some(row.state.as_str()) {
                    return Err("work transition does not match projected state".into());
                }
                let target = data
                    .get("to_state")
                    .and_then(Value::as_str)
                    .ok_or("transition target missing")?;
                let allowed = match row.state.as_str() {
                    "queued" => matches!(target, "running" | "stale" | "failed" | "cancelled"),
                    "running" => matches!(target, "waiting" | "completed" | "failed" | "cancelled"),
                    "waiting" => matches!(target, "running" | "completed" | "failed" | "cancelled"),
                    "failed" => target == "queued",
                    _ => false,
                };
                if !allowed
                    || (event == "work.stale" && (row.state != "queued" || target != "stale"))
                    || (event != "work.stale" && target == "stale")
                {
                    return Err("work transition violates canonical lifecycle rules".into());
                }
                row.state = target.to_owned();
                row.last_seq = seq;
            }
            "attempt.queued" => {
                if data.get("schema").and_then(Value::as_str) != Some("ozagia.outcomes.attempt.v1")
                {
                    return Err("queued attempt schema is unsupported".into());
                }
                if !matches!(intent_state.as_str(), "accepted" | "running") {
                    return Err("queued attempt follows an inactive intent".into());
                }
                let id = data
                    .get("work_id")
                    .and_then(Value::as_str)
                    .ok_or("queued attempt work ID missing")?;
                let attempt_id = data
                    .get("attempt_id")
                    .and_then(Value::as_str)
                    .ok_or("queued attempt ID missing")?
                    .to_owned();
                let row = work
                    .get(id)
                    .ok_or("queued attempt references unknown work")?;
                if data.get("revision_hash").and_then(Value::as_str)
                    != Some(row.revision_hash.as_str())
                    || data.get("revision").and_then(Value::as_u64) != Some(row.revision)
                    || row.revision_hash != current_revision
                    || !matches!(row.state.as_str(), "queued" | "running" | "waiting")
                    || attempts.contains_key(id)
                {
                    return Err("queued attempt does not match available pinned work".into());
                }
                attempts.insert(
                    id.to_owned(),
                    AttemptRow {
                        id: attempt_id,
                        state: "queued".into(),
                        revision: row.revision,
                        revision_hash: row.revision_hash.clone(),
                        lease_generation: Some(
                            data.get("lease_generation")
                                .and_then(Value::as_u64)
                                .unwrap_or(1),
                        ),
                        last_seq: seq,
                    },
                );
            }
            "attempt.started" => {
                if data.get("schema").and_then(Value::as_str) != Some("ozagia.outcomes.attempt.v1")
                {
                    return Err("attempt start schema is unsupported".into());
                }
                if !matches!(intent_state.as_str(), "accepted" | "running") {
                    return Err("attempt start follows an inactive intent".into());
                }
                let id = data
                    .get("work_id")
                    .and_then(Value::as_str)
                    .ok_or("attempt work ID missing")?;
                let attempt_id = data
                    .get("attempt_id")
                    .and_then(Value::as_str)
                    .ok_or("attempt ID missing")?
                    .to_owned();
                let row = work.get_mut(id).ok_or("attempt references unknown work")?;
                if data.get("revision_hash").and_then(Value::as_str)
                    != Some(row.revision_hash.as_str())
                    || data.get("revision").and_then(Value::as_u64) != Some(row.revision)
                    || row.revision_hash != current_revision
                    || !matches!(row.state.as_str(), "queued" | "running" | "waiting")
                {
                    return Err("attempt start does not match claimable pinned work".into());
                }
                match (
                    attempts.get(id),
                    data.get("previous_state").and_then(Value::as_str),
                ) {
                    (None, None) => {
                        attempts.insert(
                            id.to_owned(),
                            AttemptRow {
                                id: attempt_id.clone(),
                                state: "running".into(),
                                revision: row.revision,
                                revision_hash: row.revision_hash.clone(),
                                lease_generation: Some(
                                    data.get("lease_generation")
                                        .and_then(Value::as_u64)
                                        .unwrap_or(1),
                                ),
                                last_seq: seq,
                            },
                        );
                    }
                    (Some(existing), Some("queued"))
                        if existing.id == attempt_id
                            && existing.state == "queued"
                            && existing.lease_generation
                                == Some(
                                    data.get("lease_generation")
                                        .and_then(Value::as_u64)
                                        .unwrap_or(1),
                                ) =>
                    {
                        attempts.insert(
                            id.to_owned(),
                            AttemptRow {
                                id: attempt_id.clone(),
                                state: "running".into(),
                                revision: row.revision,
                                revision_hash: row.revision_hash.clone(),
                                lease_generation: Some(
                                    data.get("lease_generation")
                                        .and_then(Value::as_u64)
                                        .unwrap_or(1),
                                ),
                                last_seq: seq,
                            },
                        );
                    }
                    _ => {
                        return Err(
                            "attempt start does not match queued attempt identity/state".into()
                        )
                    }
                }
                if row.state == "queued" {
                    row.state = "running".to_owned();
                }
                attempts
                    .get_mut(id)
                    .expect("attempt was matched above")
                    .last_seq = seq;
                row.last_seq = seq;
            }
            "evidence.recorded" => {
                if !intent_seen {
                    return Err("evidence record precedes intent submission".into());
                }
                if data.get("schema").and_then(Value::as_str)
                    != Some("ozagia.outcomes.evidence_reference.v1")
                {
                    return Err("evidence record schema is unsupported".into());
                }
                let revision_hash = data
                    .get("revision_hash")
                    .and_then(Value::as_str)
                    .ok_or("evidence revision hash missing")?;
                if !valid_hash(revision_hash) {
                    return Err("evidence revision hash is malformed".into());
                }
                if !known_revisions.contains(revision_hash) {
                    return Err("evidence revision hash is not a known intent revision".into());
                }
                let source = data
                    .get("source")
                    .and_then(Value::as_str)
                    .ok_or("evidence source missing")?;
                if !canonical_text(source, 300, false) {
                    return Err("evidence source is malformed".into());
                }
                let refs = data
                    .get("refs")
                    .and_then(Value::as_array)
                    .ok_or("evidence refs missing")?;
                if refs.len() > 64 {
                    return Err("evidence refs exceed canonical bound".into());
                }
                let mut unique_refs = std::collections::BTreeSet::new();
                for reference in refs {
                    let value = reference.as_str().ok_or("evidence ref is malformed")?;
                    if !canonical_text(value, 512, false) || !unique_refs.insert(value) {
                        return Err("evidence ref is empty, non-canonical, or duplicated".into());
                    }
                }
                let detail = data.get("detail").ok_or("evidence detail missing")?;
                if detail
                    .as_str()
                    .is_some_and(|value| !canonical_text(value, 2000, true))
                    || (!detail.is_null() && !detail.is_string())
                {
                    return Err("evidence detail is malformed".into());
                }
                evidence.push(serde_json::json!({
                    "record_id": required_string(&record, "record_id")?,
                    "seq": seq,
                    "source": source,
                    "refs": refs,
                    "detail": detail,
                    "revision_hash": revision_hash,
                    "stale": revision_hash != current_revision
                }));
            }
            "attempt.finished" => {
                if data.get("schema").and_then(Value::as_str) != Some("ozagia.outcomes.attempt.v1")
                {
                    return Err("attempt finish schema is unsupported".into());
                }
                let id = data
                    .get("work_id")
                    .and_then(Value::as_str)
                    .ok_or("finished work ID missing")?;
                let attempt_id = data
                    .get("attempt_id")
                    .and_then(Value::as_str)
                    .ok_or("finished attempt ID missing")?;
                let active_attempt = attempts
                    .get(id)
                    .filter(|attempt| attempt.id == attempt_id && attempt.state == "running")
                    .ok_or("finished attempt is not the active projected attempt")?;
                let required_fields = [
                    "schema",
                    "attempt_id",
                    "work_id",
                    "revision",
                    "revision_hash",
                    "state",
                    "outcome",
                    "detail",
                    "evidence_refs",
                    "lease_generation",
                    "request_hash",
                ];
                if data.len() != required_fields.len() && data.len() != required_fields.len() + 1
                    || required_fields
                        .iter()
                        .any(|field| !data.contains_key(*field))
                    || data.keys().any(|field| {
                        !required_fields.contains(&field.as_str())
                            && field != "native_dispatch_receipt"
                    })
                {
                    return Err("attempt finish has unknown or missing fields".into());
                }
                let make_request_hash =
                    |lease_generation: Value, require_current_evidence: bool| {
                        let mut request = serde_json::json!({
                            "intent_id":intent_id,
                            "attempt_id":attempt_id,
                            "outcome":data.get("outcome").ok_or("attempt finish outcome missing")?,
                            "detail":data.get("detail").ok_or("attempt finish detail missing")?,
                            "evidence_refs":data.get("evidence_refs").ok_or("attempt finish evidence missing")?,
                            "lease_generation":lease_generation,
                        });
                        if require_current_evidence {
                            request["require_current_evidence"] = Value::Bool(true);
                        }
                        if let Some(receipt) = data.get("native_dispatch_receipt") {
                            request["native_dispatch_receipt"] = receipt.clone();
                        }
                        sha256(&serde_json::json!({
                            "schema":"ozagia.outcomes.request.v1",
                            "event":"attempt.finished",
                            "intent_id":intent_id,
                            "request":request,
                        }))
                    };
                let request_hash = data.get("request_hash").and_then(Value::as_str);
                let valid_hash = [false, true].into_iter().any(|require_current| {
                    [
                        Value::Null,
                        serde_json::json!(active_attempt.lease_generation.unwrap_or(1)),
                    ]
                    .into_iter()
                    .any(|lease| {
                        make_request_hash(lease, require_current)
                            .is_ok_and(|hash| request_hash == Some(hash.as_str()))
                    })
                });
                if !valid_hash {
                    return Err("attempt finish request hash is invalid".into());
                }
                if data.get("lease_generation").and_then(Value::as_u64)
                    != active_attempt.lease_generation
                {
                    return Err(
                        "finished attempt lease generation does not match active attempt".into(),
                    );
                }
                attempts.remove(id);
                let row = work
                    .get_mut(id)
                    .ok_or("finished attempt references unknown work")?;
                if data.get("schema").and_then(Value::as_str) != Some("ozagia.outcomes.attempt.v1")
                    || data.get("state").and_then(Value::as_str) != Some("terminal")
                    || data.get("revision_hash").and_then(Value::as_str)
                        != Some(row.revision_hash.as_str())
                    || data.get("revision").and_then(Value::as_u64) != Some(row.revision)
                    || data.get("work_id").and_then(Value::as_str) != Some(row.id.as_str())
                    || !matches!(row.state.as_str(), "running" | "waiting" | "queued")
                {
                    return Err("attempt finish does not match active pinned work".into());
                }
                row.state = match data.get("outcome").and_then(Value::as_str) {
                    Some("succeeded") => "completed",
                    Some("failed") => "failed",
                    Some("cancelled") => "cancelled",
                    Some("uncertain") => "waiting",
                    _ => return Err("finished attempt outcome is unsupported".into()),
                }
                .to_owned();
                row.last_seq = seq;
            }
            "work.interrupted" => {
                if data.get("schema").and_then(Value::as_str)
                    != Some("ozagia.outcomes.work_interruption.v1")
                {
                    return Err("work interruption schema is unsupported".into());
                }
                let id = data
                    .get("work_id")
                    .and_then(Value::as_str)
                    .ok_or("interrupted work ID missing")?;
                let row = work
                    .get_mut(id)
                    .ok_or("interruption references unknown work")?;
                let from = data
                    .get("from_state")
                    .and_then(Value::as_str)
                    .ok_or("interruption source missing")?;
                let target = data
                    .get("to_state")
                    .and_then(Value::as_str)
                    .ok_or("interruption target missing")?;
                let required_fields = [
                    "schema",
                    "work_id",
                    "from_state",
                    "to_state",
                    "cause",
                    "reason",
                    "revision_hash",
                    "expected_revision_hash",
                    "revocation_ref",
                    "attempt_id",
                    "attempt_from_state",
                    "attempt_lease_generation",
                    "attempt_outcome",
                    "request_hash",
                ];
                if data.len() != required_fields.len()
                    || required_fields
                        .iter()
                        .any(|field| !data.contains_key(*field))
                {
                    return Err("work interruption has unknown or missing fields".into());
                }
                let cause = data
                    .get("cause")
                    .and_then(Value::as_str)
                    .ok_or("interruption cause missing")?;
                let expected = match cause {
                    "operator_stop" if matches!(from, "queued" | "running" | "waiting") => {
                        "cancelled"
                    }
                    "timeout" if matches!(from, "running" | "waiting") => "failed",
                    "revocation" => {
                        return Err("revocation interruption lacks projected scope evidence".into())
                    }
                    _ => return Err("interruption cause and source state are unsupported".into()),
                };
                if row.state != from
                    || target != expected
                    || data.get("revision_hash").and_then(Value::as_str)
                        != Some(row.revision_hash.as_str())
                    || data.get("expected_revision_hash").is_some_and(|value| {
                        !value.is_null() && value.as_str() != Some(row.revision_hash.as_str())
                    })
                {
                    return Err(
                        "interruption does not match current work state and revision".into(),
                    );
                }
                let expected_revision = data
                    .get("expected_revision_hash")
                    .ok_or("interruption expected revision field missing")?;
                let revocation_ref = data
                    .get("revocation_ref")
                    .ok_or("interruption revocation reference field missing")?;
                let reason = data
                    .get("reason")
                    .and_then(Value::as_str)
                    .ok_or("interruption reason missing")?;
                if reason.trim().is_empty() || !revocation_ref.is_null() {
                    return Err("interruption reason or revocation reference is invalid".into());
                }
                let request = serde_json::json!({
                    "intent_id":intent_id,
                    "work_id":id,
                    "cause":cause,
                    "reason":data.get("reason").ok_or("interruption reason missing")?,
                    "expected_revision_hash":expected_revision,
                    "revocation_ref":revocation_ref,
                });
                let expected_request_hash = sha256(&serde_json::json!({
                    "schema":"ozagia.outcomes.request.v1",
                    "event":"work.interrupted",
                    "intent_id":intent_id,
                    "request":request,
                }))?;
                if data.get("request_hash").and_then(Value::as_str)
                    != Some(expected_request_hash.as_str())
                {
                    return Err("work interruption request hash is invalid".into());
                }
                let attempt_id = data.get("attempt_id").and_then(Value::as_str);
                match (attempts.get(id), attempt_id) {
                    (None, None)
                        if data.get("attempt_from_state") == Some(&Value::Null)
                            && data.get("attempt_lease_generation") == Some(&Value::Null)
                            && data.get("attempt_outcome") == Some(&Value::Null) => {}
                    (Some(attempt), Some(value))
                        if attempt.id == value
                            && data.get("attempt_from_state").and_then(Value::as_str)
                                == Some(attempt.state.as_str())
                            && data.get("attempt_lease_generation").and_then(Value::as_u64)
                                == Some(attempt.lease_generation.unwrap_or(1))
                            && data.get("attempt_outcome").and_then(Value::as_str)
                                == Some(if cause == "timeout" {
                                    "failed"
                                } else {
                                    "cancelled"
                                }) =>
                    {
                        attempts.remove(id);
                    }
                    _ => return Err("interruption does not match active attempt".into()),
                }
                row.state = target.to_owned();
                row.last_seq = seq;
            }
            _ => {
                let affects_work = (event.starts_with("work.") && event != "work.added")
                    || (event.starts_with("attempt.")
                        && !matches!(
                            event,
                            "attempt.queued" | "attempt.started" | "attempt.finished"
                        ))
                    || matches!(
                        event,
                        "workflow.branch_selected" | "study.work_skipped" | "study.preclaim_failed"
                    );
                if affects_work {
                    return Err(format!("unsupported work lifecycle event: {event}"));
                }
            }
        }
        prior_records.insert(required_string(&record, "record_id")?.to_owned(), record);
    }
    if !intent_seen {
        return Err(format!("intent not found: {intent_id}"));
    }
    for row in &mut evidence {
        row["stale"] = Value::Bool(
            row.get("revision_hash").and_then(Value::as_str) != Some(current_revision.as_str()),
        );
    }
    let rows: Vec<Value> = work
        .values()
        .map(|row| {
            serde_json::json!({
                "work_id": row.id, "title": row.title, "kind": row.kind,
                "state": row.state, "last_seq": row.last_seq,
                "revision": row.revision,
                "revision_hash": row.revision_hash,
                "stale": row.state == "stale" || row.revision_hash != current_revision
            })
        })
        .collect();
    Ok(
        serde_json::json!({"intent_id":intent_id,"intent_state":intent_state,"cursor":summary["cursor"],"journal_head_hash":summary["head_hash"],            "work": rows,
            "evidence": evidence,
            "attempts": attempts.iter().map(|(work_id, attempt)| serde_json::json!({
                "attempt_id": attempt.id,
                "work_id": work_id,
                "state": attempt.state,
                "revision": attempt.revision,
                "revision_hash": attempt.revision_hash,
                "last_seq": attempt.last_seq,
                "stale": attempt.revision_hash != current_revision
                    || work.get(work_id).is_some_and(|row| row.state == "stale")
            })).collect::<Vec<_>>(),"authority":"read_only_projection"}),
    )
}

fn bounded_value(value: &Value, depth: usize, nodes: &mut usize) -> Result<(), String> {
    *nodes += 1;
    if depth > 8 || *nodes > 512 {
        return Err("journal payload exceeds canonical structure bounds".into());
    }
    match value {
        Value::Array(values) => {
            for item in values {
                bounded_value(item, depth + 1, nodes)?;
            }
        }
        Value::Object(values) => {
            for item in values.values() {
                bounded_value(item, depth + 1, nodes)?;
            }
        }
        _ => {}
    }
    Ok(())
}

fn valid_token(value: &str, max: usize, extra: &str) -> bool {
    value
        .as_bytes()
        .first()
        .is_some_and(u8::is_ascii_alphanumeric)
        && value.len() <= max
        && value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || extra.as_bytes().contains(&byte))
}

fn valid_record_id(value: &str) -> bool {
    let Some((prefix, suffix)) = value.split_once('-') else {
        return false;
    };
    if prefix != "or" {
        return false;
    }
    let Some((sequence, digest)) = suffix.split_once('-') else {
        return false;
    };
    sequence.len() >= 8
        && sequence.bytes().all(|byte| byte.is_ascii_digit())
        && digest.len() == 12
        && digest
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn canonical_text(value: &str, limit: usize, empty_allowed: bool) -> bool {
    let normalized = value.split_whitespace().collect::<Vec<_>>().join(" ");
    value.chars().count() <= limit
        && (empty_allowed || !normalized.is_empty())
        && normalized == value
}

fn valid_hash(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn valid_evidence_refs(value: Option<&Value>) -> bool {
    let Some(Value::Array(values)) = value else {
        return false;
    };
    if values.is_empty() || values.len() > 64 {
        return false;
    }
    let mut unique = std::collections::BTreeSet::new();
    for value in values {
        let Some(reference) = value.as_str() else {
            return false;
        };
        let normalized = reference.split_whitespace().collect::<Vec<_>>().join(" ");
        if normalized.is_empty() || normalized.chars().count() > 512 {
            return false;
        }
        unique.insert(normalized);
    }
    !unique.is_empty()
}

fn canonical(value: &Value) -> Result<String, String> {
    match value {
        Value::Null | Value::Bool(_) | Value::String(_) => {}
        Value::Number(number) if number.as_i64().is_some() => {}
        Value::Number(_) => return Err("journal number is not an integer".into()),
        Value::Array(values) => {
            for value in values {
                canonical(value)?;
            }
        }
        Value::Object(values) => {
            for value in values.values() {
                canonical(value)?;
            }
        }
    }
    serde_json::to_string(value).map_err(|error| error.to_string())
}

fn sha256(value: &Value) -> Result<String, String> {
    let bytes = canonical(value)?.into_bytes();
    Ok(format!("{:x}", Sha256::digest(bytes)))
}

fn required_string<'a>(record: &'a Value, field: &str) -> Result<&'a str, String> {
    record
        .get(field)
        .and_then(Value::as_str)
        .ok_or_else(|| format!("journal {field} must be a string"))
}

fn inspect_journal(bytes: &[u8]) -> Result<Value, String> {
    if bytes.len() as u64 > MAX_JOURNAL_BYTES {
        return Err("outcomes journal exceeds 64 MiB".into());
    }
    if bytes.is_empty() {
        return Ok(
            serde_json::json!({"cursor":0,"records":0,"intents":0,"events":{},"head_hash":null}),
        );
    }
    if !bytes.ends_with(b"\n") {
        return Err("outcomes journal has a torn final record".into());
    }
    let text =
        std::str::from_utf8(bytes).map_err(|error| format!("journal is not UTF-8: {error}"))?;
    let mut previous: Option<String> = None;
    let mut intents = std::collections::BTreeSet::new();
    let mut events = std::collections::BTreeMap::<String, u64>::new();
    let mut count = 0u64;
    for (index, line) in text[..text.len() - 1].split('\n').enumerate() {
        if line.is_empty() || line.len() > MAX_RECORD_BYTES {
            return Err(format!(
                "journal line {} is empty or exceeds 32 KiB",
                index + 1
            ));
        }
        let record: Value = serde_json::from_str(line)
            .map_err(|error| format!("journal line {} is invalid JSON: {error}", index + 1))?;
        let object = record
            .as_object()
            .ok_or_else(|| format!("journal line {} is not an object", index + 1))?;
        let fields: std::collections::BTreeSet<&str> = object.keys().map(String::as_str).collect();
        let expected: std::collections::BTreeSet<&str> = [
            "schema",
            "seq",
            "record_id",
            "event",
            "intent_id",
            "actor",
            "timestamp",
            "correlation_id",
            "causation_id",
            "payload",
            "idempotency_key",
            "prev_hash",
            "record_hash",
        ]
        .into_iter()
        .collect();
        if fields != expected {
            return Err(format!(
                "journal line {} has unsupported envelope fields",
                index + 1
            ));
        }
        if canonical(&record).map_err(|error| format!("journal line {}: {error}", index + 1))?
            != line
        {
            return Err(format!("journal line {} is not canonical JSON", index + 1));
        }
        if required_string(&record, "schema")? != "ozagia.outcomes.record.v1" {
            return Err(format!("journal line {} has unsupported schema", index + 1));
        }
        let seq = record
            .get("seq")
            .filter(|value| value.as_i64().is_some_and(|number| number > 0))
            .and_then(Value::as_u64)
            .ok_or_else(|| format!("journal line {} has invalid sequence", index + 1))?;
        let event = required_string(&record, "event")?;
        let intent = required_string(&record, "intent_id")?;
        let actor = required_string(&record, "actor")?;
        let key = required_string(&record, "idempotency_key")?;
        let record_id = required_string(&record, "record_id")?;
        let timestamp = record.get("timestamp").and_then(Value::as_i64);
        let payload = record.get("payload").and_then(Value::as_object);
        let optional_refs_valid = ["correlation_id", "causation_id"].iter().all(|field| {
            record.get(*field).is_some_and(|value| {
                value.is_null()
                    || value.as_str().is_some_and(|s| {
                        s.split_whitespace()
                            .collect::<Vec<_>>()
                            .join(" ")
                            .chars()
                            .count()
                            <= 512
                    })
            })
        });
        let event_valid = matches!(
            event,
            "intent.submitted"
                | "intent.revised"
                | "intent.transitioned"
                | "work.added"
                | "work.transitioned"
                | "work.stale"
                | "work.interrupted"
                | "work.cancellation_requested"
                | "work.cancellation_finalized"
                | "attempt.queued"
                | "attempt.started"
                | "attempt.finished"
                | "event.appended"
                | "gate.created"
                | "decision.recorded"
                | "evidence.recorded"
                | "effect.recorded"
                | "outcome.recorded"
                | "project.linked"
                | "project.unlinked"
                | "project.scope_granted"
                | "project.scope_revoked"
                | "project.backend_mapped"
                | "project.backend_conflict"
                | "project.backend_effect_terminal"
                | "workflow.graph_set"
                | "workflow.branch_selected"
                | "workflow.consultation_resolved"
                | "study.work_skipped"
                | "study.registration_committed"
                | "study.runtime_binding_committed"
                | "study.packet_released"
                | "study.score_committed"
                | "study.preclaim_failed"
                | "quota.admitted"
                | "quota.settled"
                | "inference.authorized"
                | "inference.request_started"
                | "inference.receipt"
        );
        if timestamp.map_or(true, |value| value < 0)
            || payload.is_none()
            || !valid_token(intent, 128, "_.:-")
            || !valid_token(key, 192, "_.:-")
            || !event_valid
            || actor
                .split_whitespace()
                .collect::<Vec<_>>()
                .join(" ")
                .is_empty()
            || actor
                .split_whitespace()
                .collect::<Vec<_>>()
                .join(" ")
                .chars()
                .count()
                > 200
            || !optional_refs_valid
            || !record_id.starts_with("or-")
            || !valid_record_id(record_id)
        {
            return Err(format!(
                "journal line {} has invalid envelope fields",
                index + 1
            ));
        }
        let payload_value = Value::Object(payload.unwrap().clone());
        let payload_text = canonical(&payload_value)?;
        let mut nodes = 0;
        bounded_value(&payload_value, 0, &mut nodes)?;
        if payload_text.len() > MAX_PAYLOAD_BYTES {
            return Err(format!("journal line {} payload exceeds 16 KiB", index + 1));
        }
        if seq != count + 1 {
            return Err(format!("journal sequence gap at line {}", index + 1));
        }
        let prev = record.get("prev_hash").ok_or("journal missing prev_hash")?;
        match (&previous, prev) {
            (None, Value::Null) => {}
            (Some(hash), Value::String(value)) if hash == value => {}
            _ => {
                return Err(format!(
                    "journal previous hash mismatch at line {}",
                    index + 1
                ))
            }
        }
        let stored = required_string(&record, "record_hash")?;
        let computed = {
            let mut fields = object.clone();
            fields.remove("record_hash");
            sha256(&Value::Object(fields))?
        };
        if !valid_hash(stored) {
            return Err(format!(
                "journal line {} has malformed record hash",
                index + 1
            ));
        }
        if record
            .get("prev_hash")
            .and_then(Value::as_str)
            .is_some_and(|hash| !valid_hash(hash))
        {
            return Err(format!(
                "journal line {} has malformed previous hash",
                index + 1
            ));
        }
        if stored != computed {
            return Err(format!(
                "journal record hash mismatch at line {}",
                index + 1
            ));
        }
        let mut base = Map::new();
        for key in [
            "schema",
            "seq",
            "event",
            "intent_id",
            "actor",
            "timestamp",
            "correlation_id",
            "causation_id",
            "payload",
            "idempotency_key",
            "prev_hash",
        ] {
            base.insert(
                key.into(),
                record
                    .get(key)
                    .cloned()
                    .ok_or_else(|| format!("journal missing {key}"))?,
            );
        }
        let id_hash = sha256(&Value::Object(base))?;
        let wanted_id = format!("or-{seq:08}-{}", &id_hash[..12]);
        if required_string(&record, "record_id")? != wanted_id {
            return Err(format!("journal record id mismatch at line {}", index + 1));
        }
        let event = required_string(&record, "event")?.to_owned();
        let intent = required_string(&record, "intent_id")?.to_owned();
        *events.entry(event).or_default() += 1;
        intents.insert(intent);
        previous = Some(stored.to_owned());
        count += 1;
    }
    Ok(
        serde_json::json!({"cursor":count,"records":count,"intents":intents.len(),"events":events,"head_hash":previous}),
    )
}

#[allow(clippy::items_after_test_module)]
#[cfg(test)]
mod journal_tests {
    use super::*;

    fn record(seq: u64, previous: Option<&str>) -> Value {
        let mut base = serde_json::json!({
            "schema":"ozagia.outcomes.record.v1", "seq":seq,
            "event":"event.appended", "intent_id":"intent-1", "actor":"test",
            "timestamp":1, "correlation_id":null, "causation_id":null,
            "payload":{"schema":"ozagia.outcomes.event.v1","name":"probe","data":{}},
            "idempotency_key":format!("probe-{seq}"), "prev_hash":previous
        })
        .as_object()
        .unwrap()
        .clone();
        let id_hash = sha256(&Value::Object(base.clone())).unwrap();
        let id = format!("or-{seq:08}-{}", &id_hash[..12]);
        base.insert("record_id".into(), Value::String(id));
        let hash = sha256(&Value::Object(base.clone())).unwrap();
        base.insert("record_hash".into(), Value::String(hash));
        Value::Object(base)
    }

    fn journal(records: &[Value]) -> Vec<u8> {
        let mut output = String::new();
        for record in records {
            output.push_str(&canonical(record).unwrap());
            output.push(char::from(10));
        }
        output.into_bytes()
    }

    fn resign(record: &mut Value) {
        let object = record.as_object_mut().unwrap();
        object.remove("record_id");
        object.remove("record_hash");
        let mut base = Map::new();
        for key in [
            "schema",
            "seq",
            "event",
            "intent_id",
            "actor",
            "timestamp",
            "correlation_id",
            "causation_id",
            "payload",
            "idempotency_key",
            "prev_hash",
        ] {
            base.insert(key.into(), object[key].clone());
        }
        let id_hash = sha256(&Value::Object(base)).unwrap();
        let seq = object["seq"].as_u64().unwrap();
        object.insert(
            "record_id".into(),
            Value::String(format!("or-{seq:08}-{}", &id_hash[..12])),
        );
        let hash = sha256(&Value::Object(object.clone())).unwrap();
        object.insert("record_hash".into(), Value::String(hash));
    }

    #[test]
    fn verifies_current_python_record_envelope_and_chain() {
        let first = record(1, None);
        let first_hash = required_string(&first, "record_hash").unwrap().to_owned();
        let second = record(2, Some(&first_hash));
        let summary = inspect_journal(&journal(&[first, second])).unwrap();
        assert_eq!(summary["cursor"], 2);
        assert_eq!(summary["records"], 2);
        assert_eq!(summary["intents"], 1);
        assert_eq!(
            summary["head_hash"],
            required_string(&record(2, Some(&first_hash)), "record_hash").unwrap()
        );
    }

    fn revision_payload(
        intent: &str,
        revision: u64,
        parent: Option<&str>,
        requested: &str,
    ) -> Value {
        let mut payload = serde_json::json!({
            "schema":"ozagia.outcomes.intent_revision.v1", "intent_id":intent,
            "revision":revision, "parent":parent, "revision_hash":"",
            "requested_outcome":requested, "criteria":[], "context_refs":[],
            "project_ref":null, "interpretation":null, "principal":"test",
            "conversation_ref":null, "reason":"submitted", "request_hash":"fixture"
        });
        let object = payload.as_object_mut().unwrap();
        let mut semantic = Map::new();
        for key in [
            "schema",
            "intent_id",
            "revision",
            "parent",
            "requested_outcome",
            "criteria",
            "context_refs",
            "project_ref",
            "interpretation",
            "principal",
            "conversation_ref",
            "reason",
        ] {
            semantic.insert(key.to_owned(), object[key].clone());
        }
        object.insert(
            "revision_hash".into(),
            Value::String(sha256(&Value::Object(semantic)).unwrap()),
        );
        payload
    }

    fn lifecycle_record(seq: u64, previous: Option<&str>, event: &str, payload: Value) -> Value {
        let mut value = record(seq, previous);
        value["event"] = Value::String(event.to_owned());
        value["payload"] = payload;
        resign(&mut value);
        value
    }

    #[test]
    fn projects_current_evidence_and_rejects_malformed_payloads() {
        let intent = lifecycle_record(
            1,
            None,
            "intent.submitted",
            revision_payload("intent-1", 1, None, "work"),
        );
        let revision = intent["payload"]["revision_hash"]
            .as_str()
            .unwrap()
            .to_owned();
        let evidence_payload = serde_json::json!({
            "schema":"ozagia.outcomes.evidence_reference.v1",
            "source":"native-worker",
            "revision_hash":revision.clone(),
            "refs":["attempt-1"],
            "detail":"{\"worker_telemetry\":{\"tokens_in\":20}}"
        });
        let evidence = lifecycle_record(
            2,
            Some(intent["record_hash"].as_str().unwrap()),
            "evidence.recorded",
            evidence_payload.clone(),
        );
        let projected = project_work(&journal(&[intent.clone(), evidence]), "intent-1").unwrap();
        assert_eq!(projected["evidence"].as_array().unwrap().len(), 1);
        assert_eq!(projected["evidence"][0]["seq"], 2);
        assert_eq!(
            projected["evidence"][0]["detail"],
            evidence_payload["detail"]
        );
        assert_eq!(projected["evidence"][0]["stale"], false);

        let revised_payload = revision_payload("intent-1", 2, Some(&revision), "revised work");
        let revised = lifecycle_record(
            2,
            Some(intent["record_hash"].as_str().unwrap()),
            "intent.revised",
            revised_payload,
        );
        let historical_evidence = lifecycle_record(
            3,
            Some(revised["record_hash"].as_str().unwrap()),
            "evidence.recorded",
            evidence_payload.clone(),
        );
        let historical = project_work(
            &journal(&[intent.clone(), revised.clone(), historical_evidence]),
            "intent-1",
        )
        .unwrap();
        assert_eq!(historical["evidence"][0]["stale"], true);

        let mut unknown_revision = evidence_payload;
        unknown_revision["revision_hash"] = Value::String("f".repeat(64));
        let unknown = lifecycle_record(
            2,
            Some(intent["record_hash"].as_str().unwrap()),
            "evidence.recorded",
            unknown_revision,
        );
        assert!(
            project_work(&journal(&[intent.clone(), unknown]), "intent-1")
                .unwrap_err()
                .contains("not a known intent revision")
        );

        let mut valid_refs = serde_json::json!({
            "schema":"ozagia.outcomes.evidence_reference.v1",
            "source":"native-worker",
            "revision_hash":revision.clone(),
            "refs":(0..64).map(|index| format!("attempt-{index}")).collect::<Vec<_>>(),
            "detail":"valid"
        });
        let refs_at_bound = lifecycle_record(
            2,
            Some(intent["record_hash"].as_str().unwrap()),
            "evidence.recorded",
            valid_refs.clone(),
        );
        let boundary =
            project_work(&journal(&[intent.clone(), refs_at_bound]), "intent-1").unwrap();
        assert_eq!(
            boundary["evidence"][0]["refs"].as_array().unwrap().len(),
            64
        );
        valid_refs["refs"] = serde_json::json!((0..65)
            .map(|index| format!("attempt-{index}"))
            .collect::<Vec<_>>());
        let too_many_refs = lifecycle_record(
            2,
            Some(intent["record_hash"].as_str().unwrap()),
            "evidence.recorded",
            valid_refs,
        );
        assert!(
            project_work(&journal(&[intent.clone(), too_many_refs]), "intent-1")
                .unwrap_err()
                .contains("exceed canonical bound")
        );

        for (field, value, message) in [
            (
                "source",
                Value::String("  source  ".into()),
                "source is malformed",
            ),
            (
                "refs",
                serde_json::json!(["duplicate", "duplicate"]),
                "duplicated",
            ),
            (
                "detail",
                Value::String("x".repeat(2001)),
                "detail is malformed",
            ),
            (
                "detail",
                Value::String("🙂".repeat(2001)),
                "detail is malformed",
            ),
        ] {
            let mut invalid = serde_json::json!({
                "schema":"ozagia.outcomes.evidence_reference.v1",
                "source":"native-worker",
                "revision_hash":revision,
                "refs":["attempt-1"],
                "detail":"valid"
            });
            invalid[field] = value;
            let bad = lifecycle_record(
                2,
                Some(intent["record_hash"].as_str().unwrap()),
                "evidence.recorded",
                invalid,
            );
            assert!(project_work(&journal(&[intent.clone(), bad]), "intent-1")
                .unwrap_err()
                .contains(message));
        }

        let mut malformed = serde_json::json!({
            "schema":"ozagia.outcomes.evidence_reference.v1",
            "source":"native-worker",
            "revision_hash":revision.clone(),
            "refs":["attempt-1"],
            "detail":"valid"
        });
        malformed["detail"] = Value::Bool(true);
        let malformed = lifecycle_record(
            2,
            Some(intent["record_hash"].as_str().unwrap()),
            "evidence.recorded",
            malformed,
        );
        assert!(project_work(&journal(&[intent, malformed]), "intent-1")
            .unwrap_err()
            .contains("evidence detail is malformed"));
    }

    #[test]
    fn projects_pinned_work_and_refuses_impossible_or_unsupported_lifecycle() {
        let intent_payload = revision_payload("intent-1", 1, None, "work");
        let revision = intent_payload["revision_hash"].as_str().unwrap().to_owned();
        let work_payload = serde_json::json!({
            "schema":"ozagia.outcomes.work.v1", "work_id":"work-1",
            "title":"Task", "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
        });
        let first = lifecycle_record(1, None, "intent.submitted", intent_payload);
        let first_hash = required_string(&first, "record_hash").unwrap().to_owned();
        let second = lifecycle_record(2, Some(&first_hash), "work.added", work_payload);
        let second_hash = required_string(&second, "record_hash").unwrap().to_owned();
        let projected =
            project_work(&journal(&[first.clone(), second.clone()]), "intent-1").unwrap();

        let mut forged_payload = revision_payload("intent-1", 1, None, "work");
        forged_payload["requested_outcome"] = Value::String("different meaning".into());
        let forged = lifecycle_record(1, None, "intent.submitted", forged_payload);
        assert!(project_work(&journal(&[forged]), "intent-1")
            .unwrap_err()
            .contains("semantic hash mismatch"));
        assert_eq!(projected["cursor"], 2);
        assert_eq!(projected["work"][0]["state"], "queued");
        assert_eq!(projected["work"][0]["stale"], false);

        let impossible = lifecycle_record(
            3,
            Some(&second_hash),
            "work.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.work_transition.v1", "work_id":"work-1",
                "from_state":"queued", "to_state":"completed", "reason":null, "revision_ref":null
            }),
        );
        assert!(project_work(
            &journal(&[first.clone(), second.clone(), impossible]),
            "intent-1"
        )
        .unwrap_err()
        .contains("canonical lifecycle"));

        let unsupported = lifecycle_record(
            3,
            Some(&second_hash),
            "work.cancellation_requested",
            serde_json::json!({
                "schema":"ozagia.outcomes.work_cancellation_request.v1", "work_id":"work-1"
            }),
        );
        assert!(
            project_work(&journal(&[first, second, unsupported]), "intent-1")
                .unwrap_err()
                .contains("unsupported work lifecycle")
        );
    }

    #[test]
    fn projects_queued_attempt_start_and_finish() {
        let initial_revision = revision_payload("intent-1", 1, None, "work");
        let revision = initial_revision["revision_hash"]
            .as_str()
            .unwrap()
            .to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial_revision);
        let h1 = required_string(&first, "record_hash").unwrap().to_owned();
        let second = lifecycle_record(
            2,
            Some(&h1),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h2 = required_string(&second, "record_hash").unwrap().to_owned();
        let third = lifecycle_record(
            3,
            Some(&h2),
            "attempt.queued",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1", "work_id":"work-1",
            "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h3 = required_string(&third, "record_hash").unwrap().to_owned();
        let queued_projection = project_work(
            &journal(&[first.clone(), second.clone(), third.clone()]),
            "intent-1",
        )
        .unwrap();
        assert_eq!(queued_projection["attempts"][0]["state"], "queued");
        assert_eq!(queued_projection["attempts"][0]["revision"], 1);
        let fourth = lifecycle_record(
            4,
            Some(&h3),
            "attempt.started",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1", "work_id":"work-1",
            "revision":1, "revision_hash":revision, "previous_state":"queued"
            }),
        );
        let h4 = required_string(&fourth, "record_hash").unwrap().to_owned();
        let finish_request = serde_json::json!({
            "intent_id":"intent-1", "attempt_id":"attempt-1", "outcome":"succeeded",
            "detail":null, "evidence_refs":[], "lease_generation":null
        });
        let finish_request_hash = sha256(&serde_json::json!({
            "schema":"ozagia.outcomes.request.v1", "event":"attempt.finished",
            "intent_id":"intent-1", "request":finish_request
        }))
        .unwrap();
        let fifth = lifecycle_record(
            5,
            Some(&h4),
            "attempt.finished",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1", "work_id":"work-1",
                "revision":1, "revision_hash":revision, "state":"terminal", "outcome":"succeeded",
            "detail":null, "evidence_refs":[], "lease_generation":1,
            "request_hash":finish_request_hash
            }),
        );
        let result = project_work(
            &journal(&[first.clone(), second.clone(), third, fourth, fifth]),
            "intent-1",
        )
        .unwrap();
        assert_eq!(result["work"][0]["state"], "completed");
        assert_eq!(result["cursor"], 5);

        let bad_revision = lifecycle_record(
            2,
            Some(&h1),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-2", "title":"Bad revision",
                "kind":"task", "revision":2, "revision_hash":revision, "state":"queued"
            }),
        );
        assert!(
            project_work(&journal(&[first.clone(), bad_revision]), "intent-1")
                .unwrap_err()
                .contains("unique queued work item")
        );

        let invalid_timeout = lifecycle_record(
            3,
            Some(&h2),
            "work.interrupted",
            serde_json::json!({
                "schema":"ozagia.outcomes.work_interruption.v1", "work_id":"work-1",
                "from_state":"queued", "to_state":"failed", "cause":"timeout",
                "reason":"timeout", "revision_hash":revision, "expected_revision_hash":revision,
                "revocation_ref":null, "attempt_id":null, "attempt_from_state":null,
                "attempt_lease_generation":null, "attempt_outcome":null, "request_hash":"x"
            }),
        );
        assert!(
            project_work(&journal(&[first, second, invalid_timeout]), "intent-1")
                .unwrap_err()
                .contains("cause and source state")
        );
    }

    #[test]
    fn interruption_replay_closes_only_the_matching_active_attempt() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let revision = initial["revision_hash"].as_str().unwrap().to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let h1 = required_string(&first, "record_hash").unwrap().to_owned();
        let work = lifecycle_record(
            2,
            Some(&h1),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h2 = required_string(&work, "record_hash").unwrap().to_owned();
        let started = lifecycle_record(
            3,
            Some(&h2),
            "attempt.started",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1",
                "work_id":"work-1", "revision":1, "revision_hash":revision,
                "lease_generation":1
            }),
        );
        let h3 = required_string(&started, "record_hash").unwrap().to_owned();
        let interruption = |attempt_id: &str| {
            let request = serde_json::json!({
                "intent_id":"intent-1", "work_id":"work-1", "cause":"operator_stop",
                "reason":"operator stop", "expected_revision_hash":null, "revocation_ref":null
            });
            let request_hash = sha256(&serde_json::json!({
                "schema":"ozagia.outcomes.request.v1", "event":"work.interrupted",
                "intent_id":"intent-1", "request":request
            }))
            .unwrap();
            lifecycle_record(
                4,
                Some(&h3),
                "work.interrupted",
                serde_json::json!({
                    "schema":"ozagia.outcomes.work_interruption.v1", "work_id":"work-1",
                    "from_state":"running", "to_state":"cancelled", "cause":"operator_stop",
                    "reason":"operator stop", "revision_hash":revision,
                    "expected_revision_hash":null, "revocation_ref":null,
                    "attempt_id":attempt_id, "attempt_from_state":"running",
                    "attempt_lease_generation":1, "attempt_outcome":"cancelled",
                    "request_hash":request_hash
                }),
            )
        };
        let projected = project_work(
            &journal(&[
                first.clone(),
                work.clone(),
                started.clone(),
                interruption("attempt-1"),
            ]),
            "intent-1",
        )
        .unwrap();
        assert_eq!(projected["work"][0]["state"], "cancelled");
        assert_eq!(projected["attempts"], serde_json::json!([]));
        assert_eq!(projected["cursor"], 4);

        assert!(project_work(
            &journal(&[
                first.clone(),
                work.clone(),
                started.clone(),
                interruption("competing-attempt")
            ]),
            "intent-1",
        )
        .unwrap_err()
        .contains("does not match active attempt"));

        let mut tampered = interruption("attempt-1");
        tampered["payload"]["reason"] = Value::String("different reason".into());
        resign(&mut tampered);
        assert!(project_work(
            &journal(&[first.clone(), work.clone(), started.clone(), tampered]),
            "intent-1",
        )
        .unwrap_err()
        .contains("request hash is invalid"));

        let mut extended = interruption("attempt-1");
        extended["payload"]["unrecognized"] = Value::Bool(true);
        resign(&mut extended);
        assert!(
            project_work(&journal(&[first, work, started, extended]), "intent-1",)
                .unwrap_err()
                .contains("unknown or missing fields")
        );
    }

    #[test]
    fn queued_attempt_start_must_retain_its_lease_generation() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let revision = initial["revision_hash"].as_str().unwrap().to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let h1 = required_string(&first, "record_hash").unwrap().to_owned();
        let work = lifecycle_record(
            2,
            Some(&h1),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h2 = required_string(&work, "record_hash").unwrap().to_owned();
        let queued = lifecycle_record(
            3,
            Some(&h2),
            "attempt.queued",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1",
                "work_id":"work-1", "revision":1, "revision_hash":revision,
                "state":"queued", "lease_generation":7
            }),
        );
        let h3 = required_string(&queued, "record_hash").unwrap().to_owned();
        let started = lifecycle_record(
            4,
            Some(&h3),
            "attempt.started",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1",
                "work_id":"work-1", "revision":1, "revision_hash":revision,
                "previous_state":"queued", "lease_generation":8
            }),
        );
        assert!(
            project_work(&journal(&[first, work, queued, started]), "intent-1",)
                .unwrap_err()
                .contains("attempt start does not match queued attempt")
        );
    }

    #[test]
    fn attempt_finish_must_match_running_lease_generation() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let revision = initial["revision_hash"].as_str().unwrap().to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let h1 = required_string(&first, "record_hash").unwrap().to_owned();
        let work = lifecycle_record(
            2,
            Some(&h1),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h2 = required_string(&work, "record_hash").unwrap().to_owned();
        let started = lifecycle_record(
            3,
            Some(&h2),
            "attempt.started",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1",
                "work_id":"work-1", "revision":1, "revision_hash":revision,
                "lease_generation":7
            }),
        );
        let h3 = required_string(&started, "record_hash").unwrap().to_owned();
        let finish_request = serde_json::json!({
            "intent_id":"intent-1", "attempt_id":"attempt-1", "outcome":"failed",
            "detail":null, "evidence_refs":[], "lease_generation":null
        });
        let finish_request_hash = sha256(&serde_json::json!({
            "schema":"ozagia.outcomes.request.v1", "event":"attempt.finished",
            "intent_id":"intent-1", "request":finish_request
        }))
        .unwrap();
        let mut finished = lifecycle_record(
            4,
            Some(&h3),
            "attempt.finished",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1",
                "work_id":"work-1", "revision":1, "revision_hash":revision,
                "state":"terminal", "outcome":"failed", "detail":null, "evidence_refs":[],
                "lease_generation":8, "request_hash":finish_request_hash
            }),
        );
        assert!(project_work(
            &journal(&[
                first.clone(),
                work.clone(),
                started.clone(),
                finished.clone()
            ]),
            "intent-1",
        )
        .unwrap_err()
        .contains("lease generation does not match active attempt"));

        finished["payload"]["lease_generation"] = serde_json::json!(7);
        finished["payload"]["detail"] = serde_json::json!("changed after dispatch");
        resign(&mut finished);
        assert!(
            project_work(&journal(&[first, work, started, finished]), "intent-1")
                .unwrap_err()
                .contains("attempt finish request hash is invalid")
        );
    }

    #[test]
    fn terminal_intent_cannot_accept_new_work_or_attempts() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let first_hash = required_string(&first, "record_hash").unwrap().to_owned();
        let cancelled = lifecycle_record(
            2,
            Some(&first_hash),
            "intent.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.intent_transition.v1",
                "from_state":"accepted", "to_state":"cancelled", "reason":"operator stop",
                "outcome_ref":null, "decision_ref":null, "request_hash":"fixture"
            }),
        );
        let second_hash = required_string(&cancelled, "record_hash")
            .unwrap()
            .to_owned();
        let late_work = lifecycle_record(
            3,
            Some(&second_hash),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1,
                "revision_hash":first["payload"]["revision_hash"], "state":"queued"
            }),
        );

        assert_eq!(
            project_work(&journal(&[first.clone(), cancelled.clone()]), "intent-1").unwrap()
                ["intent_state"],
            "cancelled"
        );
        assert!(project_work(
            &journal(&[first.clone(), cancelled.clone(), late_work]),
            "intent-1"
        )
        .unwrap_err()
        .contains("work addition follows an inactive intent"));

        let work_payload = serde_json::json!({
            "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
            "kind":"task", "revision":1,
            "revision_hash":first["payload"]["revision_hash"], "state":"queued"
        });
        let added = lifecycle_record(2, Some(&first_hash), "work.added", work_payload);
        let added_hash = required_string(&added, "record_hash").unwrap().to_owned();
        let cancelled = lifecycle_record(
            3,
            Some(&added_hash),
            "intent.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.intent_transition.v1",
                "from_state":"accepted", "to_state":"cancelled", "reason":"operator stop",
                "outcome_ref":null, "decision_ref":null, "request_hash":"fixture"
            }),
        );
        let cancelled_hash = required_string(&cancelled, "record_hash")
            .unwrap()
            .to_owned();
        let attempt = lifecycle_record(
            4,
            Some(&cancelled_hash),
            "attempt.queued",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1",
                "work_id":"work-1", "revision":1,
                "revision_hash":first["payload"]["revision_hash"], "state":"queued"
            }),
        );
        assert!(project_work(
            &journal(&[first.clone(), added.clone(), cancelled.clone(), attempt]),
            "intent-1"
        )
        .unwrap_err()
        .contains("queued attempt follows an inactive intent"));

        let direct_start = lifecycle_record(
            4,
            Some(&cancelled_hash),
            "attempt.started",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-2",
                "work_id":"work-1", "revision":1,
                "revision_hash":first["payload"]["revision_hash"]
            }),
        );
        assert!(project_work(
            &journal(&[
                first.clone(),
                added.clone(),
                cancelled.clone(),
                direct_start
            ]),
            "intent-1"
        )
        .unwrap_err()
        .contains("attempt start follows an inactive intent"));

        let revised = lifecycle_record(
            4,
            Some(&cancelled_hash),
            "intent.revised",
            revision_payload(
                "intent-1",
                2,
                Some(&first["payload"]["revision_hash"].as_str().unwrap()),
                "late revision",
            ),
        );
        assert!(
            project_work(&journal(&[first, added, cancelled, revised]), "intent-1")
                .unwrap_err()
                .contains("intent revision follows a terminal transition")
        );
    }

    #[test]
    fn satisfaction_requires_prior_evidence_and_current_approval() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let revision = initial["revision_hash"].as_str().unwrap().to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let h1 = required_string(&first, "record_hash").unwrap().to_owned();
        let gate = lifecycle_record(
            2,
            Some(&h1),
            "gate.created",
            serde_json::json!({
                "schema":"ozagia.outcomes.gate.v1", "intent_id":"intent-1", "gate_id":"gate-1",
                "revision_hash":revision.clone(), "required":true
            }),
        );
        let h_gate = required_string(&gate, "record_hash").unwrap().to_owned();
        let decision = lifecycle_record(
            3,
            Some(&h_gate),
            "decision.recorded",
            serde_json::json!({
                "schema":"ozagia.outcomes.decision.v1", "intent_id":"intent-1", "gate_id":"gate-1",
                "revision_hash":revision.clone(), "decision":"approved", "evidence_refs":[]
            }),
        );
        let decision_id = required_string(&decision, "record_id").unwrap().to_owned();
        let h2 = required_string(&decision, "record_hash")
            .unwrap()
            .to_owned();
        let outcome = lifecycle_record(
            4,
            Some(&h2),
            "outcome.recorded",
            serde_json::json!({
                "schema":"ozagia.outcomes.outcome.v1", "intent_id":"intent-1", "status":"satisfied",
                "revision_hash":revision.clone(), "evidence_refs":["evidence:verified"],
                "decision_ref":decision_id, "summary":"verified"
            }),
        );
        let outcome_id = required_string(&outcome, "record_id").unwrap().to_owned();
        let h3 = required_string(&outcome, "record_hash").unwrap().to_owned();
        let transition = lifecycle_record(
            5,
            Some(&h3),
            "intent.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.intent_transition.v1",
                "from_state":"accepted", "to_state":"satisfied", "reason":"accepted",
                "outcome_ref":outcome_id, "decision_ref":decision_id, "request_hash":"fixture"
            }),
        );
        let projected = project_work(
            &journal(&[
                first.clone(),
                gate.clone(),
                decision.clone(),
                outcome.clone(),
                transition,
            ]),
            "intent-1",
        )
        .unwrap();
        assert_eq!(projected["intent_state"], "satisfied");

        let empty_evidence = lifecycle_record(
            4,
            Some(&h2),
            "outcome.recorded",
            serde_json::json!({
                "schema":"ozagia.outcomes.outcome.v1", "intent_id":"intent-1", "status":"satisfied",
                "revision_hash":revision.clone(), "evidence_refs":[],
                "decision_ref":decision_id, "summary":"unverified"
            }),
        );
        let empty_outcome_id = required_string(&empty_evidence, "record_id")
            .unwrap()
            .to_owned();
        let h3 = required_string(&empty_evidence, "record_hash")
            .unwrap()
            .to_owned();
        let invalid_transition = lifecycle_record(
            5,
            Some(&h3),
            "intent.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.intent_transition.v1",
                "from_state":"accepted", "to_state":"satisfied", "reason":"accepted",
                "outcome_ref":empty_outcome_id, "decision_ref":decision_id, "request_hash":"fixture"
            }),
        );
        assert!(project_work(
            &journal(&[
                first.clone(),
                gate.clone(),
                decision,
                empty_evidence,
                invalid_transition
            ]),
            "intent-1"
        )
        .unwrap_err()
        .contains("lacks current evidence or decision binding"));

        let rejected = lifecycle_record(
            3,
            Some(&h_gate),
            "decision.recorded",
            serde_json::json!({
                "schema":"ozagia.outcomes.decision.v1", "intent_id":"intent-1",
                "gate_id":"gate-1", "revision_hash":revision,
                "decision":"rejected", "evidence_refs":[]
            }),
        );
        let rejected_id = required_string(&rejected, "record_id").unwrap().to_owned();
        let rejected_hash = required_string(&rejected, "record_hash")
            .unwrap()
            .to_owned();
        let rejected_outcome = lifecycle_record(
            4,
            Some(&rejected_hash),
            "outcome.recorded",
            serde_json::json!({
                "schema":"ozagia.outcomes.outcome.v1", "intent_id":"intent-1",
                "status":"satisfied", "revision_hash":revision,
                "evidence_refs":["evidence:verified"], "decision_ref":rejected_id
            }),
        );
        let rejected_outcome_id = required_string(&rejected_outcome, "record_id")
            .unwrap()
            .to_owned();
        let rejected_outcome_hash = required_string(&rejected_outcome, "record_hash")
            .unwrap()
            .to_owned();
        let invalid_rejection_transition = lifecycle_record(
            5,
            Some(&rejected_outcome_hash),
            "intent.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.intent_transition.v1",
                "from_state":"accepted", "to_state":"satisfied", "reason":"accepted",
                "outcome_ref":rejected_outcome_id, "decision_ref":rejected_id,
                "request_hash":"fixture"
            }),
        );
        assert!(project_work(
            &journal(&[
                first.clone(),
                gate.clone(),
                rejected,
                rejected_outcome,
                invalid_rejection_transition
            ]),
            "intent-1"
        )
        .unwrap_err()
        .contains("lacks a current approved decision"));

        let approved_later = lifecycle_record(
            3,
            Some(&h_gate),
            "decision.recorded",
            serde_json::json!({
                "schema":"ozagia.outcomes.decision.v1", "intent_id":"intent-1",
                "gate_id":"gate-late", "revision_hash":revision,
                "decision":"approved", "evidence_refs":[]
            }),
        );
        let approved_later_id = required_string(&approved_later, "record_id")
            .unwrap()
            .to_owned();
        let approved_later_hash = required_string(&approved_later, "record_hash")
            .unwrap()
            .to_owned();
        let gate_late = lifecycle_record(
            4,
            Some(&approved_later_hash),
            "gate.created",
            serde_json::json!({
                "schema":"ozagia.outcomes.gate.v1", "intent_id":"intent-1",
                "gate_id":"gate-late", "revision_hash":revision, "required":true
            }),
        );
        let gate_late_hash = required_string(&gate_late, "record_hash")
            .unwrap()
            .to_owned();
        let outcome_late = lifecycle_record(
            5,
            Some(&gate_late_hash),
            "outcome.recorded",
            serde_json::json!({
                "schema":"ozagia.outcomes.outcome.v1", "intent_id":"intent-1",
                "status":"satisfied", "revision_hash":revision,
                "evidence_refs":["evidence:verified"], "decision_ref":approved_later_id
            }),
        );
        let outcome_late_id = required_string(&outcome_late, "record_id")
            .unwrap()
            .to_owned();
        let outcome_late_hash = required_string(&outcome_late, "record_hash")
            .unwrap()
            .to_owned();
        let transition_late = lifecycle_record(
            6,
            Some(&outcome_late_hash),
            "intent.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.intent_transition.v1",
                "from_state":"accepted", "to_state":"satisfied", "reason":"accepted",
                "outcome_ref":outcome_late_id, "decision_ref":approved_later_id,
                "request_hash":"fixture"
            }),
        );
        assert!(project_work(
            &journal(&[
                first,
                gate,
                approved_later,
                gate_late,
                outcome_late,
                transition_late
            ]),
            "intent-1"
        )
        .unwrap_err()
        .contains("no current prior gate"));
    }

    #[test]
    fn decision_wait_keeps_work_creation_eligible() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let revision = initial["revision_hash"].as_str().unwrap().to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let first_hash = required_string(&first, "record_hash").unwrap().to_owned();
        let waiting = lifecycle_record(
            2,
            Some(&first_hash),
            "intent.transitioned",
            serde_json::json!({
                "schema":"ozagia.outcomes.intent_transition.v1",
                "from_state":"accepted", "to_state":"waiting_decision", "reason":"awaiting approval",
                "outcome_ref":null, "decision_ref":null, "request_hash":"fixture"
            }),
        );
        let waiting_hash = required_string(&waiting, "record_hash").unwrap().to_owned();
        let work = lifecycle_record(
            3,
            Some(&waiting_hash),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );

        let projected = project_work(&journal(&[first, waiting, work]), "intent-1").unwrap();
        assert_eq!(projected["intent_state"], "waiting_decision");
        assert_eq!(projected["work"][0]["state"], "queued");
    }

    #[test]
    fn queued_attempt_is_stale_after_intent_revision_changes() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let revision = initial["revision_hash"].as_str().unwrap().to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let h1 = required_string(&first, "record_hash").unwrap().to_owned();
        let second = lifecycle_record(
            2,
            Some(&h1),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h2 = required_string(&second, "record_hash").unwrap().to_owned();
        let third = lifecycle_record(
            3,
            Some(&h2),
            "attempt.queued",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1", "work_id":"work-1",
                "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h3 = required_string(&third, "record_hash").unwrap().to_owned();
        let fourth = lifecycle_record(
            4,
            Some(&h3),
            "intent.revised",
            revision_payload("intent-1", 2, Some(&revision), "changed"),
        );
        let h4 = required_string(&fourth, "record_hash").unwrap().to_owned();
        let projected = project_work(
            &journal(&[first.clone(), second.clone(), third.clone(), fourth.clone()]),
            "intent-1",
        )
        .unwrap();
        assert_eq!(projected["work"][0]["stale"], true);
        assert_eq!(projected["attempts"][0]["stale"], true);

        let started = lifecycle_record(
            5,
            Some(&h4),
            "attempt.started",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1", "work_id":"work-1",
                "revision":1, "revision_hash":revision, "previous_state":"queued"
            }),
        );
        assert!(project_work(
            &journal(&[first, second, third, fourth, started]),
            "intent-1"
        )
        .unwrap_err()
        .contains("claimable pinned work"));
    }

    #[test]
    fn explicitly_staled_work_marks_queued_attempt_stale() {
        let initial = revision_payload("intent-1", 1, None, "work");
        let revision = initial["revision_hash"].as_str().unwrap().to_owned();
        let first = lifecycle_record(1, None, "intent.submitted", initial);
        let h1 = required_string(&first, "record_hash").unwrap().to_owned();
        let second = lifecycle_record(
            2,
            Some(&h1),
            "work.added",
            serde_json::json!({
                "schema":"ozagia.outcomes.work.v1", "work_id":"work-1", "title":"Task",
                "kind":"task", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h2 = required_string(&second, "record_hash").unwrap().to_owned();
        let third = lifecycle_record(
            3,
            Some(&h2),
            "attempt.queued",
            serde_json::json!({
                "schema":"ozagia.outcomes.attempt.v1", "attempt_id":"attempt-1",
                "work_id":"work-1", "revision":1, "revision_hash":revision, "state":"queued"
            }),
        );
        let h3 = required_string(&third, "record_hash").unwrap().to_owned();
        let fourth = lifecycle_record(
            4,
            Some(&h3),
            "work.stale",
            serde_json::json!({
                "schema":"ozagia.outcomes.work_transition.v1", "work_id":"work-1",
                "from_state":"queued", "to_state":"stale", "reason":"revoked",
                "revision_ref":revision
            }),
        );
        let projected =
            project_work(&journal(&[first, second, third, fourth]), "intent-1").unwrap();
        assert_eq!(projected["work"][0]["stale"], true);
        assert_eq!(projected["attempts"][0]["stale"], true);
    }

    #[test]
    fn refuses_torn_noncanonical_hash_tamper_and_sequence_gap() {
        let first = record(1, None);
        assert!(inspect_journal(b"{\"torn\":").unwrap_err().contains("torn"));
        let noncanonical = format!("{} \n", canonical(&first).unwrap());
        assert!(inspect_journal(noncanonical.as_bytes())
            .unwrap_err()
            .contains("canonical"));
        let mut bad_hash = first.clone();
        bad_hash["payload"]["data"]["x"] = Value::from(1);
        assert!(inspect_journal(&journal(&[bad_hash]))
            .unwrap_err()
            .contains("record hash"));
        let mut malformed_hash = record(1, None);
        malformed_hash["record_hash"] = Value::String("not-a-hash".into());
        assert!(inspect_journal(&journal(&[malformed_hash]))
            .unwrap_err()
            .contains("malformed record hash"));
        let gap = record(2, None);
        assert!(inspect_journal(&journal(&[gap]))
            .unwrap_err()
            .contains("sequence gap"));
        let mut invalid = record(1, None);
        invalid["intent_id"] = Value::String("bad id".into());
        resign(&mut invalid);
        assert!(inspect_journal(&journal(&[invalid]))
            .unwrap_err()
            .contains("invalid envelope fields"));

        let mut invalid_time = record(1, None);
        invalid_time["timestamp"] = Value::from(-1);
        resign(&mut invalid_time);
        assert!(inspect_journal(&journal(&[invalid_time]))
            .unwrap_err()
            .contains("invalid envelope fields"));

        let mut unknown_event = record(1, None);
        unknown_event["event"] = Value::String("invented.event".into());
        resign(&mut unknown_event);
        assert!(inspect_journal(&journal(&[unknown_event]))
            .unwrap_err()
            .contains("invalid envelope fields"));
    }
}

const MAX_INPUT_BYTES: u64 = 16 * 1024 * 1024;

fn usage() -> &'static str {
    "usage: ozagia-portfolio <brief TASK_ID|impact QUERY|critical-path|queue> < graph.json> | schedule < request.json> | journal < outcomes/journal.jsonl> | work INTENT_ID < outcomes/journal.jsonl>"
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let command = args.next().ok_or(usage())?;
    let argument = args.next();
    if args.next().is_some() {
        return Err(usage().into());
    }
    match (command.as_str(), argument.as_deref()) {
        ("journal", None) | ("schedule", None) => {}
        ("work", Some(value)) if !value.trim().is_empty() => {}
        ("brief" | "impact", Some(value)) if !value.trim().is_empty() => {}
        ("critical-path", None) | ("queue", None) => {}
        _ => return Err(usage().into()),
    }

    if command == "work" {
        let mut bytes = Vec::new();
        io::stdin()
            .take(MAX_JOURNAL_BYTES + 1)
            .read_to_end(&mut bytes)?;
        let output = project_work(&bytes, argument.as_deref().unwrap())
            .map_err(|error| format!("work projection: {error}"))?;
        serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
        println!();
        return Ok(());
    }

    if command == "journal" {
        if argument.is_some() {
            return Err(usage().into());
        }
        let mut bytes = Vec::new();
        io::stdin()
            .take(MAX_JOURNAL_BYTES + 1)
            .read_to_end(&mut bytes)?;
        let output =
            inspect_journal(&bytes).map_err(|error| format!("outcomes journal: {error}"))?;
        serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
        println!();
        return Ok(());
    }
    let mut bytes = Vec::new();
    io::stdin()
        .take(MAX_INPUT_BYTES + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_INPUT_BYTES {
        return Err("portfolio snapshot or schedule request exceeds 16 MiB".into());
    }
    if command == "schedule" {
        let mut request: Value = serde_json::from_slice(&bytes)?;
        let object = request
            .as_object_mut()
            .ok_or("schedule request must be an object")?;
        if object.len() != 2 || !object.contains_key("graph_json") || !object.contains_key("inputs")
        {
            return Err("schedule request requires exactly graph_json and inputs".into());
        }
        let graph = object
            .remove("graph_json")
            .and_then(|value| value.as_str().map(str::to_owned))
            .ok_or("graph_json must be a JSON string")?;
        let inputs: ozagia_portfolio_queue::ScheduleInputs =
            serde_json::from_value(object.remove("inputs").ok_or("schedule inputs missing")?)?;
        let queue = ozagia_portfolio_queue::project(&graph)?;
        let preview = ozagia_portfolio_queue::schedule_preview(&queue, inputs)?;
        serde_json::to_writer_pretty(io::stdout().lock(), &preview)?;
        println!();
        return Ok(());
    }
    let graph = std::str::from_utf8(&bytes)?;
    let output = match (command.as_str(), argument) {
        ("brief", Some(task_id)) => {
            let value: Value =
                serde_json::from_str(&ozagia_portfolio_view::brief(graph, &task_id)?)?;
            value
        }
        ("impact", Some(query)) => {
            let value: Value =
                serde_json::from_str(&ozagia_portfolio_view::impact(graph, &query)?)?;
            value
        }
        ("critical-path", None) => {
            serde_json::from_str(&ozagia_portfolio_view::critical_path(graph)?)?
        }
        ("queue", None) => serde_json::to_value(ozagia_portfolio_queue::project(graph)?)?,
        _ => return Err(usage().into()),
    };
    serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
    println!();
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("ozagia-portfolio: {error}");
        std::process::exit(2);
    }
}
