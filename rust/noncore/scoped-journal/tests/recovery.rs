#![cfg(unix)]
use ed25519_dalek::{Signer, SigningKey};
use ozagia_portfolio_admission::{
    scoped::{Grant, Lease, Writer},
    Approval, Error, TaskAddress,
};
use ozagia_portfolio_queue::ScheduleInputs;
use ozagia_project_task_journal::{AppendReceipt, Event, FileJournal};
use ozagia_scoped_journal::lifecycle::{verdict_bytes, Step};
use ozagia_scoped_journal::{
    policy::{Checkpoint, Policy, PolicyStore},
    review_bytes, AuthorityView, Role, Signatures, Trust,
};
use sha2::{Digest, Sha256};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::io::AsRawFd;
use std::{collections::BTreeMap, fs, os::unix::fs::DirBuilderExt, path::PathBuf};

const GRAPH: &str = r#"{"schema":"ozagia.portfolio.v1","snapshot_digest":"s","source_vector":[{"id":"demo","declared":"r","observed":"r","dirty_digest":"clean","plans":[]}],"members":[{"id":"demo"}],"tasks":[{"id":"demo:p:T","project":"demo","plan":"p","local_id":"T","summary":"fixture","status":"Open","readiness":"unblocked_unknown","source_revision_state":"current","blockers":[],"needs":[],"unknown_dependencies":[],"source":"plan.md","line":1}],"edges":[],"cycles":[],"counts":{}}"#;

