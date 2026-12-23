//! Offline bridge. The caller owns the external authority transaction; the
//! only durable writer is the existing disposable B2 FileJournal.
use crate::{
    admission_adapter::ADMISSION_EVIDENCE_SCHEMA, AdmissionEvidence, AppendReceipt,
    Error as JournalError, Event, FileJournal,
};
use ed25519_dalek::{Signature, VerifyingKey};
use ozagia_portfolio_admission::{
    scoped::{admit_scheduled, Grant, Lease, LockedAuthority, Writer},
    Approval, ApprovedClaim, ClaimCapability, Error, SourceRevisions,
};
use ozagia_portfolio_queue::ScheduleInputs;
use sha2::{Digest, Sha256};

pub mod lifecycle;
#[cfg(unix)]
pub mod policy;

/// Last confirmed journal position retained by the external host. Never
/// derive it by reading the journal being checked after a restart.
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub enum JournalHead {
    Genesis,
    Confirmed { seq: u64, hash: String },
}

impl JournalHead {
    /// Catch up one persisted host checkpoint from an independently retained
    /// event and append acknowledgement. Never infer either from local replay.
    /// The caller holds the external fence through checkpoint persistence.
    pub fn recover_acknowledged(
        &mut self,
        journal: &FileJournal,
        event: &Event,
        receipt: &AppendReceipt,
    ) -> Result<(), JournalError> {
        let key = crate::idempotency_key(event).ok_or(JournalError::Fenced)?;
        let mut next = self.clone();
        next.confirm(receipt)?;
        let access = crate::JournalAccess::new(journal.path())?;
        let _guard = crate::JournalLock::acquire(&access)?;
        let state = journal.replay_unlocked(&access, true)?;
        next.check(&state)?;
        let (stored, ack) = state
            .idempotency_records
            .get(key)
            .ok_or(JournalError::Fenced)?;
        if stored != event || ack != receipt || state.events.last() != Some(event) {
            return Err(JournalError::Fenced);
        }
        *self = next;
        Ok(())
    }

    pub fn confirm(&mut self, receipt: &AppendReceipt) -> Result<(), JournalError> {
        if receipt.duplicate {
            return Err(JournalError::Fenced);
        }
        let (seq, parent) = match self {
            Self::Genesis => (0, None),
            Self::Confirmed { seq, hash } => (*seq, Some(hash.as_str())),
        };
        if parent != receipt.parent_hash.as_deref() || seq.checked_add(1) != Some(receipt.seq) {
            return Err(JournalError::Fenced);
        }
        *self = Self::Confirmed {
            seq: receipt.seq,
            hash: receipt.record_hash.clone(),
        };
        Ok(())
    }
    fn check(&self, state: &crate::State) -> Result<(), JournalError> {
        match self {
            Self::Genesis if state.events.is_empty() && state.head_hash.is_none() => Ok(()),
            Self::Confirmed { seq, hash }
                if *seq == state.events.len() as u64 && state.head_hash.as_ref() == Some(hash) =>
            {
                Ok(())
            }
            _ => Err(JournalError::Fenced),
        }
    }
    pub fn recover(&self, journal: &FileJournal) -> Result<crate::State, JournalError> {
        let access = crate::JournalAccess::new(journal.path())?;
        let _guard = crate::JournalLock::acquire(&access)?;
        let state = journal.replay_unlocked(&access, true)?;
        self.check(&state)?;
        Ok(state)
    }
}

/// Host configuration, separate from the submitted evidence. Never load
/// these keys from a proposal, its journal, or the worker's workspace.
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Trust {
    pub issuer_id: String,
    pub epoch: u64,
    pub issuer: [u8; 32],
    pub operator: [u8; 32],
    pub g2: [u8; 32],
}

pub struct Signatures {
    pub issuer: [u8; 64],
    pub operator: [u8; 64],
    pub g2: [u8; 64],
}

#[derive(Clone, Copy)]
pub enum Role {
    Issuer,
    Operator,
    G2,
}

