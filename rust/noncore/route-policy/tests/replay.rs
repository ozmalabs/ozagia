use ozagia_route_policy::evaluate;
use serde_json::{json, Value};

fn example() -> Value {
    serde_json::from_str(include_str!("../example.json")).unwrap()
}
fn report(r: &Value) -> Value {
    serde_json::to_value(evaluate(serde_json::from_value(r.clone()).unwrap()).unwrap()).unwrap()
}
fn trial(i: usize, pass: bool) -> Value {
    json!({"task_revision":format!("task-{i}"),"attempt":"first","phase":"design","route_id":"draft",
        "decision":{"data":{"route":{"id":"draft","catalog_id":"demo/a","model_revision":"1","execution":{"harness":"scripted"}}}},
        "status":"completed","verdict":{"id":format!("v{i}"),"data":{"rubric":"identity-design-v1",
        "result":if pass {"accepted"} else {"rejected"},"dimensions":{"viability":true,"migration":pass}}}})
}

#[test]
fn b4_mr0_projection_credits_only_matching_review_and_keeps_unknown_economics() {
    let mut request = example();
    request["snapshot"] = json!("b4-cli-v1");
    request["scope"] = json!("b4-fixture");
    request["phase"] = json!("implementation");
    request["rubric"] = json!("calculator-cli-v1");
    request["policy"] =
        json!({"objective":"highest_quality", "confidence":"P95", "min_acceptance":0.0});
    request["routes"] = json!([{
        "id":"b4-loopback", "catalog_id":"fixture/stub", "model_revision":"fixture-r1",
        "execution":{"harness":"native", "tool_protocol":"openai"},
        "eligible":true, "available":true, "local":true
    }]);
    request["replay"] = json!({
        "schema":"ozagia.route-evidence.v1", "scope":"b4-fixture", "events":12,
        "attempts":[
            {"task_revision":"calculator-r1", "attempt":"lost-edit", "phase":"implementation", "route_id":"b4-loopback",
             "decision":{"data":{"route":{"id":"b4-loopback", "catalog_id":"fixture/stub", "model_revision":"fixture-r1", "execution":{"harness":"native", "tool_protocol":"openai"}}}},
             "status":"interrupted"},
            {"task_revision":"calculator-r1", "attempt":"resumed", "phase":"implementation", "route_id":"b4-loopback",
             "decision":{"data":{"route":{"id":"b4-loopback", "catalog_id":"fixture/stub", "model_revision":"fixture-r1", "execution":{"harness":"native", "tool_protocol":"openai"}}}},
             "status":"completed", "verdict":{"id":"resumed:review-2", "data":{"rubric":"calculator-cli-v1", "result":"accepted", "dimensions":{}}}},
            {"task_revision":"calculator-r1", "attempt":"cancelled", "phase":"implementation", "route_id":"b4-loopback",
             "decision":{"data":{"route":{"id":"b4-loopback", "catalog_id":"fixture/stub", "model_revision":"fixture-r1", "execution":{"harness":"native", "tool_protocol":"openai"}}}},
             "status":"cancelled"},
            {"task_revision":"calculator-r1", "attempt":"outage", "phase":"implementation", "route_id":"b4-loopback",
             "decision":{"data":{"route":{"id":"b4-loopback", "catalog_id":"fixture/stub", "model_revision":"fixture-r1", "execution":{"harness":"native", "tool_protocol":"openai"}}}},
             "status":"provider_outage"}
        ],
        "observations":[{"task_revision":"calculator-r1", "attempt":"resumed", "phase":"implementation", "route_id":"b4-loopback",
            "result":"accepted", "workspace":"workspace-final", "evidence":["review-sha256"], "rubric":"calculator-cli-v1",
            "dimensions":{}, "supersedes":null, "event_id":"resumed:review-2"}]
    });
    let first_report = report(&request);
    assert_eq!(first_report["selected"], "b4-loopback");
    assert_eq!(
        first_report["assessments"][0]["credited"],
        json!(["resumed:review-2"])
    );
    assert_eq!(
        first_report["assessments"][0]["acceptance"]["count"],
        json!({"hits":1,"total":1})
    );
    assert!(first_report["assessments"][0]["cost"].is_null());
    assert!(first_report["assessments"][0]["delivery_ms"].is_null());

    request["replay"]["observations"] = json!([]);
    request["replay"]["attempts"][1]["verdict"] = json!({
        "id":"reopened:review", "data":{"rubric":"calculator-cli-v1", "result":"reopened", "dimensions":{}}
    });
    let reopened_report = report(&request);
    assert_eq!(reopened_report["assessments"][0]["credited"], json!([]));
    assert_eq!(
        reopened_report["assessments"][0]["acceptance"]["count"],
        json!({"hits":0,"total":0})
    );

    request["replay"]["observations"] = json!([{
        "task_revision":"calculator-r1", "attempt":"resumed", "phase":"implementation", "route_id":"b4-loopback",
        "result":"rejected", "workspace":"workspace-final", "evidence":["review-sha256"],
        "rubric":"calculator-cli-v1", "dimensions":{}, "supersedes":"reopened:review", "event_id":"rejected:review"
    }]);
    request["replay"]["attempts"][1]["verdict"] = json!({
        "id":"rejected:review", "data":{"rubric":"calculator-cli-v1", "result":"rejected", "dimensions":{}}
    });
    let corrected_report = report(&request);
    assert_eq!(
        corrected_report["assessments"][0]["credited"],
        json!(["rejected:review"])
    );
    assert_eq!(
        corrected_report["assessments"][0]["acceptance"]["count"],
        json!({"hits":0,"total":1})
    );
}

