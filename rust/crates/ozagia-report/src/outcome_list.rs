//! Compact read-only outcome list-row projection from a completed detail view.

use serde_json::{Map, Value};
use std::collections::BTreeSet;

fn map(value: Option<&Value>) -> Map<String, Value> {
    value
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default()
}

fn rows(value: Option<&Value>) -> Vec<Map<String, Value>> {
    value
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_object)
        .cloned()
        .collect()
}

fn py_truthy(value: Option<&Value>) -> bool {
    match value {
        None | Some(Value::Null) | Some(Value::Bool(false)) => false,
        Some(Value::Number(number)) => number.as_f64().unwrap_or(0.0) != 0.0,
        Some(Value::String(value)) => !value.is_empty(),
        Some(Value::Array(value)) => !value.is_empty(),
        Some(Value::Object(value)) => !value.is_empty(),
        Some(Value::Bool(true)) => true,
    }
}

fn selected(value: &Map<String, Value>, keys: &[&str]) -> Value {
    Value::Object(
        keys.iter()
            .map(|key| {
                (
                    (*key).to_owned(),
                    value.get(*key).cloned().unwrap_or(Value::Null),
                )
            })
            .collect(),
    )
}

fn compact_work(value: Option<&Value>) -> Value {
    let work = map(value);
    if work.is_empty() {
        return Value::Null;
    }
    let mut output = selected(
        &work,
        &[
            "work_id",
            "title",
            "state",
            "revision",
            "revision_current",
            "stale_reason",
            "dependencies_ready",
        ],
    );
    output["depends_on"] = if py_truthy(work.get("depends_on")) {
        work["depends_on"].clone()
    } else {
        Value::Array(Vec::new())
    };
    output["blocked_by"] = if py_truthy(work.get("blocked_by")) {
        work["blocked_by"].clone()
    } else {
        Value::Array(Vec::new())
    };
    output
}

fn compact_attempt(value: Option<&Value>) -> Value {
    let attempt = map(value);
    if attempt.is_empty() {
        Value::Null
    } else {
        selected(
            &attempt,
            &[
                "attempt_id",
                "work_id",
                "state",
                "outcome",
                "revision_current",
                "worker_ref",
                "assignment_ref",
                "baseline_ref",
                "lease_ref",
                "lease_generation",
                "project_link_id",
                "last_seq",
            ],
        )
    }
}

fn compact_evidence(detail: &Map<String, Value>) -> Vec<Value> {
    let evidence = map(detail.get("evidence"));
    let mut seen = BTreeSet::new();
    let mut output = Vec::new();
    for category in ["verified", "pending"] {
        for item in rows(evidence.get(category)) {
            let record = item.get("record_id").and_then(Value::as_str);
            let reference = item
                .get("reference")
                .filter(|value| py_truthy(Some(value)))
                .or_else(|| item.get("record_id"))
                .and_then(Value::as_str);
            if !seen.insert((record.map(str::to_owned), reference.map(str::to_owned))) {
                continue;
            }
            output.push(serde_json::json!({
                "display_type": item.get("display_type").and_then(Value::as_str).unwrap_or("evidence"),
                "record_id": record,
                "reference": reference,
                "status": item.get("status").and_then(Value::as_str).unwrap_or(category),
                "freshness": item.get("freshness").and_then(Value::as_str).unwrap_or("unknown"),
                "verified": py_truthy(item.get("verified")),
            }));
        }
    }
    output
}

fn outcome_summary(detail: &Map<String, Value>) -> Value {
    let outcome = map(detail.get("outcome"));
    let latest = map(detail.get("latest_outcome"));
    let chosen = if outcome.is_empty() {
        &latest
    } else {
        &outcome
    };
    if chosen.is_empty() {
        Value::Null
    } else {
        serde_json::json!({
            "status": chosen.get("status"),
            "summary": chosen.get("summary"),
            "record_id": chosen.get("record_id"),
            "seq": chosen.get("seq"),
            "revision_hash": chosen.get("revision_hash"),
            "current_revision": !outcome.is_empty(),
        })
    }
}

