use ozagia_portfolio_queue::project;
use serde_json::{json, Value};

fn schedule_inputs(snapshot_digest: &str) -> ozagia_portfolio_queue::ScheduleInputs {
    ozagia_portfolio_queue::ScheduleInputs {
        schema: "ozagia.portfolio-schedule-input.v1".into(),
        snapshot_digest: snapshot_digest.into(),
        capacity: Some(2),
        budget_remaining: Some(6),
        budget_unit: "worker-steps".into(),
        task_costs: std::collections::BTreeMap::from([
            ("sdk:p:T3".into(), 4),
            ("ozagia:p:O1".into(), 2),
        ]),
    }
}

fn graph() -> Value {
    let mut graph = json!({
        "schema":"ozagia.portfolio.v1", "snapshot_digest":"graph-01",
        "members":[{"id":"sdk"}, {"id":"ozagia"}],
        "tasks":[
            {"id":"sdk:p:T2", "project":"sdk", "status":"Open", "readiness":"blocked", "blockers":["sdk:p:T1"]},
            {"id":"ozagia:p:O1", "project":"ozagia", "status":"Open", "readiness":"unblocked_unknown", "blockers":[]},
            {"id":"sdk:p:T0", "project":"sdk", "status":"Done", "readiness":"verified_done", "ci":{"state":"passed"}, "blockers":[]},
            {"id":"sdk:p:T1", "project":"sdk", "status":"Open", "readiness":"unknown", "blockers":[]},
            {"id":"sdk:p:T3", "project":"sdk", "status":"Open", "readiness":"unblocked_unknown", "blockers":[]},
            {"id":"sdk:p:DUP", "project":"sdk", "status":"Open", "readiness":"unblocked_unknown", "blockers":[]},
            {"id":"sdk:p:DUP", "project":"sdk", "status":"Open", "readiness":"blocked", "blockers":["unknown"]},
            {"id":"sdk:p:CONFLICT", "project":"sdk", "status":"Open", "readiness":"unblocked_unknown", "blockers":["dep"]},
            {"id":"sdk:p:DONE-MISMATCH", "project":"sdk", "status":"Done", "readiness":"unblocked_unknown", "blockers":[]},
            {"id":"sdk:p:OPEN-MISMATCH", "project":"sdk", "status":"Open", "readiness":"verified_done", "blockers":[]},
            {"id":"sdk:p:FAILED", "project":"sdk", "status":"Done", "readiness":"unknown", "ci":{"state":"failed"}, "blockers":[]},
            {"id":"sdk:p:CI-FAILED-OPEN", "project":"sdk", "status":"unblocked_unknown", "readiness":"unblocked_unknown", "ci":{"state":"failed"}, "blockers":[]},
            {"id":"sdk:p:FAILED-MISMATCH", "project":"sdk", "status":"Done", "readiness":"verified_done", "ci":{"state":"failed"}, "blockers":[]},
            {"id":"sdk:p:PASS", "project":"sdk", "status":"Complete", "readiness":"verified_done", "ci":{"state":"passed"}, "blockers":[]}
        ],
        "edges":[], "cycles":[], "counts":{}
    });
    for task in graph["tasks"].as_array_mut().unwrap() {
        task["source_revision_state"] = json!("current");
    }
    graph
}

