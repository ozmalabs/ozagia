//! Self-contained accessible HTML projection for a validated report view.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::Value;

use crate::{node_dates, render_json, view::fail, ViewError};

const LAYOUT_WIDTH: f64 = 960.0;
const LAYOUT_HEIGHT: f64 = 640.0;
const DEFAULT_COLOR: &str = "#5b6b73";
const STYLE: &str = include_str!("../assets/view.css");
const SCRIPT: &str = include_str!("../assets/view.js");

#[derive(Default)]
struct Layout {
    positions: BTreeMap<String, (f64, f64)>,
    width: f64,
    height: f64,
    axis: Vec<(f64, String)>,
    integer_y: bool,
}

fn array<'a>(value: &'a Value, key: &str) -> &'a [Value] {
    value
        .get(key)
        .and_then(Value::as_array)
        .map(Vec::as_slice)
        .unwrap_or(&[])
}

fn null_value() -> &'static Value {
    static NULL: Value = Value::Null;
    &NULL
}

fn py_str(value: &Value) -> String {
    match value {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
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
                .map(|(key, value)| {
                    format!(
                        "{}: {}",
                        py_repr(&Value::String(key.clone())),
                        py_repr(value)
                    )
                })
                .collect::<Vec<_>>()
                .join(", ")
        ),
    }
}

fn py_repr(value: &Value) -> String {
    match value {
        Value::String(value) => format!(
            "'{}'",
            value
                .replace('\\', "\\\\")
                .replace('\'', "\\'")
                .replace('\n', "\\n")
        ),
        _ => py_str(value),
    }
}

fn escape(value: &str) -> String {
    value
        .chars()
        .map(|character| match character {
            '&' => "&amp;".to_owned(),
            '<' => "&lt;".to_owned(),
            '>' => "&gt;".to_owned(),
            '"' => "&quot;".to_owned(),
            '\'' => "&#x27;".to_owned(),
            _ => character.to_string(),
        })
        .collect()
}

fn esc(value: &Value) -> String {
    escape(&py_str(value))
}

fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(value) => *value,
        Value::Number(value) => value.as_f64().map(|value| value != 0.0).unwrap_or(true),
        Value::String(value) => !value.is_empty(),
        Value::Array(value) => !value.is_empty(),
        Value::Object(value) => !value.is_empty(),
    }
}

fn short(value: &Value, limit: usize) -> String {
    let text = py_str(value);
    let chars = text.chars().collect::<Vec<_>>();
    if chars.len() <= limit {
        text
    } else {
        chars[..limit - 1].iter().collect::<String>() + "…"
    }
}

fn color(value: &Value) -> String {
    let text = if truthy(value) {
        py_str(value)
    } else {
        String::new()
    };
    let valid = text.strip_prefix('#').is_some_and(|hex| {
        (3..=8).contains(&hex.len()) && hex.bytes().all(|byte| byte.is_ascii_hexdigit())
    });
    if valid {
        text
    } else {
        DEFAULT_COLOR.to_owned()
    }
}

fn node_color(node: &Value, colors: &Value) -> String {
    let group = node.get("group").map(py_str).unwrap_or_default();
    color(colors.get(group).unwrap_or(&Value::Null))
}

fn weight(node: &Value) -> f64 {
    let value = node
        .get("weight")
        .filter(|value| truthy(value))
        .unwrap_or(&Value::Null);
    let number = match value {
        Value::Number(value) => value.as_f64().unwrap_or(0.0),
        Value::String(value) => value.parse().unwrap_or(0.0),
        Value::Bool(value) => {
            if *value {
                1.0
            } else {
                0.0
            }
        }
        _ => 0.0,
    };
    if number.is_finite() && number > 0.0 {
        number
    } else {
        0.0
    }
}

fn float_text(value: f64) -> String {
    let text = value.to_string();
    if text.contains('.') || text.contains('e') {
        text
    } else {
        format!("{text}.0")
    }
}

fn coordinate_text(value: f64, integer: bool) -> String {
    if integer {
        format!("{value:.0}")
    } else {
        float_text(value)
    }
}

fn nodes(view: &Value) -> &[Value] {
    array(view, "nodes")
}
fn edges(view: &Value) -> &[Value] {
    array(view, "edges")
}

fn id(value: &Value) -> String {
    value.get("id").map(py_str).unwrap_or_default()
}

fn edge_pairs<'a>(view: &'a Value, layout: &Layout) -> Vec<(&'a Value, (f64, f64), (f64, f64))> {
    edges(view)
        .iter()
        .filter_map(|edge| {
            let src = edge.get("src").map(py_str)?;
            let tgt = edge.get("tgt").map(py_str)?;
            Some((
                edge,
                *layout.positions.get(&src)?,
                *layout.positions.get(&tgt)?,
            ))
        })
        .collect()
}

