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
    #[serde(default)]
    unknown_dependencies: Vec<String>,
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
    unknown_dependencies: &'a [String],
    source_links: [SourceLink<'a>; 1],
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
#[serde(untagged)]
enum Output<'a> {
    Brief(Brief<'a>),
    Impact(Impact<'a>),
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
    Ok(graph)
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
    let result = Brief {
        ok: true,
        snapshot: &graph.snapshot_digest,
        task,
        blockers: &task.blockers,
        consumers,
        unknown_dependencies: &task.unknown_dependencies,
        source_links: [SourceLink {
            path: &task.source,
            line: task.line,
        }],
    };
    serde_json::to_string_pretty(&Output::Brief(result)).map_err(|_| "cannot serialize brief")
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
                let haystack =
                    format!("{} {} {}", task.summary, task.local_id, task.plan).to_lowercase();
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
    let ids = matched
        .iter()
        .map(|t| t.id.as_str())
        .collect::<BTreeSet<_>>();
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
    for task in &matched {
        for row in &graph.tasks {
            if row.project == task.project
                && row.plan == task.plan
                && row.needs.iter().any(|n| n == &task.local_id)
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
    let consumers = graph
        .tasks
        .iter()
        .filter(|task| affected.contains(task.id.as_str()))
        .collect();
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
        map.serialize_entry("unknown_dependencies", &self.unknown_dependencies)?;
        map.serialize_entry("source", &self.source)?;
        map.serialize_entry("line", &self.line)?;
        for (key, value) in &self.extra {
            map.serialize_entry(key, value)?;
        }
        map.end()
    }
}