#[test]
fn schedule_preview_uses_only_pinned_candidates_and_explicit_limits() {
    use ozagia_portfolio_queue::{project, schedule_preview};

    let queue = project(&graph().to_string()).unwrap();
    let preview = schedule_preview(&queue, schedule_inputs("graph-01")).unwrap();
    assert_eq!(preview.snapshot_digest, "graph-01");
    assert_eq!(
        preview
            .scheduled
            .iter()
            .map(|row| row.id.as_str())
            .collect::<Vec<_>>(),
        ["ozagia:p:O1", "sdk:p:T3"]
    );
    assert_eq!(preview.initial_capacity, Some(2));
    assert_eq!(preview.remaining_capacity, Some(0));
    assert_eq!(preview.initial_budget, Some(6));
    assert_eq!(preview.remaining_budget, Some(0));
    assert!(preview
        .deferred
        .iter()
        .any(|row| row.id == "sdk:p:T2" && row.reason == "blocked_by_dependencies"));
    assert!(!preview.scheduled.iter().any(|row| row.id == "sdk:p:T2"));

    let mut unknown_capacity = schedule_inputs("graph-01");
    unknown_capacity.capacity = None;
    let preview = schedule_preview(&queue, unknown_capacity).unwrap();
    assert!(preview.scheduled.is_empty());
    assert!(
        preview
            .deferred
            .iter()
            .filter(|row| row.reason == "unknown_capacity")
            .count()
            >= 2
    );

    let mut missing_cost = schedule_inputs("graph-01");
    missing_cost.task_costs.remove("sdk:p:T3");
    let preview = schedule_preview(&queue, missing_cost).unwrap();
    assert!(preview.scheduled.iter().all(|row| row.id != "sdk:p:T3"));
    assert!(preview
        .deferred
        .iter()
        .any(|row| row.id == "sdk:p:T3" && row.reason == "unknown_cost"));

    let mut unknown_budget = schedule_inputs("graph-01");
    unknown_budget.budget_remaining = None;
    let preview = schedule_preview(&queue, unknown_budget).unwrap();
    assert!(preview.scheduled.is_empty());
    assert!(
        preview
            .deferred
            .iter()
            .filter(|row| row.reason == "unknown_budget")
            .count()
            >= 2
    );
}

#[test]
fn schedule_preview_refuses_stale_snapshot_or_costs_for_non_candidates() {
    use ozagia_portfolio_queue::{project, schedule_preview};

    let queue = project(&graph().to_string()).unwrap();
    let mut inputs = schedule_inputs("another-snapshot");
    assert_eq!(
        schedule_preview(&queue, inputs).unwrap_err(),
        "invalid or mismatched schedule inputs"
    );

    inputs = schedule_inputs("graph-01");
    inputs.task_costs.insert("sdk:p:T2".into(), 1);
    assert_eq!(
        schedule_preview(&queue, inputs).unwrap_err(),
        "schedule cost references a non-candidate task"
    );
}

#[test]
fn additive_plan_coverage_fields_do_not_change_queue_projection() {
    let mut enriched = graph();
    enriched["members"][0]["plans"] = json!([{
        "id":"p", "path":"sdk-plan.md", "digest":"plan-digest",
        "task_count":0, "coverage_state":"no_tasks_recognized"
    }]);
    enriched["counts"]["plans_without_tasks"] = json!(1);
    let baseline = project(&graph().to_string()).unwrap();
    let covered = project(&enriched.to_string()).unwrap();

    assert_eq!(covered.snapshot_digest, baseline.snapshot_digest);
    assert_eq!(
        covered
            .candidates
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>(),
        baseline
            .candidates
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>()
    );
    assert_eq!(
        covered
            .blocked
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>(),
        baseline
            .blocked
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>()
    );
    assert_eq!(
        covered
            .unknown
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>(),
        baseline
            .unknown
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>()
    );
    assert_eq!(
        covered
            .verified_done
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>(),
        baseline
            .verified_done
            .iter()
            .map(|row| &row.id)
            .collect::<Vec<_>>()
    );
    assert_eq!(covered.ambiguous, baseline.ambiguous);
}

#[test]
fn queue_projection_is_stable_when_member_task_and_edge_order_changes() {
    let mut forward = graph();
    forward["edges"] = json!([
        {"from":"sdk:p:T2", "to":"sdk:p:T1", "kind":"depends_on", "state":"resolved"},
        {"from":"sdk:p:T3", "to":"sdk:p:T0", "kind":"depends_on", "state":"unresolved"}
    ]);
    forward["tasks"][1]["plan"] = json!("p");
    forward["tasks"][1]["local_id"] = json!("O1");

    let baseline = project(&forward.to_string()).unwrap();
    let mut permuted = forward.clone();
    permuted["members"].as_array_mut().unwrap().reverse();
    permuted["tasks"].as_array_mut().unwrap().reverse();
    permuted["edges"].as_array_mut().unwrap().reverse();
    let actual = project(&permuted.to_string()).unwrap();

    assert_eq!(
        serde_json::to_vec(&actual).unwrap(),
        serde_json::to_vec(&baseline).unwrap()
    );
}

