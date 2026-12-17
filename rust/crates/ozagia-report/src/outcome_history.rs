//! Partial, read-only domain replay for outcome history summaries.
//!
//! The Python `OutcomeStore` remains the canonical reducer. This module only
//! reconstructs revision, outcome, evidence, gate and decision history from a
//! structurally validated journal snapshot. Other event types are surfaced in
//! `unreplayed_events` so callers cannot mistake this projection for complete
//! domain replay.

use std::collections::{BTreeMap, BTreeSet};

use ozagia_outcome_journal::{canonical_content_hash, scan_bytes, JournalError};
use serde_json::{json, Map, Value};

const MAX_HISTORY_BYTES: usize = 64 * 1024 * 1024;

#[derive(Debug)]
pub enum OutcomeHistoryError {
    Journal(JournalError),
    Invalid(String),
}

impl std::fmt::Display for OutcomeHistoryError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Journal(error) => error.fmt(formatter),
            Self::Invalid(message) => formatter.write_str(message),
        }
    }
}

impl std::error::Error for OutcomeHistoryError {}

impl From<JournalError> for OutcomeHistoryError {
    fn from(error: JournalError) -> Self {
        Self::Journal(error)
    }
}

fn invalid(message: impl Into<String>) -> OutcomeHistoryError {
    OutcomeHistoryError::Invalid(message.into())
}

fn check_history_size(byte_len: usize) -> Result<(), OutcomeHistoryError> {
    if byte_len > MAX_HISTORY_BYTES {
        return Err(OutcomeHistoryError::Journal(JournalError::Bounds(
            "outcome history snapshot exceeds 67108864 bytes".into(),
        )));
    }
    Ok(())
}

fn field<'a>(object: &'a Map<String, Value>, name: &str) -> Option<&'a Value> {
    object.get(name)
}

fn string_field<'a>(object: &'a Map<String, Value>, name: &str) -> Option<&'a str> {
    field(object, name).and_then(Value::as_str)
}

fn integer_field(object: &Map<String, Value>, name: &str) -> Option<i64> {
    field(object, name).and_then(Value::as_i64)
}

fn payload(record: &Value) -> Result<&Map<String, Value>, OutcomeHistoryError> {
    record
        .get("payload")
        .and_then(Value::as_object)
        .ok_or_else(|| invalid("outcome record payload must be an object"))
}

fn record_seq(record: &Value) -> Result<i64, OutcomeHistoryError> {
    record
        .get("seq")
        .and_then(Value::as_i64)
        .ok_or_else(|| invalid("outcome record sequence must be an integer"))
}

fn record_id(record: &Value) -> Result<&str, OutcomeHistoryError> {
    record
        .get("record_id")
        .and_then(Value::as_str)
        .ok_or_else(|| invalid("outcome record id must be a string"))
}

fn text<'a>(object: &'a Map<String, Value>, name: &str) -> Result<&'a str, OutcomeHistoryError> {
    string_field(object, name).ok_or_else(|| invalid(format!("{name} must be a string")))
}

fn verify_revision_payload(
    object: &Map<String, Value>,
    intent_id: &str,
    revision: i64,
    expected_parent: Option<&str>,
) -> Result<String, OutcomeHistoryError> {
    if text(object, "schema")? != "ozagia.outcomes.intent_revision.v1"
        || text(object, "intent_id")? != intent_id
        || integer_field(object, "revision") != Some(revision)
    {
        return Err(invalid("intent revision identity or schema is invalid"));
    }
    let requested_outcome = text(object, "requested_outcome")?;
    let principal = text(object, "principal")?;
    let reason = text(object, "reason")?;
    if requested_outcome.trim().is_empty()
        || principal.trim().is_empty()
        || reason.trim().is_empty()
    {
        return Err(invalid("intent revision contains empty required text"));
    }
    for name in ["criteria", "context_refs"] {
        let values = object
            .get(name)
            .and_then(Value::as_array)
            .ok_or_else(|| invalid(format!("intent revision {name} must be an array")))?;
        if values.iter().any(|value| value.as_str().is_none()) {
            return Err(invalid(format!(
                "intent revision {name} must contain strings"
            )));
        }
    }
    for name in [
        "parent",
        "project_ref",
        "interpretation",
        "conversation_ref",
    ] {
        if object
            .get(name)
            .map_or(true, |value| !value.is_null() && value.as_str().is_none())
        {
            return Err(invalid(format!(
                "intent revision {name} must be a string or null"
            )));
        }
    }
    let parent = object.get("parent").and_then(Value::as_str);
    if parent != expected_parent {
        return Err(invalid("intent revision parent does not match history"));
    }
    let digest = text(object, "revision_hash")?.to_owned();
    if digest.len() != 64
        || !digest
            .bytes()
            .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
    {
        return Err(invalid("intent revision hash must be lowercase SHA-256"));
    }
    let names = [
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
    ];
    let mut content = Map::new();
    for name in names {
        content.insert(
            name.to_owned(),
            object
                .get(name)
                .cloned()
                .ok_or_else(|| invalid(format!("intent revision is missing {name}")))?,
        );
    }
    if canonical_content_hash(&Value::Object(content))? != digest {
        return Err(invalid("intent revision hash does not match its content"));
    }
    Ok(digest)
}

fn transition_allowed(from: &str, to: &str) -> bool {
    match from {
        "accepted" => matches!(
            to,
            "running" | "waiting_decision" | "satisfied" | "partial" | "failed" | "cancelled"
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
    }
}

fn work_transition_allowed(from: &str, to: &str) -> bool {
    match from {
        "queued" => matches!(to, "running" | "stale" | "failed" | "cancelled"),
        "running" => matches!(to, "waiting" | "completed" | "failed" | "cancelled"),
        "waiting" => matches!(to, "running" | "completed" | "failed" | "cancelled"),
        "failed" => to == "queued",
        _ => false,
    }
}

fn work_terminal(state: &str) -> bool {
    matches!(
        state,
        "completed" | "failed" | "cancelled" | "stale" | "skipped"
    )
}

fn projection(record: &Value, payload: &Map<String, Value>, names: &[&str]) -> Value {
    let mut result = Map::new();
    for name in ["seq", "record_id", "timestamp"] {
        if let Some(value) = record.get(name) {
            result.insert(name.to_owned(), value.clone());
        }
    }
    for name in names {
        if let Some(value) = payload.get(*name) {
            result.insert((*name).to_owned(), value.clone());
        }
    }
    Value::Object(result)
}

/// Replay revision-bound review history for one intent from validated journal
/// bytes. Unknown semantic event types remain visible by sequence and type.
pub fn replay_outcome_history(
    journal_bytes: &[u8],
    intent_id: &str,
) -> Result<Value, OutcomeHistoryError> {
    if intent_id.trim().is_empty() || intent_id.len() > 256 {
        return Err(invalid("intent_id must be non-empty and at most 256 bytes"));
    }
    check_history_size(journal_bytes.len())?;
    let scan = scan_bytes(Some(journal_bytes))?;
    replay_scan(&scan.records, scan.cursor(), scan.torn_bytes, intent_id)
}

fn latest_effects_by_work<'a>(
    effects: &'a [Value],
    attempts: &[Value],
    attempt_indices: &BTreeMap<String, usize>,
) -> BTreeMap<(String, String), &'a Value> {
    let mut latest = BTreeMap::new();
    for effect in effects {
        let (Some(attempt_id), Some(effect_key)) = (
            effect.get("attempt_id").and_then(Value::as_str),
            effect.get("effect_key").and_then(Value::as_str),
        ) else {
            continue;
        };
        let Some(work_id) = attempt_indices
            .get(attempt_id)
            .and_then(|index| attempts.get(*index))
            .and_then(|attempt| attempt.get("work_id"))
            .and_then(Value::as_str)
        else {
            continue;
        };
        latest.insert((work_id.to_owned(), effect_key.to_owned()), effect);
    }
    latest
}

fn has_unresolved_effect_for_work(
    effects: &[Value],
    attempts: &[Value],
    attempt_indices: &BTreeMap<String, usize>,
    work_id: &str,
) -> bool {
    latest_effects_by_work(effects, attempts, attempt_indices)
        .iter()
        .any(|((effect_work_id, _), effect)| {
            effect_work_id == work_id
                && matches!(
                    effect.get("state").and_then(Value::as_str),
                    Some("intended" | "uncertain")
                )
        })
}

