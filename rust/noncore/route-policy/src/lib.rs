//! Offline MR1: compare pre-authorized execution plans. Never dispatches.
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

type Map<T> = BTreeMap<String, T>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    schema: String,
    snapshot: String,
    scope: String,
    phase: String,
    rubric: String,
    policy: Policy,
    routes: Vec<Route>,
    replay: Replay,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Policy {
    pub(crate) objective: Objective,
    #[serde(default)]
    pub(crate) local_only: bool,
    pub(crate) lock: Option<String>,
    #[serde(default)]
    pub(crate) phase_pins: Map<String>,
    pub(crate) max_cost: Option<u64>,
    pub(crate) deadline_ms: Option<u64>,
    /// One-sided marginal bounds, not simultaneous coverage across skills.
    pub(crate) confidence: Confidence,
    pub(crate) min_acceptance: f64,
    #[serde(default)]
    pub(crate) min_skills: Map<f64>,
    #[serde(default)]
    pub(crate) max_escape: Map<f64>,
}

#[derive(Deserialize, Serialize, Copy, Clone)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Objective {
    Auto,
    LowestCost,
    FastestDelivery,
    HighestQuality,
}

#[derive(Deserialize, Copy, Clone, Serialize)]
pub(crate) enum Confidence {
    P90,
    P95,
    P99,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Route {
    id: String,
    catalog_id: String,
    model_revision: String,
    execution: Map<Value>,
    eligible: bool,
    available: bool,
    local: bool,
    /// All costs use the same user-selected micro-unit. None is not zero.
    cost: Option<u64>,
    cost_ceiling: Option<u64>,
    delivery_ms: Option<u64>,
    residual_loss: Option<u64>,
    #[serde(default)]
    scenarios: Vec<Scenario>,
    #[serde(default)]
    harms: Map<Count>,
    /// Weak benchmark estimates for ranking only, never assurance evidence.
    prior: Option<f64>,
}

/// Disjoint first-detection stages, including unresolved exposure.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Scenario {
    error_ppm: u32,
    stages: Map<Stage>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Stage {
    conditional_ppm: u32,
    harm: u64,
}

fn expected_loss(route: &Route) -> Result<Option<u64>, &'static str> {
    const SCALE: u128 = 1_000_000;
    if route.scenarios.is_empty() {
        return Ok(route.residual_loss);
    }
    if route.residual_loss.is_some() {
        return Err("ambiguous loss inputs");
    }
    let mut exposure = 0u128;
    let mut mass = 0u128;
    for scenario in &route.scenarios {
        let chance = u128::from(scenario.error_ppm);
        mass += chance;
        if mass > SCALE
            || scenario
                .stages
                .values()
                .map(|s| u128::from(s.conditional_ppm))
                .sum::<u128>()
                != SCALE
        {
            return Err("invalid scenario probability mass");
        }
        for stage in scenario.stages.values() {
            exposure += chance * u128::from(stage.conditional_ppm) * u128::from(stage.harm);
        }
    }
    Ok(Some(
        ((exposure + SCALE * SCALE - 1) / (SCALE * SCALE)) as u64,
    ))
}

// Consume the validated, single-scope projection of ozagia.eval.route_evidence.replay,
// not raw event lines. Join observations to decision profiles by the attempt key.
#[derive(Deserialize)]
struct Replay {
    schema: String,
    scope: String,
    #[serde(default)]
    attempts: Vec<Attempt>,
    #[serde(default)]
    observations: Vec<Observation>,
}
#[derive(Deserialize)]
struct Attempt {
    task_revision: String,
    attempt: String,
    phase: String,
    route_id: String,
    decision: Option<Decision>,
    #[serde(default)]
    status: String,
    #[serde(default)]
    verdict: Option<Verdict>,
}
#[derive(Deserialize)]
struct Observation {
    task_revision: String,
    attempt: String,
    phase: String,
    route_id: String,
    event_id: String,
    rubric: String,
    result: String,
    #[serde(default)]
    dimensions: Map<bool>,
}

