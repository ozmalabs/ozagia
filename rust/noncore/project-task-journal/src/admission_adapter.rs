//! Offline B3 admission preflight over an existing authorized B1 queue view.
//!
//! This module never reads a graph, authenticates an approval, reserves a
//! host lease, writes the journal, or dispatches work. It validates caller
//! pins and produces one B2 atomic claim event; the caller must append that
//! exact event with the returned decision time before any effect is attempted.

use crate::qualified_adapter::{self, QualificationError};
use crate::{
    AdmissionEvidence, CoordinatorAction, CoordinatorStatus, Event, SourceRevisionVector, State,
    TaskAddress,
};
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

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ControlError {
    StaleRevision,
    StaleSnapshot,
    Fenced,
    InvalidTransition,
    InvalidDirective,
    InvalidProvenance,
    IdempotencyConflict,
}

/// Read-only input to a durable per-task coordinator control transition.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ControlRequest {
    pub address: TaskAddress,
    pub snapshot_digest: String,
    pub source_revisions: SourceRevisionVector,
    pub expected_revision: u64,
    pub action: CoordinatorAction,
    pub directive: Option<String>,
    pub approval_ref: String,
    pub idempotency: String,
    pub receipt: String,
}

/// Prepare a pause, steer, resume, or revoke against the latest replayed B2
/// state. The event carries the state-derived next epoch and is checked again
/// under the journal lock by `FileJournal::append`. Exact retries return the
/// original event so a lost reply cannot advance the epoch twice.
pub fn prepare_control(state: &State, request: ControlRequest) -> Result<Event, ControlError> {
    if request.approval_ref.trim().is_empty()
        || request.approval_ref.trim() != request.approval_ref
        || request.approval_ref.chars().any(char::is_control)
        || request.idempotency.trim().is_empty()
        || request.idempotency.trim() != request.idempotency
        || request.idempotency.chars().any(char::is_control)
        || request.receipt.trim().is_empty()
        || request.receipt.trim() != request.receipt
        || request.receipt.chars().any(char::is_control)
    {
        return Err(ControlError::InvalidProvenance);
    }
    if request.snapshot_digest.trim().is_empty()
        || request.snapshot_digest.trim() != request.snapshot_digest
        || request.snapshot_digest.chars().any(char::is_control)
        || request.source_revisions.is_empty()
        || request.source_revisions.iter().any(|(source, revision)| {
            source.trim().is_empty()
                || source.trim() != source
                || revision.trim().is_empty()
                || revision.trim() != revision
                || source.chars().any(char::is_control)
                || revision.chars().any(char::is_control)
        })
    {
        return Err(ControlError::InvalidProvenance);
    }
    if [
        &request.address.portfolio_id,
        &request.address.project_id,
        &request.address.plan_id,
        &request.address.task_id,
    ]
    .iter()
    .any(|part| {
        part.trim().is_empty() || part.trim() != part.as_str() || part.chars().any(char::is_control)
    }) {
        return Err(ControlError::InvalidProvenance);
    }
    let task = request.address.journal_key();
    if let Some(previous) = state.events.iter().find(|event| {
        matches!(event, Event::CoordinatorControl { idempotency, .. } if idempotency == &request.idempotency)
    }) {
        let same = matches!(
            previous,
            Event::CoordinatorControl {
                task: previous_task,
                address,
                snapshot_digest,
                source_revisions,
                expected_revision,
                action,
                directive,
                approval_ref,
                receipt,
                ..
            } if previous_task == &task
                && address == &request.address
                && snapshot_digest == &request.snapshot_digest
                && source_revisions == &request.source_revisions
                && expected_revision == &request.expected_revision
                && action == &request.action
                && directive == &request.directive
                && approval_ref == &request.approval_ref
                && receipt == &request.receipt
        );
        return if same {
            Ok(previous.clone())
        } else {
            Err(ControlError::IdempotencyConflict)
        };
    }
    if state.revisions.get(&task).copied().unwrap_or(0) != request.expected_revision {
        return Err(ControlError::StaleRevision);
    }
    let current = state.coordinator.get(&task);
    let status = current.map_or(CoordinatorStatus::Active, |value| value.status);
    match request.action {
        CoordinatorAction::Pause if status == CoordinatorStatus::Active => {
            if request.directive.is_some() {
                return Err(ControlError::InvalidDirective);
            }
        }
        CoordinatorAction::Steer if status == CoordinatorStatus::Paused => {
            let directive = request
                .directive
                .as_deref()
                .ok_or(ControlError::InvalidDirective)?;
            if directive.trim().is_empty()
                || directive.trim() != directive
                || directive.chars().any(char::is_control)
                || directive.len() > 4096
            {
                return Err(ControlError::InvalidDirective);
            }
        }
        CoordinatorAction::Resume if status == CoordinatorStatus::Paused => {
            if request.directive.is_some() {
                return Err(ControlError::InvalidDirective);
            }
        }
        CoordinatorAction::Revoke if status != CoordinatorStatus::Revoked => {
            if request.directive.is_some() {
                return Err(ControlError::InvalidDirective);
            }
        }
        _ => return Err(ControlError::InvalidTransition),
    }
    if !matches!(
        request.action,
        CoordinatorAction::Pause | CoordinatorAction::Revoke
    ) {
        if let Some(current) = current {
            if current.snapshot_digest != request.snapshot_digest
                || current.source_revisions != request.source_revisions
            {
                return Err(ControlError::StaleSnapshot);
            }
        }
    }
    let expected_epoch = current.map_or(0, |value| value.epoch);
    let epoch = expected_epoch.checked_add(1).ok_or(ControlError::Fenced)?;
    Ok(Event::CoordinatorControl {
        task,
        address: request.address,
        snapshot_digest: request.snapshot_digest,
        source_revisions: request.source_revisions,
        expected_revision: request.expected_revision,
        expected_epoch,
        epoch,
        action: request.action,
        directive: request.directive,
        approval_ref: request.approval_ref,
        idempotency: request.idempotency,
        receipt: request.receipt,
    })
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
        authority_scope_sha256: None,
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
                        .find(|row| {
                            row["id"]
                                == format!(
                                    "{}:{}:{}",
                                    address.project_id, address.plan_id, address.task_id
                                )
                        })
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
    fn pause_steer_resume_revoke_are_durable_and_epoch_fenced() {
        use crate::{Error, FileJournal};
        use std::os::unix::fs::PermissionsExt;
        use std::time::{SystemTime, UNIX_EPOCH};

        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/admission-preflight.v1.json")).unwrap();
        let control_fixture: Value =
            serde_json::from_str(include_str!("../fixtures/coordinator-control.v1.json")).unwrap();
        assert_eq!(
            control_fixture["schema"],
            "ozagia.project-task-coordinator-control.v1"
        );
        let transitions = control_fixture["transitions"].as_array().unwrap();
        assert_eq!(transitions.len(), 4);
        assert_eq!(control_fixture["initial_epoch"], 0);
        assert_eq!(
            control_fixture["fencing"]["stale_snapshot_safety_controls"],
            json!(["pause", "revoke"])
        );
        assert_eq!(control_fixture["independent_work_while_blocked"], true);
        let queue = fixture["queue"].clone();
        let graph_export = fixture["graph_export"].as_str().unwrap().as_bytes();
        let mut request_value = fixture["base_request"].clone();
        request_value["graph_export_sha256"] = json!(format!("{:x}", Sha256::digest(graph_export)));
        let request: AdmissionRequest = serde_json::from_value(request_value).unwrap();
        let prepared = prepare_claim(&queue, graph_export, request.clone()).unwrap();

        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let directory =
            std::env::temp_dir().join(format!("ozagia-coordinator-{}-{nonce}", std::process::id()));
        std::fs::create_dir(&directory).unwrap();
        std::fs::set_permissions(&directory, std::fs::Permissions::from_mode(0o700)).unwrap();
        let journal = FileJournal::new(directory.join("journal.jsonl"));
        journal
            .append(&prepared.event, prepared.decision_time)
            .unwrap();

        let control_request = |action, directive, idempotency: &str| ControlRequest {
            address: request.address.clone(),
            snapshot_digest: request.snapshot_digest.clone(),
            source_revisions: request.source_revisions.clone(),
            expected_revision: 0,
            action,
            directive,
            approval_ref: "approval:operator:42".into(),
            idempotency: idempotency.into(),
            receipt: format!("receipt:{idempotency}"),
        };
        let mut state = journal.replay().unwrap();
        let pause_request = control_request(CoordinatorAction::Pause, None, "pause-1");
        let pause = prepare_control(&state, pause_request.clone()).unwrap();
        assert_eq!(
            serde_json::to_value(&pause).unwrap()["action"],
            transitions[0]["action"]
        );
        assert_eq!(
            serde_json::to_value(&pause).unwrap()["expected_epoch"],
            transitions[0]["expected_epoch"]
        );
        let pause_receipt = journal.append(&pause, 6).unwrap();
        let retry_pause = prepare_control(&state, pause_request).unwrap();
        assert_eq!(retry_pause, pause);
        let retry_receipt = journal.append(&retry_pause, 9).unwrap();
        assert!(retry_receipt.duplicate);
        assert_eq!(retry_receipt.seq, pause_receipt.seq);
        state = journal.replay().unwrap();
        let task = request.address.journal_key();
        assert_eq!(state.coordinator[&task].status, CoordinatorStatus::Paused);
        assert_eq!(state.coordinator[&task].epoch, transitions[0]["epoch"]);
        assert!(!state.claims[&task].cancelled);
        assert_eq!(transitions[0]["blocks_new_claims"], true);
        assert_eq!(transitions[0]["cancels_current_claim"], false);

        journal
            .append(
                &Event::Cancel {
                    task: task.clone(),
                    generation: 7,
                },
                10,
            )
            .unwrap();
        let mut replacement = request.clone();
        replacement.generation = 8;
        replacement.paths = vec!["src/other.rs".into()];
        replacement.idempotency = "claim-request-2".into();
        replacement.receipt = "claim-receipt-2".into();
        replacement.decision_time = 11;
        let blocked_claim = prepare_claim(&queue, graph_export, replacement.clone()).unwrap();
        assert_eq!(
            journal.append(&blocked_claim.event, blocked_claim.decision_time),
            Err(Error::Paused)
        );
        let mut independent = request.clone();
        independent.address.task_id = "B".into();
        independent.paths = vec!["tests/consumer.rs".into()];
        independent.owner = "worker-independent".into();
        independent.generation = 1;
        independent.idempotency = "claim-independent".into();
        independent.receipt = "claim-independent-receipt".into();
        independent.decision_time = 11;
        let independent_claim = prepare_claim(&queue, graph_export, independent).unwrap();
        journal
            .append(&independent_claim.event, independent_claim.decision_time)
            .expect("pause is scoped to task A; independent task B may proceed");

        state = journal.replay().unwrap();
        let task_b = TaskAddress {
            task_id: "B".into(),
            ..request.address.clone()
        }
        .journal_key();
        assert!(!state.claims[&task_b].cancelled);
        let steer = prepare_control(
            &state,
            control_request(
                CoordinatorAction::Steer,
                Some("run the independent consumer checks".into()),
                "steer-1",
            ),
        )
        .unwrap();
        assert_eq!(
            serde_json::to_value(&steer).unwrap()["action"],
            transitions[1]["action"]
        );
        journal.append(&steer, 12).unwrap();
        state = journal.replay().unwrap();
        let resume = prepare_control(
            &state,
            control_request(CoordinatorAction::Resume, None, "resume-1"),
        )
        .unwrap();
        assert_eq!(
            serde_json::to_value(&resume).unwrap()["action"],
            transitions[2]["action"]
        );
        journal.append(&resume, 13).unwrap();
        state = journal.replay().unwrap();
        assert_eq!(state.coordinator[&task].status, CoordinatorStatus::Active);
        assert_eq!(state.coordinator[&task].epoch, transitions[2]["epoch"]);
        assert_eq!(transitions[2]["directive_retained_on_resume"], true);
        assert_eq!(
            state.coordinator[&task].directive.as_deref(),
            Some("run the independent consumer checks")
        );
        assert_eq!(
            journal.append(&blocked_claim.event, blocked_claim.decision_time),
            Err(Error::Fenced)
        );
        replacement.decision_time = 13;
        let resumed = prepare_claim(&queue, graph_export, replacement).unwrap();
        journal
            .append(&resumed.event, resumed.decision_time)
            .unwrap();

        state = journal.replay().unwrap();
        let mut revoke_request = control_request(CoordinatorAction::Revoke, None, "revoke-1");
        revoke_request.snapshot_digest = "sha256:refreshed-view".into();
        assert_ne!(
            revoke_request.snapshot_digest,
            state.coordinator[&task].snapshot_digest
        );
        let revoke = prepare_control(&state, revoke_request).unwrap();
        assert_eq!(
            serde_json::to_value(&revoke).unwrap()["action"],
            transitions[3]["action"]
        );
        let revoked = journal.append(&revoke, 14).unwrap();
        state = journal.replay().unwrap();
        assert_eq!(state.coordinator[&task].status, CoordinatorStatus::Revoked);
        assert_eq!(state.coordinator[&task].epoch, transitions[3]["epoch"]);
        assert_eq!(transitions[3]["cancels_current_claim"], true);
        assert_eq!(transitions[3]["terminal"], true);
        assert!(state.claims[&task].cancelled);
        assert!(!state.claims[&task_b].cancelled);
        let old_commit = Event::Commit {
            task: task.clone(),
            revision: 0,
            generation: 8,
            idempotency: "commit-after-revoke".into(),
            receipt: "commit-receipt".into(),
        };
        assert_eq!(journal.append(&old_commit, 15), Err(Error::Cancelled));
        let denied = prepare_control(
            &state,
            control_request(CoordinatorAction::Resume, None, "resume-after-revoke"),
        );
        assert_eq!(denied, Err(ControlError::InvalidTransition));

        let mut stale_epoch = pause;
        if let Event::CoordinatorControl {
            idempotency,
            receipt,
            ..
        } = &mut stale_epoch
        {
            *idempotency = "new-key-stale-epoch".into();
            *receipt = "new-receipt-stale-epoch".into();
        }
        assert_eq!(journal.append(&stale_epoch, 16), Err(Error::Fenced));
        // Read the same durable prefix independently after revocation and rejected writes.
        let path = directory.join("journal.jsonl");
        let bytes = std::fs::read(&path).unwrap();
        let audit = crate::audit_reader::read_bytes(&bytes).unwrap();
        let recovered = FileJournal::new(&path).replay().unwrap();
        assert_eq!(audit.cursor, revoked.seq);
        assert_eq!(audit.cursor as usize, recovered.events.len());
        assert_eq!(
            audit.head_hash.as_deref(),
            Some(revoked.record_hash.as_str())
        );
        assert_eq!(audit.torn_bytes, 0);
        assert_eq!(audit.claims.len(), 3);
        assert_eq!(audit.claims[1].task, task_b);
        assert_eq!(audit.claims[2].task, task);
        assert_eq!(audit.claims[2].generation, 8);
        assert!(recovered.claims[&task].cancelled);
        assert!(!recovered.claims[&task_b].cancelled);
        assert_eq!(std::fs::read(&path).unwrap(), bytes);
        std::fs::remove_dir_all(directory).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn lost_control_reply_reconciles_even_after_task_revision_advances() {
        use crate::FileJournal;
        use std::os::unix::fs::PermissionsExt;
        use std::time::{SystemTime, UNIX_EPOCH};

        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/admission-preflight.v1.json")).unwrap();
        let graph_export = fixture["graph_export"].as_str().unwrap().as_bytes();
        let mut request_value = fixture["base_request"].clone();
        request_value["graph_export_sha256"] = json!(format!("{:x}", Sha256::digest(graph_export)));
        let request: AdmissionRequest = serde_json::from_value(request_value).unwrap();
        let prepared = prepare_claim(&fixture["queue"], graph_export, request.clone()).unwrap();

        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "ozagia-control-reconcile-{}-{nonce}",
            std::process::id()
        ));
        std::fs::create_dir(&directory).unwrap();
        std::fs::set_permissions(&directory, std::fs::Permissions::from_mode(0o700)).unwrap();
        let journal = FileJournal::new(directory.join("journal.jsonl"));
        journal
            .append(&prepared.event, prepared.decision_time)
            .unwrap();
        let address = request.address.clone();
        let pause_request = ControlRequest {
            address: address.clone(),
            snapshot_digest: request.snapshot_digest.clone(),
            source_revisions: request.source_revisions.clone(),
            expected_revision: 0,
            action: CoordinatorAction::Pause,
            directive: None,
            approval_ref: "approval:operator:42".into(),
            idempotency: "pause-before-revision".into(),
            receipt: "pause-receipt".into(),
        };
        let state = journal.replay().unwrap();
        let pause = prepare_control(&state, pause_request.clone()).unwrap();
        let first = journal.append(&pause, 6).unwrap();
        journal
            .append(
                &Event::Commit {
                    task: address.journal_key(),
                    revision: 0,
                    generation: 7,
                    idempotency: "commit-before-pause-retry".into(),
                    receipt: "commit-receipt".into(),
                },
                7,
            )
            .unwrap();
        let advanced = journal.replay().unwrap();
        assert_eq!(advanced.revisions[&address.journal_key()], 1);
        let bytes = std::fs::read(directory.join("journal.jsonl")).unwrap();
        let audit = crate::audit_reader::read_bytes(&bytes).unwrap();
        assert_eq!(audit.receipts, advanced.receipts);
        assert_eq!(audit.receipts["pause-before-revision"], "pause-receipt");
        assert_eq!(
            audit.receipts["commit-before-pause-retry"],
            "commit-receipt"
        );
        let reconciled = prepare_control(&advanced, pause_request).unwrap();
        assert_eq!(reconciled, pause);
        let retry = journal.append(&reconciled, 8).unwrap();
        assert!(retry.duplicate);
        assert_eq!(retry.seq, first.seq);
        assert_eq!(retry.record_hash, first.record_hash);
        std::fs::remove_dir_all(directory).unwrap();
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
        let audit = crate::audit_reader::read_bytes(&std::fs::read(&path).unwrap()).unwrap();
        assert_eq!(audit.cursor, first.seq);
        assert_eq!(audit.head_hash, Some(first.record_hash));
        assert_eq!(audit.claims.len(), 1);
        assert_eq!(audit.claims[0].receipt, "claim-receipt-1");
        std::fs::remove_dir_all(directory).unwrap();
    }
}