fn rng(seed: i64) -> impl FnMut() -> f64 {
    let mut state = (seed as u64 & 0x7fff_ffff).max(1);
    move || {
        state = (1_103_515_245u64.wrapping_mul(state).wrapping_add(12_345)) & 0x7fff_ffff;
        state as f64 / 0x7fff_ffff as f64
    }
}

fn force_layout(view: &Value, seed: i64) -> Layout {
    let items = nodes(view);
    let count = items.len();
    let width = LAYOUT_WIDTH.max((700 + count * 4).min(1800) as f64);
    let height = LAYOUT_HEIGHT.max((480 + count * 3).min(1200) as f64);
    let mut output = Layout {
        width,
        height,
        ..Layout::default()
    };
    if count == 0 {
        return output;
    }
    if count == 1 {
        output
            .positions
            .insert(id(&items[0]), (width / 2.0, height / 2.0));
        return output;
    }
    let mut random = rng(seed);
    let ids = items.iter().map(id).collect::<Vec<_>>();
    for (index, node_id) in ids.iter().enumerate() {
        let angle = 2.0 * std::f64::consts::PI * index as f64 / count as f64 + random() * 0.12;
        let radius = width.min(height) * (0.18 + 0.22 * random());
        output.positions.insert(
            node_id.clone(),
            (
                width / 2.0 + angle.cos() * radius,
                height / 2.0 + angle.sin() * radius,
            ),
        );
    }
    let pairs = edges(view)
        .iter()
        .filter_map(|edge| {
            let src = edge.get("src").map(py_str)?;
            let tgt = edge.get("tgt").map(py_str)?;
            (output.positions.contains_key(&src) && output.positions.contains_key(&tgt))
                .then_some((src, tgt))
        })
        .collect::<Vec<_>>();
    let k = ((width * height) / count.max(1) as f64).sqrt();
    let mut temperature = width / 8.0;
    let iterations = if count <= 120 { 60 } else { 36 };
    let margin = 48.0;
    for _ in 0..iterations {
        let mut movement = ids
            .iter()
            .map(|node_id| (node_id.clone(), (0.0, 0.0)))
            .collect::<BTreeMap<_, _>>();
        for i in 0..ids.len() {
            for j in i + 1..ids.len() {
                let (lx, ly) = output.positions[&ids[i]];
                let (rx, ry) = output.positions[&ids[j]];
                let (mut dx, mut dy) = (lx - rx, ly - ry);
                let mut distance = dx.hypot(dy);
                if distance < 0.01 {
                    dx = 0.01 * (i + 1) as f64;
                    dy = 0.01;
                    distance = 0.02;
                }
                let force = k * k / distance;
                let (ux, uy) = (dx / distance, dy / distance);
                let left = movement.get_mut(&ids[i]).unwrap();
                left.0 += ux * force;
                left.1 += uy * force;
                let right = movement.get_mut(&ids[j]).unwrap();
                right.0 -= ux * force;
                right.1 -= uy * force;
            }
        }
        for (src, tgt) in &pairs {
            let (sx, sy) = output.positions[src];
            let (tx, ty) = output.positions[tgt];
            let (dx, dy) = (sx - tx, sy - ty);
            let distance = dx.hypot(dy).max(0.01);
            let force = distance * distance / k;
            let (ux, uy) = (dx / distance, dy / distance);
            let source = movement.get_mut(src).unwrap();
            source.0 -= ux * force;
            source.1 -= uy * force;
            let target = movement.get_mut(tgt).unwrap();
            target.0 += ux * force;
            target.1 += uy * force;
        }
        for node_id in &ids {
            let (mx, my) = movement[node_id];
            let distance = mx.hypot(my).max(1.0);
            let step = distance.min(temperature);
            let (x, y) = output.positions[node_id];
            output.positions.insert(
                node_id.clone(),
                (
                    (x + mx / distance * step).clamp(margin, width - margin),
                    (y + my / distance * step).clamp(margin, height - margin),
                ),
            );
        }
        temperature *= 0.94;
    }
    for position in output.positions.values_mut() {
        position.0 = (position.0 * 10.0).round() / 10.0;
        position.1 = (position.1 * 10.0).round() / 10.0;
    }
    output
}

