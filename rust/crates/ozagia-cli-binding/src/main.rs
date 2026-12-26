//! Standalone local O2 CLI presenter.
//!
//! This entrypoint only changes local interaction state and prints its shared
//! snapshot. It has no project graph, authorization, persistence, or dispatch.

use std::{env, process::ExitCode};

use ozagia_cli_binding::{apply, CliAction};
use ozagia_interaction::{AppState, InteractionSnapshot};

const USAGE: &str = "Usage: ozagia-cli [--mode setup|project|agentic|auto] [--compact]\n\nPrint the local, read-only interaction snapshot. Use --compact for one line of status. This command does not access a project or dispatch work.";

fn main() -> ExitCode {
    match run(env::args().skip(1)) {
        Ok(output) => {
            print!("{output}");
            ExitCode::SUCCESS
        }
        Err(CliError::Help) => {
            println!("{USAGE}");
            ExitCode::SUCCESS
        }
        Err(CliError::InvalidMode) => fail("invalid mode; choose setup, project, agentic, or auto"),
        Err(CliError::InvalidArguments) => fail("invalid arguments; use --help for usage"),
        Err(CliError::UnexpectedEffect) => fail("local interaction produced an unexpected effect"),
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum CliError {
    Help,
    InvalidMode,
    InvalidArguments,
    UnexpectedEffect,
}

fn run(arguments: impl IntoIterator<Item = String>) -> Result<String, CliError> {
    let mut arguments = arguments.into_iter();
    let mut mode = None;
    let mut compact = false;
    while let Some(argument) = arguments.next() {
        match argument.as_str() {
            "--help" | "-h" => return Err(CliError::Help),
            "--compact" if !compact => compact = true,
            "--mode" if mode.is_none() => {
                mode = Some(arguments.next().ok_or(CliError::InvalidArguments)?);
            }
            _ => return Err(CliError::InvalidArguments),
        }
    }

    let mut state = AppState::default();
    if let Some(mode) = mode {
        apply_action(&mut state, CliAction::SelectMode(mode))?;
    }
    let snapshot = state.snapshot(None);
    if compact {
        return Ok(format!("{}\n", ozagia_widget_ir::compact_status(&snapshot)));
    }
    Ok(ozagia_interaction::cli::present(&snapshot))
}

fn apply_action(state: &mut AppState, action: CliAction) -> Result<(), CliError> {
    let snapshot: InteractionSnapshot = state.snapshot(None);
    let effects = apply(state, &snapshot, action).map_err(|_| CliError::InvalidMode)?;
    if effects.is_empty() {
        Ok(())
    } else {
        Err(CliError::UnexpectedEffect)
    }
}

fn fail(message: &str) -> ExitCode {
    eprintln!("ozagia-cli: {message}");
    ExitCode::from(2)
}
