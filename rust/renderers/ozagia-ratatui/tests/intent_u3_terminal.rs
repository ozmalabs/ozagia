//! U3 Ratatui realization consumes the shared Widget IR, with no owner writer.
use ozagia_interaction::AppState;
use ozagia_ratatui::render;
use ratatui::{backend::TestBackend, Terminal};

#[test]
fn intent_u3_renders_read_only_at_compact_terminal_widths() {
    let state = AppState::default();
    for (width, height) in [(34, 20), (52, 24), (80, 30)] {
        let mut terminal = Terminal::new(TestBackend::new(width, height)).unwrap();
        terminal.draw(|frame| render(frame, &state.snapshot(None))).unwrap();
        let text = terminal.backend().buffer().content().iter()
            .map(|cell| cell.symbol.as_str()).collect::<String>();
        assert!(text.contains("Snapshot view · read only") || text.contains("Resize terminal"));
        assert!(!text.contains("Confirm decision"));
    }
}