fn grid_layout(items: &[Value]) -> Layout {
    let count = items.len();
    let columns = (count as f64).sqrt().ceil().max(1.0) as usize;
    let rows = (count + columns - 1) / columns;
    let width = LAYOUT_WIDTH.max((columns * 180) as f64);
    let height = 420.0f64.max((rows * 90) as f64);
    let mut output = Layout {
        width,
        height,
        ..Layout::default()
    };
    for (index, node) in items.iter().enumerate() {
        let (row, column) = (index / columns, index % columns);
        output.positions.insert(
            id(node),
            (
                width * (column as f64 + 0.5) / columns as f64,
                height * (row as f64 + 0.5) / rows.max(1) as f64,
            ),
        );
    }
    output
}

fn layered_layout(view: &Value) -> Layout {
    let items = nodes(view);
    let count = items.len();
    if count == 0 {
        return Layout {
            width: LAYOUT_WIDTH,
            height: LAYOUT_HEIGHT,
            ..Layout::default()
        };
    }
    let ids = items.iter().map(id).collect::<Vec<_>>();
    let known = ids.iter().cloned().collect::<BTreeSet<_>>();
    let mut adjacency = ids
        .iter()
        .map(|id| (id.clone(), Vec::<String>::new()))
        .collect::<BTreeMap<_, _>>();
    let mut indegree = ids
        .iter()
        .map(|id| (id.clone(), 0usize))
        .collect::<BTreeMap<_, _>>();
    let mut seen = BTreeSet::new();
    for edge in edges(view) {
        let Some(src) = edge.get("src").map(py_str) else {
            continue;
        };
        let Some(tgt) = edge.get("tgt").map(py_str) else {
            continue;
        };
        if !known.contains(&src)
            || !known.contains(&tgt)
            || src == tgt
            || !seen.insert((src.clone(), tgt.clone()))
        {
            continue;
        }
        adjacency.get_mut(&src).unwrap().push(tgt.clone());
        *indegree.get_mut(&tgt).unwrap() += 1;
    }
    if seen.is_empty() {
        return grid_layout(items);
    }
    let mut layers = ids
        .iter()
        .map(|id| (id.clone(), 0usize))
        .collect::<BTreeMap<_, _>>();
    let mut ready = ids
        .iter()
        .filter(|id| indegree[*id] == 0)
        .cloned()
        .collect::<Vec<_>>();
    ready.sort();
    let mut processed = BTreeSet::new();
    while !ready.is_empty() {
        let node_id = ready.remove(0);
        processed.insert(node_id.clone());
        let mut others = adjacency[&node_id].clone();
        others.sort();
        for other in others {
            let next = layers[&node_id] + 1;
            let entry = layers.get_mut(&other).unwrap();
            *entry = (*entry).max(next);
            let degree = indegree.get_mut(&other).unwrap();
            *degree -= 1;
            if *degree == 0 {
                ready.push(other);
                ready.sort();
            }
        }
    }
    let mut leftover = ids
        .iter()
        .filter(|id| !processed.contains(*id))
        .cloned()
        .collect::<Vec<_>>();
    leftover.sort();
    if !leftover.is_empty() {
        let next = layers.values().copied().max().unwrap_or(0) + 1;
        for id in leftover {
            layers.insert(id, next);
        }
    }
    if layers.values().copied().collect::<BTreeSet<_>>().len() == 1 {
        return grid_layout(items);
    }
    let item_by_id = items
        .iter()
        .map(|node| (id(node), node))
        .collect::<BTreeMap<_, _>>();
    let mut by_layer = BTreeMap::<usize, Vec<&Value>>::new();
    for node_id in &ids {
        by_layer
            .entry(layers[node_id])
            .or_default()
            .push(item_by_id[node_id]);
    }
    for list in by_layer.values_mut() {
        list.sort_by_key(|node| (node.get("group").map(py_str).unwrap_or_default(), id(node)));
    }
    let layer_count = by_layer.keys().next_back().copied().unwrap_or(0) + 1;
    let max_rows = by_layer.values().map(Vec::len).max().unwrap_or(1);
    let width = LAYOUT_WIDTH.max((layer_count * 260) as f64);
    let height = 420.0f64.max((max_rows * 76) as f64);
    let mut output = Layout {
        width,
        height,
        ..Layout::default()
    };
    for (layer, list) in by_layer {
        let x = width * (layer as f64 + 0.5) / layer_count as f64;
        for (index, node) in list.iter().enumerate() {
            let y = height * (index as f64 + 0.5) / list.len() as f64;
            output.positions.insert(id(node), (x, y));
        }
    }
    output
}

