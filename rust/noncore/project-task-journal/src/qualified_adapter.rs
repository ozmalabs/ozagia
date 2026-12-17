//! Pure binding from an already-authorized B1 queue projection to B2 task
//! identity. This does not authorize, append, reserve, or dispatch anything.

use crate::{Event, SourceRevisionVector, TaskAddress};
use serde_json::Value;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum QualificationError {
    InvalidQueue,
    SnapshotMismatch,
    OutOfScope,
    AmbiguousTask,
    NotEligible,
    InvalidAddress,
    InvalidRevisionVector,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct QualifiedCandidate {
    pub snapshot_digest: String,
    pub address: TaskAddress,
    pub source_revisions: SourceRevisionVector,
    pub expected_revision: u64,
    pub readiness: String,
}

impl QualifiedCandidate {
    /// Produce a preview event for the journal to validate and append.
    pub fn preview_event(&self, paths: Vec<String>) -> Event {
        Event::Preview {
            task: self.address.journal_key(),
            revision: self.expected_revision,
            paths,
        }
    }

    /// Produce one snapshot-qualified preview+claim event. The journal remains
    /// responsible for locked validation, lease expiry, fencing and append.
    pub fn claim_event(
        &self,
        paths: Vec<String>,
        owner: impl Into<String>,
        generation: u64,
        expires_at: u64,
        idempotency: impl Into<String>,
        receipt: impl Into<String>,
    ) -> Event {
        Event::QualifiedClaim {
            task: self.address.journal_key(),
            address: self.address.clone(),
            snapshot_digest: self.snapshot_digest.clone(),
            source_revisions: self.source_revisions.clone(),
            revision: self.expected_revision,
            paths,
            owner: owner.into(),
            generation,
            expires_at,
            idempotency: idempotency.into(),
            receipt: receipt.into(),
            admission: None,
        }
    }
}

/// Bind a candidate from the caller-authorized `ozagia.portfolio-queue.v1`
/// projection to its full owner namespace and source revision vector.
/// The queue JSON is an input snapshot; this adapter never reads or creates a
/// graph and cannot check grants, host leases, or runtime authorization.
pub fn qualify_candidate(
    queue: &Value,
    expected_snapshot_digest: &str,
    address: TaskAddress,
    source_revisions: SourceRevisionVector,
    expected_revision: u64,
) -> Result<QualifiedCandidate, QualificationError> {
    if queue.get("schema").and_then(Value::as_str) != Some("ozagia.portfolio-queue.v1") {
        return Err(QualificationError::InvalidQueue);
    }
    let Some(snapshot_digest) = queue.get("snapshot_digest").and_then(Value::as_str) else {
        return Err(QualificationError::InvalidQueue);
    };
    if snapshot_digest.is_empty()
        || snapshot_digest.trim() != snapshot_digest
        || snapshot_digest.chars().any(char::is_control)
    {
        return Err(QualificationError::InvalidQueue);
    }
    if snapshot_digest != expected_snapshot_digest {
        return Err(QualificationError::SnapshotMismatch);
    }
    if [
        &address.portfolio_id,
        &address.project_id,
        &address.plan_id,
        &address.task_id,
    ]
    .iter()
    .any(|part| {
        part.trim().is_empty() || part.trim() != part.as_str() || part.chars().any(char::is_control)
    }) {
        return Err(QualificationError::InvalidAddress);
    }
    // B1 queue rows retain the canonical `project:plan:local_id` task ID, not
    // the source graph's separate `plan` and `local_id` fields. Match the
    // entire qualified identity; comparing only local IDs can claim the same
    // task name from the wrong plan.
    if [&address.project_id, &address.plan_id, &address.task_id]
        .iter()
        .any(|part| part.contains(':'))
    {
        return Err(QualificationError::InvalidAddress);
    }
    let queue_task_id = format!(
        "{}:{}:{}",
        address.project_id, address.plan_id, address.task_id
    );
    if source_revisions.is_empty()
        || source_revisions.iter().any(|(source, revision)| {
            source.trim().is_empty()
                || source.trim() != source
                || revision.trim().is_empty()
                || revision.trim() != revision
                || source.chars().any(char::is_control)
                || revision.chars().any(char::is_control)
        })
    {
        return Err(QualificationError::InvalidRevisionVector);
    }
    let scope = queue
        .get("scope")
        .and_then(Value::as_array)
        .ok_or(QualificationError::InvalidQueue)?;
    if !scope
        .iter()
        .any(|project| project.as_str() == Some(&address.project_id))
    {
        return Err(QualificationError::OutOfScope);
    }
    let ambiguous = queue
        .get("ambiguous")
        .and_then(Value::as_array)
        .ok_or(QualificationError::InvalidQueue)?;
    if ambiguous
        .iter()
        .any(|id| id.as_str() == Some(&queue_task_id))
    {
        return Err(QualificationError::AmbiguousTask);
    }
    let candidates = queue
        .get("candidates")
        .and_then(Value::as_array)
        .ok_or(QualificationError::InvalidQueue)?;
    let matching: Vec<_> = candidates
        .iter()
        .filter(|row| {
            row.get("id").and_then(Value::as_str) == Some(&queue_task_id)
                && row.get("project").and_then(Value::as_str) == Some(&address.project_id)
        })
        .collect();
    if matching.len() != 1 {
        return Err(if matching.is_empty() {
            QualificationError::NotEligible
        } else {
            QualificationError::AmbiguousTask
        });
    }
    let row = matching[0];
    let status = row
        .get("status")
        .and_then(Value::as_str)
        .ok_or(QualificationError::InvalidQueue)?;
    let readiness = row
        .get("readiness")
        .and_then(Value::as_str)
        .ok_or(QualificationError::InvalidQueue)?;
    let source_revision_state = row
        .get("source_revision_state")
        .and_then(Value::as_str)
        .ok_or(QualificationError::InvalidQueue)?;
    let blockers = row
        .get("blockers")
        .and_then(Value::as_array)
        .ok_or(QualificationError::InvalidQueue)?;
    let terminal = status.trim().to_ascii_lowercase().starts_with("done")
        || status.trim().to_ascii_lowercase().starts_with("complete");
    if source_revision_state != "current"
        || terminal
        || status == "unknown"
        || !matches!(readiness, "unblocked_unknown" | "unknown")
        || !blockers.is_empty()
    {
        return Err(QualificationError::NotEligible);
    }
    Ok(QualifiedCandidate {
        snapshot_digest: snapshot_digest.to_owned(),
        address,
        source_revisions,
        expected_revision,
        readiness: readiness.to_owned(),
    })
}
