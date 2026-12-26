//! Framework-neutral, read-only widget descriptions for interaction snapshots.
//!
//! Projection exposes the complete user-facing mode explanation. It drops
//! authority and diagnostic details: principal and session data are not in the
//! source snapshot, and internal IDs, revisions, and free-form outcome messages
//! are not copied into this IR. Renderers must escape user-visible text.

use ozagia_interaction::{
    AppState, Effect, Event, InteractionSnapshot, Mode, ModeSummary, Outcome, ReviewStatus,
    ScopeKind,
};

/// Typed input shared by framework presenters. It contains no request,
/// review, principal, session, or outcome identifiers.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum RendererEvent {
    ChooseMode(Mode),
    ChangeDraft(String),
    ChangeSelection {
        mode: Mode,
        value: Option<String>,
    },
    RevalidateReview {
        review_index: usize,
    },
    /// Explicit user action. This is a host-boundary intent, never a reducer
    /// event: the trusted host must resolve scope and authorize a task first.
    SubmitIntent,
}

/// Framework independent result of translating renderer input.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum MappedRendererEvent {
    Local(Event),
    RevalidateReviewAt(usize),
    SubmitIntent,
    Ignored,
}

/// Resolve an event against the current redacted widget projection. Review
/// indexes address the displayed list; the underlying review key stays inside
/// this adapter and is never returned to renderer code.
pub fn map_renderer_event(
    event: RendererEvent,
    snapshot: &InteractionSnapshot,
) -> MappedRendererEvent {
    match event {
        RendererEvent::ChooseMode(mode) => MappedRendererEvent::Local(Event::SetMode(mode)),
        RendererEvent::ChangeDraft(draft) => MappedRendererEvent::Local(Event::SetDraft(draft)),
        RendererEvent::ChangeSelection { mode, value } => {
            MappedRendererEvent::Local(Event::Select {
                mode,
                selection: value,
            })
        }
        RendererEvent::RevalidateReview { review_index } => snapshot
            .reviews
            .get(review_index)
            .filter(|review| review.status == ReviewStatus::NeedsRevalidation)
            .map(|_| MappedRendererEvent::RevalidateReviewAt(review_index))
            .unwrap_or(MappedRendererEvent::Ignored),
        RendererEvent::SubmitIntent => MappedRendererEvent::SubmitIntent,
    }
}

/// Apply a mapped local event. Host intents cannot be reduced and therefore
/// cannot submit or invoke a model through this renderer adapter.
pub fn reduce_renderer_event(
    state: &mut AppState,
    event: RendererEvent,
    snapshot: &InteractionSnapshot,
) -> Vec<Effect> {
    match map_renderer_event(event, snapshot) {
        MappedRendererEvent::Local(event) => state.reduce(event),
        MappedRendererEvent::RevalidateReviewAt(index) => {
            let fresh = state.snapshot(None);
            // A renderer's positional reference is valid only for the exact
            // review list it rendered. Compare internally; IDs never leave
            // this adapter and a reordered list fails closed.
            if snapshot.reviews != fresh.reviews {
                return Vec::new();
            }
            let Some(review) = fresh
                .reviews
                .get(index)
                .filter(|review| review.status == ReviewStatus::NeedsRevalidation)
            else {
                return Vec::new();
            };
            state.reduce(Event::RevalidateReview {
                review_id: review.review_id.clone(),
            })
        }
        MappedRendererEvent::SubmitIntent | MappedRendererEvent::Ignored => Vec::new(),
    }
}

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

