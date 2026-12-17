//! Deterministic graph projection over caller-supplied JSON data.

use std::{
    cmp::Ordering,
    collections::{BTreeMap, BTreeSet},
};

use serde_json::{Map, Number, Value};

use crate::validate_aperture;

const VIEW_SCHEMA: u64 = 1;
const UNRESOLVED: &str = "other";
const RESERVED_NODE: &[&str] = &["id", "type", "attrs", "key"];
const RESERVED_EDGE: &[&str] = &["id", "src", "tgt", "type", "attrs"];
const LABEL_FIELDS: &[&str] = &[
    "label", "name", "title", "wording", "question", "summary", "path", "qualname",
];
const PALETTE: &[&str] = &[
    "#2f7d6d", "#c0504d", "#3b6ea5", "#b07d2b", "#6b5b95", "#2c7a7b", "#a0522d", "#5b6b73",
    "#8c6d31", "#4a7c59", "#9c4f96", "#4f6d8f", "#bc7a3b", "#6f8f3f", "#8f4f4f",
];

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ViewError(String);

impl std::fmt::Display for ViewError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for ViewError {}

fn fail(message: impl Into<String>) -> ViewError {
    ViewError(message.into())
}

/// Optional caller inputs to the pure projection. `root` is metadata only;
/// this function never reads a checkout or graph file.
#[derive(Clone, Debug, Default)]
pub struct ViewOptions {
    pub root: Option<String>,
    pub depth: Option<Value>,
    pub scope_root: Option<Value>,
    pub source: Option<String>,
}

#[derive(Clone, Debug)]
struct Node {
    id: String,
    raw_type: String,
    display_type: String,
    label: String,
    attrs: Value,
    key: String,
}

#[derive(Clone, Debug)]
struct Edge {
    id: String,
    src: String,
    tgt: String,
    raw_type: String,
    display_type: String,
    attrs: Value,
}

fn data_object<'a>(value: &'a Value) -> Result<&'a Map<String, Value>, ViewError> {
    value
        .as_object()
        .ok_or_else(|| fail("graph must be a JSON object"))
}

fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(value) => *value,
        Value::Number(value) => value.as_f64().map(|number| number != 0.0).unwrap_or(true),
        Value::String(value) => !value.is_empty(),
        Value::Array(_) | Value::Object(_) => true,
    }
}

fn py_string(value: &Value) -> String {
    match value {
        Value::Null => "None".to_owned(),
        Value::Bool(true) => "True".to_owned(),
        Value::Bool(false) => "False".to_owned(),
        Value::Number(value) => value.to_string(),
        Value::String(value) => value.clone(),
        Value::Array(values) => format!(
            "[{}]",
            values.iter().map(py_repr).collect::<Vec<_>>().join(", ")
        ),
        Value::Object(values) => format!(
            "{{{}}}",
            values
                .iter()
                .map(|(key, value)| format!(
                    "{}: {}",
                    py_repr(&Value::String(key.clone())),
                    py_repr(value)
                ))
                .collect::<Vec<_>>()
                .join(", ")
        ),
    }
}

fn py_repr(value: &Value) -> String {
    match value {
        Value::String(value) => python_string_repr(value),
        _ => py_string(value),
    }
}

fn python_string_repr(value: &str) -> String {
    let quote = if value.contains('\'') && !value.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut result = String::new();
    result.push(quote);
    for character in value.chars() {
        match character {
            '\\' => result.push_str("\\\\"),
            character if character == quote => {
                result.push('\\');
                result.push(character);
            }
            '\n' => result.push_str("\\n"),
            '\r' => result.push_str("\\r"),
            '\t' => result.push_str("\\t"),
            character if character.is_control() && (character as u32) <= 0xff => {
                result.push_str(&format!("\\x{:02x}", character as u32));
            }
            character => result.push(character),
        }
    }
    result.push(quote);
    result
}

fn id_string(value: &Value) -> String {
    py_string(value)
}

