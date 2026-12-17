use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::io::{self, Read};

const MAX_JOURNAL_BYTES: u64 = 64 * 1024 * 1024;
const MAX_RECORD_BYTES: usize = 32 * 1024;
const MAX_PAYLOAD_BYTES: usize = 16 * 1024;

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

fn valid_hash(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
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
    "usage: ozagia-portfolio <brief TASK_ID|impact QUERY|critical-path|queue> < graph.json> | journal < outcomes/journal.jsonl>"
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let command = args.next().ok_or(usage())?;
    let argument = args.next();
    if args.next().is_some() {
        return Err(usage().into());
    }
    match (command.as_str(), argument.as_deref()) {
        ("journal", None) => {}
        ("brief" | "impact", Some(value)) if !value.trim().is_empty() => {}
        ("critical-path", None) | ("queue", None) => {}
        _ => return Err(usage().into()),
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
        return Err("portfolio snapshot exceeds 16 MiB".into());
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
