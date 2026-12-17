//! Deterministic detail projection over a caller-supplied outcome inspection.

use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet};

const VIEW_SCHEMA: &str = "ozagia.outcomes.view.v1";
const EVENT_META: &[(&str, &str, &str)] = &[
    ("intent.submitted", "intent", "Intent submitted"),
    ("intent.revised", "intent", "Intent revised"),
    ("intent.transitioned", "intent", "Intent state changed"),
    ("work.added", "work", "Work added"),
    ("work.transitioned", "work", "Work state changed"),
    ("work.stale", "work", "Work became stale"),
    ("work.interrupted", "work", "Work interrupted"),
    ("attempt.queued", "attempt", "Attempt queued"),
    ("attempt.started", "attempt", "Attempt started"),
    ("attempt.finished", "attempt", "Attempt finished"),
    ("event.appended", "event", "Event appended"),
    ("gate.created", "gate", "Gate recorded"),
    ("decision.recorded", "decision", "Decision recorded"),
    ("evidence.recorded", "evidence", "Evidence recorded"),
    ("effect.recorded", "effect", "Effect recorded"),
    (
        "project.backend_effect_terminal",
        "effect",
        "Project backend effect completed",
    ),
    ("outcome.recorded", "outcome", "Outcome recorded"),
];
const RESERVED_META: &[(&str, &str, &str)] = &[
    ("ozagia.outcomes.gate.v1", "gate", "Gate"),
    ("ozagia.outcomes.decision.v1", "decision", "Decision"),
    (
        "ozagia.outcomes.evidence_reference.v1",
        "evidence",
        "Evidence",
    ),
    ("ozagia.outcomes.effect_receipt.v1", "effect", "Effect"),
    ("ozagia.outcomes.outcome.v1", "outcome", "Outcome"),
];
const TERMINAL_INTENT_STATES: &[&str] = &["satisfied", "partial", "failed", "cancelled"];
const ACTIVE_WORK_STATES: &[&str] = &["queued", "running", "waiting"];

fn event_payload_schema(event: &str) -> Option<&'static str> {
    Some(match event {
        "intent.submitted" | "intent.revised" => "ozagia.outcomes.intent_revision.v1",
        "intent.transitioned" => "ozagia.outcomes.intent_transition.v1",
        "work.added" => "ozagia.outcomes.work.v1",
        "work.transitioned" | "work.stale" => "ozagia.outcomes.work_transition.v1",
        "work.interrupted" => "ozagia.outcomes.work_interruption.v1",
        "attempt.queued" | "attempt.started" | "attempt.finished" => "ozagia.outcomes.attempt.v1",
        "event.appended" => "ozagia.outcomes.event.v1",
        "gate.created" => "ozagia.outcomes.gate.v1",
        "decision.recorded" => "ozagia.outcomes.decision.v1",
        "evidence.recorded" => "ozagia.outcomes.evidence_reference.v1",
        "effect.recorded" => "ozagia.outcomes.effect_receipt.v1",
        "project.backend_effect_terminal" => "ozagia.outcomes.backend_effect_terminal.v1",
        "outcome.recorded" => "ozagia.outcomes.outcome.v1",
        _ => return None,
    })
}

fn object(value: Option<&Value>) -> Map<String, Value> {
    value
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default()
}

fn mappings(value: Option<&Value>) -> Vec<Map<String, Value>> {
    value
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_object)
        .cloned()
        .collect()
}

fn text(value: Option<&Value>, fallback: &str) -> String {
    match value {
        Some(Value::String(value)) => value.split_whitespace().collect::<Vec<_>>().join(" "),
        Some(Value::Null) | None => fallback.to_owned(),
        Some(Value::Bool(value)) => if *value { "True" } else { "False" }.to_owned(),
        Some(value) => value.to_string(),
    }
}

fn py_string_repr(value: &str) -> String {
    let quote = if value.contains('\'') && !value.contains('"') {
        '"'
    } else {
        '\''
    };
    let escaped = value
        .replace('\\', "\\\\")
        .replace(quote, &format!("\\{quote}"));
    format!("{quote}{escaped}{quote}")
}

fn seq(value: Option<&Value>) -> i64 {
    value.and_then(Value::as_i64).unwrap_or(0)
}

fn truthy(value: Option<&Value>) -> bool {
    match value {
        None | Some(Value::Null) | Some(Value::Bool(false)) => false,
        Some(Value::Bool(true)) => true,
        Some(Value::Number(value)) => value.as_f64().unwrap_or(1.0) != 0.0,
        Some(Value::String(value)) => !value.is_empty(),
        Some(Value::Array(value)) => !value.is_empty(),
        Some(Value::Object(value)) => !value.is_empty(),
    }
}

fn record_ref(record: &Map<String, Value>) -> Value {
    serde_json::json!({
        "seq": record.get("seq"), "record_id": record.get("record_id"),
        "event": record.get("event"), "timestamp": record.get("timestamp")
    })
}