#[test]
fn classifies_candidates_blockers_unknown_and_completed_without_upgrading_evidence() {
    let input = graph().to_string();
    let queue = project(&input).unwrap();
    assert_eq!(queue.schema, "ozagia.portfolio-queue.v1");
    assert_eq!(queue.snapshot_digest, "graph-01");
    assert_eq!(queue.scope, vec!["ozagia", "sdk"]);
    assert_eq!(
        queue
            .candidates
            .iter()
            .map(|row| row.id.as_str())
            .collect::<Vec<_>>(),
        vec!["ozagia:p:O1", "sdk:p:T1", "sdk:p:T3"]
    );
    assert_eq!(queue.candidates[1].readiness, "unknown");
    assert_eq!(queue.candidates[1].source_revision_state, "current");
    assert!(!queue
        .candidates
        .iter()
        .any(|row| row.id == "sdk:p:CI-FAILED-OPEN"));
    assert_eq!(queue.blocked[0].id, "sdk:p:T2");
    assert_eq!(queue.blocked[0].blockers, vec!["sdk:p:T1"]);
    assert_eq!(
        queue
            .unknown
            .iter()
            .map(|row| row.id.as_str())
            .collect::<Vec<_>>(),
        vec!["sdk:p:CI-FAILED-OPEN", "sdk:p:FAILED"]
    );
    assert_eq!(
        queue
            .verified_done
            .iter()
            .map(|row| row.id.as_str())
            .collect::<Vec<_>>(),
        vec!["sdk:p:PASS", "sdk:p:T0"]
    );
    assert_eq!(
        queue.ambiguous,
        vec![
            "sdk:p:CONFLICT",
            "sdk:p:DONE-MISMATCH",
            "sdk:p:DUP",
            "sdk:p:FAILED-MISMATCH",
            "sdk:p:OPEN-MISMATCH"
        ]
    );
}

#[test]
fn blocker_rows_must_match_resolved_and_unknown_dependencies() {
    let mut input = graph();
    input["tasks"][1]["plan"] = json!("p");
    input["tasks"][1]["local_id"] = json!("O1");
    input["tasks"][1]["readiness"] = json!("blocked");
    input["tasks"][1]["blockers"] = json!(["forged-prerequisite"]);

    let queue = project(&input.to_string()).unwrap();
    assert!(queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));
    assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(!queue.blocked.iter().any(|row| row.id == "ozagia:p:O1"));

    input["tasks"][1]["needs"] = json!(["missing"]);
    input["tasks"][1]["unknown_dependencies"] = json!(["missing"]);
    input["tasks"][1]["blockers"] = json!(["missing"]);
    let queue = project(&input.to_string()).unwrap();
    assert!(queue.blocked.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(!queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));

    input["tasks"][1]["blockers"] = json!([]);
    let queue = project(&input.to_string()).unwrap();
    assert!(queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));
}

#[test]
fn blocked_readiness_requires_at_least_one_dependency_blocker() {
    let mut input = graph();
    input["tasks"][1]["plan"] = json!("p");
    input["tasks"][1]["local_id"] = json!("O1");
    input["tasks"][1]["readiness"] = json!("blocked");
    input["tasks"][1]["blockers"] = json!([]);

    let queue = project(&input.to_string()).unwrap();
    assert!(queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));
    assert!(!queue.blocked.iter().any(|row| row.id == "ozagia:p:O1"));
}

#[test]
fn dependency_edges_must_match_the_declared_task_dependencies() {
    let mut input = graph();
    let task = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap();
    task["plan"] = json!("p");
    task["local_id"] = json!("O1");
    task["needs"] = json!(["missing"]);
    task["readiness"] = json!("unblocked_unknown");

    let queue = project(&input.to_string()).unwrap();

    assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));
}

#[test]
fn unsupported_dependency_edge_state_is_ambiguous_not_authoritative() {
    let mut input = graph();
    let candidate = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T3")
        .unwrap();
    candidate["plan"] = json!("p");
    candidate["local_id"] = json!("T3");
    candidate["needs"] = json!(["T0"]);
    input["edges"] = json!([{
        "from":"sdk:p:T3", "to":"sdk:p:T0", "kind":"depends_on", "state":"unverified"
    }]);

    let queue = project(&input.to_string()).unwrap();
    assert!(queue.ambiguous.iter().any(|id| id == "sdk:p:T3"));
    assert!(!queue.candidates.iter().any(|row| row.id == "sdk:p:T3"));
    assert!(!queue.verified_done.iter().any(|row| row.id == "sdk:p:T3"));
}

