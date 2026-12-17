use serde_json::{json, Value};
use std::io::Write;
use std::process::{Command, Stdio};

fn graph() -> String {
    json!({
        "schema":"ozagia.portfolio.v1",
        "snapshot_digest":"shared-snapshot",
        "members":[{"id":"sdk"},{"id":"consumer"}],
        "tasks":[
            {"id":"sdk:plan:S1","project":"sdk","plan":"plan","local_id":"S1","summary":"SDK stable interface","status":"open","readiness":"unblocked_unknown","source_revision_state":"current","owner":"SDK","needs":[],"blockers":[],"source":"sdk.md","line":10},
{"id":"consumer:plan:C1","project":"consumer","plan":"plan","local_id":"C1","summary":"Migrate SDK consumer","status":"open","readiness":"unblocked_unknown","source_revision_state":"current","owner":"Consumer","needs":[],"blockers":[],"source":"consumer.md","line":20}
        ],
        "edges":[{"from":"sdk:plan:S1","to":"consumer:plan:C1","kind":"impacts","state":"declared"}]
    }).to_string()
}

fn invoke_json(args: &[&str], input: &Value) -> std::process::Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_ozagia-portfolio"))
        .args(args)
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
}

fn invoke(args: &[&str], graph: &str) -> std::process::Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_ozagia-portfolio"))
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(graph.as_bytes())
        .unwrap();
    child.wait_with_output().unwrap()
}

#[test]
fn unified_cli_projects_brief_impact_and_queue_from_same_snapshot() {
    let graph = graph();
    let brief = invoke(&["brief", "sdk:plan:S1"], &graph);
    assert!(
        brief.status.success(),
        "{}",
        String::from_utf8_lossy(&brief.stderr)
    );
    let brief: Value = serde_json::from_slice(&brief.stdout).unwrap();
    assert_eq!(brief["snapshot"], "shared-snapshot");
    assert_eq!(brief["task"]["source_revision_state"], "current");
    assert!(brief["task"].get("unknown_dependencies").is_none());
    assert_eq!(brief["consumers"], json!([]));

    let impact = invoke(&["impact", "SDK stable interface"], &graph);
    assert!(
        impact.status.success(),
        "{}",
        String::from_utf8_lossy(&impact.stderr)
    );
    let impact: Value = serde_json::from_slice(&impact.stdout).unwrap();
    assert_eq!(impact["snapshot"], "shared-snapshot");
    assert_eq!(impact["matched"][0]["source_revision_state"], "current");
    assert!(impact["matched"][0].get("unknown_dependencies").is_none());
    assert!(impact["consumers"][0].get("unknown_dependencies").is_none());
    assert_eq!(impact["consumers"][0]["id"], "consumer:plan:C1");

    let path = invoke(&["critical-path"], &graph);
    assert!(
        path.status.success(),
        "{}",
        String::from_utf8_lossy(&path.stderr)
    );
    let path: Value = serde_json::from_slice(&path.stdout).unwrap();
    assert_eq!(path["snapshot"], "shared-snapshot");
    assert_eq!(path["critical_path"]["tasks"], json!(["sdk:plan:S1"]));

    let queue = invoke(&["queue"], &graph);
    assert!(
        queue.status.success(),
        "{}",
        String::from_utf8_lossy(&queue.stderr)
    );
    let queue: Value = serde_json::from_slice(&queue.stdout).unwrap();
    assert_eq!(queue["snapshot_digest"], "shared-snapshot");
    assert_eq!(queue["scope"], json!(["consumer", "sdk"]));
    assert_eq!(queue["candidates"][0]["id"], "consumer:plan:C1");
    assert_eq!(queue["candidates"][1]["id"], "sdk:plan:S1");
    assert_eq!(queue["blocked"], json!([]));
}