fn generic_row(value: &Value, kind: &str, source: Option<&str>, reason: Option<&str>) -> Value {
    if let Some(data) = value.as_object() {
        let event = data.get("event");
        let schema = data.get("schema");
        let type_label = text(
            if kind == "record" {
                event.or(schema)
            } else {
                schema.or(event)
            },
            "unknown",
        );
        let record_id = data.get("record_id");
        let sequence = data.get("seq");
        let status = text(
            data.get("status")
                .filter(|value| truthy(Some(value)))
                .or(data.get("state").filter(|value| truthy(Some(value)))),
            "recorded",
        );
        let identifier = text(
            record_id
                .filter(|value| truthy(Some(value)))
                .or(sequence)
                .or(Some(&Value::String(String::new()))),
            "",
        );
        let suffix = if identifier.is_empty() {
            String::new()
        } else {
            format!(" {identifier}")
        };
        let summary = reason
            .map(|reason| format!("{reason}; preserved for display"))
            .unwrap_or_else(|| {
                format!(
                    "Unrecognised {kind} type {}{suffix}; preserved for display",
                    py_string_repr(&type_label)
                )
            });
        let mut row = serde_json::json!({
            "display_type":"other", "type":type_label,
            "label":format!("Unrecognised {kind}{suffix}"), "status":status,
            "summary":summary, "record_id":record_id, "seq":sequence,
            "source":source, "data":data,
        });
        if let Some(event) = event {
            row["event"] = event.clone();
        }
        row
    } else {
        serde_json::json!({
            "display_type":"other", "type":kind, "label":format!("Unrecognised {kind}"),
            "status":"unknown", "summary":format!("Unrecognised {kind} value preserved for display"),
            "source":source, "data":value
        })
    }
}

fn event_status(event: &str, payload: &Map<String, Value>) -> String {
    let get = |key| payload.get(key);
    match event {
        "work.added" | "work.transitioned" | "work.stale" | "work.interrupted" => text(
            get("to_state")
                .filter(|value| truthy(Some(value)))
                .or(get("state")),
            "queued",
        ),
        "attempt.queued" | "attempt.started" => text(get("state"), "queued"),
        "attempt.finished" => text(get("outcome"), "terminal"),
        "intent.transitioned" => text(get("to_state"), "recorded"),
        "gate.created" => "pending".into(),
        "decision.recorded" => text(get("decision"), "recorded"),
        "evidence.recorded" => text(get("freshness"), "unknown"),
        "effect.recorded" | "project.backend_effect_terminal" => text(get("state"), "recorded"),
        "outcome.recorded" => text(get("status"), "recorded"),
        "intent.submitted" => "accepted".into(),
        "intent.revised" => "revision".into(),
        _ => "recorded".into(),
    }
}

fn event_summary(event: &str, payload: &Map<String, Value>) -> String {
    let get = |key| payload.get(key);
    match event {
        "intent.submitted" => text(get("requested_outcome"), "Intent accepted"),
        "intent.revised" => format!(
            "revision {}: {}",
            text(get("revision"), ""),
            text(get("requested_outcome"), "")
        ),
        "intent.transitioned" => format!(
            "{} -> {}",
            text(get("from_state"), ""),
            text(get("to_state"), "")
        ),
        "work.added" => text(get("title"), "work queued"),
        "work.transitioned" | "work.stale" => format!(
            "{}: {} -> {}",
            text(get("work_id"), ""),
            text(get("from_state"), ""),
            text(get("to_state"), "")
        ),
        "work.interrupted" => format!(
            "{}: {} -> {}: {}",
            text(get("work_id"), ""),
            text(get("cause"), ""),
            text(get("to_state"), ""),
            text(get("reason"), "")
        ),
        "attempt.queued" => format!("attempt {} queued", text(get("attempt_id"), "")),
        "attempt.started" => format!("attempt {} running", text(get("attempt_id"), "")),
        "attempt.finished" => format!(
            "attempt {} finished: {}",
            text(get("attempt_id"), ""),
            text(get("outcome"), "")
        ),
        "event.appended" => text(get("kind"), "event appended"),
        "gate.created" => {
            let target = text(get("target"), "");
            format!(
                "gate {}{}",
                text(get("gate_id"), ""),
                if target.is_empty() {
                    String::new()
                } else {
                    format!(" for {target}")
                }
            )
        }
        "decision.recorded" => format!(
            "gate {}: {}",
            text(get("gate_id"), ""),
            text(get("decision"), "")
        ),
        "evidence.recorded" => text(get("source"), "evidence recorded"),
        "effect.recorded" | "project.backend_effect_terminal" => format!(
            "{}: {}",
            text(get("effect_key"), ""),
            text(get("state"), "")
        ),
        "outcome.recorded" => {
            let summary = text(get("summary"), "");
            format!(
                "outcome {}{}",
                text(get("status"), ""),
                if summary.is_empty() {
                    String::new()
                } else {
                    format!(": {summary}")
                }
            )
        }
        _ => text(Some(&Value::String(event.into())), "recorded"),
    }
}

