//! Read-only structural validation and paging for Python outcome journals.
//!
//! This crate verifies envelope schemas, canonical JSON, per-record hashes,
//! sequence continuity and the previous-hash chain. It intentionally does not
//! materialize domain state or mutate/recover a torn tail.

use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeSet, HashMap};
use unicode_normalization::UnicodeNormalization;

pub const RECORD_SCHEMA: &str = "ozagia.outcomes.record.v1";
pub const MAX_RECORD_BYTES: usize = 32 * 1024;
pub const MAX_PAYLOAD_BYTES: usize = 16 * 1024;
pub const MAX_FOLLOW: usize = 1000;

const RECORD_FIELDS: &[&str] = &[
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
];

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum JournalError {
    Integrity(String),
    Unsupported(String),
    Bounds(String),
    Validation(String),
}

impl std::fmt::Display for JournalError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Integrity(message)
            | Self::Unsupported(message)
            | Self::Bounds(message)
            | Self::Validation(message) => f.write_str(message),
        }
    }
}

impl std::error::Error for JournalError {}

#[derive(Clone, Debug, PartialEq)]
pub struct JournalScan {
    pub records: Vec<Value>,
    pub torn_bytes: usize,
    pub complete_bytes: usize,
    pub exists: bool,
}

impl JournalScan {
    pub fn cursor(&self) -> i64 {
        self.records
            .last()
            .and_then(|record| record.get("seq"))
            .and_then(Value::as_i64)
            .unwrap_or(0)
    }

    pub fn state(&self) -> &'static str {
        if !self.exists {
            "absent"
        } else if self.torn_bytes != 0 {
            "partial"
        } else {
            "current"
        }
    }

    /// Python `OutcomeStore.follow` projection over this structurally validated
    /// snapshot. A gap is reported when the stored journal starts after the
    /// caller's expected next sequence.
    pub fn follow(
        &self,
        after_seq: i64,
        intent_id: Option<&str>,
        event_type: Option<&str>,
        limit: usize,
    ) -> Result<Value, JournalError> {
        if after_seq < 0 {
            return Err(JournalError::Validation(
                "after_seq must be at least 0".into(),
            ));
        }
        if !(1..=MAX_FOLLOW).contains(&limit) {
            return Err(JournalError::Bounds(format!(
                "limit must be between 1 and {MAX_FOLLOW}"
            )));
        }
        if let Some(intent) = intent_id {
            validate_identifier(intent, "intent_id")?;
        }
        if let Some(event) = event_type {
            validate_event_name(event)?;
        }
        let gap = self.records.first().and_then(|record| {
            let first = record.get("seq")?.as_i64()?;
            (after_seq.saturating_add(1) < first).then(|| {
                serde_json::json!({
                    "expected_seq": after_seq.saturating_add(1),
                    "first_available_seq": first,
                    "missing": first - after_seq.saturating_add(1),
                })
            })
        });
        let candidates = self
            .records
            .iter()
            .filter(|record| {
                record.get("seq").and_then(Value::as_i64).unwrap_or(0) > after_seq
                    && intent_id.map_or(true, |id| record["intent_id"] == id)
                    && event_type.map_or(true, |event| record["event"] == event)
            })
            .collect::<Vec<_>>();
        let more = candidates.len() > limit;
        let selected = candidates
            .iter()
            .take(limit)
            .cloned()
            .cloned()
            .collect::<Vec<_>>();
        let cursor = selected
            .last()
            .and_then(|record| record.get("seq"))
            .and_then(Value::as_i64)
            .unwrap_or(after_seq);
        Ok(serde_json::json!({
            "records": selected,
            "count": selected.len(),
            "cursor": cursor,
            "next_cursor": cursor,
            "more": more,
            "truncated": more,
            "gap": gap,
            "tail_truncated": self.torn_bytes > 0,
            "torn_bytes": self.torn_bytes,
            "journal_state": self.state(),
        }))
    }
}