#[derive(Deserialize)]
struct Decision {
    data: DecisionData,
}
#[derive(Deserialize)]
struct DecisionData {
    route: Profile,
}
#[derive(Deserialize)]
struct Profile {
    id: String,
    catalog_id: String,
    model_revision: Option<String>,
    execution: Map<Value>,
}
#[derive(Deserialize)]
struct Verdict {
    id: String,
    data: Review,
}
#[derive(Deserialize)]
struct Review {
    rubric: String,
    result: String,
    dimensions: Map<bool>,
}

#[derive(Default, Copy, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Count {
    hits: u64,
    total: u64,
}

impl Count {
    fn add(&mut self, hit: bool) {
        self.hits += u64::from(hit);
        self.total += 1;
    }

    fn estimate(self, level: Confidence) -> Bound {
        if self.total == 0 {
            return Bound {
                count: self,
                rate: None,
                lower: 0.,
                upper: 1.,
            };
        }
        let z = match level {
            Confidence::P90 => 1.281551566,
            Confidence::P95 => 1.644853627,
            Confidence::P99 => 2.326347874,
        };
        let n = self.total as f64;
        let p = self.hits as f64 / n;
        let d = z * z / n;
        let half = z * ((p * (1. - p) + d / 4.) / n).sqrt();
        Bound {
            count: self,
            rate: Some(p),
            lower: ((p + d / 2. - half) / (1. + d)).max(0.),
            upper: ((p + d / 2. + half) / (1. + d)).min(1.),
        }
    }
}

#[derive(Serialize)]
struct Bound {
    count: Count,
    rate: Option<f64>,
    lower: f64,
    upper: f64,
}

#[derive(Serialize)]
struct Assessment {
    id: String,
    reasons: Vec<String>,
    acceptance: Bound,
    skills: Map<Bound>,
    escapes: Map<Bound>,
    credited: Vec<String>,
    predicted: f64,
    cost: Option<u64>,
    delivery_ms: Option<u64>,
    residual_loss: Option<u64>,
    adjusted_cost: Option<u64>,
}

#[derive(Serialize)]
pub struct Report {
    schema: &'static str,
    snapshot: String,
    objective: Objective,
    confidence: Confidence,
    effective_pin: Option<String>,
    selected: Option<String>,
    ranked: Vec<String>,
    assessments: Vec<Assessment>,
}

fn probability(x: f64) -> bool {
    (0.0..=1.0).contains(&x)
}

fn check_floor(reasons: &mut Vec<String>, name: &str, b: &Bound, min: f64) {
    if b.lower < min {
        let reason = if b.rate.is_some_and(|p| p < min) {
            "below_floor"
        } else {
            "insufficient_evidence"
        };
        reasons.push(format!("{name}:{reason}"));
    }
}

