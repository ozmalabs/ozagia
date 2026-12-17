use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

#[derive(Deserialize)]
struct Graph {
    schema: String,
    snapshot_digest: String,
    members: Vec<Member>,
    tasks: Vec<Task>,
    #[serde(default)]
    edges: Vec<Edge>,
    #[serde(default)]
    cycles: Vec<Vec<String>>,
}

#[derive(Deserialize)]
struct Member {
    id: String,
}

#[derive(Deserialize)]
struct Task {
    id: String,
    project: String,
    plan: String,
    local_id: String,
    summary: String,
    #[serde(default)]
    needs: Vec<String>,
    #[serde(default)]
    blockers: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    unknown_dependencies: Option<Vec<String>>,
    #[serde(default)]
    source: String,
    #[serde(default)]
    line: u64,
    #[serde(flatten)]
    extra: BTreeMap<String, serde_json::Value>,
}

#[derive(Deserialize)]
struct Edge {
    from: String,
    to: String,
    kind: String,
    #[serde(default)]
    state: String,
}

#[derive(Serialize)]
struct SourceLink<'a> {
    path: &'a str,
    line: u64,
}

#[derive(Serialize)]
struct Brief<'a> {
    ok: bool,
    snapshot: &'a str,
    task: &'a Task,
    blockers: &'a [String],
    consumers: Vec<&'a str>,
    impact_consumers: Vec<&'a str>,
    unknown_dependencies: &'a [String],
    source_links: [SourceLink<'a>; 1],
}

#[derive(Serialize)]
struct CriticalPath {
    state: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    tasks: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    length: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    unresolved_dependencies: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    reason: Option<&'static str>,
}

#[derive(Serialize)]
struct Impact<'a> {
    ok: bool,
    query: &'a str,
    matched: Vec<&'a Task>,
    consumers: Vec<&'a Task>,
    snapshot: &'a str,
}

#[derive(Serialize)]
struct CriticalPathOutput<'a> {
    ok: bool,
    snapshot: &'a str,
    critical_path: CriticalPath,
}

#[derive(Serialize)]
#[serde(untagged)]
enum Output<'a> {
    Brief(Brief<'a>),
    Impact(Impact<'a>),
    CriticalPath(CriticalPathOutput<'a>),
}

fn tokens(query: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut current = String::new();
    for ch in query.chars() {
        if ch.is_alphanumeric() || ch == '_' || ch == '.' || ch == '-' {
            current.extend(ch.to_lowercase());
        } else if !current.is_empty() {
            if current.chars().any(|c| c.is_alphanumeric() || c == '_') {
                out.push(std::mem::take(&mut current));
            } else {
                current.clear();
            }
        }
    }
    if !current.is_empty() && current.chars().any(|c| c.is_alphanumeric() || c == '_') {
        out.push(current);
    }
    out
}

fn parse(input: &str) -> Result<Graph, &'static str> {
    let graph: Graph = serde_json::from_str(input).map_err(|_| "invalid portfolio graph")?;
    if graph.schema != "ozagia.portfolio.v1" || graph.snapshot_digest.trim().is_empty() {
        return Err("invalid portfolio schema or snapshot digest");
    }
    let members: BTreeSet<_> = graph.members.iter().map(|m| m.id.as_str()).collect();
    if members.is_empty()
        || members.len() != graph.members.len()
        || members.iter().any(|id| id.is_empty())
    {
        return Err("invalid portfolio member scope");
    }
    if graph
        .tasks
        .iter()
        .any(|t| t.id.is_empty() || !members.contains(t.project.as_str()))
    {
        return Err("invalid or out-of-scope task");
    }
    if graph
        .tasks
        .iter()
        .any(|task| task.id != format!("{}:{}:{}", task.project, task.plan, task.local_id))
    {
        return Err("task ID does not match project, plan, and local ID");
    }
    if graph.tasks.iter().any(|task| {
        task.plan.trim().is_empty()
            || task.plan.trim() != task.plan
            || task.local_id.trim().is_empty()
            || task.local_id.trim() != task.local_id
            || task.plan.contains(':')
            || task.local_id.contains(':')
    }) {
        return Err("task plan and local ID must be nonempty and delimiter-safe");
    }
    let task_ids: BTreeSet<_> = graph.tasks.iter().map(|task| task.id.as_str()).collect();
    let mut dependency_edges = BTreeSet::new();
    for edge in &graph.edges {
        if edge.kind == "impacts" {
            if !matches!(edge.state.as_str(), "declared" | "unresolved") {
                return Err("unsupported impact edge state");
            }
            if edge.state == "declared"
                && (!task_ids.contains(edge.from.as_str()) || !task_ids.contains(edge.to.as_str()))
            {
                return Err("declared impact edge must reference tasks in the snapshot");
            }
            continue;
        }
        if edge.kind != "depends_on" {
            continue;
        }
        if !matches!(
            edge.state.as_str(),
            "" | "declared" | "resolved" | "unresolved"
        ) {
            return Err("unsupported dependency edge state");
        }
        if !dependency_edges.insert((edge.from.as_str(), edge.to.as_str())) {
            return Err("duplicate dependency edge");
        }
    }
    Ok(graph)
}

fn affected_consumers<'a>(
    graph: &'a Graph,
    matched: &[&Task],
) -> Result<Vec<&'a Task>, &'static str> {
    let ids = matched
        .iter()
        .map(|task| task.id.as_str())
        .collect::<BTreeSet<_>>();
    let mut counts = BTreeMap::<&str, usize>::new();
    for task in &graph.tasks {
        *counts.entry(task.id.as_str()).or_default() += 1;
    }
    let mut adjacency: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
    for edge in &graph.edges {
        if edge.kind == "depends_on" && edge.state != "unresolved" {
            adjacency.entry(&edge.to).or_default().push(&edge.from);
        } else if edge.kind == "impacts" && edge.state == "declared" {
            adjacency.entry(&edge.from).or_default().push(&edge.to);
        }
    }
    let mut affected = BTreeSet::new();
    let mut pending = VecDeque::from_iter(ids.iter().copied());
    while let Some(current) = pending.pop_front() {
        if let Some(next) = adjacency.get(current) {
            for target in next {
                if !ids.contains(target) && affected.insert(*target) {
                    pending.push_back(target);
                }
            }
        }
    }
    for task in matched {
        for row in &graph.tasks {
            if row.project == task.project
                && row.plan == task.plan
                && row.needs.iter().any(|need| need == &task.local_id)
            {
                affected.insert(row.id.as_str());
            }
        }
    }
    if affected
        .iter()
        .any(|id| counts.get(id).copied().unwrap_or(0) > 1)
    {
        return Err("impact traversal reaches ambiguous task ID");
    }
    Ok(graph
        .tasks
        .iter()
        .filter(|task| affected.contains(task.id.as_str()))
        .collect())
}

