//! Read-only Ratatui view over the O2 interaction snapshot.
//!
//! This crate only draws a snapshot. It has no event handling, dispatch, IO,
//! or authority-bearing principal/session data.

use ozagia_interaction::{InteractionSnapshot, Outcome, ReviewStatus};
use ratatui::{
    layout::{Constraint, Direction, Layout},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Borders, List, ListItem, Paragraph, Wrap},
    Frame,
};

/// Draws modes, explanation, draft, and redacted request/review/outcome status.
pub fn render(frame: &mut Frame<'_>, snapshot: &InteractionSnapshot) {
    let rows = Layout::default()
        .direction(Direction::Vertical)
        .constraints([
            Constraint::Length(7),
            Constraint::Min(5),
            Constraint::Length(4),
        ])
        .split(frame.size());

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
    let status = status_lines(snapshot);
    let mut detail = vec![
        Line::from(explanation),
        Line::from(format!("Draft: {}", escape_controls(&snapshot.draft))),
        Line::from(""),
    ];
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

fn status_lines(snapshot: &InteractionSnapshot) -> Vec<Line<'static>> {
    let mut lines = vec![Line::from("Pending requests:")];
    if snapshot.pending.is_empty() {
        lines.push(Line::from("  none"));
    } else {
        lines.extend(
            snapshot.pending.iter().map(|request| {
                Line::from(format!("  pending ({})", request.resolution.mode.key()))
            }),
        );
    }
    lines.push(Line::from("Reviews:"));
    if snapshot.reviews.is_empty() {
        lines.push(Line::from("  none"));
    } else {
        lines.extend(snapshot.reviews.iter().map(|review| {
            Line::from(format!(
                "  {} ({})",
                review_status(&review.status),
                review.resolution.mode.key()
            ))
        }));
    }
    lines.push(Line::from("Outcomes:"));
    if snapshot.outcomes.is_empty() {
        lines.push(Line::from("  none"));
    } else {
        lines.extend(
            snapshot
                .outcomes
                .values()
                .map(|outcome| Line::from(format!("  {}", outcome_label(outcome)))),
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

fn review_status(status: &ReviewStatus) -> &'static str {
    match status {
        ReviewStatus::Ready => "ready",
        ReviewStatus::NeedsRevalidation => "needs revalidation",
        ReviewStatus::Checking { .. } => "checking",
        ReviewStatus::Stale { .. } => "stale",
    }
}

fn outcome_label(outcome: &Outcome) -> &'static str {
    match outcome {
        Outcome::ReviewRequired { .. } => "review required",
        Outcome::Completed { .. } => "completed",
        Outcome::Failed { .. } => "failed",
        Outcome::Cancelled => "cancelled",
        Outcome::Stale { .. } => "stale",
    }
}

fn escape_controls(value: &str) -> String {
    value.chars().flat_map(char::escape_debug).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use ozagia_interaction::{
        Mode, ModeChoice, ModeSummary, PendingRequestView, PendingReviewView, Resolution, Scope,
        ScopeKind,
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
}
