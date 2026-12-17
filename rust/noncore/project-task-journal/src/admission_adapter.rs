//! Offline B3 admission preflight over an existing authorized B1 queue view.
//!
//! This module never reads a graph, authenticates an approval, reserves a
//! host lease, writes the journal, or dispatches work. It validates caller
//! pins and produces one B2 atomic claim event; the caller must append that
//! exact event with the returned decision time before any effect is attempted.

use crate::qualified_adapter::{self, QualificationError};
use crate::{AdmissionEvidence, Event, SourceRevisionVector, TaskAddress};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};

pub const ADMISSION_EVIDENCE_SCHEMA: &str = "ozagia.project-task-admission-evidence.v1";

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AdmissionError {
    Qualification(QualificationError),
    InvalidApprovalReference,
    GraphChanged,
    SourceRevisionsChanged,
    StaleJournalRevision,
    BudgetUnknown,
    BudgetExceeded,
    CapacityUnknown,
    CapacityUnavailable,
    InvalidDecisionTime,
}

/// All live facts are explicit inputs so admission is deterministic and
/// offline. `*_ref` values are caller-supplied evidence identifiers; this
/// adapter cannot authenticate them or make them equivalent to G2 authority.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct AdmissionRequest {
    pub snapshot_digest: String,
    pub address: TaskAddress,
    pub source_revisions: SourceRevisionVector,
    pub current_source_revisions: SourceRevisionVector,
    pub expected_journal_revision: u64,
    pub current_journal_revision: u64,
    pub graph_export_sha256: String,
    pub operator_approval_ref: String,
    pub g2_approval_ref: String,
    pub budget_required: Option<u64>,
    pub budget_available: Option<u64>,
    pub budget_unit: String,
    pub capacity_required: Option<u64>,
    pub capacity_available: Option<u64>,
    pub capacity_unit: String,
    pub paths: Vec<String>,
    pub owner: String,
    pub generation: u64,
    pub expires_at: u64,
    pub decision_time: u64,
    pub idempotency: String,
    pub receipt: String,
}

/// Ready-to-append claim with the clock value used to evaluate expiry.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PreparedAdmission {
    pub event: Event,
    pub decision_time: u64,
}

