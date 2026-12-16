//! Framework independent interaction state for the O2 Rust migration pilot.
//!
//! This crate stores local UI state and emits a typed request only after an
//! explicit submit event. It has no renderer, network, filesystem, or model
//! dependencies. A host must still authorize and validate every request.

use std::collections::BTreeMap;

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub enum Mode {
    Setup,
    Project,
    Agentic,
    Auto,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Scope {
    pub kind: ScopeKind,
    pub target: Option<String>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ScopeKind {
    Host,
    Project,
    Task,
    Unresolved,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Resolution {
    pub mode: Mode,
    pub scope: Scope,
    pub action: Option<String>,
    pub rationale: String,
    pub ambiguity: Option<String>,
}

impl Resolution {
    pub fn resolved(mode: Mode, scope: Scope, rationale: impl Into<String>) -> Self {
        Self {
            mode,
            scope,
            action: None,
            rationale: rationale.into(),
            ambiguity: None,
        }
    }

    pub fn for_action(
        mode: Mode,
        scope: Scope,
        action: impl Into<String>,
        rationale: impl Into<String>,
    ) -> Self {
        Self {
            mode,
            scope,
            action: Some(action.into()),
            rationale: rationale.into(),
            ambiguity: None,
        }
    }

    pub fn unresolved(rationale: impl Into<String>, ambiguity: impl Into<String>) -> Self {
        Self {
            mode: Mode::Auto,
            scope: Scope {
                kind: ScopeKind::Unresolved,
                target: None,
            },
            action: None,
            rationale: rationale.into(),
            ambiguity: Some(ambiguity.into()),
        }
    }

    pub fn can_dispatch(&self) -> bool {
        self.ambiguity.is_none() && self.scope.kind != ScopeKind::Unresolved
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AutoCandidate {
    pub mode: Mode,
    pub scope: Scope,
    pub action: String,
    pub rationale: String,
    /// Supplied by the authoritative caller after access resolution.
    pub authorized: bool,
    /// A conflict or other condition that requires the user to choose.
    pub ambiguity: Option<String>,
}

#[derive(Clone, Debug, Default, Eq, PartialEq)]
pub struct AutoContext {
    pub explicit_request: Option<AutoCandidate>,
    pub selected_object_or_route: Option<AutoCandidate>,
    pub focused_object: Option<AutoCandidate>,
    pub active_project_or_session: Option<AutoCandidate>,
    pub generic_overview: Option<AutoCandidate>,
}

/// Resolve Auto in the documented precedence order. A higher-priority
/// unauthorized or ambiguous target stops resolution instead of falling
/// through to a broader scope. The result is still only a proposal; callers
/// must obtain normal preview/approval before consequential work.
pub fn resolve_auto(context: AutoContext) -> Resolution {
    let candidates = [
        context.explicit_request,
        context.selected_object_or_route,
        context.focused_object,
        context.active_project_or_session,
        context.generic_overview,
    ];
    let Some(candidate) = candidates.into_iter().flatten().next() else {
        return Resolution::unresolved("no target available", "select an authorized target");
    };
    if let Some(ambiguity) = candidate.ambiguity {
        return Resolution::unresolved(candidate.rationale, ambiguity);
    }
    if !candidate.authorized {
        return Resolution::unresolved(
            candidate.rationale,
            "the selected target is unavailable or unauthorized",
        );
    }
    Resolution::for_action(
        candidate.mode,
        candidate.scope,
        candidate.action,
        candidate.rationale,
    )
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Outcome {
    ReviewRequired { review_id: String },
    Completed { receipt_id: String },
    Failed { message: String },
    Cancelled,
    Stale { current_revision: Option<String> },
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PendingRequest {
    pub id: String,
    principal_id: String,
    session_generation: u64,
    /// Captured at submission. Changing the current mode never retargets it.
    pub resolution: Resolution,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Request {
    pub id: String,
    principal_id: String,
    session_generation: u64,
    pub draft: String,
    pub resolution: Resolution,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Event {
    SetMode(Mode),
    SetDraft(String),
    Select {
        mode: Mode,
        selection: Option<String>,
    },
    Submit {
        request_id: String,
        resolution: Resolution,
    },
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Effect {
    Submit(Request),
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum WidgetHint {
    SuggestedLabel(String),
    SuggestedLayout(String),
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AppState {
    principal_id: Option<String>,
    session_generation: u64,
    pub mode: Mode,
    pub draft: String,
    pub selections: BTreeMap<Mode, String>,
    pub pending: BTreeMap<String, PendingRequest>,
    pub outcomes: BTreeMap<String, Outcome>,
}

impl Default for AppState {
    fn default() -> Self {
        Self {
            principal_id: None,
            session_generation: 0,
            mode: Mode::Auto,
            draft: String::new(),
            selections: BTreeMap::new(),
            pending: BTreeMap::new(),
            outcomes: BTreeMap::new(),
        }
    }
}

impl AppState {
    /// Apply a local event. Only explicit `Submit` can emit an effect.
    pub fn reduce(&mut self, event: Event) -> Vec<Effect> {
        match event {
            Event::SetMode(mode) => self.mode = mode,
            Event::SetDraft(draft) => {
                if self.principal_id.is_some() {
                    self.draft = draft;
                }
            }
            Event::Select { mode, selection } => {
                if self.principal_id.is_some() {
                    if let Some(selection) = selection {
                        self.selections.insert(mode, selection);
                    } else {
                        self.selections.remove(&mode);
                    }
                }
            }
            Event::Submit {
                request_id,
                resolution,
            } => {
                if !resolution.can_dispatch()
                    || request_id.is_empty()
                    || self.principal_id.is_none()
                    || self.pending.contains_key(&request_id)
                    || self.outcomes.contains_key(&request_id)
                {
                    return Vec::new();
                }
                let request = Request {
                    id: request_id.clone(),
                    principal_id: self.principal_id.clone().unwrap(),
                    session_generation: self.session_generation,
                    draft: self.draft.clone(),
                    resolution: resolution.clone(),
                };
                self.pending.insert(
                    request_id.clone(),
                    PendingRequest {
                        id: request_id,
                        principal_id: self.principal_id.clone().unwrap(),
                        session_generation: self.session_generation,
                        resolution,
                    },
                );
                return vec![Effect::Submit(request)];
            }
        }
        Vec::new()
    }

    fn clear_local_state(&mut self) {
        self.mode = Mode::Auto;
        self.draft.clear();
        self.selections.clear();
        self.pending.clear();
        self.outcomes.clear();
    }

    fn clear_principal_state(&mut self) {
        self.principal_id = None;
        self.clear_local_state();
    }

    /// Set or clear the authenticated principal from the trusted host
    /// boundary. This is intentionally not a renderer `Event`. Returns false
    /// only if the monotonic session generation is exhausted; state then
    /// fails closed with no principal.
    pub fn set_principal_trusted(&mut self, principal_id: Option<String>) -> bool {
        let principal_id = principal_id.filter(|id| !id.trim().is_empty());
        if principal_id == self.principal_id {
            return true;
        }
        let Some(next_generation) = self.session_generation.checked_add(1) else {
            self.clear_principal_state();
            return false;
        };
        self.principal_id = principal_id;
        self.session_generation = next_generation;
        self.clear_local_state();
        true
    }

    /// Complete a request from the trusted task/service adapter only. This
    /// method is separate from renderer input events. Pass the original
    /// request returned in `Effect::Submit`.
    pub fn resolve_trusted(&mut self, request: &Request, outcome: Outcome) {
        let matches_current_session = self.pending.get(&request.id).is_some_and(|pending| {
            pending.principal_id == request.principal_id
                && pending.session_generation == request.session_generation
                && pending.resolution == request.resolution
                && self.principal_id.as_deref() == Some(request.principal_id.as_str())
                && self.session_generation == request.session_generation
        });
        if matches_current_session {
            self.pending.remove(&request.id);
            self.outcomes.insert(request.id.clone(), outcome);
        }
    }

    /// Hints are presentation-only. This method deliberately returns no state
    /// transition or effect, even when a hint contains command-like text.
    pub fn accept_hint(&mut self, _hint: WidgetHint) {}
}

#[cfg(test)]
mod tests {
    use super::*;

    fn project_resolution() -> Resolution {
        Resolution::resolved(
            Mode::Project,
            Scope {
                kind: ScopeKind::Project,
                target: Some("relay".into()),
            },
            "focused project",
        )
    }

    fn sign_in(state: &mut AppState, principal_id: &str) {
        assert!(state.set_principal_trusted(Some(principal_id.into())));
    }

    #[test]
    fn navigation_draft_and_selection_never_emit_effects() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        assert!(state
            .reduce(Event::SetDraft("inspect status".into()))
            .is_empty());
        assert!(state
            .reduce(Event::Select {
                mode: Mode::Project,
                selection: Some("task:7".into())
            })
            .is_empty());
        assert!(state.reduce(Event::SetMode(Mode::Agentic)).is_empty());
        assert_eq!(state.draft, "inspect status");
        assert_eq!(state.selections[&Mode::Project], "task:7");
    }

    #[test]
    fn submit_captures_original_resolution_and_switch_does_not_retarget() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        state.reduce(Event::SetDraft("raise priority".into()));
        let effects = state.reduce(Event::Submit {
            request_id: "r1".into(),
            resolution: project_resolution(),
        });
        assert_eq!(
            effects,
            vec![Effect::Submit(Request {
                id: "r1".into(),
                principal_id: "alice".into(),
                session_generation: 1,
                draft: "raise priority".into(),
                resolution: project_resolution()
            })]
        );
        state.reduce(Event::SetMode(Mode::Setup));
        assert_eq!(state.pending["r1"].resolution, project_resolution());
        assert!(state
            .reduce(Event::Submit {
                request_id: "r1".into(),
                resolution: project_resolution()
            })
            .is_empty());
    }

    #[test]
    fn ambiguous_auto_and_unresolved_scope_cannot_dispatch() {
        let mut state = AppState::default();
        let resolution = Resolution::unresolved("multiple targets", "choose one target");
        assert!(!resolution.can_dispatch());
        assert!(state
            .reduce(Event::Submit {
                request_id: "r1".into(),
                resolution
            })
            .is_empty());
        assert!(state.pending.is_empty());
    }

    #[test]
    fn typed_outcomes_close_only_the_matching_pending_request() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        let effect = state.reduce(Event::Submit {
            request_id: "r1".into(),
            resolution: project_resolution(),
        });
        let Effect::Submit(request) = effect.into_iter().next().unwrap();
        let mut wrong_request = request.clone();
        wrong_request.id = "unknown".into();
        state.resolve_trusted(
            &wrong_request,
            Outcome::Completed {
                receipt_id: "x".into(),
            },
        );
        assert!(state.pending.contains_key("r1"));
        let mut wrong_principal = request.clone();
        wrong_principal.principal_id = "mallory".into();
        state.resolve_trusted(
            &wrong_principal,
            Outcome::Completed {
                receipt_id: "forged-principal".into(),
            },
        );
        let mut wrong_generation = request.clone();
        wrong_generation.session_generation += 1;
        state.resolve_trusted(
            &wrong_generation,
            Outcome::Completed {
                receipt_id: "forged-generation".into(),
            },
        );
        assert!(state.pending.contains_key("r1"));
        state.resolve_trusted(
            &request,
            Outcome::ReviewRequired {
                review_id: "review-1".into(),
            },
        );
        assert!(!state.pending.contains_key("r1"));
        assert_eq!(
            state.outcomes["r1"],
            Outcome::ReviewRequired {
                review_id: "review-1".into()
            }
        );
    }

    #[test]
    fn widget_hints_are_non_authoritative() {
        let mut state = AppState::default();
        let before = state.clone();
        state.accept_hint(WidgetHint::SuggestedLabel("run arbitrary command".into()));
        assert_eq!(state, before);
    }

    fn candidate(mode: Mode, kind: ScopeKind, target: &str, action: &str) -> AutoCandidate {
        AutoCandidate {
            mode,
            scope: Scope {
                kind,
                target: Some(target.into()),
            },
            action: action.into(),
            rationale: format!("target from {target}"),
            authorized: true,
            ambiguity: None,
        }
    }

    #[test]
    fn auto_uses_documented_precedence_and_explains_action() {
        let explicit = candidate(Mode::Project, ScopeKind::Task, "task:7", "set_priority");
        let focus = candidate(Mode::Agentic, ScopeKind::Task, "task:3", "run");
        let resolution = resolve_auto(AutoContext {
            explicit_request: Some(explicit),
            focused_object: Some(focus),
            ..AutoContext::default()
        });
        assert!(resolution.can_dispatch());
        assert_eq!(resolution.mode, Mode::Project);
        assert_eq!(resolution.scope.target.as_deref(), Some("task:7"));
        assert_eq!(resolution.action.as_deref(), Some("set_priority"));
        assert_eq!(resolution.rationale, "target from task:7");
    }

    #[test]
    fn auto_stops_on_ambiguous_or_unauthorized_higher_priority_target() {
        let mut explicit = candidate(Mode::Project, ScopeKind::Task, "task:7", "set_priority");
        explicit.ambiguity = Some("choose one task".into());
        let fallback = candidate(Mode::Project, ScopeKind::Project, "relay", "overview");
        let ambiguous = resolve_auto(AutoContext {
            explicit_request: Some(explicit),
            active_project_or_session: Some(fallback.clone()),
            ..AutoContext::default()
        });
        assert!(!ambiguous.can_dispatch());
        assert_eq!(ambiguous.ambiguity.as_deref(), Some("choose one task"));

        let mut denied = candidate(Mode::Project, ScopeKind::Task, "task:7", "set_priority");
        denied.authorized = false;
        let unauthorized = resolve_auto(AutoContext {
            explicit_request: Some(denied),
            active_project_or_session: Some(fallback),
            ..AutoContext::default()
        });
        assert!(!unauthorized.can_dispatch());
        assert!(unauthorized
            .ambiguity
            .as_deref()
            .unwrap()
            .contains("unauthorized"));
    }

    #[test]
    fn sign_out_clears_state_and_late_response_cannot_match_reused_request_id() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        state.reduce(Event::SetDraft("private draft".into()));
        state.reduce(Event::Select {
            mode: Mode::Project,
            selection: Some("project:alice-private".into()),
        });
        let old_effect = state.reduce(Event::Submit {
            request_id: "request-1".into(),
            resolution: project_resolution(),
        });
        let Effect::Submit(old_request) = old_effect.into_iter().next().unwrap();

        assert!(state.set_principal_trusted(None));
        assert!(state.principal_id.is_none());
        assert!(state.draft.is_empty());
        assert!(state.selections.is_empty());
        assert!(state.pending.is_empty());
        assert!(state.outcomes.is_empty());
        assert_eq!(state.mode, Mode::Auto);

        sign_in(&mut state, "alice");
        let new_effect = state.reduce(Event::Submit {
            request_id: "request-1".into(),
            resolution: project_resolution(),
        });
        assert_eq!(state.pending["request-1"].session_generation, 3);
        state.resolve_trusted(
            &old_request,
            Outcome::Completed {
                receipt_id: "stale".into(),
            },
        );
        assert!(state.outcomes.is_empty());
        assert!(state.pending.contains_key("request-1"));
        let Effect::Submit(new_request) = new_effect.into_iter().next().unwrap();
        state.resolve_trusted(
            &new_request,
            Outcome::Completed {
                receipt_id: "current".into(),
            },
        );
        assert_eq!(
            state.outcomes["request-1"],
            Outcome::Completed {
                receipt_id: "current".into()
            }
        );
    }

    #[test]
    fn unauthenticated_edits_are_discarded_and_submit_is_blocked() {
        let mut state = AppState::default();
        state.reduce(Event::SetDraft("private offline text".into()));
        state.reduce(Event::Select {
            mode: Mode::Project,
            selection: Some("private project".into()),
        });
        assert!(state.draft.is_empty());
        assert!(state.selections.is_empty());
        assert!(state
            .reduce(Event::Submit {
                request_id: "request-1".into(),
                resolution: project_resolution(),
            })
            .is_empty());
        sign_in(&mut state, "bob");
        assert!(state.draft.is_empty());
        assert!(state.selections.is_empty());
    }

    #[test]
    fn generation_exhaustion_fails_closed() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        state.session_generation = u64::MAX;
        assert!(!state.set_principal_trusted(Some("bob".into())));
        assert!(state.principal_id.is_none());
        assert_eq!(state.session_generation, u64::MAX);
        assert!(state
            .reduce(Event::Submit {
                request_id: "request-1".into(),
                resolution: project_resolution(),
            })
            .is_empty());
    }
}