use ozagia_scoped_journal::JournalHead;
use std::cell::RefCell;
struct Case {
    head: RefCell<JournalHead>,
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
        fs::DirBuilder::new()
            .mode(0o700)
            .create(dir.join("work"))
            .unwrap();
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
            head: RefCell::new(JournalHead::Genesis),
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
        self.submit(now, "valid")
    }
    fn submit(&self, now: Option<u64>, fault: &str) -> Result<AppendReceipt, Error> {
        self.transition(now, fault, Step::Claim)
    }
    fn transition(
        &self,
        now: Option<u64>,
        fault: &str,
        step: Step,
    ) -> Result<AppendReceipt, Error> {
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
        // Public fixture seeds only, never installed in a host trust store.
        let [issuer, operator, g2] = [1, 2, 3].map(|n| SigningKey::from_bytes(&[n; 32]));
        let mut trust = Trust {
            issuer_id: view.issuer.into(),
            epoch: 1,
            issuer: issuer.verifying_key().to_bytes(),
            operator: operator.verifying_key().to_bytes(),
            g2: g2.verifying_key().to_bytes(),
        };
        let sign = |key: &SigningKey, role| {
            key.sign(&review_bytes(&view, &trust, role).unwrap())
                .to_bytes()
        };
        let mut proof = Signatures {
            issuer: sign(&issuer, Role::Issuer),
            operator: sign(&operator, Role::Operator),
            g2: sign(&g2, Role::G2),
        };
        let wrong_role = sign(&g2, Role::Operator);
        let mut changed = grant.clone();
        let mut view = view;
        match fault {
            "issuer" => proof.issuer[0] ^= 1,
            "operator" => proof.operator = [0; 64],
            "g2" => proof.g2 = wrong_role,
            "rotate" => trust.epoch += 1,
            "duplicate" => trust.g2 = trust.operator,
            "replace" => trust.issuer = SigningKey::from_bytes(&[9; 32]).verifying_key().to_bytes(),
            "scope" => {
                changed.writer = "other".into();
                view.grant = &changed;
            }
            "review" => {
                changed.g2_ref = "other".into();
                view.grant = &changed;
            }
            "valid" | "revoked" => (),
            other if other.starts_with("policy-") => (),
            _ => panic!(),
        }
        let directory = self.dir.join("trust");
        if !directory.exists() {
            fs::DirBuilder::new()
                .mode(0o700)
                .create(&directory)
                .unwrap();
        }
        let file = directory.join("policy.json");
        let root = SigningKey::from_bytes(&[4; 32]);
        let mut policy = Policy {
            rubric: Sha256::digest(RUBRIC).into(),
            verifier: SigningKey::from_bytes(&[5; 32]).verifying_key().to_bytes(),
            trust: trust.clone(),
            portfolio_id: "fixture".into(),
            project_id: "demo".into(),
            valid_from: 1,
            expires_at: 60,
            revoked_receipts: vec![],
            suspended: false,
        };
        match fault {
            "policy-revoke" => policy.revoked_receipts.push(req.receipt.clone()),
            "policy-suspend" => policy.suspended = true,
            "policy-project" => policy.project_id = "other".into(),
            "policy-expire" => policy.expires_at = 39,
            "policy-rotate" => {
                policy.trust.epoch += 1;
                policy.trust.issuer = SigningKey::from_bytes(&[8; 32]).verifying_key().to_bytes();
            }
            _ => (),
        }
        let mut signature = root.sign(&policy.review_bytes().unwrap()).to_bytes();
        if fault == "policy-signature" {
            signature[0] ^= 1;
        }
        let bytes = serde_json::to_vec(
            &serde_json::json!({"policy":policy,"signature":signature.to_vec()}),
        )
        .unwrap();
        let mut checkpoint = Checkpoint {
            root: root.verifying_key().to_bytes(),
            epoch: policy.trust.epoch,
            digest: Sha256::digest(&bytes).into(),
        };
        if fault == "policy-rollback" {
            checkpoint.epoch += 1;
        }
        if fault == "policy-substitute" {
            checkpoint.digest[0] ^= 1;
        }
        if !matches!(fault, "policy-reopen" | "policy-missing" | "policy-locked") {
            fs::write(&file, &bytes).unwrap();
            fs::set_permissions(
                &file,
                fs::Permissions::from_mode(if fault == "policy-mode" { 0o660 } else { 0o600 }),
            )
            .unwrap();
        }
        if fault == "policy-symlink" {
            let original = directory.join("original");
            fs::rename(&file, &original).unwrap();
            std::os::unix::fs::symlink(original, &file).unwrap();
        }
        if fault == "policy-hardlink" {
            fs::hard_link(&file, directory.join("alias")).unwrap();
        }
        let head = self.head.borrow().clone();
        PolicyStore {
            head: &head,
            workspace: &self.dir.join("work"),
            directory: &directory,
            checkpoint: &checkpoint,
        }
        .append(
            (&self.journal(), step),
            &proof,
            view,
            ozagia_scoped_journal::Portfolio {
                graph: GRAPH,
                snapshot: "s",
                revisions: &req.source_revisions,
            },
            req,
            |_, pin| {
                if fault == "policy-race" {
                    fs::write(&file, b"changed").unwrap();
                }
                if fault == "revoked" || pin != &checkpoint {
                    None
                } else {
                    now
                }
            },
        )
        .map(|(_, r)| {
            if !r.duplicate {
                self.head.borrow_mut().confirm(&r).unwrap();
            }
            r
        })
    }
    fn task(&self) -> String {
        self.grant.request.address.journal_key().unwrap()
    }
}

#[test]
fn policy_reopen_and_revocation_preserve_history() {
    let case = Case::new("persist");
    case.append(Some(4)).unwrap();
    assert!(case.submit(Some(5), "policy-reopen").unwrap().duplicate);
    let lock = fs::File::open(case.dir.join("trust")).unwrap();
    // SAFETY: the directory file remains open until the explicit drop.
    assert_eq!(
        unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
        0
    );
    assert!(case.submit(Some(5), "policy-locked").is_err());
    drop(lock);
    assert!(case.submit(Some(5), "policy-reopen").unwrap().duplicate);
    for fault in [
        "policy-revoke",
        "policy-suspend",
        "policy-rotate",
        "policy-race",
    ] {
        assert!(case.submit(Some(6), fault).is_err(), "{fault}");
        assert_eq!(case.journal().replay().unwrap().events.len(), 1);
    }
}