fn timeline_layout(view: &Value) -> Result<Layout, ViewError> {
    let items = nodes(view);
    if items.is_empty() {
        return Ok(Layout {
            width: LAYOUT_WIDTH,
            height: LAYOUT_HEIGHT,
            ..Layout::default()
        });
    }
    let dates = node_dates(items)?;
    let groups = items
        .iter()
        .map(|node| node.get("group").map(py_str).unwrap_or_default())
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect::<Vec<_>>();
    let ids = items.iter().map(id).collect::<Vec<_>>();
    let dated = dates
        .values()
        .cloned()
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect::<Vec<_>>();
    let undated = ids.iter().any(|id| !dates.contains_key(id));
    let mut columns = dated.clone();
    if undated {
        columns.push("unknown".into());
    }
    if columns.is_empty() {
        columns.push("unknown".into());
    }
    let width = LAYOUT_WIDTH.max((columns.len() * 130) as f64);
    let column_x = columns
        .iter()
        .enumerate()
        .map(|(index, name)| {
            (
                name.clone(),
                width * (index as f64 + 0.5) / columns.len() as f64,
            )
        })
        .collect::<BTreeMap<_, _>>();
    let mut output = Layout {
        width,
        height: 420.0,
        integer_y: true,
        ..Layout::default()
    };
    for name in &dated {
        output.axis.push((column_x[name], name.clone()));
    }
    let mut ordered = items.iter().collect::<Vec<_>>();
    ordered.sort_by_key(|node| {
        let node_id = id(node);
        let column = dates
            .get(&node_id)
            .cloned()
            .unwrap_or_else(|| "unknown".into());
        (
            columns
                .iter()
                .position(|value| value == &column)
                .unwrap_or(0),
            node.get("group").map(py_str).unwrap_or_default(),
            node_id,
        )
    });
    let mut stacks = BTreeMap::<(String, String), usize>::new();
    let mut max_stack = 0usize;
    for node in ordered {
        let node_id = id(node);
        let column = dates
            .get(&node_id)
            .cloned()
            .unwrap_or_else(|| "unknown".into());
        let group = node.get("group").map(py_str).unwrap_or_default();
        let stack = stacks.entry((column.clone(), group.clone())).or_default();
        let index = *stack;
        *stack += 1;
        max_stack = max_stack.max(index + 1);
        let x = column_x[&column];
        let y = 90.0
            + groups.iter().position(|item| item == &group).unwrap_or(0) as f64 * 78.0
            + index as f64 * 26.0;
        output.positions.insert(node_id, (x, y));
    }
    output.height = 420.0f64.max(90.0 + groups.len() as f64 * 78.0 + max_stack as f64 * 26.0);
    Ok(output)
}

fn layout(view: &Value) -> Result<Layout, ViewError> {
    let layout = view
        .get("layout")
        .filter(|value| truthy(value))
        .unwrap_or(&Value::Null);
    let kind = layout
        .get("kind")
        .and_then(Value::as_str)
        .unwrap_or("force");
    let seed = layout.get("seed").and_then(Value::as_i64).unwrap_or(7);
    Ok(match kind {
        "layered" => layered_layout(view),
        "timeline" => timeline_layout(view)?,
        _ => force_layout(view, seed),
    })
}

fn object_view<'a>(value: &'a Value, key: &str) -> &'a Value {
    value
        .get(key)
        .filter(|value| truthy(value))
        .unwrap_or_else(|| null_value())
}

fn field_str(value: &Value, key: &str, default: &str) -> String {
    value
        .get(key)
        .map(py_str)
        .unwrap_or_else(|| default.to_owned())
}

fn valid_node_color(node: &Value, colors: &Value) -> String {
    node_color(node, colors)
}

