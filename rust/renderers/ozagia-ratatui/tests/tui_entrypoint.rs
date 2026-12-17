use std::process::Command;

#[test]
fn non_terminal_invocation_exits_with_actionable_error() {
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-tui"))
        .output()
        .unwrap();
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty());
    assert!(String::from_utf8(output.stderr)
        .unwrap()
        .contains("requires an interactive terminal"));
}
