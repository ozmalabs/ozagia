//! Read-only Ratatui view over the O2 interaction snapshot.
//!
//! The renderer and root terminal binding consume shared interaction state.
//! The optional TUI loop changes local mode only; it has no project IO,
//! persistence, dispatch, or authority-bearing principal/session data.

use crossterm::event::{Event as TerminalEvent, KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use ozagia_interaction::{AppState, Event, InteractionSnapshot, Mode, Outcome, ReviewStatus};
use ratatui::{
    layout::{Constraint, Direction, Layout},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Borders, List, ListItem, Paragraph, Wrap},
    Frame,
};

/// Focus owner for root-level terminal key handling. Nested controls retain
/// their own traversal and editing behavior.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum FocusOwner {
    Dashboard,
    Editor,
    Picker,
    Form,
    Modal,
    Approval,
    Question,
}

/// Map reverse Tab to the shared mode event only when the dashboard owns focus.
pub fn bind_mode_key(event: &TerminalEvent, focus: FocusOwner, current: Mode) -> Option<Mode> {
    if focus != FocusOwner::Dashboard {
        return None;
    }
    let TerminalEvent::Key(key) = event else {
        return None;
    };
    if key.kind != KeyEventKind::Press || !is_reverse_tab(key) {
        return None;
    }
    Some(current.next())
}

/// Apply one terminal event to local mode state. Returns false only for an
/// explicit root quit key; all other unhandled events are effect-free.
pub fn handle_root_event(state: &mut AppState, event: &TerminalEvent) -> bool {
    if is_quit(event) {
        return false;
    }
    let snapshot = state.snapshot(None);
    if let Some(mode) = bind_mode_key(event, FocusOwner::Dashboard, snapshot.selected_mode) {
        let _effects = state.reduce(Event::SetMode(mode));
    }
    true
}

fn is_reverse_tab(key: &KeyEvent) -> bool {
    match key.code {
        KeyCode::BackTab => key.modifiers.is_empty() || key.modifiers == KeyModifiers::SHIFT,
        KeyCode::Tab => key.modifiers == KeyModifiers::SHIFT,
        _ => false,
    }
}

fn is_quit(event: &TerminalEvent) -> bool {
    matches!(
        event,
        TerminalEvent::Key(KeyEvent {
            code: KeyCode::Char('q'),
            modifiers: KeyModifiers::NONE,
            kind: KeyEventKind::Press,
            ..
        }) | TerminalEvent::Key(KeyEvent {
            code: KeyCode::Char('c'),
            modifiers: KeyModifiers::CONTROL,
            kind: KeyEventKind::Press,
            ..
        })
    )
}