fn svg_graph(view: &Value) -> Result<String, ViewError> {
    let items = nodes(view);
    let graph_edges = edges(view);
    let placed = layout(view)?;
    let colors = object_view(view, "legend")
        .get("color")
        .unwrap_or(&Value::Null);
    let kind = object_view(view, "layout")
        .get("kind")
        .and_then(Value::as_str)
        .unwrap_or("force");
    let mut parts = vec![format!("<svg id=\"graph-svg\" viewBox=\"0 0 {:.0} {:.0}\" data-layout=\"{}\" role=\"img\" aria-label=\"Graph view\">", placed.width, placed.height, escape(kind)),
        "<defs><marker id=\"arrow\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" markerWidth=\"5\" markerHeight=\"5\" orient=\"auto-start-reverse\"><path d=\"M 0 0 L 10 5 L 0 10 z\" fill=\"#8a99a8\"></path></marker></defs>".into(),
        "<g class=\"edges\">".into()];
    for (edge, (sx, sy), (tx, ty)) in edge_pairs(view, &placed) {
        let raw_type = edge
            .get("raw_type")
            .or_else(|| edge.get("type"))
            .unwrap_or(&Value::Null);
        let label = format!(
            "{}: {} → {}",
            py_str(raw_type),
            edge.get("src").map(py_str).unwrap_or_default(),
            edge.get("tgt").map(py_str).unwrap_or_default()
        );
        parts.push(format!("<line x1=\"{}\" y1=\"{}\" x2=\"{}\" y2=\"{}\" stroke=\"#b7c2cc\" stroke-width=\"1.2\" marker-end=\"url(#arrow)\" data-edge-id=\"{}\"><title>{}</title></line>", float_text(sx), coordinate_text(sy, placed.integer_y), float_text(tx), coordinate_text(ty, placed.integer_y), escape(&field_str(edge, "id", "")), escape(&label)));
    }
    parts.push("</g><g class=\"nodes\">".into());
    for node in items {
        let node_id = id(node);
        let (x, y) = placed
            .positions
            .get(&node_id)
            .copied()
            .unwrap_or((0.0, 0.0));
        let radius = 8.0 + 14.0 * weight(node).sqrt().min(1.0);
        let node_color = valid_node_color(node, colors);
        let label_fallback = Value::String(node_id.clone());
        let label_value = node.get("label").unwrap_or(&label_fallback);
        let label = short(label_value, 44);
        let type_fallback = Value::String("other".into());
        let node_type = node.get("type").unwrap_or(&type_fallback);
        parts.push(format!("<g class=\"node\" data-node=\"{}\" tabindex=\"0\" role=\"button\" aria-label=\"{}\"><circle cx=\"{}\" cy=\"{}\" r=\"{:.1}\" fill=\"{}\" fill-opacity=\"0.88\" stroke=\"#ffffff\" stroke-width=\"1.5\"></circle><text x=\"{}\" y=\"{}\" text-anchor=\"middle\" class=\"node-label\">{}</text><title>{} [{}]</title></g>", escape(&node_id), esc(label_value), float_text(x), coordinate_text(y, placed.integer_y), radius, node_color, float_text(x), float_text(y + radius + 13.0), escape(&label), esc(label_value), esc(node_type)));
    }
    parts.push("</g>".into());
    if !placed.axis.is_empty() {
        parts.push("<g class=\"axis\">".into());
        for (x, label) in &placed.axis {
            parts.push(format!(
                "<text x=\"{}\" y=\"{}\" text-anchor=\"middle\" class=\"axis-label\">{}</text>",
                float_text(*x),
                format!("{:.0}", placed.height - 18.0),
                escape(label)
            ));
        }
        parts.push("</g>".into());
    }
    parts.push("</svg>".into());
    let _ = graph_edges;
    Ok(parts.join("\n"))
}

