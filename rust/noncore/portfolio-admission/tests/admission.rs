use ozagia_portfolio_admission::scoped::{admit_scheduled, Grant, Lease, LockedAuthority, Writer};
use ozagia_portfolio_admission::{
    admit, Approval, ApprovedClaim, ClaimJournal, Error, SourceRevisions, TaskAddress,
};
use serde::Deserialize;
use sha2::Digest;
use std::collections::BTreeMap;
use std::io::Write;
use std::process::{Command, Stdio};

const GRAPH: &str = r#"{"schema":"ozagia.portfolio.v1","snapshot_digest":"g1","source_vector":[{"id":"sdk","declared":"rev-1","observed":"rev-1","dirty_digest":"clean-digest","plans":[]}],"members":[{"id":"sdk"}],"tasks":[{"id":"sdk:p:T1","project":"sdk","plan":"p","local_id":"T1","summary":"task one","status":"Open","readiness":"unblocked_unknown","source_revision_state":"current","blockers":[],"needs":[],"unknown_dependencies":[],"source":"plan.md","line":1},{"id":"sdk:p:T2","project":"sdk","plan":"p","local_id":"T2","summary":"task two","status":"Open","readiness":"unknown","source_revision_state":"current","blockers":[],"needs":[],"unknown_dependencies":[],"source":"plan.md","line":2}],"edges":[],"cycles":[],"counts":{}}"#;

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum B2Event {
    QualifiedClaim {
        task: String,
        address: TaskAddress,
        snapshot_digest: String,
        source_revisions: SourceRevisions,
        revision: u64,
        paths: Vec<String>,
        owner: String,
        generation: u64,
        expires_at: u64,
        idempotency: String,
        receipt: String,
    },
}

#[derive(Default)]
struct Journal {
    revision: u64,
    qualified_claim: Option<ApprovedClaim>,
    wire_event: Option<String>,
    paths: Vec<String>,
    owner: Option<String>,
    generation: u64,
    expires_at: u64,
    cancelled: bool,
    commits: BTreeMap<String, String>,
    lose_claim_reply_once: bool,
}

impl ClaimJournal for Journal {
    fn ensure_qualified_claim(&mut self, claim: &ApprovedClaim) -> Result<(), Error> {
        if let Some(previous) = &self.qualified_claim {
            return if previous == claim {
                Ok(())
            } else {
                Err(Error::Journal("qualified claim conflict".into()))
            };
        }
        if self.revision != claim.expected_revision {
            return Err(Error::StaleRevision);
        }
        if claim.expires_at <= claim.now {
            return Err(Error::InvalidApproval("expired"));
        }
        if self.owner.is_some() && !self.cancelled && self.expires_at > claim.now {
            return Err(Error::ActiveClaim);
        }
        self.wire_event = Some(claim.qualified_claim_event_json()?);
        self.qualified_claim = Some(claim.clone());
        self.paths = claim.paths.clone();
        self.owner = Some(claim.owner.clone());
        self.generation = claim.generation;
        self.expires_at = claim.expires_at;
        self.cancelled = false;
        if self.lose_claim_reply_once {
            self.lose_claim_reply_once = false;
            return Err(Error::Journal("simulated lost claim reply".into()));
        }
        Ok(())
    }

    fn cancel(&mut self, task_key: &str, generation: u64) -> Result<(), Error> {
        if self
            .qualified_claim
            .as_ref()
            .map(|claim| claim.task_key.as_str())
            != Some(task_key)
        {
            return Err(Error::InvalidAddress);
        }
        if self.generation != generation {
            return Err(Error::StaleRevision);
        }
        self.cancelled = true;
        Ok(())
    }