#[test]
fn risk_changes_the_choice_without_changing_model_error_rate() {
    let mut r = example();
    let a = report(&r);
    assert_eq!(a["selected"], "reviewed");
    assert_eq!(a["assessments"][0]["adjusted_cost"], 93);
    assert_eq!(a["assessments"][1]["adjusted_cost"], 12);
    r["routes"][0]["scenarios"] = r["routes"][1]["scenarios"].clone();
    assert_eq!(report(&r)["selected"], "draft");
    r["routes"][0]["scenarios"][0]["stages"]["review"]["conditional_ppm"] = json!(1);
    assert!(evaluate(serde_json::from_value(r).unwrap()).is_err());
}

#[test]
fn same_rate_different_support_and_separate_escape_gate() {
    let mut r = example();
    r["policy"]["min_acceptance"] = json!(0.90);
    r["routes"][0]["prior"] = json!(1.0);
    for (n, expected) in [(20, 0.804), (1000, 0.9374)] {
        r["replay"]["attempts"] = Value::Array((0..n).map(|i| trial(i, i % 20 != 0)).collect());
        let a = report(&r);
        assert!(
            (a["assessments"][0]["acceptance"]["lower"].as_f64().unwrap() - expected).abs()
                < 0.0001
        );
        assert_eq!(a["selected"].is_null(), n == 20);
    }
    r["policy"]["max_escape"] = json!({"identity":0.01});
    for (hits, total, ok) in [
        (0, 0, false),
        (0, 20, false),
        (0, 1000, true),
        (30, 1000, false),
    ] {
        r["routes"][0]["harms"] = json!({"identity":{"hits":hits,"total":total}});
        assert_eq!(report(&r)["selected"].is_string(), ok);
    }
}

#[test]
fn only_first_matched_review_counts_and_reopen_withdraws_credit() {
    let mut r = example();
    let mut attempts: Vec<_> = (0..6).map(|i| trial(i, true)).collect();
    attempts[1]["task_revision"] = json!("task-0");
    attempts[1]["attempt"] = json!("retry");
    attempts[2]["decision"]["data"]["route"]["model_revision"] = json!("old");
    attempts[3]["verdict"]["data"]["rubric"] = json!("different");
    attempts[4]["decision"]["data"]["route"]["execution"]["harness"] = json!("other");
    attempts[5]["status"] = json!("provider_outage");
    attempts[5]["verdict"] = Value::Null;
    r["replay"]["attempts"] = json!(attempts);
    assert_eq!(report(&r)["assessments"][0]["credited"], json!(["v0"]));
    r["replay"]["attempts"][0]["verdict"]["data"] =
        json!({"rubric":"identity-design-v1","result":"reopened","dimensions":{}});
    assert_eq!(report(&r)["assessments"][0]["credited"], json!([]));
    r["replay"]["scope"] = json!("foreign");
    assert!(evaluate(serde_json::from_value(r).unwrap()).is_err());
}