fn render_record(record: &Map<String, Value>) -> Value {
    let event = record.get("event").and_then(Value::as_str);
    let payload = object(record.get("payload"));
    let meta = event.and_then(|event| EVENT_META.iter().find(|entry| entry.0 == event));
    let expected_schema = event.and_then(event_payload_schema);
    let actual_schema = payload.get("schema").and_then(Value::as_str);
    if let Some((_, display, label)) = meta.filter(|_| {
        !(actual_schema.is_some() && expected_schema.is_some() && actual_schema != expected_schema)
    }) {
        let row = serde_json::json!({
            "display_type":display,"type":event,"label":label,
            "status":event_status(event.unwrap(),&payload),"summary":event_summary(event.unwrap(),&payload),
            "record_id":record.get("record_id"),"seq":record.get("seq"),"timestamp":record.get("timestamp"),
            "actor":record.get("actor"),"intent_id":record.get("intent_id"),
            "correlation_id":record.get("correlation_id"),"causation_id":record.get("causation_id"),"record":record
        });
        return row;
    }
    let reason = match (event, actual_schema, meta.is_some()) {
        (Some(event), Some(schema), true) => format!(
            "Record {} uses unfamiliar payload schema {}",
            py_string_repr(event),
            py_string_repr(schema)
        ),
        (Some(event), _, _) => format!("Unrecognised event type {}", py_string_repr(event)),
        _ => "Record has no recognised event type".into(),
    };
    let mut row = generic_row(
        &Value::Object(record.clone()),
        "record",
        None,
        Some(&reason),
    );
    row["event"] = record.get("event").cloned().unwrap_or(Value::Null);
    row["record"] = Value::Object(record.clone());
    row
}

fn reserved_status(display: &str, item: &Map<String, Value>) -> String {
    match display {
        "gate" => "pending".into(),
        "decision" => text(item.get("decision"), "recorded"),
        "evidence" => text(item.get("freshness"), "unknown"),
        "effect" => text(item.get("state"), "recorded"),
        "outcome" => text(item.get("status"), "recorded"),
        _ => "recorded".into(),
    }
}

fn reserved_summary(display: &str, item: &Map<String, Value>) -> String {
    match display {
        "gate" => {
            let target = text(item.get("target"), "");
            format!(
                "requires a decision{}",
                if target.is_empty() {
                    String::new()
                } else {
                    format!(" for {target}")
                }
            )
        }
        "decision" => format!(
            "gate {}: {}",
            text(item.get("gate_id"), ""),
            text(item.get("decision"), "")
        ),
        "evidence" => text(item.get("source"), "evidence recorded"),
        "effect" => format!(
            "{}: {}",
            text(item.get("effect_key"), ""),
            text(item.get("state"), "")
        ),
        "outcome" => {
            let summary = text(item.get("summary"), "");
            format!(
                "{}{}",
                text(item.get("status"), ""),
                if summary.is_empty() {
                    String::new()
                } else {
                    format!(": {summary}")
                }
            )
        }
        _ => display.to_owned(),
    }
}

fn render_reserved(item: &Map<String, Value>, hint: Option<&str>) -> Value {
    let schema = item.get("schema").and_then(Value::as_str);
    let meta = schema
        .and_then(|schema| RESERVED_META.iter().find(|entry| entry.0 == schema))
        .or_else(|| {
            if schema.is_none() {
                hint.and_then(|hint| RESERVED_META.iter().find(|entry| entry.1 == hint))
            } else {
                None
            }
        });
    if let Some((schema, display, label)) =
        meta.filter(|entry| hint.map_or(true, |hint| entry.1 == hint))
    {
        let identifier = text(
            item.get("gate_id")
                .filter(|v| truthy(Some(v)))
                .or(item.get("record_id"))
                .or(item.get("seq")),
            "",
        );
        let suffix = if identifier.is_empty() {
            String::new()
        } else {
            format!(" {identifier}")
        };
        let mut row = Value::Object(item.clone());
        for (key, value) in [
            ("display_type", Value::String((*display).into())),
            ("type", Value::String((*schema).into())),
            ("label", Value::String(format!("{label}{suffix}"))),
            ("status", Value::String(reserved_status(display, item))),
            ("summary", Value::String(reserved_summary(display, item))),
            ("data", Value::Object(item.clone())),
        ] {
            row[key] = value;
        }
        return row;
    }
    let reason = schema.map(|schema| {
        format!(
            "Unrecognised {} schema {}",
            hint.unwrap_or("record"),
            py_string_repr(schema)
        )
    });
    generic_row(
        &Value::Object(item.clone()),
        hint.unwrap_or("record"),
        None,
        reason.as_deref(),
    )
}

fn split_reserved(items: &[Map<String, Value>], hint: &str) -> (Vec<Value>, Vec<Value>) {
    let mut typed = Vec::new();
    let mut other = Vec::new();
    for item in items {
        let row = render_reserved(item, Some(hint));
        if row["display_type"] == "other" {
            other.push(row)
        } else {
            typed.push(row)
        }
    }
    (typed, other)
}

