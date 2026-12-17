use ozagia_portfolio_admission::{
    admit, Approval, ClaimJournal, Error, SourceRevisions, TaskAddress,
};
use std::collections::BTreeMap;

const QUEUE: &str = r#"{"schema":"ozagia.portfolio-queue.v1","snapshot_digest":"g1","scope":["sdk"],"candidates":[{"id":"sdk:p:T1","project":"sdk","status":"Open","readiness":"unblocked_unknown","blockers":[]},{"id":"sdk:p:T2","project":"sdk","status":"Open","readiness":"unknown","blockers":[]}] }"#;

#[derive(Default)]
struct Journal {
    revision: u64,
    approved: bool,
    paths: Vec<String>,
    owner: Option<String>,
    generation: u64,
    expires_at: u64,
    cancelled: bool,
    commits: BTreeMap<String, String>,
}

impl ClaimJournal for Journal {
    fn revision(&mut self, _: &str) -> Result<u64, Error> {
        Ok(self.revision)
    }
    fn record_approval(&mut self, approval: &Approval, _: &str) -> Result<(), Error> {
        if self.approved {
            return Err(Error::Journal("approval already recorded".into()));
        }
        self.approved = true;
        self.revision += 1;
        assert_eq!(approval.receipt, "receipt");
        Ok(())
    }
    fn preview(&mut self, _: &str, revision: u64, paths: &[String]) -> Result<(), Error> {
        if revision != self.revision {
            return Err(Error::StaleRevision);
        }
        if !self.paths.is_empty()
            && paths.iter().any(|p| {
                self.paths.iter().any(|q| {
                    p == q || p.starts_with(&format!("{q}/")) || q.starts_with(&format!("{p}/"))
                })
            })
        {
            return Err(Error::ActiveClaim);
        }
        self.paths = paths.to_vec();
        Ok(())
    }
    fn claim(
        &mut self,
        _: &str,
        revision: u64,
        owner: &str,
        generation: u64,
        expires_at: u64,
        now: u64,
    ) -> Result<(), Error> {
        if revision != self.revision {
            return Err(Error::StaleRevision);
        }
        if expires_at <= now {
            return Err(Error::InvalidApproval("expired"));
        }
        if self.owner.is_some() && !self.cancelled && self.expires_at > now {
            return Err(Error::ActiveClaim);
        }
        self.owner = Some(owner.into());
        self.generation = generation;
        self.expires_at = expires_at;
        self.cancelled = false;
        Ok(())
    }
    fn cancel(&mut self, _: &str, generation: u64) -> Result<(), Error> {
        if self.generation != generation {
            return Err(Error::StaleRevision);
        }
        self.cancelled = true;
        Ok(())
    }
    fn commit(
        &mut self,
        _: &str,
        _: u64,
        generation: u64,
        idempotency: &str,
        receipt: &str,
        _: u64,
    ) -> Result<(), Error> {
        if let Some(old) = self.commits.get(idempotency) {
            return if old == receipt {
                Ok(())
            } else {
                Err(Error::Journal("idempotency conflict".into()))
            };
        }
        if self.cancelled || self.generation != generation {
            return Err(Error::StaleRevision);
        }
        self.commits.insert(idempotency.into(), receipt.into());
        Ok(())
    }
}

fn approval(task: &str) -> Approval {
    let (project, plan, local) = {
        let mut parts = task.split(':');
        (
            parts.next().unwrap(),
            parts.next().unwrap(),
            parts.next().unwrap(),
        )
    };
    Approval {
        approved: true,
        g2_approved: true,
        address: TaskAddress {
            portfolio_id: "ozma".into(),
            project_id: project.into(),
            plan_id: plan.into(),
            task_id: local.into(),
        },
        task_id: task.into(),
        snapshot_digest: "g1".into(),
        source_revisions: BTreeMap::from([("sdk".into(), "rev-1".into())]),
        expected_journal_revision: 0,
        workspace_paths: vec!["src/lib.rs".into()],
        owner: "operator-approved-worker".into(),
        generation: 1,
        expires_at: 50,
        now: 1,
        idempotency: "admission-1".into(),
        event_id: "event-1".into(),
        role_route_id: "route-local".into(),
        attempt_id: Some("attempt-1".into()),
        phase: "implementation".into(),
        evidence_refs: vec!["sha256:graph".into()],
        receipt: "receipt".into(),
    }
}

fn revisions() -> SourceRevisions {
    BTreeMap::from([("sdk".into(), "rev-1".into())])
}

#[test]
fn explicit_approval_binds_qualified_task_and_preserves_unknown_readiness() {
    let mut journal = Journal::default();
    let capability = admit(
        &mut journal,
        QUEUE,
        "g1",
        &revisions(),
        &approval("sdk:p:T1"),
    )
    .unwrap();
    assert_eq!(
        capability.address.journal_key().unwrap(),
        r#"{"portfolio_id":"ozma","project_id":"sdk","plan_id":"p","task_id":"T1"}"#
    );
    assert_eq!(capability.qualified_task_id, "sdk:p:T1");
    assert_eq!(capability.readiness, "unblocked_unknown");
    assert_eq!(capability.snapshot_digest, "g1");
    assert_eq!(journal.revision, 1);
}

#[test]
fn changed_snapshot_or_source_revision_refuses_before_journal_write() {
    let mut journal = Journal::default();
    assert_eq!(
        admit(
            &mut journal,
            QUEUE,
            "g2",
            &revisions(),
            &approval("sdk:p:T2")
        ),
        Err(Error::SnapshotChanged)
    );
    assert_eq!(
        admit(
            &mut journal,
            QUEUE,
            "g1",
            &BTreeMap::from([("sdk".into(), "rev-2".into())]),
            &approval("sdk:p:T2")
        ),
        Err(Error::SourceRevisionsChanged)
    );
    assert_eq!(journal.revision, 0);
}

#[test]
fn absent_approval_and_address_mismatch_refuse() {
    let mut journal = Journal::default();
    let mut no = approval("sdk:p:T2");
    no.approved = false;
    assert!(matches!(
        admit(&mut journal, QUEUE, "g1", &revisions(), &no),
        Err(Error::InvalidApproval(_))
    ));
    let mut no_g2 = approval("sdk:p:T2");
    no_g2.g2_approved = false;
    assert!(matches!(
        admit(&mut journal, QUEUE, "g1", &revisions(), &no_g2),
        Err(Error::InvalidApproval(_))
    ));
    let mut wrong = approval("sdk:p:T2");
    wrong.address.plan_id = "wrong".into();
    assert!(matches!(
        admit(&mut journal, QUEUE, "g1", &revisions(), &wrong),
        Err(Error::InvalidApproval(_))
    ));
    assert_eq!(journal.revision, 0);
}

#[test]
fn journal_revision_must_match_approval() {
    let mut journal = Journal {
        revision: 4,
        ..Journal::default()
    };
    assert_eq!(
        admit(
            &mut journal,
            QUEUE,
            "g1",
            &revisions(),
            &approval("sdk:p:T2")
        ),
        Err(Error::StaleRevision)
    );
    assert!(!journal.approved);
}