pub fn brief(input: &str, task_id: &str) -> Result<String, &'static str> {
    let graph = parse(input)?;
    let mut matches = graph.tasks.iter().filter(|t| t.id == task_id);
    let task = matches.next().ok_or("unknown task")?;
    if matches.next().is_some() {
        return Err("task ID is ambiguous in portfolio snapshot");
    }
    let mut consumers = graph
        .tasks
        .iter()
        .filter(|row| {
            row.project == task.project
                && row.plan == task.plan
                && row.needs.iter().any(|n| n == &task.local_id)
        })
        .map(|row| row.id.as_str())
        .collect::<Vec<_>>();
    consumers.sort_unstable();
    if consumers.windows(2).any(|pair| pair[0] == pair[1]) {
        return Err("brief consumers contain ambiguous task ID");
    }
    let mut impact_consumers = affected_consumers(&graph, &[task])?
        .into_iter()
        .map(|row| row.id.as_str())
        .collect::<Vec<_>>();
    impact_consumers.sort_unstable();
    let result = Brief {
        ok: true,
        snapshot: &graph.snapshot_digest,
        task,
        blockers: &task.blockers,
        consumers,
        impact_consumers,
        unknown_dependencies: task.unknown_dependencies.as_deref().unwrap_or_default(),
        source_links: [SourceLink {
            path: &task.source,
            line: task.line,
        }],
    };
    serde_json::to_string_pretty(&Output::Brief(result)).map_err(|_| "cannot serialize brief")
}