fn render_operation(operation: &Value) -> Value {
    let supplied = if let Some(id) = operation.as_str() {
        serde_json::json!({"id":id})
    } else if operation.is_object() {
        Value::Object(object(Some(operation)))
    } else {
        serde_json::json!({"operation":operation})
    };
    let id = text(
        supplied
            .get("id")
            .filter(|v| truthy(Some(v)))
            .or(supplied.get("operation")),
        "unknown",
    );
    let catalogue: &[(&str, &str, bool)] = &[
        ("intent.revise", "Revise intent", false),
        ("intent.cancel", "Cancel intent", false),
        ("intent.satisfy", "Mark intent satisfied", true),
        ("work.add", "Add work", false),
        ("work.transition", "Change work state", false),
        ("attempt.queue", "Queue attempt", false),
        ("attempt.start", "Start attempt", false),
        ("attempt.finish", "Finish attempt", false),
        ("evidence.record", "Record evidence", false),
        ("gate.record", "Record gate", false),
        ("decision.record", "Record decision", false),
        ("outcome.record", "Record outcome", false),
    ];
    if let Some((_, label, requires)) = catalogue.iter().find(|entry| entry.0 == id) {
        return serde_json::json!({"display_type":"operation","id":id,"label":text(supplied.get("label"),label),
            "enabled":truthy(supplied.get("enabled").or(Some(&Value::Bool(true)))),
            "requires_gate":truthy(supplied.get("requires_gate").or(Some(&Value::Bool(*requires)))),
            "reason":if text(supplied.get("reason"),"").is_empty(){Value::Null}else{Value::String(text(supplied.get("reason"),""))}});
    }
    serde_json::json!({"display_type":"other","id":id,"label":text(supplied.get("label"),&format!("Unrecognised operation {id}")),
        "enabled":false,"requires_gate":truthy(supplied.get("requires_gate")),
        "reason":text(supplied.get("reason"),&format!("Unknown operation {}; it is not inferred",py_string_repr(&id))),"data":supplied})
}

fn work_blockers(
    item: &Map<String, Value>,
    by_id: &BTreeMap<String, Map<String, Value>>,
) -> Vec<Value> {
    item.get("depends_on")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter(|dependency| {
            let id = dependency.as_str().unwrap_or_default();
            by_id.get(id).map_or(true, |work| {
                work.get("state").and_then(Value::as_str) != Some("completed")
            })
        })
        .cloned()
        .collect()
}

fn work_row(
    item: &Map<String, Value>,
    current_hash: &str,
    by_id: &BTreeMap<String, Map<String, Value>>,
) -> Value {
    let blockers = work_blockers(item, by_id);
    let mut row = Value::Object(item.clone());
    row["display_type"] = "work".into();
    row["type"] = "work".into();
    row["label"] = text(
        item.get("title")
            .filter(|v| truthy(Some(v)))
            .or(item.get("work_id")),
        "work",
    )
    .into();
    row["status"] = text(item.get("state"), "unknown").into();
    row["revision_current"] =
        Value::Bool(item.get("revision_hash").and_then(Value::as_str) == Some(current_hash));
    row["dependencies_ready"] = Value::Bool(blockers.is_empty());
    row["blocked_by"] = Value::Array(blockers);
    row
}

fn attempt_row(item: &Map<String, Value>, current_hash: &str) -> Value {
    let mut row = Value::Object(item.clone());
    row["display_type"] = "attempt".into();
    row["type"] = "attempt".into();
    row["label"] = format!("Attempt {}", text(item.get("attempt_id"), "")).into();
    row["status"] = text(
        item.get("outcome")
            .filter(|v| truthy(Some(v)))
            .or(item.get("state")),
        "unknown",
    )
    .into();
    row["revision_current"] =
        Value::Bool(item.get("revision_hash").and_then(Value::as_str) == Some(current_hash));
    row
}

fn select_work(
    items: &[Map<String, Value>],
    current_hash: &str,
    by_id: &BTreeMap<String, Map<String, Value>>,
) -> Option<Map<String, Value>> {
    items
        .iter()
        .max_by_key(|item| {
            (
                item.get("revision_hash").and_then(Value::as_str) == Some(current_hash),
                item.get("state").and_then(Value::as_str) == Some("running"),
                item.get("state").and_then(Value::as_str) == Some("queued")
                    && work_blockers(item, by_id).is_empty(),
                item.get("state")
                    .and_then(Value::as_str)
                    .is_some_and(|state| ACTIVE_WORK_STATES.contains(&state)),
                seq(item.get("created_at")),
                seq(item.get("last_seq")),
                text(item.get("work_id"), ""),
            )
        })
        .cloned()
}

fn select_attempt(items: &[Map<String, Value>], work_id: &str) -> Option<Map<String, Value>> {
    items
        .iter()
        .filter(|item| item.get("work_id").and_then(Value::as_str) == Some(work_id))
        .max_by_key(|item| {
            (
                item.get("state").and_then(Value::as_str) == Some("running"),
                item.get("state").and_then(Value::as_str) == Some("queued"),
                seq(item.get("created_at")),
                seq(item.get("last_seq")),
                text(item.get("attempt_id"), ""),
            )
        })
        .cloned()
}

