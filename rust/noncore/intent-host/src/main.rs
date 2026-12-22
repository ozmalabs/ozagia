use ratatui::{
    backend::TestBackend,
    style::{Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Borders, Paragraph, Wrap},
    Terminal,
};
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{self, Write},
};

fn admitted(intent: &Value) -> bool {
    let case = &intent["cases"]["admitted_for_presentation"];
    let (Some(guards), Some(context)) = (intent["guards"].as_array(), intent["context"].as_array())
    else {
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
        .all(|k| case[*k] == true)
}

fn lines(intent: &Value, admission: bool) -> Vec<String> {
    let vals = |key: &str| {
        intent[key]
            .as_array()
            .map(|a| {
                a.iter()
                    .filter_map(Value::as_str)
                    .collect::<Vec<_>>()
                    .join(", ")
            })
            .unwrap_or_default()
    };
    vec![
        format!("Scope: {}", intent["application"].as_str().unwrap_or("")),
        format!("Task: {}", intent["task"].as_str().unwrap_or("")),
        format!("Target: {}", intent["target"].as_str().unwrap_or("")),
        format!("Revision: {}", intent["revision"].as_str().unwrap_or("")),
        format!("Phases: {}", vals("phases")),
        format!("Outcomes: {}", vals("outcomes")),
        format!(
            "Presentation: {}",
            if admission {
                "admitted"
            } else {
                "not admitted"
            }
        ),
        "Read only · no effects".into(),
    ]
}

fn draw(frame: &mut ratatui::Frame<'_>, content: &[String], selected: usize) {
    let area = frame.area();
    let title = if area.width < 46 || area.height < 8 {
        "Decision · ↑/↓ · q"
    } else {
        "Project decision · ↑/↓ navigate · q/Esc exit · read only"
    };
    let rows: Vec<Line> = content
        .iter()
        .enumerate()
        .skip(if area.width < 100 || area.height < 12 {
            selected
        } else {
            0
        })
        .map(|(i, s)| {
            Line::from(vec![
                Span::styled(
                    if i == selected { "› " } else { "  " },
                    Style::default().add_modifier(Modifier::BOLD),
                ),
                Span::raw(s),
            ])
        })
        .collect();
    frame.render_widget(
        Paragraph::new(rows)
            .wrap(Wrap { trim: true })
            .block(Block::default().title(title).borders(Borders::ALL)),
        area,
    );
}

fn render(intent: &Value, admission: bool) -> Result<String, String> {
    for field in [
        "task", "target", "revision", "phases", "outcomes", "context", "cases",
    ] {
        if intent.get(field).is_none() {
            return Err(format!("missing {field}"));
        }
    }
    if !intent["phases"].is_array() || !intent["outcomes"].is_array() {
        return Err("phases/outcomes must be arrays".into());
    }
    let content = lines(intent, admission);
    let backend = TestBackend::new(180, 16);
    let mut terminal = Terminal::new(backend).map_err(|e| e.to_string())?;
    terminal
        .draw(|f| draw(f, &content, 0))
        .map_err(|e| e.to_string())?;
    Ok(terminal
        .backend()
        .buffer()
        .content()
        .iter()
        .map(|c| c.symbol())
        .collect::<Vec<_>>()
        .join("")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" "))
}

#[derive(Default)]
struct State {
    selected: usize,
    quit: bool,
}
fn handle_key(state: &mut State, code: crossterm::event::KeyCode, count: usize) {
    use crossterm::event::KeyCode::*;
    match code {
        Char('q') | Esc => state.quit = true,
        Up | Char('k') => state.selected = state.selected.saturating_sub(1),
        Down | Char('j') => state.selected = (state.selected + 1).min(count.saturating_sub(1)),
        Home => state.selected = 0,
        End => state.selected = count.saturating_sub(1),
        _ => {}
    }
}
fn interactive(content: &[String]) -> Result<(), Box<dyn std::error::Error>> {
    use crossterm::{
        event::{self, Event, KeyEventKind},
        execute,
        terminal::{disable_raw_mode, enable_raw_mode, EnterAlternateScreen, LeaveAlternateScreen},
    };
    use ratatui::backend::CrosstermBackend;
    enable_raw_mode()?;
    let mut out = io::stdout();
    if let Err(e) = execute!(out, EnterAlternateScreen) {
        let _ = disable_raw_mode();
        return Err(e.into());
    }
    let result = (|| -> Result<(), Box<dyn std::error::Error>> {
        let backend = CrosstermBackend::new(out);
        let mut terminal = Terminal::new(backend)?;
        let mut state = State::default();
        while !state.quit {
            terminal.draw(|f| draw(f, content, state.selected))?;
            if let Event::Key(k) = event::read()? {
                if k.kind == KeyEventKind::Press {
                    handle_key(&mut state, k.code, content.len());
                }
            }
        }
        Ok(())
    })();
    let restore = execute!(io::stdout(), LeaveAlternateScreen);
    let raw = disable_raw_mode();
    result?;
    restore?;
    raw?;
    Ok(())
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = env::args().skip(1);
    let first = args
        .next()
        .ok_or("usage: ozagia-intent-host [--interactive] FIXTURE.json")?;
    let interactive_mode = first == "--interactive";
    let path = if interactive_mode {
        args.next().ok_or("missing fixture path")?
    } else {
        first
    };
    let fixture: Value = serde_json::from_slice(&fs::read(path)?)?;
    let admission = admitted(&fixture);
    let content = lines(&fixture, admission);
    if interactive_mode {
        interactive(&content)?;
        return Ok(());
    }
    let text = render(&fixture, admission).map_err(io::Error::other)?;
    let result = json!({"schema":"ozagia.intent_view.v1", "host":"ratatui", "task":fixture["task"], "target":fixture["target"], "revision":fixture["revision"], "phases":fixture["phases"], "outcomes":fixture["outcomes"], "admitted_for_presentation":admission, "writable":false, "layout":"terminal-sections", "sections":["scope","target","decision","consequences","phase","outcome"], "rendered":text});
    writeln!(io::stdout(), "{}", result)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn navigation_clamps_and_quits() {
        let mut s = State::default();
        handle_key(&mut s, crossterm::event::KeyCode::Up, 3);
        assert_eq!(s.selected, 0);
        handle_key(&mut s, crossterm::event::KeyCode::Down, 3);
        assert_eq!(s.selected, 1);
        handle_key(&mut s, crossterm::event::KeyCode::End, 3);
        assert_eq!(s.selected, 2);
        handle_key(&mut s, crossterm::event::KeyCode::Char('q'), 3);
        assert!(s.quit);
    }
    #[test]
    fn test_backend_renders_compact_and_full() {
        let c = vec!["Target: abc".to_string()];
        for (w, h) in [(180, 16), (20, 5)] {
            let mut t = Terminal::new(TestBackend::new(w, h)).unwrap();
            t.draw(|f| draw(f, &c, 0)).unwrap();
            assert_eq!(t.backend().buffer().area().width, w);
        }
    }
}