/// Deterministic role-specific bytes for offline review. No signing keys or
/// signature production code are part of the adapter.
pub fn review_bytes(view: &AuthorityView<'_>, trust: &Trust, role: Role) -> Result<Vec<u8>, Error> {
    let grant = view.grant;
    let writers: Vec<_> = view
        .writers
        .iter()
        .map(|w| (&w.project, &w.id, &w.paths))
        .collect();
    let role = match role {
        Role::Issuer => "issuer",
        Role::Operator => "operator",
        Role::G2 => "g2",
    };
    serde_json::to_vec(&(
        "ozagia.scoped-journal.review.v1",
        role,
        (
            &trust.issuer_id,
            trust.epoch,
            trust.issuer,
            trust.operator,
            trust.g2,
        ),
        (
            &grant.issuer,
            &grant.operator_ref,
            &grant.g2_ref,
            &grant.inventory_ref,
            &grant.writer,
        ),
        (&grant.lease.host, grant.lease.epoch, grant.lease.expires_at),
        &grant.request,
        writers,
        view.schedule,
    ))
    .map_err(|_| Error::InvalidApproval("cannot encode review scope"))
}

fn authenticate(
    view: &AuthorityView<'_>,
    trust: &Trust,
    proof: &Signatures,
) -> Result<String, Error> {
    let refuse = || Error::InvalidApproval("invalid independent reviews");
    if trust.epoch == 0
        || trust.issuer_id != view.issuer
        || trust.issuer == trust.operator
        || trust.issuer == trust.g2
        || trust.operator == trust.g2
    {
        return Err(refuse());
    }
    let mut hash = Sha256::new();
    for (role, key, signature) in [
        (Role::Issuer, &trust.issuer, &proof.issuer),
        (Role::Operator, &trust.operator, &proof.operator),
        (Role::G2, &trust.g2, &proof.g2),
    ] {
        let bytes = review_bytes(view, trust, role)?;
        let verifier = VerifyingKey::from_bytes(key).map_err(|_| refuse())?;
        verifier
            .verify_strict(&bytes, &Signature::from_bytes(signature))
            .map_err(|_| refuse())?;
        hash.update(Sha256::digest(&bytes));
        hash.update(signature);
    }
    Ok(format!("{:x}", hash.finalize()))
}

pub struct AuthorityView<'a> {
    pub issuer: &'a str,
    pub inventory: &'a str,
    pub writers: &'a [Writer],
    pub lease: &'a Lease,
    pub grant: &'a Grant,
    pub schedule: &'a ScheduleInputs,
    pub now: u64,
}

struct Transaction<'a, F> {
    head: &'a JournalHead,
    step: lifecycle::Step,
    policy: &'a policy::Policy,
    trust: &'a Trust,
    proof_digest: String,
    view: AuthorityView<'a>,
    journal: &'a FileJournal,
    recheck: F,
    receipt: Option<AppendReceipt>,
}