#[test]
fn unified_cli_critical_path_refuses_dependency_cycles() {
    let mut input: Value = serde_json::from_str(&graph()).unwrap();
    input["edges"] = json!([
        {"from":"sdk:plan:S1","to":"consumer:plan:C1","kind":"depends_on","state":"resolved"},
        {"from":"consumer:plan:C1","to":"sdk:plan:S1","kind":"depends_on","state":"resolved"}
    ]);
    let output = invoke(&["critical-path"], &input.to_string());
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let result: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(result["critical_path"]["state"], "unknown");
    assert_eq!(
        result["critical_path"]["reason"],
        "dependency ordering incomplete"
    );
    assert!(result["critical_path"].get("tasks").is_none());
}

#[test]
fn unified_cli_schedule_preview_is_snapshot_bound_and_requires_known_limits() {
    let graph = graph();
    let request = json!({
        "graph_json": graph,
        "inputs": {
            "schema":"ozagia.portfolio-schedule-input.v1",
            "snapshot_digest":"shared-snapshot",
            "capacity":2,
            "budget_remaining":3,
            "budget_unit":"worker-steps",
            "task_costs":{"consumer:plan:C1":2,"sdk:plan:S1":4}
        }
    });
    let output = invoke_json(&["schedule"], &request);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let preview: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(preview["snapshot_digest"], "shared-snapshot");
    assert_eq!(preview["scheduled"].as_array().unwrap().len(), 1);
    assert_eq!(preview["scheduled"][0]["id"], "consumer:plan:C1");
    assert_eq!(preview["deferred"][0]["reason"], "budget_exceeded");

    let mut unknown = request.clone();
    unknown["inputs"]["capacity"] = Value::Null;
    let output = invoke_json(&["schedule"], &unknown);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let preview: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(preview["scheduled"], json!([]));
    assert!(preview["deferred"]
        .as_array()
        .unwrap()
        .iter()
        .any(|row| { row["reason"] == "unknown_capacity" }));

    let mut stale = request;
    stale["inputs"]["snapshot_digest"] = json!("old-snapshot");
    let output = invoke_json(&["schedule"], &stale);
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
}

#[test]
fn explicit_empty_unknown_dependencies_remain_present() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    value["tasks"][0]["unknown_dependencies"] = json!([]);
    let input = value.to_string();

    let brief = invoke(&["brief", "sdk:plan:S1"], &input);
    assert!(
        brief.status.success(),
        "{}",
        String::from_utf8_lossy(&brief.stderr)
    );
    let brief: Value = serde_json::from_slice(&brief.stdout).unwrap();
    assert_eq!(brief["task"]["unknown_dependencies"], json!([]));

    let impact = invoke(&["impact", "SDK stable interface"], &input);
    assert!(
        impact.status.success(),
        "{}",
        String::from_utf8_lossy(&impact.stderr)
    );
    let impact: Value = serde_json::from_slice(&impact.stdout).unwrap();
    assert_eq!(impact["matched"][0]["unknown_dependencies"], json!([]));
}

#[test]
fn brief_and_impact_preserve_source_revision_state() {
    for state in ["dirty", "stale", "partial"] {
        let mut value: Value = serde_json::from_str(&graph()).unwrap();
        value["tasks"][0]["source_revision_state"] = json!(state);
        let input = value.to_string();

        let brief = invoke(&["brief", "sdk:plan:S1"], &input);
        assert!(brief.status.success());
        let brief: Value = serde_json::from_slice(&brief.stdout).unwrap();
        assert_eq!(brief["task"]["source_revision_state"], state);

        let impact = invoke(&["impact", "SDK stable interface"], &input);
        assert!(impact.status.success());
        let impact: Value = serde_json::from_slice(&impact.stdout).unwrap();
        assert_eq!(impact["matched"][0]["source_revision_state"], state);
    }
}

#[test]
fn unified_cli_rejects_bad_arguments_without_output() {
    let output = invoke(&["queue", "unexpected"], &graph());
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
}
