use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

pub type SourceRevisions = BTreeMap<String, String>;

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct TaskAddress {
    pub portfolio_id: String,
    pub project_id: String,
    pub plan_id: String,
    /// The complete qualified B1 ID, not the source-local table label.
    pub task_id: String,
}

impl TaskAddress {
    pub fn journal_key(&self) -> Result<String, Error> {
        validate_address(self)?;
        serde_json::to_string(self).map_err(|_| Error::InvalidAddress)
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct Approval {
    /// Human/operator approval for this exact task and snapshot.
    pub approved: bool,
    /// Independent G2 gate approval; neither flag implies dispatch authority.
    pub g2_approved: bool,
    pub address: TaskAddress,
    pub task_id: String,
    pub snapshot_digest: String,
    pub source_revisions: SourceRevisions,
    pub expected_journal_revision: u64,
    pub workspace_paths: Vec<String>,
    pub owner: String,
    pub generation: u64,
    pub expires_at: u64,
    pub now: u64,
    pub idempotency: String,
    pub event_id: String,
    pub role_route_id: String,
    pub attempt_id: Option<String>,
    pub phase: String,
    pub evidence_refs: Vec<String>,
    pub receipt: String,
}

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct ClaimCapability {
    pub address: TaskAddress,
    pub qualified_task_id: String,
    pub snapshot_digest: String,
    pub source_revisions: SourceRevisions,
    pub journal_revision: u64,
    pub readiness: String,
    pub owner: String,
    pub generation: u64,
    pub expires_at: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    InvalidQueue,
    InvalidApproval(&'static str),
    SnapshotChanged,
    SourceRevisionsChanged,
    TaskNotCandidate,
    InvalidAddress,
    Journal(String),
    StaleRevision,
    ActiveClaim,
}

/// The minimal durable journal operations used by this adapter. A production
/// implementation must delegate to the B2 journal's OS-locked append/replay;
/// this trait itself is not an ownership mechanism.
pub trait ClaimJournal {
    fn revision(&mut self, task_key: &str) -> Result<u64, Error>;
    fn record_approval(&mut self, approval: &Approval, task_key: &str) -> Result<(), Error>;
    fn preview(&mut self, task_key: &str, revision: u64, paths: &[String]) -> Result<(), Error>;
    fn claim(
        &mut self,
        task_key: &str,
        revision: u64,
        owner: &str,
        generation: u64,
        expires_at: u64,
        now: u64,
    ) -> Result<(), Error>;
    fn cancel(&mut self, task_key: &str, generation: u64) -> Result<(), Error>;
    fn commit(
        &mut self,
        task_key: &str,
        revision: u64,
        generation: u64,
        idempotency: &str,
        receipt: &str,
        now: u64,
    ) -> Result<(), Error>;
}

#[derive(Deserialize)]
struct Queue {
    schema: String,
    snapshot_digest: String,
    scope: Vec<String>,
    candidates: Vec<QueueTask>,
}

#[derive(Deserialize)]
struct QueueTask {
    id: String,
    project: String,
    status: String,
    readiness: String,
    blockers: Vec<String>,
}

/// Bind an explicit approval to one queue row and acquire a journal claim.
/// `unblocked_unknown` remains the returned readiness; the approval does not
/// rewrite evidence or turn the queue classification into a ready assertion.
pub fn admit<J: ClaimJournal>(
    journal: &mut J,
    queue_json: &str,
    current_snapshot_digest: &str,
    current_source_revisions: &SourceRevisions,
    approval: &Approval,
) -> Result<ClaimCapability, Error> {
    let queue: Queue = serde_json::from_str(queue_json).map_err(|_| Error::InvalidQueue)?;
    validate_queue(&queue)?;
    validate_approval(approval)?;
    if current_snapshot_digest != queue.snapshot_digest
        || approval.snapshot_digest != queue.snapshot_digest
    {
        return Err(Error::SnapshotChanged);
    }
    if current_source_revisions != &approval.source_revisions {
        return Err(Error::SourceRevisionsChanged);
    }
    if !approval.approved || !approval.g2_approved {
        return Err(Error::InvalidApproval(
            "explicit operator and G2 approvals are required",
        ));
    }
    let qualified = format!(
        "{}:{}:{}",
        approval.address.project_id, approval.address.plan_id, approval.address.task_id
    );
    if qualified != approval.task_id {
        return Err(Error::InvalidApproval(
            "qualified task address does not match queue ID",
        ));
    }
    if !queue
        .scope
        .iter()
        .any(|project| project == &approval.address.project_id)
    {
        return Err(Error::InvalidApproval("project is outside queue scope"));
    }
    let task = queue
        .candidates
        .iter()
        .find(|task| task.id == approval.task_id)
        .ok_or(Error::TaskNotCandidate)?;
    let status = task.status.trim().to_ascii_lowercase();
    if task.project != approval.address.project_id
        || !approval.task_id.starts_with(&format!("{}:", task.project))
        || status.is_empty()
        || status == "unknown"
        || status.starts_with("done")
        || status.starts_with("complete")
        || !matches!(task.readiness.as_str(), "unknown" | "unblocked_unknown")
        || !task.blockers.is_empty()
    {
        return Err(Error::TaskNotCandidate);
    }
    let task_key = approval.address.journal_key()?;
    let observed_revision = journal.revision(&task_key)?;
    if observed_revision != approval.expected_journal_revision {
        return Err(Error::StaleRevision);
    }
    journal.record_approval(approval, &task_key)?;
    let claimed_revision = journal.revision(&task_key)?;
    let preview_revision = claimed_revision;
    journal.preview(&task_key, preview_revision, &approval.workspace_paths)?;
    journal.claim(
        &task_key,
        preview_revision,
        &approval.owner,
        approval.generation,
        approval.expires_at,
        approval.now,
    )?;
    Ok(ClaimCapability {
        address: approval.address.clone(),
        qualified_task_id: approval.task_id.clone(),
        snapshot_digest: approval.snapshot_digest.clone(),
        source_revisions: approval.source_revisions.clone(),
        journal_revision: preview_revision,
        readiness: task.readiness.clone(),
        owner: approval.owner.clone(),
        generation: approval.generation,
        expires_at: approval.expires_at,
    })
}

pub fn cancel<J: ClaimJournal>(journal: &mut J, capability: &ClaimCapability) -> Result<(), Error> {
    let task_key = capability.address.journal_key()?;
    journal.cancel(&task_key, capability.generation)
}

pub fn commit<J: ClaimJournal>(
    journal: &mut J,
    capability: &ClaimCapability,
    idempotency: &str,
    receipt: &str,
    now: u64,
) -> Result<(), Error> {
    let task_key = capability.address.journal_key()?;
    journal.commit(
        &task_key,
        capability.journal_revision,
        capability.generation,
        idempotency,
        receipt,
        now,
    )
}

fn validate_queue(queue: &Queue) -> Result<(), Error> {
    if queue.schema != "ozagia.portfolio-queue.v1" || queue.snapshot_digest.trim().is_empty() {
        return Err(Error::InvalidQueue);
    }
    let scope: BTreeSet<_> = queue.scope.iter().collect();
    if scope.is_empty() || scope.len() != queue.scope.len() {
        return Err(Error::InvalidQueue);
    }
    let mut ids = BTreeSet::new();
    for candidate in &queue.candidates {
        if candidate.id.trim().is_empty()
            || !scope.contains(&candidate.project)
            || candidate.status.trim().is_empty()
            || !ids.insert(&candidate.id)
        {
            return Err(Error::InvalidQueue);
        }
    }
    Ok(())
}

fn validate_approval(approval: &Approval) -> Result<(), Error> {
    if approval.task_id.trim().is_empty()
        || approval.snapshot_digest.trim().is_empty()
        || approval.source_revisions.is_empty()
        || approval
            .source_revisions
            .iter()
            .any(|(id, revision)| id.trim().is_empty() || revision.trim().is_empty())
        || approval.workspace_paths.is_empty()
        || approval.owner.trim().is_empty()
        || approval.generation == 0
        || approval.expires_at <= approval.now
        || approval.idempotency.trim().is_empty()
        || approval.event_id.trim().is_empty()
        || approval.role_route_id.trim().is_empty()
        || approval.phase.trim().is_empty()
        || approval.receipt.trim().is_empty()
    {
        return Err(Error::InvalidApproval(
            "required pin, ownership, expiry, or receipt is missing",
        ));
    }
    approval.address.journal_key()?;
    if approval.task_id.split(':').count() != 3
        || approval
            .task_id
            .split(':')
            .any(|part| part.trim().is_empty())
    {
        return Err(Error::InvalidApproval(
            "task ID must be project:plan:local_id",
        ));
    }
    Ok(())
}

fn validate_address(address: &TaskAddress) -> Result<(), Error> {
    if [
        &address.portfolio_id,
        &address.project_id,
        &address.plan_id,
        &address.task_id,
    ]
    .iter()
    .any(|part| part.trim().is_empty() || part.chars().any(char::is_control))
    {
        return Err(Error::InvalidAddress);
    }
    Ok(())
}