fn id_cmp(left: &str, right: &str) -> Ordering {
    let left_digits = !left.is_empty() && left.bytes().all(|byte| byte.is_ascii_digit());
    let right_digits = !right.is_empty() && right.bytes().all(|byte| byte.is_ascii_digit());
    match (left_digits, right_digits) {
        (true, true) => {
            let left_number = left.trim_start_matches('0');
            let right_number = right.trim_start_matches('0');
            let left_number = if left_number.is_empty() {
                "0"
            } else {
                left_number
            };
            let right_number = if right_number.is_empty() {
                "0"
            } else {
                right_number
            };
            left_number
                .len()
                .cmp(&right_number.len())
                .then_with(|| left_number.cmp(right_number))
        }
        (true, false) => Ordering::Less,
        (false, true) => Ordering::Greater,
        (false, false) => left.cmp(right),
    }
}

fn graph_data(graph: &Value) -> Result<&Map<String, Value>, ViewError> {
    let graph = data_object(graph)?;
    match graph.get("bundle").and_then(Value::as_object) {
        Some(bundle) => Ok(bundle),
        None => Ok(graph),
    }
}

fn graph_kind(graph: &Map<String, Value>) -> Result<&'static str, ViewError> {
    if graph.contains_key("investigation_id")
        || (graph.contains_key("schema_version") && graph.contains_key("events"))
    {
        Ok("research")
    } else if graph.contains_key("version") || graph.contains_key("nodes") {
        Ok("dev-memory")
    } else {
        Err(fail(
            "unrecognised graph: expected a dev-memory snapshot or a research graph bundle with nodes and edges",
        ))
    }
}

fn attrs(raw: &Map<String, Value>, reserved: &[&str]) -> Value {
    let mut output = raw
        .get("attrs")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    for (key, value) in raw {
        if !reserved.contains(&key.as_str()) && !output.contains_key(key) {
            output.insert(key.clone(), value.clone());
        }
    }
    Value::Object(output)
}

fn label(attrs: &Map<String, Value>, raw_type: &str, id: &str) -> String {
    for key in LABEL_FIELDS {
        if let Some(value) = attrs.get(*key) {
            match value {
                Value::String(value) if !value.trim().is_empty() => return value.trim().to_owned(),
                Value::Number(_) => return py_string(value),
                _ => {}
            }
        }
    }
    format!("{raw_type} {id}").trim().to_owned()
}

