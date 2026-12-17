use ozagia_route_policy::preview_json;
use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

fn fixture() -> Value {
    let mut routes: Value = serde_json::from_str(include_str!("../example.json")).unwrap();
    let digest = "scoped-snapshot-01";
    routes["replay"]["scope"] = json!(digest);
    json!({
        "schema": "ozagia.portfolio-route-preview.v1",
        "portfolio": {
            "schema": "ozagia.portfolio.v1",
            "snapshot_digest": digest,
            "manifest_digest": "manifest-01",
            "source_vector": [],
            "members": [{"id": "sdk"}],
            "tasks": [{
                "id": "sdk:plan:T1", "project": "sdk", "plan": "plan", "local_id": "T1",
                "needs": [], "owner": "SDK", "status": "Open", "readiness": "unblocked_unknown",
                "source_revision_state": "current", "blockers": [], "ci": {"state": "unknown"}, "risk": "routine"
            }],
            "edges": [], "cycles": [], "ci_evidence": {}, "counts": {}
        },
        "task_id": "sdk:plan:T1", "phase": "design", "rubric": "identity-design-v1",
        "replay_scope": digest,
        "risk_tier": "routine",
        "policy": {"objective":"auto", "confidence":"P95"},
        "inquiry": {
            "evidence_snapshot_digest": digest,
            "consequence": "A shared interface may break downstream consumers",
            "deadline": "No fixed deadline",
            "affected_parties": ["sdk-consumer", "ozagia-maintainer"],
            "recipient": {
                "id":"sdk-consumer", "intended_outcome":"Preserve the pinned interface",
                "acceptance_evidence":["consumer contract tests"], "observed_outcome":null
            },
            "plausible_cases":[
                {"id":"case-a", "acceptable_actions":["reuse-pinned-contract", "model-review"]},
                {"id":"case-b", "acceptable_actions":["reuse-pinned-contract", "clarify-owner"]}
            ],
            "evidence_sufficient": false, "model_assistance_permitted": true,
            "alternatives": {
                "reuse":{"cash_units":0,"elapsed_ms":50,"user_interruptions":0,"displaced_work_units":0,"residual_loss_units":20},
                "clarify":{"cash_units":0,"elapsed_ms":3600000,"user_interruptions":1,"displaced_work_units":2,"residual_loss_units":5},
                "doing_nothing":{"cash_units":0,"elapsed_ms":0,"user_interruptions":0,"displaced_work_units":0,"residual_loss_units":null},
                "model":{"cash_units":null,"elapsed_ms":null,"user_interruptions":0,"displaced_work_units":null,"residual_loss_units":null}
            }
        },
        "approved_routes": routes["routes"].as_array().unwrap().iter().map(|route| json!({
            "approved": true, "route": route
        })).collect::<Vec<_>>(),
        "replay": routes["replay"]
    })
}

#[test]
fn preview_binds_scoped_snapshot_and_uses_risk_floor_without_dispatch() {
    let output = preview_json(fixture()).unwrap();
    assert_eq!(output["schema"], "ozagia.portfolio-route-report.v1");
    assert_eq!(output["snapshot_digest"], "scoped-snapshot-01");
    assert_eq!(output["risk_tier"], "routine");
    assert_eq!(output["effective_min_acceptance"], 0.80);
    assert_eq!(output["source_revision_state"], "current");
    assert_eq!(output["route_report"]["selected"], Value::Null);
    assert_eq!(
        output["route_report"]["assessments"][0]["reasons"][0],
        "ineligible"
    );
    assert_eq!(
        output["inquiry"]["model_assistance_candidate_allowed"],
        false
    );
}

fn add_reviewed_acceptance(input: &mut Value) {
    let routes = input["approved_routes"].as_array().unwrap().clone();
    let mut attempts = Vec::new();
    for candidate in routes {
        let route = &candidate["route"];
        for index in 0..100 {
            attempts.push(json!({
                "task_revision": format!("{}-task-{index}", route["id"].as_str().unwrap()),
                "attempt": "reviewed",
                "phase": input["phase"],
                "route_id": route["id"],
                "decision": {"data": {"route": {
                    "id": route["id"],
                    "catalog_id": route["catalog_id"],
                    "model_revision": route["model_revision"],
                    "execution": route["execution"]
                }}},
                "status": "completed",
                "verdict": {"id": format!("review-{}-{index}", route["id"].as_str().unwrap()),
                    "data": {"rubric": input["rubric"], "result": "accepted", "dimensions": {}}}
            }));
        }
    }
    input["replay"]["attempts"] = json!(attempts);
}