/// Scan complete newline-terminated records. An incomplete final fragment is
/// counted as a torn tail and is never parsed or served. `None` represents an
/// absent journal; `Some(&[])` represents an existing empty journal.
pub fn scan_bytes(data: Option<&[u8]>) -> Result<JournalScan, JournalError> {
    let Some(data) = data else {
        return Ok(JournalScan {
            records: Vec::new(),
            torn_bytes: 0,
            complete_bytes: 0,
            exists: false,
        });
    };
    let complete_bytes = data
        .iter()
        .rposition(|byte| *byte == b'\n')
        .map_or(0, |i| i + 1);
    let complete = &data[..complete_bytes];
    let torn_bytes = data.len() - complete_bytes;
    let mut records = Vec::new();
    let mut previous_hash: Option<String> = None;
    let mut previous_seq: Option<i64> = None;
    for (line_index, line) in complete
        .split(|byte| *byte == b'\n')
        .take(
            complete
                .split(|byte| *byte == b'\n')
                .count()
                .saturating_sub(1),
        )
        .enumerate()
    {
        let line_number = line_index + 1;
        if line.is_empty() {
            return Err(JournalError::Integrity(format!(
                "line {line_number} of the outcome journal is empty"
            )));
        }
        if line.len() > MAX_RECORD_BYTES {
            return Err(JournalError::Integrity(format!(
                "line {line_number} exceeds {MAX_RECORD_BYTES} bytes"
            )));
        }
        let text = std::str::from_utf8(line).map_err(|error| {
            JournalError::Integrity(format!("line {line_number} is not UTF-8: {error}"))
        })?;
        let parsed: Value = serde_json::from_str(text).map_err(|error| {
            JournalError::Integrity(format!("line {line_number} is not valid JSON: {error}"))
        })?;
        let object = parsed.as_object().ok_or_else(|| {
            JournalError::Integrity(format!("line {line_number} is not a JSON object"))
        })?;
        let canonical = canonical_json(&parsed).map_err(persisted_error)?;
        if canonical != text {
            return Err(JournalError::Integrity(format!(
                "line {line_number} is not in canonical form"
            )));
        }
        let record = validate_record(&parsed).map_err(persisted_error)?;
        let sequence = record["seq"].as_i64().expect("validated sequence");
        let previous = record["prev_hash"].as_str().map(str::to_owned);
        if let Some(prior_seq) = previous_seq {
            if sequence != prior_seq + 1 {
                return Err(JournalError::Integrity(format!(
                    "outcome journal sequence gap at line {line_number}: {prior_seq} then {sequence}"
                )));
            }
            if previous != previous_hash {
                return Err(JournalError::Integrity(format!(
                    "outcome record {} has a broken previous hash",
                    record["record_id"].as_str().unwrap_or("unknown")
                )));
            }
        } else {
            if sequence < 1 {
                return Err(JournalError::Integrity(
                    "the outcome journal starts below sequence 1".into(),
                ));
            }
            if sequence == 1 && previous.is_some() {
                return Err(JournalError::Integrity(
                    "the first outcome record must have a null prev_hash".into(),
                ));
            }
        }
        previous_seq = Some(sequence);
        previous_hash = record["record_hash"].as_str().map(str::to_owned);
        records.push(Value::Object(object.clone()));
    }
    Ok(JournalScan {
        records,
        torn_bytes,
        complete_bytes,
        exists: true,
    })
}

// A bound violation in bytes already persisted in the journal is corruption,
// matching Python's OutcomeRecord.from_dict wrapper. Bounds remains distinct
// for caller-supplied paging arguments.
fn persisted_error(error: JournalError) -> JournalError {
    match error {
        JournalError::Bounds(message) => JournalError::Integrity(message),
        other => other,
    }
}