/// One-line, identity-free status for space-constrained presenters. This is
/// informational only: retain the full explanation for review and confirmation.
/// Use canonical keys, never renderer labels, targets, drafts or diagnostic text.
pub fn compact_status(snapshot: &InteractionSnapshot) -> String {
    let selected = snapshot.selected_mode.key();
    let mut parts = vec![match &snapshot.mode_summary {
        Some(summary) if summary.selected == snapshot.selected_mode => {
            let scope = match summary.scope.kind {
                ScopeKind::Host => "host",
                ScopeKind::Project => "project",
                ScopeKind::Task => "task",
                ScopeKind::Unresolved => "unresolved",
            };
            if summary.ambiguity.is_some() || summary.scope.kind == ScopeKind::Unresolved {
                format!("mode {selected} (unresolved)")
            } else if summary.requires_mode_confirmation() {
                format!(
                    "mode {selected} → {} ({scope}, confirmation required)",
                    summary.effective.key()
                )
            } else {
                format!("mode {selected} → {} ({scope})", summary.effective.key())
            }
        }
        _ => format!("mode {selected} (unresolved)"),
    }];

    let (mut ready, mut revalidate, mut checking, mut stale_reviews) =
        (0usize, 0usize, 0usize, 0usize);
    for review in &snapshot.reviews {
        match project_review(&review.status) {
            ReviewState::Ready => ready += 1,
            ReviewState::NeedsRevalidation => revalidate += 1,
            ReviewState::Checking => checking += 1,
            ReviewState::Stale => stale_reviews += 1,
        }
    }
    let (mut required, mut completed, mut failed, mut cancelled, mut stale_outcomes) =
        (0usize, 0usize, 0usize, 0usize, 0usize);
    for outcome in snapshot.outcomes.values() {
        match project_outcome(outcome) {
            OutcomeState::ReviewRequired => required += 1,
            OutcomeState::Completed => completed += 1,
            OutcomeState::Failed => failed += 1,
            OutcomeState::Cancelled => cancelled += 1,
            OutcomeState::Stale => stale_outcomes += 1,
        }
    }
    for (count, label) in [
        (snapshot.pending.len(), "pending"),
        (ready, "reviews ready"),
        (revalidate, "reviews needing revalidation"),
        (checking, "reviews checking"),
        (stale_reviews, "stale reviews"),
        (required, "outcomes needing review"),
        (completed, "completed"),
        (failed, "failed"),
        (cancelled, "cancelled"),
        (stale_outcomes, "stale outcomes"),
    ] {
        if count > 0 {
            parts.push(format!("{label}: {count}"));
        }
    }
    parts.join(" · ")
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
    fn compact_status_counts_each_state_without_copying_display_text() {
        let mut snapshot = secret_snapshot();
        snapshot.draft = "private\n\x1b[31m".into();
        snapshot.mode_choices[3].key = "untrusted";
        for status in [
            ReviewStatus::Ready,
            ReviewStatus::NeedsRevalidation,
            ReviewStatus::Stale {
                current_revision: Some("private".into()),
            },
        ] {
            let mut review = snapshot.reviews[0].clone();
            review.status = status;
            snapshot.reviews.push(review);
        }
        snapshot.outcomes.extend([
            (
                "r".into(),
                Outcome::ReviewRequired {
                    review_id: "private".into(),
                    revision: "private".into(),
                },
            ),
            ("c".into(), Outcome::Cancelled),
            (
                "s".into(),
                Outcome::Stale {
                    current_revision: Some("private".into()),
                },
            ),
            (
                "f".into(),
                Outcome::Failed {
                    message: "private".into(),
                },
            ),
        ]);
        let before = snapshot.clone();
        assert_eq!(compact_status(&snapshot), concat!(
            "mode auto (unresolved) · pending: 2 · reviews ready: 1 · reviews needing revalidation: 1",
            " · reviews checking: 1 · stale reviews: 1 · outcomes needing review: 1",
            " · completed: 1 · failed: 2 · cancelled: 1 · stale outcomes: 1"
        ));
        assert_eq!(snapshot, before);
    }

    #[test]
    fn compact_status_distinguishes_missing_ambiguous_and_conflicting_routes() {
        let mut snapshot = AppState::default().snapshot(None);
        assert_eq!(compact_status(&snapshot), "mode auto (unresolved)");
        snapshot.mode_summary = secret_snapshot().mode_summary;
        assert_eq!(compact_status(&snapshot), "mode auto (unresolved)");
        snapshot.mode_summary.as_mut().unwrap().ambiguity = None;
        assert_eq!(compact_status(&snapshot), "mode auto → project (task)");
        snapshot.selected_mode = Mode::Setup;
        assert_eq!(compact_status(&snapshot), "mode setup (unresolved)");
        snapshot.mode_summary.as_mut().unwrap().selected = Mode::Setup;
        assert_eq!(
            compact_status(&snapshot),
            "mode setup → project (task, confirmation required)"
        );
        snapshot.mode_summary.as_mut().unwrap().scope.kind = ScopeKind::Unresolved;
        assert_eq!(compact_status(&snapshot), "mode setup (unresolved)");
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

    #[test]
    fn presentations_share_semantic_event_trace_and_effects() {
        // Web, terminal, and CLI bindings all lower input to this same typed
        // vocabulary before touching the reducer.
        let trace = [
            RendererEvent::ChooseMode(Mode::Project),
            RendererEvent::ChangeDraft("inspect status".into()),
            RendererEvent::ChangeSelection {
                mode: Mode::Project,
                value: Some("project-alpha".into()),
            },
            RendererEvent::SubmitIntent,
        ];
        let run = || {
            let mut state = AppState::default();
            state.set_principal_trusted(Some("principal-secret".into()));
            let mut effects = Vec::new();
            let mut mapped_trace = Vec::new();
            for event in trace.clone() {
                let snapshot = state.snapshot(None);
                let mapped = map_renderer_event(event.clone(), &snapshot);
                mapped_trace.push(mapped.clone());
                effects.extend(reduce_renderer_event(&mut state, event, &snapshot));
            }
            (mapped_trace, state, effects)
        };
        let web = run();
        let terminal = run();
        let cli = run();
        assert_eq!(web, terminal);
        assert_eq!(web, cli);
        assert!(web.2.is_empty(), "renderer trace emitted effects");
        assert_eq!(web.1.mode, Mode::Project);
        assert_eq!(web.1.draft, "inspect status");
        assert_eq!(web.1.selections[&Mode::Project], "project-alpha");
        let debug = format!("{:?}{:?}", web.0, project(&web.1.snapshot(None)));
        assert!(!debug.contains("principal-secret"));
        assert!(!debug.contains("session_generation"));
        assert!(!debug.contains("review_id"));
        assert!(!debug.contains("outcome_id"));
    }

    #[test]
    fn revalidation_uses_hidden_review_key_and_submit_stays_host_bound() {
        let mut state = AppState::default();
        state.set_principal_trusted(Some("principal-secret".into()));
        let resolution = Resolution::resolved(
            Mode::Project,
            Scope {
                kind: ScopeKind::Project,
                target: Some("project-alpha".into()),
            },
            "review",
        );
        let submit = state.reduce(Event::Submit {
            request_id: "request-secret".into(),
            resolution: resolution.clone(),
        });
        let Effect::Submit(request) = submit.into_iter().next().expect("host submit") else {
            panic!("expected explicit host submit effect");
        };
        state.resolve_trusted(
            &request,
            Outcome::ReviewRequired {
                review_id: "review-secret".into(),
                revision: "revision-secret".into(),
            },
        );
        state.reduce(Event::SetMode(Mode::Auto));
        state.reduce(Event::SetMode(Mode::Project));
        let snapshot = state.snapshot(None);
        assert_eq!(
            project(&snapshot).reviews[0].status,
            ReviewState::NeedsRevalidation
        );
        let mapped = map_renderer_event(
            RendererEvent::RevalidateReview { review_index: 0 },
            &snapshot,
        );
        assert_eq!(mapped, MappedRendererEvent::RevalidateReviewAt(0));
        assert!(!format!("{mapped:?}").contains("review-secret"));
        let effects = reduce_renderer_event(
            &mut state,
            RendererEvent::RevalidateReview { review_index: 0 },
            &snapshot,
        );
        assert!(matches!(effects.as_slice(), [Effect::RevalidateReview(_)]));

        let mut stale_state = state.clone();
        let mut stale_snapshot = stale_state.snapshot(None);
        stale_snapshot.reviews.swap(0, 0);
        stale_snapshot.reviews[0].review_id = "old-review-secret".into();
        let effects = reduce_renderer_event(
            &mut stale_state,
            RendererEvent::RevalidateReview { review_index: 0 },
            &stale_snapshot,
        );
        assert!(effects.is_empty(), "stale review projection emitted effect");
        let invalid_snapshot = stale_state.snapshot(None);
        let effects = reduce_renderer_event(
            &mut stale_state,
            RendererEvent::RevalidateReview {
                review_index: usize::MAX,
            },
            &invalid_snapshot,
        );
        assert!(effects.is_empty(), "invalid review index emitted effect");

        let before = state.clone();
        let effects = reduce_renderer_event(&mut state, RendererEvent::SubmitIntent, &snapshot);
        assert!(effects.is_empty());
        assert_eq!(state, before);
        let renderer = format!("{:?}{:?}", RendererEvent::SubmitIntent, project(&snapshot));
        for private in [
            "principal-secret",
            "request-secret",
            "review-secret",
            "revision-secret",
        ] {
            assert!(!renderer.contains(private), "leaked {private}");
        }
    }
}