/// Check admission pins against a caller-authorized `ozagia.portfolio-queue.v1`
/// projection and exact B1 graph-export bytes. Source and journal revisions
/// are checked here for stale preflight, then checked again under the B2
/// journal lock during `FileJournal::append`. Budget and capacity unknowns or
/// shortages fail closed. The result carries approval references and resource
/// facts in the same atomic claim record.
pub fn prepare_claim(
    queue_projection: &Value,
    graph_export: &[u8],
    request: AdmissionRequest,
) -> Result<PreparedAdmission, AdmissionError> {
    if request.operator_approval_ref.trim().is_empty()
        || request.operator_approval_ref.trim() != request.operator_approval_ref
        || request.operator_approval_ref.chars().any(char::is_control)
        || request.g2_approval_ref.trim().is_empty()
        || request.g2_approval_ref.trim() != request.g2_approval_ref
        || request.g2_approval_ref.chars().any(char::is_control)
    {
        return Err(AdmissionError::InvalidApprovalReference);
    }

    let actual_graph_digest = format!("{:x}", Sha256::digest(graph_export));
    if request.graph_export_sha256 != actual_graph_digest {
        return Err(AdmissionError::GraphChanged);
    }
    if request.source_revisions != request.current_source_revisions {
        return Err(AdmissionError::SourceRevisionsChanged);
    }
    if request.expected_journal_revision != request.current_journal_revision {
        return Err(AdmissionError::StaleJournalRevision);
    }
    if request.decision_time >= request.expires_at {
        return Err(AdmissionError::InvalidDecisionTime);
    }
    if request.budget_unit.trim().is_empty()
        || request.budget_unit.trim() != request.budget_unit
        || request.budget_unit.chars().any(char::is_control)
        || request.capacity_unit.trim().is_empty()
        || request.capacity_unit.trim() != request.capacity_unit
        || request.capacity_unit.chars().any(char::is_control)
    {
        return Err(AdmissionError::InvalidApprovalReference);
    }

    let budget_required = request
        .budget_required
        .ok_or(AdmissionError::BudgetUnknown)?;
    let budget_available = request
        .budget_available
        .ok_or(AdmissionError::BudgetUnknown)?;
    if budget_required > budget_available {
        return Err(AdmissionError::BudgetExceeded);
    }
    let capacity_required = request
        .capacity_required
        .ok_or(AdmissionError::CapacityUnknown)?;
    let capacity_available = request
        .capacity_available
        .ok_or(AdmissionError::CapacityUnknown)?;
    if capacity_required > capacity_available {
        return Err(AdmissionError::CapacityUnavailable);
    }

    let qualified = qualified_adapter::qualify_candidate(
        queue_projection,
        &request.snapshot_digest,
        request.address,
        request.source_revisions,
        request.expected_journal_revision,
    )
    .map_err(AdmissionError::Qualification)?;
    let mut event = qualified.claim_event(
        request.paths,
        request.owner,
        request.generation,
        request.expires_at,
        request.idempotency,
        request.receipt,
    );
    let Event::QualifiedClaim { admission, .. } = &mut event else {
        unreachable!("qualified adapter always constructs a qualified claim")
    };
    *admission = Some(AdmissionEvidence {
        schema: ADMISSION_EVIDENCE_SCHEMA.into(),
        operator_approval_ref: request.operator_approval_ref,
        g2_approval_ref: request.g2_approval_ref,
        graph_export_sha256: actual_graph_digest,
        readiness: qualified.readiness,
        budget_required,
        budget_available,
        budget_unit: request.budget_unit,
        capacity_required,
        capacity_available,
        capacity_unit: request.capacity_unit,
    });
    Ok(PreparedAdmission {
        event,
        decision_time: request.decision_time,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(unix)]
    use crate::FileJournal;
    use serde_json::json;
    #[cfg(unix)]
    use std::time::{SystemTime, UNIX_EPOCH};

    fn expected_error(name: &str) -> AdmissionError {
        match name {
            "graph_changed" => AdmissionError::GraphChanged,
            "source_revisions_changed" => AdmissionError::SourceRevisionsChanged,
            "stale_journal_revision" => AdmissionError::StaleJournalRevision,
            "budget_unknown" => AdmissionError::BudgetUnknown,
            "budget_exceeded" => AdmissionError::BudgetExceeded,
            "capacity_unknown" => AdmissionError::CapacityUnknown,
            "capacity_unavailable" => AdmissionError::CapacityUnavailable,
            "approval_missing" => AdmissionError::InvalidApprovalReference,
            "invalid_decision_time" => AdmissionError::InvalidDecisionTime,
            "stale_snapshot" => AdmissionError::Qualification(QualificationError::SnapshotMismatch),
            other => panic!("unhandled admission fixture case: {other}"),
        }
    }

    #[test]
    fn admission_fixture_pins_gates_and_fail_closed_outcomes() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/admission-preflight.v1.json")).unwrap();
        assert_eq!(
            fixture["schema"],
            "ozagia.project-task-admission-fixture.v1"
        );
        let queue = &fixture["queue"];
        let graph_export = fixture["graph_export"].as_str().unwrap().as_bytes();
        let graph_digest = format!("{:x}", Sha256::digest(graph_export));
        let base = &fixture["base_request"];

        for case in fixture["cases"].as_array().unwrap() {
            let name = case["name"].as_str().unwrap();
            let mut request_value = base.clone();
            request_value["graph_export_sha256"] = json!(graph_digest);
            if let Some(overrides) = case.get("overrides").and_then(Value::as_object) {
                for (key, value) in overrides {
                    request_value[key] = value.clone();
                }
            }
            let request: AdmissionRequest = serde_json::from_value(request_value).unwrap();
            let expected_task = request.address.task_id.clone();
            let result = prepare_claim(queue, graph_export, request);
            if case["expected"] == "prepared" {
                let prepared = result.unwrap();
                assert_eq!(
                    prepared.decision_time,
                    base["decision_time"].as_u64().unwrap()
                );
                let Event::QualifiedClaim {
                    admission: Some(evidence),
                    address,
                    snapshot_digest,
                    source_revisions,
                    revision,
                    generation,
                    ..
                } = prepared.event
                else {
                    panic!("preflight did not produce an evidence-bearing claim")
                };
                assert_eq!(address.task_id, expected_task);
                assert_eq!(snapshot_digest, queue["snapshot_digest"]);
                assert_eq!(source_revisions.len(), 2);
                assert_eq!(revision, 0);
                assert_eq!(generation, 7);
                assert_eq!(evidence.schema, ADMISSION_EVIDENCE_SCHEMA);
                assert_eq!(evidence.operator_approval_ref, "approval:operator:42");
                assert_eq!(evidence.g2_approval_ref, "approval:g2:17");
                assert_eq!(evidence.graph_export_sha256, graph_digest);
                assert_eq!(
                    evidence.readiness,
                    queue["candidates"]
                        .as_array()
                        .unwrap()
                        .iter()
                        .find(|row| row["id"] == address.task_id)
                        .unwrap()["readiness"]
                );
                assert_eq!(evidence.budget_required, 3);
                assert_eq!(evidence.budget_unit, "agent-minutes");
                assert_eq!(evidence.capacity_required, 1);
                assert_eq!(evidence.capacity_unit, "worker-slots");
            } else {
                assert_eq!(result.unwrap_err(), expected_error(name), "case {name}");
            }
        }
    }

    #[test]
    fn ordinary_b2_claim_keeps_its_pre_admission_wire_shape() {
        let queue: Value =
            serde_json::from_str(include_str!("../fixtures/qualified-candidate.v1.json")).unwrap();
        let queue = &queue["queue"];
        let address = TaskAddress {
            portfolio_id: "ozma".into(),
            project_id: "sdk".into(),
            plan_id: "bootstrap".into(),
            task_id: "A".into(),
        };
        let qualified = qualified_adapter::qualify_candidate(
            queue,
            "sha256:b3-fixture-snapshot-01",
            address,
            [
                ("ozagia-checkout".into(), "a1b2c3".into()),
                ("ozma-plan".into(), "e5afafa".into()),
            ]
            .into_iter()
            .collect(),
            0,
        )
        .unwrap();
        let value = serde_json::to_value(qualified.claim_event(
            vec!["src/lib.rs".into()],
            "worker-1",
            7,
            100,
            "claim-request-1",
            "claim-receipt-1",
        ))
        .unwrap();
        assert!(value.get("admission").is_none());
        assert_eq!(
            value,
            json!({
                "kind": "qualified_claim",
                "task": "{\"portfolio_id\":\"ozma\",\"project_id\":\"sdk\",\"plan_id\":\"bootstrap\",\"task_id\":\"A\"}",
                "address": {
                    "portfolio_id": "ozma",
                    "project_id": "sdk",
                    "plan_id": "bootstrap",
                    "task_id": "A"
                },
                "snapshot_digest": "sha256:b3-fixture-snapshot-01",
                "source_revisions": {
                    "ozagia-checkout": "a1b2c3",
                    "ozma-plan": "e5afafa"
                },
                "revision": 0,
                "paths": ["src/lib.rs"],
                "owner": "worker-1",
                "generation": 7,
                "expires_at": 100,
                "idempotency": "claim-request-1",
                "receipt": "claim-receipt-1"
            })
        );
        let replayed_event: Event = serde_json::from_value(value.clone()).unwrap();
        assert_eq!(serde_json::to_value(replayed_event).unwrap(), value);
    }

    #[cfg(unix)]
    #[test]
    fn admission_evidence_is_atomic_and_replays_with_claim_receipt() {
        use std::os::unix::fs::PermissionsExt;
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/admission-preflight.v1.json")).unwrap();
        let graph_export = fixture["graph_export"].as_str().unwrap().as_bytes();
        let mut request_value = fixture["base_request"].clone();
        request_value["graph_export_sha256"] = json!(format!("{:x}", Sha256::digest(graph_export)));
        let request: AdmissionRequest = serde_json::from_value(request_value).unwrap();
        let prepared = prepare_claim(&fixture["queue"], graph_export, request).unwrap();

        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let directory =
            std::env::temp_dir().join(format!("ozagia-admission-{}-{nonce}", std::process::id()));
        std::fs::create_dir(&directory).unwrap();
        std::fs::set_permissions(&directory, std::fs::Permissions::from_mode(0o700)).unwrap();
        let path = directory.join("journal.jsonl");
        let journal = FileJournal::new(&path);
        let first = journal
            .append(&prepared.event, prepared.decision_time)
            .unwrap();
        assert_eq!(first.receipt_id.as_deref(), Some("claim-receipt-1"));
        let replay = journal.replay().unwrap();
        assert_eq!(replay.events, vec![prepared.event.clone()]);
        let Event::QualifiedClaim {
            admission: Some(evidence),
            ..
        } = replay.events.first().unwrap()
        else {
            panic!("admission provenance missing after restart replay")
        };
        assert_eq!(evidence.operator_approval_ref, "approval:operator:42");
        assert_eq!(evidence.g2_approval_ref, "approval:g2:17");
        let retry = journal
            .append(&prepared.event, prepared.decision_time + 1)
            .unwrap();
        assert!(retry.duplicate);
        assert_eq!(retry.seq, first.seq);
        assert_eq!(retry.record_hash, first.record_hash);
        std::fs::remove_dir_all(directory).unwrap();
    }
}
