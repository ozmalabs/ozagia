//! Bounded, static HTML presentation of an interaction snapshot.
//!
//! This crate renders data only. It defines no event handlers or routes and
//! performs no task, authorization, network, model, or persistence work.

use leptos::*;
use ozagia_interaction::{InteractionSnapshot, ScopeKind};
use ozagia_widget_ir::{project, ModeScopeSummary};

/// Render a snapshot as an accessible static HTML fragment.
///
/// Draft contents and routing explanations are inert text escaped by Leptos.
/// The shared projection omits internal identifiers and free-form error messages.
pub fn render(snapshot: &InteractionSnapshot) -> String {
    let ir = project(snapshot);
    leptos::ssr::render_to_string(move |cx| {
        let choices = ir.modes.iter().map(|choice| {
        let mode = choice.mode;
        let selected = choice.selected;
        view! { cx,
            <li>
                <span>{mode.label()}</span>
                {if selected { Some(view! { cx, <span aria-label="selected">" (selected)"</span> }) } else { None }}
            </li>
        }
    }).collect_view(cx);

        let headline = ir.mode_summary.as_ref().map_or_else(
            || {
                ir.modes
                    .iter()
                    .find(|mode| mode.selected)
                    .map_or("Auto", |mode| mode.label)
                    .to_owned()
            },
            |summary| summary.selected.label().to_owned(),
        );
        let explanation = ir
            .mode_summary
            .as_ref()
            .map_or_else(|| "Explanation unavailable".to_owned(), explanation_text);

        let pending = ir
            .pending
            .iter()
            .map(|request| {
                let mode = request.mode;
                view! { cx, <li><span>{mode.label()}</span><span>" — pending"</span></li> }
            })
            .collect_view(cx);
        let reviews = ir
            .reviews
            .iter()
            .map(|review| {
                let mode = review.mode;
                let status = review_status(&review.status);
                view! { cx, <li><span>{mode.label()}</span><span>" — "{status}</span></li> }
            })
            .collect_view(cx);
        let outcomes = ir
            .outcomes
            .iter()
            .map(|outcome| {
                let status = widget_outcome_label(outcome);
                view! { cx, <li>{status}</li> }
            })
            .collect_view(cx);
        let draft = ir.draft.clone();

        view! { cx,
            <main aria-label="Ozagia interaction status">
                <section aria-labelledby="modes-heading">
                    <h2 id="modes-heading">"Modes"</h2>
                    <ul>{choices}</ul>
                </section>
                <section aria-labelledby="mode-heading">
                    <h2 id="mode-heading">"Mode"</h2>
                    <p>{headline}</p>
                    <p aria-label="Mode explanation">{explanation}</p>
                </section>
                <section aria-labelledby="draft-heading">
                    <h2 id="draft-heading">"Draft"</h2>
                    <pre>{draft}</pre>
                </section>
                <section aria-labelledby="pending-heading">
                    <h2 id="pending-heading">"Pending requests"</h2>
                <ul>{if ir.pending.is_empty() { view! { cx, <li>"None"</li> }.into_view(cx) } else { pending }}</ul>
                </section>
                <section aria-labelledby="reviews-heading">
                    <h2 id="reviews-heading">"Reviews"</h2>
                <ul>{if ir.reviews.is_empty() { view! { cx, <li>"None"</li> }.into_view(cx) } else { reviews }}</ul>
                </section>
                <section aria-labelledby="outcomes-heading">
                    <h2 id="outcomes-heading">"Outcomes"</h2>
                <ul>{if ir.outcomes.is_empty() { view! { cx, <li>"None"</li> }.into_view(cx) } else { outcomes }}</ul>
                </section>
            </main>
        }
    })
}

fn explanation_text(summary: &ModeScopeSummary) -> String {
    let scope = match summary.scope {
        ScopeKind::Host => "host",
        ScopeKind::Project => "project",
        ScopeKind::Task => "task",
        ScopeKind::Unresolved => "unresolved scope",
    };
    let target = summary
        .target
        .as_deref()
        .map_or(String::new(), |v| format!(" · target {v}"));
    let action = summary.action.as_deref().unwrap_or("unresolved");
    let ambiguity = summary.ambiguity.as_deref().unwrap_or("none");
    format!("Selected {}; effective {}; scope {}{}; action {}; rationale {}; ambiguity {}; confirmation {}",
        summary.selected.label(), summary.effective.label(), scope, target, action,
        summary.rationale, ambiguity,
        if summary.confirmation_required { "required" } else { "not required" })
}