fn has_unresolved_backend_effect_for_link(
    effects: &[Value],
    attempts: &[Value],
    attempt_indices: &BTreeMap<String, usize>,
    link_id: &str,
) -> bool {
    latest_effects_by_work(effects, attempts, attempt_indices)
        .values()
        .any(|effect| {
            matches!(
                effect.get("state").and_then(Value::as_str),
                Some("intended" | "uncertain")
            ) && effect
                .get("observed_receipt")
                .and_then(|receipt| receipt.get("effect_kind"))
                .and_then(Value::as_str)
                == Some("project_backend")
                && effect
                    .get("observed_receipt")
                    .and_then(|receipt| receipt.get("link_id"))
                    .and_then(Value::as_str)
                    == Some(link_id)
        })
}

#[cfg(test)]
mod tests {
    use super::{canonical_content_hash, check_history_size, replay_scan, MAX_HISTORY_BYTES};
    use serde_json::{json, Value};

    fn record(seq: i64, event: &str, payload: Value) -> Value {
        json!({
            "seq": seq,
            "record_id": format!("r{seq}"),
            "event": event,
            "intent_id": "intent-a",
            "timestamp": seq * 100,
            "payload": payload,
        })
    }

    fn revision_payload(revision: i64, parent: Option<&str>) -> Value {
        let mut payload = json!({
            "schema": "ozagia.outcomes.intent_revision.v1",
            "intent_id": "intent-a",
            "revision": revision,
            "parent": parent,
            "requested_outcome": "Review the project",
            "criteria": [],
            "context_refs": [],
            "project_ref": null,
            "interpretation": null,
            "principal": "fixture",
            "conversation_ref": null,
            "reason": if revision == 1 { "submitted" } else { "revised" },
        });
        let digest = canonical_content_hash(&payload).unwrap();
        payload["revision_hash"] = Value::String(digest);
        payload
    }

    fn submitted() -> Value {
        record(1, "intent.submitted", revision_payload(1, None))
    }

    #[test]
    fn rejects_revision_gaps_and_terminal_revisions() {
        let gap = vec![
            submitted(),
            record(
                2,
                "intent.revised",
                revision_payload(3, Some("not-the-parent")),
            ),
        ];
        assert!(replay_scan(&gap, 2, 0, "intent-a").is_err());

        let terminal = vec![
            submitted(),
            record(
                2,
                "intent.transitioned",
                json!({"from_state":"accepted", "to_state":"partial"}),
            ),
            record(
                3,
                "intent.revised",
                revision_payload(2, Some("not-the-parent")),
            ),
        ];
        assert!(replay_scan(&terminal, 3, 0, "intent-a").is_err());
    }

    #[test]
    fn rejects_gate_decision_revision_mismatch() {
        let submission = submitted();
        let revision_hash = submission["payload"]["revision_hash"].clone();
        let records = vec![
            submission,
            record(
                2,
                "gate.created",
                json!({"gate_id":"gate-a", "revision_hash":revision_hash}),
            ),
            record(
                3,
                "decision.recorded",
                json!({"gate_id":"gate-a", "revision_hash":"rev-b", "decision":"approved"}),
            ),
        ];
        assert!(replay_scan(&records, 3, 0, "intent-a").is_err());
    }

    #[test]
    fn effect_receipt_must_match_a_replayed_attempt_fence() {
        let submission = submitted();
        let revision_hash = submission["payload"]["revision_hash"].clone();
        let records = vec![
            submission,
            record(
                2,
                "work.added",
                json!({
                    "work_id":"work-a", "revision":1,
                    "revision_hash":revision_hash, "state":"queued",
                    "title":"Task", "kind":"task"
                }),
            ),
            record(
                3,
                "attempt.started",
                json!({
                    "attempt_id":"attempt-a", "work_id":"work-a",
                    "revision":1, "revision_hash":revision_hash,
                    "lease_generation":7, "state":"running",
                    "previous_state":null
                }),
            ),
            record(
                4,
                "effect.recorded",
                json!({
                    "attempt_id":"attempt-a", "revision_hash":revision_hash,
                    "state":"intended", "lease_generation":8,
                    "effect_key":"effect-a", "target":"src/lib.rs"
                }),
            ),
        ];
        assert!(replay_scan(&records, 4, 0, "intent-a").is_err());
    }

    #[test]
    fn interruption_requires_python_compatible_fields_and_request_hash() {
        let submission = submitted();
        let revision_hash = submission["payload"]["revision_hash"].clone();
        let mut interruption = json!({
            "schema": "ozagia.outcomes.work_interruption.v1",
            "work_id": "work-a",
            "from_state": "running",
            "to_state": "cancelled",
            "cause": "operator_stop",
            "reason": "operator requested stop",
            "revision_hash": revision_hash,
            "expected_revision_hash": null,
            "revocation_ref": null,
            "attempt_id": "attempt-a",
            "attempt_from_state": "running",
            "attempt_lease_generation": 7,
            "attempt_outcome": "cancelled",
        });
        let request = json!({
            "schema": "ozagia.outcomes.request.v1",
            "event": "work.interrupted",
            "intent_id": "intent-a",
            "request": {
                "intent_id": "intent-a",
                "work_id": "work-a",
                "cause": "operator_stop",
                "reason": "operator requested stop",
                "expected_revision_hash": null,
                "revocation_ref": null,
            }
        });
        interruption["request_hash"] = Value::String(canonical_content_hash(&request).unwrap());
        let records = vec![
            submission,
            record(
                2,
                "work.added",
                json!({
                    "work_id":"work-a", "revision":1,
                    "revision_hash":revision_hash, "state":"queued",
                    "title":"Task", "kind":"task"
                }),
            ),
            record(
                3,
                "attempt.started",
                json!({
                    "attempt_id":"attempt-a", "work_id":"work-a",
                    "revision":1, "revision_hash":revision_hash,
                    "lease_generation":7, "state":"running",
                    "previous_state":null
                }),
            ),
            record(4, "work.interrupted", interruption.clone()),
        ];
        assert!(replay_scan(&records, 4, 0, "intent-a").is_ok());

        let mut tampered = records;
        tampered[3]["payload"]["request_hash"] = json!("0".repeat(64));
        assert!(replay_scan(&tampered, 4, 0, "intent-a").is_err());

        let mut extra_field = interruption;
        extra_field["unexpected"] = json!(true);
        let mut malformed = tampered;
        malformed[3]["payload"] = extra_field;
        assert!(replay_scan(&malformed, 4, 0, "intent-a").is_err());
    }

