use ozagia_portfolio_view::{brief, critical_path, impact};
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
    assert_eq!(
        result["impact_consumers"],
        serde_json::json!(["ozagia:ozagia-ui-001:I5", "ozagia:ozagia-ui-001:O2"])
    );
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
fn brief_and_impact_refuse_whitespace_aliased_qualified_identities() {
    for (field, value) in [("plan", " p"), ("local_id", "T2 ")] {
        let mut graph: Value = serde_json::from_str(&graph()).unwrap();
        graph["tasks"][0][field] = Value::String(value.to_owned());
        graph["tasks"][0]["id"] = Value::String(format!(
            "{}:{}:{}",
            graph["tasks"][0]["project"].as_str().unwrap(),
            graph["tasks"][0]["plan"].as_str().unwrap(),
            graph["tasks"][0]["local_id"].as_str().unwrap()
        ));
        assert!(brief(
            &graph.to_string(),
            graph["tasks"][0]["id"].as_str().unwrap()
        )
        .is_err());
        assert!(impact(&graph.to_string(), "Svelte DOM bridge").is_err());
    }
}

#[test]
fn brief_refuses_ambiguous_consumer_identities() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    let mut consumer = value["tasks"][2].clone();
    consumer["project"] = Value::String("ozma-sdk-coherence".to_owned());
    consumer["plan"] = Value::String("interface-intent".to_owned());
    consumer["local_id"] = Value::String("T3".to_owned());
    consumer["needs"] = serde_json::json!(["T2"]);
    consumer["id"] = Value::String("ozma-sdk-coherence:interface-intent:T3".to_owned());
    value["tasks"]
        .as_array_mut()
        .unwrap()
        .push(consumer.clone());
    value["tasks"].as_array_mut().unwrap().push(consumer);

    assert_eq!(
        brief(&value.to_string(), "ozma-sdk-coherence:interface-intent:T2").unwrap_err(),
        "brief consumers contain ambiguous task ID"
    );

    let mut impact_duplicate: Value = serde_json::from_str(&graph()).unwrap();
    impact_duplicate["tasks"][1]["id"] = Value::String("ozagia:ozagia-ui-001:O2".to_owned());
    impact_duplicate["tasks"][1]["project"] = Value::String("ozagia".to_owned());
    impact_duplicate["tasks"][1]["plan"] = Value::String("ozagia-ui-001".to_owned());
    impact_duplicate["tasks"][1]["local_id"] = Value::String("O2".to_owned());
    let duplicate_impact_consumer = impact_duplicate["tasks"][1].clone();
    impact_duplicate["tasks"]
        .as_array_mut()
        .unwrap()
        .push(duplicate_impact_consumer);
    assert_eq!(
        brief(
            &impact_duplicate.to_string(),
            "ozma-sdk-coherence:interface-intent:T2"
        )
        .unwrap_err(),
        "impact traversal reaches ambiguous task ID"
    );
}

#[test]
fn critical_path_matches_longest_dependency_path_and_ignores_impact_edges() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    value["tasks"].as_array_mut().unwrap().extend([
        serde_json::json!({"id":"ozma-sdk-coherence:interface-intent:T0","project":"ozma-sdk-coherence","plan":"interface-intent","local_id":"T0","summary":"Root","needs":[],"blockers":[],"unknown_dependencies":[]}),
        serde_json::json!({"id":"ozma-sdk-coherence:interface-intent:T1","project":"ozma-sdk-coherence","plan":"interface-intent","local_id":"T1","summary":"Middle","needs":["T0"],"blockers":[],"unknown_dependencies":[]}),
    ]);
    value["edges"]
        .as_array_mut()
        .unwrap()
        .push(serde_json::json!({
            "from":"ozma-sdk-coherence:interface-intent:T1",
            "to":"ozma-sdk-coherence:interface-intent:T0",
            "kind":"depends_on"
        }));
    let result: Value = serde_json::from_str(&critical_path(&value.to_string()).unwrap()).unwrap();
    assert_eq!(result["snapshot"], "snapshot-1");
    assert_eq!(result["critical_path"]["state"], "complete");
    assert_eq!(result["critical_path"]["length"], 2);
    assert_eq!(
        result["critical_path"]["tasks"],
        serde_json::json!([
            "ozma-sdk-coherence:interface-intent:T0",
            "ozma-sdk-coherence:interface-intent:T1"
        ])
    );
}