fn criteria_rows(
    revision: &Map<String, Value>,
    outcome: Option<&Map<String, Value>>,
) -> (Vec<Value>, Value) {
    let values = revision
        .get("criteria")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let satisfied = outcome
        .and_then(|item| item.get("criteria_satisfied"))
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let mut rows = Vec::new();
    let mut current = BTreeSet::new();
    for criterion in &values {
        let label = if let Some(value) = criterion.as_str() {
            value.to_owned()
        } else {
            text(Some(criterion), "")
        };
        current.insert(label.clone());
        rows.push(serde_json::json!({"criterion":label,"status":if satisfied.contains(&Value::String(label.clone())){"satisfied"}else{"pending"},"in_current_revision":true}));
    }
    let mut old = satisfied
        .iter()
        .filter_map(Value::as_str)
        .filter(|value| !current.contains(*value))
        .collect::<Vec<_>>();
    old.sort();
    for criterion in old {
        rows.push(serde_json::json!({"criterion":criterion,"status":"satisfied","in_current_revision":false}));
    }
    let done = rows
        .iter()
        .filter(|row| row["status"] == "satisfied")
        .count();
    let pending = rows.len() - done;
    let total = rows.len();
    (
        rows,
        serde_json::json!({"total":total,"satisfied":done,"pending":pending}),
    )
}

fn operation(id: &str) -> Value {
    render_operation(&Value::String(id.into()))
}

fn satisfaction_ready(
    state: &str,
    outcome: Option<&Map<String, Value>>,
    decisions: &[Map<String, Value>],
    current_hash: &str,
) -> bool {
    let Some(outcome) = outcome else { return false };
    if outcome.get("status").and_then(Value::as_str) != Some("satisfied")
        || outcome.get("revision_hash").and_then(Value::as_str) != Some(current_hash)
        || !truthy(outcome.get("evidence_refs"))
    {
        return false;
    }
    let Some(reference) = outcome
        .get("decision_ref")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
    else {
        return false;
    };
    let Some(decision) = decisions
        .iter()
        .find(|item| item.get("record_id").and_then(Value::as_str) == Some(reference))
    else {
        return false;
    };
    decision.get("decision").and_then(Value::as_str) == Some("approved")
        && decision.get("revision_hash").and_then(Value::as_str) == Some(current_hash)
        && matches!(state, "accepted" | "running" | "waiting_decision")
}

fn operations(
    state: &str,
    current_work: Option<&Value>,
    current_attempt: Option<&Value>,
    pending: Option<&Value>,
    outcome: Option<&Map<String, Value>>,
    decisions: &[Map<String, Value>],
    current_hash: &str,
) -> Vec<Value> {
    if TERMINAL_INTENT_STATES.contains(&state) {
        return Vec::new();
    }
    let mut rows = vec![
        operation("intent.revise"),
        operation("intent.cancel"),
        operation("work.add"),
    ];
    if let Some(work) = current_work {
        let claimable = matches!(state, "accepted" | "running")
            && work.get("revision_current") == Some(&Value::Bool(true))
            && work
                .get("dependencies_ready")
                .and_then(Value::as_bool)
                .unwrap_or(true)
            && matches!(
                work.get("state").and_then(Value::as_str),
                Some("queued" | "running")
            );
        if claimable {
            rows.push(operation("attempt.queue"));
            if current_attempt
                .and_then(|item| item.get("state"))
                .and_then(Value::as_str)
                != Some("running")
            {
                rows.push(operation("attempt.start"));
            }
        }
        if work.get("state").and_then(Value::as_str) == Some("waiting")
            && work.get("revision_current") == Some(&Value::Bool(true))
        {
            rows.push(operation("work.transition"));
        }
    }
    if current_attempt
        .and_then(|item| item.get("state"))
        .and_then(Value::as_str)
        == Some("running")
    {
        rows.push(operation("attempt.finish"));
    }
    rows.extend([
        operation("evidence.record"),
        operation("gate.record"),
        operation("outcome.record"),
    ]);
    if pending.is_some() {
        rows.push(operation("decision.record"));
    }
    if satisfaction_ready(state, outcome, decisions, current_hash) {
        rows.push(operation("intent.satisfy"));
    }
    rows
}

