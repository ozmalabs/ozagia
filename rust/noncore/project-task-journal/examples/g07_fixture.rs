//! Test-only bridge. One fixed file in a fresh private fixture directory.
//! No caller-selected journal, grant, task, command, or member path.
use ozagia_project_task_journal::{
    admission_adapter::{
        prepare_claim, prepare_control, AdmissionError, AdmissionRequest, ControlRequest,
    },
    audit_reader, qualified_adapter, route_evidence, CoordinatorAction, Error, Event, FileJournal,
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fs, io};

const GRAPH: &str = "aeeb3c8b6f388fa63a784dee3480c050469a04803c33cc6012dab3ad9a8ab2e7";
const QUEUE: &str = "fb6a5769dc88d44f8dbf9900965842d5bfe2f37328ceb06a70db888e6415e5de";
const VECTOR: &str = "3fa2fa12130935ff208ce1bf184efc9a17191ec1ea5fc9849780a913413aabd9";
const SNAP: &str = "3eb5cd8c7d2353f6616b7cf831496b4b0b2ade84f44c01198a3c7efed22ddfb1";

fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

fn main() {
    let input: Value = serde_json::from_reader(io::stdin()).unwrap();
    let op = input["op"].as_str().unwrap();
    let journal = FileJournal::new("g07-fixture.jsonl");
    let mut state = journal.replay().unwrap();
    if op == "begin" {
        assert!(state.events.is_empty());
        let graph = input["graph"].as_str().unwrap().as_bytes();
        let queue = input["queue"].as_str().unwrap().as_bytes();
        assert_eq!(digest(graph), GRAPH);
        assert_eq!(digest(queue), QUEUE);
        let queue: Value = serde_json::from_slice(queue).unwrap();
        let mut req: AdmissionRequest = serde_json::from_value(input["request"].clone()).unwrap();
        assert_eq!(
            digest(&serde_json::to_vec(&req.source_revisions).unwrap()),
            VECTOR
        );
        assert_eq!(req.snapshot_digest, SNAP);
        assert_eq!(req.graph_export_sha256, GRAPH);
        assert_eq!(req.address.portfolio_id, "ozma");
        assert_eq!(req.address.project_id, "ozma-sdk");
        assert_eq!(req.address.plan_id, "meta");
        assert_eq!(req.address.task_id, "G07");
        assert!(req.operator_approval_ref.is_empty() && req.g2_approval_ref.is_empty());
        qualified_adapter::qualify_candidate(
            &queue,
            SNAP,
            req.address.clone(),
            req.source_revisions.clone(),
            0,
        )
        .unwrap();
        assert_eq!(
            prepare_claim(&queue, graph, req.clone()),
            Err(AdmissionError::InvalidApprovalReference)
        );
        // Exercise preflight only in the isolated fixture namespace. These
        // strings identify negative controls and have no issuer or authority.
        req.address.portfolio_id = "offline-fixture".into();
        req.operator_approval_ref = "fixture:operator-absent".into();
        req.g2_approval_ref = "fixture:g2-absent".into();
        assert_eq!(req.paths, ["consumer.json"]);
        let prepared = prepare_claim(&queue, graph, req.clone()).unwrap();
        journal
            .append(&prepared.event, prepared.decision_time)
            .unwrap();
        let mut stale = req.clone();
        stale.current_journal_revision += 1;
        assert_eq!(
            prepare_claim(&queue, graph, stale),
            Err(AdmissionError::StaleJournalRevision)
        );
        req.current_source_revisions.clear();
        assert_eq!(
            prepare_claim(&queue, graph, req),
            Err(AdmissionError::SourceRevisionsChanged)
        );
        state = journal.replay().unwrap();
    }
    let Event::QualifiedClaim {
        task,
        address,
        snapshot_digest,
        source_revisions,
        receipt,
        ..
    } = &state.events[0]
    else {
        panic!("missing fixture claim")
    };
    assert_eq!(address.portfolio_id, "offline-fixture");
    assert_eq!(address.task_id, "G07");
    assert_eq!(snapshot_digest, SNAP);
    assert_eq!(
        digest(&serde_json::to_vec(source_revisions).unwrap()),
        VECTOR
    );
    assert_eq!(
        receipt,
        &input["runner"].as_str().unwrap(),
        "runner changed"
    );
    let claim = &state.claims[task];
    let now = state.events.len() as u64 + 1;
    match op {
        "begin" => {
            let mut rival = state.events[0].clone();
            if let Event::QualifiedClaim {
                address,
                task,
                idempotency,
                owner,
                receipt,
                ..
            } = &mut rival
            {
                address.project_id = "ozma-sdk-coherence".into();
                *task = address.journal_key();
                *idempotency = "rival".into();
                *owner = "rival".into();
                *receipt = "rival".into();
            }
            assert_eq!(journal.append(&rival, now), Err(Error::Claimed));
        }
        "pause" | "verify-only" | "continue" | "revoke" => {
            let (action, directive) = match op {
                "pause" => (CoordinatorAction::Pause, None),
                "verify-only" => (CoordinatorAction::Steer, Some("verify-only".into())),
                "continue" => (CoordinatorAction::Resume, None),
                "revoke" => (CoordinatorAction::Revoke, None),
                _ => unreachable!(),
            };
            let event = prepare_control(
                &state,
                ControlRequest {
                    address: address.clone(),
                    snapshot_digest: SNAP.into(),
                    source_revisions: source_revisions.clone(),
                    expected_revision: 0,
                    action,
                    directive,
                    approval_ref: format!("fixture:{op}"),
                    idempotency: format!("control:{op}"),
                    receipt: format!("control:{op}"),
                },
            )
            .unwrap();
            journal.append(&event, now).unwrap();
        }
        "route" | "commit" => {
            if let Some(control) = state.coordinator.get(task) {
                assert_eq!(
                    control.status,
                    ozagia_project_task_journal::CoordinatorStatus::Active
                );
                if control.directive.is_some() {
                    assert_eq!(control.directive.as_deref(), Some("verify-only"));
                    assert_ne!(op, "commit", "verify-only directive");
                    assert!(matches!(
                        input["evidence"]["kind"].as_str(),
                        Some("finish" | "verdict")
                    ));
                }
            }
            assert!(
                !claim.cancelled && claim.expires_at > now && state.revisions[task] == 0,
                "fenced"
            );
            assert_eq!(input["cursor"], state.events.len());
            let records = state.route_outcomes.get(&(task.clone(), GRAPH.into()));
            let event = if op == "route" {
                let mut evidence = input["evidence"].clone();
                let kind = ["decision", "start", "finish", "verdict"][records.map_or(0, Vec::len)];
                assert_eq!(evidence["kind"], kind);
                let id = format!("fixture-{kind}");
                let identity = json!({
                    "schema":route_evidence::SCHEMA, "scope":GRAPH, "id":id,
                    "task_revision":SNAP, "attempt":"one", "phase":"fixture",
                    "route_id":"offline", "recorded_at":now
                });
                for (key, value) in identity.as_object().unwrap() {
                    evidence[key] = value.clone();
                }
                Event::RouteOutcomeEvidence {
                    task: task.clone(),
                    revision: 0,
                    attempt_id: "one".into(),
                    phase: "fixture".into(),
                    scope: GRAPH.into(),
                    event_id: id,
                    evidence: evidence.clone(),
                    receipt: digest(&serde_json::to_vec(&evidence).unwrap()),
                }
            } else {
                let rows = records.unwrap();
                assert_eq!(rows.len(), 4);
                assert_eq!(rows[3]["data"]["result"], "accepted");
                Event::Commit {
                    task: task.clone(),
                    revision: 0,
                    generation: claim.generation,
                    idempotency: "fixture-commit".into(),
                    receipt: state.receipts["fixture-verdict"].clone(),
                }
            };
            let result = journal.append(&event, now).unwrap();
            assert!(!result.duplicate, "duplicate transition");
        }
        "read" => (),
        _ => panic!("unknown operation"),
    }
    let state = journal.replay().unwrap();
    let bytes = fs::read(journal.path()).unwrap();
    let audit = audit_reader::read_bytes(&bytes).unwrap();
    assert_eq!(audit.cursor as usize, state.events.len());
    assert_eq!(audit.torn_bytes, 0);
    assert_eq!(audit.claims.len(), 1);
    let binding = &audit.claims[0];
    assert_eq!(&binding.task, task);
    assert_eq!(binding.address, json!(address));
    assert_eq!(binding.snapshot_digest, SNAP);
    assert_eq!(binding.source_revisions, json!(source_revisions));
    assert_eq!(binding.revision, 0);
    assert_eq!(binding.receipt, *receipt);
    assert_eq!(binding.paths, ["consumer.json"]);
    // The audit reader verifies the envelope of every event, but only
    // projects claims/routes. Compare the terminal commit at that same head.
    let last: Value =
        serde_json::from_str(std::str::from_utf8(&bytes).unwrap().lines().last().unwrap()).unwrap();
    assert_eq!(last["event"], json!(state.events.last().unwrap()));
    if state.revisions[task] == 1 {
        assert_eq!(last["event"]["kind"], "commit");
        assert_eq!(last["event"]["receipt"], audit.receipts["fixture-verdict"]);
    }
    let rows: Vec<_> = audit
        .route_events
        .iter()
        .map(|row| {
            assert_eq!(&row.task, task);
            assert_eq!(row.scope, GRAPH);
            assert_eq!(row.receipt, state.receipts[&row.event_id]);
            row.evidence.clone()
        })
        .collect();
    assert_eq!(
        state
            .route_outcomes
            .get(&(task.clone(), GRAPH.into()))
            .cloned()
            .unwrap_or_default(),
        rows
    );
    let projection = route_evidence::replay(&rows, GRAPH).unwrap();
    let attempt = projection.attempts.first();
    println!(
        "{}",
        json!({
            "cursor":audit.cursor, "head":audit.head_hash, "claim":state.events[0],
            "coordinator":state.coordinator.get(task),
            "rows":rows, "status":attempt.map(|a|&a.status),
            "cancelled":state.claims[task].cancelled, "revision":state.revisions[task],
            "commit":state.receipts.get("fixture-commit"),
            "verdict":audit.receipts.get("fixture-verdict")
        })
    );
}