#[test]
fn inquiry_keeps_recipient_outcome_and_contribution_unverified() {
    let mut input = fixture();
    add_reviewed_acceptance(&mut input);
    let output = preview_json(input.clone()).unwrap();
    assert_eq!(output["inquiry"]["status"], "common_action");
    assert_eq!(
        output["inquiry"]["common_actions"],
        json!(["reuse-pinned-contract"])
    );
    assert_eq!(
        output["inquiry"]["model_assistance_candidate_allowed"],
        false
    );
    assert_eq!(output["route_report"]["selected"], Value::Null);
    assert!(output["route_report"]["assessments"]
        .as_array()
        .unwrap()
        .iter()
        .all(|assessment| assessment["reasons"]
            .as_array()
            .unwrap()
            .iter()
            .any(|reason| reason == "ineligible")));
    assert_eq!(output["inquiry"]["recipient"]["status"], "unverified");
    assert_eq!(
        output["inquiry"]["contribution"]["status"],
        "not_established_by_preview"
    );
    assert_eq!(
        output["inquiry"]["alternative_costs"]["model"]["cash_units"],
        Value::Null
    );
    assert_eq!(output["route_report"]["selected"], Value::Null);
    assert!(output["route_report"]["assessments"]
        .as_array()
        .unwrap()
        .iter()
        .all(|assessment| assessment["reasons"]
            .as_array()
            .unwrap()
            .iter()
            .any(|reason| reason == "ineligible")));

    input["inquiry"]["plausible_cases"][1]["acceptable_actions"] = json!(["clarify-owner"]);
    let output = preview_json(input.clone()).unwrap();
    assert_eq!(output["inquiry"]["status"], "distinction_required");
    assert_eq!(
        output["inquiry"]["model_assistance_candidate_allowed"],
        true
    );
    assert!(output["route_report"]["selected"].is_string());

    input["inquiry"]["evidence_sufficient"] = json!(true);
    let output = preview_json(input.clone()).unwrap();
    assert_eq!(output["inquiry"]["status"], "evidence_sufficient");
    assert_eq!(output["inquiry"]["common_actions"], json!([]));
    assert_eq!(
        output["inquiry"]["model_assistance_candidate_allowed"],
        false
    );
    assert_eq!(output["route_report"]["selected"], Value::Null);
    assert!(output["route_report"]["assessments"]
        .as_array()
        .unwrap()
        .iter()
        .all(|assessment| assessment["reasons"] == json!(["ineligible"])));

    input["inquiry"]["evidence_sufficient"] = json!(false);
    input["inquiry"]["model_assistance_permitted"] = json!(false);
    let output = preview_json(input).unwrap();
    assert_eq!(
        output["inquiry"]["model_assistance_candidate_allowed"],
        false
    );
    assert!(output["inquiry"]["reason"]
        .as_str()
        .unwrap()
        .contains("clarification"));
}

#[test]
fn inquiry_refuses_stale_snapshot_and_missing_recipient_acceptance_evidence() {
    let mut input = fixture();
    input["inquiry"]["evidence_snapshot_digest"] = json!("stale");
    assert!(preview_json(input)
        .unwrap_err()
        .contains("inquiry omits required"));

    let mut input = fixture();
    input["inquiry"]["recipient"]["acceptance_evidence"] = json!([]);
    assert!(preview_json(input)
        .unwrap_err()
        .contains("inquiry omits required"));

    for outcome in ["", " \t\n"] {
        let mut input = fixture();
        input["inquiry"]["recipient"]["observed_outcome"] = json!(outcome);
        assert!(preview_json(input)
            .unwrap_err()
            .contains("inquiry omits required"));
    }
}

#[test]
fn inquiry_requires_doing_nothing_as_an_explicit_alternative() {
    let mut input = fixture();
    input["inquiry"]["alternatives"]
        .as_object_mut()
        .unwrap()
        .remove("doing_nothing");
    assert!(preview_json(input)
        .unwrap_err()
        .contains("doing_nothing alternative"));
}

#[test]
fn inquiry_requires_and_projects_an_explicit_deadline_statement() {
    let mut input = fixture();
    input["inquiry"].as_object_mut().unwrap().remove("deadline");
    assert!(preview_json(input).is_err());

    for deadline in ["", " \t\n"] {
        let mut input = fixture();
        input["inquiry"]["deadline"] = json!(deadline);
        assert!(preview_json(input)
            .unwrap_err()
            .contains("required deadline"));
    }

    let output = preview_json(fixture()).unwrap();
    assert_eq!(output["inquiry"]["deadline"], "No fixed deadline");
}