fn blocker(
    state: &str,
    work: Option<&Value>,
    attempt: Option<&Value>,
    pending: Option<&Value>,
    outcome: Option<&Map<String, Value>>,
    gates: &[Value],
) -> Value {
    if TERMINAL_INTENT_STATES.contains(&state) {
        return Value::Null;
    }
    if let Some(gate) = pending {
        return serde_json::json!({"kind":"decision","summary":format!("Decision required for gate {}",text(gate.get("gate_id"),"")),"gate_id":text(gate.get("gate_id"),""),"gate_ref":gate.get("record_id"),"next_operation":"decision.record"});
    }
    if state == "waiting_decision" {
        for gate in gates.iter().rev() {
            let decision = &gate["decision"];
            if gate["revision_current"] == true
                && decision.is_object()
                && decision["status"] == "approved"
            {
                let id = text(gate.get("gate_id"), "");
                return serde_json::json!({"kind":"finalize","summary":format!("Gate {id} is approved; record the verified outcome"),"gate_id":id,"gate_ref":gate.get("record_id"),"next_operation":"outcome.record"});
            }
        }
        return serde_json::json!({"kind":"decision","summary":"Intent is waiting for a decision; no current gate is pending","next_operation":null});
    }
    if attempt.is_some_and(|item| {
        item.get("state").and_then(Value::as_str) == Some("terminal")
            && item.get("outcome").and_then(Value::as_str) == Some("uncertain")
    }) {
        return serde_json::json!({"kind":"uncertain_attempt","summary":"The latest attempt finished uncertain; reconcile before retrying","attempt_id":attempt.unwrap().get("attempt_id"),"next_operation":"work.transition"});
    }
    if work.is_some_and(|item| item.get("dependencies_ready") == Some(&Value::Bool(false))) {
        return serde_json::json!({"kind":"work_dependencies","summary":"Work is waiting for prerequisite work items","work_id":work.unwrap().get("work_id"),"blocked_by":work.unwrap().get("blocked_by"),"next_operation":null});
    }
    if work.is_some_and(|item| item.get("state").and_then(Value::as_str) == Some("waiting")) {
        return serde_json::json!({"kind":"work_waiting","summary":"Work is waiting; resume or replace it","work_id":work.unwrap().get("work_id"),"next_operation":"work.transition"});
    }
    if work.is_some_and(|item| item.get("state").and_then(Value::as_str) == Some("failed")) {
        return serde_json::json!({"kind":"failed_work","summary":"The current work item failed","work_id":work.unwrap().get("work_id"),"next_operation":"work.add"});
    }
    if work.is_some_and(|item| {
        item.get("revision_current") == Some(&Value::Bool(false))
            && matches!(
                item.get("state").and_then(Value::as_str),
                Some("stale" | "cancelled")
            )
    }) {
        return serde_json::json!({"kind":"stale_work","summary":"The visible work is bound to a superseded revision","work_id":work.unwrap().get("work_id"),"next_operation":"work.add"});
    }
    if outcome.is_some_and(|item| item.get("status").and_then(Value::as_str) == Some("failed")) {
        return serde_json::json!({"kind":"failed_outcome","summary":"The recorded outcome is failed","next_operation":"intent.revise"});
    }
    Value::Null
}