#[test]
fn candidates_require_verified_completed_prerequisites() {
    let mut input = graph();
    let candidate = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T3")
        .unwrap();
    candidate["plan"] = json!("p");
    candidate["local_id"] = json!("T3");
    candidate["needs"] = json!(["T0"]);
    let prerequisite = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T0")
        .unwrap();
    prerequisite["plan"] = json!("p");
    prerequisite["local_id"] = json!("T0");
    input["edges"] = json!([{
        "from":"sdk:p:T3", "to":"sdk:p:T0", "kind":"depends_on", "state":"declared"
    }]);

    let queue = project(&input.to_string()).unwrap();
    assert!(queue.candidates.iter().any(|row| row.id == "sdk:p:T3"));

    let mut malformed_prerequisite = input.clone();
    let prerequisite = malformed_prerequisite["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T0")
        .unwrap();
    prerequisite["plan"] = json!("other-plan");
    let queue = project(&malformed_prerequisite.to_string()).unwrap();
    assert!(!queue.candidates.iter().any(|row| row.id == "sdk:p:T3"));
    assert!(queue.ambiguous.iter().any(|id| id == "sdk:p:T3"));
    assert!(queue.ambiguous.iter().any(|id| id == "sdk:p:T0"));

    for status in ["Open", "doneish", "complete_pending"] {
        input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "sdk:p:T0")
            .unwrap()["status"] = json!(status);
        let queue = project(&input.to_string()).unwrap();
        assert!(
            !queue.candidates.iter().any(|row| row.id == "sdk:p:T3"),
            "{status}"
        );
        assert!(
            queue.ambiguous.iter().any(|id| id == "sdk:p:T3"),
            "{status}"
        );
    }
}
#[test]
fn repeated_establishing_dependency_edges_are_ambiguous() {
    let mut input = graph();
    let candidate = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T3")
        .unwrap();
    candidate["plan"] = json!("p");
    candidate["local_id"] = json!("T3");
    candidate["needs"] = json!(["T0"]);
    let edge = json!({
        "from":"sdk:p:T3", "to":"sdk:p:T0", "kind":"depends_on", "state":"declared"
    });
    input["edges"] = json!([edge.clone(), edge]);
    let queue = project(&input.to_string()).unwrap();
    assert!(queue.ambiguous.iter().any(|id| id == "sdk:p:T3"));
    assert!(!queue.candidates.iter().any(|row| row.id == "sdk:p:T3"));
    assert!(!queue.blocked.iter().any(|row| row.id == "sdk:p:T3"));
}

#[test]
fn unresolved_and_establishing_edge_for_same_pair_is_ambiguous() {
    let mut input = graph();
    let candidate = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T3")
        .unwrap();
    candidate["plan"] = json!("p");
    candidate["local_id"] = json!("T3");
    candidate["needs"] = json!(["T0"]);
    candidate["unknown_dependencies"] = json!(["T0"]);
    candidate["readiness"] = json!("blocked");
    candidate["blockers"] = json!(["sdk:p:T0", "T0"]);
    input["edges"] = json!([
        {"from":"sdk:p:T3", "to":"sdk:p:T0", "kind":"depends_on", "state":"declared"},
        {"from":"sdk:p:T3", "to":"sdk:p:T0", "kind":"depends_on", "state":"unresolved"}
    ]);
    let queue = project(&input.to_string()).unwrap();
    assert!(queue.ambiguous.iter().any(|id| id == "sdk:p:T3"));
    assert!(!queue.candidates.iter().any(|row| row.id == "sdk:p:T3"));
    assert!(!queue.blocked.iter().any(|row| row.id == "sdk:p:T3"));
}

#[test]
fn duplicate_dependency_declarations_are_ambiguous() {
    for field in ["needs", "unknown_dependencies"] {
        let mut input = graph();
        let task = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "sdk:p:T3")
            .unwrap();
        task["plan"] = json!("p");
        task["local_id"] = json!("T3");
        task["needs"] = json!(["missing"]);
        task["unknown_dependencies"] = json!(["missing"]);
        task[field] = json!(["missing", "missing"]);
        if field == "needs" {
            input["edges"] = json!([{
                "from":"sdk:p:T3", "to":"sdk:p:MISSING", "kind":"depends_on", "state":"unresolved"
            }]);
        }
        let queue = project(&input.to_string()).unwrap();
        assert!(queue.ambiguous.iter().any(|id| id == "sdk:p:T3"), "{field}");
        assert!(
            !queue.blocked.iter().any(|row| row.id == "sdk:p:T3"),
            "{field}"
        );
        assert!(
            !queue.candidates.iter().any(|row| row.id == "sdk:p:T3"),
            "{field}"
        );
    }
}

