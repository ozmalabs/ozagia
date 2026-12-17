//! Deterministic, read-only candidate queue projection over an authorized B1 snapshot.
//! Candidates are not claims, admissions, or proof of verification. This crate
//! does not reserve, dispatch, or persist work.
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;

#[derive(Deserialize)]
struct Portfolio {
    schema: String,
    snapshot_digest: String,
    members: Vec<Member>,
    tasks: Vec<Task>,
    #[serde(default)]
    edges: Vec<Edge>,
}

#[derive(Deserialize)]
struct Member {
    id: String,
}

#[derive(Deserialize)]
struct Edge {
    from: String,
    to: String,
    kind: String,
    #[serde(default)]
    state: String,
}

#[derive(Deserialize)]
struct Ci {
    #[serde(default = "unknown_state")]
    state: String,
}

fn unknown_state() -> String {
    "unknown".to_owned()
}

impl Default for Ci {
    fn default() -> Self {
        Self {
            state: unknown_state(),
        }
    }
}

#[derive(Deserialize)]
struct Task {
    id: String,
    project: String,
    #[serde(default)]
    plan: Option<String>,
    #[serde(default)]
    local_id: Option<String>,
    status: String,
    readiness: String,
    #[serde(default)]
    source_revision_state: Option<String>,
    #[serde(default)]
    ci: Ci,
    #[serde(default)]
    blockers: Vec<String>,
    #[serde(default)]
    needs: Vec<String>,
    #[serde(default)]
    unknown_dependencies: Vec<String>,
}

#[derive(Serialize)]
pub struct Queue {
    pub schema: &'static str,
    pub snapshot_digest: String,
    pub scope: Vec<String>,
    pub candidates: Vec<QueueTask>,
    pub blocked: Vec<QueueTask>,
    pub unknown: Vec<QueueTask>,
    pub verified_done: Vec<QueueTask>,
    pub ambiguous: Vec<String>,
}

#[derive(Serialize)]
pub struct QueueTask {
    pub id: String,
    pub project: String,
    pub status: String,
    pub readiness: String,
    pub source_revision_state: String,
    pub blockers: Vec<String>,
}

fn is_active(status: &str) -> bool {
    let status = status
        .split('·')
        .next()
        .unwrap_or_default()
        .trim()
        .to_ascii_lowercase()
        .replace(['-', '_'], " ");
    let status = status.split_whitespace().collect::<Vec<_>>().join(" ");
    [
        "active",
        "claimed",
        "in progress",
        "running",
        "started",
        "implemented",
    ]
    .iter()
    .any(|value| {
        status == *value
            || status.strip_prefix(value).is_some_and(|suffix| {
                suffix
                    .chars()
                    .next()
                    .is_some_and(|character| !character.is_alphanumeric())
            })
    })
}

fn has_status_prefix(status: &str, prefix: &str) -> bool {
    status == prefix
        || status.strip_prefix(prefix).is_some_and(|suffix| {
            suffix.chars().next().is_some_and(|character| {
                character.is_whitespace() || matches!(character, '·' | ':' | '/' | '(' | '[')
            })
        })
}

fn is_terminal(status: &str) -> bool {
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
    .any(|prefix| has_status_prefix(&status, prefix))
}

fn is_verified_completion(status: &str) -> bool {
    let status = status.trim().to_ascii_lowercase();
    has_status_prefix(&status, "done")
        || has_status_prefix(&status, "complete")
        || has_status_prefix(&status, "completed")
}

fn has_malformed_terminal_prefix(status: &str) -> bool {
    let status = status.trim().to_ascii_lowercase();
    let prefixes = [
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
    ];
    prefixes.iter().any(|prefix| status.starts_with(prefix))
        && !prefixes
            .iter()
            .any(|prefix| has_status_prefix(&status, prefix))
}

