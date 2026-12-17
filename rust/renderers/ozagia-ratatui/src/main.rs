//! Minimal terminal input loop for the local O2 mode dashboard.
//!
//! The loop has no project context, trusted principal, persistence, or task
//! dispatch. It exists to bind terminal lifecycle and root keyboard input.

use std::{io, io::IsTerminal, process::ExitCode};

use crossterm::{
    event::{self, DisableBracketedPaste, EnableBracketedPaste},
    execute,
    terminal::{disable_raw_mode, enable_raw_mode, EnterAlternateScreen, LeaveAlternateScreen},
};
use ozagia_interaction::AppState;
use ratatui::{backend::CrosstermBackend, Terminal};

use ozagia_ratatui::{handle_root_event, render};

type CTerminal = Terminal<CrosstermBackend<io::Stdout>>;

struct TerminalSession {
    terminal: CTerminal,
}

impl TerminalSession {
    fn enter() -> io::Result<Self> {
        enable_raw_mode()?;
        let mut stdout = io::stdout();
        if let Err(error) = execute!(stdout, EnterAlternateScreen, EnableBracketedPaste) {
            restore_terminal();
            return Err(error);
        }
        let backend = CrosstermBackend::new(stdout);
        let mut terminal = match Terminal::new(backend) {
            Ok(terminal) => terminal,
            Err(error) => {
                restore_terminal();
                return Err(error);
            }
        };
        if let Err(error) = terminal.clear() {
            restore_terminal();
            return Err(error);
        }
        if let Err(error) = terminal.hide_cursor() {
            restore_terminal();
            return Err(error);
        }
        Ok(Self { terminal })
    }
}

impl Drop for TerminalSession {
    fn drop(&mut self) {
        restore_terminal();
    }
}

fn restore_terminal() {
    let _ = disable_raw_mode();
    let _ = execute!(
        io::stdout(),
        DisableBracketedPaste,
        LeaveAlternateScreen,
        crossterm::cursor::Show
    );
}

fn run() -> io::Result<()> {
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        return Err(io::Error::new(
            io::ErrorKind::NotConnected,
            "requires an interactive terminal",
        ));
    }
    let mut session = TerminalSession::enter()?;
    let mut state = AppState::default();
    loop {
        let snapshot = state.snapshot(None);
        session.terminal.draw(|frame| render(frame, &snapshot))?;
        let terminal_event = event::read()?;
        if !handle_root_event(&mut state, &terminal_event) {
            break;
        }
    }
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("ozagia-tui: {error}");
            ExitCode::from(2)
        }
    }
}
