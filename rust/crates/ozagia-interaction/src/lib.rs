//! Framework independent interaction state for the O2 Rust migration pilot.
//!
//! This crate stores local UI state and emits a typed request only after an
//! explicit submit event. It has no renderer, network, filesystem, or model
//! dependencies. A host must still authorize and validate every request.

use std::collections::BTreeMap;

pub mod cli;

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub enum Mode {
    Setup,
    Project,
    Agentic,
    Auto,
}

impl Mode {
    pub const ALL: [Self; 4] = [Self::Setup, Self::Project, Self::Agentic, Self::Auto];

    /// Stable value for preferences, CLI arguments, and view bindings.
    pub const fn key(self) -> &'static str {
        match self {
            Self::Setup => "setup",
            Self::Project => "project",
            Self::Agentic => "agentic",
            Self::Auto => "auto",
        }
    }

    /// Full user-facing name shared by terminal, web, and widget presenters.
    pub const fn label(self) -> &'static str {
        match self {
            Self::Setup => "Ozagia management",
            Self::Project => "Project management",
            Self::Agentic => "Agentic",
            Self::Auto => "Auto",
        }
    }

    pub const fn compact_label(self) -> &'static str {
        match self {
            Self::Setup => "Setup",
            Self::Project => "Project",
            Self::Agentic => "Agentic",
            Self::Auto => "Auto",
        }
    }

    pub fn parse_key(value: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|mode| mode.key() == value)
    }

    pub const fn next(self) -> Self {
        match self {
            Self::Setup => Self::Project,
            Self::Project => Self::Agentic,
            Self::Agentic => Self::Auto,
            Self::Auto => Self::Setup,
        }
    }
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

/// Framework-neutral mode header model. Renderers consume the same selected
/// mode, resolved mode, scope, action, reason, and ambiguity values.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ModeSummary {
    pub selected: Mode,
    pub effective: Mode,
    pub scope: Scope,
    pub action: Option<String>,
    pub rationale: String,
    pub ambiguity: Option<String>,
}

impl ModeSummary {
    pub fn from_resolution(selected: Mode, resolution: &Resolution) -> Self {
        Self {
            selected,
            effective: resolution.mode,
            scope: resolution.scope.clone(),
            action: resolution.action.clone(),
            rationale: resolution.rationale.clone(),
            ambiguity: resolution.ambiguity.clone(),
        }
    }

    pub fn headline(&self) -> String {
        if self.ambiguity.is_some() {
            format!("{} · unresolved", self.selected.label())
        } else if self.selected == Mode::Auto {
            format!("Auto → {}", self.effective.label())
        } else if self.selected != self.effective {
            format!("{} → {}", self.selected.label(), self.effective.label())
        } else {
            self.selected.label().to_owned()
        }
    }

    /// Complete explanation text for a mode header or confirmation prompt.
    /// It always includes scope, target, action, rationale, and ambiguity.
    pub fn explanation_text(&self) -> String {
        let scope = match self.scope.kind {
            ScopeKind::Host => "host",
            ScopeKind::Project => "project",
            ScopeKind::Task => "task",
            ScopeKind::Unresolved => "unresolved scope",
        };
        let target = self
            .scope
            .target
            .as_deref()
            .map(|target| format!(" · target {target}"))
            .unwrap_or_default();
        let action = self.action.as_deref().unwrap_or("unresolved");
        let ambiguity = self
            .ambiguity
            .as_deref()
            .map(|reason| format!(" · ambiguity {reason}"))
            .unwrap_or_else(|| " · ambiguity none".to_owned());
        format!(
            "{} · scope {}{} · action {} · rationale {}{}",
            self.headline(),
            scope,
            target,
            action,
            self.rationale,
            ambiguity
        )
    }