fn widget_outcome_label(outcome: &ozagia_widget_ir::OutcomeState) -> &'static str {
    use ozagia_widget_ir::OutcomeState::*;
    match outcome {
        ReviewRequired => "review required",
        Completed => "completed",
        Failed => "failed",
        Cancelled => "cancelled",
        Stale => "stale",
    }
}

fn review_status(status: &ozagia_widget_ir::ReviewState) -> &'static str {
    match status {
        ozagia_widget_ir::ReviewState::Ready => "ready",
        ozagia_widget_ir::ReviewState::NeedsRevalidation => "needs revalidation",
        ozagia_widget_ir::ReviewState::Checking => "checking",
        ozagia_widget_ir::ReviewState::Stale => "stale",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ozagia_interaction::{
        Mode, ModeChoice, ModeSummary, Outcome, PendingRequestView, PendingReviewView, Resolution,
        ReviewStatus, Scope,
    };
    use std::collections::BTreeMap;

    fn fixture() -> InteractionSnapshot {
        let resolution = Resolution {
            mode: Mode::Project,
            scope: Scope {
                kind: ScopeKind::Task,
                target: Some("target-secret".into()),
            },
            action: Some("action-secret".into()),
            rationale: "reason-secret".into(),
            ambiguity: Some("ambiguity-secret".into()),
        };
        InteractionSnapshot {
            mode_choices: Mode::ALL.map(ModeChoice::new),
            selected_mode: Mode::Auto,
            mode_summary: Some(ModeSummary::from_resolution(Mode::Auto, &resolution)),
            draft: "draft <script>alert('x')</script> & text".into(),
            selections: BTreeMap::new(),
            pending: vec![PendingRequestView {
                id: "request-secret".into(),
                resolution: resolution.clone(),
            }],
            reviews: vec![PendingReviewView {
                review_id: "review-secret".into(),
                request_id: "request-secret".into(),
                resolution,
                revision: "revision-secret".into(),
                status: ReviewStatus::Ready,
            }],
            outcomes: BTreeMap::from([(
                "outcome-secret".into(),
                Outcome::Failed {
                    message: "error-secret".into(),
                },
            )]),
        }
    }

    #[test]
    fn semantic_labels_statuses_accessibility_and_redaction() {
        let html = render(&fixture());
        for expected in [
            "Modes",
            "Mode",
            "Mode explanation",
            "Draft",
            "Pending requests",
            "Reviews",
            "Outcomes",
            "selected",
            "ready",
            "failed",
            "aria-labelledby",
            "effective Project management",
            "scope task",
            "target target-secret",
            "action action-secret",
            "rationale reason-secret",
            "ambiguity ambiguity-secret",
            "draft &lt;script&gt;alert(&#x27;x&#x27;)&lt;&#x2F;script&gt; &amp; text",
        ] {
            assert!(html.contains(expected), "missing {expected}: {html}");
        }
        for secret in [
            "request-secret",
            "review-secret",
            "revision-secret",
            "outcome-secret",
            "error-secret",
        ] {
            assert!(!html.contains(secret), "leaked {secret}");
        }
    }

    #[test]
    fn hostile_summary_and_draft_are_escaped_and_internal_ids_redacted() {
        let mut snapshot = fixture();
        let hostile = "<img src=x onerror='alert(1)'>&";
        snapshot.draft = hostile.into();
        let resolution = Resolution {
            mode: Mode::Project,
            scope: Scope {
                kind: ScopeKind::Task,
                target: Some(hostile.into()),
            },
            action: Some(hostile.into()),
            rationale: hostile.into(),
            ambiguity: Some(hostile.into()),
        };
        snapshot.mode_summary = Some(ModeSummary::from_resolution(Mode::Auto, &resolution));
        let html = render(&snapshot);
        assert!(!html.contains("<img"), "unescaped markup: {html}");
        assert!(html.contains("&lt;img src=x onerror=&#x27;alert(1)&#x27;&gt;"));
        assert!(html.contains("&amp;"));
        for secret in [
            "request-secret",
            "review-secret",
            "revision-secret",
            "outcome-secret",
            "error-secret",
        ] {
            assert!(!html.contains(secret), "leaked {secret}");
        }
    }

    #[test]
    fn empty_status_sections_are_explicit() {
        let mut snapshot = fixture();
        snapshot.pending.clear();
        snapshot.reviews.clear();
        snapshot.outcomes.clear();
        let html = render(&snapshot);
        assert!(html.contains("None"));
    }
}