#[test]
fn inquiry_recipient_must_be_an_affected_party() {
    let mut input = fixture();
    input["inquiry"]["recipient"]["id"] = json!("unlisted-recipient");
    assert!(preview_json(input)
        .unwrap_err()
        .contains("inquiry omits required"));
}

#[test]
fn inquiry_rejects_duplicate_or_whitespace_aliased_party_and_case_ids() {
    let mut input = fixture();
    input["inquiry"]["affected_parties"] = json!(["sdk-consumer", "sdk-consumer"]);
    assert!(preview_json(input).is_err());

    let mut input = fixture();
    input["inquiry"]["affected_parties"] = json!(["sdk-consumer", " sdk-consumer "]);
    assert!(preview_json(input).is_err());

    let mut input = fixture();
    input["inquiry"]["plausible_cases"][1]["id"] = json!("case-a");
    assert!(preview_json(input).is_err());

    let mut input = fixture();
    input["inquiry"]["plausible_cases"][1]["id"] = json!(" case-a ");
    assert!(preview_json(input).is_err());
}

#[test]
fn inquiry_rejects_whitespace_aliased_or_duplicate_acceptable_actions() {
    let mut input = fixture();
    input["inquiry"]["plausible_cases"][1]["acceptable_actions"] =
        json!([" reuse-pinned-contract", "clarify-owner"]);
    assert!(preview_json(input)
        .unwrap_err()
        .contains("inquiry omits required"));

    let mut input = fixture();
    input["inquiry"]["plausible_cases"][0]["acceptable_actions"] = json!([
        "reuse-pinned-contract",
        "reuse-pinned-contract",
        "model-review"
    ]);
    assert!(preview_json(input)
        .unwrap_err()
        .contains("inquiry omits required"));
}

#[test]
fn preview_json_preserves_candidate_readiness_refusal() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]["readiness"] = json!("verified_done");
    assert_eq!(
        preview_json(input).unwrap_err(),
        "task readiness is not queue-candidate eligible"
    );
}

#[test]
fn preview_refuses_readiness_outside_queue_candidate_states() {
    for readiness in ["verified_done", "invented"] {
        let mut input = fixture();
        input["portfolio"]["tasks"][0]["readiness"] = json!(readiness);
        assert_eq!(
            preview_json(input).unwrap_err(),
            "task readiness is not queue-candidate eligible",
            "unsupported readiness {readiness:?} must refuse preview"
        );
    }
}

#[test]
fn portfolio_preview_cli_returns_report_or_refuses_ineligible_task() {
    let run = |input: Value| {
        let mut child = Command::new(env!("CARGO_BIN_EXE_ozagia-route-policy"))
            .arg("--portfolio-preview")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        child
            .stdin
            .take()
            .unwrap()
            .write_all(input.to_string().as_bytes())
            .unwrap();
        child.wait_with_output().unwrap()
    };

    let example: Value = serde_json::from_slice(
        &std::fs::read(
            Path::new(env!("CARGO_MANIFEST_DIR")).join("portfolio-preview.example.json"),
        )
        .unwrap(),
    )
    .unwrap();
    let valid = run(example);
    assert!(
        valid.status.success(),
        "{}",
        String::from_utf8_lossy(&valid.stderr)
    );
    let report: Value = serde_json::from_slice(&valid.stdout).unwrap();
    assert_eq!(report["schema"], "ozagia.portfolio-route-report.v1");
    assert_eq!(report["task_id"], "sdk:plan:T1");
    assert_eq!(report["route_report"]["selected"], Value::Null);

    let mut blocked = fixture();
    blocked["portfolio"]["tasks"][0]["id"] = json!("sdk:plan:T2");
    blocked["portfolio"]["tasks"][0]["local_id"] = json!("T2");
    blocked["portfolio"]["tasks"][0]["needs"] = json!(["T1"]);
    let mut prerequisite = blocked["portfolio"]["tasks"][0].clone();
    prerequisite["id"] = json!("sdk:plan:T1");
    prerequisite["local_id"] = json!("T1");
    prerequisite["needs"] = json!([]);
    prerequisite["status"] = json!("Open");
    prerequisite["readiness"] = json!("unblocked_unknown");
    blocked["portfolio"]["tasks"] = json!([prerequisite, blocked["portfolio"]["tasks"][0].clone()]);
    blocked["portfolio"]["edges"] = json!([{
        "from": "sdk:plan:T2", "to": "sdk:plan:T1", "kind": "depends_on", "state": "resolved"
    }]);
    blocked["task_id"] = json!("sdk:plan:T2");
    let refused = run(blocked);
    assert_eq!(refused.status.code(), Some(2));
    assert!(
        refused.stdout.is_empty(),
        "refusal must not emit a route report"
    );
    assert!(
        String::from_utf8_lossy(&refused.stderr).contains("task is not queue-candidate eligible")
    );
}

