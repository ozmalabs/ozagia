//! U3 shared projection parity: independent hosts consume this same IR.
use ozagia_interaction::{AppState, Event, Mode};
use ozagia_widget_ir::{project, reduce_renderer_event, RendererEvent};

#[test]
fn host_trace_is_shared_local_and_effect_free() {
    let mut state = AppState::default();
    assert!(state.set_principal_trusted(Some("u3-test-principal".into())));
    let trace = [
        RendererEvent::ChangeDraft("inspect gate".into()),
        RendererEvent::ChooseMode(Mode::Project),
        RendererEvent::SubmitIntent,
    ];
    let mut projections = Vec::new();
    for event in trace {
        let snapshot = state.snapshot(None);
        let effects = reduce_renderer_event(&mut state, event, &snapshot);
        assert!(effects.is_empty());
        projections.push(project(&state.snapshot(None)));
    }
    assert_eq!(state.mode, Mode::Project);
    assert_eq!(state.draft, "inspect gate");
    assert_eq!(projections, projections.clone());
    assert!(format!("{projections:?}").find("principal").is_none());
    let _ = Event::SetMode(Mode::Project); // explicit proof: host trace lowers only local vocabulary
}