fn validate_record(record: &Value) -> Result<&Map<String, Value>, JournalError> {
    let object = record
        .as_object()
        .ok_or_else(|| JournalError::Integrity("outcome record must be a mapping".into()))?;
    let keys = object.keys().map(String::as_str).collect::<BTreeSet<_>>();
    let allowed = RECORD_FIELDS.iter().copied().collect::<BTreeSet<_>>();
    let unknown = keys.difference(&allowed).copied().collect::<Vec<_>>();
    if !unknown.is_empty() {
        return Err(JournalError::Unsupported(format!(
            "outcome record has unknown fields: {}",
            unknown.join(", ")
        )));
    }
    let missing = allowed.difference(&keys).copied().collect::<Vec<_>>();
    if !missing.is_empty() {
        return Err(JournalError::Integrity(format!(
            "outcome record is missing fields: {}",
            missing.join(", ")
        )));
    }
    match record["schema"].as_str() {
        Some(RECORD_SCHEMA) => {}
        Some(schema) if schema.starts_with("ozagia.outcomes.") => {
            return Err(JournalError::Unsupported(format!(
                "unsupported outcome record schema {schema:?}"
            )))
        }
        _ => {
            return Err(JournalError::Integrity(
                "outcome record schema is invalid".into(),
            ))
        }
    }
    let sequence = integer(&record["seq"], "seq", 1, i64::MAX)?;
    let _ = sequence;
    validate_record_id(record["record_id"].as_str().unwrap_or_default())?;
    let event = record["event"]
        .as_str()
        .ok_or_else(|| JournalError::Integrity("outcome event must be text".into()))?;
    validate_event_name(event)?;
    payload_schema(event)
        .ok_or_else(|| JournalError::Unsupported(format!("unknown outcome event {event:?}")))?;
    validate_identifier(
        record["intent_id"].as_str().unwrap_or_default(),
        "intent_id",
    )?;
    validate_text(&record["actor"], "actor", 200, true)?;
    integer(&record["timestamp"], "timestamp", 0, i64::MAX)?;
    optional_ref(&record["correlation_id"], "correlation_id", 512)?;
    optional_ref(&record["causation_id"], "causation_id", 512)?;
    let payload = record["payload"]
        .as_object()
        .ok_or_else(|| JournalError::Integrity("payload must be a mapping".into()))?;
    validate_payload(&Value::Object(payload.clone()))?;
    let key = record["idempotency_key"].as_str().unwrap_or_default();
    if key.is_empty() || key.len() > 192 || !valid_identifier_chars(key, true) {
        return Err(JournalError::Integrity(
            "idempotency_key is malformed".into(),
        ));
    }
    if !record["prev_hash"].is_null() {
        validate_hash(
            record["prev_hash"].as_str().unwrap_or_default(),
            "prev_hash",
        )?;
    }
    let stored = record["record_hash"].as_str().unwrap_or_default();
    validate_hash(stored, "record_hash")?;
    let mut body = object.clone();
    body.remove("record_hash");
    let expected = sha256_hex(&canonical_json(&Value::Object(body))?);
    if stored != expected {
        return Err(JournalError::Integrity(format!(
            "outcome record {} hash does not match its content",
            record["record_id"].as_str().unwrap_or("unknown")
        )));
    }
    Ok(object)
}

fn validate_payload(value: &Value) -> Result<(), JournalError> {
    let canonical = canonical_json(value)?;
    if canonical.len() > MAX_PAYLOAD_BYTES {
        return Err(JournalError::Bounds(format!(
            "payload exceeds {MAX_PAYLOAD_BYTES} canonical bytes"
        )));
    }
    let mut nodes = 0usize;
    validate_value(value, 0, &mut nodes, 8, 512)
}

fn validate_value(
    value: &Value,
    depth: usize,
    nodes: &mut usize,
    max_depth: usize,
    max_nodes: usize,
) -> Result<(), JournalError> {
    *nodes += 1;
    if *nodes > max_nodes {
        return Err(JournalError::Bounds(format!(
            "payload exceeds {max_nodes} nodes"
        )));
    }
    if depth > max_depth {
        return Err(JournalError::Bounds(format!(
            "payload exceeds depth {max_depth}"
        )));
    }
    match value {
        Value::Null | Value::Bool(_) | Value::String(_) => Ok(()),
        Value::Number(number) => {
            if number.as_i64().is_none() && number.as_u64().is_none() {
                Err(JournalError::Integrity(
                    "payload floats are not canonical".into(),
                ))
            } else if number.as_u64().is_some_and(|n| n > i64::MAX as u64) {
                Err(JournalError::Bounds(
                    "payload integer is outside signed 64-bit range".into(),
                ))
            } else {
                Ok(())
            }
        }
        Value::Array(values) => {
            for child in values {
                validate_value(child, depth + 1, nodes, max_depth, max_nodes)?;
            }
            Ok(())
        }
        Value::Object(values) => {
            let mut normalized = HashMap::new();
            for (key, child) in values {
                let nfc = key.nfc().collect::<String>();
                if normalized.insert(nfc, key).is_some() {
                    return Err(JournalError::Integrity(
                        "payload has keys colliding after NFC normalization".into(),
                    ));
                }
                validate_value(child, depth + 1, nodes, max_depth, max_nodes)?;
            }
            Ok(())
        }
    }
}