/// Draws modes, explanation, draft, and redacted request/review/outcome status.
pub fn render(frame: &mut Frame<'_>, snapshot: &InteractionSnapshot) {
    let area = frame.size();
    if area.width < 34 || area.height < 13 {
        frame.render_widget(
            Paragraph::new("Resize terminal · q exits").wrap(Wrap { trim: false }),
            area,
        );
        return;
    }
    let footer_lines = status_lines(snapshot);
    let footer_height = footer_height(&footer_lines, area.width);
    let compact = area.height < 7 + 5 + footer_height;
    let (mode_height, detail_minimum) = if compact { (3, 3) } else { (7, 5) };
    let rows = Layout::default()
        .direction(Direction::Vertical)
        .constraints([
            Constraint::Length(mode_height),
            Constraint::Min(detail_minimum),
            Constraint::Length(footer_height),
        ])
        .split(area);

    if compact {
        frame.render_widget(
            Paragraph::new(format!(
                "{} · Shift+Tab cycles",
                snapshot.selected_mode.key()
            ))
            .block(Block::default().title("Mode").borders(Borders::ALL)),
            rows[0],
        );
    } else {
        let mode_items: Vec<ListItem<'_>> = snapshot
            .mode_choices
            .iter()
            .map(|choice| {
                let mode = choice.mode;
                let selected = mode == snapshot.selected_mode;
                let mut spans = vec![Span::raw(format!("{} ({})", mode.key(), mode.label()))];
                if selected {
                    spans.push(Span::styled(
                        " [selected]",
                        Style::default().fg(Color::Green),
                    ));
                }
                ListItem::new(Line::from(spans))
            })
            .collect();
        frame.render_widget(
            List::new(mode_items).block(Block::default().title("Modes").borders(Borders::ALL)),
            rows[0],
        );
    }

    let explanation = snapshot
        .mode_summary
        .as_ref()
        .map(|summary| {
            format!(
                "Mode: {}\nExplanation: selected {}; effective {}; scope {}; confirmation {}",
                summary.headline(),
                summary.selected.key(),
                summary.effective.key(),
                scope_label(summary.scope.kind),
                if summary.requires_mode_confirmation() {
                    "required"
                } else {
                    "not required"
                }
            )
        })
        .unwrap_or_else(|| {
            format!(
                "Mode: {}\nExplanation: unavailable",
                snapshot.selected_mode.label()
            )
        });
    let detail = if compact {
        vec![
            Line::from(
                snapshot
                    .mode_summary
                    .as_ref()
                    .map(|summary| summary.headline())
                    .unwrap_or_else(|| "Explanation unavailable".to_owned()),
            ),
            Line::from(format!("Draft: {}", escape_controls(&snapshot.draft))),
            Line::from("Shift+Tab changes mode · q exits"),
        ]
    } else {
        vec![
            Line::from(explanation),
            Line::from(format!("Draft: {}", escape_controls(&snapshot.draft))),
            Line::from(""),
        ]
    };
    let mut detail = Paragraph::new(detail).wrap(Wrap { trim: false });
    if !compact {
        detail = detail.block(Block::default().title("Interaction").borders(Borders::ALL));
    }
    frame.render_widget(detail, rows[1]);

    frame.render_widget(
        Paragraph::new(footer_lines)
            .wrap(Wrap { trim: false })
            .style(Style::default().add_modifier(Modifier::DIM))
            .block(
                Block::default()
                    .title("Status counts · read only")
                    .borders(Borders::ALL),
            ),
        rows[2],
    );
}

fn status_lines(snapshot: &InteractionSnapshot) -> Vec<Line<'static>> {
    let (ready, revalidation, checking, stale_reviews) =
        snapshot
            .reviews
            .iter()
            .fold((0, 0, 0, 0), |mut counts, review| {
                match review.status {
                    ReviewStatus::Ready => counts.0 += 1,
                    ReviewStatus::NeedsRevalidation => counts.1 += 1,
                    ReviewStatus::Checking { .. } => counts.2 += 1,
                    ReviewStatus::Stale { .. } => counts.3 += 1,
                }
                counts
            });
    let (review_required, completed, failed, cancelled, stale_outcomes) = snapshot
        .outcomes
        .values()
        .fold((0, 0, 0, 0, 0), |mut counts, outcome| {
            match outcome {
                Outcome::ReviewRequired { .. } => counts.0 += 1,
                Outcome::Completed { .. } => counts.1 += 1,
                Outcome::Failed { .. } => counts.2 += 1,
                Outcome::Cancelled => counts.3 += 1,
                Outcome::Stale { .. } => counts.4 += 1,
            }
            counts
        });
    vec![
        Line::from(format!("Pending requests: {}", snapshot.pending.len())),
        Line::from(format!(
            "Reviews ready:{ready} reval:{revalidation} check:{checking} stale:{stale_reviews}"
        )),
        Line::from(format!(
            "Outcomes review:{review_required} done:{completed} fail:{failed} cancel:{cancelled} stale:{stale_outcomes}"
        )),
    ]
}

fn footer_height(lines: &[Line<'static>], width: u16) -> u16 {
    let text_width = width.saturating_sub(4).max(1) as usize;
    let wrapped_lines = lines
        .iter()
        .map(|line| {
            let text_len: usize = line.spans.iter().map(|span| span.content.len()).sum();
            (text_len + text_width - 1) / text_width
        })
        .sum::<usize>();
    (wrapped_lines + 2).min(u16::MAX as usize) as u16
}

fn scope_label(scope: ozagia_interaction::ScopeKind) -> &'static str {
    match scope {
        ozagia_interaction::ScopeKind::Host => "host",
        ozagia_interaction::ScopeKind::Project => "project",
        ozagia_interaction::ScopeKind::Task => "task",
        ozagia_interaction::ScopeKind::Unresolved => "unresolved",
    }
}

