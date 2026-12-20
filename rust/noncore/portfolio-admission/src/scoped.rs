//! Scoped admission for hosts that already have authenticated, locked inputs.
//! No authority data is deserialized from the preview CLI or task graph.

use crate::{
    prepare_scheduled_claim, Approval, ApprovedClaim, ClaimCapability, Error, SourceRevisions,
};
use ozagia_portfolio_queue::ScheduleInputs;

/// A project writer in the independently accepted inventory. Paths are exact,
/// relative to the project, and never interpreted as prefixes or globs.
#[derive(Clone)]
pub struct Writer {
    pub project: String,
    pub id: String,
    pub paths: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Lease {
    pub host: String,
    pub epoch: u64,
    pub expires_at: u64,
}

/// Supplied by the trusted lookup, never by the requesting worker. The
/// issuer binds the complete operator-reviewed request and execution context.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Grant {
    pub issuer: String,
    pub operator_ref: String,
    pub g2_ref: String,
    pub inventory_ref: String,
    pub writer: String,
    pub lease: Lease,
    pub request: Approval,
}

/// Host-owned transaction. Implementors must hold the same fence from lookup
/// through append, authenticate both reviews and reject revoked grants.
/// No production implementation is registered by this crate.
pub trait LockedAuthority {
    fn now(&self) -> u64;
    fn trusted_issuer(&self) -> &str;
    fn current_lease(&self) -> Option<&Lease>;
    fn current_schedule(&self) -> ScheduleInputs;
    fn accepted_inventory(&self) -> Option<(&str, &[Writer])>;
    fn verified_grant(&self, receipt: &str) -> Option<&Grant>;
    /// Must recheck the fence at the atomic B2 append and recognize only
    /// the identical event on retry. Never fall back to another writer.
    fn append_if_current(
        &mut self,
        grant: &Grant,
        claim: &ApprovedClaim,
        readiness: &str,
    ) -> Result<(), Error>;
}

fn valid(s: &str) -> bool {
    !s.is_empty() && s.trim() == s && !s.chars().any(char::is_control)
}

fn binding(host: &impl LockedAuthority, request: &Approval) -> Result<Grant, Error> {
    let deny = Error::InvalidApproval("missing or stale scoped authority");
    let grant = host
        .verified_grant(&request.receipt)
        .ok_or_else(|| deny.clone())?;
    let (inventory, writers) = host.accepted_inventory().ok_or_else(|| deny.clone())?;
    let now = host.now();
    if &grant.request != request
        || !request.approved
        || !request.g2_approved
        || ![
            &grant.issuer,
            &grant.writer,
            &grant.lease.host,
            &grant.inventory_ref,
            &grant.operator_ref,
            &grant.g2_ref,
        ]
        .iter()
        .all(|s| valid(s))
        || grant.issuer != host.trusted_issuer()
        || !valid(&request.owner)
        || grant.issuer == request.owner
        || grant.operator_ref == grant.g2_ref
        || grant.inventory_ref != inventory
        || host.current_lease() != Some(&grant.lease)
        || grant.lease.epoch == 0
        || request.now > now
        || request.expires_at <= now
        || request.expires_at > grant.lease.expires_at
    {
        return Err(deny);
    }
    let project = &request.address.project_id;
    let mut selected = writers
        .iter()
        .filter(|w| &w.project == project && w.id == grant.writer);
    let writer = selected.next().ok_or_else(|| deny.clone())?;
    if selected.next().is_some() || !crate::valid_paths(&writer.paths) {
        return Err(deny);
    }
    for path in &request.workspace_paths {
        if !writer.paths.contains(path)
            || path
                .split('/')
                .any(|s| s.eq_ignore_ascii_case(".git") || s.eq_ignore_ascii_case(".ozagia"))
        {
            return Err(deny);
        }
        for rival in writers
            .iter()
            .filter(|w| &w.project == project && w.id != grant.writer)
        {
            if !crate::valid_paths(&rival.paths) || rival.paths.iter().any(|p| overlap(p, path)) {
                return Err(deny);
            }
        }
    }
    Ok(grant.clone())
}

fn overlap(a: &str, b: &str) -> bool {
    let a = format!("{}/", a.to_lowercase());
    let b = format!("{}/", b.to_lowercase());
    a.starts_with(&b) || b.starts_with(&a)
}

/// Keep candidate validation and scheduling separate from authority. Only
/// the host's conditional append can produce a successful claim outcome.
pub fn admit_scheduled(
    host: &mut impl LockedAuthority,
    graph: &str,
    snapshot: &str,
    revisions: &SourceRevisions,
    request: &Approval,
) -> Result<ClaimCapability, Error> {
    let prepared =
        prepare_scheduled_claim(graph, snapshot, revisions, request, host.current_schedule())?;
    let grant = binding(host, request)?;
    host.append_if_current(&grant, &prepared.claim, &prepared.capability.readiness)?;
    Ok(prepared.capability)
}