fn canonical_json(value: &Value) -> Result<String, JournalError> {
    fn write(value: &Value, out: &mut String) -> Result<(), JournalError> {
        match value {
            Value::Null => out.push_str("null"),
            Value::Bool(value) => out.push_str(if *value { "true" } else { "false" }),
            Value::Number(number) => {
                if number.as_i64().is_none() && number.as_u64().is_none() {
                    return Err(JournalError::Integrity("floats are not canonical".into()));
                }
                if number.as_u64().is_some_and(|n| n > i64::MAX as u64) {
                    return Err(JournalError::Bounds(
                        "integer is outside signed 64-bit range".into(),
                    ));
                }
                out.push_str(&number.to_string());
            }
            Value::String(value) => out.push_str(
                &serde_json::to_string(value)
                    .map_err(|e| JournalError::Integrity(e.to_string()))?,
            ),
            Value::Array(values) => {
                out.push('[');
                for (index, child) in values.iter().enumerate() {
                    if index > 0 {
                        out.push(',');
                    }
                    write(child, out)?;
                }
                out.push(']');
            }
            Value::Object(values) => {
                let mut keys = values.keys().collect::<Vec<_>>();
                keys.sort();
                out.push('{');
                for (index, key) in keys.iter().enumerate() {
                    if index > 0 {
                        out.push(',');
                    }
                    out.push_str(
                        &serde_json::to_string(*key)
                            .map_err(|e| JournalError::Integrity(e.to_string()))?,
                    );
                    out.push(':');
                    write(&values[*key], out)?;
                }
                out.push('}');
            }
        }
        Ok(())
    }
    let mut output = String::new();
    write(value, &mut output)?;
    Ok(output)
}

fn sha256_hex(text: &str) -> String {
    format!("{:x}", Sha256::digest(text.as_bytes()))
}

/// Hash a JSON value using the journal's sorted-key canonical encoding.
/// This is also the canonical content-hash convention for outcome revisions.
pub fn canonical_content_hash(value: &Value) -> Result<String, JournalError> {
    Ok(sha256_hex(&canonical_json(value)?))
}

fn integer(value: &Value, name: &str, minimum: i64, maximum: i64) -> Result<i64, JournalError> {
    let value = value
        .as_i64()
        .ok_or_else(|| JournalError::Integrity(format!("{name} must be an integer")))?;
    if !(minimum..=maximum).contains(&value) {
        return Err(JournalError::Bounds(format!("{name} is out of range")));
    }
    Ok(value)
}

fn validate_text(
    value: &Value,
    name: &str,
    limit: usize,
    required: bool,
) -> Result<(), JournalError> {
    if value.is_null() && !required {
        return Ok(());
    }
    let text = value
        .as_str()
        .ok_or_else(|| JournalError::Integrity(format!("{name} must be text")))?;
    let normalized = text.split_whitespace().collect::<Vec<_>>().join(" ");
    if normalized.is_empty() || normalized.chars().count() > limit {
        return Err(JournalError::Integrity(format!("{name} is invalid")));
    }
    Ok(())
}

fn optional_ref(value: &Value, name: &str, limit: usize) -> Result<(), JournalError> {
    if value.is_null() {
        return Ok(());
    }
    validate_text(value, name, limit, false)
}

fn valid_identifier_chars(value: &str, allow_initial_digit: bool) -> bool {
    let mut chars = value.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    (first.is_ascii_alphanumeric() || (!allow_initial_digit && first.is_ascii_lowercase()))
        && chars.all(|ch| ch.is_ascii_alphanumeric() || "_.:-".contains(ch))
}

fn validate_identifier(value: &str, name: &str) -> Result<(), JournalError> {
    if value.len() > 128 || !valid_identifier_chars(value, true) {
        return Err(JournalError::Integrity(format!("{name} is malformed")));
    }
    Ok(())
}

fn validate_event_name(value: &str) -> Result<(), JournalError> {
    let mut chars = value.chars();
    if value.len() > 64
        || !chars.next().is_some_and(|ch| ch.is_ascii_lowercase())
        || !chars.all(|ch| ch.is_ascii_lowercase() || ch.is_ascii_digit() || "_.-".contains(ch))
    {
        return Err(JournalError::Integrity(
            "outcome event name is malformed".into(),
        ));
    }
    Ok(())
}

