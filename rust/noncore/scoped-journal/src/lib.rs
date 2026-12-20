//! Offline bridge. The caller owns the external authority transaction; the
//! only durable writer is the existing disposable B2 FileJournal.
use ozagia_portfolio_admission::{
    scoped::{admit_scheduled, Grant, Lease, LockedAuthority, Writer},
    Approval, ApprovedClaim, ClaimCapability, Error, SourceRevisions,
};
use ozagia_portfolio_queue::ScheduleInputs;
use ozagia_project_task_journal::{
    admission_adapter::ADMISSION_EVIDENCE_SCHEMA, AdmissionEvidence, AppendReceipt,
    Error as JournalError, Event, FileJournal,
};
use sha2::{Digest, Sha256};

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
    view: AuthorityView<'a>,
    journal: &'a FileJournal,
    recheck: F,
    receipt: Option<AppendReceipt>,
}

impl<F: FnMut(&AuthorityView<'_>) -> Option<u64>> LockedAuthority for Transaction<'_, F> {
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
            "ozagia.scoped-journal.v1",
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
        let receipt = self
            .journal
            .append_current_claim(&event, || {
                let now = (self.recheck)(&self.view).ok_or(JournalError::Fenced)?;
                if now < self.view.now || now >= self.view.lease.expires_at {
                    return Err(JournalError::Fenced);
                }
                Ok(now)
            })
            .map_err(|e| Error::Journal(format!("{e:?}")))?;
        self.receipt = Some(receipt);
        Ok(())
    }
}

/// Host must authenticate the view independently, keep its external fence
/// through return and recheck it under B2 lock. None denies the append.
/// No issuer, grant creation, live dispatch or fallback writer is provided.
pub fn append_scoped(
    journal: &FileJournal,
    view: AuthorityView<'_>,
    graph: &str,
    snapshot: &str,
    revisions: &SourceRevisions,
    request: &Approval,
    recheck: impl FnMut(&AuthorityView<'_>) -> Option<u64>,
) -> Result<(ClaimCapability, AppendReceipt), Error> {
    let mut tx = Transaction {
        view,
        journal,
        recheck,
        receipt: None,
    };
    let capability = admit_scheduled(&mut tx, graph, snapshot, revisions, request)?;
    Ok((
        capability,
        tx.receipt
            .ok_or_else(|| Error::Journal("missing append receipt".into()))?,
    ))
}