fn matrix_graph(view: &Value) -> String {
    let items = nodes(view);
    let graph_edges = edges(view);
    if items.is_empty() {
        return "<p class=\"empty\">No nodes in this view.</p>".into();
    }
    let colors = object_view(view, "legend")
        .get("color")
        .unwrap_or(&Value::Null);
    let cell = (700.0 / items.len().max(1) as f64).clamp(7.0, 24.0);
    let (left, top) = (170.0, 150.0);
    let width = left + items.len() as f64 * cell + 24.0;
    let height = top + items.len() as f64 * cell + 24.0;
    let indices = items
        .iter()
        .enumerate()
        .map(|(index, node)| (id(node), index))
        .collect::<BTreeMap<_, _>>();
    let mut edge_cells = BTreeMap::<(usize, usize), Vec<&Value>>::new();
    for edge in graph_edges {
        if let (Some(src), Some(tgt)) = (
            edge.get("src")
                .map(py_str)
                .and_then(|id| indices.get(&id).copied()),
            edge.get("tgt")
                .map(py_str)
                .and_then(|id| indices.get(&id).copied()),
        ) {
            edge_cells.entry((src, tgt)).or_default().push(edge);
        }
    }
    let mut parts = vec![format!("<svg id=\"graph-svg\" viewBox=\"0 0 {:.0} {:.0}\" data-layout=\"matrix\" role=\"img\" aria-label=\"Adjacency matrix\">", width, height), "<rect x=\"0\" y=\"0\" width=\"100%\" height=\"100%\" fill=\"#ffffff\"></rect>".into()];
    let mut lines = Vec::new();
    for offset in 0..=items.len() {
        let x = left + offset as f64 * cell;
        let y = top + offset as f64 * cell;
        lines.push(format!(
            "M{:.1} {:.1}V{:.1}",
            x,
            top,
            top + items.len() as f64 * cell
        ));
        lines.push(format!(
            "M{:.1} {:.1}H{:.1}",
            left,
            y,
            left + items.len() as f64 * cell
        ));
    }
    parts.push(format!(
        "<path d=\"{}\" stroke=\"#e3e8ee\" stroke-width=\"0.7\" fill=\"none\"></path>",
        lines.join(" ")
    ));
    for ((row, column), edges) in edge_cells {
        let node_color = valid_node_color(&items[row], colors);
        let label = edges
            .iter()
            .map(|edge| {
                let raw_type = edge
                    .get("raw_type")
                    .or_else(|| edge.get("type"))
                    .map(py_str)
                    .unwrap_or_default();
                format!(
                    "{}: {} → {}",
                    raw_type,
                    edge.get("src").map(py_str).unwrap_or_default(),
                    edge.get("tgt").map(py_str).unwrap_or_default()
                )
            })
            .collect::<Vec<_>>()
            .join(" | ");
        parts.push(format!("<rect x=\"{:.1}\" y=\"{:.1}\" width=\"{:.1}\" height=\"{:.1}\" fill=\"{}\" fill-opacity=\"0.9\"><title>{}</title></rect>", left + column as f64 * cell, top + row as f64 * cell, cell, cell, node_color, escape(&label)));
    }
    let label_step = if items.len() <= 70 {
        1
    } else {
        (items.len() / 40).max(1)
    };
    for (position, node) in items.iter().enumerate() {
        if position % label_step != 0 {
            continue;
        }
        let node_id = id(node);
        let node_color = valid_node_color(node, colors);
        let label = short(
            node.get("label").unwrap_or(&Value::String(node_id.clone())),
            20,
        );
        let y = top + position as f64 * cell + cell / 2.0;
        parts.push(format!(
            "<rect x=\"{:.1}\" y=\"{:.1}\" width=\"9\" height=\"9\" fill=\"{}\"></rect>",
            left - 150.0,
            y - 5.0,
            node_color
        ));
        parts.push(format!("<text x=\"{:.1}\" y=\"{:.1}\" text-anchor=\"end\" dominant-baseline=\"middle\" class=\"axis-label\" data-node=\"{}\">{}</text>", left - 8.0, y, escape(&node_id), escape(&label)));
        let x = left + position as f64 * cell + cell / 2.0;
        parts.push(format!("<text x=\"{:.1}\" y=\"{:.1}\" text-anchor=\"start\" transform=\"rotate(-55 {:.1} {:.1})\" class=\"axis-label\" data-node=\"{}\">{}</text>", x, top - 8.0, x, top - 8.0, escape(&node_id), escape(&label)));
    }
    parts.push("</svg>".into());
    parts.join("\n")
}

fn table_graph(view: &Value) -> String {
    let items = nodes(view);
    let graph_edges = edges(view);
    let colors = object_view(view, "legend")
        .get("color")
        .unwrap_or(&Value::Null);
    let mut parts = vec!["<div class=\"tables\">".to_owned(), "<h3>Nodes</h3>".into()];
    if !items.is_empty() {
        parts.push("<table class=\"node-table\"><thead><tr><th>Type</th><th>Label</th><th>Group</th><th>Weight</th><th>Key</th></tr></thead><tbody>".into());
        for node in items {
            let node_id = node.get("id").unwrap_or(&Value::Null);
            let node_color = valid_node_color(node, colors);
            let node_weight = format!("{:.3}", weight(node));
            parts.push(format!("<tr data-node=\"{}\" tabindex=\"0\"><td>{}</td><td><span class=\"swatch\" style=\"background:{}\"></span>{}</td><td>{}</td><td>{}</td><td><code>{}</code></td></tr>", esc(node_id), esc(node.get("type").unwrap_or(&Value::String("other".into()))), node_color, esc(node.get("label").unwrap_or(&Value::Null)), esc(node.get("group").unwrap_or(&Value::Null)), node_weight, esc(node.get("key").unwrap_or(&Value::Null))));
        }
        parts.push("</tbody></table>".into());
    } else {
        parts.push("<p class=\"empty\">No nodes in this view.</p>".into());
    }
    parts.push("<h3>Edges</h3>".into());
    if !graph_edges.is_empty() {
        parts.push("<table class=\"edge-table\"><thead><tr><th>Type</th><th>Source</th><th>Target</th><th>ID</th></tr></thead><tbody>".into());
        for edge in graph_edges {
            parts.push(format!(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td><code>{}</code></td></tr>",
                esc(edge.get("type").unwrap_or(&Value::String("other".into()))),
                esc(edge.get("src").unwrap_or(&Value::Null)),
                esc(edge.get("tgt").unwrap_or(&Value::Null)),
                esc(edge.get("id").unwrap_or(&Value::Null))
            ));
        }
        parts.push("</tbody></table>".into());
    } else {
        parts.push("<p class=\"empty\">No edges in this view.</p>".into());
    }
    parts.push("</div>".into());
    parts.join("\n")
}

