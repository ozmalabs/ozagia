use ozagia_portfolio_admission::{
    admit, Approval, ClaimJournal, Error, SourceRevisions, TaskAddress,
};
use sha2::Digest;
use std::collections::BTreeMap;

const GRAPH: &str = r#"{"schema":"ozagia.portfolio.v1","snapshot_digest":"g1","members":[{"id":"sdk"}],"tasks":[{"id":"sdk:p:T1","project":"sdk","plan":"p","local_id":"T1","summary":"task one","status":"Open","readiness":"unblocked_unknown","blockers":[],"needs":[],"unknown_dependencies":[],"source":"plan.md","line":1},{"id":"sdk:p:T2","project":"sdk","plan":"p","local_id":"T2","summary":"task two","status":"Open","readiness":"unknown","blockers":[],"needs":[],"unknown_dependencies":[],"source":"plan.md","line":2}],"edges":[],"cycles":[],"counts":{}}"#;

#[derive(Default)]
struct Journal {
    revision: u64,
    approval: Option<Approval>,
    paths: Vec<String>,
    owner: Option<String>,
    generation: u64,
    expires_at: u64,
    cancelled: bool,
    commits: BTreeMap<String, String>,
    lose_approval_reply_once: bool,
    lose_claim_reply_once: bool,
}

impl ClaimJournal for Journal {
    fn ensure_approval(
        &mut self,
        approval: &Approval,
        _: &str,
        expected_revision: u64,
    ) -> Result<u64, Error> {
        if let Some(previous) = &self.approval {
            return if previous == approval {
                Ok(self.revision)
            } else {
                Err(Error::Journal("approval idempotency conflict".into()))
            };
        }
        if self.revision != expected_revision {
            return Err(Error::StaleRevision);
        }
        self.approval = Some(approval.clone());
        self.revision += 1;
        if self.lose_approval_reply_once {
            self.lose_approval_reply_once = false;
            return Err(Error::Journal("simulated lost approval reply".into()));
        }
        Ok(self.revision)
    }
    fn ensure_preview(&mut self, _: &str, revision: u64, paths: &[String]) -> Result<(), Error> {
        if revision != self.revision {
            return Err(Error::StaleRevision);
        }
        if self.paths == paths {
            return Ok(());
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
    fn ensure_claim(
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
            if self.owner.as_deref() == Some(owner)
                && self.generation == generation
                && self.expires_at == expires_at
            {
                return Ok(());
            }
            return Err(Error::ActiveClaim);
        }
        self.owner = Some(owner.into());
        self.generation = generation;
        self.expires_at = expires_at;
        self.cancelled = false;
        if self.lose_claim_reply_once {
            self.lose_claim_reply_once = false;
            return Err(Error::Journal("simulated lost claim reply".into()));
        }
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
        graph_artifact_digest: format!("{:x}", sha2::Sha256::digest(GRAPH.as_bytes())),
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
        GRAPH,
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
            GRAPH,
            "g2",
            &revisions(),
            &approval("sdk:p:T2")
        ),
        Err(Error::SnapshotChanged)
    );
    assert_eq!(
        admit(
            &mut journal,
            GRAPH,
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
        admit(&mut journal, GRAPH, "g1", &revisions(), &no),
        Err(Error::InvalidApproval(_))
    ));
    let mut no_g2 = approval("sdk:p:T2");
    no_g2.g2_approved = false;
    assert!(matches!(
        admit(&mut journal, GRAPH, "g1", &revisions(), &no_g2),
        Err(Error::InvalidApproval(_))
    ));
    let mut wrong = approval("sdk:p:T2");
    wrong.address.plan_id = "wrong".into();
    assert!(matches!(
        admit(&mut journal, GRAPH, "g1", &revisions(), &wrong),
        Err(Error::InvalidApproval(_))
    ));
    assert_eq!(journal.revision, 0);
}