#[test]
fn critical_skills_cannot_be_averaged_away() {
    let mut r = example();
    r["replay"]["attempts"] = Value::Array((0..20).map(|i| trial(i, false)).collect());
    r["policy"]["min_skills"] = json!({"viability":0.8,"migration":0.8,"ownership":0.5});
    let a = report(&r);
    assert!(a["selected"].is_null());
    assert_eq!(
        a["assessments"][0]["reasons"],
        json!(["migration:below_floor", "ownership:insufficient_evidence"])
    );
}

#[test]
fn locked_routes_never_bypass_constraints_or_fall_back() {
    let mut r = example();
    r["policy"]["phase_pins"] = json!({"design":"reviewed"});
    r["policy"]["local_only"] = json!(true);
    assert!(report(&r)["selected"].is_null());
    r["policy"]["lock"] = json!("draft");
    assert_eq!(report(&r)["selected"], "draft");
    r["routes"][0]["available"] = json!(false);
    assert!(report(&r)["selected"].is_null());
    r["routes"][0]["available"] = json!(true);
    r["policy"]["max_cost"] = json!(3);
    assert!(report(&r)["selected"].is_null());
    r["routes"][0]["cost_ceiling"] = Value::Null;
    assert!(report(&r)["selected"].is_null());
}

#[test]
fn availability_price_deadline_and_locality_changes_are_explained_per_snapshot() {
    let mut r = example();
    r["routes"][1]["scenarios"] = r["routes"][0]["scenarios"].clone();
    r["routes"][1]["cost"] = json!(20);
    r["routes"][1]["cost_ceiling"] = json!(25);
    assert_eq!(report(&r)["selected"], "draft");

    // A current price update, not historical replay, changes Auto's choice.
    r["routes"][0]["cost"] = json!(40);
    r["routes"][0]["cost_ceiling"] = json!(45);
    assert_eq!(report(&r)["selected"], "reviewed");
    assert_eq!(report(&r)["assessments"][0]["cost"], 40);

    // Quota/health depletion must arrive as a fresh availability fact. MR1
    // explains the excluded route but cannot reserve or settle that race.
    r["routes"][1]["available"] = json!(false);
    r["policy"]["deadline_ms"] = json!(2000);
    r["policy"]["local_only"] = json!(true);
    let excluded = report(&r);
    assert_eq!(excluded["selected"], "draft");
    assert!(excluded["assessments"]
        .as_array()
        .unwrap()
        .iter()
        .any(|row| {
            row["id"] == "reviewed"
                && row["reasons"]
                    == json!(["unavailable", "local_only", "deadline_unknown_or_exceeded"])
        }));

    r["routes"][0]["available"] = json!(false);
    let no_fit = report(&r);
    assert!(no_fit["selected"].is_null());
    assert_eq!(no_fit["assessments"][0]["reasons"], json!(["unavailable"]));
}

#[test]
fn choice_is_stable_and_learns_from_verified_outcomes() {
    let mut r = example();
    r["routes"][1]["prior"] = json!(0.8);
    for (mode, choice) in [
        ("lowest_cost", "draft"),
        ("fastest_delivery", "draft"),
        ("highest_quality", "reviewed"),
    ] {
        r["policy"]["objective"] = json!(mode);
        assert_eq!(report(&r)["selected"], choice);
    }
    r["replay"]["attempts"] = Value::Array((0..10).map(|i| trial(i, true)).collect());
    let a = report(&r);
    assert_eq!(a["selected"], "draft");
    r["routes"].as_array_mut().unwrap().reverse();
    assert_eq!(a, report(&r));
}
