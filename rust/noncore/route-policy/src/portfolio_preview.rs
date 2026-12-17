//! B3/B5 read-only portfolio integration for MR1.
//!
//! This module validates the scoped portfolio/task binding and delegates every
//! eligibility, assurance and ranking decision to the existing `evaluate` core.
//! It never selects a provider registry entry, dispatches work, or creates grants.
use crate::{evaluate_parts, Confidence, Objective, Policy, Replay, Report, Request, Route};
use serde::Deserialize;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

type Map<T> = BTreeMap<String, T>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PortfolioPreview {
    schema: String,
    portfolio: PortfolioSnapshot,
    task_id: String,
    phase: String,
    rubric: String,
    replay_scope: String,
    #[serde(default)]
    risk_tier: RiskTier,
    policy: PreviewPolicy,
    inquiry: Inquiry,
    approved_routes: Vec<ApprovedRoute>,
    replay: Replay,
}

#[derive(Deserialize, serde::Serialize)]
struct PortfolioSnapshot {
    schema: String,
    snapshot_digest: String,
    members: Vec<Member>,
    tasks: Vec<Task>,
    #[serde(default)]
    edges: Vec<Edge>,
}

#[derive(Deserialize, serde::Serialize)]
struct Edge {
    from: String,
    to: String,
    kind: String,
    #[serde(default)]
    state: String,
}

#[derive(Deserialize, serde::Serialize)]
struct Member {
    id: String,
}

#[derive(Deserialize, serde::Serialize)]
struct Task {
    id: String,
    project: String,
    plan: String,
    local_id: String,
    status: String,
    readiness: String,
    #[serde(default)]
    source_revision_state: Option<String>,
    #[serde(default)]
    blockers: Vec<String>,
    #[serde(default)]
    needs: Vec<String>,
    #[serde(default)]
    unknown_dependencies: Vec<String>,
    #[serde(default)]
    ci: Ci,
    #[serde(default)]
    risk: Option<RiskTier>,
}

#[derive(Deserialize, serde::Serialize)]
struct Ci {
    #[serde(default = "unknown_ci_state")]
    state: String,
}

fn unknown_ci_state() -> String {
    "unknown".to_owned()
}

fn is_terminal_status(status: &str) -> bool {
    let status = status.trim().to_ascii_lowercase();
    [
        "done",
        "complete",
        "completed",
        "cancelled",
        "canceled",
        "failed",
        "rejected",
        "abandoned",
        "skipped",
        "superseded",
    ]
    .iter()
    .any(|prefix| {
        status == *prefix
            || status.strip_prefix(prefix).is_some_and(|suffix| {
                suffix.chars().next().is_some_and(|character| {
                    character.is_whitespace() || matches!(character, '·' | ':' | '/' | '(' | '[')
                })
            })
    })
}

impl Default for Ci {
    fn default() -> Self {
        Self {
            state: unknown_ci_state(),
        }
    }
}