#[test]
fn policy_rejects_rollback_substitution_and_invalid_scope() {
    for fault in [
        "policy-missing",
        "policy-mode",
        "policy-symlink",
        "policy-hardlink",
        "policy-rollback",
        "policy-substitute",
        "policy-signature",
        "policy-project",
        "policy-expire",
        "policy-race",
    ] {
        let case = Case::new(fault);
        assert!(case.submit(Some(4), fault).is_err(), "{fault}");
        assert!(!case.dir.join("journal.jsonl").exists());
    }
}

#[test]
fn signed_roles_and_trust_epoch_are_mandatory_before_append() {
    let case = Case::new("roles");
    for fault in [
        "issuer",
        "operator",
        "g2",
        "rotate",
        "duplicate",
        "replace",
        "scope",
        "review",
    ] {
        assert_eq!(
            case.submit(Some(4), fault),
            Err(Error::InvalidApproval("invalid independent reviews")),
            "{fault}"
        );
        assert!(!case.dir.join("journal.jsonl").exists());
    }
}

#[test]
fn signed_replay_rechecks_external_trust_under_lock() {
    let case = Case::new("revoke-trust");
    case.append(Some(4)).unwrap();
    let before = fs::read(case.dir.join("journal.jsonl")).unwrap();
    assert_eq!(
        case.submit(Some(5), "revoked"),
        Err(Error::Journal("Fenced".into()))
    );
    assert!(case.submit(Some(6), "operator").is_err());
    assert_eq!(before, fs::read(case.dir.join("journal.jsonl")).unwrap());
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
        if cancelled {
            case.head
                .borrow_mut()
                .confirm(&case.journal().append(&event, 5).unwrap())
                .unwrap();
        } else {
            assert_eq!(
                case.journal().append(&event, 5),
                Err(ozagia_project_task_journal::Error::Fenced)
            );
            let (workspace, receipt) = exercise(&case, true);
            case.transition(
                Some(10),
                "policy-reopen",
                Step::Commit {
                    workspace,
                    verdict_receipt: receipt,
                },
            )
            .unwrap();
        }
        let reason = if cancelled {
            "Cancelled"
        } else {
            "StaleRevision"
        };
        assert_eq!(case.append(Some(11)), Err(Error::Journal(reason.into())));
        assert_eq!(
            case.journal().replay().unwrap().events.len(),
            if cancelled { 2 } else { 6 }
        );
    }
}

// Independent reader: no writer-provided result or digest, no signing keys.
const RUBRIC: &str = r#"import hashlib, pathlib
data = pathlib.Path('src/example.rs').read_bytes()
print(hashlib.sha256(data).hexdigest())
print('pass' if data == b'pub const LIMIT: usize = 4;\n' else 'fail')"#;

fn exercise(case: &Case, expected_pass: bool) -> ([u8; 32], String) {
    let path = case.dir.join("work/src/example.rs");
    fs::create_dir(case.dir.join("work/src")).unwrap();
    fs::write(&path, b"// initial\n").unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
    let base = Sha256::digest(fs::read(&path).unwrap()).into();
    case.transition(Some(5), "policy-reopen", Step::Decision)
        .unwrap();
    case.transition(Some(6), "policy-reopen", Step::Start { base })
        .unwrap();
    let limit = if expected_pass { 4 } else { 5 };
    fs::write(&path, format!("pub const LIMIT: usize = {limit};\n")).unwrap();
    // The previous client left only the durable start and the product.
    let state = case.head.borrow().recover(&case.journal()).unwrap();
    assert_eq!(state.events.len(), 3);
    assert!(case
        .transition(Some(7), "policy-reopen", Step::Start { base })
        .is_err());
    let workspace = Sha256::digest(fs::read(&path).unwrap()).into();
    case.transition(Some(7), "policy-reopen", Step::Reconciled { workspace })
        .unwrap();
    let passed = verify_product(case, &path);
    assert_eq!(passed, expected_pass);
    signed_verdict(case, &state.events[0], workspace, passed)
}

