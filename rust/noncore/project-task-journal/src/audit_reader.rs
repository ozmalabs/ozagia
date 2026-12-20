//! Independent, read-only verifier for project-task journal snapshots.
//!
//! This reader accepts bytes from a caller and never opens, truncates, locks,
//! or appends a journal. Its JSON/hash-chain implementation is separate from
//! `FileJournal::replay`; it exposes the qualified claim and route outcome
//! records at one verified cursor for cross-checking.

use serde::Serialize;
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

const SCHEMA_V1: &str = "ozagia.project-task-journal.record.v1";
const SCHEMA_V2: &str = "ozagia.project-task-journal.record.v2";

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AuditClaim {
    pub seq: u64,
    pub task: String,
    pub address: Value,
    pub snapshot_digest: String,
    pub source_revisions: Value,
    pub revision: u64,
    pub paths: Vec<String>,
    pub owner: String,
    pub generation: u64,
    pub expires_at: u64,
    pub idempotency: String,
    pub receipt: String,
    pub decision_time: Option<u64>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AuditRouteEvent {
    pub seq: u64,
    pub task: String,
    pub scope: String,
    pub event_id: String,
    pub receipt: String,
    pub evidence: Value,
}

#[derive(Clone, Debug, Default, Eq, PartialEq)]
pub struct AuditSnapshot {
    pub cursor: u64,
    pub head_hash: Option<String>,
    pub torn_bytes: usize,
    pub claims: Vec<AuditClaim>,
    pub route_events: Vec<AuditRouteEvent>,
    /// All receipt-bearing operations, including process intent call IDs.
    /// Presence records a journal entry, never authorization or execution.
    pub receipts: BTreeMap<String, String>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AuditError(pub String);

impl std::fmt::Display for AuditError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for AuditError {}

fn fail(message: impl Into<String>) -> AuditError {
    AuditError(message.into())
}

fn sha256(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

fn record_digest(
    schema: &str,
    seq: u64,
    previous: &Value,
    event: &Value,
    decision_time: Option<u64>,
) -> Result<String, AuditError> {
    let mut body = Map::new();
    body.insert("schema".into(), Value::String(schema.into()));
    body.insert("seq".into(), Value::Number(seq.into()));
    body.insert("prev_hash".into(), previous.clone());
    body.insert("event".into(), event.clone());
    if let Some(time) = decision_time {
        body.insert("decision_time".into(), Value::Number(time.into()));
    }
    let bytes = serde_json::to_vec(&Value::Object(body))
        .map_err(|error| fail(format!("cannot encode hash body: {error}")))?;
    Ok(sha256(&bytes))
}

fn string<'a>(record: &'a Value, name: &str) -> Result<&'a str, AuditError> {
    record
        .get(name)
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .ok_or_else(|| fail(format!("{name} is missing or empty")))
}

#[derive(Serialize)]
struct AddressKey<'a> {
    portfolio_id: &'a str,
    project_id: &'a str,
    plan_id: &'a str,
    task_id: &'a str,
}

fn address_key(address: &Value) -> Result<String, AuditError> {
    let field = |name| {
        address
            .get(name)
            .and_then(Value::as_str)
            .ok_or_else(|| fail(format!("qualified claim address {name} is invalid")))
    };
    serde_json::to_string(&AddressKey {
        portfolio_id: field("portfolio_id")?,
        project_id: field("project_id")?,
        plan_id: field("plan_id")?,
        task_id: field("task_id")?,
    })
    .map_err(|error| fail(format!("cannot encode qualified claim address: {error}")))
}