fn escape_controls(value: &str) -> String {
    value.chars().flat_map(char::escape_debug).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crossterm::event::{KeyEventState, KeyModifiers};
    use ozagia_interaction::{
        Event as InteractionEvent, Mode, ModeChoice, ModeSummary, PendingRequestView,
        PendingReviewView, Resolution, Scope, ScopeKind,
    };
    use ratatui::{backend::TestBackend, Terminal};
    use std::collections::BTreeMap;

    fn snapshot() -> InteractionSnapshot {
        let resolution = Resolution {
            mode: Mode::Project,
            scope: Scope {
                kind: ScopeKind::Project,
                target: Some("TOP_SECRET_TARGET".into()),
            },
            action: Some("TOP_SECRET_ACTION".into()),
            rationale: "TOP_SECRET_REASON".into(),
            ambiguity: Some("TOP_SECRET_AMBIGUITY".into()),
        };
        InteractionSnapshot {
            mode_choices: [Mode::Setup, Mode::Project, Mode::Agentic, Mode::Auto]
                .map(ModeChoice::new),
            selected_mode: Mode::Project,
            mode_summary: Some(ModeSummary::from_resolution(Mode::Project, &resolution)),
            draft: "hello\u{1b}[2J\r\nworld\u{7f}".into(),
            selections: BTreeMap::new(),
            pending: vec![PendingRequestView {
                id: "SECRET_REQUEST".into(),
                resolution: resolution.clone(),
            }],
            reviews: vec![PendingReviewView {
                review_id: "SECRET_REVIEW".into(),
                request_id: "SECRET_REQUEST".into(),
                resolution,
                revision: "SECRET_REV".into(),
                status: ReviewStatus::NeedsRevalidation,
            }],
            outcomes: [(
                "SECRET_OUTCOME".into(),
                Outcome::Failed {
                    message: "SECRET_MESSAGE".into(),
                },
            )]
            .into_iter()
            .collect(),
        }
    }

    fn text(snapshot: &InteractionSnapshot) -> String {
        text_at(snapshot, 100, 30)
    }

    fn text_at(snapshot: &InteractionSnapshot, width: u16, height: u16) -> String {
        let backend = TestBackend::new(width, height);
        let mut terminal = Terminal::new(backend).unwrap();
        terminal.draw(|frame| render(frame, snapshot)).unwrap();
        terminal
            .backend()
            .buffer()
            .content()
            .iter()
            .map(|cell| cell.symbol.as_str())
            .collect::<Vec<_>>()
            .join("")
    }

    fn key(code: KeyCode, modifiers: KeyModifiers, kind: KeyEventKind) -> TerminalEvent {
        TerminalEvent::Key(KeyEvent {
            code,
            modifiers,
            kind,
            state: KeyEventState::NONE,
        })
    }

    #[test]
    fn derives_mode_labels_and_renders_status_semantics() {
        let mut value = snapshot();
        value.mode_choices[1].label = "FORGED_LABEL";
        value.mode_choices[1].key = "forged";
        let rendered = text(&value);
        assert!(rendered.contains("project (Project management) [selected]"));
        assert!(!rendered.contains("FORGED_LABEL"));
        assert!(rendered.contains("reval:1"));
        assert!(rendered.contains("fail:1"));
    }

    #[test]
    fn redacts_request_review_and_outcome_details() {
        let rendered = text(&snapshot());
        for secret in [
            "TOP_SECRET",
            "TOP_SECRET_AMBIGUITY",
            "SECRET_REQUEST",
            "SECRET_REVIEW",
            "SECRET_REV",
            "SECRET_MESSAGE",
            "SECRET_OUTCOME",
        ] {
            assert!(!rendered.contains(secret), "rendered {secret}");
        }
    }

    #[test]
    fn draft_control_characters_are_printable_escapes() {
        let rendered = text(&snapshot());
        assert!(rendered.contains("\\u{1b}[2J\\r\\nworld\\u{7f}"));
        assert!(!rendered.chars().any(char::is_control));
    }

    #[test]
    fn renders_at_supported_terminal_widths() {
        let value = snapshot();
        for (width, height) in [(34, 20), (52, 24), (80, 30)] {
            let rendered = text_at(&value, width, height);
            assert!(rendered.contains("Modes"));
            assert!(rendered.contains("Interaction"));
            assert!(!rendered.chars().any(char::is_control));
        }
    }

    #[test]
    fn narrow_footer_keeps_aggregate_status_visible() {
        let rendered = text_at(&snapshot(), 34, 20);
        assert!(rendered.contains("Pending requests: 1"));
        assert!(rendered.contains("reval:1"));
        assert!(rendered.contains("fail:1"), "{rendered:?}");
        assert!(!rendered.contains("SECRET_"));
    }

    #[test]
    fn minimum_viewport_compacts_panels_and_keeps_all_status_counts() {
        for (width, height) in [(34, 13), (52, 16)] {
            let rendered = text_at(&snapshot(), width, height);
            assert!(
                rendered.contains("Shift+Tab cycles"),
                "{width}x{height}: {rendered:?}"
            );
            assert!(rendered.contains("Pending requests: 1"));
            assert!(rendered.contains("reval:1"));
            assert!(rendered.contains("fail:1"));
            assert!(!rendered.contains("SECRET_"));
        }
    }

    #[test]
    fn below_minimum_viewport_shows_resize_and_quit_guidance() {
        for (width, height) in [(33, 13), (34, 12)] {
            let rendered = text_at(&snapshot(), width, height);
            assert!(rendered.contains("Resize terminal"));
            assert!(rendered.contains("q exits"));
        }
    }

    #[test]
    fn reverse_tab_changes_mode_locally_and_preserves_other_state() {
        let mut state = AppState::default();
        assert!(state.set_principal_trusted(Some("tui-test-principal".into())));
        state.draft = "keep this draft".into();
        state.reduce(InteractionEvent::Select {
            mode: Mode::Project,
            selection: Some("project-a".into()),
        });
        let before_draft = state.draft.clone();
        let before_selection = state.selections.clone();
        for expected in [Mode::Setup, Mode::Project, Mode::Agentic, Mode::Auto] {
            assert!(handle_root_event(
                &mut state,
                &key(KeyCode::BackTab, KeyModifiers::NONE, KeyEventKind::Press)
            ));
            assert_eq!(state.mode, expected);
            assert_eq!(state.draft, before_draft);
            assert_eq!(state.selections, before_selection);
            assert!(state.pending.is_empty());
        }
    }

    #[test]
    fn quit_keys_are_press_only_and_paste_is_never_a_command() {
        assert!(!handle_root_event(
            &mut AppState::default(),
            &key(KeyCode::Char('q'), KeyModifiers::NONE, KeyEventKind::Press)
        ));
        assert!(!handle_root_event(
            &mut AppState::default(),
            &key(
                KeyCode::Char('c'),
                KeyModifiers::CONTROL,
                KeyEventKind::Press
            )
        ));
        assert!(handle_root_event(
            &mut AppState::default(),
            &key(
                KeyCode::Char('q'),
                KeyModifiers::NONE,
                KeyEventKind::Release
            )
        ));
        let mut state = AppState::default();
        assert!(handle_root_event(
            &mut state,
            &TerminalEvent::Paste("q\u{1b}[Z".into())
        ));
        assert_eq!(state.mode, Mode::Auto);
    }

    #[test]
    fn reverse_tab_is_not_a_mode_shortcut_inside_nested_focus() {
        let event = key(KeyCode::BackTab, KeyModifiers::NONE, KeyEventKind::Press);
        for focus in [
            FocusOwner::Editor,
            FocusOwner::Picker,
            FocusOwner::Form,
            FocusOwner::Modal,
            FocusOwner::Approval,
            FocusOwner::Question,
        ] {
            assert_eq!(bind_mode_key(&event, focus, Mode::Auto), None);
        }
    }
}