fn assess(req: &Request, route: &Route, pin: Option<&String>) -> Result<Assessment, &'static str> {
    let policy = &req.policy;
    let mut reasons = Vec::new();
    if !route.eligible {
        reasons.push("ineligible".into());
    }
    if !route.available {
        reasons.push("unavailable".into());
    }
    if policy.local_only && !route.local {
        reasons.push("local_only".into());
    }
    if pin.is_some_and(|p| p != &route.id) {
        reasons.push("pin_mismatch".into());
    }
    if policy
        .max_cost
        .is_some_and(|cap| !route.cost_ceiling.is_some_and(|v| v <= cap))
    {
        reasons.push("budget_unbounded_or_exceeded".into());
    }
    if policy
        .deadline_ms
        .is_some_and(|ms| !route.delivery_ms.is_some_and(|t| t <= ms))
    {
        reasons.push("deadline_unknown_or_exceeded".into());
    }
    let residual_loss = expected_loss(route)?;
    let adjusted_cost = match (route.cost, residual_loss) {
        (Some(c), Some(l)) => Some(c.checked_add(l).ok_or("cost overflow")?),
        _ => None,
    };
    match policy.objective {
        Objective::Auto if adjusted_cost.is_none() => reasons.push("unknown_adjusted_cost".into()),
        Objective::LowestCost if route.cost.is_none() => reasons.push("unknown_cost".into()),
        Objective::FastestDelivery if route.delivery_ms.is_none() => {
            reasons.push("unknown_delivery".into())
        }
        _ => (),
    }
    let mut total = Count::default();
    let mut dimensions = Map::<Count>::new();
    let mut credited = Vec::new();
    let mut tasks = BTreeSet::new();
    for a in &req.replay.attempts {
        let Some(decision) = &a.decision else {
            continue;
        };
        let p = &decision.data.route;
        if a.phase != req.phase
            || a.route_id != route.id
            || p.catalog_id != route.catalog_id
            || p.model_revision.as_ref() != Some(&route.model_revision)
            || p.execution != route.execution
        {
            continue;
        }
        let Some(v) = &a.verdict else { continue };
        if v.data.rubric != req.rubric {
            continue;
        }
        // Reserve the first reviewed attempt even when reopened: retries must not
        // manufacture independent evidence or replace a failure with a later pass.
        if !tasks.insert(&a.task_revision) || v.data.result == "reopened" {
            continue;
        }
        total.add(v.data.result == "accepted");
        credited.push(v.id.clone());
        for (name, hit) in &v.data.dimensions {
            dimensions.entry(name.clone()).or_default().add(*hit);
        }
    }
    let acceptance = total.estimate(policy.confidence);
    check_floor(
        &mut reasons,
        "acceptance",
        &acceptance,
        policy.min_acceptance,
    );
    for name in policy.min_skills.keys() {
        dimensions.entry(name.clone()).or_default();
    }
    let skills: Map<_> = dimensions
        .into_iter()
        .map(|(k, c)| (k, c.estimate(policy.confidence)))
        .collect();
    for (name, min) in &policy.min_skills {
        check_floor(&mut reasons, name, &skills[name], *min);
    }
    let mut escapes = Map::new();
    for (name, limit) in &policy.max_escape {
        let b = route
            .harms
            .get(name)
            .copied()
            .unwrap_or_default()
            .estimate(policy.confidence);
        if b.upper > *limit {
            let reason = if b.rate.is_some_and(|p| p > *limit) {
                "risk_exceeds_limit"
            } else {
                "insufficient_evidence"
            };
            reasons.push(format!("escape:{name}:{reason}"));
        }
        escapes.insert(name.clone(), b);
    }
    let predicted =
        (total.hits as f64 + 2. * route.prior.unwrap_or(0.5)) / (total.total as f64 + 2.);
    Ok(Assessment {
        id: route.id.clone(),
        reasons,
        acceptance,
        skills,
        escapes,
        credited,
        predicted,
        cost: route.cost,
        delivery_ms: route.delivery_ms,
        residual_loss,
        adjusted_cost,
    })
}

mod portfolio_preview;
pub use portfolio_preview::{preview, preview_json, PortfolioPreview};

fn normalize_replay(replay: &mut Replay) -> Result<(), &'static str> {
    if replay.observations.is_empty() {
        return Ok(());
    }
    let mut keys = BTreeSet::new();
    let mut event_ids = BTreeSet::new();
    for observation in &replay.observations {
        if observation.task_revision.is_empty()
            || observation.attempt.is_empty()
            || observation.phase.is_empty()
            || observation.route_id.is_empty()
            || observation.event_id.is_empty()
            || observation.rubric.is_empty()
            || !matches!(observation.result.as_str(), "accepted" | "rejected")
            || !event_ids.insert(&observation.event_id)
            || !keys.insert((
                observation.task_revision.as_str(),
                observation.attempt.as_str(),
                observation.phase.as_str(),
                observation.route_id.as_str(),
            ))
        {
            return Err("invalid or duplicate MR0 observation");
        }
    }
    for observation in replay.observations.drain(..) {
        let attempt = replay
            .attempts
            .iter_mut()
            .find(|attempt| {
                attempt.task_revision == observation.task_revision
                    && attempt.attempt == observation.attempt
                    && attempt.phase == observation.phase
                    && attempt.route_id == observation.route_id
            })
            .ok_or("MR0 observation has no matching attempt")?;
        if attempt.status != "completed" {
            return Err("MR0 observation belongs to a non-completed attempt");
        }
        let verdict = Verdict {
            id: observation.event_id,
            data: Review {
                rubric: observation.rubric,
                result: observation.result,
                dimensions: observation.dimensions,
            },
        };
        if let Some(existing) = &attempt.verdict {
            if existing.id != verdict.id
                || existing.data.rubric != verdict.data.rubric
                || existing.data.result != verdict.data.result
                || existing.data.dimensions != verdict.data.dimensions
            {
                return Err("conflicting MR0 verdict projection");
            }
        } else {
            attempt.verdict = Some(verdict);
        }
    }
    Ok(())
}

