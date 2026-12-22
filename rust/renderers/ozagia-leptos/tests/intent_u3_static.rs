//! U3 static Leptos rendering is a read-only realization of shared Widget IR.
use ozagia_interaction::AppState;
use ozagia_leptos::render;

#[test]
fn intent_u3_static_dom_exposes_status_without_confirmation_control() {
    let html = render(&AppState::default().snapshot(None));
    for text in ["Ozagia interaction status", "Modes", "Draft", "Pending requests", "Reviews", "Outcomes"] {
        assert!(html.contains(text), "missing {text}");
    }
    assert!(!html.contains("Confirm decision"));
}