    #[test]
    fn revocation_interruption_requires_a_matching_prior_scope_revoke() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/outcome-history/cases.json")).unwrap();
        let case = fixture["cases"]
            .as_array()
            .unwrap()
            .iter()
            .find(|case| case["name"] == "materialized_revoked_project_interruption_inspect")
            .unwrap();
        let mut records = case["journal_bytes"]
            .as_str()
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str::<Value>(line).unwrap())
            .collect::<Vec<_>>();
        let scope_grant_id = records
            .iter()
            .find(|record| record["event"] == "project.scope_granted")
            .unwrap()["record_id"]
            .clone();
        let interruption = records.last_mut().unwrap();
        interruption["payload"]["revocation_ref"] = scope_grant_id;
        let request = json!({
            "schema": "ozagia.outcomes.request.v1",
            "event": "work.interrupted",
            "intent_id": case["intent_id"],
            "request": {
                "intent_id": case["intent_id"],
                "work_id": interruption["payload"]["work_id"],
                "cause": "revocation",
                "reason": interruption["payload"]["reason"],
                "expected_revision_hash": interruption["payload"]["expected_revision_hash"],
                "revocation_ref": interruption["payload"]["revocation_ref"],
            }
        });
        interruption["payload"]["request_hash"] =
            Value::String(canonical_content_hash(&request).unwrap());
        assert!(replay_scan(
            &records,
            case["expected"]["cursor"].as_i64().unwrap(),
            0,
            case["intent_id"].as_str().unwrap(),
        )
        .is_err());
    }

    #[test]
    fn scope_grant_requires_a_link_for_the_same_project() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/outcome-history/cases.json")).unwrap();
        let case = fixture["cases"]
            .as_array()
            .unwrap()
            .iter()
            .find(|case| case["name"] == "materialized_revoked_project_interruption_inspect")
            .unwrap();
        let mut records = case["journal_bytes"]
            .as_str()
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str::<Value>(line).unwrap())
            .collect::<Vec<_>>();
        let link_index = records
            .iter()
            .position(|record| record["event"] == "project.linked")
            .unwrap();
        records[link_index]["payload"]["project_id"] = json!("project:other");
        let link = &records[link_index]["payload"];
        let request = json!({
            "schema": "ozagia.outcomes.request.v1",
            "event": "project.linked",
            "intent_id": case["intent_id"],
            "request": {
                "intent_id": case["intent_id"],
                "link_id": link["link_id"],
                "project_id": link["project_id"],
                "primary": link["primary"],
                "provenance": link["provenance"],
                "access_scope": link["access_scope"],
            }
        });
        records[link_index]["payload"]["request_hash"] =
            Value::String(canonical_content_hash(&request).unwrap());
        assert!(replay_scan(
            &records,
            case["expected"]["cursor"].as_i64().unwrap(),
            0,
            case["intent_id"].as_str().unwrap(),
        )
        .is_err());
    }

    #[test]
    fn interruption_cannot_close_work_with_an_unresolved_effect() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/outcome-history/cases.json")).unwrap();
        let case = fixture["cases"]
            .as_array()
            .unwrap()
            .iter()
            .find(|case| case["name"] == "materialized_uncertain_effect_inspect")
            .unwrap();
        let mut records = case["journal_bytes"]
            .as_str()
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str::<Value>(line).unwrap())
            .collect::<Vec<_>>();
        let intent_id = case["intent_id"].as_str().unwrap();
        let revision_hash = case["expected"]["current_revision_hash"].clone();
        let mut payload = json!({
            "schema": "ozagia.outcomes.work_interruption.v1",
            "work_id": "effect-work",
            "from_state": "running",
            "to_state": "cancelled",
            "cause": "operator_stop",
            "reason": "stop after unresolved effect",
            "revision_hash": revision_hash,
            "expected_revision_hash": null,
            "revocation_ref": null,
            "attempt_id": "effect-attempt",
            "attempt_from_state": "running",
            "attempt_lease_generation": 1,
            "attempt_outcome": "cancelled",
        });
        let request = json!({
            "schema": "ozagia.outcomes.request.v1",
            "event": "work.interrupted",
            "intent_id": intent_id,
            "request": {
                "intent_id": intent_id,
                "work_id": "effect-work",
                "cause": "operator_stop",
                "reason": "stop after unresolved effect",
                "expected_revision_hash": null,
                "revocation_ref": null,
            }
        });
        payload["request_hash"] = Value::String(canonical_content_hash(&request).unwrap());
        let sequence = records.len() as i64 + 1;
        records.push(json!({
            "seq": sequence,
            "record_id": format!("rejected-{sequence}"),
            "event": "work.interrupted",
            "intent_id": intent_id,
            "timestamp": 9000,
            "payload": payload,
        }));
        assert!(replay_scan(&records, sequence, 0, intent_id).is_err());
    }

    #[test]
    fn project_scope_revoke_cannot_pass_an_unresolved_backend_effect() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/outcome-history/cases.json")).unwrap();
        let case = fixture["cases"]
            .as_array()
            .unwrap()
            .iter()
            .find(|case| case["name"] == "materialized_revoked_project_interruption_inspect")
            .unwrap();
        let mut records = case["journal_bytes"]
            .as_str()
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str::<Value>(line).unwrap())
            .collect::<Vec<_>>();
        let revoke_index = records
            .iter()
            .position(|record| record["event"] == "project.scope_revoked")
            .unwrap();
        let attempt = records
            .iter()
            .find(|record| record["event"] == "attempt.started")
            .unwrap();
        let effect = json!({
            "seq": 6,
            "record_id": "unresolved-backend-effect",
            "event": "effect.recorded",
            "intent_id": case["intent_id"],
            "timestamp": 8450,
            "payload": {
                "schema": "ozagia.outcomes.effect_receipt.v1",
                "attempt_id": attempt["payload"]["attempt_id"],
                "revision_hash": attempt["payload"]["revision_hash"],
                "lease_generation": attempt["payload"]["lease_generation"],
                "state": "uncertain",
                "effect_key": "backend-write",
                "target": "issue.json",
                "expected_base": "revision:1",
                "observed_receipt": {
                    "effect_kind": "project_backend",
                    "link_id": "revocation-link",
                    "scope_epoch": 1,
                    "scope_ref": "scope-revocation-link-1"
                },
                "evidence_refs": [],
                "detail": "effect acknowledgement is uncertain"
            }
        });
        records.insert(revoke_index, effect);
        assert!(replay_scan(
            &records,
            case["expected"]["cursor"].as_i64().unwrap() + 1,
            0,
            case["intent_id"].as_str().unwrap(),
        )
        .is_err());
    }

    #[test]
    fn history_snapshot_size_is_bounded_before_scan() {
        assert!(check_history_size(MAX_HISTORY_BYTES).is_ok());
        assert!(check_history_size(MAX_HISTORY_BYTES + 1).is_err());
    }
}

