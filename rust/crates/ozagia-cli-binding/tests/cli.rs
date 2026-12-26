use std::process::Command;

fn invoke(arguments: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_ozagia-cli"))
        .args(arguments)
        .output()
        .unwrap()
}

#[test]
fn executable_uses_shared_reducer_and_cli_projection() {
    let output = invoke(&["--mode", "project"]);
    assert!(output.status.success());
    let stdout = String::from_utf8(output.stdout).unwrap();
    assert!(stdout.contains("project (Project management) [selected]"));
    assert!(stdout.contains("Draft: "));
    assert!(stdout.contains("Explanation: unavailable"));
    assert!(stdout.contains("Pending requests:\n  none"));
}

#[test]
fn executable_rejects_noncanonical_mode() {
    let invalid = invoke(&["--mode", "AUTO"]);
    assert_eq!(invalid.status.code(), Some(2));
    assert!(invalid.stdout.is_empty());
    assert!(String::from_utf8(invalid.stderr)
        .unwrap()
        .contains("invalid mode"));
}

#[test]
fn executable_exposes_no_task_or_dispatch_command() {
    let output = invoke(&["submit"]);
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty());
}

#[test]
fn compact_is_opt_in_and_does_not_imply_a_resolved_scope() {
    let snapshot = ozagia_interaction::AppState::default().snapshot(None);
    assert_eq!(
        invoke(&[]).stdout,
        ozagia_interaction::cli::present(&snapshot).as_bytes()
    );
    assert_eq!(invoke(&["--compact"]).stdout, b"mode auto (unresolved)\n");
    for mode in ozagia_interaction::Mode::ALL {
        for args in [
            ["--mode", mode.key(), "--compact"],
            ["--compact", "--mode", mode.key()],
        ] {
            let output = invoke(&args);
            assert!(output.status.success());
            assert!(output.stderr.is_empty());
            assert_eq!(
                output.stdout,
                format!("mode {} (unresolved)\n", mode.key()).as_bytes()
            );
        }
    }
}

#[test]
fn compact_preserves_closed_argument_vocabulary() {
    for args in [
        &["--compact", "--compact"][..],
        &["--compact", "--mode", "AUTO"],
        &["--compact", "submit"],
        &["--compact", "--mode"],
    ] {
        let output = invoke(args);
        assert_eq!(output.status.code(), Some(2));
        assert!(output.stdout.is_empty());
    }
}