    /// Explicit mode conflicts must be resolved by the user. Auto proposals
    /// are explained and still require the normal task preview before effects.
    pub fn requires_mode_confirmation(&self) -> bool {
        self.ambiguity.is_some() || (self.selected != Mode::Auto && self.selected != self.effective)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ModeChoice {
    pub mode: Mode,
    pub key: &'static str,
    pub label: &'static str,
    pub compact_label: &'static str,
}

impl ModeChoice {
    pub const fn new(mode: Mode) -> Self {
        Self {
            mode,
            key: mode.key(),
            label: mode.label(),
            compact_label: mode.compact_label(),
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PendingRequestView {
    pub id: String,
    pub resolution: Resolution,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PendingReviewView {
    pub review_id: String,
    pub request_id: String,
    pub resolution: Resolution,
    pub revision: String,
    pub status: ReviewStatus,
}

/// Redacted, renderer-neutral state projection. It deliberately excludes the
/// authenticated principal and session generations; renderers get the same
/// records and mode metadata without receiving authority-bearing identity.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct InteractionSnapshot {
    pub mode_choices: [ModeChoice; 4],
    pub selected_mode: Mode,
    pub mode_summary: Option<ModeSummary>,
    pub draft: String,
    pub selections: BTreeMap<Mode, String>,
    pub pending: Vec<PendingRequestView>,
    pub reviews: Vec<PendingReviewView>,
    pub outcomes: BTreeMap<String, Outcome>,
}

/// The SDK application draft's declared local state slots. This adapter is
/// deliberately opt-in and carries no service task, principal, or session data.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ApplicationLocalState {
    pub mode: String,
    pub draft: String,
    pub selected_project: Option<String>,
    pub selected_run: Option<String>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum LocalSlotType {
    Mode,
    String,
    NullableString,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct LocalSlotDeclaration {
    pub name: &'static str,
    pub locally_owned: bool,
    pub value_type: LocalSlotType,
}

pub const APPLICATION_LOCAL_SLOTS: [LocalSlotDeclaration; 4] = [
    LocalSlotDeclaration {
        name: "mode",
        locally_owned: true,
        value_type: LocalSlotType::Mode,
    },
    LocalSlotDeclaration {
        name: "draft",
        locally_owned: true,
        value_type: LocalSlotType::String,
    },
    LocalSlotDeclaration {
        name: "selectedProject",
        locally_owned: true,
        value_type: LocalSlotType::NullableString,
    },
    LocalSlotDeclaration {
        name: "selectedRun",
        locally_owned: true,
        value_type: LocalSlotType::NullableString,
    },
];

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum AdapterError {
    MissingSlot(&'static str),
    DuplicateSlot(&'static str),
    UnexpectedSlot(String),
    WrongOwner(&'static str),
    WrongType(&'static str),
    InvalidMode(String),
}

/// Validate SDK supplied slot declarations and project the shared snapshot
/// into precisely those local fields. The caller supplies schema facts so the
/// SDK remains optional and untrusted declarations cannot widen the mapping.
pub fn application_local_state(
    snapshot: &InteractionSnapshot,
    selected_project: Option<String>,
    selected_run: Option<String>,
    declarations: &[LocalSlotDeclaration],
) -> Result<ApplicationLocalState, AdapterError> {
    for declaration in declarations {
        if !APPLICATION_LOCAL_SLOTS
            .iter()
            .any(|slot| slot.name == declaration.name)
        {
            return Err(AdapterError::UnexpectedSlot(declaration.name.to_owned()));
        }
        if declarations
            .iter()
            .filter(|slot| slot.name == declaration.name)
            .count()
            != 1
        {
            return Err(AdapterError::DuplicateSlot(declaration.name));
        }
    }
    for expected in APPLICATION_LOCAL_SLOTS {
        let actual = declarations
            .iter()
            .find(|slot| slot.name == expected.name)
            .ok_or(AdapterError::MissingSlot(expected.name))?;
        if !actual.locally_owned {
            return Err(AdapterError::WrongOwner(expected.name));
        }
        if actual.value_type != expected.value_type {
            return Err(AdapterError::WrongType(expected.name));
        }
    }
    let mode = snapshot.selected_mode.key().to_owned();
    if !["auto", "setup", "project", "agentic"].contains(&mode.as_str()) {
        return Err(AdapterError::InvalidMode(mode));
    }
    Ok(ApplicationLocalState {
        mode,
        draft: snapshot.draft.clone(),
        selected_project,
        selected_run,
    })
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
    ReviewRequired { review_id: String, revision: String },
    Completed { receipt_id: String },
    Failed { message: String },
    Cancelled,
    Stale { current_revision: Option<String> },
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum ReviewStatus {
    Ready,
    NeedsRevalidation,
    Checking { attempt_id: u64 },
    Stale { current_revision: Option<String> },
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PendingReview {
    pub review_id: String,
    pub request_id: String,
    pub resolution: Resolution,
    pub revision: String,
    pub status: ReviewStatus,
    principal_id: String,
    session_generation: u64,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReviewValidationRequest {
    pub attempt_id: u64,
    scope_generation: u64,
    pub review_id: String,
    pub request_id: String,
    pub resolution: Resolution,
    pub revision: String,
    principal_id: String,
    session_generation: u64,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum ReviewValidationResult {
    Current { revision: String },
    Stale { current_revision: Option<String> },
    Unavailable,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PendingRequest {
    pub id: String,
    principal_id: String,
    session_generation: u64,
    selection_snapshot: Option<String>,
    scope_generation: u64,
    /// Captured at submission. Changing the current mode never retargets it.
    pub resolution: Resolution,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Request {
    pub id: String,
    principal_id: String,
    session_generation: u64,
    selection_snapshot: Option<String>,
    scope_generation: u64,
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
    RevalidateReview {
        review_id: String,
    },
    Submit {
        request_id: String,
        resolution: Resolution,
    },
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Effect {
    Submit(Request),
    RevalidateReview(ReviewValidationRequest),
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
    scope_generation: u64,
    validation_sequence: u64,
    pub mode: Mode,
    pub draft: String,
    pub selections: BTreeMap<Mode, String>,
    pub pending: BTreeMap<String, PendingRequest>,
    pub reviews: BTreeMap<String, PendingReview>,
    pub outcomes: BTreeMap<String, Outcome>,
}

impl Default for AppState {
    fn default() -> Self {
        Self {
            principal_id: None,
            session_generation: 0,
            scope_generation: 0,
            validation_sequence: 0,
            mode: Mode::Auto,
            draft: String::new(),
            selections: BTreeMap::new(),
            pending: BTreeMap::new(),
            reviews: BTreeMap::new(),
            outcomes: BTreeMap::new(),
        }
    }
}

impl AppState {
    /// Apply a local event. Only explicit `Submit` can emit an effect.
    pub fn reduce(&mut self, event: Event) -> Vec<Effect> {
        match event {
            Event::SetMode(mode) => {
                if mode != self.mode {
                    if !self.advance_scope_generation() {
                        return Vec::new();
                    }
                    self.invalidate_reviews();
                    self.mode = mode;
                }
            }
            Event::SetDraft(draft) => {
                if self.principal_id.is_some() {
                    self.draft = draft;
                }
            }
            Event::Select { mode, selection } => {
                if self.principal_id.is_some() {
                    if let Some(selection) = selection {
                        let changed = self.selections.get(&mode) != Some(&selection);
                        self.selections.insert(mode, selection);
                        if changed {
                            if !self.advance_scope_generation() {
                                return Vec::new();
                            }
                            self.invalidate_reviews();
                        }
                    } else {
                        let changed = self.selections.remove(&mode).is_some();
                        if changed {
                            if !self.advance_scope_generation() {
                                return Vec::new();
                            }
                            self.invalidate_reviews();
                        }
                    }
                }
            }
            Event::RevalidateReview { review_id } => {
                let Some(review) = self.reviews.get_mut(&review_id) else {
                    return Vec::new();
                };
                if review.resolution.mode != self.mode
                    || review.status != ReviewStatus::NeedsRevalidation
                    || self.principal_id.as_deref() != Some(review.principal_id.as_str())
                    || self.session_generation != review.session_generation
                {
                    return Vec::new();
                }
                let Some(attempt_id) = self.validation_sequence.checked_add(1) else {
                    return Vec::new();
                };
                self.validation_sequence = attempt_id;
                review.status = ReviewStatus::Checking { attempt_id };
                let request = ReviewValidationRequest {
                    attempt_id,
                    scope_generation: self.scope_generation,
                    review_id: review.review_id.clone(),
                    request_id: review.request_id.clone(),
                    resolution: review.resolution.clone(),
                    revision: review.revision.clone(),
                    principal_id: review.principal_id.clone(),
                    session_generation: review.session_generation,
                };
                return vec![Effect::RevalidateReview(request)];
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
                    selection_snapshot: self.selections.get(&resolution.mode).cloned(),
                    scope_generation: self.scope_generation,
                    draft: self.draft.clone(),
                    resolution: resolution.clone(),
                };
                self.pending.insert(
                    request_id.clone(),
                    PendingRequest {
                        id: request_id,
                        principal_id: self.principal_id.clone().unwrap(),
                        session_generation: self.session_generation,
                        selection_snapshot: self.selections.get(&resolution.mode).cloned(),
                        scope_generation: self.scope_generation,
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
        self.reviews.clear();
        self.outcomes.clear();
    }

    fn invalidate_reviews(&mut self) {
        for review in self.reviews.values_mut() {
            review.status = ReviewStatus::NeedsRevalidation;
        }
    }

    fn advance_scope_generation(&mut self) -> bool {
        let Some(next_generation) = self.scope_generation.checked_add(1) else {
            self.clear_principal_state();
            return false;
        };
        self.scope_generation = next_generation;
        true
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
        self.scope_generation = 0;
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
                && pending.selection_snapshot == request.selection_snapshot
                && pending.scope_generation == request.scope_generation
                && pending.resolution == request.resolution
                && self.principal_id.as_deref() == Some(request.principal_id.as_str())
                && self.session_generation == request.session_generation
        });
        if matches_current_session {
            self.pending.remove(&request.id);
            if let Outcome::ReviewRequired {
                review_id,
                revision,
            } = &outcome
            {
                let status = if self.scope_generation == request.scope_generation
                    && self.mode == request.resolution.mode
                    && self.selections.get(&request.resolution.mode)
                        == request.selection_snapshot.as_ref()
                {
                    ReviewStatus::Ready
                } else {
                    ReviewStatus::NeedsRevalidation
                };
                self.reviews.insert(
                    review_id.clone(),
                    PendingReview {
                        review_id: review_id.clone(),
                        request_id: request.id.clone(),
                        resolution: request.resolution.clone(),
                        revision: revision.clone(),
                        status,
                        principal_id: request.principal_id.clone(),
                        session_generation: request.session_generation,
                    },
                );
            }
            self.outcomes.insert(request.id.clone(), outcome);
        }
    }

    /// Apply a revalidation reply from the trusted service adapter. A reply
    /// from a different mode, principal, generation, or prior checking cycle
    /// is ignored. A changed revision remains blocked as stale.
    pub fn resolve_review_trusted(
        &mut self,
        request: &ReviewValidationRequest,
        result: ReviewValidationResult,
    ) {
        let Some(review) = self.reviews.get_mut(&request.review_id) else {
            return;
        };
        let matches = review.status
            == ReviewStatus::Checking {
                attempt_id: request.attempt_id,
            }
            && review.request_id == request.request_id
            && review.resolution == request.resolution
            && review.revision == request.revision
            && review.principal_id == request.principal_id
            && review.session_generation == request.session_generation
            && self.scope_generation == request.scope_generation
            && self.mode == review.resolution.mode
            && self.principal_id.as_deref() == Some(request.principal_id.as_str())
            && self.session_generation == request.session_generation;
        if !matches {
            return;
        }
        review.status = match result {
            ReviewValidationResult::Current { revision } if revision == review.revision => {
                ReviewStatus::Ready
            }
            ReviewValidationResult::Current { revision } => ReviewStatus::Stale {
                current_revision: Some(revision),
            },
            ReviewValidationResult::Stale { current_revision } => {
                ReviewStatus::Stale { current_revision }
            }
            ReviewValidationResult::Unavailable => ReviewStatus::NeedsRevalidation,
        };
    }

    /// Hints are presentation-only. This method deliberately returns no state
    /// transition or effect, even when a hint contains command-like text.
    pub fn accept_hint(&mut self, _hint: WidgetHint) {}

    /// Build the common read-only view consumed by web, terminal, and CLI
    /// renderers. Creating a snapshot never emits an effect or changes state.
    pub fn snapshot(&self, resolution: Option<&Resolution>) -> InteractionSnapshot {
        InteractionSnapshot {
            mode_choices: Mode::ALL.map(ModeChoice::new),
            selected_mode: self.mode,
            mode_summary: resolution.map(|value| ModeSummary::from_resolution(self.mode, value)),
            draft: self.draft.clone(),
            selections: self.selections.clone(),
            pending: self
                .pending
                .values()
                .map(|request| PendingRequestView {
                    id: request.id.clone(),
                    resolution: request.resolution.clone(),
                })
                .collect(),
            reviews: self
                .reviews
                .values()
                .map(|review| PendingReviewView {
                    review_id: review.review_id.clone(),
                    request_id: review.request_id.clone(),
                    resolution: review.resolution.clone(),
                    revision: review.revision.clone(),
                    status: review.status.clone(),
                })
                .collect(),
            outcomes: self.outcomes.clone(),
        }
    }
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

    #[test]
    fn sdk_application_fixture_maps_only_declared_local_state() {
        let fixture = include_str!("../fixtures/ozagia-application.json");
        let fingerprint = fixture.bytes().fold(0xcbf29ce484222325_u64, |hash, byte| {
            (hash ^ u64::from(byte)).wrapping_mul(0x100000001b3)
        });
        assert_eq!(fingerprint, 0xacc0b58ca6e153b0);
        for declaration in APPLICATION_LOCAL_SLOTS {
            assert!(fixture.contains(&format!("\"{}\":{{\"owner\":\"local\"", declaration.name)));
        }
        assert!(fixture.contains("\"draft\":{\"owner\":\"local\",\"value\":{\"type\":\"string\"}}"));
        assert!(fixture.contains(
            "\"selectedProject\":{\"owner\":\"local\",\"value\":{\"type\":[\"string\",\"null\"]}}"
        ));
        assert!(fixture.contains(
            "\"selectedRun\":{\"owner\":\"local\",\"value\":{\"type\":[\"string\",\"null\"]}}"
        ));
        assert!(fixture.contains("\"enum\":[\"auto\",\"setup\",\"project\",\"agentic\"]"));
        let state = AppState::default();
        let mapped = application_local_state(
            &state.snapshot(None),
            Some("p1".into()),
            None,
            &APPLICATION_LOCAL_SLOTS,
        )
        .unwrap();
        assert_eq!(mapped.mode, "auto");
        assert_eq!(mapped.draft, "");
        assert_eq!(mapped.selected_project.as_deref(), Some("p1"));
        assert_eq!(mapped.selected_run, None);
    }

    #[test]
    fn sdk_adapter_rejects_missing_remote_or_mistyped_slots() {
        let state = AppState::default();
        let snapshot = state.snapshot(None);
        assert_eq!(
            application_local_state(&snapshot, None, None, &APPLICATION_LOCAL_SLOTS[..3]),
            Err(AdapterError::MissingSlot("selectedRun"))
        );
        let mut declarations = APPLICATION_LOCAL_SLOTS;
        declarations[0].locally_owned = false;
        assert_eq!(
            application_local_state(&snapshot, None, None, &declarations),
            Err(AdapterError::WrongOwner("mode"))
        );
        declarations[0] = APPLICATION_LOCAL_SLOTS[0];
        declarations[0].value_type = LocalSlotType::String;
        assert_eq!(
            application_local_state(&snapshot, None, None, &declarations),
            Err(AdapterError::WrongType("mode"))
        );
        let declarations = [
            APPLICATION_LOCAL_SLOTS[0],
            APPLICATION_LOCAL_SLOTS[0],
            APPLICATION_LOCAL_SLOTS[1],
            APPLICATION_LOCAL_SLOTS[2],
            APPLICATION_LOCAL_SLOTS[3],
        ];
        assert_eq!(
            application_local_state(&snapshot, None, None, &declarations),
            Err(AdapterError::DuplicateSlot("mode"))
        );
        let declarations = [
            APPLICATION_LOCAL_SLOTS[0],
            APPLICATION_LOCAL_SLOTS[1],
            APPLICATION_LOCAL_SLOTS[2],
            APPLICATION_LOCAL_SLOTS[3],
            LocalSlotDeclaration {
                name: "unexpected",
                locally_owned: true,
                value_type: LocalSlotType::String,
            },
        ];
        assert_eq!(
            application_local_state(&snapshot, None, None, &declarations),
            Err(AdapterError::UnexpectedSlot("unexpected".into()))
        );
    }

    #[test]
    fn mode_keys_labels_and_cycle_share_one_contract() {
        let expected = [
            (Mode::Setup, "setup", "Ozagia management", "Setup"),
            (Mode::Project, "project", "Project management", "Project"),
            (Mode::Agentic, "agentic", "Agentic", "Agentic"),
            (Mode::Auto, "auto", "Auto", "Auto"),
        ];
        for (mode, key, label, compact) in expected {
            assert_eq!(mode.key(), key);
            assert_eq!(mode.label(), label);
            assert_eq!(mode.compact_label(), compact);
            assert_eq!(Mode::parse_key(key), Some(mode));
        }
        assert_eq!(Mode::parse_key("unknown"), None);
        assert_eq!(
            Mode::ALL.map(Mode::next),
            [Mode::Project, Mode::Agentic, Mode::Auto, Mode::Setup,]
        );
    }

    #[test]
    fn mode_summary_presents_auto_resolution_without_losing_scope_or_reason() {
        let resolution = Resolution::for_action(
            Mode::Project,
            Scope {
                kind: ScopeKind::Task,
                target: Some("task:7".into()),
            },
            "set_priority",
            "explicit task target",
        );
        let summary = ModeSummary::from_resolution(Mode::Auto, &resolution);
        assert_eq!(summary.headline(), "Auto → Project management");
        assert_eq!(summary.scope.target.as_deref(), Some("task:7"));
        assert_eq!(summary.action.as_deref(), Some("set_priority"));
        assert_eq!(summary.rationale, "explicit task target");
        assert_eq!(summary.ambiguity, None);
        assert!(!summary.requires_mode_confirmation());
        let explanation = summary.explanation_text();
        for part in [
            "Auto → Project management",
            "scope task",
            "target task:7",
            "action set_priority",
            "rationale explicit task target",
            "ambiguity none",
        ] {
            assert!(
                explanation.contains(part),
                "missing {part} from {explanation}"
            );
        }

        let unresolved = Resolution::unresolved("multiple targets", "choose one");
        let unresolved_summary = ModeSummary::from_resolution(Mode::Auto, &unresolved);
        assert_eq!(unresolved_summary.headline(), "Auto · unresolved");
        assert!(unresolved_summary.requires_mode_confirmation());
        assert!(unresolved_summary
            .explanation_text()
            .contains("ambiguity choose one"));

        let conflict = ModeSummary::from_resolution(
            Mode::Project,
            &Resolution::resolved(
                Mode::Setup,
                Scope {
                    kind: ScopeKind::Host,
                    target: Some("host".into()),
                },
                "request targets host setup",
            ),
        );
        assert_eq!(
            conflict.headline(),
            "Project management → Ozagia management"
        );
        assert!(conflict.requires_mode_confirmation());
    }

    #[test]
    fn renderer_snapshot_is_deterministic_redacted_and_effect_free() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        state.reduce(Event::SetMode(Mode::Project));
        state.reduce(Event::SetDraft("unsent text".into()));
        let effects = state.reduce(Event::Submit {
            request_id: "request-1".into(),
            resolution: project_resolution(),
        });
        let Effect::Submit(request) = effects.into_iter().next().unwrap() else {
            panic!("expected submission effect")
        };
        let before = state.clone();
        let first = state.snapshot(Some(&request.resolution));
        let second = state.snapshot(Some(&request.resolution));
        assert_eq!(first, second);
        assert_eq!(state, before);
        assert_eq!(first.selected_mode, Mode::Project);
        assert_eq!(
            first.mode_choices.map(|choice| choice.key),
            ["setup", "project", "agentic", "auto"]
        );
        assert_eq!(first.draft, "unsent text");
        assert_eq!(first.pending.len(), 1);
        assert!(first.reviews.is_empty());
        assert_eq!(first.mode_summary.unwrap().headline(), "Project management");

        state.resolve_trusted(
            &request,
            Outcome::ReviewRequired {
                review_id: "review-1".into(),
                revision: "rev-3".into(),
            },
        );
        let review_snapshot = state.snapshot(None);
        assert!(review_snapshot.pending.is_empty());
        assert_eq!(review_snapshot.reviews.len(), 1);
        assert_eq!(review_snapshot.reviews[0].revision, "rev-3");
        assert!(review_snapshot.mode_summary.is_none());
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
                selection_snapshot: None,
                scope_generation: 0,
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
        let Effect::Submit(request) = effect.into_iter().next().unwrap() else {
            panic!("expected submission effect")
        };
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
                revision: "rev-1".into(),
            },
        );
        assert!(!state.pending.contains_key("r1"));
        assert_eq!(
            state.outcomes["r1"],
            Outcome::ReviewRequired {
                review_id: "review-1".into(),
                revision: "rev-1".into()
            }
        );
    }

    #[test]
    fn pending_review_keeps_scope_and_requires_explicit_revalidation_on_return() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        assert!(state.reduce(Event::SetMode(Mode::Project)).is_empty());
        let effects = state.reduce(Event::Submit {
            request_id: "request-1".into(),
            resolution: project_resolution(),
        });
        let Effect::Submit(request) = effects.into_iter().next().unwrap() else {
            panic!("expected submission effect")
        };
        state.resolve_trusted(
            &request,
            Outcome::ReviewRequired {
                review_id: "review-1".into(),
                revision: "rev-7".into(),
            },
        );
        let original_scope = state.reviews["review-1"].resolution.clone();
        assert_eq!(state.reviews["review-1"].status, ReviewStatus::Ready);

        assert!(state.reduce(Event::SetMode(Mode::Setup)).is_empty());
        assert_eq!(
            state.reviews["review-1"].status,
            ReviewStatus::NeedsRevalidation
        );
        assert!(state.reduce(Event::SetMode(Mode::Project)).is_empty());
        assert_eq!(state.reviews["review-1"].resolution, original_scope);

        state.reduce(Event::Select {
            mode: Mode::Project,
            selection: Some("task:another".into()),
        });
        assert_eq!(state.reviews["review-1"].resolution, original_scope);
        assert_eq!(
            state.reviews["review-1"].status,
            ReviewStatus::NeedsRevalidation
        );

        let effects = state.reduce(Event::RevalidateReview {
            review_id: "review-1".into(),
        });
        let Effect::RevalidateReview(validation) = effects.into_iter().next().unwrap() else {
            panic!("expected a read-only revalidation effect")
        };
        assert_eq!(validation.revision, "rev-7");
        assert_eq!(validation.resolution, original_scope);
        assert_eq!(
            state.reviews["review-1"].status,
            ReviewStatus::Checking {
                attempt_id: validation.attempt_id
            }
        );
        state.reduce(Event::SetMode(Mode::Setup));
        state.reduce(Event::SetMode(Mode::Project));
        let second_effects = state.reduce(Event::RevalidateReview {
            review_id: "review-1".into(),
        });
        let Effect::RevalidateReview(second_validation) =
            second_effects.into_iter().next().unwrap()
        else {
            panic!("expected a second read-only revalidation effect")
        };
        state.resolve_review_trusted(
            &validation,
            ReviewValidationResult::Current {
                revision: "rev-7".into(),
            },
        );
        assert_eq!(
            state.reviews["review-1"].status,
            ReviewStatus::Checking {
                attempt_id: second_validation.attempt_id
            }
        );
        state.resolve_review_trusted(
            &second_validation,
            ReviewValidationResult::Current {
                revision: "rev-7".into(),
            },
        );
        assert_eq!(state.reviews["review-1"].status, ReviewStatus::Ready);
    }

    #[test]
    fn changed_review_revision_stays_stale() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        state.reduce(Event::SetMode(Mode::Project));
        let effects = state.reduce(Event::Submit {
            request_id: "request-1".into(),
            resolution: project_resolution(),
        });
        let Effect::Submit(request) = effects.into_iter().next().unwrap() else {
            panic!("expected submission effect")
        };
        state.resolve_trusted(
            &request,
            Outcome::ReviewRequired {
                review_id: "review-1".into(),
                revision: "rev-7".into(),
            },
        );
        state.reduce(Event::SetMode(Mode::Setup));
        state.reduce(Event::SetMode(Mode::Project));
        let effects = state.reduce(Event::RevalidateReview {
            review_id: "review-1".into(),
        });
        let Effect::RevalidateReview(validation) = effects.into_iter().next().unwrap() else {
            panic!("expected a read-only revalidation effect")
        };
        state.resolve_review_trusted(
            &validation,
            ReviewValidationResult::Current {
                revision: "rev-8".into(),
            },
        );
        assert_eq!(
            state.reviews["review-1"].status,
            ReviewStatus::Stale {
                current_revision: Some("rev-8".into())
            }
        );
    }

    #[test]
    fn review_created_after_scope_change_starts_needing_revalidation() {
        let mut state = AppState::default();
        sign_in(&mut state, "alice");
        state.reduce(Event::SetMode(Mode::Project));
        state.reduce(Event::Select {
            mode: Mode::Project,
            selection: Some("project:relay".into()),
        });
        let effects = state.reduce(Event::Submit {
            request_id: "request-1".into(),
            resolution: project_resolution(),
        });
        let Effect::Submit(request) = effects.into_iter().next().unwrap() else {
            panic!("expected submission effect")
        };

        assert!(state.reduce(Event::SetMode(Mode::Setup)).is_empty());
        assert!(state.reduce(Event::SetMode(Mode::Project)).is_empty());
        state.reduce(Event::Select {
            mode: Mode::Project,
            selection: Some("project:other".into()),
        });
        state.reduce(Event::Select {
            mode: Mode::Project,
            selection: Some("project:relay".into()),
        });
        state.resolve_trusted(
            &request,
            Outcome::ReviewRequired {
                review_id: "review-1".into(),
                revision: "rev-7".into(),
            },
        );
        assert_eq!(state.reviews["review-1"].resolution, project_resolution());
        assert_eq!(
            state.reviews["review-1"].status,
            ReviewStatus::NeedsRevalidation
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
        let Effect::Submit(old_request) = old_effect.into_iter().next().unwrap() else {
            panic!("expected submission effect")
        };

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
        let Effect::Submit(new_request) = new_effect.into_iter().next().unwrap() else {
            panic!("expected submission effect")
        };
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
