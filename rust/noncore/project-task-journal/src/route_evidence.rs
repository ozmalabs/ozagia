//! Offline replay of scoped route decision evidence. This projection has no
//! graph, model, workspace, or effect access; callers supply the event stream.
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

pub const SCHEMA: &str = "ozagia.route-evidence.v1";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct NativeTestReceipt {
    pub call_id: String,
    pub suite: String,
    pub exit_code: i64,
    pub workspace_digest: String,
}

/// Bind execution evidence only to one unique structured sandbox receipt.
/// Prose, saved reports, timeouts, wrong suites and reused IDs never qualify.
pub fn bind_native_test_exit(
    records: &[Value],
    suite: &str,
    exit_code: i64,
    workspace_digest: &str,
) -> Option<NativeTestReceipt> {
    let mut id_counts: BTreeMap<&str, usize> = BTreeMap::new();
    for record in records {
        if let Some(id) = record
            .get("id")
            .and_then(Value::as_str)
            .filter(|id| !id.is_empty())
        {
            *id_counts.entry(id).or_default() += 1;
        }
    }
    let mut matches = Vec::new();
    for record in records {
        let Some(id) = record.get("id").and_then(Value::as_str) else {
            continue;
        };
        let Some(receipt) = record.get("test_run") else {
            continue;
        };
        if record.get("name").and_then(Value::as_str) != Some("run_tests")
            || record.get("input") != Some(&Value::Object(Default::default()))
            || receipt.get("runner").and_then(Value::as_str) != Some("sandbox_python")
            || receipt.get("suite").and_then(Value::as_str) != Some(suite)
            || receipt.get("timed_out").and_then(Value::as_bool) != Some(false)
            || receipt.get("exit_code").and_then(Value::as_i64) != Some(exit_code)
            || receipt.get("workspace_digest").and_then(Value::as_str) != Some(workspace_digest)
        {
            continue;
        }
        matches.push(id);
    }
    if matches.len() != 1 || id_counts.get(matches[0]).copied() != Some(1) {
        return None;
    }
    Some(NativeTestReceipt {
        call_id: matches[0].to_owned(),
        suite: suite.to_owned(),
        exit_code,
        workspace_digest: workspace_digest.to_owned(),
    })
}

#[derive(Clone, Debug, PartialEq)]
pub struct Projection {
    pub scope: String,
    pub event_count: usize,
    pub attempts: Vec<Attempt>,
    pub observations: Vec<String>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Attempt {
    /// Caller-supplied operation identity. Event IDs identify journal records
    /// and are deliberately not used as a substitute when this is absent.
    pub operation_id: Option<String>,
    /// Recipient acknowledgement and effect are separate observations. A
    /// lost acknowledgement never implies whether the recipient effect ran.
    pub acknowledgement: Option<String>,
    pub recipient_effect: Option<String>,
    /// Evidence references accompanying a non-unknown recipient-effect claim.
    pub recipient_effect_evidence: Vec<Value>,
    pub task_revision: Value,
    pub attempt: Value,
    pub phase: Value,
    pub route_id: Value,
    pub status: String,
    pub verdict_id: Option<String>,
    pub observation_credited: bool,
    /// Original structured events, retaining timestamps, evidence links and
    /// all caller-supplied provenance fields for downstream consumers.
    pub decision_event: Value,
    /// Caller-designated decisive warnings remain visible in the read model.
    pub decisive_warnings: Vec<Value>,
    pub start_event: Option<Value>,
    pub finish_event: Option<Value>,
    pub verdict_event: Option<Value>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ReplayError(pub String);

#[derive(Clone, Debug)]
struct Row {
    identity: (String, String, String, String),
    decision: Value,
    start: Option<Value>,
    finish: Option<Value>,
    verdict: Option<(String, Value)>,
}

fn fields(kind: &str) -> Option<&'static [&'static str]> {
    match kind {
        "decision" => Some(&[
            "route",
            "graph_snapshot",
            "policy",
            "estimator",
            "exclusions",
            "predictions",
            "probability",
        ]),
        "start" => Some(&["workspace"]),
        "finish" => Some(&[
            "status",
            "workspace",
            "failure",
            "intervention",
            "measurements",
            "evidence",
        ]),
        "verdict" => Some(&[
            "result",
            "workspace",
            "evidence",
            "rubric",
            "dimensions",
            "supersedes",
        ]),
        _ => None,
    }
}

fn text<'a>(v: &'a Value, key: &str) -> Result<&'a str, ReplayError> {
    v.get(key)
        .and_then(Value::as_str)
        .ok_or_else(|| ReplayError(format!("missing string {key}")))
}