#[test]
fn preview_refuses_task_whose_resolved_prerequisite_is_not_verified() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]["local_id"] = json!("T2");
    input["portfolio"]["tasks"][0]["id"] = json!("sdk:plan:T2");
    input["portfolio"]["tasks"][0]["needs"] = json!(["T1"]);
    let mut prerequisite = input["portfolio"]["tasks"][0].clone();
    prerequisite["id"] = json!("sdk:plan:T1");
    prerequisite["local_id"] = json!("T1");
    prerequisite["needs"] = json!([]);
    prerequisite["status"] = json!("Open");
    prerequisite["readiness"] = json!("unblocked_unknown");
    input["portfolio"]["tasks"] = json!([prerequisite, input["portfolio"]["tasks"][0].clone()]);
    input["portfolio"]["edges"] = json!([{
        "from": "sdk:plan:T2", "to": "sdk:plan:T1", "kind": "depends_on", "state": "resolved"
    }]);
    input["task_id"] = json!("sdk:plan:T2");
    assert_eq!(
        preview_json(input).unwrap_err(),
        "task is not queue-candidate eligible"
    );
}

#[test]
fn preview_refuses_task_id_that_disagrees_with_qualified_fields() {
    for (field, value) in [
        ("project", "other"),
        ("plan", "other-plan"),
        ("local_id", "other-task"),
    ] {
        let mut input = fixture();
        if field == "project" {
            input["portfolio"]["members"] = json!([{"id":"sdk"}, {"id":"other"}]);
        }
        input["portfolio"]["tasks"][0][field] = json!(value);
        assert_eq!(
            preview_json(input).unwrap_err(),
            "task qualified identity does not match portfolio fields",
            "mismatched {field} must not be accepted"
        );
    }
}

#[test]
fn preview_refuses_duplicate_qualified_task_ids() {
    let mut input = fixture();
    let duplicate = input["portfolio"]["tasks"][0].clone();
    input["portfolio"]["tasks"]
        .as_array_mut()
        .unwrap()
        .push(duplicate);
    assert_eq!(
        preview_json(input).unwrap_err(),
        "task ID is ambiguous in the scoped portfolio snapshot"
    );
}

#[test]
fn preview_refuses_non_current_source_revision_states() {
    for state in [
        "dirty",
        "stale",
        "unavailable",
        "unpinned",
        "partial",
        "missing",
    ] {
        let mut input = fixture();
        if state == "missing" {
            input["portfolio"]["tasks"][0]
                .as_object_mut()
                .unwrap()
                .remove("source_revision_state");
        } else {
            input["portfolio"]["tasks"][0]["source_revision_state"] = json!(state);
        }
        assert_eq!(
            preview_json(input).unwrap_err(),
            "task source revision is not current",
            "{state} source must not produce a route preview"
        );
    }
}

#[test]
fn preview_terminal_status_requires_a_token_boundary() {
    for status in ["Doneish", "CompletedWork", "CanceledSoon", "failed-fast"] {
        let mut input = fixture();
        input["portfolio"]["tasks"][0]["status"] = json!(status);
        assert_eq!(
            preview_json(input).unwrap_err(),
            "task is not queue-candidate eligible",
            "malformed terminal prefix {status:?} must be quarantined by the queue"
        );
    }

    for status in [
        "Done",
        "Done · merged",
        "completed (verified)",
        "failed: CI",
    ] {
        let mut input = fixture();
        input["portfolio"]["tasks"][0]["status"] = json!(status);
        assert_eq!(
            preview_json(input).unwrap_err(),
            "terminal task cannot produce a routing preview",
            "terminal status token {status:?} must be rejected"
        );
    }
}

#[test]
fn preview_refuses_unknown_task_status() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]["status"] = json!("unknown");
    assert_eq!(
        preview_json(input).unwrap_err(),
        "task status or readiness is unknown"
    );
}

#[test]
fn preview_refuses_failed_ci_even_when_readiness_is_unblocked() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]["readiness"] = json!("unblocked_unknown");
    input["portfolio"]["tasks"][0]["status"] = json!("Open");
    input["portfolio"]["tasks"][0]["ci"]["state"] = json!("failed");
    assert_eq!(
        preview_json(input).unwrap_err(),
        "failed CI task cannot produce a routing preview"
    );
}