#[test]
fn declared_dependency_edges_require_unique_existing_targets() {
    for target in ["sdk:p:MISSING", "sdk:p:T0"] {
        let mut input = graph();
        let candidate = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "sdk:p:T3")
            .unwrap();
        candidate["plan"] = json!("p");
        candidate["local_id"] = json!("T3");
        candidate["needs"] = json!(["T0"]);
        input["edges"] = json!([{
            "from":"sdk:p:T3", "to":target, "kind":"depends_on", "state":"declared"
        }]);
        if target == "sdk:p:T0" {
            let duplicate = input["tasks"]
                .as_array()
                .unwrap()
                .iter()
                .find(|task| task["id"] == target)
                .unwrap()
                .clone();
            input["tasks"].as_array_mut().unwrap().push(duplicate);
        }
        let queue = project(&input.to_string()).unwrap();
        assert!(
            queue.ambiguous.iter().any(|id| id == "sdk:p:T3"),
            "{target}"
        );
        assert!(
            !queue.candidates.iter().any(|row| row.id == "sdk:p:T3"),
            "{target}"
        );
        assert!(
            !queue.blocked.iter().any(|row| row.id == "sdk:p:T3"),
            "{target}"
        );
    }
}

#[test]
fn unknown_status_is_case_and_whitespace_insensitive() {
    for status in ["UNKNOWN", " unknown ", "\tUnKnOwN\n"] {
        let mut input = graph();
        let task = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "ozagia:p:O1")
            .unwrap();
        task["status"] = json!(status);
        let queue = project(&input.to_string()).unwrap();
        assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
        assert!(queue.unknown.iter().any(|row| row.id == "ozagia:p:O1"));
    }
}

#[test]
fn non_success_terminal_status_cannot_be_classified_verified_done() {
    for status in [
        "Cancelled",
        "Failed",
        "Rejected",
        "Abandoned",
        "Skipped",
        "Superseded",
    ] {
        let mut input = graph();
        let task = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "ozagia:p:O1")
            .unwrap();
        task["status"] = json!(status);
        task["readiness"] = json!("verified_done");
        task["ci"]["state"] = json!("passed");

        let queue = project(&input.to_string()).unwrap();
        assert!(
            queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"),
            "{status}"
        );
        assert!(
            !queue
                .verified_done
                .iter()
                .any(|row| row.id == "ozagia:p:O1"),
            "{status}"
        );
    }

    let mut input = graph();
    let task = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap();
    task["status"] = json!("Completed after review");
    task["readiness"] = json!("verified_done");
    task["ci"]["state"] = json!("passed");
    let queue = project(&input.to_string()).unwrap();
    assert!(queue
        .verified_done
        .iter()
        .any(|row| row.id == "ozagia:p:O1"));
}

#[test]
fn terminal_status_like_words_are_ambiguous_not_completion_evidence() {
    for status in ["doneish", "complete_pending", "failed-fast", "skipped-work"] {
        let mut input = graph();
        let task = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "ozagia:p:O1")
            .unwrap();
        task["status"] = json!(status);
        task["readiness"] = json!("verified_done");
        task["ci"]["state"] = json!("passed");
        let queue = project(&input.to_string()).unwrap();
        assert!(
            queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"),
            "{status}"
        );
        assert!(!queue
            .verified_done
            .iter()
            .any(|row| row.id == "ozagia:p:O1"));
        assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    }
}

#[test]
fn terminal_statuses_are_never_candidates() {
    for status in [
        "Done by reviewer",
        "Complete",
        "Cancelled",
        "Canceled",
        "Failed",
        "Rejected",
        "Abandoned",
        "Skipped",
        "Superseded",
    ] {
        let mut input = graph();
        let task = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "ozagia:p:O1")
            .unwrap();
        task["status"] = json!(status);
        task["readiness"] = json!("unknown");
        let queue = project(&input.to_string()).unwrap();
        assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    }

    let queue = project(&graph().to_string()).unwrap();
    assert!(queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
}

