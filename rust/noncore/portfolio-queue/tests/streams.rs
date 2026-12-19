use ozagia_portfolio_queue::streams::{preview, Preview};
use serde_json::{json, Value};

fn plan() -> Value {
    let mut limits = json!({});
    for key in [
        "global",
        "project/a",
        "project/b",
        "stream/a/build",
        "stream/a/test",
        "stream/b/test",
        "pool/shared",
    ] {
        limits[key] = json!({"capacity":{"slots":4,"cpu":4},"weight":1,"starts":0,"next_ms":0,"interval_ms":0});
    }
    let mut jobs = vec![];
    for (id, project, stream) in [
        ("a1", "a", "build"),
        ("a2", "a", "build"),
        ("a3", "a", "test"),
        ("b1", "b", "test"),
    ] {
        jobs.push(json!({"id":id,"project":project,"stream":stream,"pools":["shared"],"needs":[],"demand":{"slots":1,"cpu":1},"running":false}));
    }
    json!({"snapshot":"v1","now_ms":10,"limits":limits,"jobs":jobs,"completed":[]})
}
fn run(v: Value) -> Preview {
    preview(serde_json::from_value(v).unwrap()).unwrap()
}

#[test]
fn concurrent_limits_and_running_usage() {
    let mut p = plan();
    p["jobs"][0]["running"] = json!(true);
    p["limits"]["stream/a/build"]["capacity"]["slots"] = json!(1);
    p["limits"]["project/a"]["capacity"]["cpu"] = json!(2);
    p["limits"]["pool/shared"]["capacity"]["cpu"] = json!(3);
    let out = run(p.clone());
    assert_eq!(out.selected, ["a3", "b1"]);
    assert_eq!(out.remaining["pool/shared"]["cpu"], 0);
    assert!(!out.dispatch_authorized);
    p["limits"]["global"]["capacity"]["slots"] = json!(1);
    assert!(run(p.clone()).selected.is_empty());
    p["limits"]["global"]["capacity"]["slots"] = json!(0);
    assert!(preview(serde_json::from_value(p).unwrap()).is_err());
}

#[test]
fn dependency_completion_is_never_speculative() {
    let mut p = plan();
    p["jobs"][1]["needs"] = json!(["a1"]);
    p["jobs"][2]["needs"] = json!(["b1"]);
    p["jobs"][3]["needs"] = json!(["a3"]);
    assert_eq!(run(p.clone()).selected, ["a1"]);
    p["jobs"].as_array_mut().unwrap().remove(0);
    p["completed"] = json!(["a1"]);
    assert_eq!(run(p).selected, ["a2"]);
}

#[test]
fn rates_and_weights_do_not_block_other_projects() {
    let mut p = plan();
    p["limits"]["project/a"]["interval_ms"] = json!(50);
    let out = run(p.clone());
    assert_eq!(out.selected, ["a1", "b1"]);
    assert_eq!(out.next_ms, Some(60));
    p["limits"]["project/a"]["next_ms"] = json!(11);
    assert_eq!(run(p.clone()).selected, ["b1"]);
    p["now_ms"] = json!(11);
    p["limits"]["project/b"]["weight"] = json!(2);
    assert_eq!(run(p.clone()).selected, ["b1", "a1"]);
    p["limits"]["project/b"]["starts"] = json!(10);
    assert_eq!(run(p).selected, ["a1", "b1"]);
}

#[test]
fn unknown_limits_and_resource_units_are_withheld() {
    let mut p = plan();
    p["jobs"][0]["demand"]["gpu"] = json!(1);
    p["limits"].as_object_mut().unwrap().remove("project/b");
    p["limits"]["project/a"]["capacity"]["slots"] = json!(1);
    let out = run(p.clone());
    assert_eq!(out.selected, ["a2"]);
    assert!(out.deferred["a1"].starts_with("unknown:"));
    assert!(out.deferred["b1"].starts_with("unknown:"));
    p["jobs"][1]["id"] = json!("a1");
    assert!(preview(serde_json::from_value(p).unwrap()).is_err());
}
