//! B3/B5 read-only portfolio integration for MR1.
//!
//! This module validates the scoped portfolio/task binding and delegates every
//! eligibility, assurance and ranking decision to the existing `evaluate` core.
//! It never selects a provider registry entry, dispatches work, or creates grants.
use crate::{evaluate_parts, Confidence, Objective, Policy, Replay, Report, Request, Route};
use serde::Deserialize;
use serde_json::Value;
use std::collections::BTreeMap;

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
    approved_routes: Vec<ApprovedRoute>,
    replay: Replay,
}

#[derive(Deserialize)]
struct PortfolioSnapshot {
    schema: String,
    snapshot_digest: String,
    members: Vec<Member>,
    tasks: Vec<Task>,
}

#[derive(Deserialize)]
struct Member {
    id: String,
}

#[derive(Deserialize)]
struct Task {
    id: String,
    project: String,
    status: String,
    readiness: String,
    #[serde(default)]
    blockers: Vec<String>,
    #[serde(default)]
    risk: Option<RiskTier>,
}

#[derive(Deserialize, Copy, Clone, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum RiskTier {
    Routine,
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
    blockers: Vec<String>,
    route_report: Report,
}

impl Default for RiskTier {
    fn default() -> Self {
        Self::Elevated
    }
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
    if task.status.trim().is_empty()
        || task.status.trim().eq_ignore_ascii_case("unknown")
        || task.readiness.trim().is_empty()
    {
        return Err("task status or readiness is unknown");
    }
    let status = task.status.trim().to_ascii_lowercase();
    if status.starts_with("done") || status.starts_with("complete") {
        return Err("completed task cannot produce a routing preview");
    }
    if task.readiness == "blocked" || !task.blockers.is_empty() {
        return Err("blocked task cannot produce a routing preview");
    }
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
            route.eligible &= candidate.approved;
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
    Ok(serde_json::to_value(PreviewReport {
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
        blockers: task.blockers.clone(),
        route_report,
    })
    .map_err(|_| "cannot serialize route preview")?)
}
