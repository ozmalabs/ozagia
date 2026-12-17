use ozagia_portfolio_view::{brief, impact};
use serde_json::Value;

fn graph() -> String {
    serde_json::json!({
        "schema":"ozagia.portfolio.v1",
        "snapshot_digest":"snapshot-1",
        "members":[{"id":"ozma-sdk-coherence"},{"id":"ozagia"}],
        "tasks":[
            {"id":"ozma-sdk-coherence:interface-intent:T2","project":"ozma-sdk-coherence","plan":"interface-intent","local_id":"T2","summary":"Live Svelte/DOM bridge on a non-production console slice","status":"unknown","readiness":"blocked","owner":"Ozagia + SDK","needs":["T0","I1"],"blockers":["ozma-sdk-coherence:interface-intent:T0"],"unknown_dependencies":[],"source":"docs/interface-intent-plan.md","line":33},
            {"id":"ozagia:ozagia-ui-001:O2","project":"ozagia","plan":"ozagia-ui-001","local_id":"O2","summary":"Shared Rust reducer and Ozma Widget IR","status":"open","readiness":"blocked","owner":"Ozagia","needs":[],"blockers":[],"unknown_dependencies":[],"source":"docs/ui/implementation-dag.md","line":20},
            {"id":"ozagia:ozagia-ui-001:I5","project":"ozagia","plan":"ozagia-ui-001","local_id":"I5","summary":"Consumer binding","status":"open","readiness":"blocked","owner":"Ozagia","needs":[],"blockers":[],"unknown_dependencies":[],"source":"docs/ui/implementation-dag.md","line":30}
        ],
        "edges":[{"from":"ozma-sdk-coherence:interface-intent:T2","to":"ozagia:ozagia-ui-001:O2","kind":"impacts","state":"declared"},{"from":"ozma-sdk-coherence:interface-intent:T2","to":"ozagia:ozagia-ui-001:I5","kind":"impacts","state":"declared"},{"from":"ozma-sdk-coherence:interface-intent:T2","to":"missing:plan:X","kind":"impacts","state":"unresolved"}]
    }).to_string()
}

#[test]
fn brief_preserves_snapshot_blockers_consumers_and_source_link() {
    let result: Value =
        serde_json::from_str(&brief(&graph(), "ozma-sdk-coherence:interface-intent:T2").unwrap())
            .unwrap();
    assert_eq!(result["snapshot"], "snapshot-1");
    assert_eq!(result["task"]["owner"], "Ozagia + SDK");
    assert_eq!(
        result["blockers"][0],
        "ozma-sdk-coherence:interface-intent:T0"
    );
    assert_eq!(
        result["source_links"][0]["path"],
        "docs/interface-intent-plan.md"
    );
    assert_eq!(result["source_links"][0]["line"], 33);
    assert_eq!(result["consumers"], serde_json::json!([]));
}

#[test]
fn impact_walks_declared_cross_project_edges_and_preserves_order() {
    let result: Value =
        serde_json::from_str(&impact(&graph(), "Svelte DOM bridge").unwrap()).unwrap();
    let by_id: Value =
        serde_json::from_str(&impact(&graph(), "ozma-sdk-coherence:interface-intent:T2").unwrap())
            .unwrap();
    assert_eq!(
        by_id["matched"][0]["id"],
        "ozma-sdk-coherence:interface-intent:T2"
    );
    assert_eq!(by_id["consumers"], result["consumers"]);
    assert_eq!(by_id["snapshot"], result["snapshot"]);
    assert_eq!(result["snapshot"], "snapshot-1");
    assert_eq!(
        result["matched"][0]["id"],
        "ozma-sdk-coherence:interface-intent:T2"
    );
    assert_eq!(result["consumers"][0]["id"], "ozagia:ozagia-ui-001:O2");
    assert_eq!(result["consumers"][1]["id"], "ozagia:ozagia-ui-001:I5");
    assert_eq!(result["consumers"].as_array().unwrap().len(), 2);
}

#[test]
fn impact_refuses_empty_and_punctuation_only_queries() {
    assert_eq!(
        impact(&graph(), "   ... --- ").unwrap_err(),
        "impact query must contain at least one searchable term"
    );
    assert_eq!(
        impact(&graph(), "").unwrap_err(),
        "impact query must contain at least one searchable term"
    );
}

#[test]
fn ambiguous_task_ids_are_never_selected_by_brief_or_impact() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    let duplicate = value["tasks"][0].clone();
    value["tasks"]
        .as_array_mut()
        .unwrap()
        .push(duplicate.clone());
    assert_eq!(
        brief(&value.to_string(), "ozma-sdk-coherence:interface-intent:T2").unwrap_err(),
        "task ID is ambiguous in portfolio snapshot"
    );
    assert_eq!(
        impact(&value.to_string(), "Svelte DOM bridge").unwrap_err(),
        "impact match has ambiguous task ID"
    );

    let mut affected_duplicate: Value = serde_json::from_str(&graph()).unwrap();
    let duplicate_consumer = affected_duplicate["tasks"][1].clone();
    affected_duplicate["tasks"]
        .as_array_mut()
        .unwrap()
        .push(duplicate_consumer);
    assert_eq!(
        impact(&affected_duplicate.to_string(), "Svelte DOM bridge").unwrap_err(),
        "impact traversal reaches ambiguous task ID"
    );
}

#[test]
fn rejects_bad_schema_and_unknown_brief_task() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    value["schema"] = serde_json::json!("wrong");
    assert!(brief(&value.to_string(), "x").is_err());
    assert_eq!(brief(&graph(), "absent").unwrap_err(), "unknown task");
}