#[test]
fn stale_ci_is_unknown_not_a_candidate() {
    let mut input = graph();
    let task = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap();
    task["readiness"] = json!("unblocked_unknown");
    task["ci"]["state"] = json!("stale");
    let queue = project(&input.to_string()).unwrap();
    assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    let row = queue
        .unknown
        .iter()
        .find(|row| row.id == "ozagia:p:O1")
        .unwrap();
    assert_eq!(row.readiness, "unknown");
}

#[test]
fn unsupported_ci_states_are_ambiguous_not_candidates() {
    for state in ["queued", "running", "cancelled", "PASS"] {
        let mut input = graph();
        let task = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "ozagia:p:O1")
            .unwrap();
        task["ci"]["state"] = json!(state);
        let queue = project(&input.to_string()).unwrap();
        assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
        assert!(!queue.unknown.iter().any(|row| row.id == "ozagia:p:O1"));
        assert!(queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));
    }
}

#[test]
fn unresolved_dependencies_must_be_visible_blockers() {
    let mut input = graph();
    let task = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap();
    task["plan"] = json!("p");
    task["local_id"] = json!("O1");
    task["needs"] = json!(["missing-task"]);
    task["unknown_dependencies"] = json!(["missing-task"]);

    let queue = project(&input.to_string()).unwrap();
    assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(!queue.unknown.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));

    let task = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap();
    task["readiness"] = json!("blocked");
    task["blockers"] = json!(["missing-task"]);
    let queue = project(&input.to_string()).unwrap();
    assert!(queue.blocked.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(!queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));

    let task = input["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap();
    task["blockers"] = json!(["unrelated"]);
    let queue = project(&input.to_string()).unwrap();
    assert!(queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"));
}

#[test]
fn absent_or_unpinned_source_tasks_are_unknown_not_candidates() {
    let mut input = graph();
    let tasks = input["tasks"].as_array_mut().unwrap();
    tasks
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap()
        .as_object_mut()
        .unwrap()
        .remove("source_revision_state");

    tasks
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T0")
        .unwrap()["source_revision_state"] = json!("unpinned");
    tasks
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T3")
        .unwrap()["source_revision_state"] = json!("partial");

    let queue = project(&input.to_string()).unwrap();
    assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    assert_eq!(
        queue
            .unknown
            .iter()
            .find(|row| row.id == "ozagia:p:O1")
            .unwrap()
            .source_revision_state,
        "unpinned"
    );
    assert!(queue.unknown.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(!queue.verified_done.iter().any(|row| row.id == "sdk:p:T0"));
    assert_eq!(
        queue
            .unknown
            .iter()
            .find(|row| row.id == "sdk:p:T0")
            .unwrap()
            .source_revision_state,
        "unpinned"
    );
    assert!(queue.unknown.iter().any(|row| row.id == "sdk:p:T0"));
    assert!(!queue.candidates.iter().any(|row| row.id == "sdk:p:T3"));
    assert_eq!(
        queue
            .unknown
            .iter()
            .find(|row| row.id == "sdk:p:T3")
            .unwrap()
            .source_revision_state,
        "partial"
    );
    assert!(queue.unknown.iter().any(|row| row.id == "sdk:p:T3"));
}

#[test]
fn active_status_rows_are_not_unclaimed_candidates() {
    for status in [
        "In Progress",
        "in-progress",
        "in_progress",
        "Running",
        "Claimed",
        "Implemented",
        "Implemented · config signatures",
        "Active · worker owns task",
        "Active / worker owns task",
        "Claimed: awaiting result",
        "Running (worker owns task)",
        "Started by another worker",
    ] {
        let mut input = graph();
        input["tasks"][1]["status"] = json!(status);
        let queue = project(&input.to_string()).unwrap();
        assert!(
            !queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"),
            "{status}"
        );
        assert!(
            queue.unknown.iter().any(|row| row.id == "ozagia:p:O1"),
            "{status}"
        );
        assert!(
            !queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"),
            "{status}"
        );
    }
}

#[test]
fn dirty_or_stale_source_tasks_are_never_candidates_or_verified() {
    let mut input = graph();
    let tasks = input["tasks"].as_array_mut().unwrap();
    tasks
        .iter_mut()
        .find(|task| task["id"] == "ozagia:p:O1")
        .unwrap()["source_revision_state"] = json!("dirty");
    tasks
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T0")
        .unwrap()["source_revision_state"] = json!("stale");
    tasks
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T3")
        .unwrap()["source_revision_state"] = json!("partial");

    let queue = project(&input.to_string()).unwrap();
    assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
    assert_eq!(
        queue
            .unknown
            .iter()
            .find(|row| row.id == "ozagia:p:O1")
            .unwrap()
            .source_revision_state,
        "dirty"
    );
    assert!(queue.unknown.iter().any(|row| row.id == "ozagia:p:O1"));
    assert!(!queue.verified_done.iter().any(|row| row.id == "sdk:p:T0"));
    assert_eq!(
        queue
            .unknown
            .iter()
            .find(|row| row.id == "sdk:p:T0")
            .unwrap()
            .source_revision_state,
        "stale"
    );
    assert!(queue.unknown.iter().any(|row| row.id == "sdk:p:T0"));
    assert!(!queue.candidates.iter().any(|row| row.id == "sdk:p:T3"));
    assert_eq!(
        queue
            .unknown
            .iter()
            .find(|row| row.id == "sdk:p:T3")
            .unwrap()
            .source_revision_state,
        "partial"
    );
    assert!(queue.unknown.iter().any(|row| row.id == "sdk:p:T3"));
}
#[test]
fn qualified_identity_mismatch_is_not_a_queue_candidate() {
    for (field, value) in [("plan", "wrong-plan"), ("local_id", "wrong-task")] {
        let mut input = graph();
        input["tasks"][0]["plan"] = json!("p");
        input["tasks"][0]["local_id"] = json!("T2");
        input["tasks"][0][field] = json!(value);
        let queue = project(&input.to_string()).unwrap();
        assert!(queue.candidates.iter().all(|task| task.id != "sdk:p:T2"));
        assert!(queue.ambiguous.contains(&"sdk:p:T2".to_owned()));
    }

    for field in ["plan", "local_id"] {
        let mut input = graph();
        input["tasks"][0]["plan"] = json!("p");
        input["tasks"][0]["local_id"] = json!("T2");
        input["tasks"][0].as_object_mut().unwrap().remove(field);
        let queue = project(&input.to_string()).unwrap();
        assert!(queue.candidates.iter().all(|task| task.id != "sdk:p:T2"));
        assert!(queue.ambiguous.contains(&"sdk:p:T2".to_owned()));
    }
}

#[test]
fn qualified_identity_components_cannot_be_empty_or_contain_delimiters() {
    for (component, value) in [
        ("plan", ""),
        ("plan", " "),
        ("plan", " p"),
        ("plan", "p "),
        ("plan", "p:shadow"),
        ("local_id", ""),
        ("local_id", " "),
        ("local_id", " T"),
        ("local_id", "T "),
        ("local_id", "T:shadow"),
    ] {
        let mut input = graph();
        let task = input["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "ozagia:p:O1")
            .unwrap();
        task["plan"] = json!("p");
        task["local_id"] = json!("O1");
        task[component] = json!(value);
        let queue = project(&input.to_string()).unwrap();
        assert!(
            queue.ambiguous.iter().any(|id| id == "ozagia:p:O1"),
            "{component}={value:?}"
        );
        assert!(!queue.candidates.iter().any(|row| row.id == "ozagia:p:O1"));
        assert!(!queue
            .verified_done
            .iter()
            .any(|row| row.id == "ozagia:p:O1"));
    }
}

#[test]
fn stable_across_input_order_and_rejects_invalid_scope_or_duplicate_ids() {
    let mut input = graph();
    let first = project(&input.to_string()).unwrap();
    input["tasks"].as_array_mut().unwrap().reverse();
    assert_eq!(
        serde_json::to_value(first).unwrap(),
        serde_json::to_value(project(&input.to_string()).unwrap()).unwrap()
    );

    input["tasks"][0]["project"] = json!("hidden");
    assert!(project(&input.to_string()).is_err());
    input = graph();
    input["tasks"][0] = input["tasks"][1].clone();
    assert_eq!(
        project(&input.to_string()).unwrap().ambiguous,
        vec![
            "ozagia:p:O1",
            "sdk:p:CONFLICT",
            "sdk:p:DONE-MISMATCH",
            "sdk:p:DUP",
            "sdk:p:FAILED-MISMATCH",
            "sdk:p:OPEN-MISMATCH"
        ]
    );
}