#[test]
fn critical_path_is_partial_for_unknown_dependencies_and_unknown_for_cycles() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    value["tasks"][0]["unknown_dependencies"] = serde_json::json!(["missing"]);
    let partial: Value = serde_json::from_str(&critical_path(&value.to_string()).unwrap()).unwrap();
    assert_eq!(partial["critical_path"]["state"], "partial");
    assert_eq!(partial["critical_path"]["unresolved_dependencies"], true);
    assert!(partial["critical_path"]["tasks"].is_array());

    value["cycles"] = serde_json::json!([["a", "b", "a"]]);
    let cycle: Value = serde_json::from_str(&critical_path(&value.to_string()).unwrap()).unwrap();
    assert_eq!(cycle["critical_path"]["state"], "unknown");
    assert!(cycle["critical_path"]["tasks"].is_null());
    assert!(cycle["critical_path"]["length"].is_null());
    assert!(cycle["critical_path"]["unresolved_dependencies"].is_null());
    assert_eq!(
        cycle["critical_path"]["reason"],
        "dependency cycle prevents ordering"
    );
}

#[test]
fn critical_path_is_partial_for_dangling_dependency_edge() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    value["edges"]
        .as_array_mut()
        .unwrap()
        .push(serde_json::json!({
            "from":"ozma-sdk-coherence:interface-intent:T2",
            "to":"missing:plan:T0",
            "kind":"depends_on",
            "state":"declared"
        }));
    value["tasks"][0]["unknown_dependencies"] = serde_json::json!([]);

    let result: Value = serde_json::from_str(&critical_path(&value.to_string()).unwrap()).unwrap();
    assert_eq!(result["critical_path"]["state"], "partial");
    assert_eq!(
        result["critical_path"]["tasks"],
        serde_json::json!(["ozma-sdk-coherence:interface-intent:T2"])
    );
    assert_eq!(result["critical_path"]["unresolved_dependencies"], true);

    let mut dangling_source: Value = serde_json::from_str(&graph()).unwrap();
    dangling_source["edges"] = serde_json::json!([{
        "from":"missing:plan:T0",
        "to":"ozma-sdk-coherence:interface-intent:T2",
        "kind":"depends_on",
        "state":"declared"
    }]);
    let source_result: Value =
        serde_json::from_str(&critical_path(&dangling_source.to_string()).unwrap()).unwrap();
    assert_eq!(source_result["critical_path"]["state"], "partial");
    assert_eq!(
        source_result["critical_path"]["tasks"],
        serde_json::json!(["ozma-sdk-coherence:interface-intent:T2"])
    );
    assert_eq!(
        source_result["critical_path"]["unresolved_dependencies"],
        true
    );
}

#[test]
fn critical_path_refuses_duplicate_task_identities() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    let duplicate = value["tasks"][0].clone();
    value["tasks"].as_array_mut().unwrap().push(duplicate);
    let result: Value = serde_json::from_str(&critical_path(&value.to_string()).unwrap()).unwrap();
    assert_eq!(result["critical_path"]["state"], "unknown");
    assert!(result["critical_path"]["tasks"].is_null());
    assert!(result["critical_path"]["length"].is_null());
    assert!(result["critical_path"]["unresolved_dependencies"].is_null());
    assert_eq!(
        result["critical_path"]["reason"],
        "duplicate qualified task IDs prevent unambiguous ordering"
    );
}

