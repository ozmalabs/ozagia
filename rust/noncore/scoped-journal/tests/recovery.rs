#![cfg(unix)]
use ozagia_portfolio_admission::{
    scoped::{Grant, Lease, Writer},
    Approval, Error, TaskAddress,
};
use ozagia_portfolio_queue::ScheduleInputs;
use ozagia_project_task_journal::{AppendReceipt, Event, FileJournal};
use ozagia_scoped_journal::{append_scoped, AuthorityView};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs, os::unix::fs::DirBuilderExt, path::PathBuf};

const GRAPH: &str = r#"{"schema":"ozagia.portfolio.v1","snapshot_digest":"s","source_vector":[{"id":"demo","declared":"r","observed":"r","dirty_digest":"clean","plans":[]}],"members":[{"id":"demo"}],"tasks":[{"id":"demo:p:T","project":"demo","plan":"p","local_id":"T","summary":"fixture","status":"Open","readiness":"unblocked_unknown","source_revision_state":"current","blockers":[],"needs":[],"unknown_dependencies":[],"source":"plan.md","line":1}],"edges":[],"cycles":[],"counts":{}}"#;

struct Case {
    dir: PathBuf,
    grant: Grant,
}
impl Drop for Case {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}
impl Case {
    fn new(name: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("scoped-{}-{name}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let request = Approval {
            approved: true,
            g2_approved: true,
            address: TaskAddress {
                portfolio_id: "fixture".into(),
                project_id: "demo".into(),
                plan_id: "p".into(),
                task_id: "T".into(),
            },
            task_id: "demo:p:T".into(),
            snapshot_digest: "s".into(),
            graph_artifact_digest: format!("{:x}", Sha256::digest(GRAPH.as_bytes())),
            source_revisions: BTreeMap::from([("demo".into(), "r".into())]),
            expected_journal_revision: 0,
            workspace_paths: vec!["src/example.rs".into()],
            owner: "fixture-worker".into(),
            generation: 1,
            expires_at: 40,
            now: 2,
            idempotency: "claim".into(),
            event_id: "event".into(),
            role_route_id: "local".into(),
            attempt_id: Some("one".into()),
            phase: "fixture".into(),
            evidence_refs: vec!["fixture".into()],
            receipt: "fixture-receipt".into(),
        };
        Self {
            dir,
            grant: Grant {
                issuer: "fixture-issuer".into(),
                operator_ref: "fixture-op".into(),
                g2_ref: "fixture-g2".into(),
                inventory_ref: "fixture-inventory".into(),
                writer: "only-writer".into(),
                lease: Lease {
                    host: "fixture-host".into(),
                    epoch: 1,
                    expires_at: 50,
                },
                request,
            },
        }
    }
    fn journal(&self) -> FileJournal {
        FileJournal::new(self.dir.join("journal.jsonl"))
    }
    fn append(&self, now: Option<u64>) -> Result<AppendReceipt, Error> {
        let grant = &self.grant;
        let req = &grant.request;
        let writers = [Writer {
            project: "demo".into(),
            id: "only-writer".into(),
            paths: vec!["src/example.rs".into()],
        }];
        let schedule = ScheduleInputs {
            schema: "ozagia.portfolio-schedule-input.v1".into(),
            snapshot_digest: "s".into(),
            capacity: Some(1),
            budget_remaining: Some(1),
            budget_unit: "steps".into(),
            task_costs: BTreeMap::from([("demo:p:T".into(), 1)]),
        };
        let view = AuthorityView {
            issuer: "fixture-issuer",
            inventory: "fixture-inventory",
            writers: &writers,
            lease: &grant.lease,
            grant,
            schedule: &schedule,
            now: 3,
        };
        append_scoped(
            &self.journal(),
            view,
            GRAPH,
            "s",
            &req.source_revisions,
            req,
            |_| now,
        )
        .map(|(_, r)| r)
    }
    fn task(&self) -> String {
        self.grant.request.address.journal_key().unwrap()
    }
}

#[test]
fn durable_scoped_retry_preserves_single_claim_and_provenance() {
    let case = Case::new("retry");
    let first = case.append(Some(4)).unwrap();
    let retry = case.append(Some(6)).unwrap();
    assert!(retry.duplicate && !first.duplicate);
    assert_eq!(retry.record_hash, first.record_hash);
    let state = case.journal().replay().unwrap();
    assert_eq!(state.events.len(), 1);
    assert_eq!(
        case.journal().append(&state.events[0], 7),
        Err(ozagia_project_task_journal::Error::Fenced)
    );
    let Event::QualifiedClaim {
        admission: Some(a), ..
    } = &state.events[0]
    else {
        panic!()
    };
    assert_eq!(a.operator_approval_ref, "fixture-op");
    assert_eq!(a.g2_approval_ref, "fixture-g2");
    assert_eq!(a.authority_scope_sha256.as_ref().unwrap().len(), 64);
}

#[test]
fn cancelled_or_consumed_claim_cannot_reenter_via_receipt() {
    for cancelled in [false, true] {
        let case = Case::new("cancel");
        case.append(Some(4)).unwrap();
        let task = case.task();
        let event = if cancelled {
            Event::Cancel {
                task,
                generation: 1,
            }
        } else {
            Event::Commit {
                task,
                revision: 0,
                generation: 1,
                idempotency: "done".into(),
                receipt: "proof".into(),
            }
        };
        case.journal().append(&event, 5).unwrap();
        let reason = if cancelled {
            "Cancelled"
        } else {
            "StaleRevision"
        };
        assert_eq!(case.append(Some(6)), Err(Error::Journal(reason.into())));
        assert_eq!(case.journal().replay().unwrap().events.len(), 2);
    }
}

#[test]
fn locked_fence_rechecks_expiry_and_revocation() {
    let case = Case::new("deny");
    for now in [None, Some(1), Some(40), Some(50)] {
        assert!(case.append(now).is_err());
        assert!(!case.dir.join("journal.jsonl").exists());
    }
    case.append(Some(4)).unwrap();
    for now in [None, Some(40)] {
        assert!(case.append(now).is_err());
    }
    assert_eq!(case.journal().replay().unwrap().events.len(), 1);
}

#[test]
fn changed_lease_epoch_cannot_reuse_durable_identity() {
    let mut case = Case::new("epoch");
    case.append(Some(4)).unwrap();
    case.grant.lease.epoch += 1;
    assert_eq!(
        case.append(Some(5)),
        Err(Error::Journal("IdempotencyConflict".into()))
    );
    assert_eq!(case.journal().replay().unwrap().events.len(), 1);
}