#[test]
fn approval_and_claim_lost_replies_retry_without_duplicate_revision() {
    let mut journal = Journal {
        lose_approval_reply_once: true,
        ..Journal::default()
    };
    let request = approval("sdk:p:T1");
    assert!(matches!(
        admit(&mut journal, GRAPH, "g1", &revisions(), &request),
        Err(Error::Journal(_))
    ));
    assert_eq!(journal.revision, 1);
    let capability = admit(&mut journal, GRAPH, "g1", &revisions(), &request).unwrap();
    assert_eq!(journal.revision, 1);
    assert_eq!(capability.qualified_task_id, "sdk:p:T1");

    let mut second_journal = Journal {
        lose_claim_reply_once: true,
        ..Journal::default()
    };
    assert!(matches!(
        admit(&mut second_journal, GRAPH, "g1", &revisions(), &request),
        Err(Error::Journal(_))
    ));
    assert_eq!(second_journal.revision, 1);
    let retried = admit(&mut second_journal, GRAPH, "g1", &revisions(), &request).unwrap();
    assert_eq!(retried.qualified_task_id, "sdk:p:T1");
    assert_eq!(second_journal.revision, 1);
}

#[test]
fn queue_projection_refuses_ambiguous_ids_and_out_of_scope_members() {
    let mut duplicate: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
    let duplicate_task = duplicate["tasks"][0].clone();
    duplicate["tasks"]
        .as_array_mut()
        .unwrap()
        .push(duplicate_task);
    let duplicate = duplicate.to_string();
    let mut duplicate_approval = approval("sdk:p:T1");
    duplicate_approval.graph_artifact_digest =
        format!("{:x}", sha2::Sha256::digest(duplicate.as_bytes()));
    let mut journal = Journal::default();
    assert_eq!(
        admit(
            &mut journal,
            &duplicate,
            "g1",
            &revisions(),
            &duplicate_approval
        ),
        Err(Error::TaskNotCandidate)
    );
    let mut out_of_scope_graph: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
    out_of_scope_graph["members"] = serde_json::json!([]);
    let out_of_scope = out_of_scope_graph.to_string();
    let mut out_of_scope_approval = approval("sdk:p:T1");
    out_of_scope_approval.graph_artifact_digest =
        format!("{:x}", sha2::Sha256::digest(out_of_scope.as_bytes()));
    assert_eq!(
        admit(
            &mut journal,
            &out_of_scope,
            "g1",
            &revisions(),
            &out_of_scope_approval
        ),
        Err(Error::InvalidQueue)
    );
    assert_eq!(
        admit(
            &mut journal,
            &duplicate,
            "g1",
            &revisions(),
            &approval("sdk:p:T1")
        ),
        Err(Error::GraphChanged)
    );
    assert_eq!(journal.revision, 0);
}

#[test]
fn invalid_workspace_paths_are_rejected_before_journal_writes() {
    for path in ["../outside", "/etc/passwd", "src/../secret", "src//lib.rs"] {
        let mut request = approval("sdk:p:T1");
        request.workspace_paths = vec![path.into()];
        let mut journal = Journal::default();
        assert!(
            matches!(
                admit(&mut journal, GRAPH, "g1", &revisions(), &request),
                Err(Error::InvalidApproval(_))
            ),
            "accepted unsafe workspace path {path:?}"
        );
        assert!(journal.approval.is_none());
    }
    let mut duplicate = approval("sdk:p:T1");
    duplicate.workspace_paths = vec!["src/lib.rs".into(), "src\\lib.rs".into()];
    let mut journal = Journal::default();
    assert!(matches!(
        admit(&mut journal, GRAPH, "g1", &revisions(), &duplicate),
        Err(Error::InvalidApproval(_))
    ));
    assert!(journal.approval.is_none());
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
            GRAPH,
            "g1",
            &revisions(),
            &approval("sdk:p:T2")
        ),
        Err(Error::StaleRevision)
    );
    assert!(journal.approval.is_none());
}