#[test]
fn preview_refuses_unsupported_ci_state() {
    for state in ["running", "cancelled", "PASS"] {
        let mut input = fixture();
        input["portfolio"]["tasks"][0]["ci"]["state"] = json!(state);
        assert_eq!(
            preview_json(input).unwrap_err(),
            "task CI state is unsupported",
            "unsupported CI state {state:?} must refuse preview"
        );
    }
}

#[test]
fn preview_defaults_missing_ci_object_to_unknown() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]
        .as_object_mut()
        .unwrap()
        .remove("ci");
    assert_eq!(
        preview_json(input).unwrap(),
        preview_json(fixture()).unwrap()
    );
}

#[test]
fn preview_refuses_stale_ci() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]["ci"]["state"] = json!("stale");
    assert_eq!(
        preview_json(input).unwrap_err(),
        "task CI state is not queue-candidate eligible"
    );
}

#[test]
fn preview_refuses_non_done_terminal_statuses() {
    for status in [
        "Cancelled",
        "Canceled",
        "Failed",
        "Rejected",
        "Abandoned",
        "Skipped",
        "Superseded",
    ] {
        let mut input = fixture();
        input["portfolio"]["tasks"][0]["status"] = json!(status);
        assert_eq!(
            preview_json(input).unwrap_err(),
            "terminal task cannot produce a routing preview",
            "terminal status {status:?} must refuse preview"
        );
    }
}

#[test]
fn preview_refuses_completed_tasks_even_when_readiness_is_unknown() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]["status"] = json!("Done");
    input["portfolio"]["tasks"][0]["readiness"] = json!("unknown");
    input["portfolio"]["tasks"][0]["ci"]["state"] = json!("failed");
    input["portfolio"]["tasks"][0]["blockers"] = json!([]);
    assert_eq!(
        preview_json(input).unwrap_err(),
        "terminal task cannot produce a routing preview"
    );
}

#[test]
fn preview_rejects_scope_and_snapshot_mismatches_and_blocked_tasks() {
    let mut input = fixture();
    input["portfolio"]["members"] = json!([{"id":"media"}]);
    assert!(preview_json(input).is_err());

    let mut input = fixture();
    input["replay"]["scope"] = json!("other-snapshot");
    assert!(preview_json(input).is_err());

    let mut input = fixture();
    input["portfolio"]["tasks"][0]["readiness"] = json!("blocked");
    input["portfolio"]["tasks"][0]["blockers"] = json!(["sdk:plan:T0"]);
    assert!(preview_json(input).is_err());
}

#[test]
fn preview_defaults_to_elevated_and_excludes_unapproved_routes_visibly() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]
        .as_object_mut()
        .unwrap()
        .remove("risk");
    input.as_object_mut().unwrap().remove("risk_tier");
    input["approved_routes"][0]["approved"] = json!(false);
    let output = preview_json(input).unwrap();
    assert_eq!(output["risk_tier"], "elevated");
    assert_eq!(output["effective_min_acceptance"], 0.90);
    assert_eq!(output["route_report"]["selected"], Value::Null);
    assert!(output["route_report"]["assessments"][0]["reasons"]
        .as_array()
        .unwrap()
        .iter()
        .any(|reason| reason == "ineligible"));
}

#[test]
fn task_risk_overrides_default_and_no_route_candidates_fail_closed() {
    let mut input = fixture();
    input["portfolio"]["tasks"][0]["risk"] = json!("critical");
    input["approved_routes"] = json!([]);
    assert!(preview_json(input)
        .unwrap_err()
        .contains("no approved route candidates"));

    let mut input = fixture();
    input["portfolio"]["tasks"][0]["risk"] = json!("critical");
    let output = preview_json(input).unwrap();
    assert_eq!(output["risk_tier"], "critical");
    assert_eq!(output["effective_min_acceptance"], 0.95);
}

#[test]
fn caller_threshold_can_raise_but_never_lower_the_risk_floor() {
    let mut input = fixture();
    input["policy"]["min_acceptance"] = json!(0.0);
    let output = preview_json(input).unwrap();
    assert_eq!(output["effective_min_acceptance"], 0.80);

    let mut input = fixture();
    input["policy"]["min_acceptance"] = json!(1.0);
    let output = preview_json(input).unwrap();
    assert_eq!(output["effective_min_acceptance"], 1.0);

    let mut input = fixture();
    input["policy"]["min_acceptance"] = json!(1.1);
    assert!(preview_json(input).is_err());
}