fn verify_product(case: &Case, path: &std::path::Path) -> bool {
    let report = std::process::Command::new("/usr/bin/python3")
        .env_clear()
        .current_dir(case.dir.join("work"))
        .args(["-IB", "-c", RUBRIC])
        .output()
        .unwrap();
    assert!(report.status.success());
    let output = String::from_utf8(report.stdout).unwrap();
    let mut lines = output.lines();
    assert_eq!(
        lines.next().unwrap(),
        format!("{:x}", Sha256::digest(fs::read(path).unwrap()))
    );
    match lines.next() {
        Some("pass") => true,
        Some("fail") => false,
        _ => panic!("missing verifier result"),
    }
}

fn signed_verdict(
    case: &Case,
    claim: &Event,
    workspace: [u8; 32],
    passed: bool,
) -> ([u8; 32], String) {
    let rubric = Sha256::digest(RUBRIC).into();
    let verifier = SigningKey::from_bytes(&[5; 32]);
    let bytes = verdict_bytes(claim, &workspace, &rubric, passed).unwrap();
    let signature = verifier.sign(&bytes).to_bytes();
    let wrong = verifier
        .sign(&verdict_bytes(claim, &workspace, &[0; 32], passed).unwrap())
        .to_bytes();
    assert!(case
        .transition(
            Some(8),
            "policy-reopen",
            Step::Verdict {
                workspace,
                rubric: [0; 32],
                passed,
                signature: wrong
            }
        )
        .is_err());
    assert!(case
        .transition(
            Some(8),
            "policy-reopen",
            Step::Verdict {
                workspace,
                rubric,
                passed: !passed,
                signature
            }
        )
        .is_err());
    let receipt = case
        .transition(
            Some(9),
            "policy-reopen",
            Step::Verdict {
                workspace,
                rubric,
                passed,
                signature,
            },
        )
        .unwrap();
    (workspace, receipt.receipt_id.unwrap())
}

#[test]
fn rejected_attempt_allows_only_one_separately_bound_repair() {
    for success in [true, false] {
        let mut case = Case::new("bounded");
        case.append(Some(4)).unwrap();
        let (base, prior) = exercise(&case, false);
        let task = case.task();
        let next = |case: &mut Case, n: u64, receipt: &str| {
            let req = &mut case.grant.request;
            req.generation = n;
            req.receipt = format!("receipt-{n}");
            req.idempotency = format!("claim-{n}");
            req.event_id = format!("event-{n}");
            req.attempt_id = Some(format!("attempt-{n}"));
            req.evidence_refs = vec![format!("repair:{receipt}")];
        };
        next(&mut case, 2, &prior);
        assert!(case.submit(Some(10), "policy-reopen").is_err());
        let cancellation = case
            .journal()
            .append(
                &Event::Cancel {
                    task: task.clone(),
                    generation: 1,
                },
                11,
            )
            .unwrap();
        case.head.borrow_mut().confirm(&cancellation).unwrap();
        next(&mut case, 2, "wrong");
        assert!(case.submit(Some(12), "policy-reopen").is_err());
        next(&mut case, 2, &prior);
        case.submit(Some(13), "policy-reopen").unwrap();
        case.transition(Some(14), "policy-reopen", Step::Decision)
            .unwrap();
        let file = case.dir.join("work/src/example.rs");
        let rejected = fs::read(&file).unwrap();
        fs::write(&file, b"other").unwrap();
        assert!(case
            .transition(
                Some(15),
                "policy-reopen",
                Step::Start {
                    base: Sha256::digest(b"other").into()
                }
            )
            .is_err());
        fs::write(&file, rejected).unwrap();
        case.transition(Some(16), "policy-reopen", Step::Start { base })
            .unwrap();
        let limit = if success { 4 } else { 6 };
        fs::write(&file, format!("pub const LIMIT: usize = {limit};\n")).unwrap();
        let workspace = Sha256::digest(fs::read(&file).unwrap()).into();
        case.transition(Some(17), "policy-reopen", Step::Reconciled { workspace })
            .unwrap();
        let state = case.journal().replay().unwrap();
        let claim = &state.events[6];
        let rubric = Sha256::digest(RUBRIC).into();
        let passed = verify_product(&case, &file);
        assert_eq!(passed, success);
        let signature = SigningKey::from_bytes(&[5; 32])
            .sign(&verdict_bytes(claim, &workspace, &rubric, passed).unwrap())
            .to_bytes();
        let receipt = case
            .transition(
                Some(18),
                "policy-reopen",
                Step::Verdict {
                    workspace,
                    rubric,
                    passed,
                    signature,
                },
            )
            .unwrap()
            .receipt_id
            .unwrap();
        if passed {
            case.transition(
                Some(19),
                "policy-reopen",
                Step::Commit {
                    workspace,
                    verdict_receipt: receipt,
                },
            )
            .unwrap();
            assert_eq!(case.journal().replay().unwrap().revisions[&task], 1);
        } else {
            let cancellation = case
                .journal()
                .append(
                    &Event::Cancel {
                        task: task.clone(),
                        generation: 2,
                    },
                    19,
                )
                .unwrap();
            case.head.borrow_mut().confirm(&cancellation).unwrap();
            next(&mut case, 3, &receipt);
            assert_eq!(
                case.submit(Some(20), "policy-reopen"),
                Err(Error::Journal("Fenced".into()))
            );
            assert_eq!(case.journal().replay().unwrap().revisions[&task], 0);
        }
        assert_eq!(case.journal().replay().unwrap().events.len(), 12);
    }
}