impl<F: FnMut(&AuthorityView<'_>, &Trust) -> Option<u64>> LockedAuthority for Transaction<'_, F> {
    fn now(&self) -> u64 {
        self.view.now
    }
    fn trusted_issuer(&self) -> &str {
        self.view.issuer
    }
    fn current_lease(&self) -> Option<&Lease> {
        Some(self.view.lease)
    }
    fn current_schedule(&self) -> ScheduleInputs {
        let s = self.view.schedule;
        ScheduleInputs {
            schema: s.schema.clone(),
            snapshot_digest: s.snapshot_digest.clone(),
            capacity: s.capacity,
            budget_remaining: s.budget_remaining,
            budget_unit: s.budget_unit.clone(),
            task_costs: s.task_costs.clone(),
        }
    }
    fn accepted_inventory(&self) -> Option<(&str, &[Writer])> {
        Some((self.view.inventory, self.view.writers))
    }
    fn verified_grant(&self, receipt: &str) -> Option<&Grant> {
        (self.view.grant.request.receipt == receipt).then_some(self.view.grant)
    }
    fn append_if_current(
        &mut self,
        grant: &Grant,
        claim: &ApprovedClaim,
        readiness: &str,
    ) -> Result<(), Error> {
        let fail = || Error::InvalidApproval("missing scoped claim inputs");
        let schedule = self.view.schedule;
        let mut event: Event =
            serde_json::from_str(&claim.qualified_claim_event_json()?).map_err(|_| fail())?;
        let Event::QualifiedClaim { admission, .. } = &mut event else {
            return Err(fail());
        };
        let scope = serde_json::to_vec(&(
            "ozagia.scoped-journal.v2",
            &self.proof_digest,
            &grant.issuer,
            &grant.inventory_ref,
            &grant.writer,
            &grant.lease.host,
            grant.lease.epoch,
            grant.lease.expires_at,
            &grant.request,
            schedule,
        ))
        .map_err(|_| fail())?;
        *admission = Some(AdmissionEvidence {
            schema: ADMISSION_EVIDENCE_SCHEMA.into(),
            authority_scope_sha256: Some(format!("{:x}", Sha256::digest(scope))),
            operator_approval_ref: grant.operator_ref.clone(),
            g2_approval_ref: grant.g2_ref.clone(),
            graph_export_sha256: grant.request.graph_artifact_digest.clone(),
            readiness: readiness.into(),
            budget_required: *schedule
                .task_costs
                .get(&grant.request.task_id)
                .ok_or_else(fail)?,
            budget_available: schedule.budget_remaining.ok_or_else(fail)?,
            budget_unit: schedule.budget_unit.clone(),
            capacity_required: 1,
            capacity_available: schedule.capacity.ok_or_else(fail)?.into(),
            capacity_unit: "slots".into(),
        });
        let transition =
            lifecycle::transition(&event, &grant.request, &self.step, &self.policy.verifier)?;
        let receipt = self
            .journal
            .append_scoped_transition(&event, &transition, |state| {
                self.head.check(state)?;
                let now = (self.recheck)(&self.view, self.trust).ok_or(JournalError::Fenced)?;
                if now < self.view.now || now >= self.view.lease.expires_at {
                    return Err(JournalError::Fenced);
                }
                lifecycle::check(state, &event, &transition, self.policy, &grant.request)?;
                Ok(now)
            })
            .map_err(|e| Error::Journal(format!("{e:?}")))?;
        self.receipt = Some(receipt);
        Ok(())
    }
}

/// Current independently imported graph, checked against the signed request.
pub struct Portfolio<'a> {
    pub graph: &'a str,
    pub snapshot: &'a str,
    pub revisions: &'a SourceRevisions,
}

/// Host must supply trusted keys independently, keep its external fence
/// through return and recheck it under B2 lock. None denies the append.
/// No issuer, grant creation, live dispatch or fallback writer is provided.
fn append_scoped(
    journal: &FileJournal,
    trust: &Trust,
    proof: &Signatures,
    view: AuthorityView<'_>,
    portfolio: Portfolio<'_>,
    request: &Approval,
    fence: (
        [u8; 32],
        lifecycle::Step,
        (&policy::Policy, &JournalHead),
        impl FnMut(&AuthorityView<'_>, &Trust) -> Option<u64>,
    ),
) -> Result<(ClaimCapability, AppendReceipt), Error> {
    let (checkpoint, step, (policy, head), recheck) = fence;
    let verified = authenticate(&view, trust, proof)?;
    let proof_digest = format!(
        "{:x}",
        Sha256::new()
            .chain_update(checkpoint)
            .chain_update(verified.as_bytes())
            .finalize()
    );
    let mut tx = Transaction {
        head,
        step,
        policy,
        trust,
        proof_digest,
        view,
        journal,
        recheck,
        receipt: None,
    };
    let capability = admit_scheduled(
        &mut tx,
        portfolio.graph,
        portfolio.snapshot,
        portfolio.revisions,
        request,
    )?;
    Ok((
        capability,
        tx.receipt
            .ok_or_else(|| Error::Journal("missing append receipt".into()))?,
    ))
}