/// Build a stable queue preview from an already-authorized portfolio graph.
pub fn project(input: &str) -> Result<Queue, &'static str> {
    let portfolio: Portfolio =
        serde_json::from_str(input).map_err(|_| "invalid portfolio graph")?;
    if portfolio.schema != "ozagia.portfolio.v1" || portfolio.snapshot_digest.trim().is_empty() {
        return Err("invalid portfolio schema or snapshot digest");
    }
    if portfolio.members.is_empty() || portfolio.members.iter().any(|m| m.id.trim().is_empty()) {
        return Err("portfolio scope has no valid members");
    }
    let members: BTreeSet<_> = portfolio
        .members
        .iter()
        .map(|member| member.id.as_str())
        .collect();
    if members.len() != portfolio.members.len() {
        return Err("duplicate portfolio member ID");
    }
    let mut resolved_dependencies = std::collections::BTreeMap::<String, BTreeSet<String>>::new();
    let mut dependency_edge_pairs = std::collections::BTreeMap::<String, BTreeSet<String>>::new();
    let mut invalid_dependency_sources = BTreeSet::new();
    for edge in &portfolio.edges {
        if edge.kind != "depends_on" {
            continue;
        }
        let unique_pair = dependency_edge_pairs
            .entry(edge.from.clone())
            .or_default()
            .insert(edge.to.clone());
        if !unique_pair {
            invalid_dependency_sources.insert(edge.from.as_str());
        }
        match edge.state.as_str() {
            "" | "declared" | "resolved" => {
                resolved_dependencies
                    .entry(edge.from.clone())
                    .or_default()
                    .insert(edge.to.clone());
            }
            "unresolved" => {}
            _ => {
                invalid_dependency_sources.insert(edge.from.as_str());
            }
        }
    }
    let mut id_counts = std::collections::BTreeMap::<String, usize>::new();
    let tasks_by_id: std::collections::BTreeMap<_, _> = portfolio
        .tasks
        .iter()
        .map(|task| {
            (
                task.id.clone(),
                (
                    task.status.trim().to_ascii_lowercase(),
                    task.ci.state.clone(),
                    task.source_revision_state.clone(),
                    matches!((&task.plan, &task.local_id), (Some(plan), Some(local_id))
                        if !plan.trim().is_empty()
                            && !local_id.trim().is_empty()
                            && !plan.contains(':')
                            && !local_id.contains(':')
                            && task.id == format!("{}:{}:{}", task.project, plan, local_id)),
                ),
            )
        })
        .collect();
    for task in &portfolio.tasks {
        *id_counts.entry(task.id.clone()).or_default() += 1;
    }
    for edge in &portfolio.edges {
        if edge.kind == "depends_on"
            && matches!(edge.state.as_str(), "" | "declared" | "resolved")
            && id_counts.get(&edge.to).copied() != Some(1)
        {
            invalid_dependency_sources.insert(edge.from.as_str());
        }
    }
    let mut ambiguous = BTreeSet::new();
    let mut candidates = Vec::new();
    let mut blocked = Vec::new();
    let mut unknown = Vec::new();
    let mut verified_done = Vec::new();
    for task in portfolio.tasks {
        let normalized_status = task.status.trim().to_ascii_lowercase();
        if task.id.trim().is_empty() || !members.contains(task.project.as_str()) {
            return Err("invalid or out-of-scope task");
        }
        match (&task.plan, &task.local_id) {
            (Some(plan), Some(local_id))
                if !plan.trim().is_empty()
                    && !local_id.trim().is_empty()
                    && !plan.contains(':')
                    && !local_id.contains(':')
                    && task.id == format!("{}:{}:{}", task.project, plan, local_id) => {}
            (None, None) => {}
            _ => {
                ambiguous.insert(task.id);
                continue;
            }
        }
        if id_counts[&task.id] > 1 {
            ambiguous.insert(task.id);
            continue;
        }
        if invalid_dependency_sources.contains(task.id.as_str()) {
            ambiguous.insert(task.id);
            continue;
        }
        if normalized_status.is_empty() {
            return Err("task status is missing");
        }
        let terminal = is_terminal(&normalized_status);
        if has_malformed_terminal_prefix(&normalized_status) {
            ambiguous.insert(task.id);
            continue;
        }
        if !matches!(
            task.ci.state.as_str(),
            "unknown" | "stale" | "passed" | "failed"
        ) {
            ambiguous.insert(task.id);
            continue;
        }
        if task.plan.is_some()
            && (task.needs.iter().collect::<BTreeSet<_>>().len() != task.needs.len()
                || task
                    .unknown_dependencies
                    .iter()
                    .collect::<BTreeSet<_>>()
                    .len()
                    != task.unknown_dependencies.len())
        {
            ambiguous.insert(task.id.clone());
            continue;
        }
        let dependency_edges_match = match (&task.plan, &task.local_id) {
            (Some(plan), Some(local_id))
                if !plan.trim().is_empty()
                    && !local_id.trim().is_empty()
                    && !plan.contains(':')
                    && !local_id.contains(':')
                    && task.id == format!("{}:{}:{}", task.project, plan, local_id) =>
            {
                let expected: BTreeSet<_> = task
                    .needs
                    .iter()
                    .filter(|dependency| !task.unknown_dependencies.contains(dependency))
                    .map(|dependency| format!("{}:{}:{}", task.project, plan, dependency))
                    .collect();
                let actual = resolved_dependencies
                    .get(&task.id)
                    .cloned()
                    .unwrap_or_default();
                task.unknown_dependencies
                    .iter()
                    .all(|dependency| task.needs.contains(dependency))
                    && expected == actual
            }
            _ => true,
        };
        if !dependency_edges_match {
            ambiguous.insert(task.id.clone());
            continue;
        }
        let expected_blockers = resolved_dependencies
            .get(&task.id)
            .into_iter()
            .flatten()
            .filter(|dependency| {
                !tasks_by_id.get(dependency.as_str()).is_some_and(
                    |(status, ci_state, source_state, identity_valid)| {
                        id_counts.get(*dependency).copied() == Some(1)
                            && is_verified_completion(status)
                            && ci_state == "passed"
                            && source_state.as_deref() == Some("current")
                            && *identity_valid
                    },
                )
            })
            .map(String::as_str)
            .chain(task.unknown_dependencies.iter().map(String::as_str))
            .collect::<BTreeSet<_>>();
        let declared_blockers = task
            .blockers
            .iter()
            .map(String::as_str)
            .collect::<BTreeSet<_>>();
        if task.plan.is_some()
            && (declared_blockers != expected_blockers
                || declared_blockers.len() != task.blockers.len()
                || (task.readiness == "blocked" && expected_blockers.is_empty()))
        {
            ambiguous.insert(task.id.clone());
            continue;
        }
        let prerequisites_verified =
            resolved_dependencies
                .get(&task.id)
                .map_or(true, |dependencies| {
                    dependencies.iter().all(|dependency| {
                        tasks_by_id.get(dependency.as_str()).is_some_and(
                            |(status, ci_state, source_state, identity_valid)| {
                                id_counts.get(dependency).copied() == Some(1)
                                    && is_verified_completion(status)
                                    && ci_state == "passed"
                                    && source_state.as_deref() == Some("current")
                                    && *identity_valid
                            },
                        )
                    })
                });
        let unresolved_is_blocked = task.unknown_dependencies.is_empty()
            || (task.readiness == "blocked"
                && task
                    .unknown_dependencies
                    .iter()
                    .all(|dependency| task.blockers.contains(dependency)));
        if !unresolved_is_blocked
            || (!prerequisites_verified && task.readiness != "blocked")
            || (task.readiness == "unblocked_unknown" && (!task.blockers.is_empty() || terminal))
            || (task.readiness == "verified_done"
                && (!is_verified_completion(&normalized_status) || task.ci.state != "passed"))
            || (terminal && task.ci.state == "failed" && task.readiness != "unknown")
        {
            ambiguous.insert(task.id);
            continue;
        }
        let source_current = task.source_revision_state.as_deref() == Some("current");
        let row = QueueTask {
            id: task.id,
            project: task.project,
            status: task.status,
            readiness: if normalized_status == "unknown"
                || (matches!(task.ci.state.as_str(), "stale" | "failed")
                    && task.readiness != "blocked")
            {
                "unknown".to_owned()
            } else {
                task.readiness.clone()
            },
            source_revision_state: task
                .source_revision_state
                .unwrap_or_else(|| "unpinned".to_owned()),
            blockers: task.blockers,
        };
        if !source_current && task.readiness != "blocked" {
            unknown.push(row);
            continue;
        }
        if is_active(&row.status) {
            unknown.push(row);
            continue;
        }
        match row.readiness.as_str() {
            "blocked" => blocked.push(row),
            "unblocked_unknown"
                if source_current
                    && !matches!(task.ci.state.as_str(), "stale" | "failed")
                    && !terminal
                    && normalized_status != "unknown" =>
            {
                candidates.push(row)
            }
            "unknown"
                if source_current
                    && !matches!(task.ci.state.as_str(), "stale" | "failed")
                    && !terminal
                    && normalized_status != "unknown"
                    && row.blockers.is_empty() =>
            {
                candidates.push(row)
            }
            "verified_done" => verified_done.push(row),
            "unknown" => unknown.push(row),
            _ => return Err("unsupported task readiness state"),
        }
    }
    let by_id = |rows: &mut Vec<QueueTask>| rows.sort_by(|a, b| a.id.cmp(&b.id));
    by_id(&mut candidates);
    by_id(&mut blocked);
    by_id(&mut unknown);
    by_id(&mut verified_done);
    let mut scope: Vec<_> = members.into_iter().map(str::to_owned).collect();
    scope.sort();
    Ok(Queue {
        schema: "ozagia.portfolio-queue.v1",
        snapshot_digest: portfolio.snapshot_digest,
        scope,
        candidates,
        blocked,
        unknown,
        verified_done,
        ambiguous: ambiguous.into_iter().collect(),
    })
}