#[test]
fn all_view_projections_refuse_invalid_declared_impact_edge() {
    for (state, from, to, expected) in [
        (
            "inferred",
            "ozma-sdk-coherence:interface-intent:T2",
            "ozagia:ozagia-ui-001:O2",
            "unsupported impact edge state",
        ),
        (
            "declared",
            "missing:plan:X",
            "ozagia:ozagia-ui-001:O2",
            "declared impact edge must reference tasks in the snapshot",
        ),
        (
            "unresolved",
            "ozma-sdk-coherence:interface-intent:T2",
            "ozagia:ozagia-ui-001:O2",
            "",
        ),
    ] {
        let mut value: Value = serde_json::from_str(&graph()).unwrap();
        value["edges"] = serde_json::json!([{
            "from":from,
            "to":to,
            "kind":"impacts",
            "state":state
        }]);
        let input = value.to_string();
        for result in [
            brief(&input, "ozma-sdk-coherence:interface-intent:T2"),
            impact(&input, "Svelte DOM bridge"),
            critical_path(&input),
        ] {
            if expected.is_empty() {
                assert!(result.is_ok());
            } else {
                assert_eq!(result.unwrap_err(), expected);
            }
        }
    }
}

#[test]
fn all_view_projections_refuse_duplicate_dependency_edge() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    let dependency = serde_json::json!({
        "from":"ozma-sdk-coherence:interface-intent:T2",
        "to":"ozma-sdk-coherence:interface-intent:T0",
        "kind":"depends_on",
        "state":"declared"
    });
    value["edges"] = serde_json::json!([dependency.clone(), dependency]);
    let input = value.to_string();
    assert_eq!(
        brief(&input, "ozma-sdk-coherence:interface-intent:T2").unwrap_err(),
        "duplicate dependency edge"
    );
    assert_eq!(
        impact(&input, "Svelte DOM bridge").unwrap_err(),
        "duplicate dependency edge"
    );
    assert_eq!(
        critical_path(&input).unwrap_err(),
        "duplicate dependency edge"
    );
}

#[test]
fn all_view_projections_refuse_unsupported_dependency_edge_state() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    value["edges"][0]["kind"] = Value::String("depends_on".to_owned());
    value["edges"][0]["state"] = Value::String("unverified".to_owned());
    let input = value.to_string();
    assert_eq!(
        brief(&input, "ozma-sdk-coherence:interface-intent:T2").unwrap_err(),
        "unsupported dependency edge state"
    );
    assert_eq!(
        impact(&input, "Svelte DOM bridge").unwrap_err(),
        "unsupported dependency edge state"
    );
    assert_eq!(
        critical_path(&input).unwrap_err(),
        "unsupported dependency edge state"
    );
}

#[test]
fn all_view_projections_refuse_contradictory_task_fields() {
    for (field, value) in [("plan", "other-plan"), ("local_id", "other-task")] {
        let mut graph_value: Value = serde_json::from_str(&graph()).unwrap();
        graph_value["tasks"][0][field] = Value::String(value.to_owned());
        let malformed = graph_value.to_string();
        assert_eq!(
            brief(&malformed, "ozma-sdk-coherence:interface-intent:T2").unwrap_err(),
            "task ID does not match project, plan, and local ID"
        );
        assert_eq!(
            impact(&malformed, "Svelte DOM bridge").unwrap_err(),
            "task ID does not match project, plan, and local ID"
        );
        assert_eq!(
            critical_path(&malformed).unwrap_err(),
            "task ID does not match project, plan, and local ID"
        );
    }
}

#[test]
fn rejects_bad_schema_and_unknown_brief_task() {
    let mut value: Value = serde_json::from_str(&graph()).unwrap();
    value["schema"] = serde_json::json!("wrong");
    assert!(brief(&value.to_string(), "x").is_err());
    assert_eq!(brief(&graph(), "absent").unwrap_err(), "unknown task");
}