pub fn evaluate(req: Request) -> Result<Report, &'static str> {
    evaluate_parts(req)
}

fn evaluate_parts(req: Request) -> Result<Report, &'static str> {
    let mut req = req;
    normalize_replay(&mut req.replay)?;
    let p = &req.policy;
    if req.schema != "ozagia.route-request.v1"
        || req.replay.schema != "ozagia.route-evidence.v1"
        || req.scope != req.replay.scope
        || [&req.snapshot, &req.scope, &req.phase, &req.rubric]
            .iter()
            .any(|s| s.trim().is_empty())
        || !probability(p.min_acceptance)
        || p.min_skills
            .iter()
            .chain(&p.max_escape)
            .any(|(k, v)| k.is_empty() || !probability(*v))
    {
        return Err("invalid schema, scope, task or thresholds");
    }
    let mut keys = BTreeSet::new();
    let mut verdicts = BTreeSet::new();
    for a in &req.replay.attempts {
        if a.decision
            .as_ref()
            .is_some_and(|decision| a.route_id != decision.data.route.id)
            || (a.verdict.is_some() && a.decision.is_none())
            || a.task_revision.is_empty()
            || a.attempt.is_empty()
            || !keys.insert((&a.task_revision, &a.attempt, &a.phase, &a.route_id))
            || a.verdict.as_ref().is_some_and(|v| {
                a.status != "completed"
                    || v.id.is_empty()
                    || !verdicts.insert(&v.id)
                    || !matches!(v.data.result.as_str(), "accepted" | "rejected" | "reopened")
            })
        {
            return Err("invalid or duplicate replay attempt");
        }
    }
    let pin = p.lock.as_ref().or_else(|| p.phase_pins.get(&req.phase));
    let mut ids = BTreeSet::new();
    let mut assessments = Vec::new();
    for r in &req.routes {
        if [&r.id, &r.catalog_id, &r.model_revision]
            .iter()
            .any(|s| s.trim().is_empty())
            || r.execution.is_empty()
            || !ids.insert(&r.id)
            || r.prior.is_some_and(|v| !probability(v))
            || r.cost.zip(r.cost_ceiling).is_some_and(|(c, max)| c > max)
            || r.harms.values().any(|c| c.hits > c.total)
        {
            return Err("invalid or duplicate route");
        }
        assessments.push(assess(&req, r, pin)?);
    }
    assessments.sort_by(|a, b| a.id.cmp(&b.id));
    let mut eligible: Vec<_> = assessments
        .iter()
        .filter(|a| a.reasons.is_empty())
        .collect();
    eligible.sort_by(|a, b| {
        let quality = b.predicted.total_cmp(&a.predicted);
        match p.objective {
            Objective::Auto => a.adjusted_cost.cmp(&b.adjusted_cost).then(quality),
            Objective::LowestCost => a.cost.cmp(&b.cost).then(quality),
            Objective::FastestDelivery => a.delivery_ms.cmp(&b.delivery_ms).then(quality),
            Objective::HighestQuality => quality,
        }
        .then_with(|| a.id.cmp(&b.id))
    });
    let ranked: Vec<_> = eligible.iter().map(|a| a.id.clone()).collect();
    Ok(Report {
        schema: "ozagia.route-report.v1",
        snapshot: req.snapshot,
        objective: p.objective,
        confidence: p.confidence,
        effective_pin: pin.cloned(),
        selected: ranked.first().cloned(),
        ranked,
        assessments,
    })
}
