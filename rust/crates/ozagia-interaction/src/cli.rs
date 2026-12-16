//! Deterministic, read-only plain-text presentation of interaction snapshots.
//!
//! This presenter intentionally omits identity, targets, action names, and
//! free-form rationale/messages. Only status and mode metadata are rendered.

use std::fmt::Write;

use crate::{InteractionSnapshot, Outcome, ReviewStatus};

/// Present a snapshot as deterministic plain text without exposing identities
/// or action/effect details.
pub fn present(snapshot: &InteractionSnapshot) -> String {
    let mut out = String::new();
    writeln!(out, "Modes:").unwrap();
    for choice in &snapshot.mode_choices {
        writeln!(
            out,
            "  {} ({}){}",
            choice.mode.key(),
            choice.mode.label(),
            if choice.mode == snapshot.selected_mode {
                " [selected]"
            } else {
                ""
            }
        )
        .unwrap();
    }

    if let Some(summary) = &snapshot.mode_summary {
        writeln!(out, "Mode: {}", summary.headline()).unwrap();
        writeln!(
            out,
            "Explanation: selected {}; effective {}; scope {}; confirmation {}",
            summary.selected.key(),
            summary.effective.key(),
            scope_label(summary.scope.kind),
            if summary.requires_mode_confirmation() {
                "required"
            } else {
                "not required"
            }
        )
        .unwrap();
    } else {
        writeln!(out, "Mode: {}", snapshot.selected_mode.label()).unwrap();
        writeln!(out, "Explanation: unavailable").unwrap();
    }

    writeln!(out, "Draft: {}", escape_controls(&snapshot.draft)).unwrap();
    writeln!(out, "Pending requests:").unwrap();
    if snapshot.pending.is_empty() {
        writeln!(out, "  none").unwrap();
    } else {
        for request in &snapshot.pending {
            writeln!(out, "  pending ({})", request.resolution.mode.key()).unwrap();
        }
    }

    writeln!(out, "Reviews:").unwrap();
    if snapshot.reviews.is_empty() {
        writeln!(out, "  none").unwrap();
    } else {
        for review in &snapshot.reviews {
            writeln!(
                out,
                "  {} ({})",
                review_status(&review.status),
                review.resolution.mode.key()
            )
            .unwrap();
        }
    }

    writeln!(out, "Outcomes:").unwrap();
    if snapshot.outcomes.is_empty() {
        writeln!(out, "  none").unwrap();
    } else {
        for outcome in snapshot.outcomes.values() {
            writeln!(out, "  {}", outcome_label(outcome)).unwrap();
        }
    }
    out
}

fn scope_label(scope: crate::ScopeKind) -> &'static str {
    match scope {
        crate::ScopeKind::Host => "host",
        crate::ScopeKind::Project => "project",
        crate::ScopeKind::Task => "task",
        crate::ScopeKind::Unresolved => "unresolved",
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
    let mut escaped = String::with_capacity(value.len());
    for character in value.chars() {
        for printable in character.escape_debug() {
            escaped.push(printable);
        }
    }
    escaped
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Mode, ModeChoice, PendingRequestView, Resolution, Scope, ScopeKind};
    use std::collections::BTreeMap;

    fn snapshot() -> InteractionSnapshot {
        let resolution = Resolution {
            mode: Mode::Project,
            scope: Scope {
                kind: ScopeKind::Task,
                target: Some("secret-target".into()),
            },
            action: Some("secret-action".into()),
            rationale: "secret-rationale".into(),
            ambiguity: Some("secret-ambiguity".into()),
        };
        InteractionSnapshot {
            mode_choices: Mode::ALL.map(ModeChoice::new),
            selected_mode: Mode::Auto,
            mode_summary: Some(crate::ModeSummary::from_resolution(Mode::Auto, &resolution)),
            draft: "draft text".into(),
            selections: BTreeMap::new(),
            pending: vec![PendingRequestView {
                id: "secret-request".into(),
                resolution: resolution.clone(),
            }],
            reviews: vec![crate::PendingReviewView {
                review_id: "secret-review".into(),
                request_id: "secret-request".into(),
                resolution,
                revision: "secret-revision".into(),
                status: ReviewStatus::Ready,
            }],
            outcomes: BTreeMap::from([(
                "secret-id".into(),
                Outcome::Failed {
                    message: "secret-message".into(),
                },
            )]),
        }
    }

    #[test]
    fn output_is_deterministic_and_redacts_identity_and_action_details() {
        let view = snapshot();
        let rendered = present(&view);
        assert_eq!(rendered, present(&view));
        for secret in [
            "secret-target",
            "secret-action",
            "secret-rationale",
            "secret-ambiguity",
            "secret-request",
            "secret-review",
            "secret-revision",
            "secret-id",
            "secret-message",
        ] {
            assert!(!rendered.contains(secret), "leaked {secret}");
        }
        assert!(rendered.contains("Draft: draft text"));
        assert!(rendered.contains("ready (project)"));
        assert!(rendered.contains("failed"));
    }

    #[test]
    fn empty_snapshot_lists_sections_and_mode_choices() {
        let mut view = snapshot();
        view.pending.clear();
        view.reviews.clear();
        view.outcomes.clear();
        view.mode_summary = None;
        let rendered = present(&view);
        assert!(rendered.contains("setup (Ozagia management)"));
        assert!(rendered.contains("Mode: Auto"));
        assert!(rendered.contains("Pending requests:\n  none"));
        assert!(rendered.contains("Reviews:\n  none"));
        assert!(rendered.contains("Outcomes:\n  none"));
    }

    #[test]
    fn draft_controls_cannot_inject_terminal_sequences_or_lines() {
        let mut view = snapshot();
        view.draft = "one\n\u{1b}[31mred\u{1b}[0m".into();
        let rendered = present(&view);
        assert!(rendered.contains(r"Draft: one\n\u{1b}[31mred\u{1b}[0m"));
        assert!(!rendered.contains('\u{1b}'));
    }

    #[test]
    fn forged_choice_text_is_ignored_in_favor_of_closed_mode_labels() {
        let mut view = snapshot();
        view.mode_choices[0].key = "\u{1b}[2J";
        view.mode_choices[0].label = "forged\nlabel";
        let rendered = present(&view);
        assert!(rendered.contains("setup (Ozagia management)"));
        assert!(!rendered.contains("forged"));
        assert!(!rendered.contains('\u{1b}'));
    }
}
