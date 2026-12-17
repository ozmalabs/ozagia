//! Read-only Ratatui view over the O2 interaction snapshot.
//!
//! The optional terminal loop only changes the local mode through Widget IR.
//! There is no project dispatch or authority-bearing principal/session data.

use crossterm::event::{Event as TerminalEvent, KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use ozagia_interaction::{AppState, Effect, InteractionSnapshot, Mode};
use ozagia_widget_ir::{ModeScopeSummary, OutcomeState, RendererEvent, ReviewState, WidgetIr};
use ratatui::{
    layout::{Constraint, Direction, Layout},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Borders, List, ListItem, Paragraph, Wrap},
    Frame,
};

/// Identifies the component that currently owns keyboard traversal.
/// Reverse Tab is a mode shortcut only at the dashboard root; nested controls
/// and the editor retain their native traversal behavior.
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

/// Map an unhandled terminal input event to a framework-neutral mode event.
/// Paste and key release events are intentionally never interpreted as keys.
pub fn bind_mode_key(
    event: &TerminalEvent,
    focus: FocusOwner,
    current: Mode,
) -> Option<RendererEvent> {
    if focus != FocusOwner::Dashboard {
        return None;
    }
    let TerminalEvent::Key(key) = event else {
        return None;
    };
    if key.kind != KeyEventKind::Press || !is_reverse_tab(key) {
        return None;
    }
    Some(RendererEvent::ChooseMode(current.next()))
}

/// Apply a dashboard mode key through the same Widget IR reducer used by
/// other renderers. The returned effects are those of the shared reducer;
/// this binding itself never dispatches or performs IO.
pub fn reduce_mode_key(
    state: &mut AppState,
    snapshot: &InteractionSnapshot,
    event: &TerminalEvent,
    focus: FocusOwner,
) -> Vec<Effect> {
    if state.mode != snapshot.selected_mode {
        return Vec::new();
    }
    let Some(renderer_event) = bind_mode_key(event, focus, snapshot.selected_mode) else {
        return Vec::new();
    };
    ozagia_widget_ir::reduce_renderer_event(state, renderer_event, snapshot)
}

/// Handle a root event without dispatching any application effects.
pub fn handle_root_event(state: &mut AppState, event: &TerminalEvent) -> bool {
    if let TerminalEvent::Key(key) = event {
        if key.kind == KeyEventKind::Press
            && matches!(
                (key.code, key.modifiers),
                (KeyCode::Char('q'), KeyModifiers::NONE)
                    | (KeyCode::Char('c'), KeyModifiers::CONTROL)
            )
        {
            return false;
        }
    }
    let snapshot = state.snapshot(None);
    let _ = reduce_mode_key(state, &snapshot, event, FocusOwner::Dashboard);
    true
}

fn is_reverse_tab(key: &KeyEvent) -> bool {
    match key.code {
        KeyCode::BackTab => key.modifiers.is_empty() || key.modifiers == KeyModifiers::SHIFT,
        KeyCode::Tab => key.modifiers == KeyModifiers::SHIFT,
        _ => false,
    }
}