fn graph_section(view: &Value) -> Result<String, ViewError> {
    let kind = object_view(view, "layout")
        .get("kind")
        .and_then(Value::as_str)
        .unwrap_or("force");
    if nodes(view).is_empty() {
        return Ok(format!("<section class=\"graph-view\" data-layout=\"{}\"><p class=\"empty\">No nodes in this view.</p></section>", escape(kind)));
    }
    let body = match kind {
        "table" => table_graph(view),
        "matrix" => matrix_graph(view),
        _ => svg_graph(view)?,
    };
    Ok(format!(
        "<section class=\"graph-view\" data-layout=\"{}\">{}</section>",
        escape(kind),
        body
    ))
}

fn legend_section(view: &Value) -> String {
    let groups = array(view, "groups");
    let colors = object_view(view, "legend")
        .get("color")
        .unwrap_or(&Value::Null);
    let mut parts = vec!["<section class=\"legend\"><h2>Legend</h2>".to_owned()];
    if groups.is_empty() {
        parts.push("<p class=\"muted\">No groups.</p>".into());
    } else {
        parts.push("<ul class=\"legend-list\">".into());
        for group in groups {
            let group_id = field_str(group, "id", "");
            let node_color = color(colors.get(&group_id).unwrap_or(&Value::Null));
            let collapsed = group.get("collapsed").and_then(Value::as_i64).unwrap_or(0);
            let count = group.get("count").and_then(Value::as_i64).unwrap_or(0);
            let extra = if collapsed != 0 {
                format!(" · {collapsed} collapsed")
            } else {
                String::new()
            };
            parts.push(format!("<li><span class=\"swatch\" style=\"background:{}\"></span><strong>{}</strong><span class=\"muted\"> ({}{})</span></li>", node_color, escape(&field_str(group, "label", &group_id)), count, escape(&extra)));
        }
        parts.push("</ul>".into());
    }
    parts.push("</section>".into());
    parts.join("\n")
}

fn write_compact_json(value: &Value, output: &mut String) -> Result<(), ViewError> {
    match value {
        Value::Null => output.push_str("null"),
        Value::Bool(value) => output.push_str(if *value { "true" } else { "false" }),
        Value::Number(_) => output.push_str(render_json(value)?.trim_end_matches('\n')),
        Value::String(value) => {
            output.push_str(&serde_json::to_string(value).map_err(|error| fail(error.to_string()))?)
        }
        Value::Array(values) => {
            output.push('[');
            for (index, value) in values.iter().enumerate() {
                if index != 0 {
                    output.push_str(", ");
                }
                write_compact_json(value, output)?;
            }
            output.push(']');
        }
        Value::Object(values) => {
            output.push('{');
            let mut keys = values.keys().collect::<Vec<_>>();
            keys.sort();
            for (index, key) in keys.iter().enumerate() {
                if index != 0 {
                    output.push_str(", ");
                }
                output.push_str(
                    &serde_json::to_string(*key).map_err(|error| fail(error.to_string()))?,
                );
                output.push_str(": ");
                write_compact_json(&values[*key], output)?;
            }
            output.push('}');
        }
    }
    Ok(())
}

fn json_for_script(value: &Value) -> Result<String, ViewError> {
    let mut text = String::new();
    write_compact_json(value, &mut text)?;
    text = text
        .replace('&', "\\u0026")
        .replace('<', "\\u003c")
        .replace('>', "\\u003e")
        .replace('\u{2028}', "\\u2028")
        .replace('\u{2029}', "\\u2029");
    Ok(text)
}

fn snapshot_section(view: &Value) -> Result<String, ViewError> {
    let snapshot = object_view(view, "snapshot");
    let provenance = object_view(view, "provenance");
    let mut parts = vec![
        "<section class=\"provenance\"><h2>Provenance and snapshot</h2>".to_owned(),
        "<dl class=\"facts\">".into(),
    ];
    for key in ["root", "head", "freshness", "generated_at"] {
        let value = snapshot.get(key).unwrap_or(&Value::Null);
        let rendered = if value.is_null() {
            "not recorded".to_owned()
        } else {
            esc(value)
        };
        parts.push(format!("<dt>{}</dt><dd>{}</dd>", escape(key), rendered));
    }
    for key in ["graph", "graph_schema", "investigation"] {
        if let Some(value) = provenance.get(key).filter(|value| !value.is_null()) {
            parts.push(format!("<dt>{}</dt><dd>{}</dd>", escape(key), esc(value)));
        }
    }
    parts.push("</dl>".into());
    parts.push("<p class=\"muted\">This view does not compute freshness or provenance; it only reports what the graph records.</p>".into());
    parts.push("<h3>Sources</h3>".into());
    let sources = provenance
        .get("sources")
        .filter(|value| truthy(value))
        .and_then(Value::as_array)
        .map(Vec::as_slice)
        .unwrap_or(&[]);
    if sources.is_empty() {
        parts.push("<p class=\"muted\">No source paths were recorded with this view.</p>".into());
    } else {
        parts.push(format!(
            "<ul>{}</ul>",
            sources
                .iter()
                .map(|item| format!("<li><code>{}</code></li>", esc(item)))
                .collect::<String>()
        ));
    }
    let json = render_json(provenance)?.trim_end_matches('\n').to_owned();
    parts.push(format!("<pre>{}</pre></section>", escape(&json)));
    Ok(parts.join("\n"))
}