/// Replay only the requested already-authorized scope, retaining append order.
pub fn replay(events: &[Value], scope: &str) -> Result<Projection, ReplayError> {
    let mut seen: BTreeMap<String, Value> = BTreeMap::new();
    let mut rows: BTreeMap<(String, String, String, String), Row> = BTreeMap::new();
    for event in events {
        if text(event, "scope")? != scope {
            continue;
        }
        let id = text(event, "id")?.to_owned();
        if let Some(old) = seen.get(&id) {
            if old == event {
                continue;
            }
            return Err(ReplayError(format!("conflicting event id {id}")));
        }
        let kind = text(event, "kind")?;
        if let Some(operation_id) = event.get("operation_id") {
            if kind != "decision"
                || !operation_id
                    .as_str()
                    .is_some_and(|value| !value.is_empty() && !value.chars().any(char::is_control))
            {
                return Err(ReplayError(format!("invalid operation identity: {id}")));
            }
        }
        if let Some(warnings) = event.get("decisive_warnings") {
            if kind != "decision" || !warnings.is_array() {
                return Err(ReplayError(format!("invalid decisive warnings: {id}")));
            }
        }
        for (field, allowed) in [
            ("acknowledgement", &["received", "lost", "unknown"][..]),
            ("recipient_effect", &["observed", "missing", "unknown"][..]),
        ] {
            if let Some(value) = event.get(field) {
                if kind != "finish" || !value.as_str().is_some_and(|value| allowed.contains(&value))
                {
                    return Err(ReplayError(format!("invalid {field}: {id}")));
                }
            }
        }
        if let Some(references) = event.get("recipient_effect_evidence") {
            if kind != "finish"
                || !references.as_array().is_some_and(|references| {
                    references.iter().all(|reference| {
                        reference
                            .as_str()
                            .is_some_and(|reference| !reference.is_empty())
                    })
                })
            {
                return Err(ReplayError(format!(
                    "invalid recipient-effect evidence references: {id}"
                )));
            }
        }
        let data = event
            .get("data")
            .and_then(Value::as_object)
            .ok_or_else(|| ReplayError("data must be object".into()))?;
        if matches!(
            event.get("recipient_effect").and_then(Value::as_str),
            Some("observed" | "missing")
        ) {
            let evidence = event
                .get("recipient_effect_evidence")
                .and_then(Value::as_array)
                .filter(|refs| {
                    !refs.is_empty()
                        && refs
                            .iter()
                            .all(|value| value.as_str().is_some_and(|value| !value.is_empty()))
                });
            if evidence.is_none() {
                return Err(ReplayError(format!(
                    "recipient-effect outcome lacks evidence references: {id}"
                )));
            }
        }
        let expected =
            fields(kind).ok_or_else(|| ReplayError(format!("unsupported kind {kind}")))?;
        let actual: BTreeSet<_> = data.keys().map(String::as_str).collect();
        if text(event, "schema")? != SCHEMA || actual != expected.iter().copied().collect() {
            return Err(ReplayError(format!("invalid schema or fields: {id}")));
        }
        let key = (
            event
                .get("task_revision")
                .unwrap_or(&Value::Null)
                .to_string(),
            event.get("attempt").unwrap_or(&Value::Null).to_string(),
            event.get("phase").unwrap_or(&Value::Null).to_string(),
            event.get("route_id").unwrap_or(&Value::Null).to_string(),
        );
        if ["task_revision", "attempt", "phase", "route_id"]
            .iter()
            .any(|k| !event.get(k).is_some_and(|v| !v.is_null()))
        {
            return Err(ReplayError(format!("missing attempt identity: {id}")));
        }
        if kind == "decision" {
            if rows.contains_key(&key) || data["route"].get("id") != event.get("route_id") {
                return Err(ReplayError(format!("invalid decision: {id}")));
            }
            rows.insert(
                key.clone(),
                Row {
                    identity: key.clone(),
                    decision: event.clone(),
                    start: None,
                    finish: None,
                    verdict: None,
                },
            );
        }
        let row = rows
            .get_mut(&key)
            .ok_or_else(|| ReplayError(format!("event without decision: {id}")))?;
        match kind {
            "decision" => {}
            "start" if row.start.is_none() && row.finish.is_none() && row.verdict.is_none() => {
                row.start = Some(event.clone())
            }
            "finish"
                if row.start.is_some()
                    && row.finish.is_none()
                    && row.verdict.is_none()
                    && [
                        "completed",
                        "interrupted",
                        "cancelled",
                        "provider_outage",
                        "runner_failure",
                    ]
                    .contains(&text(&Value::Object(data.clone()), "status")?) =>
            {
                row.finish = Some(event.clone())
            }
            "verdict" => {
                let result = text(&Value::Object(data.clone()), "result")?.to_owned();
                let finish = row
                    .finish
                    .as_ref()
                    .and_then(|v| v.get("data"))
                    .ok_or_else(|| ReplayError("verdict before finish".into()))?;
                let prior = row.verdict.as_ref().map(|(id, _)| id.as_str());
                let dimensions = data["dimensions"]
                    .as_object()
                    .ok_or_else(|| ReplayError("dimensions must be object".into()))?;
                if finish["status"] != "completed"
                    || finish["workspace"].as_str().unwrap_or("").is_empty()
                    || data["workspace"] != finish["workspace"]
                    || data["evidence"].as_array().map_or(true, Vec::is_empty)
                    || data["rubric"].as_str().map_or(true, str::is_empty)
                    || data["supersedes"].as_str() != prior
                    || !["accepted", "rejected", "reopened"].contains(&result.as_str())
                    || dimensions.values().any(|v| !v.is_boolean())
                    || (result == "reopened" && !dimensions.is_empty())
                {
                    return Err(ReplayError(format!("invalid verdict: {id}")));
                }
                row.verdict = Some((id.clone(), event.clone()));
            }
            _ => return Err(ReplayError(format!("invalid transition: {id}"))),
        }
        seen.insert(id, event.clone());
    }
    let mut attempts = Vec::new();
    let mut observations = Vec::new();
    for row in rows.values() {
        let (r, a, p, route) = &row.identity;
        let finish = row.finish.as_ref().and_then(|v| v.get("data"));
        let verdict = row.verdict.as_ref();
        let result = verdict
            .and_then(|(_, v)| v.get("data"))
            .and_then(|d| d.get("result"))
            .and_then(Value::as_str);
        let status = finish
            .and_then(|v| v.get("status"))
            .and_then(Value::as_str)
            .unwrap_or(if row.start.is_some() {
                "uncertain"
            } else {
                "decided"
            })
            .to_owned();
        let credited = verdict.is_some() && result != Some("reopened");
        if credited {
            observations.push(verdict.unwrap().0.clone());
        }
        attempts.push(Attempt {
            operation_id: row
                .decision
                .get("operation_id")
                .and_then(Value::as_str)
                .map(str::to_owned),
            acknowledgement: row
                .finish
                .as_ref()
                .and_then(|event| event.get("acknowledgement"))
                .and_then(Value::as_str)
                .map(str::to_owned),
            recipient_effect: row
                .finish
                .as_ref()
                .and_then(|event| event.get("recipient_effect"))
                .and_then(Value::as_str)
                .map(str::to_owned),
            recipient_effect_evidence: row
                .finish
                .as_ref()
                .and_then(|event| {
                    matches!(
                        event.get("recipient_effect").and_then(Value::as_str),
                        Some("observed" | "missing")
                    )
                    .then(|| event.get("recipient_effect_evidence"))
                    .flatten()
                })
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default(),
            task_revision: row.decision["task_revision"].clone(),
            attempt: row.decision["attempt"].clone(),
            phase: row.decision["phase"].clone(),
            route_id: row.decision["route_id"].clone(),
            status,
            verdict_id: verdict.map(|(id, _)| id.clone()),
            observation_credited: credited,
            decision_event: row.decision.clone(),
            decisive_warnings: row
                .decision
                .get("decisive_warnings")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default(),
            start_event: row.start.clone(),
            finish_event: row.finish.clone(),
            verdict_event: verdict.map(|(_, event)| event.clone()),
        });
        let _ = (r, a, p, route);
    }
    Ok(Projection {
        scope: scope.into(),
        event_count: seen.len(),
        attempts,
        observations,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn ev(id: &str, kind: &str, data: Value) -> Value {
        serde_json::json!({"schema":SCHEMA,"scope":"p1","id":id,"task_revision":"r1","attempt":"a1","phase":"implementation","route_id":"local","recorded_at":1,"kind":kind,"data":data})
    }
    fn decision() -> Value {
        let mut event = ev(
            "d",
            "decision",
            serde_json::json!({"route":{"id":"local"},"graph_snapshot":"g1","policy":"p","estimator":"e","exclusions":[{"code":"budget_floor","message":"required reserve unavailable"}],"predictions":[],"probability":0.5}),
        );
        event["operation_id"] = "op-9".into();
        event["decisive_warnings"] =
            serde_json::json!([{"code":"budget_floor","message":"required reserve unavailable"}]);
        event
    }
    fn start() -> Value {
        ev("s", "start", serde_json::json!({"workspace":"sha256:w1"}))
    }
    fn finish() -> Value {
        let mut event = ev(
            "f",
            "finish",
            serde_json::json!({"status":"completed","workspace":"sha256:w1","failure":null,"intervention":null,"measurements":{},"evidence":[]}),
        );
        event["acknowledgement"] = "lost".into();
        event["recipient_effect"] = "observed".into();
        event["recipient_effect_evidence"] = serde_json::json!(["sha256:recipient-observation"]);
        event
    }
    fn verdict(id: &str, result: &str, supersedes: Value, dimensions: Value) -> Value {
        ev(
            id,
            "verdict",
            serde_json::json!({"result":result,"workspace":"sha256:w1","evidence":["sha256:test-receipt"],"rubric":"independent-v1","dimensions":dimensions,"supersedes":supersedes}),
        )
    }

    fn native_record(id: &str) -> Value {
        serde_json::json!({"id":id,"name":"run_tests","input":{},"test_run":{"runner":"sandbox_python","suite":"developer_unittest","timed_out":false,"exit_code":0,"workspace_digest":"sha256:workspace"}})
    }

    #[test]
    fn native_receipt_binding_requires_unique_exact_structured_receipt() {
        let good = native_record("call-7");
        let bound =
            bind_native_test_exit(&[good.clone()], "developer_unittest", 0, "sha256:workspace")
                .unwrap();
        assert_eq!(bound.call_id, "call-7");
        assert_eq!(bound.workspace_digest, "sha256:workspace");
        assert!(bind_native_test_exit(
            &[good.clone(), good.clone()],
            "developer_unittest",
            0,
            "sha256:workspace"
        )
        .is_none());
        let mut timeout = good.clone();
        timeout["test_run"]["timed_out"] = true.into();
        assert!(
            bind_native_test_exit(&[timeout], "developer_unittest", 0, "sha256:workspace")
                .is_none()
        );
        assert!(
            bind_native_test_exit(&[good.clone()], "other-suite", 0, "sha256:workspace").is_none()
        );
        assert!(bind_native_test_exit(
            &[good.clone()],
            "developer_unittest",
            1,
            "sha256:workspace"
        )
        .is_none());
        assert!(
            bind_native_test_exit(&[good.clone()], "developer_unittest", 0, "sha256:stale")
                .is_none()
        );
        let mut prose = good;
        prose.as_object_mut().unwrap().remove("test_run");
        assert!(
            bind_native_test_exit(&[prose], "developer_unittest", 0, "sha256:workspace").is_none()
        );
    }
    #[test]
    fn uncertain_attempt_and_event_identity_are_preserved() {
        let p = replay(&[decision(), start()], "p1").unwrap();
        assert_eq!(p.attempts[0].status, "uncertain");
        assert_eq!(p.attempts[0].operation_id.as_deref(), Some("op-9"));
        assert_eq!(p.attempts[0].decisive_warnings[0]["code"], "budget_floor");
        assert_eq!(p.attempts[0].decision_event["data"]["graph_snapshot"], "g1");
        assert_eq!(
            p.attempts[0].start_event.as_ref().unwrap()["recorded_at"],
            1
        );
        let mut dup = start();
        dup["data"]["workspace"] = "other".into();
        assert!(replay(&[decision(), start(), dup], "p1").is_err());
    }

    #[test]
    fn lost_acknowledgement_and_recipient_effect_are_independent_on_replay() {
        let mut missing = finish();
        missing["recipient_effect"] = "missing".into();
        missing["recipient_effect_evidence"] =
            serde_json::json!(["sha256:recipient-absence-observation"]);
        let mut outcomes = Vec::new();
        for finish in [finish(), missing.clone()] {
            let projection = replay(&[decision(), start(), finish], "p1").unwrap();
            let attempt = &projection.attempts[0];
            assert_eq!(attempt.operation_id.as_deref(), Some("op-9"));
            assert_eq!(attempt.acknowledgement.as_deref(), Some("lost"));
            outcomes.push(attempt.recipient_effect.clone());
            assert_eq!(attempt.decisive_warnings[0]["code"], "budget_floor");
        }
        assert_eq!(
            outcomes,
            vec![Some("observed".into()), Some("missing".into())]
        );
        let projection = replay(&[decision(), start(), missing], "p1").unwrap();
        assert_eq!(
            projection.attempts[0].recipient_effect_evidence,
            vec![serde_json::json!("sha256:recipient-absence-observation")]
        );
    }

    #[test]
    fn malformed_optional_outcome_provenance_fails_closed() {
        let mut bad_operation = decision();
        bad_operation["operation_id"] = "".into();
        assert!(replay(&[bad_operation], "p1").is_err());

        let mut bad_warnings = decision();
        bad_warnings["decisive_warnings"] = serde_json::json!({"code":"blocked"});
        assert!(replay(&[bad_warnings], "p1").is_err());

        let mut bad_ack = finish();
        bad_ack["acknowledgement"] = "assumed".into();
        assert!(replay(&[decision(), start(), bad_ack], "p1").is_err());

        let mut misplaced_effect = decision();
        misplaced_effect["recipient_effect"] = "missing".into();
        assert!(replay(&[misplaced_effect], "p1").is_err());

        let mut effect_without_evidence = finish();
        effect_without_evidence
            .as_object_mut()
            .unwrap()
            .remove("recipient_effect_evidence");
        assert!(replay(&[decision(), start(), effect_without_evidence], "p1").is_err());
    }

    #[test]
    fn ge12_shared_fixture_preserves_independent_outcomes_and_warnings() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/route-outcome-ge12.v1.json")).unwrap();
        assert_eq!(fixture["schema"], "ozagia.route-evidence.ge12.v1");
        let projection = replay(fixture["events"].as_array().unwrap(), "project:example").unwrap();
        assert_eq!(projection.attempts.len(), 2);
        let observed = projection
            .attempts
            .iter()
            .find(|attempt| attempt.attempt.as_str() == Some("attempt-observed"))
            .unwrap();
        let missing = projection
            .attempts
            .iter()
            .find(|attempt| attempt.attempt.as_str() == Some("attempt-missing"))
            .unwrap();
        assert_eq!(observed.acknowledgement.as_deref(), Some("lost"));
        assert_eq!(observed.recipient_effect.as_deref(), Some("observed"));
        assert_eq!(observed.operation_id.as_deref(), Some("operation-observed"));
        assert_eq!(observed.decisive_warnings[0]["code"], "check_effect");
        assert_eq!(missing.acknowledgement.as_deref(), Some("lost"));
        assert_eq!(missing.recipient_effect.as_deref(), Some("missing"));
        assert_eq!(missing.operation_id.as_deref(), Some("operation-missing"));
        assert_eq!(missing.decisive_warnings[0]["code"], "inquire");
    }
    #[test]
    fn reopen_withdraws_credit_and_later_verdict_supersedes() {
        let events = vec![
            decision(),
            start(),
            finish(),
            verdict(
                "v1",
                "accepted",
                Value::Null,
                serde_json::json!({"tests":true}),
            ),
            verdict("v2", "reopened", "v1".into(), serde_json::json!({})),
            verdict(
                "v3",
                "accepted",
                "v2".into(),
                serde_json::json!({"tests":true}),
            ),
        ];
        let p = replay(&events, "p1").unwrap();
        assert_eq!(p.attempts[0].verdict_id.as_deref(), Some("v3"));
        assert_eq!(p.observations, vec!["v3"]);
    }
    #[test]
    fn stale_or_unlinked_verdict_and_conflicting_id_fail_closed() {
        let mut wrong = verdict(
            "v1",
            "accepted",
            Value::Null,
            serde_json::json!({"tests":true}),
        );
        wrong["data"]["workspace"] = "stale".into();
        assert!(replay(&[decision(), start(), finish(), wrong], "p1").is_err());
        let mut changed = decision();
        changed["data"]["policy"] = "changed".into();
        assert!(replay(&[decision(), changed], "p1").is_err());
    }
    #[test]
    fn exact_duplicate_event_collapses_and_other_scope_is_filtered() {
        let mut other = decision();
        other["scope"] = "p2".into();
        let p = replay(&[other, decision(), decision()], "p1").unwrap();
        assert_eq!(p.event_count, 1);
    }
}