fn validate_record_id(value: &str) -> Result<(), JournalError> {
    let Some(rest) = value.strip_prefix("or-") else {
        return Err(JournalError::Integrity(
            "outcome record_id is malformed".into(),
        ));
    };
    let Some((digits, digest)) = rest.split_once('-') else {
        return Err(JournalError::Integrity(
            "outcome record_id is malformed".into(),
        ));
    };
    if digits.len() < 8
        || !digits.bytes().all(|b| b.is_ascii_digit())
        || digest.len() != 12
        || !digest
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return Err(JournalError::Integrity(
            "outcome record_id is malformed".into(),
        ));
    }
    Ok(())
}

fn validate_hash(value: &str, name: &str) -> Result<(), JournalError> {
    if value.len() != 64
        || !value
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return Err(JournalError::Integrity(format!(
            "{name} must be a lowercase 64-character SHA-256 hash"
        )));
    }
    Ok(())
}

fn payload_schema(event: &str) -> Option<&'static str> {
    Some(match event {
        "intent.submitted" | "intent.revised" => "ozagia.outcomes.intent_revision.v1",
        "intent.transitioned" => "ozagia.outcomes.intent_transition.v1",
        "work.added" => "ozagia.outcomes.work.v1",
        "work.transitioned" | "work.stale" => "ozagia.outcomes.work_transition.v1",
        "work.interrupted" => "ozagia.outcomes.work_interruption.v1",
        "work.cancellation_requested" => "ozagia.outcomes.work_cancellation_request.v1",
        "work.cancellation_finalized" => "ozagia.outcomes.work_cancellation_finalized.v1",
        "attempt.queued" | "attempt.started" | "attempt.finished" => "ozagia.outcomes.attempt.v1",
        "event.appended" => "ozagia.outcomes.event.v1",
        "gate.created" => "ozagia.outcomes.gate.v1",
        "decision.recorded" => "ozagia.outcomes.decision.v1",
        "evidence.recorded" => "ozagia.outcomes.evidence_reference.v1",
        "effect.recorded" => "ozagia.outcomes.effect_receipt.v1",
        "outcome.recorded" => "ozagia.outcomes.outcome.v1",
        "project.linked" | "project.unlinked" => "ozagia.outcomes.project_link.v1",
        "project.scope_granted" | "project.scope_revoked" => "ozagia.outcomes.project_scope.v1",
        "project.backend_mapped" | "project.backend_conflict" => {
            "ozagia.outcomes.project_backend.v1"
        }
        "project.backend_effect_terminal" => "ozagia.outcomes.backend_effect_terminal.v1",
        "workflow.graph_set" => "ozagia.outcomes.workflow_graph.v1",
        "workflow.branch_selected" => "ozagia.outcomes.workflow_branch_selection.v1",
        "workflow.consultation_resolved" => "ozagia.outcomes.workflow_consultation_resolution.v1",
        "study.work_skipped" => "ozagia.outcomes.study_work_skipped.v1",
        "study.registration_committed" => "ozagia.outcomes.study_registration_committed.v1",
        "study.runtime_binding_committed" => "ozagia.outcomes.study_runtime_binding_committed.v1",
        "study.packet_released" => "ozagia.outcomes.study_packet_released.v1",
        "study.score_committed" => "ozagia.outcomes.study_score_committed.v1",
        "study.preclaim_failed" => "ozagia.outcomes.study_preclaim_failed.v1",
        "quota.admitted" => "ozagia.outcomes.quota_admission.v1",
        "quota.settled" => "ozagia.outcomes.quota_settlement.v1",
        "inference.authorized" => "ozagia.outcomes.inference_authorization.v1",
        "inference.request_started" => "ozagia.outcomes.inference_request.v1",
        "inference.receipt" => "ozagia.outcomes.inference_receipt.v1",
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn record(seq: i64, prev_hash: Option<String>) -> Value {
        let mut value = serde_json::json!({
            "schema": RECORD_SCHEMA, "seq": seq,
            "record_id": format!("or-{seq:08}-0123456789ab"),
            "event": "event.appended", "intent_id": "intent-1", "actor": "tester",
            "timestamp": seq, "correlation_id": null, "causation_id": null,
            "payload": {"schema":"ozagia.outcomes.event.v1"},
            "idempotency_key": format!("test-{seq}"), "prev_hash": prev_hash,
        });
        let hash = sha256_hex(&canonical_json(&value).unwrap());
        value["record_hash"] = Value::String(hash);
        value
    }

    fn line(value: &Value) -> Vec<u8> {
        let mut bytes = canonical_json(value).unwrap().into_bytes();
        bytes.push(b'\n');
        bytes
    }

    #[test]
    fn validates_chain_and_pages_with_python_follow_shape() {
        let first = record(3, None);
        let second = record(4, first["record_hash"].as_str().map(str::to_owned));
        let mut bytes = line(&first);
        bytes.extend(line(&second));
        let scan = scan_bytes(Some(&bytes)).unwrap();
        let page = scan.follow(0, Some("intent-1"), None, 1).unwrap();
        assert_eq!(page["gap"]["expected_seq"], 1);
        assert_eq!(page["gap"]["first_available_seq"], 3);
        assert_eq!(page["records"].as_array().unwrap().len(), 1);
        assert_eq!(page["cursor"], 3);
        assert_eq!(page["more"], true);
        assert_eq!(scan.follow(3, None, None, 10).unwrap()["cursor"], 4);
    }

    #[test]
    fn reports_torn_tail_without_serving_or_repairing_it() {
        let complete = line(&record(1, None));
        let mut bytes = complete.clone();
        bytes.extend_from_slice(b"{incomplete");
        let scan = scan_bytes(Some(&bytes)).unwrap();
        assert_eq!(scan.torn_bytes, bytes.len() - complete.len());
        let page = scan.follow(0, None, None, 10).unwrap();
        assert_eq!(page["count"], 1);
        assert_eq!(page["tail_truncated"], true);
        assert_eq!(page["journal_state"], "partial");
        assert_eq!(bytes.len(), complete.len() + scan.torn_bytes);
    }

    #[test]
    fn fails_closed_on_empty_complete_lines_and_broken_hashes() {
        let mut empty_line = line(&record(1, None));
        empty_line.push(b'\n');
        assert!(scan_bytes(Some(&empty_line))
            .unwrap_err()
            .to_string()
            .contains("empty"));
        let mut corrupt = line(&record(1, None));
        let at = corrupt.iter().position(|byte| *byte == b'0').unwrap();
        corrupt[at] = b'1';
        assert!(scan_bytes(Some(&corrupt)).is_err());
    }

    #[test]
    fn bounds_follow_and_distinguishes_absent_from_empty() {
        assert_eq!(scan_bytes(None).unwrap().state(), "absent");
        assert_eq!(scan_bytes(Some(&[])).unwrap().state(), "current");
        assert!(scan_bytes(Some(&[]))
            .unwrap()
            .follow(0, None, None, 0)
            .is_err());
    }

    #[test]
    fn python_authored_follow_fixtures_match_exactly() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/follow.v1.json")).unwrap();
        assert_eq!(fixture["schema"], "ozagia.outcomes.follow-fixtures.v1");
        let schemas = fixture["event_schemas"].as_object().unwrap();
        for (event, expected) in schemas {
            assert_eq!(
                payload_schema(event),
                expected.as_str(),
                "payload schema for event {event}"
            );
        }
        assert_eq!(schemas.len(), 39);
        for case in fixture["cases"].as_array().unwrap() {
            let journal = case["journal"].as_str().unwrap();
            let scan = scan_bytes(Some(journal.as_bytes())).unwrap();
            let query = &case["query"];
            let actual = scan
                .follow(
                    query["after_seq"].as_i64().unwrap(),
                    query["intent_id"].as_str(),
                    query["event_type"].as_str(),
                    query["limit"].as_u64().unwrap() as usize,
                )
                .unwrap();
            assert_eq!(actual, case["expected"], "fixture {}", case["name"]);
        }
    }

    #[test]
    fn python_authored_validation_fixtures_match_acceptance_classes() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/validation.v1.json")).unwrap();
        assert_eq!(
            fixture["schema"],
            "ozagia.outcomes.journal-validation-fixtures.v1"
        );
        for case in fixture["cases"].as_array().unwrap() {
            let bytes = case["journal"].as_str().unwrap().as_bytes();
            let actual = scan_bytes(Some(bytes));
            let expected = case["expected"].as_str().unwrap();
            match (expected, actual) {
                ("accepted", Ok(_)) => {}
                ("integrity", Err(JournalError::Integrity(_))) => {}
                ("unsupported", Err(JournalError::Unsupported(_))) => {}
                ("bounds", Err(JournalError::Bounds(_))) => {}
                (_, result) => panic!(
                    "fixture {} expected {expected}, received {result:?}",
                    case["name"]
                ),
            }
        }
    }
}
