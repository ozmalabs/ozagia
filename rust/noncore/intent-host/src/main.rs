use ratatui::{
    backend::TestBackend,
    layout::{Constraint, Direction, Layout},
    widgets::{Block, Borders, Paragraph},
    Terminal,
};
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{self, Write},
};

fn admitted(intent: &Value) -> bool {
    let case = &intent["cases"]["admitted_for_presentation"];
    let Some(guards) = intent["guards"].as_array() else {
        return false;
    };
    let Some(context) = intent["context"].as_array() else {
        return false;
    };
    intent["schema"] == "ozagia.interface_intent.project_decision.v1"
        && intent["task"] == "project.decision.record"
        && ["application", "target", "revision"]
            .iter()
            .all(|k| intent[*k].as_str().is_some_and(|v| !v.trim().is_empty()))
        && intent["revision"]
            .as_str()
            .is_some_and(|s| s.bytes().all(|b| b.is_ascii_digit()))
        && guards.iter().all(|g| {
            matches!(
                g.as_str(),
                Some(
                    "pending_current_gate"
                        | "active_project_link"
                        | "authorized_approver"
                        | "exact_review_binding"
                )
            )
        })
        && ["pending_current_gate", "active_project_link"]
            .iter()
            .all(|g| guards.iter().any(|v| v == *g))
        && ["scope", "target", "decision", "consequences"]
            .iter()
            .all(|r| context.iter().any(|v| v["role"] == *r))
        && case["operation_state"] != "unknown"
        && case.get("unresolved_operation").is_none_or(|v| v == false)
        && [
            "stable_identity",
            "accessible_context",
            "controls_visible",
            "keyboard_path",
        ]
        .iter()
        .all(|key| case[*key] == true)
}

fn render(intent: &Value, admission: bool) -> Result<String, String> {
    for field in [
        "task", "target", "revision", "phases", "outcomes", "context", "cases",
    ] {
        if intent.get(field).is_none() {
            return Err(format!("missing {field}"));
        }
    }
    let phases = intent["phases"]
        .as_array()
        .ok_or("phases must be an array")?;
    let outcomes = intent["outcomes"]
        .as_array()
        .ok_or("outcomes must be an array")?;
    let phase_text = phases
        .iter()
        .filter_map(Value::as_str)
        .collect::<Vec<_>>()
        .join(", ");
    let outcome_text = outcomes
        .iter()
        .filter_map(Value::as_str)
        .collect::<Vec<_>>()
        .join(", ");
    let lines = vec![
        format!("Scope: {}", intent["application"].as_str().unwrap_or("")),
        format!("Task: {}", intent["task"].as_str().unwrap_or("")),
        format!("Target: {}", intent["target"].as_str().unwrap_or("")),
        format!("Revision: {}", intent["revision"].as_str().unwrap_or("")),
        format!("Phases: {phase_text}"),
        format!("Outcomes: {outcome_text}"),
        format!(
            "Presentation: {}",
            if admission {
                "admitted"
            } else {
                "not admitted"
            }
        ),
        "Read only · no effects".to_string(),
    ];
    let backend = TestBackend::new(180, 16);
    let mut terminal = Terminal::new(backend).map_err(|e| e.to_string())?;
    terminal
        .draw(|frame| {
            let areas = Layout::default()
                .direction(Direction::Vertical)
                .constraints([Constraint::Min(1)])
                .split(frame.area());
            frame.render_widget(
                Paragraph::new(lines.join("\n")).block(
                    Block::default()
                        .title("Project decision")
                        .borders(Borders::ALL),
                ),
                areas[0],
            );
        })
        .map_err(|e| e.to_string())?;
    Ok(terminal
        .backend()
        .buffer()
        .content()
        .iter()
        .map(|cell| cell.symbol())
        .collect::<Vec<_>>()
        .join("")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" "))
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let path = env::args()
        .nth(1)
        .ok_or("usage: ozagia-intent-host FIXTURE.json")?;
    let fixture: Value = serde_json::from_slice(&fs::read(path)?)?;
    let admission = admitted(&fixture);
    let text = render(&fixture, admission).map_err(io::Error::other)?;
    let result = json!({"schema":"ozagia.intent_view.v1", "host":"ratatui", "task":fixture["task"], "target":fixture["target"], "revision":fixture["revision"], "phases":fixture["phases"], "outcomes":fixture["outcomes"], "admitted_for_presentation":admission, "writable":false, "layout":"terminal-sections", "sections":["scope","target","decision","consequences","phase","outcome"], "rendered":text});
    writeln!(io::stdout(), "{}", result)?;
    Ok(())
}