#[test]
fn checkpoint_refuses_torn_rolled_back_and_unconfirmed_history() {
    if let Some(root) = std::env::var_os("OZAGIA_SCOPED_RESTART_FIXTURE") {
        let root = PathBuf::from(root);
        assert_eq!(root.parent(), Some(std::env::temp_dir().as_path()));
        assert!(root
            .file_name()
            .unwrap()
            .to_str()
            .unwrap()
            .starts_with("scoped-"));
        let head: JournalHead =
            serde_json::from_slice(&fs::read(root.join("checkpoint.json")).unwrap()).unwrap();
        let state = head
            .recover(&FileJournal::new(root.join("journal.jsonl")))
            .unwrap();
        assert_eq!(state.events.len(), 2);
        return;
    }
    let case = Case::new("checkpoint");
    let journal = case.journal();
    let path = journal.path();
    let first = case.append(Some(4)).unwrap();
    let prior = case.head.borrow().clone();
    let one = fs::read(path).unwrap();
    let second = case
        .transition(Some(5), "policy-reopen", Step::Decision)
        .unwrap();
    let mut other = JournalHead::Confirmed {
        seq: 1,
        hash: "0".repeat(64),
    };
    assert!(other.confirm(&second).is_err());
    let both = fs::read(path).unwrap();
    let current = case.head.borrow().clone();
    // Reconstruct the expected events in a separate deterministic fixture,
    // without deriving them from the journal under recovery.
    let reference = Case::new("checkpoint-reference");
    assert_eq!(reference.append(Some(4)).unwrap(), first);
    assert_eq!(
        reference
            .transition(Some(5), "policy-reopen", Step::Decision)
            .unwrap(),
        second
    );
    let events = reference
        .head
        .borrow()
        .recover(&reference.journal())
        .unwrap()
        .events;
    let mut lagging = prior.clone();
    let mut altered = second.clone();
    altered.receipt_id = Some("different".into());
    let mut repeated = second.clone();
    repeated.duplicate = true;
    for (expected, ack) in [
        (&events[0], &second),
        (&events[1], &altered),
        (&events[1], &repeated),
    ] {
        assert!(lagging
            .recover_acknowledged(&journal, expected, ack)
            .is_err());
        assert_eq!(lagging, prior);
    }
    let mut genesis = JournalHead::Genesis;
    assert!(genesis
        .recover_acknowledged(&journal, &events[0], &first)
        .is_err());
    assert_eq!(genesis, JournalHead::Genesis);
    lagging
        .recover_acknowledged(&journal, &events[1], &second)
        .unwrap();
    assert_eq!(lagging, current);
    assert!(lagging
        .recover_acknowledged(&journal, &events[1], &second)
        .is_err());
    assert_eq!(fs::read(path).unwrap(), both);
    fs::write(
        case.dir.join("checkpoint.json"),
        serde_json::to_vec(&current).unwrap(),
    )
    .unwrap();
    let child = std::process::Command::new(std::env::current_exe().unwrap())
        .env("OZAGIA_SCOPED_RESTART_FIXTURE", &case.dir)
        .args([
            "--exact",
            "checkpoint_refuses_torn_rolled_back_and_unconfirmed_history",
            "--test-threads=1",
        ])
        .output()
        .unwrap();
    assert!(child.status.success() && String::from_utf8_lossy(&child.stdout).contains("1 passed;"));
    let duplicate = case.submit(Some(6), "policy-reopen").unwrap();
    assert!(duplicate.duplicate);
    assert!(case.head.borrow_mut().confirm(&duplicate).is_err());
    assert!(case.head.borrow_mut().confirm(&first).is_err());
    assert!(prior.recover(&journal).is_err());
    assert_eq!(current.recover(&journal).unwrap().events.len(), 2);
    let mut blank = both.clone();
    blank.push(b'\n');
    fs::write(path, &blank).unwrap();
    assert!(current.recover(&journal).is_err());
    assert!(case.submit(Some(7), "policy-reopen").is_err());
    assert_eq!(fs::read(path).unwrap(), blank);
    for damaged in [
        &both[..both.len() - 1],
        &one[..],
        &one[..one.len() - 1],
        &[],
    ] {
        fs::write(path, damaged).unwrap();
        let mut stale = prior.clone();
        assert!(stale
            .recover_acknowledged(&journal, &events[1], &second)
            .is_err());
        assert_eq!(stale, prior);
        assert!(current.recover(&journal).is_err());
        assert!(case.submit(Some(7), "policy-reopen").is_err());
        if !damaged.is_empty() && !damaged.ends_with(b"\n") {
            assert!(journal.replay().is_err());
        }
        assert_eq!(fs::read(path).unwrap(), damaged);
    }
    fs::remove_file(path).unwrap();
    assert!(case.submit(Some(8), "policy-reopen").is_err());
    assert!(!path.exists());
}