/// Build `ozagia.outcomes.view.v1` intent detail from an inspection projection.
pub fn build_outcome_detail(page: &Value) -> Value {
    let intent = object(page.get("intent"));
    let revisions = mappings(page.get("revisions"));
    let revision = revisions.last().cloned().unwrap_or_default();
    let current_hash = text(
        intent
            .get("revision_hash")
            .filter(|v| truthy(Some(v)))
            .or(revision.get("revision_hash")),
        "",
    );
    let state = text(intent.get("state"), "unknown");
    let work = mappings(page.get("work"));
    let by_id = work
        .iter()
        .filter_map(|item| {
            item.get("work_id")
                .and_then(Value::as_str)
                .map(|id| (id.to_owned(), item.clone()))
        })
        .collect::<BTreeMap<_, _>>();
    let selected = select_work(&work, &current_hash, &by_id);
    let current_work = selected
        .as_ref()
        .map(|item| work_row(item, &current_hash, &by_id))
        .unwrap_or(Value::Null);
    let attempts = mappings(page.get("attempts"));
    let selected_attempt = selected
        .as_ref()
        .and_then(|item| item.get("work_id").and_then(Value::as_str))
        .and_then(|id| select_attempt(&attempts, id));
    let current_attempt = selected_attempt
        .as_ref()
        .map(|item| attempt_row(item, &current_hash))
        .unwrap_or(Value::Null);
    let mut active_attempts = attempts
        .iter()
        .filter(|item| {
            item.get("revision_hash").and_then(Value::as_str) == Some(current_hash.as_str())
                && matches!(
                    item.get("state").and_then(Value::as_str),
                    Some("queued" | "running")
                )
        })
        .map(|item| attempt_row(item, &current_hash))
        .collect::<Vec<_>>();
    active_attempts.sort_by_key(|item| {
        (
            text(item.get("work_id"), ""),
            text(item.get("assignment_ref"), ""),
            text(item.get("attempt_id"), ""),
        )
    });
    let mut by_state = Map::new();
    let mut queued_ready = 0;
    let mut queued_blocked = 0;
    for item in &work {
        if item.get("revision_hash").and_then(Value::as_str) != Some(current_hash.as_str()) {
            continue;
        }
        let status = text(item.get("state"), "unknown");
        let count = by_state.get(&status).and_then(Value::as_u64).unwrap_or(0);
        by_state.insert(status.clone(), Value::Number((count + 1).into()));
        if status == "queued" {
            if work_blockers(item, &by_id).is_empty() {
                queued_ready += 1
            } else {
                queued_blocked += 1
            }
        }
    }
    let gates_raw = mappings(page.get("gates"));
    let decisions_raw = mappings(page.get("decisions"));
    let mut latest = BTreeMap::<String, Map<String, Value>>::new();
    for decision in &decisions_raw {
        if let Some(id) = decision
            .get("gate_id")
            .and_then(Value::as_str)
            .filter(|id| !id.is_empty())
        {
            if latest.get(id).map_or(true, |prior| {
                seq(decision.get("seq")) >= seq(prior.get("seq"))
            }) {
                latest.insert(id.to_owned(), decision.clone());
            }
        }
    }
    let mut gates = Vec::new();
    let mut pending_decision = Value::Null;
    for gate in &gates_raw {
        let mut row = render_reserved(gate, Some("gate"));
        if row["display_type"] == "gate" {
            let id = text(gate.get("gate_id"), "");
            let decision = latest.get(&id);
            row["decision"] = decision
                .map(|value| render_reserved(value, Some("decision")))
                .unwrap_or(Value::Null);
            row["status"] = decision
                .map(|value| text(value.get("decision"), "recorded"))
                .unwrap_or_else(|| "pending".into())
                .into();
            let current =
                gate.get("revision_hash").and_then(Value::as_str) == Some(current_hash.as_str());
            row["revision_current"] = Value::Bool(current);
            let required = gate
                .get("required")
                .and_then(Value::as_bool)
                .unwrap_or(true);
            row["requires_decision"] = Value::Bool(required && decision.is_none());
            let target = text(gate.get("target"), "");
            row["label"] = format!(
                "Gate {id}{}",
                if target.is_empty() {
                    String::new()
                } else {
                    format!(" for {target}")
                }
            )
            .into();
            row["summary"] = if decision.is_none() {
                "requires a decision".into()
            } else {
                format!(
                    "decision: {}",
                    text(decision.and_then(|value| value.get("decision")), "")
                )
                .into()
            };
            if decision.is_none() && current && required {
                pending_decision = row.clone();
            }
        }
        gates.push(row);
    }
    let (decisions, decision_other) = split_reserved(&decisions_raw, "decision");
    let (effects, effect_other) = split_reserved(&mappings(page.get("effects")), "effect");
    let (outcomes, outcome_other) = split_reserved(&mappings(page.get("outcomes")), "outcome");
    let outcome_raw = object(page.get("outcome"));
    let latest_raw = object(page.get("latest_outcome"));
    let outcome = if outcome_raw.is_empty() {
        Value::Null
    } else {
        render_reserved(&outcome_raw, Some("outcome"))
    };
    let latest_outcome = if latest_raw.is_empty() {
        Value::Null
    } else {
        render_reserved(&latest_raw, Some("outcome"))
    };
    let (criteria, criteria_summary) = criteria_rows(
        &revision,
        if outcome_raw.is_empty() {
            None
        } else {
            Some(&outcome_raw)
        },
    );
    let events = mappings(page.get("events"));
    let records = events.iter().map(render_record).collect::<Vec<_>>();
    let last_event = events.last().map(record_ref).unwrap_or(Value::Null);
    let event_count = page
        .get("event_count")
        .and_then(Value::as_u64)
        .unwrap_or(events.len() as u64) as usize;
    let omitted = event_count.saturating_sub(events.len());
    let known = [
        "intent",
        "revisions",
        "work",
        "attempts",
        "events",
        "event_count",
        "events_truncated",
        "gates",
        "decisions",
        "evidence",
        "effects",
        "outcomes",
        "outcome",
        "latest_outcome",
        "project_links",
        "cursor",
        "journal",
        "operations",
    ];
    let mut other = records
        .iter()
        .filter(|row| row["display_type"] == "other")
        .cloned()
        .collect::<Vec<_>>();
    other.extend(decision_other);
    other.extend(effect_other);
    other.extend(outcome_other);
    let mut project_links=mappings(page.get("project_links")).iter().filter_map(|item|{let nested=object(item.get("payload"));let data=if nested.is_empty(){item.clone()}else{nested};if data.get("state").and_then(Value::as_str)!=Some("active"){return None}Some(serde_json::json!({"project_id":data.get("project_id"),"link_id":data.get("link_id"),"primary":truthy(data.get("primary")),"provenance":data.get("provenance"),"record_id":item.get("record_id"),"seq":item.get("seq")}))}).collect::<Vec<_>>();
    project_links.sort_by_key(|row| {
        (
            seq(row.get("seq")),
            text(row.get("project_id"), ""),
            text(row.get("link_id"), ""),
        )
    });
    let mut evidence = serde_json::json!({"verified":[],"pending":[]});
    let mut evidence_ids = BTreeSet::new();
    for item in mappings(page.get("evidence")) {
        let mut row = render_reserved(&item, Some("evidence"));
        if row["display_type"] == "other" {
            other.push(row);
            continue;
        }
        if let Some(id) = item.get("record_id").and_then(Value::as_str) {
            evidence_ids.insert(id.to_owned());
        }
        let current = item.get("revision_hash").and_then(Value::as_str)
            == Some(current_hash.as_str())
            && item.get("freshness").and_then(Value::as_str) == Some("current");
        row["verified"] = Value::Bool(current);
        if current {
            row["status"] = "verified".into();
            row["reason"] = Value::Null;
            evidence["verified"].as_array_mut().unwrap().push(row)
        } else {
            row["status"] = "pending".into();
            row["reason"] = if item.get("revision_hash").and_then(Value::as_str)
                != Some(current_hash.as_str())
            {
                "bound to a superseded intent revision".into()
            } else {
                format!(
                    "freshness is {}",
                    py_string_repr(&text(item.get("freshness"), "unknown"))
                )
                .into()
            };
            evidence["pending"].as_array_mut().unwrap().push(row)
        }
    }
    let mut sources = Vec::<Map<String, Value>>::new();
    if !outcome_raw.is_empty() {
        sources.push(outcome_raw.clone());
    }
    if let Some(attempt) = &selected_attempt {
        sources.push(attempt.clone());
    }
    if !pending_decision.is_null() {
        sources.push(object(Some(&pending_decision)));
    }
    let mut missing_seen = BTreeSet::<String>::new();
    let mut missing_refs = Vec::<String>::new();
    for source in sources {
        if let Some(refs) = source.get("evidence_refs").and_then(Value::as_array) {
            for reference in refs
                .iter()
                .filter_map(Value::as_str)
                .filter(|reference| !reference.is_empty())
            {
                if !evidence_ids.contains(reference) {
                    if missing_seen.insert(reference.to_owned()) {
                        missing_refs.push(reference.to_owned());
                    }
                }
            }
        }
    }
    for reference in missing_refs {
        evidence["pending"].as_array_mut().unwrap().push(serde_json::json!({"display_type":"evidence","type":"evidence_reference","record_id":null,"reference":reference,"source":reference,"status":"pending","freshness":"unknown","verified":false,"reason":"referenced by current work but no evidence record is stored"}));
    }
    other.extend(
        gates
            .iter()
            .filter(|row| row["display_type"] == "other")
            .cloned(),
    );
    for (key, value) in page.as_object().into_iter().flatten() {
        if known.contains(&key.as_str()) {
            continue;
        }
        if value.is_object() {
            other.push(generic_row(value, "record", Some(key), None));
        } else if let Some(items) = value.as_array() {
            for item in items {
                if item.is_object() {
                    other.push(generic_row(item, "record", Some(key), None));
                } else {
                    let kind = format!("record from {key}");
                    other.push(generic_row(item, &kind, Some(key), None));
                }
            }
        }
    }
    let current_work_option = if current_work.is_null() {
        None
    } else {
        Some(&current_work)
    };
    let current_attempt_option = if current_attempt.is_null() {
        None
    } else {
        Some(&current_attempt)
    };
    let pending_option = if pending_decision.is_null() {
        None
    } else {
        Some(&pending_decision)
    };
    let outcome_option = if outcome_raw.is_empty() {
        None
    } else {
        Some(&outcome_raw)
    };
    let mut operations = operations(
        &state,
        current_work_option,
        current_attempt_option,
        pending_option,
        outcome_option,
        &decisions_raw,
        &current_hash,
    );
    let mut seen_operations = operations
        .iter()
        .filter_map(|item| item.get("id").and_then(Value::as_str).map(str::to_owned))
        .collect::<BTreeSet<_>>();
    let extras = page
        .get("operations")
        .and_then(Value::as_array)
        .cloned()
        .or_else(|| {
            page.get("operations")
                .filter(|value| value.is_object())
                .map(|value| vec![value.clone()])
        })
        .unwrap_or_default();
    for extra in extras {
        let row = render_operation(&extra);
        let id = text(row.get("id"), "unknown");
        if seen_operations.insert(id) {
            operations.push(row);
        }
    }
    let blocker = blocker(
        &state,
        current_work_option,
        current_attempt_option,
        pending_option,
        outcome_option,
        &gates,
    );
    let last_updated = seq(intent.get("last_seq")).max(seq(last_event.get("seq")));
    let mut refs_out = Vec::new();
    for row in evidence["verified"]
        .as_array()
        .into_iter()
        .flatten()
        .chain(evidence["pending"].as_array().into_iter().flatten())
    {
        refs_out.push(serde_json::json!({"record_id":row.get("record_id"),"reference":row.get("reference"),"seq":row.get("seq"),"source":row.get("source"),"status":row.get("status")}));
    }
    serde_json::json!({"schema":VIEW_SCHEMA,"kind":"intent","intent_id":intent.get("intent_id"),"status":state,"intent":intent,"revision":revision,
        "outcome":outcome,"latest_outcome":latest_outcome,"criteria":criteria,"criteria_summary":criteria_summary,"evidence":evidence,
        "current_work":current_work,"current_attempt":current_attempt,"active_attempts":active_attempts,
        "work_summary":{"by_state":by_state,"queued_ready":queued_ready,"queued_blocked":queued_blocked},
        "pending_decision":if pending_decision.is_null(){Value::Null}else{pending_decision},"blocker":blocker,"operations":operations,
        "gates":gates,"decisions":decisions,"effects":effects,"outcomes":outcomes,"project_links":project_links,"records":records,"other":other,
        "references":{"evidence":refs_out,"events":events.iter().map(record_ref).collect::<Vec<_>>()},"last_event":last_event,"last_updated_seq":last_updated,"cursor":page.get("cursor"),"journal":page.get("journal"),
        "omitted":{"events":omitted,"events_truncated":truthy(page.get("events_truncated")),"reason":if omitted>0{"bounded"}else{"none"}}})
}