#[derive(Deserialize, Copy, Clone, PartialEq, Eq, Default)]
#[serde(rename_all = "snake_case")]
enum RiskTier {
    Routine,
    #[default]
    Elevated,
    Critical,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PreviewPolicy {
    objective: Objective,
    confidence: Confidence,
    #[serde(default)]
    local_only: bool,
    #[serde(default)]
    lock: Option<String>,
    #[serde(default)]
    phase_pins: Map<String>,
    #[serde(default)]
    max_cost: Option<u64>,
    #[serde(default)]
    deadline_ms: Option<u64>,
    #[serde(default)]
    min_acceptance: Option<f64>,
    #[serde(default)]
    min_skills: Map<f64>,
    #[serde(default)]
    max_escape: Map<f64>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Inquiry {
    evidence_snapshot_digest: String,
    consequence: String,
    /// Explicitly state a date/constraint or that there is no fixed deadline.
    deadline: String,
    affected_parties: Vec<String>,
    recipient: Recipient,
    plausible_cases: Vec<PlausibleCase>,
    evidence_sufficient: bool,
    model_assistance_permitted: bool,
    alternatives: Map<AlternativeCost>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Recipient {
    id: String,
    intended_outcome: String,
    acceptance_evidence: Vec<String>,
    observed_outcome: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PlausibleCase {
    id: String,
    acceptable_actions: Vec<String>,
}

#[derive(Deserialize, serde::Serialize)]
#[serde(deny_unknown_fields)]
struct AlternativeCost {
    cash_units: Option<u64>,
    elapsed_ms: Option<u64>,
    user_interruptions: Option<u64>,
    displaced_work_units: Option<u64>,
    residual_loss_units: Option<u64>,
}

#[derive(serde::Serialize)]
struct InquiryAssessment {
    status: &'static str,
    consequence: String,
    deadline: String,
    affected_parties: Vec<String>,
    common_actions: Vec<String>,
    model_assistance_candidate_allowed: bool,
    reason: &'static str,
    recipient: RecipientAssessment,
    contribution: ContributionAssessment,
    alternative_costs: Map<AlternativeCost>,
}

#[derive(serde::Serialize)]
struct RecipientAssessment {
    id: String,
    intended_outcome: String,
    acceptance_evidence: Vec<String>,
    observed_outcome: Option<String>,
    status: &'static str,
}

#[derive(serde::Serialize)]
struct ContributionAssessment {
    status: &'static str,
    attributed_effect: Option<String>,
    baseline: &'static str,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ApprovedRoute {
    approved: bool,
    route: Route,
}

#[derive(serde::Serialize)]
struct PreviewReport {
    schema: &'static str,
    task_id: String,
    scope: Vec<String>,
    snapshot_digest: String,
    risk_tier: RiskTier,
    effective_min_acceptance: f64,
    policy_origin: &'static str,
    readiness: String,
    source_revision_state: String,
    blockers: Vec<String>,
    inquiry: InquiryAssessment,
    route_report: Report,
}

fn assess_inquiry(
    inquiry: Inquiry,
    snapshot_digest: &str,
) -> Result<InquiryAssessment, &'static str> {
    if inquiry.evidence_snapshot_digest != snapshot_digest
        || inquiry.consequence.trim().is_empty()
        || inquiry.deadline.trim().is_empty()
        || inquiry.affected_parties.is_empty()
        || inquiry
            .affected_parties
            .iter()
            .any(|value| value.trim().is_empty())
        || inquiry
            .affected_parties
            .iter()
            .map(|party| party.trim())
            .collect::<BTreeSet<_>>()
            .len()
            != inquiry.affected_parties.len()
        || inquiry.recipient.id.trim().is_empty()
        || !inquiry
            .affected_parties
            .iter()
            .any(|party| party.trim() == inquiry.recipient.id.trim())
        || inquiry.recipient.intended_outcome.trim().is_empty()
        || inquiry.recipient.acceptance_evidence.is_empty()
        || inquiry
            .recipient
            .acceptance_evidence
            .iter()
            .any(|value| value.trim().is_empty())
        || inquiry
            .recipient
            .observed_outcome
            .as_ref()
            .is_some_and(|value| value.trim().is_empty())
        || inquiry.plausible_cases.is_empty()
        || inquiry.plausible_cases.iter().any(|case| {
            case.id.trim().is_empty()
                || case.acceptable_actions.is_empty()
                || case
                    .acceptable_actions
                    .iter()
                    .any(|action| action.trim().is_empty() || action.trim() != action)
                || case
                    .acceptable_actions
                    .iter()
                    .collect::<BTreeSet<_>>()
                    .len()
                    != case.acceptable_actions.len()
        })
        || inquiry.alternatives.is_empty()
        || inquiry.alternatives.keys().any(|key| key.trim().is_empty())
        || !inquiry.alternatives.contains_key("doing_nothing")
        || inquiry
            .plausible_cases
            .iter()
            .map(|case| case.id.trim())
            .collect::<BTreeSet<_>>()
            .len()
            != inquiry.plausible_cases.len()
    {
        return Err("inquiry omits required deadline, parties, consequence, recipient, acceptance evidence, cases, doing_nothing alternative, or snapshot binding");
    }
    let mut common = inquiry.plausible_cases[0]
        .acceptable_actions
        .iter()
        .cloned()
        .collect::<BTreeSet<_>>();
    for case in inquiry.plausible_cases.iter().skip(1) {
        let actions = case
            .acceptable_actions
            .iter()
            .map(String::as_str)
            .collect::<BTreeSet<_>>();
        common.retain(|action| actions.contains(action.as_str()));
    }
    let common_actions = common.into_iter().collect::<Vec<_>>();
    let status = if inquiry.evidence_sufficient {
        "evidence_sufficient"
    } else if !common_actions.is_empty() {
        "common_action"
    } else {
        "distinction_required"
    };
    let recipient_status = if inquiry.recipient.observed_outcome.is_some() {
        "reported_not_independently_verified"
    } else {
        "unverified"
    };
    let reason = if inquiry.evidence_sufficient {
        "authorized evidence is sufficient for the decision"
    } else if !common_actions.is_empty() {
        "a common acceptable action exists across plausible cases"
    } else if inquiry.model_assistance_permitted {
        "a decisive distinction remains; model assistance may be considered under separate gates"
    } else {
        "a decisive distinction remains; gather clarification or other evidence"
    };
    Ok(InquiryAssessment {
        status,
        consequence: inquiry.consequence,
        deadline: inquiry.deadline,
        affected_parties: inquiry.affected_parties,
        common_actions,
        model_assistance_candidate_allowed: status == "distinction_required"
            && inquiry.model_assistance_permitted,
        reason,
        recipient: RecipientAssessment {
            id: inquiry.recipient.id,
            intended_outcome: inquiry.recipient.intended_outcome,
            acceptance_evidence: inquiry.recipient.acceptance_evidence,
            observed_outcome: inquiry.recipient.observed_outcome,
            status: recipient_status,
        },
        contribution: ContributionAssessment {
            status: "not_established_by_preview",
            attributed_effect: None,
            baseline: "requires recipient-level comparison against a stated alternative",
        },
        alternative_costs: inquiry.alternatives,
    })
}

impl serde::Serialize for RiskTier {
    fn serialize<S>(&self, serializer: S) -> Result<S::Ok, S::Error>
    where
        S: serde::Serializer,
    {
        serializer.serialize_str(match self {
            Self::Routine => "routine",
            Self::Elevated => "elevated",
            Self::Critical => "critical",
        })
    }
}

fn minimum_acceptance(tier: RiskTier) -> f64 {
    match tier {
        RiskTier::Routine => 0.80,
        RiskTier::Elevated => 0.90,
        RiskTier::Critical => 0.95,
    }
}

/// Parse and evaluate a portfolio preview JSON document.
pub fn preview_json(value: Value) -> Result<Value, &'static str> {
    let input: PortfolioPreview =
        serde_json::from_value(value).map_err(|_| "invalid portfolio preview document")?;
    preview(input)
}

/// Evaluate a read-only route preview bound to one already-authorized graph view.
pub fn preview(input: PortfolioPreview) -> Result<Value, &'static str> {
    if input.schema != "ozagia.portfolio-route-preview.v1"
        || input.portfolio.schema != "ozagia.portfolio.v1"
        || input.portfolio.snapshot_digest.trim().is_empty()
        || input.portfolio.members.is_empty()
        || input
            .portfolio
            .members
            .iter()
            .any(|member| member.id.trim().is_empty())
        || input.task_id.trim().is_empty()
        || input.phase.trim().is_empty()
        || input.rubric.trim().is_empty()
        || input.replay_scope.trim().is_empty()
        || input
            .policy
            .min_acceptance
            .is_some_and(|value| !value.is_finite() || !(0.0..=1.0).contains(&value))
        || input.replay.scope != input.replay_scope
    {
        return Err("invalid portfolio snapshot, scope, or replay binding");
    }
    let mut tasks = input
        .portfolio
        .tasks
        .iter()
        .filter(|task| task.id == input.task_id);
    let task = tasks
        .next()
        .ok_or("task is not present in the scoped portfolio snapshot")?;
    if tasks.next().is_some() {
        return Err("task ID is ambiguous in the scoped portfolio snapshot");
    }
    if !input
        .portfolio
        .members
        .iter()
        .any(|member| member.id == task.project)
    {
        return Err("task is outside the authorized portfolio scope");
    }
    if task.id != format!("{}:{}:{}", task.project, task.plan, task.local_id) {
        return Err("task qualified identity does not match portfolio fields");
    }
    if task.status.trim().is_empty()
        || task.status.trim().eq_ignore_ascii_case("unknown")
        || task.readiness.trim().is_empty()
    {
        return Err("task status or readiness is unknown");
    }
    if is_terminal_status(&task.status) {
        return Err("terminal task cannot produce a routing preview");
    }
    if !matches!(task.readiness.as_str(), "unknown" | "unblocked_unknown")
        || !task.blockers.is_empty()
    {
        return Err("task readiness is not queue-candidate eligible");
    }
    if task.source_revision_state.as_deref() != Some("current") {
        return Err("task source revision is not current");
    }
    if !matches!(
        task.ci.state.as_str(),
        "unknown" | "stale" | "passed" | "failed"
    ) {
        return Err("task CI state is unsupported");
    }
    if task.ci.state == "stale" {
        return Err("task CI state is not queue-candidate eligible");
    }
    if task.ci.state == "failed" {
        return Err("failed CI task cannot produce a routing preview");
    }
    let queue_input = serde_json::to_string(&input.portfolio)
        .map_err(|_| "cannot serialize portfolio queue input")?;
    let queue = ozagia_portfolio_queue::project(&queue_input)
        .map_err(|_| "portfolio queue refused the snapshot")?;
    if !queue
        .candidates
        .iter()
        .any(|candidate| candidate.id == input.task_id)
    {
        return Err("task is not queue-candidate eligible");
    }
    let inquiry = assess_inquiry(input.inquiry, &input.portfolio.snapshot_digest)?;
    let tier = task.risk.unwrap_or(input.risk_tier);
    let tier_floor = minimum_acceptance(tier);
    let min_acceptance = input
        .policy
        .min_acceptance
        .unwrap_or(tier_floor)
        .max(tier_floor);
    let routes: Vec<Route> = input
        .approved_routes
        .into_iter()
        .map(|candidate| {
            let mut route = candidate.route;
            route.eligible &= candidate.approved && inquiry.model_assistance_candidate_allowed;
            route
        })
        .collect();
    if routes.is_empty() {
        return Err("no approved route candidates supplied");
    }
    let request = Request {
        schema: "ozagia.route-request.v1".into(),
        snapshot: input.portfolio.snapshot_digest.clone(),
        scope: input.replay_scope.clone(),
        phase: input.phase,
        rubric: input.rubric,
        policy: Policy {
            objective: input.policy.objective,
            local_only: input.policy.local_only,
            lock: input.policy.lock,
            phase_pins: input.policy.phase_pins,
            max_cost: input.policy.max_cost,
            deadline_ms: input.policy.deadline_ms,
            confidence: input.policy.confidence,
            min_acceptance: min_acceptance.max(0.0),
            min_skills: input.policy.min_skills,
            max_escape: input.policy.max_escape,
        },
        routes,
        replay: input.replay,
    };
    let route_report = evaluate_parts(request)?;
    let mut scope: Vec<String> = input
        .portfolio
        .members
        .iter()
        .map(|member| member.id.clone())
        .collect();
    scope.sort();
    serde_json::to_value(PreviewReport {
        schema: "ozagia.portfolio-route-report.v1",
        task_id: task.id.clone(),
        scope,
        snapshot_digest: input.portfolio.snapshot_digest,
        risk_tier: tier,
        effective_min_acceptance: min_acceptance,
        policy_origin: if task.risk.is_some() {
            "task"
        } else if input.risk_tier != RiskTier::Elevated {
            "request_default"
        } else {
            "elevated_default"
        },
        readiness: task.readiness.clone(),
        source_revision_state: task
            .source_revision_state
            .clone()
            .expect("current source revision checked above"),
        blockers: task.blockers.clone(),
        inquiry,
        route_report,
    })
    .map_err(|_| "cannot serialize route preview")
}