/// Port of Python `core.outcomes.view._list_row`. `fallback_event` is used
/// only when the detail view does not include a valid last-event mapping.
pub fn compact_outcome_list_row(detail: &Value, fallback_event: Option<&Value>) -> Value {
    let detail = map(Some(detail));
    let intent = map(detail.get("intent"));
    let last_event = {
        let event = map(detail.get("last_event"));
        if event.is_empty() {
            map(fallback_event)
        } else {
            event
        }
    };
    let outcome = outcome_summary(&detail);
    let operation_proposals = rows(detail.get("operations"))
        .into_iter()
        .map(Value::Object)
        .collect::<Vec<_>>();
    let operations = operation_proposals
        .iter()
        .filter(|operation| py_truthy(operation.get("enabled")))
        .map(|operation| operation.get("id").cloned().unwrap_or(Value::Null))
        .collect::<Vec<_>>();
    let available = operation_proposals
        .iter()
        .filter(|operation| operation.get("enabled") == Some(&Value::Bool(true)))
        .cloned()
        .collect::<Vec<_>>();
    let last_seq = [
        intent.get("last_seq").and_then(Value::as_i64).unwrap_or(0),
        last_event.get("seq").and_then(Value::as_i64).unwrap_or(0),
        detail
            .get("last_updated_seq")
            .and_then(Value::as_i64)
            .unwrap_or(0),
    ]
    .into_iter()
    .max()
    .unwrap_or(0);
    let work = compact_work(detail.get("current_work"));
    let mut decisions = Vec::new();
    for row in rows(detail.get("decisions")) {
        decisions.push(selected(
            &row,
            &[
                "decision",
                "gate_id",
                "record_id",
                "seq",
                "revision_hash",
                "actor",
                "reason",
            ],
        ));
    }
    let gate_keys = [
        "gate_id",
        "record_id",
        "seq",
        "revision_hash",
        "revision_current",
        "target",
        "action_digest",
        "expected_base",
        "policy_version",
        "evidence_refs",
        "required",
        "expires_at",
        "status",
        "requires_decision",
        "decision",
        "summary",
    ];
    let gates = rows(detail.get("gates"))
        .iter()
        .map(|row| selected(row, &gate_keys))
        .collect::<Vec<_>>();
    let outcome_summary_text = outcome
        .get("summary")
        .filter(|value| py_truthy(Some(value)))
        .or_else(|| outcome.get("status"))
        .cloned()
        .unwrap_or(Value::Null);
    let last_event_value = if last_event.is_empty() {
        Value::Null
    } else {
        Value::Object(last_event)
    };
    serde_json::json!({
        "display_type":"intent",
        "intent_id":intent.get("intent_id"),
        "state":detail.get("status"),
        "revision":intent.get("revision"),
        "revision_hash":intent.get("revision_hash"),
        "requested_outcome":intent.get("requested_outcome"),
        "principal":intent.get("principal"),
        "created_at":intent.get("created_at"),
        "updated_at":intent.get("updated_at"),
        "current_work":work,
        "current_attempt":compact_attempt(detail.get("current_attempt")),
        "work":if work.is_null() { Value::Array(Vec::new()) } else { Value::Array(vec![work]) },
        "decisions":decisions,
        "gates":gates,
        "project_links":rows(detail.get("project_links")),
        "active_attempts":rows(detail.get("active_attempts")).iter().map(|row| compact_attempt(Some(&Value::Object(row.clone())))).collect::<Vec<_>>(),
        "work_summary":map(detail.get("work_summary")),
        "pending_decision":detail.get("pending_decision"),
        "blocker":detail.get("blocker"),
        "criteria_summary":map(detail.get("criteria_summary")),
        "evidence_refs":compact_evidence(&detail),
        "outcome":outcome,
        "outcome_summary":outcome_summary_text,
        "last_event":last_event_value,
        "last_seq":last_seq,
        "last_updated_seq":last_seq,
        "cursor":detail.get("cursor"),
        "events_truncated":map(detail.get("omitted")).get("events_truncated").is_some_and(py_truthy_value),
        "operations":operations,
        "operation_proposals":operation_proposals,
        "available_operations":available,
        "next_operation":operations.first(),
        "other":rows(detail.get("other")),
    })
}

fn py_truthy_value(value: &Value) -> bool {
    py_truthy(Some(value))
}
