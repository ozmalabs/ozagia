//! Bounded, static HTML presentation of an interaction snapshot.
//!
//! This crate renders data only. It defines no event handlers or routes and
//! performs no task, authorization, network, model, or persistence work.

use leptos::*;
use ozagia_interaction::{InteractionSnapshot, Outcome, ReviewStatus, ScopeKind};

/// Render a snapshot as an accessible static HTML fragment.
///
/// Draft contents are retained as inert text and escaped by Leptos. Identifiers,
/// targets, action names, rationale, and free-form error messages are omitted.
pub fn render(snapshot: &InteractionSnapshot) -> String {
    let snapshot = snapshot.clone();
    leptos::ssr::render_to_string(move |cx| {
        let choices = snapshot.mode_choices.iter().map(|choice| {
        let mode = choice.mode;
        let selected = mode == snapshot.selected_mode;
        view! { cx,
            <li>
                <span>{mode.label()}</span>
                {if selected { Some(view! { cx, <span aria-label="selected">" (selected)"</span> }) } else { None }}
            </li>
        }
    }).collect_view(cx);

        let headline = snapshot.mode_summary.as_ref().map_or_else(
            || snapshot.selected_mode.label().to_owned(),
            |summary| summary.headline(),
        );
        let explanation = snapshot.mode_summary.as_ref().map_or_else(
            || "Explanation unavailable".to_owned(),
            |summary| {
                format!(
                    "Selected {}; effective {}; scope {}; confirmation {}",
                    summary.selected.key(),
                    summary.effective.key(),
                    scope_label(summary.scope.kind),
                    if summary.requires_mode_confirmation() {
                        "required"
                    } else {
                        "not required"
                    }
                )
            },
        );

        let pending = snapshot
            .pending
            .iter()
            .map(|request| {
                let mode = request.resolution.mode;
                view! { cx, <li><span>{mode.label()}</span><span>" — pending"</span></li> }
            })
            .collect_view(cx);
        let reviews = snapshot
            .reviews
            .iter()
            .map(|review| {
                let mode = review.resolution.mode;
                let status = review_status(&review.status);
                view! { cx, <li><span>{mode.label()}</span><span>" — "{status}</span></li> }
            })
            .collect_view(cx);
        let outcomes = snapshot
            .outcomes
            .values()
            .map(|outcome| {
                let status = outcome_label(outcome);
                view! { cx, <li>{status}</li> }
            })
            .collect_view(cx);
        let draft = snapshot.draft.clone();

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
                    <ul>{if snapshot.pending.is_empty() { view! { cx, <li>"None"</li> }.into_view(cx) } else { pending }}</ul>
                </section>
                <section aria-labelledby="reviews-heading">
                    <h2 id="reviews-heading">"Reviews"</h2>
                    <ul>{if snapshot.reviews.is_empty() { view! { cx, <li>"None"</li> }.into_view(cx) } else { reviews }}</ul>
                </section>
                <section aria-labelledby="outcomes-heading">
                    <h2 id="outcomes-heading">"Outcomes"</h2>
                    <ul>{if snapshot.outcomes.is_empty() { view! { cx, <li>"None"</li> }.into_view(cx) } else { outcomes }}</ul>
                </section>
            </main>
        }
    })
}

fn scope_label(scope: ScopeKind) -> &'static str {
    match scope {
        ScopeKind::Host => "host",
        ScopeKind::Project => "project",
        ScopeKind::Task => "task",
        ScopeKind::Unresolved => "unresolved",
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

#[cfg(test)]
mod tests {
    use super::*;
    use ozagia_interaction::{
        Mode, ModeChoice, ModeSummary, PendingRequestView, PendingReviewView, Resolution, Scope,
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
            "draft &lt;script&gt;alert(&#x27;x&#x27;)&lt;&#x2F;script&gt; &amp; text",
        ] {
            assert!(html.contains(expected), "missing {expected}: {html}");
        }
        for secret in [
            "target-secret",
            "action-secret",
            "reason-secret",
            "ambiguity-secret",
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