/// Draws modes, explanation, draft, and redacted request/review/outcome status.
pub fn render(frame: &mut Frame<'_>, snapshot: &InteractionSnapshot) {
    let area = frame.size();
    if area.width < 34 || area.height < 13 {
        frame.render_widget(Paragraph::new("Resize terminal · q exits"), area);
        return;
    }
    let widgets = ozagia_widget_ir::project(snapshot);
    let rows = Layout::default()
        .direction(Direction::Vertical)
        .constraints([
            Constraint::Length(6),
            Constraint::Min(5),
            Constraint::Length(3),
        ])
        .split(frame.size());

    let mode_items: Vec<ListItem<'_>> = widgets
        .modes
        .iter()
        .map(|choice| {
            let mode = choice.mode;
            let selected = choice.selected;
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

    let explanation = explanation_lines(widgets.mode_summary.as_ref(), snapshot.selected_mode);
    let status = status_lines(&widgets);
    let mut detail = explanation;
    detail.push(Line::from(format!(
        "Draft: {}",
        escape_controls(&widgets.draft)
    )));
    detail.push(Line::from(""));
    detail.extend(status);
    frame.render_widget(
        Paragraph::new(detail)
            .block(Block::default().title("Interaction").borders(Borders::ALL))
            .wrap(Wrap { trim: false }),
        rows[1],
    );

    frame.render_widget(
        Paragraph::new("Snapshot view · read only")
            .style(Style::default().add_modifier(Modifier::DIM))
            .block(Block::default().borders(Borders::ALL)),
        rows[2],
    );
}

fn explanation_lines(summary: Option<&ModeScopeSummary>, selected: Mode) -> Vec<Line<'static>> {
    summary
        .map(|summary| {
            vec![
                Line::from(format!(
                    "Mode: {}",
                    if summary.ambiguity.is_some() {
                        "Needs clarification"
                    } else {
                        "Ready"
                    }
                )),
                Line::from(format!(
                    "Explanation: selected {}; effective {}; scope {}",
                    summary.selected.key(),
                    summary.effective.key(),
                    scope_label(summary.scope)
                )),
                Line::from(format!(
                    "Target: {}",
                    escaped_option(summary.target.as_deref())
                )),
                Line::from(format!(
                    "Action: {}",
                    escaped_option(summary.action.as_deref())
                )),
                Line::from(format!(
                    "Rationale: {}",
                    escape_controls(&summary.rationale)
                )),
                Line::from(format!(
                    "Ambiguity: {}",
                    escaped_option(summary.ambiguity.as_deref())
                )),
                Line::from(format!(
                    "Confirmation: {}",
                    if summary.confirmation_required {
                        "required"
                    } else {
                        "not required"
                    }
                )),
            ]
        })
        .unwrap_or_else(|| {
            vec![
                Line::from(format!("Mode: {}", selected.label())),
                Line::from("Explanation: unavailable"),
            ]
        })
}

fn escaped_option(value: Option<&str>) -> String {
    value.map(escape_controls).unwrap_or_else(|| "none".into())
}

fn status_lines(widgets: &WidgetIr) -> Vec<Line<'static>> {
    let mut lines = vec![Line::from("Pending requests:")];
    if widgets.pending.is_empty() {
        lines.push(Line::from("  none"));
    } else {
        lines.extend(
            widgets
                .pending
                .iter()
                .map(|request| Line::from(format!("  pending ({})", request.mode.key()))),
        );
    }
    lines.push(Line::from("Reviews:"));
    if widgets.reviews.is_empty() {
        lines.push(Line::from("  none"));
    } else {
        lines.extend(widgets.reviews.iter().map(|review| {
            Line::from(format!(
                "  {} ({})",
                review_status(review.status),
                review.mode.key()
            ))
        }));
    }
    lines.push(Line::from("Outcomes:"));
    if widgets.outcomes.is_empty() {
        lines.push(Line::from("  none"));
    } else {
        lines.extend(
            widgets
                .outcomes
                .iter()
                .map(|outcome| Line::from(format!("  {}", outcome_label(*outcome)))),
        );
    }
    lines
}

fn scope_label(scope: ozagia_interaction::ScopeKind) -> &'static str {
    match scope {
        ozagia_interaction::ScopeKind::Host => "host",
        ozagia_interaction::ScopeKind::Project => "project",
        ozagia_interaction::ScopeKind::Task => "task",
        ozagia_interaction::ScopeKind::Unresolved => "unresolved",
    }
}

fn review_status(status: ReviewState) -> &'static str {
    match status {
        ReviewState::Ready => "ready",
        ReviewState::NeedsRevalidation => "needs revalidation",
        ReviewState::Checking => "checking",
        ReviewState::Stale => "stale",
    }
}