#[test]
fn changed_product_after_verdict_cannot_commit() {
    let case = Case::new("drift");
    case.append(Some(4)).unwrap();
    let (workspace, verdict_receipt) = exercise(&case, true);
    fs::write(case.dir.join("work/src/example.rs"), b"// drift\n").unwrap();
    assert_eq!(
        case.transition(
            Some(10),
            "policy-reopen",
            Step::Commit {
                workspace,
                verdict_receipt
            }
        ),
        Err(Error::Journal("Fenced".into()))
    );
    assert_eq!(case.journal().replay().unwrap().events.len(), 5);
}

#[test]
fn scoped_commit_requires_current_policy_and_exact_independent_verdict() {
    for passed in [true, false] {
        let case = Case::new("outcome");
        case.append(Some(4)).unwrap();
        assert!(case
            .transition(
                Some(5),
                "policy-reopen",
                Step::Commit {
                    workspace: [0; 32],
                    verdict_receipt: "none".into()
                }
            )
            .is_err());
        let (workspace, receipt) = exercise(&case, passed);
        for (fault, product, verdict) in [
            ("policy-reopen", [0; 32], receipt.clone()),
            ("policy-reopen", workspace, "wrong".into()),
            ("revoked", workspace, receipt.clone()),
            ("policy-revoke", workspace, receipt.clone()),
        ] {
            assert!(case
                .transition(
                    Some(10),
                    fault,
                    Step::Commit {
                        workspace: product,
                        verdict_receipt: verdict
                    }
                )
                .is_err());
        }
        if !passed {
            assert!(case
                .transition(
                    Some(10),
                    "valid",
                    Step::Commit {
                        workspace,
                        verdict_receipt: receipt
                    }
                )
                .is_err());
        }
        assert_eq!(case.journal().replay().unwrap().events.len(), 5);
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