fn replay_scan(
    records: &[Value],
    cursor: i64,
    torn_bytes: usize,
    intent_id: &str,
) -> Result<Value, OutcomeHistoryError> {
    let mut revisions = BTreeMap::<i64, String>::new();
    let mut revision_hashes = BTreeSet::<String>::new();
    let mut work_revisions = BTreeMap::<String, String>::new();
    let mut work_indices = BTreeMap::<String, usize>::new();
    let mut work_rows: Vec<Value> = Vec::new();
    let mut attempt_indices = BTreeMap::<String, usize>::new();
    let mut attempt_rows: Vec<Value> = Vec::new();
    let mut gates = BTreeMap::<String, String>::new();
    let mut gate_rows = Vec::new();
    let mut decisions = Vec::new();
    let mut evidence = Vec::new();
    let mut effects = Vec::new();
    let mut outcomes = Vec::new();
    let mut warnings = Vec::new();
    let mut unreplayed_events = Vec::new();
    let mut project_link_ids = BTreeSet::<String>::new();
    let mut active_project_links = BTreeMap::<String, String>::new();
    let mut project_scope_epochs = BTreeMap::<String, i64>::new();
    let mut active_project_scopes = BTreeMap::<String, (String, String)>::new();
    let mut revoked_project_scopes = BTreeMap::<String, (String, String, i64)>::new();
    let mut state: Option<String> = None;
    let mut current_revision: Option<i64> = None;
    let mut current_revision_hash: Option<String> = None;
    let mut intent_recorded = false;

    for record in records {
        if record.get("intent_id").and_then(Value::as_str) != Some(intent_id) {
            continue;
        }
        let event = record
            .get("event")
            .and_then(Value::as_str)
            .ok_or_else(|| invalid("outcome record event must be a string"))?;
        let data = payload(record)?;
        let sequence = record_seq(record)?;
        let id = record_id(record)?;
        if !intent_recorded && event != "intent.submitted" {
            return Err(invalid(format!(
                "event {event} precedes intent submission at sequence {sequence}"
            )));
        }
        match event {
            "intent.submitted" | "intent.revised" => {
                let revision = integer_field(data, "revision")
                    .ok_or_else(|| invalid("intent revision must be an integer"))?;
                if event == "intent.submitted" {
                    if intent_recorded || revision != 1 {
                        return Err(invalid("intent submission must be the first revision"));
                    }
                    intent_recorded = true;
                    state = Some("accepted".to_owned());
                } else {
                    let previous = current_revision
                        .ok_or_else(|| invalid("intent revision precedes submission"))?;
                    if revision != previous + 1 {
                        return Err(invalid("intent revisions must increase by one"));
                    }
                    if state.as_deref().is_some_and(|value| {
                        matches!(value, "satisfied" | "partial" | "failed" | "cancelled")
                    }) {
                        return Err(invalid("terminal intent cannot be revised"));
                    }
                }
                let expected_parent = if event == "intent.submitted" {
                    None
                } else {
                    current_revision_hash.as_deref()
                };
                let digest = verify_revision_payload(data, intent_id, revision, expected_parent)?;
                if !revision_hashes.insert(digest.clone()) {
                    return Err(invalid("intent revision hash is duplicated"));
                }
                revisions.insert(revision, digest.clone());
                current_revision = Some(revision);
                current_revision_hash = Some(digest.clone());
            }
            "intent.transitioned" => {
                let from = text(data, "from_state")?;
                let to = text(data, "to_state")?;
                if state.as_deref() != Some(from) || !transition_allowed(from, to) {
                    return Err(invalid(format!(
                        "invalid intent transition {from} -> {to} at sequence {sequence}"
                    )));
                }
                state = Some(to.to_owned());
            }
            "work.interrupted" => {
                const INTERRUPTION_FIELDS: [&str; 14] = [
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
                if data.len() != INTERRUPTION_FIELDS.len()
                    || INTERRUPTION_FIELDS
                        .iter()
                        .any(|field| !data.contains_key(*field))
                    || text(data, "schema")? != "ozagia.outcomes.work_interruption.v1"
                {
                    return Err(invalid("work interruption has unknown or missing fields"));
                }
                let work_id = text(data, "work_id")?;
                let work_index = *work_indices
                    .get(work_id)
                    .ok_or_else(|| invalid("interruption refers to missing work"))?;
                let cause = text(data, "cause")?;
                let target = match cause {
                    "operator_stop" => "cancelled",
                    "timeout" => "failed",
                    "revocation" => "stale",
                    _ => return Err(invalid("work interruption cause is invalid")),
                };
                let work = &work_rows[work_index];
                let from = text(data, "from_state")?;
                if work["state"].as_str() != Some(from)
                    || !matches!(from, "queued" | "running" | "waiting")
                    || text(data, "to_state")? != target
                    || work["revision_hash"].as_str()
                        != data.get("revision_hash").and_then(Value::as_str)
                    || current_revision_hash.as_deref()
                        != data.get("revision_hash").and_then(Value::as_str)
                {
                    return Err(invalid(
                        "work interruption does not match active current work",
                    ));
                }
                if cause == "timeout" && from == "queued" {
                    return Err(invalid("timeout interruption cannot stop queued work"));
                }
                let revision_hash = text(data, "revision_hash")?;
                if data
                    .get("expected_revision_hash")
                    .is_some_and(|value| !value.is_null() && value.as_str() != Some(revision_hash))
                {
                    return Err(invalid("work interruption expected a different revision"));
                }
                let reason = text(data, "reason")?;
                if reason.trim().is_empty() {
                    return Err(invalid("work interruption reason is empty"));
                }
                let request = json!({
                    "intent_id": intent_id,
                    "work_id": work_id,
                    "cause": cause,
                    "reason": reason,
                    "expected_revision_hash": data["expected_revision_hash"],
                    "revocation_ref": data["revocation_ref"],
                });
                let request_hash = canonical_content_hash(&json!({
                    "schema": "ozagia.outcomes.request.v1",
                    "event": "work.interrupted",
                    "intent_id": intent_id,
                    "request": request,
                }))?;
                if text(data, "request_hash")? != request_hash {
                    return Err(invalid("work interruption request hash is invalid"));
                }
                let attempt_id = match data.get("attempt_id") {
                    Some(Value::Null) | None => None,
                    Some(Value::String(value)) => Some(value.as_str()),
                    _ => return Err(invalid("interruption attempt_id must be a string or null")),
                };
                let revocation_ref = data.get("revocation_ref");
                if (cause == "revocation")
                    != revocation_ref.is_some_and(|value| value.as_str().is_some())
                {
                    return Err(invalid(
                        "interruption revocation reference does not match cause",
                    ));
                }
                if cause == "revocation" {
                    let work = &work_rows[work_index];
                    let project_id = work["project_ref"]
                        .as_str()
                        .ok_or_else(|| invalid("revocation interruption requires project work"))?;
                    let revocation_id = revocation_ref
                        .and_then(Value::as_str)
                        .ok_or_else(|| invalid("revocation reference is invalid"))?;
                    let (link_id, revoked_project, revoked_epoch) =
                        revoked_project_scopes.get(revocation_id).ok_or_else(|| {
                            invalid("revocation reference is not a prior scope revoke")
                        })?;
                    if revoked_project != project_id
                        || work["project_link_id"]
                            .as_str()
                            .is_some_and(|work_link| work_link != link_id)
                        || project_scope_epochs.get(link_id) != Some(revoked_epoch)
                    {
                        return Err(invalid(
                            "revocation reference does not match this work's current project scope",
                        ));
                    }
                    let another_scope_remains =
                        if let Some(work_link) = work["project_link_id"].as_str() {
                            active_project_scopes.contains_key(work_link)
                        } else {
                            active_project_scopes
                                .values()
                                .any(|(active_project, _)| active_project == project_id)
                        };
                    if another_scope_remains {
                        return Err(invalid(
                            "another active project scope remains for interrupted work",
                        ));
                    }
                }
                if has_unresolved_effect_for_work(
                    &effects,
                    &attempt_rows,
                    &attempt_indices,
                    work_id,
                ) {
                    return Err(invalid("work interruption cannot close unresolved effects"));
                }
                let attempt_index = attempt_id
                    .map(|attempt_id| {
                        attempt_indices
                            .get(attempt_id)
                            .copied()
                            .ok_or_else(|| invalid("interruption refers to missing attempt"))
                    })
                    .transpose()?;
                if let Some(index) = attempt_index {
                    let attempt = &mut attempt_rows[index];
                    let attempt_from = text(data, "attempt_from_state")?;
                    let expected_outcome = match cause {
                        "operator_stop" | "revocation" => "cancelled",
                        "timeout" => "failed",
                        _ => unreachable!(),
                    };
                    if attempt["work_id"].as_str() != Some(work_id)
                        || attempt["state"].as_str() != Some(attempt_from)
                        || !matches!(attempt_from, "queued" | "running")
                        || attempt["lease_generation"]
                            != data
                                .get("attempt_lease_generation")
                                .cloned()
                                .unwrap_or(Value::Null)
                        || data.get("attempt_outcome").and_then(Value::as_str)
                            != Some(expected_outcome)
                    {
                        return Err(invalid("interruption does not match active attempt"));
                    }
                    attempt["state"] = Value::String("terminal".to_owned());
                    attempt["outcome"] = Value::String(expected_outcome.to_owned());
                    attempt["detail"] = Value::String(reason.to_owned());
                    attempt["evidence_refs"] = json!([]);
                    attempt["finished_at"] = record["timestamp"].clone();
                    attempt["finish_record_id"] = Value::String(id.to_owned());
                    attempt["last_seq"] = json!(sequence);
                } else if [
                    "attempt_from_state",
                    "attempt_lease_generation",
                    "attempt_outcome",
                ]
                .iter()
                .any(|name| data.get(*name).is_some_and(|value| !value.is_null()))
                {
                    return Err(invalid(
                        "interruption has attempt metadata without an attempt",
                    ));
                }
                let work = &mut work_rows[work_index];
                work["state"] = Value::String(target.to_owned());
                work["closed_at"] = record["timestamp"].clone();
                work["last_seq"] = json!(sequence);
                if cause == "revocation" {
                    work["stale_reason"] = Value::String(reason.to_owned());
                    work["stale_reference"] =
                        data.get("revocation_ref").cloned().unwrap_or(Value::Null);
                }
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "work.transitioned" | "work.stale" => {
                let work_id = text(data, "work_id")?;
                let work_index = *work_indices
                    .get(work_id)
                    .ok_or_else(|| invalid("work transition refers to missing work"))?;
                let from = text(data, "from_state")?;
                let to = text(data, "to_state")?;
                let work = &mut work_rows[work_index];
                if work["state"].as_str() != Some(from) || !work_transition_allowed(from, to) {
                    return Err(invalid(format!(
                        "invalid work transition {from} -> {to} at sequence {sequence}"
                    )));
                }
                if event == "work.stale" {
                    if from != "queued" || to != "stale" {
                        return Err(invalid("work.stale must move queued work to stale"));
                    }
                    let reason = text(data, "reason")?;
                    if reason.trim().is_empty() {
                        return Err(invalid("work.stale requires a reason"));
                    }
                    work["stale_reason"] = Value::String(reason.to_owned());
                    work["stale_reference"] =
                        data.get("revision_ref").cloned().unwrap_or(Value::Null);
                } else if to == "stale" {
                    return Err(invalid("stale work requires a work.stale event"));
                }
                work["state"] = Value::String(to.to_owned());
                if to == "running" {
                    work["ever_started"] = Value::Bool(true);
                }
                let old_updated = work["updated_at"].as_i64().unwrap_or_default();
                let now = record["timestamp"].as_i64().unwrap_or(old_updated);
                work["updated_at"] = json!(old_updated.max(now));
                work["last_seq"] = json!(sequence);
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "attempt.queued" => {
                let attempt_id = text(data, "attempt_id")?.to_owned();
                let work_id = text(data, "work_id")?;
                let digest = text(data, "revision_hash")?;
                let revision = integer_field(data, "revision")
                    .ok_or_else(|| invalid("attempt revision must be an integer"))?;
                let work_index = *work_indices
                    .get(work_id)
                    .ok_or_else(|| invalid("queued attempt refers to missing work"))?;
                if !matches!(state.as_deref(), Some("accepted" | "running"))
                    || current_revision != Some(revision)
                    || current_revision_hash.as_deref() != Some(digest)
                    || work_revisions.get(work_id).map(String::as_str) != Some(digest)
                    || !matches!(
                        work_rows[work_index]["state"].as_str(),
                        Some("queued" | "running")
                    )
                    || data.get("state").and_then(Value::as_str) != Some("queued")
                    || attempt_indices.contains_key(&attempt_id)
                {
                    return Err(invalid(
                        "queued attempt does not match current claimable work",
                    ));
                }
                let index = attempt_rows.len();
                attempt_indices.insert(attempt_id.clone(), index);
                attempt_rows.push(json!({
                    "attempt_id": attempt_id,
                    "intent_id": intent_id,
                    "work_id": work_id,
                    "revision": revision,
                    "revision_hash": digest,
                    "state": "queued",
                    "outcome": null,
                    "worker_ref": data.get("worker_ref").cloned().unwrap_or(Value::Null),
                    "assignment_ref": data.get("assignment_ref").cloned().unwrap_or(Value::Null),
                    "baseline_ref": data.get("baseline_ref").cloned().unwrap_or(Value::Null),
                    "lease_generation": data.get("lease_generation").cloned().unwrap_or(Value::Null),
                    "lease_ref": data.get("lease_ref").cloned().unwrap_or(Value::Null),
                    "created_at": record["timestamp"],
                    "started_at": null,
                    "finished_at": null,
                    "detail": null,
                    "evidence_refs": [],
                    "last_seq": sequence,
                    "finish_record_id": null,
                    "expertise_pins": [],
                    "project_link_id": data.get("project_link_id").cloned().unwrap_or(Value::Null),
                    "quota_reservation_id": null,
                }));
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "attempt.finished" => {
                let attempt_id = text(data, "attempt_id")?;
                let attempt_index = *attempt_indices
                    .get(attempt_id)
                    .ok_or_else(|| invalid("finished attempt refers to missing attempt"))?;
                let work_id = text(data, "work_id")?;
                let work_index = *work_indices
                    .get(work_id)
                    .ok_or_else(|| invalid("finished attempt refers to missing work"))?;
                let digest = text(data, "revision_hash")?;
                let revision = integer_field(data, "revision")
                    .ok_or_else(|| invalid("attempt revision must be an integer"))?;
                let outcome = text(data, "outcome")?;
                let target = match outcome {
                    "succeeded" => "completed",
                    "failed" => "failed",
                    "cancelled" => "cancelled",
                    "uncertain" => "waiting",
                    _ => return Err(invalid("attempt outcome is invalid")),
                };
                let attempt = &mut attempt_rows[attempt_index];
                if attempt["state"] != "running"
                    || attempt["work_id"].as_str() != Some(work_id)
                    || attempt["revision_hash"].as_str() != Some(digest)
                    || attempt["revision"].as_i64() != Some(revision)
                    || attempt["lease_generation"]
                        != data.get("lease_generation").cloned().unwrap_or(Value::Null)
                    || data.get("state").and_then(Value::as_str) != Some("terminal")
                {
                    return Err(invalid("finished attempt does not match its running claim"));
                }
                attempt["state"] = Value::String("terminal".to_owned());
                attempt["outcome"] = Value::String(outcome.to_owned());
                attempt["finished_at"] = record["timestamp"].clone();
                attempt["detail"] = data.get("detail").cloned().unwrap_or(Value::Null);
                attempt["evidence_refs"] = data.get("evidence_refs").cloned().unwrap_or(json!([]));
                attempt["last_seq"] = json!(sequence);
                attempt["finish_record_id"] = Value::String(id.to_owned());

                let work = &mut work_rows[work_index];
                let work_state = work["state"].as_str().unwrap_or_default();
                if matches!(work_state, "queued" | "running" | "waiting")
                    && work_transition_allowed(work_state, target)
                {
                    work["state"] = Value::String(target.to_owned());
                    let old_updated = work["updated_at"].as_i64().unwrap_or_default();
                    let now = record["timestamp"].as_i64().unwrap_or(old_updated);
                    work["updated_at"] = json!(old_updated.max(now));
                    work["last_seq"] = json!(sequence);
                    if work_terminal(target) {
                        work["closed_at"] = json!(now);
                    }
                }
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "attempt.started" => {
                let work_id = text(data, "work_id")?;
                let digest = text(data, "revision_hash")?;
                let attempt_id = text(data, "attempt_id")?.to_owned();
                let revision = integer_field(data, "revision")
                    .ok_or_else(|| invalid("attempt revision must be an integer"))?;
                if work_revisions.get(work_id).map(String::as_str) != Some(digest)
                    || revisions.get(&revision).map(String::as_str) != Some(digest)
                    || current_revision != Some(revision)
                    || current_revision_hash.as_deref() != Some(digest)
                {
                    return Err(invalid(format!(
                        "attempt refers to unknown work or revision at sequence {sequence}"
                    )));
                }
                let work_index = *work_indices
                    .get(work_id)
                    .ok_or_else(|| invalid("attempt refers to missing work"))?;
                let work = &mut work_rows[work_index];
                let work_state = work["state"].as_str().unwrap_or_default();
                if !matches!(state.as_deref(), Some("accepted" | "running"))
                    || !matches!(work_state, "queued" | "running")
                    || !matches!(
                        data.get("previous_state"),
                        None | Some(Value::Null) | Some(Value::String(_))
                    )
                    || data
                        .get("previous_state")
                        .and_then(Value::as_str)
                        .is_some_and(|value| value != "queued")
                {
                    return Err(invalid(format!(
                        "attempt cannot start from intent/work state at sequence {sequence}"
                    )));
                }
                if work_state == "queued" {
                    work["state"] = Value::String("running".to_owned());
                    let old_updated = work["updated_at"].as_i64().unwrap_or_default();
                    let now = record["timestamp"].as_i64().unwrap_or(old_updated);
                    work["updated_at"] = json!(old_updated.max(now));
                    work["last_seq"] = json!(sequence);
                }
                work["ever_started"] = Value::Bool(true);

                let attempt_index = if let Some(index) = attempt_indices.get(&attempt_id) {
                    let attempt = &attempt_rows[*index];
                    if attempt["state"] != "queued"
                        || attempt["work_id"].as_str() != Some(work_id)
                        || attempt["revision_hash"].as_str() != Some(digest)
                    {
                        return Err(invalid("attempt start does not match its queued attempt"));
                    }
                    *index
                } else {
                    let index = attempt_rows.len();
                    attempt_indices.insert(attempt_id.clone(), index);
                    attempt_rows.push(json!({
                        "attempt_id": attempt_id,
                        "intent_id": intent_id,
                        "work_id": work_id,
                        "revision": revision,
                        "revision_hash": digest,
                        "state": "queued",
                        "outcome": null,
                        "worker_ref": null,
                        "assignment_ref": null,
                        "baseline_ref": null,
                        "lease_generation": data.get("lease_generation").cloned().unwrap_or(Value::Null),
                        "lease_ref": null,
                        "created_at": record["timestamp"],
                        "started_at": null,
                        "finished_at": null,
                        "detail": null,
                        "evidence_refs": [],
                        "last_seq": sequence,
                        "finish_record_id": null,
                        "expertise_pins": [],
                        "project_link_id": data.get("project_link_id").cloned().unwrap_or(Value::Null),
                        "quota_reservation_id": data.get("quota_reservation_id").cloned().unwrap_or(Value::Null),
                    }));
                    index
                };
                let attempt = &mut attempt_rows[attempt_index];
                attempt["state"] = Value::String("running".to_owned());
                attempt["worker_ref"] = data.get("worker_ref").cloned().unwrap_or(Value::Null);
                attempt["assignment_ref"] =
                    data.get("assignment_ref").cloned().unwrap_or(Value::Null);
                attempt["baseline_ref"] = data.get("baseline_ref").cloned().unwrap_or(Value::Null);
                attempt["lease_generation"] =
                    data.get("lease_generation").cloned().unwrap_or(Value::Null);
                attempt["lease_ref"] = data.get("lease_ref").cloned().unwrap_or(Value::Null);
                attempt["started_at"] = record["timestamp"].clone();
                attempt["last_seq"] = json!(sequence);
                attempt["expertise_pins"] =
                    data.get("expertise_pins").cloned().unwrap_or(json!([]));
                attempt["project_link_id"] =
                    data.get("project_link_id").cloned().unwrap_or(Value::Null);
                attempt["quota_reservation_id"] = data
                    .get("quota_reservation_id")
                    .cloned()
                    .unwrap_or(Value::Null);
                if let Some(claim) = data.get("study_claim") {
                    attempt["study_claim"] = claim.clone();
                }
                match state.as_deref() {
                    Some("accepted") => state = Some("running".to_owned()),
                    Some("running") => {}
                    Some(other) => {
                        return Err(invalid(format!(
                            "intent is {other}; an attempt cannot start at sequence {sequence}"
                        )))
                    }
                    None => return Err(invalid("attempt starts before intent submission")),
                }
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "work.added" => {
                let work_id = text(data, "work_id")?.to_owned();
                let digest = text(data, "revision_hash")?.to_owned();
                let revision = integer_field(data, "revision")
                    .ok_or_else(|| invalid("work revision must be an integer"))?;
                if revisions.get(&revision) != Some(&digest) || !revision_hashes.contains(&digest) {
                    return Err(invalid("work refers to an unknown revision"));
                }
                if text(data, "state")? != "queued" {
                    return Err(invalid("new work must be queued"));
                }
                let project_ref = data.get("project_ref").and_then(Value::as_str);
                let project_link_id = data.get("project_link_id").and_then(Value::as_str);
                if let Some(link_id) = project_link_id {
                    if project_ref.is_none()
                        || active_project_links.get(link_id).map(String::as_str) != project_ref
                    {
                        return Err(invalid(
                            "work project link must be active and match its project",
                        ));
                    }
                }
                if work_revisions
                    .insert(work_id.clone(), digest.clone())
                    .is_some()
                {
                    return Err(invalid("work id is duplicated"));
                }
                let index = work_rows.len();
                work_indices.insert(work_id.clone(), index);
                work_rows.push(json!({
                    "work_id": work_id,
                    "intent_id": intent_id,
                    "revision": revision,
                    "revision_hash": digest,
                    "title": text(data, "title")?,
                    "kind": text(data, "kind")?,
                    "state": "queued",
                    "project_ref": data.get("project_ref").cloned().unwrap_or(Value::Null),
                    "project_link_id": data.get("project_link_id").cloned().unwrap_or(Value::Null),
                    "context_refs": data.get("context_refs").cloned().unwrap_or(json!([])),
                    "details": data.get("details").cloned().unwrap_or(json!({})),
                    "created_at": record["timestamp"],
                    "updated_at": record["timestamp"],
                    "last_seq": sequence,
                    "stale_reason": null,
                    "stale_reference": null,
                    "closed_at": null,
                    "depends_on": data.get("depends_on").cloned().unwrap_or(json!([])),
                    "workflow_node": null,
                    "ever_started": false,
                }));
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "gate.created" => {
                let gate_id = text(data, "gate_id")?.to_owned();
                let digest = text(data, "revision_hash")?.to_owned();
                if !revision_hashes.contains(&digest) {
                    return Err(invalid("gate refers to an unknown revision"));
                }
                if gates.insert(gate_id, digest).is_some() {
                    return Err(invalid("gate id is duplicated"));
                }
                gate_rows.push(projection(
                    record,
                    data,
                    &[
                        "gate_id",
                        "revision_hash",
                        "required",
                        "target",
                        "action_digest",
                        "expected_base",
                        "expires_at",
                    ],
                ));
            }
            "decision.recorded" => {
                let gate_id = text(data, "gate_id")?;
                let digest = text(data, "revision_hash")?;
                if gates.get(gate_id).map(String::as_str) != Some(digest) {
                    return Err(invalid("decision does not match its gate revision"));
                }
                let decision = text(data, "decision")?;
                if decision != "approved" {
                    warnings.push(json!({
                        "kind": "non_approved_decision",
                        "seq": sequence,
                        "record_id": id,
                        "gate_id": gate_id,
                        "decision": decision,
                    }));
                }
                decisions.push(projection(
                    record,
                    data,
                    &[
                        "gate_id",
                        "decision",
                        "revision_hash",
                        "detail",
                        "evidence_refs",
                    ],
                ));
            }
            "evidence.recorded" => {
                let digest = text(data, "revision_hash")?;
                if !revision_hashes.contains(digest) {
                    return Err(invalid("evidence refers to an unknown revision"));
                }
                let freshness = text(data, "freshness")?;
                let row = projection(
                    record,
                    data,
                    &[
                        "evidence_id",
                        "source",
                        "revision_hash",
                        "freshness",
                        "artifact_digest",
                        "coverage",
                        "refs",
                    ],
                );
                if freshness != "current" {
                    warnings.push(json!({
                        "kind": "evidence_not_current",
                        "seq": sequence,
                        "record_id": id,
                        "freshness": freshness,
                        "revision_hash": digest,
                    }));
                }
                evidence.push(row);
            }
            "effect.recorded" => {
                let attempt_id = text(data, "attempt_id")?;
                let attempt_index = *attempt_indices
                    .get(attempt_id)
                    .ok_or_else(|| invalid("effect refers to missing attempt"))?;
                let attempt = &attempt_rows[attempt_index];
                let revision_hash = text(data, "revision_hash")?;
                let effect_state = text(data, "state")?;
                if attempt["revision_hash"].as_str() != Some(revision_hash)
                    || attempt["lease_generation"]
                        != data.get("lease_generation").cloned().unwrap_or(Value::Null)
                    || !matches!(
                        effect_state,
                        "intended" | "applied" | "uncertain" | "reconciled" | "failed"
                    )
                {
                    return Err(invalid(
                        "effect does not match its attempt revision or lease",
                    ));
                }
                text(data, "effect_key")?;
                text(data, "target")?;
                let mut row = data.clone();
                for name in ["seq", "record_id", "timestamp", "actor", "intent_id"] {
                    if let Some(value) = record.get(name) {
                        row.insert(name.to_owned(), value.clone());
                    }
                }
                effects.push(Value::Object(row));
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "outcome.recorded" => {
                let digest = text(data, "revision_hash")?;
                if !revision_hashes.contains(digest) {
                    return Err(invalid("outcome refers to an unknown revision"));
                }
                outcomes.push(projection(
                    record,
                    data,
                    &[
                        "status",
                        "summary",
                        "revision_hash",
                        "criteria_satisfied",
                        "evidence_refs",
                        "decision_ref",
                    ],
                ));
            }
            "project.linked" => {
                const PROJECT_LINK_FIELDS: [&str; 9] = [
                    "schema",
                    "intent_id",
                    "link_id",
                    "project_id",
                    "primary",
                    "provenance",
                    "access_scope",
                    "state",
                    "request_hash",
                ];
                if data.len() != PROJECT_LINK_FIELDS.len()
                    || PROJECT_LINK_FIELDS
                        .iter()
                        .any(|field| !data.contains_key(*field))
                    || text(data, "schema")? != "ozagia.outcomes.project_link.v1"
                    || text(data, "intent_id")? != intent_id
                    || text(data, "state")? != "active"
                {
                    return Err(invalid("project link has unknown or missing fields"));
                }
                let link_id = text(data, "link_id")?.to_owned();
                let project_id = text(data, "project_id")?.to_owned();
                if !data.get("primary").is_some_and(Value::is_boolean)
                    || !matches!(
                        data.get("access_scope"),
                        Some(Value::Null | Value::String(_))
                    )
                    || project_link_ids.contains(&link_id)
                {
                    return Err(invalid("project link identity or properties are invalid"));
                }
                let provenance = text(data, "provenance")?;
                let request_hash = canonical_content_hash(&json!({
                    "schema": "ozagia.outcomes.request.v1",
                    "event": event,
                    "intent_id": intent_id,
                    "request": {
                        "intent_id": intent_id,
                        "link_id": link_id,
                        "project_id": project_id,
                        "primary": data["primary"],
                        "provenance": provenance,
                        "access_scope": data["access_scope"],
                    },
                }))?;
                if text(data, "request_hash")? != request_hash {
                    return Err(invalid("project link request hash is invalid"));
                }
                project_link_ids.insert(link_id.clone());
                active_project_links.insert(link_id, project_id);
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "project.unlinked" => {
                const PROJECT_UNLINK_FIELDS: [&str; 6] = [
                    "schema",
                    "link_id",
                    "project_id",
                    "provenance",
                    "reason",
                    "request_hash",
                ];
                if data.len() != PROJECT_UNLINK_FIELDS.len()
                    || PROJECT_UNLINK_FIELDS
                        .iter()
                        .any(|field| !data.contains_key(*field))
                    || text(data, "schema")? != "ozagia.outcomes.project_link.v1"
                {
                    return Err(invalid("project unlink has unknown or missing fields"));
                }
                let link_id = text(data, "link_id")?;
                let project_id = text(data, "project_id")?;
                let provenance = text(data, "provenance")?;
                let reason = text(data, "reason")?;
                if active_project_links.get(link_id).map(String::as_str) != Some(project_id) {
                    return Err(invalid("project unlink does not match an active link"));
                }
                let request_body = |requested_project_id: Value| {
                    json!({
                        "schema": "ozagia.outcomes.request.v1",
                        "event": event,
                        "intent_id": intent_id,
                        "request": {
                            "intent_id": intent_id,
                            "link_id": link_id,
                            "project_id": requested_project_id,
                            "provenance": provenance,
                            "reason": reason,
                        },
                    })
                };
                let resolved_hash = canonical_content_hash(&request_body(json!(project_id)))?;
                let inherited_hash = canonical_content_hash(&request_body(Value::Null))?;
                if text(data, "request_hash")? != resolved_hash
                    && text(data, "request_hash")? != inherited_hash
                {
                    return Err(invalid("project unlink request hash is invalid"));
                }
                if has_unresolved_backend_effect_for_link(
                    &effects,
                    &attempt_rows,
                    &attempt_indices,
                    link_id,
                ) {
                    return Err(invalid(
                        "project unlink cannot proceed with an unresolved backend effect",
                    ));
                }
                active_project_links.remove(link_id);
                active_project_scopes.remove(link_id);
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "project.scope_granted" => {
                const SCOPE_GRANT_FIELDS: [&str; 9] = [
                    "schema",
                    "link_id",
                    "project_id",
                    "principal",
                    "capabilities",
                    "scope_ref",
                    "epoch",
                    "provenance",
                    "request_hash",
                ];
                if data.len() != SCOPE_GRANT_FIELDS.len()
                    || SCOPE_GRANT_FIELDS
                        .iter()
                        .any(|field| !data.contains_key(*field))
                    || text(data, "schema")? != "ozagia.outcomes.project_scope.v1"
                {
                    return Err(invalid("project scope grant has unknown or missing fields"));
                }
                let link_id = text(data, "link_id")?.to_owned();
                let project_id = text(data, "project_id")?.to_owned();
                let scope_ref = text(data, "scope_ref")?.to_owned();
                let epoch = integer_field(data, "epoch")
                    .filter(|epoch| *epoch > 0)
                    .ok_or_else(|| invalid("project scope grant epoch is invalid"))?;
                let expected_epoch = project_scope_epochs.get(&link_id).copied().unwrap_or(0) + 1;
                if epoch != expected_epoch
                    || active_project_scopes.contains_key(&link_id)
                    || scope_ref != format!("scope-{link_id}-{epoch}")
                    || active_project_links.get(&link_id) != Some(&project_id)
                {
                    return Err(invalid(
                        "project scope grant epoch, link, or identity is invalid",
                    ));
                }
                let principal = text(data, "principal")?;
                let uid = principal.strip_prefix("local-user:").unwrap_or_default();
                if uid.is_empty()
                    || !uid.bytes().all(|byte| byte.is_ascii_digit())
                    || text(data, "provenance")? != "ozagia.local-os-uid.v1"
                {
                    return Err(invalid("project scope grant provenance is invalid"));
                }
                let capabilities = data
                    .get("capabilities")
                    .and_then(Value::as_array)
                    .ok_or_else(|| invalid("project scope capabilities are invalid"))?;
                let mut caps = capabilities
                    .iter()
                    .map(|value| {
                        value
                            .as_str()
                            .map(str::to_owned)
                            .ok_or_else(|| invalid("project scope capability is invalid"))
                    })
                    .collect::<Result<Vec<_>, _>>()?;
                let original_caps = caps.clone();
                caps.sort();
                caps.dedup();
                if caps.is_empty()
                    || caps != original_caps
                    || caps
                        .iter()
                        .any(|cap| !matches!(cap.as_str(), "read" | "write"))
                {
                    return Err(invalid("project scope capabilities are invalid"));
                }
                let request_hash = canonical_content_hash(&json!({
                    "schema": "ozagia.outcomes.request.v1",
                    "event": event,
                    "intent_id": intent_id,
                    "request": {
                        "intent_id": intent_id,
                        "link_id": link_id,
                        "capabilities": caps,
                    },
                }))?;
                if text(data, "request_hash")? != request_hash {
                    return Err(invalid("project scope grant request hash is invalid"));
                }
                project_scope_epochs.insert(link_id.clone(), epoch);
                active_project_scopes.insert(link_id, (project_id, scope_ref));
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "project.scope_revoked" => {
                const SCOPE_REVOKE_FIELDS: [&str; 7] = [
                    "schema",
                    "link_id",
                    "project_id",
                    "scope_ref",
                    "epoch",
                    "reason",
                    "request_hash",
                ];
                if data.len() != SCOPE_REVOKE_FIELDS.len()
                    || SCOPE_REVOKE_FIELDS
                        .iter()
                        .any(|field| !data.contains_key(*field))
                    || text(data, "schema")? != "ozagia.outcomes.project_scope.v1"
                {
                    return Err(invalid(
                        "project scope revoke has unknown or missing fields",
                    ));
                }
                let link_id = text(data, "link_id")?.to_owned();
                let project_id = text(data, "project_id")?.to_owned();
                let scope_ref = text(data, "scope_ref")?;
                let reason = text(data, "reason")?;
                let epoch = integer_field(data, "epoch")
                    .filter(|epoch| *epoch > 0)
                    .ok_or_else(|| invalid("project scope revoke epoch is invalid"))?;
                let expected_epoch = project_scope_epochs.get(&link_id).copied().unwrap_or(0) + 1;
                if reason.trim().is_empty()
                    || epoch != expected_epoch
                    || active_project_links.get(&link_id) != Some(&project_id)
                    || active_project_scopes.get(&link_id)
                        != Some(&(project_id.clone(), scope_ref.to_owned()))
                {
                    return Err(invalid(
                        "project scope revoke does not match its active grant",
                    ));
                }
                if has_unresolved_backend_effect_for_link(
                    &effects,
                    &attempt_rows,
                    &attempt_indices,
                    &link_id,
                ) {
                    return Err(invalid(
                        "project scope revoke cannot proceed with an unresolved backend effect",
                    ));
                }
                let request_hash = canonical_content_hash(&json!({
                    "schema": "ozagia.outcomes.request.v1",
                    "event": event,
                    "intent_id": intent_id,
                    "request": {
                        "intent_id": intent_id,
                        "link_id": link_id,
                        "reason": reason,
                    },
                }))?;
                if text(data, "request_hash")? != request_hash {
                    return Err(invalid("project scope revoke request hash is invalid"));
                }
                project_scope_epochs.insert(link_id.clone(), epoch);
                active_project_scopes.remove(&link_id);
                revoked_project_scopes.insert(id.to_owned(), (link_id, project_id, epoch));
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "project.backend_effect_terminal" => {
                const BACKEND_TERMINAL_FIELDS: [&str; 19] = [
                    "schema",
                    "attempt_id",
                    "effect_key",
                    "mapping_id",
                    "mapping_revision",
                    "link_id",
                    "scope_ref",
                    "scope_epoch",
                    "principal",
                    "terminal_state",
                    "request_digest",
                    "expected_backend_revision",
                    "new_backend_revision",
                    "observed_receipt",
                    "conflict_receipt",
                    "no_write",
                    "detail",
                    "reconciliation",
                    "request_hash",
                ];
                if data.len() != BACKEND_TERMINAL_FIELDS.len()
                    || BACKEND_TERMINAL_FIELDS
                        .iter()
                        .any(|field| !data.contains_key(*field))
                    || text(data, "schema")? != "ozagia.outcomes.backend_effect_terminal.v1"
                {
                    return Err(invalid(
                        "backend terminal event has unknown or missing fields",
                    ));
                }
                let attempt_id = text(data, "attempt_id")?;
                let attempt_index = *attempt_indices
                    .get(attempt_id)
                    .ok_or_else(|| invalid("backend terminal attempt is missing"))?;
                let attempt = &attempt_rows[attempt_index];
                let work_id = attempt["work_id"]
                    .as_str()
                    .ok_or_else(|| invalid("backend terminal attempt has no work"))?;
                let effect_key = text(data, "effect_key")?;
                let link_id = text(data, "link_id")?;
                let scope_ref = text(data, "scope_ref")?;
                let mapping_id = text(data, "mapping_id")?;
                let mapping_revision = integer_field(data, "mapping_revision")
                    .filter(|value| *value > 0)
                    .ok_or_else(|| invalid("backend terminal mapping revision is invalid"))?;
                let scope_epoch = integer_field(data, "scope_epoch")
                    .filter(|value| *value > 0)
                    .ok_or_else(|| invalid("backend terminal scope epoch is invalid"))?;
                let terminal_state = text(data, "terminal_state")?;
                if !matches!(terminal_state, "applied" | "failed")
                    || !data.get("no_write").is_some_and(Value::is_boolean)
                    || !data.get("reconciliation").is_some_and(Value::is_boolean)
                    || text(data, "principal")?.trim().is_empty()
                    || text(data, "detail")?.trim().is_empty()
                    || text(data, "expected_backend_revision")?.is_empty()
                    || !active_project_links.contains_key(link_id)
                {
                    return Err(invalid("backend terminal state or flags are invalid"));
                }
                let receipt = data
                    .get("observed_receipt")
                    .and_then(Value::as_object)
                    .ok_or_else(|| invalid("backend terminal receipt is invalid"))?;
                let digest = text(data, "request_digest")?;
                if receipt.get("effect_kind").and_then(Value::as_str) != Some("project_backend")
                    || receipt.get("request_digest").and_then(Value::as_str) != Some(digest)
                    || receipt.get("mapping_id").and_then(Value::as_str) != Some(mapping_id)
                    || receipt.get("mapping_revision").and_then(Value::as_i64)
                        != Some(mapping_revision)
                    || receipt.get("link_id").and_then(Value::as_str) != Some(link_id)
                    || receipt.get("scope_ref").and_then(Value::as_str) != Some(scope_ref)
                    || receipt.get("scope_epoch").and_then(Value::as_i64) != Some(scope_epoch)
                {
                    return Err(invalid("backend terminal receipt identity is inconsistent"));
                }
                let mut request = Map::new();
                for (name, value) in data {
                    if !matches!(name.as_str(), "schema" | "request_hash") {
                        request.insert(name.clone(), value.clone());
                    }
                }
                let request_hash = canonical_content_hash(&json!({
                    "schema": "ozagia.outcomes.request.v1",
                    "event": event,
                    "intent_id": intent_id,
                    "request": Value::Object(request),
                }))?;
                if text(data, "request_hash")? != request_hash {
                    return Err(invalid("backend terminal request hash is invalid"));
                }
                let prior_effects =
                    latest_effects_by_work(&effects, &attempt_rows, &attempt_indices);
                let prior = prior_effects
                    .get(&(work_id.to_owned(), effect_key.to_owned()))
                    .ok_or_else(|| invalid("backend terminal has no prepared effect"))?;
                let prepared_receipt = prior
                    .get("observed_receipt")
                    .and_then(Value::as_object)
                    .ok_or_else(|| invalid("prepared backend receipt is missing"))?;
                if !matches!(
                    prior.get("state").and_then(Value::as_str),
                    Some("intended" | "uncertain")
                ) || prior.get("attempt_id").and_then(Value::as_str) != Some(attempt_id)
                    || prior.get("target").and_then(Value::as_str)
                        != receipt.get("backend_ref").and_then(Value::as_str)
                    || prior.get("expected_base").and_then(Value::as_str)
                        != data
                            .get("expected_backend_revision")
                            .and_then(Value::as_str)
                    || prepared_receipt
                        .get("request_digest")
                        .and_then(Value::as_str)
                        != Some(digest)
                    || prepared_receipt.get("mapping_id").and_then(Value::as_str)
                        != Some(mapping_id)
                    || prepared_receipt
                        .get("mapping_revision")
                        .and_then(Value::as_i64)
                        != Some(mapping_revision)
                    || prepared_receipt.get("link_id").and_then(Value::as_str) != Some(link_id)
                    || prepared_receipt.get("scope_ref").and_then(Value::as_str) != Some(scope_ref)
                    || prepared_receipt.get("scope_epoch").and_then(Value::as_i64)
                        != Some(scope_epoch)
                {
                    return Err(invalid(
                        "backend terminal does not match the latest unresolved effect",
                    ));
                }
                let new_revision = data.get("new_backend_revision");
                let conflict_receipt = data.get("conflict_receipt");
                let no_write = data["no_write"].as_bool().unwrap_or(false);
                if (terminal_state == "applied"
                    && (new_revision.map_or(true, Value::is_null)
                        || !conflict_receipt.map_or(true, Value::is_null)
                        || no_write))
                    || (terminal_state == "failed"
                        && (new_revision.is_some_and(|value| !value.is_null())
                            || no_write == conflict_receipt.is_some_and(Value::is_object)))
                {
                    return Err(invalid("backend terminal result fields are inconsistent"));
                }
                let mut effect = json!({
                    "schema": "ozagia.outcomes.effect_receipt.v1",
                    "attempt_id": attempt_id,
                    "effect_key": effect_key,
                    "state": terminal_state,
                    "target": prior["target"],
                    "expected_base": data["expected_backend_revision"],
                    "observed_receipt": data["observed_receipt"],
                    "lease_generation": attempt["lease_generation"],
                    "evidence_refs": [],
                    "detail": data["detail"],
                    "revision_hash": attempt["revision_hash"],
                    "request_hash": data["request_hash"],
                });
                for field in ["seq", "record_id", "timestamp", "actor", "intent_id"] {
                    if let Some(value) = record.get(field) {
                        effect[field] = value.clone();
                    }
                }
                effects.push(effect);
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            "event.appended" => {
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
            _ => {
                unreplayed_events.push(json!({
                    "seq": sequence,
                    "record_id": id,
                    "event": event,
                }));
            }
        }
        if let Some(number) = current_revision {
            if revisions.get(&number) != current_revision_hash.as_ref() {
                return Err(invalid("current revision state is inconsistent"));
            }
        }
    }

    if !intent_recorded {
        return Err(invalid(format!("intent {intent_id:?} does not exist")));
    }
    let current_hash = current_revision_hash
        .as_deref()
        .ok_or_else(|| invalid("intent has no current revision"))?;
    let mut current_outcome = None;
    let mut historical_outcomes = Vec::new();
    for outcome in outcomes {
        if outcome.get("revision_hash").and_then(Value::as_str) == Some(current_hash) {
            current_outcome = Some(outcome);
        } else {
            historical_outcomes.push(outcome);
        }
    }
    Ok(json!({
        "schema": "ozagia.outcomes.history.v1",
        "intent_id": intent_id,
        "cursor": cursor,
        "tail_truncated": torn_bytes > 0,
        "torn_bytes": torn_bytes,
        "state": state,
        "state_complete": unreplayed_events.is_empty(),
        "current_revision": current_revision,
        "current_revision_hash": current_hash,
        "work": work_rows,
        "attempts": attempt_rows,
        "current_outcome": current_outcome,
        "historical_outcomes": historical_outcomes,
        "evidence": evidence,
        "effects": effects,
        "gates": gate_rows,
        "decisions": decisions,
        "warnings": warnings,
        "unreplayed_events": unreplayed_events,
    }))
}
