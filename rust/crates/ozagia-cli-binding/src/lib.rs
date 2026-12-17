//! Typed CLI input binding for the shared O2 interaction reducer.
//!
//! This adapter translates user-facing CLI mode keys into framework-neutral
//! renderer events. It performs no IO, dispatch, authorization, or host effect.

use ozagia_interaction::{AppState, Effect, InteractionSnapshot, Mode};
use ozagia_widget_ir::RendererEvent;

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum CliAction {
    SelectMode(String),
    ChangeDraft(String),
    ChangeSelection { mode: String, value: Option<String> },
    RevalidateReview { visible_index: usize },
    SubmitIntent,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum CliBindingError {
    InvalidMode,
}

impl std::fmt::Display for CliBindingError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("invalid CLI mode key")
    }
}

impl std::error::Error for CliBindingError {}

/// Convert a CLI action into the shared renderer event contract.
pub fn bind(action: CliAction) -> Result<RendererEvent, CliBindingError> {
    match action {
        CliAction::SelectMode(mode) => Ok(RendererEvent::ChooseMode(parse_mode(&mode)?)),
        CliAction::ChangeDraft(draft) => Ok(RendererEvent::ChangeDraft(draft)),
        CliAction::ChangeSelection { mode, value } => Ok(RendererEvent::ChangeSelection {
            mode: parse_mode(&mode)?,
            value,
        }),
        CliAction::RevalidateReview { visible_index } => Ok(RendererEvent::RevalidateReview {
            review_index: visible_index,
        }),
        CliAction::SubmitIntent => Ok(RendererEvent::SubmitIntent),
    }
}

/// Apply a bound event through the shared Widget IR reducer. Submit remains a
/// host-bound intent and returns no effect; the trusted host must authorize it.
pub fn apply(
    state: &mut AppState,
    snapshot: &InteractionSnapshot,
    action: CliAction,
) -> Result<Vec<Effect>, CliBindingError> {
    Ok(ozagia_widget_ir::reduce_renderer_event(
        state,
        bind(action)?,
        snapshot,
    ))
}

fn parse_mode(value: &str) -> Result<Mode, CliBindingError> {
    match value {
        "setup" => Ok(Mode::Setup),
        "project" => Ok(Mode::Project),
        "agentic" => Ok(Mode::Agentic),
        "auto" => Ok(Mode::Auto),
        _ => Err(CliBindingError::InvalidMode),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ozagia_interaction::{
        Event, ModeChoice, ModeSummary, Outcome, PendingRequestView, PendingReviewView, Resolution,
        ReviewStatus, Scope, ScopeKind,
    };
    use ozagia_widget_ir::{map_renderer_event, MappedRendererEvent};
    use std::collections::BTreeMap;

    fn snapshot(state: &AppState) -> InteractionSnapshot {
        state.snapshot(None)
    }

    fn review_snapshot() -> InteractionSnapshot {
        let resolution = Resolution::resolved(
            Mode::Project,
            Scope {
                kind: ScopeKind::Project,
                target: Some("project-a".into()),
            },
            "review the selected project",
        );
        InteractionSnapshot {
            mode_choices: Mode::ALL.map(ModeChoice::new),
            selected_mode: Mode::Project,
            mode_summary: Some(ModeSummary::from_resolution(Mode::Project, &resolution)),
            draft: String::new(),
            selections: BTreeMap::new(),
            pending: vec![PendingRequestView {
                id: "private-request-id".into(),
                resolution: resolution.clone(),
            }],
            reviews: vec![PendingReviewView {
                review_id: "private-review-id".into(),
                request_id: "private-request-id".into(),
                resolution,
                revision: "private-revision".into(),
                status: ReviewStatus::NeedsRevalidation,
            }],
            outcomes: BTreeMap::from([("private-outcome-id".into(), Outcome::Cancelled)]),
        }
    }

    #[test]
    fn canonical_mode_keys_bind_and_invalid_values_fail_closed() {
        for (key, mode) in [
            ("setup", Mode::Setup),
            ("project", Mode::Project),
            ("agentic", Mode::Agentic),
            ("auto", Mode::Auto),
        ] {
            assert_eq!(
                bind(CliAction::SelectMode(key.into())),
                Ok(RendererEvent::ChooseMode(mode))
            );
        }
        assert_eq!(
            bind(CliAction::SelectMode("Auto".into())),
            Err(CliBindingError::InvalidMode)
        );
        assert_eq!(
            bind(CliAction::ChangeSelection {
                mode: "unknown".into(),
                value: Some("project-a".into()),
            }),
            Err(CliBindingError::InvalidMode)
        );
    }

    #[test]
    fn local_cli_edits_use_shared_reducer_and_never_submit_effects() {
        let mut state = AppState::default();
        assert!(state.set_principal_trusted(Some("cli-test-principal".into())));
        state.draft = "keep draft".into();
        state.reduce(Event::Select {
            mode: Mode::Project,
            selection: Some("project-a".into()),
        });
        let mut direct_state = state.clone();

        let before = snapshot(&state);
        let direct_before = snapshot(&direct_state);
        let cli_effects =
            apply(&mut state, &before, CliAction::SelectMode("setup".into())).unwrap();
        let direct_effects = ozagia_widget_ir::reduce_renderer_event(
            &mut direct_state,
            RendererEvent::ChooseMode(Mode::Setup),
            &direct_before,
        );
        assert_eq!(cli_effects, direct_effects);
        assert_eq!(state, direct_state);
        assert!(cli_effects.is_empty());
        assert_eq!(state.mode, Mode::Setup);
        assert_eq!(state.draft, "keep draft");
        assert_eq!(state.selections[&Mode::Project], "project-a");

        let current = snapshot(&state);
        let direct_current = snapshot(&direct_state);
        let cli_effects = apply(
            &mut state,
            &current,
            CliAction::ChangeDraft("updated draft".into()),
        )
        .unwrap();
        let direct_effects = ozagia_widget_ir::reduce_renderer_event(
            &mut direct_state,
            RendererEvent::ChangeDraft("updated draft".into()),
            &direct_current,
        );
        assert_eq!(cli_effects, direct_effects);
        assert_eq!(state, direct_state);
        assert!(cli_effects.is_empty());
        assert_eq!(state.draft, "updated draft");

        let current = snapshot(&state);
        let direct_current = snapshot(&direct_state);
        let cli_effects = apply(&mut state, &current, CliAction::SubmitIntent).unwrap();
        let direct_effects = ozagia_widget_ir::reduce_renderer_event(
            &mut direct_state,
            RendererEvent::SubmitIntent,
            &direct_current,
        );
        assert_eq!(cli_effects, direct_effects);
        assert_eq!(state, direct_state);
        assert!(cli_effects.is_empty());
        assert_eq!(state.draft, "updated draft");
    }

    #[test]
    fn review_action_uses_only_the_visible_index_and_shared_mapping() {
        let renderer = bind(CliAction::RevalidateReview { visible_index: 0 }).unwrap();
        assert_eq!(
            map_renderer_event(renderer, &review_snapshot()),
            MappedRendererEvent::RevalidateReviewAt(0)
        );
        let debug = format!(
            "{:?}",
            bind(CliAction::RevalidateReview { visible_index: 0 }).unwrap()
        );
        assert!(!debug.contains("private-review-id"));
        assert!(!debug.contains("private-request-id"));
    }
}