fn calculate_critical_path(graph: &Graph) -> CriticalPath {
    let mut identities = BTreeSet::new();
    if graph
        .tasks
        .iter()
        .any(|task| !identities.insert(task.id.as_str()))
    {
        return CriticalPath {
            state: "unknown",
            tasks: None,
            length: None,
            unresolved_dependencies: None,
            reason: Some("duplicate qualified task IDs prevent unambiguous ordering"),
        };
    }
    if !graph.cycles.is_empty() {
        return CriticalPath {
            state: "unknown",
            tasks: None,
            length: None,
            unresolved_dependencies: None,
            reason: Some("dependency cycle prevents ordering"),
        };
    }
    let mut indegree = BTreeMap::<&str, usize>::new();
    let mut dependents = BTreeMap::<&str, Vec<&str>>::new();
    let mut unresolved = false;
    for task in &graph.tasks {
        indegree.entry(&task.id).or_insert(0);
        unresolved |= task
            .unknown_dependencies
            .as_ref()
            .is_some_and(|values| !values.is_empty());
    }
    for edge in &graph.edges {
        if edge.kind != "depends_on" {
            continue;
        }
        if edge.state == "unresolved"
            || !indegree.contains_key(edge.from.as_str())
            || !indegree.contains_key(edge.to.as_str())
        {
            unresolved = true;
            continue;
        }
        *indegree
            .get_mut(edge.from.as_str())
            .expect("validated dependency source") += 1;
        dependents.entry(&edge.to).or_default().push(&edge.from);
    }
    for children in dependents.values_mut() {
        children.sort_unstable();
    }
    let mut ready: Vec<&str> = indegree
        .iter()
        .filter_map(|(id, count)| (*count == 0).then_some(*id))
        .collect();
    ready.sort_unstable();
    let mut lengths: BTreeMap<&str, usize> = ready.iter().map(|id| (*id, 1)).collect();
    let mut previous = BTreeMap::<&str, &str>::new();
    let mut visited = 0;
    while !ready.is_empty() {
        let node = ready.remove(0);
        visited += 1;
        if let Some(children) = dependents.get(node) {
            for child in children {
                let candidate = lengths[node] + 1;
                if candidate > *lengths.get(child).unwrap_or(&0) {
                    lengths.insert(child, candidate);
                    previous.insert(child, node);
                }
                let count = indegree.get_mut(child).expect("known dependency child");
                *count -= 1;
                if *count == 0 {
                    ready.push(child);
                    ready.sort_unstable();
                }
            }
        }
    }
    if visited != indegree.len() {
        return CriticalPath {
            state: "unknown",
            tasks: None,
            length: None,
            unresolved_dependencies: None,
            reason: Some("dependency ordering incomplete"),
        };
    }
    let mut endpoint = lengths
        .iter()
        .max_by_key(|(id, length)| (**length, *id))
        .map(|(id, _)| *id);
    let mut tasks = Vec::new();
    while let Some(id) = endpoint {
        tasks.push(id.to_owned());
        endpoint = previous.get(id).copied();
    }
    tasks.reverse();
    let length = tasks.len();
    CriticalPath {
        state: if unresolved { "partial" } else { "complete" },
        tasks: Some(tasks),
        length: Some(length),
        unresolved_dependencies: Some(unresolved),
        reason: None,
    }
}

/// Return the deterministic longest dependency path in the graph snapshot.
pub fn critical_path(input: &str) -> Result<String, &'static str> {
    let graph = parse(input)?;
    let result = CriticalPathOutput {
        ok: true,
        snapshot: &graph.snapshot_digest,
        critical_path: calculate_critical_path(&graph),
    };
    serde_json::to_string_pretty(&Output::CriticalPath(result))
        .map_err(|_| "cannot serialize critical path")
}

pub fn impact(input: &str, query: &str) -> Result<String, &'static str> {
    let graph = parse(input)?;
    let exact = graph
        .tasks
        .iter()
        .filter(|task| task.id == query)
        .collect::<Vec<_>>();
    let matched = if exact.is_empty() {
        let terms = tokens(query);
        if terms.is_empty() {
            return Err("impact query must contain at least one searchable term");
        }
        graph
            .tasks
            .iter()
            .filter(|task| {
                let haystack = format!("{} {} {}", task.summary, task.local_id, task.plan)
                    .chars()
                    .flat_map(char::to_lowercase)
                    .collect::<String>();
                terms.iter().all(|term| haystack.contains(term))
            })
            .collect::<Vec<_>>()
    } else {
        exact
    };
    let mut counts = BTreeMap::<&str, usize>::new();
    for task in &graph.tasks {
        *counts.entry(task.id.as_str()).or_default() += 1;
    }
    if matched.iter().any(|task| counts[task.id.as_str()] > 1) {
        return Err("impact match has ambiguous task ID");
    }
    let consumers = affected_consumers(&graph, &matched)?;
    let result = Impact {
        ok: true,
        query,
        matched,
        consumers,
        snapshot: &graph.snapshot_digest,
    };
    serde_json::to_string_pretty(&Output::Impact(result)).map_err(|_| "cannot serialize impact")
}

impl Serialize for Task {
    fn serialize<S>(&self, serializer: S) -> Result<S::Ok, S::Error>
    where
        S: serde::Serializer,
    {
        use serde::ser::SerializeMap;
        let mut map = serializer.serialize_map(Some(self.extra.len() + 9))?;
        map.serialize_entry("id", &self.id)?;
        map.serialize_entry("project", &self.project)?;
        map.serialize_entry("plan", &self.plan)?;
        map.serialize_entry("local_id", &self.local_id)?;
        map.serialize_entry("summary", &self.summary)?;
        map.serialize_entry("needs", &self.needs)?;
        map.serialize_entry("blockers", &self.blockers)?;
        if let Some(unknown_dependencies) = &self.unknown_dependencies {
            map.serialize_entry("unknown_dependencies", unknown_dependencies)?;
        }
        map.serialize_entry("source", &self.source)?;
        map.serialize_entry("line", &self.line)?;
        for (key, value) in &self.extra {
            map.serialize_entry(key, value)?;
        }
        map.end()
    }
}