fn outcome_label(outcome: OutcomeState) -> &'static str {
    match outcome {
        OutcomeState::ReviewRequired => "review required",
        OutcomeState::Completed => "completed",
        OutcomeState::Failed => "failed",
        OutcomeState::Cancelled => "cancelled",
        OutcomeState::Stale => "stale",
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
        Event as InteractionEvent, Mode, ModeChoice, ModeSummary, Outcome, PendingRequestView,
        PendingReviewView, Resolution, ReviewStatus, Scope, ScopeKind,
    };
    use ratatui::{backend::TestBackend, Terminal};
    use std::collections::BTreeMap;

    fn snapshot() -> InteractionSnapshot {
        let resolution = Resolution {
            mode: Mode::Project,
            scope: Scope {
                kind: ScopeKind::Project,
                target: Some("project-root\nsecond-line".into()),
            },
            action: Some("read\u{1b}[2J".into()),
            rationale: "inspect\r\ncarefully".into(),
            ambiguity: Some("choose\u{7f}scope".into()),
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

    fn key(code: KeyCode, modifiers: KeyModifiers, kind: KeyEventKind) -> TerminalEvent {
        TerminalEvent::Key(KeyEvent {
            code,
            modifiers,
            kind,
            state: KeyEventState::NONE,
        })
    }

    #[test]
    fn backtab_keycode_and_shift_tab_bind_only_at_dashboard_focus() {
        for event in [
            key(KeyCode::BackTab, KeyModifiers::NONE, KeyEventKind::Press),
            key(KeyCode::Tab, KeyModifiers::SHIFT, KeyEventKind::Press),
        ] {
            assert_eq!(
                bind_mode_key(&event, FocusOwner::Dashboard, Mode::Auto),
                Some(RendererEvent::ChooseMode(Mode::Setup))
            );
        }
    }

    #[test]
    fn nested_focus_owners_keep_reverse_tab_traversal() {
        let event = key(KeyCode::BackTab, KeyModifiers::NONE, KeyEventKind::Press);
        for focus in [
            FocusOwner::Editor,
            FocusOwner::Picker,
            FocusOwner::Form,
            FocusOwner::Modal,
            FocusOwner::Approval,
            FocusOwner::Question,
        ] {
            assert_eq!(
                bind_mode_key(&event, focus, Mode::Project),
                None,
                "{focus:?}"
            );
        }
    }

    #[test]
    fn paste_release_and_unrelated_keys_are_ignored() {
        assert_eq!(
            bind_mode_key(
                &TerminalEvent::Paste("\u{1b}[Z".into()),
                FocusOwner::Dashboard,
                Mode::Auto,
            ),
            None
        );
        assert_eq!(
            bind_mode_key(
                &key(KeyCode::BackTab, KeyModifiers::NONE, KeyEventKind::Release),
                FocusOwner::Dashboard,
                Mode::Auto,
            ),
            None
        );
        assert_eq!(
            bind_mode_key(
                &key(KeyCode::Tab, KeyModifiers::NONE, KeyEventKind::Press),
                FocusOwner::Dashboard,
                Mode::Auto,
            ),
            None
        );
        assert_eq!(
            bind_mode_key(
                &key(KeyCode::Char('x'), KeyModifiers::SHIFT, KeyEventKind::Press),
                FocusOwner::Dashboard,
                Mode::Auto,
            ),
            None
        );
        assert_eq!(
            bind_mode_key(
                &key(
                    KeyCode::Tab,
                    KeyModifiers::SHIFT | KeyModifiers::CONTROL,
                    KeyEventKind::Press,
                ),
                FocusOwner::Dashboard,
                Mode::Auto,
            ),
            None
        );
    }

    #[test]
    fn mode_cycle_reduces_locally_without_effects_or_changing_other_state() {
        let mut state = AppState::default();
        assert!(state.set_principal_trusted(Some("test-principal".into())));
        state.draft = "preserve this draft".into();
        state.reduce(InteractionEvent::Select {
            mode: Mode::Project,
            selection: Some("project-7".into()),
        });
        let before_draft = state.draft.clone();
        let before_selections = state.selections.clone();
        let mut visited = Vec::new();

        for expected in [Mode::Setup, Mode::Project, Mode::Agentic, Mode::Auto] {
            let current = state.snapshot(None);
            let effects = reduce_mode_key(
                &mut state,
                &current,
                &key(KeyCode::BackTab, KeyModifiers::NONE, KeyEventKind::Press),
                FocusOwner::Dashboard,
            );
            assert!(effects.is_empty());
            assert_eq!(state.mode, expected);
            visited.push(state.mode);
            assert_eq!(state.draft, before_draft);
            assert_eq!(state.selections, before_selections);
        }
        assert_eq!(
            visited,
            [Mode::Setup, Mode::Project, Mode::Agentic, Mode::Auto]
        );
    }

    #[test]
    fn stale_snapshot_cannot_change_the_current_mode() {
        let mut state = AppState::default();
        state.reduce(InteractionEvent::SetMode(Mode::Project));
        let stale_snapshot = InteractionSnapshot {
            selected_mode: Mode::Auto,
            ..snapshot()
        };
        let effects = reduce_mode_key(
            &mut state,
            &stale_snapshot,
            &key(KeyCode::BackTab, KeyModifiers::NONE, KeyEventKind::Press),
            FocusOwner::Dashboard,
        );
        assert!(effects.is_empty());
        assert_eq!(state.mode, Mode::Project);
    }

    fn text(snapshot: &InteractionSnapshot) -> String {
        text_at(snapshot, 100, 30)
    }

    #[test]
    fn root_keys_are_local_and_tiny_views_remain_exitable() {
        let mut state = AppState::default();
        let next = state.mode.next();
        assert!(handle_root_event(
            &mut state,
            &TerminalEvent::Paste("q".into())
        ));
        assert!(handle_root_event(
            &mut state,
            &TerminalEvent::Key(KeyEvent::new(KeyCode::BackTab, KeyModifiers::SHIFT))
        ));
        assert_eq!(state.mode, next);
        assert!(text_at(&state.snapshot(None), 28, 8).contains("Resize terminal"));
        assert!(!handle_root_event(
            &mut state,
            &TerminalEvent::Key(KeyEvent::new(KeyCode::Char('q'), KeyModifiers::NONE))
        ));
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

    #[test]
    fn derives_mode_labels_and_renders_status_semantics() {
        let mut value = snapshot();
        value.mode_choices[1].label = "FORGED_LABEL";
        value.mode_choices[1].key = "forged";
        let rendered = text(&value);
        assert!(rendered.contains("project (Project management) [selected]"));
        assert!(!rendered.contains("FORGED_LABEL"));
        assert!(rendered.contains("needs revalidation (project)"));
        assert!(rendered.contains("failed"));
    }

    #[test]
    fn redacts_request_review_and_outcome_details() {
        let rendered = text(&snapshot());
        for secret in [
            "TOP_SECRET_PRINCIPAL_ID",
            "TOP_SECRET_SESSION_ID",
            "TOP_SECRET_ACTION_ID",
            "TOP_SECRET_REASON_ID",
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
    fn renders_complete_routing_explanation_with_escaped_text_and_redaction() {
        let rendered = text_at(&snapshot(), 100, 40);
        assert!(rendered.contains("Target: project-root\\nsecond-line"));
        assert!(rendered.contains("Action: read\\u{1b}[2J"));
        assert!(rendered.contains("Rationale: inspect\\r\\ncarefully"));
        assert!(rendered.contains("Ambiguity: choose\\u{7f}scope"));
        assert!(!rendered.chars().any(char::is_control));
        for internal in [
            "SECRET_REQUEST",
            "SECRET_REVIEW",
            "SECRET_REV",
            "SECRET_OUTCOME",
            "SECRET_MESSAGE",
        ] {
            assert!(!rendered.contains(internal), "rendered {internal}");
        }
    }

    #[test]
    fn renders_at_supported_terminal_widths() {
        let value = snapshot();
        for (width, height) in [(34, 20), (52, 24), (80, 30)] {
            let rendered = text_at(&value, width, height);
            assert!(rendered.contains("Modes"));
            assert!(rendered.contains("Interaction"));
            for explanation in [
                "setup",
                "project",
                "agentic",
                "auto",
                "Target:",
                "project-root",
                "Action:",
                "read",
                "Rationale:",
                "inspect",
                "Ambiguity:",
                "choose",
                "Confirmation:",
            ] {
                assert!(
                    rendered.contains(explanation),
                    "width {width}: {explanation}"
                );
            }
            assert!(!rendered.chars().any(char::is_control));
        }
    }
}