fn omitted_section(view: &Value) -> String {
    let omitted = object_view(view, "omitted");
    let count = |key: &str| omitted.get(key).and_then(Value::as_i64).unwrap_or(0);
    let node_count = count("nodes");
    let edge_count = count("edges");
    let reason = omitted
        .get("reason")
        .filter(|value| truthy(value))
        .map(py_str)
        .unwrap_or_else(|| "none".into());
    let mut parts = vec!["<section class=\"omitted\"><h2>Omitted</h2>".to_owned()];
    if node_count != 0 || edge_count != 0 {
        parts.push(format!("<p class=\"warning\">{node_count} node(s) and {edge_count} edge(s) were omitted: {}.</p>", escape(&reason)));
        let breakdown = omitted
            .get("by")
            .filter(|value| truthy(value))
            .and_then(Value::as_object);
        if let Some(breakdown) = breakdown.filter(|value| !value.is_empty()) {
            parts.push("<ul class=\"facts-list\">".into());
            let mut keys = breakdown.keys().collect::<Vec<_>>();
            keys.sort();
            for key in keys {
                parts.push(format!(
                    "<li><code>{}</code>: {}</li>",
                    escape(key),
                    esc(&breakdown[key])
                ));
            }
            parts.push("</ul>".into());
        }
    } else {
        parts.push(
            "<p class=\"muted\">0 node(s) and 0 edge(s) omitted; nothing was omitted.</p>".into(),
        );
    }
    parts.push("</section>".into());
    parts.join("\n")
}

fn header(view: &Value, title: &str) -> String {
    let layout = object_view(view, "layout");
    format!("<header><h1>{}</h1><p class=\"meta\">aperture <strong>{}</strong> · layout <strong>{}</strong> · seed {} · {} nodes · {} edges · schema {}</p><p class=\"note\">A view is a projection of the graph, not a truth claim. It does not add support, consensus, freshness or provenance.</p></header>", escape(title), esc(view.get("aperture").unwrap_or(&Value::String(String::new()))), esc(layout.get("kind").unwrap_or(&Value::String("force".into()))), esc(layout.get("seed").unwrap_or(&Value::Number(7.into()))), nodes(view).len(), edges(view).len(), esc(view.get("schema").unwrap_or(&Value::Number(1.into()))))
}

/// Render a view as self-contained HTML. Dynamic text, markup attributes, and
/// the embedded JSON payload are escaped independently for their contexts.
pub fn render_html(view: &Value, title: Option<&str>) -> Result<String, ViewError> {
    let title = title
        .filter(|title| !title.is_empty())
        .map(str::to_owned)
        .unwrap_or_else(|| {
            format!(
                "{} view",
                view.get("aperture")
                    .map(py_str)
                    .unwrap_or_else(|| "graph".into())
            )
        });
    let payload = json_for_script(view)?;
    let snapshot = snapshot_section(view)?;
    let graph = graph_section(view)?;
    let parts = vec!["<!DOCTYPE html>".to_owned(), "<html lang=\"en\">".into(), "<head>".into(), "<meta charset=\"utf-8\">".into(), "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">".into(), format!("<title>{} — ozagia view</title>", escape(&title)), format!("<style>{STYLE}</style>"), "</head>".into(), "<body>".into(), header(view, &title), "<main>".into(), graph, "<aside id=\"inspector\"><h2>Node inspector</h2><div id=\"inspector-body\"><p class=\"muted\">Select a node to inspect its id, type, group and recorded attributes.</p></div></aside>".into(), "</main>".into(), legend_section(view), snapshot, omitted_section(view), format!("<script type=\"application/json\" id=\"view-data\">{payload}</script>"), format!("<script>{SCRIPT}</script>"), "</body>".into(), "</html>".into(), String::new()];
    Ok(parts.join("\n"))
}