/// Verify complete records from a byte snapshot without repairing a torn tail.
/// The cursor and extracted events describe the same fully verified prefix.
pub fn read_bytes(bytes: &[u8]) -> Result<AuditSnapshot, AuditError> {
    if bytes.len() as u64 > crate::MAX_JOURNAL_BYTES {
        return Err(fail("journal snapshot exceeds byte bound"));
    }
    let complete_len = bytes
        .iter()
        .rposition(|byte| *byte == b'\n')
        .map_or(0, |i| i + 1);
    let complete = &bytes[..complete_len];
    let mut snapshot = AuditSnapshot {
        torn_bytes: bytes.len() - complete_len,
        ..AuditSnapshot::default()
    };
    for (index, terminated) in complete.split_inclusive(|byte| *byte == b'\n').enumerate() {
        let line = &terminated[..terminated.len() - 1];
        if line.is_empty() || line.len() > crate::MAX_RECORD_BYTES {
            return Err(fail(format!(
                "invalid complete record at line {}",
                index + 1
            )));
        }
        let record: Value = serde_json::from_slice(line)
            .map_err(|error| fail(format!("invalid JSON at line {}: {error}", index + 1)))?;
        let canonical = serde_json::to_vec(&record)
            .map_err(|error| fail(format!("cannot canonicalize line {}: {error}", index + 1)))?;
        if canonical != *line {
            return Err(fail(format!("non-canonical record at line {}", index + 1)));
        }
        let schema = string(&record, "schema")?;
        let sequence = record
            .get("seq")
            .and_then(Value::as_u64)
            .ok_or_else(|| fail("seq is invalid"))?;
        let previous = record
            .get("prev_hash")
            .ok_or_else(|| fail("missing previous hash"))?;
        let event = record
            .get("event")
            .ok_or_else(|| fail("event is missing"))?;
        let decision_time = record.get("decision_time").and_then(Value::as_u64);
        let valid_schema = match schema {
            SCHEMA_V1 => decision_time.is_none() && record.get("decision_time").is_none(),
            SCHEMA_V2 => decision_time.is_some(),
            _ => false,
        };
        if !valid_schema {
            return Err(fail(format!("unsupported record schema {schema}")));
        }
        let fields = if schema == SCHEMA_V1 { 5 } else { 6 };
        if record.as_object().map(Map::len) != Some(fields) {
            return Err(fail("unexpected record fields"));
        }
        let linked = match &snapshot.head_hash {
            None => previous.is_null(),
            Some(head) => previous.as_str() == Some(head.as_str()),
        };
        if sequence != snapshot.cursor + 1 || !linked {
            return Err(fail(format!(
                "sequence or previous hash mismatch at line {}",
                index + 1
            )));
        }
        let stored = string(&record, "hash")?;
        let expected = record_digest(schema, sequence, previous, event, decision_time)?;
        if stored != expected {
            return Err(fail(format!("record hash mismatch at line {}", index + 1)));
        }
        let kind = string(event, "kind")?;
        let key = match kind {
            "qualified_claim" | "coordinator_control" | "commit" | "import" => {
                Some(string(event, "idempotency")?)
            }
            "process_intent_evidence" => Some(string(&event["intent"], "call_id")?),
            "route_outcome_evidence" => Some(string(event, "event_id")?),
            "preview" | "claim" | "cancel" if event.get("receipt").is_none() => None,
            _ => return Err(fail("unsupported journal operation")),
        };
        if let Some(key) = key {
            let receipt = string(event, "receipt")?;
            if snapshot
                .receipts
                .insert(key.into(), receipt.into())
                .is_some()
            {
                return Err(fail(format!("duplicate receipt key at line {}", index + 1)));
            }
        }
        match kind {
            "qualified_claim" => {
                let address = event
                    .get("address")
                    .cloned()
                    .ok_or_else(|| fail("qualified claim has no address"))?;
                let task = string(event, "task")?.to_owned();
                if address_key(&address)? != task {
                    return Err(fail("qualified claim task/address mismatch"));
                }
                let paths = event
                    .get("paths")
                    .and_then(Value::as_array)
                    .ok_or_else(|| fail("qualified claim paths are invalid"))?
                    .iter()
                    .map(|path| {
                        path.as_str()
                            .map(str::to_owned)
                            .ok_or_else(|| fail("qualified claim path is invalid"))
                    })
                    .collect::<Result<Vec<_>, _>>()?;
                let receipt = string(event, "receipt")?.to_owned();
                let idempotency = string(event, "idempotency")?.to_owned();
                snapshot.claims.push(AuditClaim {
                    seq: sequence,
                    task,
                    address,
                    snapshot_digest: string(event, "snapshot_digest")?.into(),
                    source_revisions: event
                        .get("source_revisions")
                        .cloned()
                        .ok_or_else(|| fail("qualified claim source revisions are missing"))?,
                    revision: event
                        .get("revision")
                        .and_then(Value::as_u64)
                        .ok_or_else(|| fail("qualified claim revision is invalid"))?,
                    paths,
                    owner: string(event, "owner")?.into(),
                    generation: event
                        .get("generation")
                        .and_then(Value::as_u64)
                        .ok_or_else(|| fail("qualified claim generation is invalid"))?,
                    expires_at: event
                        .get("expires_at")
                        .and_then(Value::as_u64)
                        .ok_or_else(|| fail("qualified claim expiry is invalid"))?,
                    idempotency,
                    receipt,
                    decision_time,
                });
            }
            "route_outcome_evidence" => {
                let event_id = string(event, "event_id")?.to_owned();
                let receipt = string(event, "receipt")?.to_owned();
                snapshot.route_events.push(AuditRouteEvent {
                    seq: sequence,
                    task: string(event, "task")?.into(),
                    scope: string(event, "scope")?.into(),
                    event_id,
                    receipt,
                    evidence: event
                        .get("evidence")
                        .cloned()
                        .ok_or_else(|| fail("route evidence is missing"))?,
                });
            }
            _ => {}
        }
        snapshot.cursor = sequence;
        snapshot.head_hash = Some(stored.into());
    }
    Ok(snapshot)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Value {
        let data: Value =
            serde_json::from_str(include_str!("../fixtures/record-envelope.v1.json")).unwrap();
        data["record"].clone()
    }

    fn line(record: &Value) -> Vec<u8> {
        let mut bytes = serde_json::to_vec(record).unwrap();
        bytes.push(b'\n');
        bytes
    }

    #[test]
    fn reads_import_receipt_from_v1() {
        let record = fixture();
        let audit = read_bytes(&line(&record)).unwrap();
        assert_eq!(audit.receipts.len(), 1);
        assert_eq!(
            audit.receipts["import-T-7-a1b2c3"],
            "receipt-import-T-7-a1b2c3"
        );
    }

    #[test]
    fn rejects_duplicate_receipt_keys() {
        let first = fixture();
        for receipt in ["receipt-import-T-7-a1b2c3", "different"] {
            let mut second = first.clone();
            second["seq"] = 2.into();
            second["prev_hash"] = first["hash"].clone();
            second["event"]["receipt"] = receipt.into();
            second["hash"] = record_digest(SCHEMA_V1, 2, &first["hash"], &second["event"], None)
                .unwrap()
                .into();
            let bytes = [line(&first), line(&second)].concat();
            assert!(read_bytes(&bytes)
                .unwrap_err()
                .0
                .contains("duplicate receipt key"));
        }
    }

    #[test]
    fn rejects_ambiguous_record_envelopes() {
        let mut extra = fixture();
        extra["approval"] = true.into();
        assert!(read_bytes(&line(&extra)).is_err());
        let mut missing = fixture();
        missing.as_object_mut().unwrap().remove("prev_hash");
        assert!(read_bytes(&line(&missing)).is_err());
        let mut wrong = fixture();
        wrong["prev_hash"] = false.into();
        wrong["hash"] = record_digest(SCHEMA_V1, 1, &wrong["prev_hash"], &wrong["event"], None)
            .unwrap()
            .into();
        assert!(read_bytes(&line(&wrong)).is_err());
    }

    #[test]
    fn reads_v1_and_leaves_a_torn_tail_unmodified() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/record-envelope.v1.json")).unwrap();
        let mut bytes = fixture["canonical_line"]
            .as_str()
            .unwrap()
            .as_bytes()
            .to_vec();
        bytes.push(b'\n');
        let original = bytes.clone();
        let complete = read_bytes(&bytes).unwrap();
        assert_eq!(complete.cursor, 1);
        assert_eq!(complete.torn_bytes, 0);

        bytes.extend_from_slice(b"{torn");
        let before = bytes.clone();
        let partial = read_bytes(&bytes).unwrap();
        assert_eq!(partial.cursor, 1);
        assert_eq!(partial.torn_bytes, 5);
        assert_eq!(bytes, before);
        assert!(original.ends_with(b"\n"));
    }

    #[test]
    fn rejects_a_complete_record_with_a_damaged_hash() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/record-envelope.v1.json")).unwrap();
        let mut bytes = fixture["canonical_line"]
            .as_str()
            .unwrap()
            .as_bytes()
            .to_vec();
        let marker = b"\"hash\":\"";
        let start = bytes
            .windows(marker.len())
            .position(|window| window == marker)
            .unwrap()
            + marker.len();
        bytes[start] = if bytes[start] == b'0' { b'1' } else { b'0' };
        bytes.push(b'\n');
        assert!(read_bytes(&bytes)
            .unwrap_err()
            .to_string()
            .contains("hash mismatch"));
    }
}