    fn commit(
        &mut self,
        task_key: &str,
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
        if self
            .qualified_claim
            .as_ref()
            .map(|claim| claim.task_key.as_str())
            != Some(task_key)
            || self.cancelled
            || self.generation != generation
        {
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

struct FixtureHost {
    capacity: u32,
    grant: Option<Grant>,
    lease: Lease,
    writers: Vec<Writer>,
    journal: Journal,
    now: u64,
    revoked_at_append: bool,
}

impl LockedAuthority for FixtureHost {
    fn current_schedule(&self) -> ozagia_portfolio_queue::ScheduleInputs {
        let mut schedule = schedule_inputs("g1");
        schedule.capacity = Some(self.capacity);
        schedule
    }
    fn now(&self) -> u64 {
        self.now
    }
    fn trusted_issuer(&self) -> &str {
        "fixture-issuer"
    }
    fn current_lease(&self) -> Option<&Lease> {
        Some(&self.lease)
    }
    fn accepted_inventory(&self) -> Option<(&str, &[Writer])> {
        Some(("fixture-inventory", &self.writers))
    }
    fn verified_grant(&self, receipt: &str) -> Option<&Grant> {
        self.grant.as_ref().filter(|g| g.request.receipt == receipt)
    }
    fn append_if_current(
        &mut self,
        grant: &Grant,
        claim: &ApprovedClaim,
        _: &str,
    ) -> Result<(), Error> {
        if self.revoked_at_append || grant.lease != self.lease {
            return Err(Error::StaleRevision);
        }
        self.journal.ensure_qualified_claim(claim)
    }
}

fn scoped_host() -> FixtureHost {
    let lease = Lease {
        host: "scratch".into(),
        epoch: 2,
        expires_at: 60,
    };
    let grant = Grant {
        issuer: "fixture-issuer".into(),
        operator_ref: "operator-review".into(),
        g2_ref: "gate-review".into(),
        inventory_ref: "fixture-inventory".into(),
        writer: "fixture-writer".into(),
        lease: lease.clone(),
        request: approval("sdk:p:T1"),
    };
    let writer = Writer {
        project: "sdk".into(),
        id: grant.writer.clone(),
        paths: grant.request.workspace_paths.clone(),
    };
    FixtureHost {
        capacity: 1,
        grant: Some(grant),
        lease,
        writers: vec![writer],
        journal: Journal::default(),
        now: 5,
        revoked_at_append: false,
    }
}

fn attempt(host: &mut FixtureHost, request: &Approval) -> Result<(), Error> {
    admit_scheduled(host, GRAPH, "g1", &revisions(), request).map(|_| ())
}

#[test]
fn scoped_admission_requires_independent_grant_and_current_lease() {
    for fault in 0..10 {
        let mut host = scoped_host();
        let mut request = approval("sdk:p:T1");
        let grant = host.grant.as_mut().unwrap();
        match fault {
            0 => host.grant = None,
            1 => grant.issuer = "worker".into(),
            2 => grant.g2_ref = grant.operator_ref.clone(),
            3 => grant.inventory_ref = "unreviewed".into(),
            4 => host.lease.epoch += 1,
            5 => host.now = request.expires_at,
            6 => host.now = 0,
            7 => request.phase = "other".into(),
            8 => request.generation += 1,
            _ => {
                grant.lease.expires_at = 49;
                host.lease = grant.lease.clone();
            }
        }
        assert!(attempt(&mut host, &request).is_err());
        assert!(host.journal.wire_event.is_none());
    }
}

#[test]
fn scoped_writer_must_uniquely_cover_exact_paths() {
    for fault in 0..7 {
        let mut host = scoped_host();
        let mut request = approval("sdk:p:T1");
        let mut rival = host.writers[0].clone();
        match fault {
            0 => host.writers.clear(),
            1 => host.writers.push(rival),
            2 => host.writers[0].project = "other".into(),
            3 => host.writers[0].paths = vec!["src".into()],
            4 => {
                rival.id = "rival".into();
                rival.paths = vec!["SRC".into()];
                host.writers.push(rival);
            }
            5 => request.workspace_paths.push("extra".into()),
            _ => {
                request.workspace_paths = vec![".git/config".into()];
                host.writers[0].paths = request.workspace_paths.clone();
            }
        }
        host.grant.as_mut().unwrap().request = request.clone();
        assert!(attempt(&mut host, &request).is_err());
        assert!(host.journal.wire_event.is_none());
    }
}

#[test]
fn scoped_append_checks_revocation_and_recognizes_one_lost_reply() {
    let mut host = scoped_host();
    let request = approval("sdk:p:T1");
    host.revoked_at_append = true;
    assert_eq!(attempt(&mut host, &request), Err(Error::StaleRevision));
    assert!(host.journal.wire_event.is_none());
    host.revoked_at_append = false;
    host.journal.lose_claim_reply_once = true;
    assert!(matches!(
        attempt(&mut host, &request),
        Err(Error::Journal(_))
    ));
    let event = host.journal.wire_event.clone().unwrap();
    host.now += 1;
    attempt(&mut host, &request).unwrap();
    assert_eq!(host.journal.wire_event.as_deref(), Some(event.as_str()));
    host.grant = None;
    assert!(attempt(&mut host, &request).is_err());
}

#[test]
fn scoped_grant_cannot_replace_schedule_or_gate() {
    let mut host = scoped_host();
    let mut request = approval("sdk:p:T1");
    host.capacity = 0;
    assert!(attempt(&mut host, &request).is_err());
    host.capacity = 1;
    request.g2_approved = false;
    host.grant.as_mut().unwrap().request = request.clone();
    assert!(attempt(&mut host, &request).is_err());
    assert!(host.journal.wire_event.is_none());
}

fn schedule_inputs(snapshot_digest: &str) -> ozagia_portfolio_queue::ScheduleInputs {
    ozagia_portfolio_queue::ScheduleInputs {
        schema: "ozagia.portfolio-schedule-input.v1".into(),
        snapshot_digest: snapshot_digest.into(),
        capacity: Some(1),
        budget_remaining: Some(1),
        budget_unit: "worker-steps".into(),
        task_costs: BTreeMap::from([("sdk:p:T1".into(), 1)]),
    }
}

#[test]
fn queue_and_scheduled_admission_share_one_snapshot_and_candidate_identity() {
    use ozagia_portfolio_admission::prepare_scheduled_claim;

    let queue = ozagia_portfolio_queue::project(GRAPH).unwrap();
    assert_eq!(queue.snapshot_digest, "g1");
    let candidate = queue
        .candidates
        .iter()
        .find(|task| task.id == "sdk:p:T1")
        .unwrap();

    let prepared = prepare_scheduled_claim(
        GRAPH,
        &queue.snapshot_digest,
        &revisions(),
        &approval(&candidate.id),
        schedule_inputs(&queue.snapshot_digest),
    )
    .unwrap();

    assert_eq!(prepared.capability.qualified_task_id, candidate.id);
    assert_eq!(prepared.capability.snapshot_digest, queue.snapshot_digest);
    assert_eq!(prepared.claim.snapshot_digest, queue.snapshot_digest);
    assert_eq!(
        prepared.capability.graph_artifact_digest,
        format!("{:x}", sha2::Sha256::digest(GRAPH.as_bytes()))
    );
    assert_eq!(prepared.capability.readiness, candidate.readiness);
}

#[test]
fn scheduled_claim_proposal_is_bound_to_same_graph_and_approved_candidate() {
    use ozagia_portfolio_admission::prepare_scheduled_claim;

    let prepared = prepare_scheduled_claim(
        GRAPH,
        "g1",
        &revisions(),
        &approval("sdk:p:T1"),
        schedule_inputs("g1"),
    )
    .unwrap();
    assert_eq!(prepared.capability.qualified_task_id, "sdk:p:T1");
    assert_eq!(prepared.capability.readiness, "unblocked_unknown");
    assert_eq!(prepared.claim.snapshot_digest, "g1");

    assert_eq!(
        prepare_scheduled_claim(
            GRAPH,
            "g1",
            &revisions(),
            &approval("sdk:p:T2"),
            schedule_inputs("g1"),
        ),
        Err(Error::TaskNotScheduled)
    );

    let mut unknown_capacity = schedule_inputs("g1");
    unknown_capacity.capacity = None;
    assert!(matches!(
        prepare_scheduled_claim(
            GRAPH,
            "g1",
            &revisions(),
            &approval("sdk:p:T1"),
            unknown_capacity,
        ),
        Err(Error::TaskNotScheduled)
    ));

    assert!(matches!(
        prepare_scheduled_claim(
            GRAPH,
            "g1",
            &revisions(),
            &approval("sdk:p:T1"),
            schedule_inputs("stale-snapshot"),
        ),
        Err(Error::InvalidScheduleInput(_))
    ));
}

#[test]
fn admission_cli_emits_unverified_exact_claim_proposal_without_journal_write() {
    let approval = approval("sdk:p:T1");
    let input = serde_json::json!({
        "graph_json": GRAPH,
        "current_snapshot_digest": "g1",
        "current_source_revisions": revisions(),
        "approval": approval,
        "schedule_inputs": schedule_inputs("g1"),
    });
    let run = |input: &serde_json::Value| {
        let mut child = Command::new(env!("CARGO_BIN_EXE_ozagia-portfolio-admission"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        child
            .stdin
            .take()
            .unwrap()
            .write_all(input.to_string().as_bytes())
            .unwrap();
        child.wait_with_output().unwrap()
    };

    let accepted = run(&input);
    assert!(
        accepted.status.success(),
        "{}",
        String::from_utf8_lossy(&accepted.stderr)
    );
    let output: serde_json::Value = serde_json::from_slice(&accepted.stdout).unwrap();
    assert_eq!(output["schema"], "ozagia.portfolio-admission.v1");
    assert_eq!(
        output["graph_artifact_digest"],
        format!("{:x}", sha2::Sha256::digest(GRAPH.as_bytes()))
    );
    assert_eq!(output["capability"]["qualified_task_id"], "sdk:p:T1");
    assert_eq!(output["capability"]["readiness"], "unblocked_unknown");
    let preserved = &output["unverified_approval_envelope"];
    assert_eq!(preserved["approved"], true);
    assert_eq!(preserved["g2_approved"], true);
    assert_eq!(preserved["event_id"], "event-1");
    assert_eq!(preserved["role_route_id"], "route-local");
    assert_eq!(preserved["attempt_id"], "attempt-1");
    assert_eq!(preserved["phase"], "implementation");
    assert_eq!(
        preserved["evidence_refs"],
        serde_json::json!(["sha256:graph"])
    );
    assert_eq!(output["event"]["kind"], "qualified_claim");
    assert_eq!(
        output["event"]["task"],
        r#"{"portfolio_id":"ozma","project_id":"sdk","plan_id":"p","task_id":"T1"}"#
    );
    assert_eq!(output["event"]["address"]["portfolio_id"], "ozma");
    assert_eq!(output["event"]["address"]["project_id"], "sdk");
    assert_eq!(output["event"]["address"]["plan_id"], "p");
    assert_eq!(output["event"]["address"]["task_id"], "T1");
    assert_eq!(output["event"]["snapshot_digest"], "g1");
    assert_eq!(output["event"]["source_revisions"]["sdk"], "rev-1");
    assert_eq!(output["event"]["revision"], 0);
    assert_eq!(output["event"]["owner"], "operator-approved-worker");
    assert_eq!(output["event"]["generation"], 1);

    let mut deferred = input.clone();
    deferred["schedule_inputs"]["capacity"] = serde_json::Value::Null;
    let refused = run(&deferred);
    assert_eq!(refused.status.code(), Some(2));
    assert!(refused.stdout.is_empty());
    assert!(String::from_utf8_lossy(&refused.stderr).contains("TaskNotScheduled"));

    let mut changed_graph = input;
    changed_graph["graph_json"] = GRAPH.replace("task one", "task changed").into();
    let refused = run(&changed_graph);
    assert_eq!(refused.status.code(), Some(2));
    assert!(refused.stdout.is_empty());
    assert!(String::from_utf8_lossy(&refused.stderr).contains("GraphChanged"));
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
    assert_eq!(journal.revision, 0);
}

#[test]
fn admission_refuses_task_address_components_that_do_not_match_graph_row() {
    for (field, value) in [("plan", "other-plan"), ("local_id", "other-task")] {
        let mut graph: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
        let task = graph["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "sdk:p:T1")
            .unwrap();
        task[field] = serde_json::json!(value);
        let graph = graph.to_string();
        let mut request = approval("sdk:p:T1");
        request.graph_artifact_digest = format!("{:x}", sha2::Sha256::digest(graph.as_bytes()));
        let mut journal = Journal::default();

        assert_eq!(
            admit(&mut journal, &graph, "g1", &revisions(), &request),
            Err(Error::TaskNotCandidate),
            "admission accepted mismatched graph {field}"
        );
        assert!(journal.qualified_claim.is_none());
        assert!(journal.wire_event.is_none());
    }
}

#[test]
fn admission_refuses_non_current_source_pin_states_before_journal_write() {
    for state in [
        Some("dirty"),
        Some("stale"),
        Some("unpinned"),
        Some("partial"),
        None,
    ] {
        let mut graph: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
        let task = graph["tasks"]
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|task| task["id"] == "sdk:p:T1")
            .unwrap();
        if let Some(state) = state {
            task["source_revision_state"] = serde_json::json!(state);
        } else {
            task.as_object_mut()
                .unwrap()
                .remove("source_revision_state");
        }
        let graph = graph.to_string();
        let mut request = approval("sdk:p:T1");
        request.graph_artifact_digest = format!("{:x}", sha2::Sha256::digest(graph.as_bytes()));
        let mut journal = Journal::default();

        assert_eq!(
            admit(&mut journal, &graph, "g1", &revisions(), &request),
            Err(Error::TaskNotCandidate),
            "unexpected admission for source state {state:?}"
        );
        assert!(journal.qualified_claim.is_none());
        assert!(journal.wire_event.is_none());
    }
}

#[test]
fn emitted_event_matches_b2_qualified_claim_contract() {
    let mut journal = Journal::default();
    let capability = admit(
        &mut journal,
        GRAPH,
        "g1",
        &revisions(),
        &approval("sdk:p:T1"),
    )
    .unwrap();
    let event: B2Event = serde_json::from_str(journal.wire_event.as_deref().unwrap()).unwrap();
    let B2Event::QualifiedClaim {
        task,
        address,
        snapshot_digest,
        source_revisions,
        revision,
        paths,
        owner,
        generation,
        expires_at,
        idempotency,
        receipt,
    } = event;
    assert_eq!(task, capability.address.journal_key().unwrap());
    assert_eq!(address, capability.address);
    assert_eq!(snapshot_digest, "g1");
    assert_eq!(source_revisions["sdk"], "rev-1");
    assert_eq!(revision, 0);
    assert_eq!(paths, ["src/lib.rs"]);
    assert_eq!(owner, "operator-approved-worker");
    assert_eq!(generation, 1);
    assert_eq!(expires_at, 50);
    assert_eq!(idempotency, "admission-1");
    assert_eq!(receipt, "receipt");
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
fn graph_source_vector_must_exactly_cover_queue_scope() {
    for extra in [false, true] {
        let mut graph: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
        let sources = graph["source_vector"].as_array_mut().unwrap();
        if extra {
            sources.push(serde_json::json!({
                "id":"extra", "declared":"rev-x", "observed":"rev-x", "dirty_digest":"clean", "plans":[]
            }));
        } else {
            sources.clear();
        }
        let graph = graph.to_string();
        let mut request = approval("sdk:p:T1");
        request.graph_artifact_digest = format!("{:x}", sha2::Sha256::digest(graph.as_bytes()));
        let current = if extra {
            BTreeMap::from([
                ("sdk".to_owned(), "rev-1".to_owned()),
                ("extra".to_owned(), "rev-x".to_owned()),
            ])
        } else {
            BTreeMap::new()
        };
        let mut journal = Journal::default();

        assert_eq!(
            admit(&mut journal, &graph, "g1", &current, &request),
            Err(Error::SourceRevisionsChanged)
        );
        assert!(journal.qualified_claim.is_none());
        assert!(journal.wire_event.is_none());
    }
}

#[test]
fn failed_ci_task_is_not_admitted() {
    let mut graph: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
    let task = graph["tasks"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|task| task["id"] == "sdk:p:T1")
        .unwrap();
    task["ci"] = serde_json::json!({"state":"failed"});
    let graph = graph.to_string();
    let mut request = approval("sdk:p:T1");
    request.graph_artifact_digest = format!("{:x}", sha2::Sha256::digest(graph.as_bytes()));
    let mut journal = Journal::default();

    assert_eq!(
        admit(&mut journal, &graph, "g1", &revisions(), &request),
        Err(Error::TaskNotCandidate)
    );
    assert!(journal.qualified_claim.is_none());
    assert!(journal.wire_event.is_none());
}

#[test]
fn graph_source_vector_must_match_current_revision_map() {
    for mutation in [
        "declared",
        "observed",
        "missing",
        "blank-declared",
        "blank-observed",
    ] {
        let mut graph: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
        match mutation {
            "declared" => graph["source_vector"][0]["declared"] = serde_json::json!("other-rev"),
            "observed" => graph["source_vector"][0]["observed"] = serde_json::json!("other-rev"),
            "blank-declared" => graph["source_vector"][0]["declared"] = serde_json::json!("  "),
            "blank-observed" => graph["source_vector"][0]["observed"] = serde_json::json!("\t"),
            "missing" => {
                graph.as_object_mut().unwrap().remove("source_vector");
            }
            _ => unreachable!(),
        }
        let graph = graph.to_string();
        let mut request = approval("sdk:p:T1");
        request.graph_artifact_digest = format!("{:x}", sha2::Sha256::digest(graph.as_bytes()));
        let mut journal = Journal::default();
        let expected = if mutation == "missing" {
            Error::InvalidQueue
        } else {
            Error::SourceRevisionsChanged
        };
        assert_eq!(
            admit(&mut journal, &graph, "g1", &revisions(), &request),
            Err(expected),
            "source vector mutation {mutation} must refuse"
        );
        assert!(journal.qualified_claim.is_none());
        assert!(journal.wire_event.is_none());
    }
}

#[test]
fn qualified_task_fields_must_match_before_journal_write() {
    for (field, value) in [("plan", "other-plan"), ("local_id", "other-task")] {
        let mut graph: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
        graph["tasks"][0][field] = serde_json::json!(value);
        let graph = graph.to_string();
        let mut request = approval("sdk:p:T1");
        request.graph_artifact_digest = format!("{:x}", sha2::Sha256::digest(graph.as_bytes()));
        let mut journal = Journal::default();

        assert_eq!(
            admit(&mut journal, &graph, "g1", &revisions(), &request),
            Err(Error::TaskNotCandidate),
            "mismatched {field} must not be admitted"
        );
        assert!(journal.qualified_claim.is_none());
        assert!(journal.wire_event.is_none());
    }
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
fn qualified_claim_lost_reply_retries_same_atomic_event() {
    let mut journal = Journal {
        lose_claim_reply_once: true,
        ..Journal::default()
    };
    let request = approval("sdk:p:T1");
    assert!(matches!(
        admit(&mut journal, GRAPH, "g1", &revisions(), &request),
        Err(Error::Journal(_))
    ));
    assert_eq!(journal.revision, 0);
    let capability = admit(&mut journal, GRAPH, "g1", &revisions(), &request).unwrap();
    assert_eq!(journal.revision, 0);
    assert_eq!(capability.qualified_task_id, "sdk:p:T1");

    let mut second_journal = Journal {
        lose_claim_reply_once: true,
        ..Journal::default()
    };
    assert!(matches!(
        admit(&mut second_journal, GRAPH, "g1", &revisions(), &request),
        Err(Error::Journal(_))
    ));
    assert_eq!(second_journal.revision, 0);
    let retried = admit(&mut second_journal, GRAPH, "g1", &revisions(), &request).unwrap();
    assert_eq!(retried.qualified_task_id, "sdk:p:T1");
    assert_eq!(second_journal.revision, 0);
}

#[test]
fn queue_projection_refuses_ambiguous_ids_and_out_of_scope_members() {
    let mut unresolved_journal = Journal::default();
    let mut unresolved: serde_json::Value = serde_json::from_str(GRAPH).unwrap();
    unresolved["tasks"][0]["unknown_dependencies"] = serde_json::json!(["missing-task"]);
    let unresolved = unresolved.to_string();
    let mut unresolved_approval = approval("sdk:p:T1");
    unresolved_approval.graph_artifact_digest =
        format!("{:x}", sha2::Sha256::digest(unresolved.as_bytes()));
    assert_eq!(
        admit(
            &mut unresolved_journal,
            &unresolved,
            "g1",
            &revisions(),
            &unresolved_approval
        ),
        Err(Error::TaskNotCandidate)
    );
    assert!(unresolved_journal.qualified_claim.is_none());
    assert!(unresolved_journal.wire_event.is_none());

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
fn workspace_path_overlap_is_case_insensitive() {
    let paths = ["src/lib.rs", "SRC/lib.rs"];
    let mut request = approval("sdk:p:T1");
    request.workspace_paths = paths.iter().map(|path| (*path).into()).collect();
    let mut journal = Journal::default();
    assert!(
        matches!(
            admit(&mut journal, GRAPH, "g1", &revisions(), &request),
            Err(Error::InvalidApproval(_))
        ),
        "overlapping workspace paths must be refused: {paths:?}"
    );
    assert!(journal.qualified_claim.is_none());
    assert!(journal.wire_event.is_none());
}

#[test]
fn invalid_workspace_paths_are_rejected_before_journal_writes() {
    for path in [
        "../outside",
        "/etc/passwd",
        "src/../secret",
        "src//lib.rs",
        "src/bad:name",
        "src/trailing.",
        "src/trailing ",
        "src/CON.txt",
        "src/LPT1.log",
        "src/PRN.data",
        "src/AUX.file",
        "src/NUL.txt",
        "src/bad<name",
        "src/bad>name",
        "src/bad|name",
        "src/bad?name",
        "src/bad*name",
        "src/bad\\\"name",
    ] {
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
        assert!(journal.qualified_claim.is_none());
    }
    let mut duplicate = approval("sdk:p:T1");
    duplicate.workspace_paths = vec!["src/lib.rs".into(), "src\\lib.rs".into()];
    let mut journal = Journal::default();
    assert!(matches!(
        admit(&mut journal, GRAPH, "g1", &revisions(), &duplicate),
        Err(Error::InvalidApproval(_))
    ));
    assert!(journal.qualified_claim.is_none());
}

#[test]
fn admission_cli_emits_preview_event_without_journal_side_effects() {
    use std::process::{Command, Stdio};
    let mut request = serde_json::json!({
        "graph_json": GRAPH,
        "current_snapshot_digest": "g1",
        "current_source_revisions": {"sdk":"rev-1"},
        "approval": approval("sdk:p:T1"),
        "schedule_inputs": schedule_inputs("g1"),
    });
    let run = |input: &serde_json::Value| {
        let mut child = Command::new(env!("CARGO_BIN_EXE_ozagia-portfolio-admission"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        use std::io::Write;
        child
            .stdin
            .take()
            .unwrap()
            .write_all(input.to_string().as_bytes())
            .unwrap();
        child.wait_with_output().unwrap()
    };
    let output = run(&request);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let result: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(result["schema"], "ozagia.portfolio-admission.v1");
    assert_eq!(result["unverified_approval_envelope"], request["approval"]);
    assert_eq!(result["event"]["kind"], "qualified_claim");
    assert_eq!(result["capability"]["readiness"], "unblocked_unknown");
    assert_eq!(
        result["unverified_approval_envelope"]["role_route_id"],
        "route-local"
    );
    assert_eq!(
        result["unverified_approval_envelope"]["event_id"],
        "event-1"
    );
    assert_eq!(
        result["unverified_approval_envelope"]["attempt_id"],
        "attempt-1"
    );
    assert_eq!(
        result["unverified_approval_envelope"]["phase"],
        "implementation"
    );
    assert_eq!(
        result["unverified_approval_envelope"]["evidence_refs"],
        serde_json::json!(["sha256:graph"])
    );
    assert_eq!(result["unverified_approval_envelope"]["approved"], true);
    assert_eq!(result["unverified_approval_envelope"]["g2_approved"], true);
    assert_eq!(
        result["event"]["task"],
        r#"{"portfolio_id":"ozma","project_id":"sdk","plan_id":"p","task_id":"T1"}"#
    );
    assert_eq!(
        result["event"],
        serde_json::json!({
            "kind": "qualified_claim",
            "task": r#"{"portfolio_id":"ozma","project_id":"sdk","plan_id":"p","task_id":"T1"}"#,
            "address": {
                "portfolio_id": "ozma", "project_id": "sdk", "plan_id": "p", "task_id": "T1"
            },
            "snapshot_digest": "g1",
            "source_revisions": {"sdk": "rev-1"},
            "revision": 0,
            "paths": ["src/lib.rs"],
            "owner": "operator-approved-worker",
            "generation": 1,
            "expires_at": 50,
            "idempotency": "admission-1",
            "receipt": "receipt"
        })
    );
    assert_eq!(
        result["capability"],
        serde_json::json!({
            "address": {
                "portfolio_id": "ozma", "project_id": "sdk", "plan_id": "p", "task_id": "T1"
            },
            "qualified_task_id": "sdk:p:T1",
            "snapshot_digest": "g1",
            "graph_artifact_digest": format!("{:x}", sha2::Sha256::digest(GRAPH.as_bytes())),
            "source_revisions": {"sdk": "rev-1"},
            "journal_revision": 0,
            "readiness": "unblocked_unknown",
            "owner": "operator-approved-worker",
            "generation": 1,
            "expires_at": 50
        })
    );

    request["graph_json"] = serde_json::json!(GRAPH.replace("task one", "tampered graph"));
    let output = run(&request);
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());

    request["graph_json"] = serde_json::json!(GRAPH);
    request["approval"]["g2_approved"] = serde_json::json!(false);
    let output = run(&request);
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());

    request["approval"]["g2_approved"] = serde_json::json!(true);
    request["schedule_inputs"]["capacity"] = serde_json::json!(0);
    let output = run(&request);
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());

    request["schedule_inputs"]["capacity"] = serde_json::json!(1);
    request["schedule_inputs"]["snapshot_digest"] = serde_json::json!("stale");
    let output = run(&request);
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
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
    assert!(journal.qualified_claim.is_none());
}
