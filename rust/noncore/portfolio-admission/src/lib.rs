use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

pub mod scoped;

pub type SourceRevisions = BTreeMap<String, String>;

#[derive(Deserialize)]
struct GraphSourceVector {
    source_vector: Vec<GraphSourceRevision>,
}

#[derive(Deserialize)]
struct GraphSourceRevision {
    id: String,
    declared: Option<String>,
    observed: Option<String>,
}

#[derive(Deserialize)]
struct GraphTaskIdentity {
    id: String,
    project: String,
    plan: String,
    local_id: String,
}

#[derive(Deserialize)]
struct GraphTaskIdentities {
    tasks: Vec<GraphTaskIdentity>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct TaskAddress {
    pub portfolio_id: String,
    pub project_id: String,
    pub plan_id: String,
    /// Source-local task ID; project and plan complete the B1 identity.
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
    /// SHA-256 of the exact authorized B1 graph export bytes.
    pub graph_artifact_digest: String,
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
    pub graph_artifact_digest: String,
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
    GraphChanged,
    SourceRevisionsChanged,
    TaskNotCandidate,
    TaskNotScheduled,
    InvalidScheduleInput(&'static str),
    InvalidAddress,
    Journal(String),
    StaleRevision,
    ActiveClaim,
}

/// Atomic B2 journal operations used by admission. A host implementation must
/// map `ensure_qualified_claim` to one `QualifiedClaim` event under B2's locked
/// append/replay path. This trait is not itself an ownership mechanism or
/// production authority.
pub trait ClaimJournal {
    /// Append or recognize the identical qualified claim after a lost reply.
    /// B2 validates address, snapshot, source revisions, expected revision,
    /// paths, overlap, owner, generation and expiry before one append.
    fn ensure_qualified_claim(&mut self, claim: &ApprovedClaim) -> Result<(), Error>;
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

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct ApprovedClaim {
    pub task_key: String,
    pub address: TaskAddress,
    pub snapshot_digest: String,
    pub source_revisions: SourceRevisions,
    pub expected_revision: u64,
    pub paths: Vec<String>,
    pub owner: String,
    pub generation: u64,
    pub expires_at: u64,
    pub now: u64,
    pub idempotency: String,
    pub receipt: String,
}

impl ApprovedClaim {
    /// Serialize the B2 `Event::QualifiedClaim` wire shape. This does not append
    /// or authorize; a host must pass the decoded event to B2's locked journal.
    pub fn qualified_claim_event_json(&self) -> Result<String, Error> {
        serde_json::to_string(&serde_json::json!({
            "kind": "qualified_claim",
            "task": self.task_key,
            "address": self.address,
            "snapshot_digest": self.snapshot_digest,
            "source_revisions": self.source_revisions,
            "revision": self.expected_revision,
            "paths": self.paths,
            "owner": self.owner,
            "generation": self.generation,
            "expires_at": self.expires_at,
            "idempotency": self.idempotency,
            "receipt": self.receipt,
        }))
        .map_err(|_| Error::InvalidApproval("cannot serialize B2 claim event"))
    }
}

/// A validated claim proposal. Constructing it is read-only; the approval and
/// graph bytes remain caller-authorized inputs, not trusted credentials.
#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct PreparedClaim {
    pub capability: ClaimCapability,
    pub claim: ApprovedClaim,
}

/// Validate an explicit approval against one B1 graph row and construct the
/// B2 event payload without journal writes or dispatch. `unblocked_unknown`
/// remains unchanged in the returned capability.
pub fn prepare_claim(
    graph_json: &str,
    current_snapshot_digest: &str,
    current_source_revisions: &SourceRevisions,
    approval: &Approval,
) -> Result<PreparedClaim, Error> {
    let actual_graph_digest = format!("{:x}", Sha256::digest(graph_json.as_bytes()));
    if actual_graph_digest != approval.graph_artifact_digest {
        return Err(Error::GraphChanged);
    }
    let queue = ozagia_portfolio_queue::project(graph_json).map_err(|_| Error::InvalidQueue)?;
    let graph_sources: GraphSourceVector =
        serde_json::from_str(graph_json).map_err(|_| Error::InvalidQueue)?;
    let graph_task_identities: GraphTaskIdentities =
        serde_json::from_str(graph_json).map_err(|_| Error::InvalidQueue)?;
    let source_count = graph_sources.source_vector.len();
    let graph_revisions = graph_sources
        .source_vector
        .into_iter()
        .map(|source| {
            if source.id.trim().is_empty()
                || match source.declared.as_deref() {
                    Some(revision) => revision.trim().is_empty(),
                    None => true,
                }
                || match source.observed.as_deref() {
                    Some(revision) => revision.trim().is_empty(),
                    None => true,
                }
                || source.declared != source.observed
            {
                return Err(Error::SourceRevisionsChanged);
            }
            Ok((
                source.id,
                source.declared.expect("validated declared revision"),
            ))
        })
        .collect::<Result<SourceRevisions, Error>>()?;
    let queue_scope: BTreeSet<_> = queue.scope.iter().cloned().collect();
    let graph_scope: BTreeSet<_> = graph_revisions.keys().cloned().collect();
    if graph_scope.len() != source_count || graph_scope != queue_scope {
        return Err(Error::SourceRevisionsChanged);
    }
    if graph_revisions != *current_source_revisions {
        return Err(Error::SourceRevisionsChanged);
    }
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
    let graph_task = graph_task_identities
        .tasks
        .iter()
        .find(|task| task.id == approval.task_id)
        .ok_or(Error::TaskNotCandidate)?;
    if graph_task.id
        != format!(
            "{}:{}:{}",
            graph_task.project, graph_task.plan, graph_task.local_id
        )
        || graph_task.project != task.project
        || graph_task.project != approval.address.project_id
        || graph_task.plan != approval.address.plan_id
        || graph_task.local_id != approval.address.task_id
    {
        return Err(Error::TaskNotCandidate);
    }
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
    let claim = ApprovedClaim {
        task_key,
        address: approval.address.clone(),
        snapshot_digest: approval.snapshot_digest.clone(),
        source_revisions: approval.source_revisions.clone(),
        expected_revision: approval.expected_journal_revision,
        paths: approval.workspace_paths.clone(),
        owner: approval.owner.clone(),
        generation: approval.generation,
        expires_at: approval.expires_at,
        now: approval.now,
        idempotency: approval.idempotency.clone(),
        receipt: approval.receipt.clone(),
    };
    let capability = ClaimCapability {
        address: approval.address.clone(),
        qualified_task_id: approval.task_id.clone(),
        snapshot_digest: approval.snapshot_digest.clone(),
        graph_artifact_digest: approval.graph_artifact_digest.clone(),
        source_revisions: approval.source_revisions.clone(),
        journal_revision: approval.expected_journal_revision,
        readiness: task.readiness.clone(),
        owner: approval.owner.clone(),
        generation: approval.generation,
        expires_at: approval.expires_at,
    };
    Ok(PreparedClaim { capability, claim })
}

/// Prepare a journal claim proposal only for an explicitly approved task that
/// the same graph snapshot's deterministic schedule preview selected. The
/// scheduler inputs remain caller assertions; this function does not acquire
/// capacity, authenticate approval, write a journal, or dispatch work.
pub fn prepare_scheduled_claim(
    graph_json: &str,
    current_snapshot_digest: &str,
    current_source_revisions: &SourceRevisions,
    approval: &Approval,
    schedule_inputs: ozagia_portfolio_queue::ScheduleInputs,
) -> Result<PreparedClaim, Error> {
    let queue = ozagia_portfolio_queue::project(graph_json).map_err(|_| Error::InvalidQueue)?;
    let preview = ozagia_portfolio_queue::schedule_preview(&queue, schedule_inputs)
        .map_err(Error::InvalidScheduleInput)?;
    if !preview
        .scheduled
        .iter()
        .any(|task| task.id == approval.task_id)
    {
        return Err(Error::TaskNotScheduled);
    }
    prepare_claim(
        graph_json,
        current_snapshot_digest,
        current_source_revisions,
        approval,
    )
}

/// Validate, construct and pass one claim to a B2-backed host. This is still
/// only as authoritative as the supplied `ClaimJournal` implementation.
pub fn admit<J: ClaimJournal>(
    journal: &mut J,
    graph_json: &str,
    current_snapshot_digest: &str,
    current_source_revisions: &SourceRevisions,
    approval: &Approval,
) -> Result<ClaimCapability, Error> {
    let prepared = prepare_claim(
        graph_json,
        current_snapshot_digest,
        current_source_revisions,
        approval,
    )?;
    journal.ensure_qualified_claim(&prepared.claim)?;
    Ok(prepared.capability)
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

fn validate_approval(approval: &Approval) -> Result<(), Error> {
    if approval.task_id.trim().is_empty()
        || approval.snapshot_digest.trim().is_empty()
        || approval.graph_artifact_digest.trim().is_empty()
        || approval.source_revisions.is_empty()
        || approval
            .source_revisions
            .iter()
            .any(|(id, revision)| id.trim().is_empty() || revision.trim().is_empty())
        || approval.workspace_paths.is_empty()
        || !valid_paths(&approval.workspace_paths)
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

fn valid_paths(paths: &[String]) -> bool {
    let mut unique = BTreeSet::new();
    paths.iter().all(|path| {
        let normalized = path.replace('\\', "/");
        !path.is_empty()
            && !path.starts_with('/')
            && !path.contains('\\')
            && path.chars().all(|c| c != '\0')
            && normalized.split('/').all(|part| {
                if part.is_empty()
                    || part == "."
                    || part == ".."
                    || part.chars().any(|c| {
                        c.is_control() || matches!(c, '<' | '>' | ':' | '"' | '|' | '?' | '*')
                    })
                    || part.ends_with('.')
                    || part.ends_with(' ')
                {
                    return false;
                }
                let stem = part
                    .split('.')
                    .next()
                    .unwrap_or_default()
                    .trim_end_matches(['.', ' '])
                    .to_ascii_uppercase();
                let reserved = matches!(stem.as_str(), "CON" | "PRN" | "AUX" | "NUL")
                    || ["COM", "LPT"].iter().any(|prefix| {
                        stem.strip_prefix(prefix).is_some_and(|suffix| {
                            suffix.len() == 1
                                && suffix
                                    .as_bytes()
                                    .first()
                                    .is_some_and(|digit| (b'1'..=b'9').contains(digit))
                        })
                    });
                !reserved
            })
            && unique.insert(normalized.to_lowercase())
    })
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