fn normalize_nodes(graph: &Map<String, Value>, aperture: &Value) -> Result<Vec<Node>, ViewError> {
    let empty = Value::Array(Vec::new());
    let raw_nodes = graph.get("nodes").unwrap_or(&empty);
    let nodes = raw_nodes
        .as_array()
        .ok_or_else(|| fail("graph.nodes must be a list"))?;
    let resolved = aperture["resolves"]["nodes"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let mut seen = BTreeSet::new();
    let mut output = Vec::with_capacity(nodes.len());
    for (index, raw) in nodes.iter().enumerate() {
        let raw = raw
            .as_object()
            .ok_or_else(|| fail(format!("graph.nodes[{index}] must be an object")))?;
        let raw_id = raw.get("id");
        if raw_id.map_or(true, Value::is_null) {
            return Err(fail(format!("graph.nodes[{index}] has no id")));
        }
        let id = id_string(raw_id.unwrap());
        if id.trim().is_empty() {
            return Err(fail(format!("graph.nodes[{index}] has no id")));
        }
        if !seen.insert(id.clone()) {
            return Err(fail(format!("duplicate node id: {id}")));
        }
        let node_attrs = attrs(raw, RESERVED_NODE);
        let node_attrs = node_attrs
            .as_object()
            .expect("normalized attributes are an object");
        let raw_type = raw
            .get("type")
            .filter(|value| truthy(value))
            .map(id_string)
            .unwrap_or_else(|| UNRESOLVED.to_owned());
        let key = raw
            .get("key")
            .filter(|value| truthy(value))
            .map(id_string)
            .unwrap_or_else(|| id.clone());
        output.push(Node {
            id: id.clone(),
            display_type: if resolved.contains(raw_type.as_str()) {
                raw_type.clone()
            } else {
                UNRESOLVED.to_owned()
            },
            label: label(node_attrs, &raw_type, &id),
            raw_type,
            attrs: Value::Object(node_attrs.clone()),
            key,
        });
    }
    output.sort_by(|left, right| id_cmp(&left.id, &right.id));
    Ok(output)
}

fn canonical_json(value: &Value) -> String {
    match value {
        Value::Array(values) => format!(
            "[{}]",
            values
                .iter()
                .map(canonical_json)
                .collect::<Vec<_>>()
                .join(",")
        ),
        Value::Object(values) => {
            let mut keys = values.keys().collect::<Vec<_>>();
            keys.sort();
            let pairs = keys
                .into_iter()
                .map(|key| {
                    format!(
                        "{}:{}",
                        serde_json::to_string(key).unwrap_or_default(),
                        canonical_json(&values[key])
                    )
                })
                .collect::<Vec<_>>();
            format!("{{{}}}", pairs.join(","))
        }
        _ => serde_json::to_string(value).unwrap_or_default(),
    }
}

fn normalize_edges(
    graph: &Map<String, Value>,
    aperture: &Value,
    node_ids: &BTreeSet<String>,
) -> Result<(Vec<Edge>, usize), ViewError> {
    let empty = Value::Array(Vec::new());
    let raw_edges = graph.get("edges").unwrap_or(&empty);
    let edges = raw_edges
        .as_array()
        .ok_or_else(|| fail("graph.edges must be a list"))?;
    let resolved = aperture["resolves"]["edges"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let mut dangling = 0;
    let mut prepared = Vec::<(String, String, String, String, Value)>::new();
    for (index, raw) in edges.iter().enumerate() {
        let raw = raw
            .as_object()
            .ok_or_else(|| fail(format!("graph.edges[{index}] must be an object")))?;
        let src = raw.get("src");
        let tgt = raw.get("tgt");
        if src.map_or(true, Value::is_null) || tgt.map_or(true, Value::is_null) {
            dangling += 1;
            continue;
        }
        let src = id_string(src.unwrap());
        let tgt = id_string(tgt.unwrap());
        if !node_ids.contains(&src) || !node_ids.contains(&tgt) {
            dangling += 1;
            continue;
        }
        let raw_type = raw
            .get("type")
            .filter(|value| truthy(value))
            .map(id_string)
            .unwrap_or_else(|| UNRESOLVED.to_owned());
        let base = match raw.get("id") {
            Some(Value::Null) | None => format!("e:{src}:{raw_type}:{tgt}"),
            Some(value) => id_string(value),
        };
        prepared.push((src, raw_type, tgt, base, attrs(raw, RESERVED_EDGE)));
    }
    prepared.sort_by(|left, right| {
        left.0
            .cmp(&right.0)
            .then_with(|| left.1.cmp(&right.1))
            .then_with(|| left.2.cmp(&right.2))
            .then_with(|| left.3.cmp(&right.3))
            .then_with(|| canonical_json(&left.4).cmp(&canonical_json(&right.4)))
    });
    let mut used = BTreeSet::new();
    let mut output = Vec::with_capacity(prepared.len());
    for (src, raw_type, tgt, base, edge_attrs) in prepared {
        let mut id = base.clone();
        let mut suffix = 2usize;
        while !used.insert(id.clone()) {
            id = format!("{base}#{suffix}");
            suffix += 1;
        }
        output.push(Edge {
            id,
            src,
            tgt,
            display_type: if resolved.contains(raw_type.as_str()) {
                raw_type.clone()
            } else {
                UNRESOLVED.to_owned()
            },
            raw_type,
            attrs: edge_attrs,
        });
    }
    output.sort_by(|left, right| id_cmp(&left.id, &right.id));
    Ok((output, dangling))
}

fn scope_graph(
    nodes: &[Node],
    edges: &[Edge],
    scope: &Value,
    depth: Option<usize>,
    scope_root: Option<&str>,
) -> Result<(Vec<Node>, BTreeSet<String>), ViewError> {
    let allowed_types = scope["node_types"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let Some(root) = scope_root else {
        let selected = nodes
            .iter()
            .filter(|node| {
                allowed_types.is_empty() || allowed_types.contains(node.raw_type.as_str())
            })
            .cloned()
            .collect::<Vec<_>>();
        let ids = selected.iter().map(|node| node.id.clone()).collect();
        return Ok((selected, ids));
    };
    let root_node = nodes.iter().find(|node| node.id == root).ok_or_else(|| {
        fail(format!(
            "scope root {} is not in the graph",
            python_string_repr(root)
        ))
    })?;
    if !allowed_types.is_empty() && !allowed_types.contains(root_node.raw_type.as_str()) {
        return Err(fail(format!(
            "scope root {} is excluded by scope.node_types",
            python_string_repr(root)
        )));
    }
    let allowed_edges = scope["edge_types"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let mut adjacency: BTreeMap<&str, BTreeSet<&str>> = nodes
        .iter()
        .map(|node| (node.id.as_str(), BTreeSet::new()))
        .collect();
    for edge in edges {
        if !allowed_edges.is_empty() && !allowed_edges.contains(edge.raw_type.as_str()) {
            continue;
        }
        adjacency.entry(&edge.src).or_default().insert(&edge.tgt);
        adjacency.entry(&edge.tgt).or_default().insert(&edge.src);
    }
    let limit = depth.unwrap_or(1);
    let mut reached = BTreeSet::from([root]);
    let mut frontier = BTreeSet::from([root]);
    for _ in 0..limit.min(nodes.len()) {
        frontier = frontier
            .iter()
            .flat_map(|id| adjacency.get(id).into_iter().flatten())
            .filter(|neighbor| !reached.contains(**neighbor))
            .copied()
            .collect();
        if frontier.is_empty() {
            break;
        }
        reached.extend(frontier.iter().copied());
    }
    let selected = nodes
        .iter()
        .filter(|node| {
            reached.contains(node.id.as_str())
                && (allowed_types.is_empty() || allowed_types.contains(node.raw_type.as_str()))
        })
        .cloned()
        .collect::<Vec<_>>();
    let ids = selected.iter().map(|node| node.id.clone()).collect();
    Ok((selected, ids))
}

fn count_degrees(edges: &[Edge]) -> BTreeMap<String, usize> {
    let mut degrees = BTreeMap::new();
    for edge in edges {
        *degrees.entry(edge.src.clone()).or_insert(0) += 1;
        *degrees.entry(edge.tgt.clone()).or_insert(0) += 1;
    }
    degrees
}

fn numeric_weight(value: Option<&Value>) -> Option<f64> {
    let value = value?;
    if value.is_boolean() {
        return None;
    }
    let number = value.as_number()?.as_f64()?;
    (number.is_finite() && number >= 0.0).then_some(number)
}

fn rounded_six(value: f64) -> f64 {
    let scaled = value * 1_000_000.0;
    let floor = scaled.floor();
    let fraction = scaled - floor;
    let rounded = if fraction < 0.5 {
        floor
    } else if fraction > 0.5 || (floor as i64) % 2 != 0 {
        floor + 1.0
    } else {
        floor
    };
    rounded / 1_000_000.0
}

fn group_for(
    raw_type: &str,
    display_type: &str,
    attrs: &Map<String, Value>,
    collapse: &Value,
) -> (String, bool) {
    if display_type == UNRESOLVED {
        return (
            collapse["unresolved"]
                .as_str()
                .unwrap_or(UNRESOLVED)
                .to_owned(),
            false,
        );
    }
    if let Some(attribute) = collapse["by_attr"][raw_type].as_str() {
        let value = attrs.get(attribute);
        if value.map_or(true, |value| {
            !truthy(value) || py_string(value).trim().is_empty()
        }) {
            return (
                collapse["unresolved"]
                    .as_str()
                    .unwrap_or(UNRESOLVED)
                    .to_owned(),
                true,
            );
        }
        return (py_string(value.unwrap()).trim().to_owned(), true);
    }
    if let Some(group) = collapse["groups"][raw_type].as_str() {
        return (group.to_owned(), group != raw_type.to_lowercase());
    }
    (raw_type.to_lowercase(), false)
}

fn snapshot(graph: &Map<String, Value>, kind: &str, nodes: &[Node], root: Option<&str>) -> Value {
    let mut result = Map::from_iter([
        (
            "root".to_owned(),
            root.map(|value| Value::String(value.to_owned()))
                .unwrap_or(Value::Null),
        ),
        ("head".to_owned(), Value::Null),
        ("freshness".to_owned(), Value::Null),
        ("generated_at".to_owned(), Value::Null),
    ]);
    if let Some(repo) = nodes.iter().find(|node| node.raw_type == "Repo") {
        if let Some(attrs) = repo.attrs.as_object() {
            for key in ["root", "head", "freshness", "generated_at"] {
                if let Some(value) = attrs
                    .get(key)
                    .filter(|value| !value.is_null() && !py_string(value).trim().is_empty())
                {
                    result.insert(key.to_owned(), Value::String(py_string(value)));
                }
            }
        }
    } else if kind == "research" {
        if let Some(value) = graph.get("root").filter(|value| !value.is_null()) {
            result.insert("root".to_owned(), Value::String(py_string(value)));
        }
    }
    if let Some(value) = result.get("root").filter(|value| !value.is_null()) {
        result.insert("root".to_owned(), Value::String(py_string(value)));
    }
    Value::Object(result)
}

fn provenance(graph: &Map<String, Value>, kind: &str, source: Option<&str>) -> Value {
    let mut sources = BTreeSet::new();
    if let Some(values) = graph
        .get("provenance")
        .and_then(Value::as_object)
        .and_then(|values| values.get("sources"))
        .and_then(Value::as_array)
    {
        sources.extend(values.iter().map(py_string));
    }
    if let Some(source) = source.filter(|source| !source.is_empty()) {
        sources.insert(source.to_owned());
    }
    let mut result = Map::from_iter([
        (
            "sources".to_owned(),
            Value::Array(sources.into_iter().map(Value::String).collect()),
        ),
        ("derived".to_owned(), Value::Bool(true)),
        ("graph".to_owned(), Value::String(kind.to_owned())),
        (
            "graph_schema".to_owned(),
            graph
                .get("version")
                .or_else(|| graph.get("schema_version"))
                .cloned()
                .unwrap_or(Value::Null),
        ),
    ]);
    if let Some(investigation) = graph.get("investigation_id").filter(|value| truthy(value)) {
        result.insert(
            "investigation".to_owned(),
            Value::String(py_string(investigation)),
        );
    }
    Value::Object(result)
}

fn depth_value(value: Option<&Value>) -> Result<Option<usize>, ViewError> {
    let Some(value) = value else {
        return Ok(None);
    };
    if value.is_null() {
        return Ok(None);
    }
    let Some(number) = value.as_number() else {
        return Err(fail("depth must be an integer >= 0 or null"));
    };
    let raw = number.to_string();
    if raw.is_empty() || !raw.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(fail("depth must be an integer >= 0 or null"));
    }
    let depth = raw.parse::<usize>().unwrap_or(usize::MAX);
    Ok(Some(depth))
}

fn option_scope_root(value: Option<&Value>) -> Option<String> {
    value.filter(|value| !value.is_null()).map(id_string)
}

/// Build the deterministic view model from an explicit graph and aperture.
/// The aperture is validated here. This function performs no file or graph
/// source reads and does not resolve aperture names or repository overrides.
pub fn build_view(
    graph: &Value,
    aperture: &Value,
    options: &ViewOptions,
) -> Result<Value, ViewError> {
    let definition = validate_aperture(aperture).map_err(|error| fail(error.to_string()))?;
    let explicit_depth = depth_value(options.depth.as_ref())?;
    let data = graph_data(graph)?;
    let kind = graph_kind(data)?;
    let nodes = normalize_nodes(data, &definition)?;
    let all_node_ids = nodes
        .iter()
        .map(|node| node.id.clone())
        .collect::<BTreeSet<_>>();
    let (edges, dangling) = normalize_edges(data, &definition, &all_node_ids)?;

    let scope = &definition["scope"];
    let aperture_root = scope
        .get("root")
        .filter(|value| !value.is_null())
        .map(id_string);
    let override_root = option_scope_root(options.scope_root.as_ref());
    let effective_root = override_root.or(aperture_root);
    let effective_depth = explicit_depth.or_else(|| {
        scope
            .get("depth")
            .and_then(|value| depth_value(Some(value)).ok().flatten())
    });
    let (scoped_nodes, scoped_ids) = scope_graph(
        &nodes,
        &edges,
        scope,
        effective_depth,
        effective_root.as_deref(),
    )?;
    let allowed_edges = scope["edge_types"]
        .as_array()
        .map(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .collect::<BTreeSet<_>>()
        })
        .unwrap_or_default();
    let scoped_edges = edges
        .iter()
        .filter(|edge| {
            scoped_ids.contains(&edge.src)
                && scoped_ids.contains(&edge.tgt)
                && (allowed_edges.is_empty() || allowed_edges.contains(edge.raw_type.as_str()))
        })
        .cloned()
        .collect::<Vec<_>>();
    let scope_node_omitted = nodes.len() - scoped_nodes.len();
    let scope_edge_omitted = edges.len() - scoped_edges.len();

    let degree = count_degrees(&scoped_edges);
    let truncate = definition["limits"]["truncate"]
        .as_str()
        .unwrap_or("degree");
    let mut priority = scoped_nodes.clone();
    if truncate == "id" {
        priority.sort_by(|left, right| id_cmp(&left.id, &right.id));
    } else {
        priority.sort_by(|left, right| {
            degree
                .get(&right.id)
                .copied()
                .unwrap_or(0)
                .cmp(&degree.get(&left.id).copied().unwrap_or(0))
                .then_with(|| id_cmp(&left.id, &right.id))
        });
    }
    let node_limit = definition["limits"]["max_nodes"]
        .as_u64()
        .unwrap_or(usize::MAX as u64) as usize;
    let kept_nodes = priority.into_iter().take(node_limit).collect::<Vec<_>>();
    let kept_ids = kept_nodes
        .iter()
        .map(|node| node.id.clone())
        .collect::<BTreeSet<_>>();
    let node_cap_omitted = scoped_nodes.len() - kept_nodes.len();
    let mut capped_edges = scoped_edges
        .iter()
        .filter(|edge| kept_ids.contains(&edge.src) && kept_ids.contains(&edge.tgt))
        .cloned()
        .collect::<Vec<_>>();
    let edge_endpoint_omitted = scoped_edges.len() - capped_edges.len();
    capped_edges.sort_by(|left, right| id_cmp(&left.id, &right.id));
    let edge_limit = definition["limits"]["max_edges"]
        .as_u64()
        .unwrap_or(usize::MAX as u64) as usize;
    let edge_cap_omitted = capped_edges.len().saturating_sub(edge_limit);
    capped_edges.truncate(edge_limit);
    let kept_edges = capped_edges;

    let final_degree = count_degrees(&kept_edges);
    let max_degree = final_degree.values().copied().max().unwrap_or(0);
    let mut output_nodes = Vec::with_capacity(kept_nodes.len());
    let mut group_counts = BTreeMap::<String, usize>::new();
    let mut group_collapsed = BTreeMap::<String, usize>::new();
    let mut ordered_kept_nodes = kept_nodes;
    ordered_kept_nodes.sort_by(|left, right| id_cmp(&left.id, &right.id));
    for node in ordered_kept_nodes {
        let attrs = node.attrs.as_object().expect("node attrs are an object");
        let (group, collapsed) = group_for(
            &node.raw_type,
            &node.display_type,
            attrs,
            &definition["collapse"],
        );
        *group_counts.entry(group.clone()).or_insert(0) += 1;
        if collapsed {
            *group_collapsed.entry(group.clone()).or_insert(0) += 1;
        }
        let weight = numeric_weight(attrs.get("weight")).unwrap_or_else(|| {
            if max_degree == 0 {
                0.0
            } else {
                final_degree.get(&node.id).copied().unwrap_or(0) as f64 / max_degree as f64
            }
        });
        output_nodes.push(Value::Object(Map::from_iter([
            ("id".to_owned(), Value::String(node.id)),
            ("type".to_owned(), Value::String(node.display_type)),
            ("raw_type".to_owned(), Value::String(node.raw_type)),
            ("label".to_owned(), Value::String(node.label)),
            ("group".to_owned(), Value::String(group)),
            ("attrs".to_owned(), node.attrs),
            (
                "weight".to_owned(),
                Number::from_f64(rounded_six(weight))
                    .map(Value::Number)
                    .unwrap_or(Value::Null),
            ),
            ("key".to_owned(), Value::String(node.key)),
        ])));
    }

    let output_edges = kept_edges
        .iter()
        .map(|edge| {
            Value::Object(Map::from_iter([
                ("id".to_owned(), Value::String(edge.id.clone())),
                ("src".to_owned(), Value::String(edge.src.clone())),
                ("tgt".to_owned(), Value::String(edge.tgt.clone())),
                ("type".to_owned(), Value::String(edge.display_type.clone())),
                ("raw_type".to_owned(), Value::String(edge.raw_type.clone())),
                ("attrs".to_owned(), edge.attrs.clone()),
            ]))
        })
        .collect::<Vec<_>>();
    let groups = group_counts
        .iter()
        .map(|(group, count)| {
            Value::Object(Map::from_iter([
                ("id".to_owned(), Value::String(group.clone())),
                (
                    "label".to_owned(),
                    definition["collapse"]["labels"]
                        .get(group)
                        .cloned()
                        .unwrap_or_else(|| Value::String(group.clone())),
                ),
                (
                    "count".to_owned(),
                    Value::Number(Number::from(*count as u64)),
                ),
                (
                    "collapsed".to_owned(),
                    Value::Number(Number::from(
                        group_collapsed.get(group).copied().unwrap_or(0) as u64,
                    )),
                ),
            ]))
        })
        .collect::<Vec<_>>();
    let colors = group_counts
        .keys()
        .enumerate()
        .map(|(index, group)| {
            (
                group.clone(),
                Value::String(PALETTE[index % PALETTE.len()].to_owned()),
            )
        })
        .collect::<Map<String, Value>>();

    let mut omitted_by = Map::new();
    for (key, value) in [
        ("scope_nodes", scope_node_omitted),
        ("scope_edges", scope_edge_omitted),
        ("node_cap", node_cap_omitted),
        ("edge_endpoints", edge_endpoint_omitted),
        ("edge_cap", edge_cap_omitted),
        ("dangling_edges", dangling),
    ] {
        if value > 0 {
            omitted_by.insert(key.to_owned(), Value::Number(Number::from(value as u64)));
        }
    }
    let omitted_nodes = scope_node_omitted + node_cap_omitted;
    let omitted_edges = scope_edge_omitted + edge_endpoint_omitted + edge_cap_omitted + dangling;
    let mut reasons = Vec::new();
    if scope_node_omitted > 0 || scope_edge_omitted > 0 {
        reasons.push("scope filter");
    }
    if node_cap_omitted > 0 || edge_endpoint_omitted > 0 {
        reasons.push("node cap");
    }
    if edge_cap_omitted > 0 {
        reasons.push("edge cap");
    }
    if dangling > 0 {
        reasons.push("dangling edges");
    }
    let omitted = Value::Object(Map::from_iter([
        (
            "nodes".to_owned(),
            Value::Number(Number::from(omitted_nodes as u64)),
        ),
        (
            "edges".to_owned(),
            Value::Number(Number::from(omitted_edges as u64)),
        ),
        (
            "reason".to_owned(),
            Value::String(if reasons.is_empty() {
                "none".to_owned()
            } else {
                reasons.join("; ")
            }),
        ),
        ("by".to_owned(), Value::Object(omitted_by)),
    ]));

    Ok(Value::Object(Map::from_iter([
        (
            "schema".to_owned(),
            Value::Number(Number::from(VIEW_SCHEMA)),
        ),
        ("aperture".to_owned(), definition["id"].clone()),
        (
            "snapshot".to_owned(),
            snapshot(data, kind, &nodes, options.root.as_deref()),
        ),
        ("nodes".to_owned(), Value::Array(output_nodes)),
        ("edges".to_owned(), Value::Array(output_edges)),
        ("groups".to_owned(), Value::Array(groups)),
        (
            "legend".to_owned(),
            Value::Object(Map::from_iter([
                ("color".to_owned(), Value::Object(colors)),
                (
                    "encoding".to_owned(),
                    definition["render"]["encoding"].clone(),
                ),
            ])),
        ),
        (
            "layout".to_owned(),
            Value::Object(Map::from_iter([
                ("kind".to_owned(), definition["render"]["layout"].clone()),
                ("seed".to_owned(), definition["render"]["seed"].clone()),
            ])),
        ),
        (
            "provenance".to_owned(),
            provenance(data, kind, options.source.as_deref()),
        ),
        ("omitted".to_owned(), omitted),
    ])))
}
