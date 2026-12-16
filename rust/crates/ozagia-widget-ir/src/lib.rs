//! Framework-neutral, read-only widget descriptions for interaction snapshots.
//!
//! Projection exposes the complete user-facing mode explanation. It drops
//! authority and diagnostic details: principal and session data are not in the
//! source snapshot, and internal IDs, revisions, and free-form outcome messages
//! are not copied into this IR. Renderers must escape user-visible text.

use ozagia_interaction::{
    InteractionSnapshot, Mode, ModeSummary, Outcome, ReviewStatus, ScopeKind,
};

/// Stable widget identity suitable for renderer bindings and accessibility APIs.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum WidgetId {
    ModeSelector,
    ScopeSummary,
    DraftStatus,
    ReviewOutcome,
}

impl WidgetId {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::ModeSelector => "mode-selector",
            Self::ScopeSummary => "scope-summary",
            Self::DraftStatus => "draft-status",
            Self::ReviewOutcome => "review-outcome",
        }
    }
}

/// Safe accessible widget names, fixed by this crate rather than source text.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum AccessibleLabel {
    SelectMode,
    ModeAndScope,
    DraftAndRequestStatus,
    ReviewsAndOutcomes,
}

impl AccessibleLabel {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::SelectMode => "Select mode",
            Self::ModeAndScope => "Mode and scope summary",
            Self::DraftAndRequestStatus => "Draft and request status",
            Self::ReviewsAndOutcomes => "Reviews and outcomes",
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct WidgetDescription {
    pub id: WidgetId,
    pub accessible_label: AccessibleLabel,
    pub kind: WidgetKind,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum WidgetKind {
    ModeSelector,
    ScopeSummary,
    DraftStatus,
    ReviewOutcome,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ModeOption {
    pub mode: Mode,
    pub key: &'static str,
    pub label: &'static str,
    pub selected: bool,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ModeScopeSummary {
    pub selected: Mode,
    pub effective: Mode,
    pub scope: ScopeKind,
    /// User-visible scope identity; renderers must escape this as text.
    pub target: Option<String>,
    pub action: Option<String>,
    pub rationale: String,
    pub ambiguity: Option<String>,
    pub confirmation_required: bool,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct PendingStatus {
    pub mode: Mode,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ReviewState {
    Ready,
    NeedsRevalidation,
    Checking,
    Stale,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ReviewStatusView {
    pub mode: Mode,
    pub status: ReviewState,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum OutcomeState {
    ReviewRequired,
    Completed,
    Failed,
    Cancelled,
    Stale,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct WidgetIr {
    pub widgets: [WidgetDescription; 4],
    pub modes: Vec<ModeOption>,
    pub mode_summary: Option<ModeScopeSummary>,
    /// Draft content is intentionally represented for rendering. Callers must
    /// treat it as user supplied data and apply their normal display redaction.
    pub draft: String,
    /// Preserves the snapshot vector's order; request identities are omitted.
    pub pending: Vec<PendingStatus>,
    /// Preserves the snapshot vector's order; review IDs and revisions are omitted.
    pub reviews: Vec<ReviewStatusView>,
    /// Preserves the snapshot BTreeMap's key order; IDs and messages are omitted.
    pub outcomes: Vec<OutcomeState>,
}

const WIDGETS: [WidgetDescription; 4] = [
    WidgetDescription {
        id: WidgetId::ModeSelector,
        accessible_label: AccessibleLabel::SelectMode,
        kind: WidgetKind::ModeSelector,
    },
    WidgetDescription {
        id: WidgetId::ScopeSummary,
        accessible_label: AccessibleLabel::ModeAndScope,
        kind: WidgetKind::ScopeSummary,
    },
    WidgetDescription {
        id: WidgetId::DraftStatus,
        accessible_label: AccessibleLabel::DraftAndRequestStatus,
        kind: WidgetKind::DraftStatus,
    },
    WidgetDescription {
        id: WidgetId::ReviewOutcome,
        accessible_label: AccessibleLabel::ReviewsAndOutcomes,
        kind: WidgetKind::ReviewOutcome,
    },
];

/// Pure conversion: reads a snapshot and returns descriptions without effects.
pub fn project(snapshot: &InteractionSnapshot) -> WidgetIr {
    WidgetIr {
        widgets: WIDGETS,
        modes: snapshot
            .mode_choices
            .iter()
            .map(|choice| ModeOption {
                mode: choice.mode,
                key: choice.key,
                label: choice.label,
                selected: choice.mode == snapshot.selected_mode,
            })
            .collect(),
        mode_summary: snapshot.mode_summary.as_ref().map(project_summary),
        draft: snapshot.draft.clone(),
        pending: snapshot
            .pending
            .iter()
            .map(|request| PendingStatus {
                mode: request.resolution.mode,
            })
            .collect(),
        reviews: snapshot
            .reviews
            .iter()
            .map(|review| ReviewStatusView {
                mode: review.resolution.mode,
                status: project_review(&review.status),
            })
            .collect(),
        outcomes: snapshot.outcomes.values().map(project_outcome).collect(),
    }
}

fn project_summary(summary: &ModeSummary) -> ModeScopeSummary {
    ModeScopeSummary {
        selected: summary.selected,
        effective: summary.effective,
        scope: summary.scope.kind,
        target: summary.scope.target.clone(),
        action: summary.action.clone(),
        rationale: summary.rationale.clone(),
        ambiguity: summary.ambiguity.clone(),
        confirmation_required: summary.requires_mode_confirmation(),
    }
}

fn project_review(status: &ReviewStatus) -> ReviewState {
    match status {
        ReviewStatus::Ready => ReviewState::Ready,
        ReviewStatus::NeedsRevalidation => ReviewState::NeedsRevalidation,
        ReviewStatus::Checking { .. } => ReviewState::Checking,
        ReviewStatus::Stale { .. } => ReviewState::Stale,
    }
}

fn project_outcome(outcome: &Outcome) -> OutcomeState {
    match outcome {
        Outcome::ReviewRequired { .. } => OutcomeState::ReviewRequired,
        Outcome::Completed { .. } => OutcomeState::Completed,
        Outcome::Failed { .. } => OutcomeState::Failed,
        Outcome::Cancelled => OutcomeState::Cancelled,
        Outcome::Stale { .. } => OutcomeState::Stale,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ozagia_interaction::{
        AppState, ModeChoice, ModeSummary, PendingRequestView, PendingReviewView, Resolution, Scope,
    };
    use std::collections::BTreeMap;

    fn secret_snapshot() -> InteractionSnapshot {
        let resolution = Resolution {
            mode: Mode::Project,
            scope: Scope {
                kind: ScopeKind::Task,
                target: Some("SECRET_TARGET_PRINCIPAL_SESSION".into()),
            },
            action: Some("SECRET_ACTION".into()),
            rationale: "SECRET_RATIONALE".into(),
            ambiguity: Some("SECRET_AMBIGUITY".into()),
        };
        InteractionSnapshot {
            mode_choices: Mode::ALL.map(ModeChoice::new),
            selected_mode: Mode::Auto,
            mode_summary: Some(ModeSummary::from_resolution(Mode::Auto, &resolution)),
            draft: "draft text".into(),
            selections: BTreeMap::new(),
            pending: vec![
                PendingRequestView {
                    id: "SECRET_REQUEST".into(),
                    resolution: resolution.clone(),
                },
                PendingRequestView {
                    id: "SECOND_REQUEST".into(),
                    resolution: Resolution::resolved(
                        Mode::Setup,
                        Scope {
                            kind: ScopeKind::Host,
                            target: None,
                        },
                        "ok",
                    ),
                },
            ],
            reviews: vec![PendingReviewView {
                review_id: "SECRET_REVIEW".into(),
                request_id: "SECRET_REQUEST".into(),
                resolution,
                revision: "SECRET_REVISION".into(),
                status: ReviewStatus::Checking { attempt_id: 7 },
            }],
            outcomes: BTreeMap::from([
                (
                    "SECRET_OUTCOME_A".into(),
                    Outcome::Failed {
                        message: "SECRET_MESSAGE".into(),
                    },
                ),
                (
                    "SECRET_OUTCOME_B".into(),
                    Outcome::Completed {
                        receipt_id: "SECRET_RECEIPT".into(),
                    },
                ),
            ]),
        }
    }

    #[test]
    fn projection_is_safe_accessible_and_stably_ordered() {
        let snapshot = secret_snapshot();
        let ir = project(&snapshot);
        assert_eq!(ir, project(&snapshot));
        assert_eq!(
            ir.widgets.map(|widget| widget.id.as_str()),
            [
                "mode-selector",
                "scope-summary",
                "draft-status",
                "review-outcome"
            ]
        );
        assert_eq!(
            ir.widgets.map(|widget| widget.accessible_label.as_str()),
            [
                "Select mode",
                "Mode and scope summary",
                "Draft and request status",
                "Reviews and outcomes"
            ]
        );
        assert_eq!(
            ir.modes.iter().map(|mode| mode.mode).collect::<Vec<_>>(),
            Mode::ALL
        );
        assert_eq!(
            ir.pending.iter().map(|item| item.mode).collect::<Vec<_>>(),
            [Mode::Project, Mode::Setup]
        );
        assert_eq!(ir.outcomes, [OutcomeState::Failed, OutcomeState::Completed]);
        assert_eq!(ir.reviews[0].status, ReviewState::Checking);
        let debug = format!("{ir:?}");
        for detail in [
            "SECRET_TARGET_PRINCIPAL_SESSION",
            "SECRET_ACTION",
            "SECRET_RATIONALE",
            "SECRET_AMBIGUITY",
        ] {
            assert!(
                debug.contains(detail),
                "missing user-visible explanation {detail}"
            );
        }
        for private in [
            "SECRET_REQUEST",
            "SECOND_REQUEST",
            "SECRET_REVIEW",
            "SECRET_REVISION",
            "SECRET_OUTCOME",
            "SECRET_MESSAGE",
            "SECRET_RECEIPT",
        ] {
            assert!(!debug.contains(private), "leaked {private}");
        }
    }

    #[test]
    fn projection_does_not_mutate_interaction_state_or_emit_effects() {
        let mut state = AppState::default();
        state.draft = "draft".into();
        let before = state.clone();
        let snapshot = state.snapshot(None);
        let first = project(&snapshot);
        let second = project(&snapshot);
        assert_eq!(first, second);
        assert_eq!(state, before);
    }
}
