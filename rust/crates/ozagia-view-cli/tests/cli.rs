use std::{
    fs,
    process::Command,
    time::{SystemTime, UNIX_EPOCH},
};

#[test]
fn lists_builtin_apertures_as_json_without_a_repository() {
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args(["--list-apertures", "--format", "json", "--root", "."])
        .output()
        .expect("run view CLI");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let listing: serde_json::Value = serde_json::from_slice(&output.stdout).expect("listing JSON");
    assert_eq!(listing.as_array().expect("listing is array").len(), 5);
    assert!(listing
        .as_array()
        .unwrap()
        .iter()
        .any(|item| item["id"] == "architecture"));
}

#[test]
fn listing_accepts_a_nonexistent_root_and_ignores_negative_depth() {
    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let missing_root = std::env::temp_dir().join(format!("ozagia-missing-root-{nonce}"));
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args([
            "--list-apertures",
            "--depth",
            "-1",
            "--format",
            "json",
            "--root",
        ])
        .arg(missing_root)
        .output()
        .expect("run view CLI");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let listing: serde_json::Value = serde_json::from_slice(&output.stdout).expect("listing JSON");
    assert_eq!(listing.as_array().unwrap().len(), 5);
}

#[test]
fn rejects_unknown_format_with_cli_error_status() {
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args(["--format", "xml"])
        .output()
        .expect("run view CLI");
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr)
        .contains("argument --format: invalid choice: 'xml'"));
}

#[test]
fn help_is_successful_and_does_not_require_a_repository() {
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .arg("--help")
        .output()
        .expect("run view CLI");
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("--list-apertures"));
}

#[test]
fn renders_json_from_an_explicit_graph() {
    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("ozagia-view-cli-{}-{nonce}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let graph = dir.join("graph.json");
    let project = dir.join("project");
    fs::create_dir(&project).unwrap();
    fs::write(&graph, r#"{"version":2,"nodes":[],"edges":[]}"#).unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .current_dir(&dir)
        .args(["--aperture", "architecture", "--format", "json", "--root"])
        .arg(&project)
        .args(["--graph", "graph.json"])
        .output()
        .expect("run view CLI");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let view: serde_json::Value = serde_json::from_slice(&output.stdout).expect("view JSON");
    assert_eq!(view["schema"], 1);
    assert_eq!(view["aperture"], "architecture");

    let html = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args(["--aperture", "architecture", "--format", "html", "--root"])
        .arg(&project)
        .arg("--graph")
        .arg(&graph)
        .output()
        .expect("render HTML");
    assert!(
        html.status.success(),
        "{}",
        String::from_utf8_lossy(&html.stderr)
    );
    assert!(String::from_utf8_lossy(&html.stdout).starts_with("<!DOCTYPE html>"));

    let destination = dir.join("nested/view.json");
    let written = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args(["--aperture", "architecture", "--format", "json", "--root"])
        .arg(&project)
        .arg("--graph")
        .arg(&graph)
        .arg("--out")
        .arg(&destination)
        .output()
        .expect("write report");
    assert!(
        written.status.success(),
        "{}",
        String::from_utf8_lossy(&written.stderr)
    );
    assert!(written.stdout.is_empty());
    assert_eq!(
        fs::read_to_string(destination).unwrap(),
        String::from_utf8(output.stdout).unwrap()
    );
    fs::remove_dir_all(dir).unwrap();
}

#[test]
fn relative_state_directory_selects_the_default_graph() {
    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("ozagia-state-cli-{nonce}"));
    let state = dir.join("custom-state");
    fs::create_dir_all(&state).unwrap();
    fs::write(
        state.join("graph.json"),
        r#"{"version":2,"nodes":[],"edges":[]}"#,
    )
    .unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args(["--aperture", "architecture", "--root"])
        .arg(&dir)
        .env("OZAGIA_STATE_DIR", "custom-state")
        .output()
        .expect("run view CLI");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let view: serde_json::Value = serde_json::from_slice(&output.stdout).expect("view JSON");
    assert_eq!(view["aperture"], "architecture");
    let absolute_output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args(["--aperture", "architecture", "--root"])
        .arg(&dir)
        .env("OZAGIA_STATE_DIR", &state)
        .output()
        .expect("run view CLI with absolute state directory");
    assert!(
        absolute_output.status.success(),
        "{}",
        String::from_utf8_lossy(&absolute_output.stderr)
    );
    let absolute_view: serde_json::Value =
        serde_json::from_slice(&absolute_output.stdout).expect("view JSON");
    assert_eq!(absolute_view["aperture"], "architecture");
    fs::remove_dir_all(dir).unwrap();
}

#[test]
fn node_and_depth_scope_a_nonempty_graph() {
    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("ozagia-scope-cli-{nonce}"));
    fs::create_dir(&dir).unwrap();
    let graph = dir.join("graph.json");
    fs::write(&graph, r#"{"version":2,"nodes":[{"id":"r","type":"Repo","attrs":{"name":"demo"}},{"id":"a","type":"File","attrs":{"name":"a.py","path":"a.py"}},{"id":"b","type":"File","attrs":{"name":"b.py","path":"b.py"}}],"edges":[{"src":"r","tgt":"a","type":"contains"},{"src":"r","tgt":"b","type":"contains"}]}"#).unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .args([
            "--aperture",
            "architecture",
            "--node",
            "b",
            "--depth",
            "0",
            "--root",
        ])
        .arg(&dir)
        .arg("--graph")
        .arg(&graph)
        .output()
        .expect("run scoped view CLI");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let view: serde_json::Value = serde_json::from_slice(&output.stdout).expect("view JSON");
    let nodes = view["nodes"].as_array().expect("view nodes");
    assert_eq!(nodes.len(), 1);
    assert_eq!(nodes[0]["id"], "b");
    fs::remove_dir_all(dir).unwrap();
}

#[cfg(unix)]
#[test]
fn explicit_graph_symlink_is_refused_after_lexical_path_normalization() {
    use std::os::unix::fs::symlink;

    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("ozagia-symlink-graph-{nonce}"));
    let root = dir.join("root");
    fs::create_dir_all(&root).unwrap();
    let outside = dir.join("outside.json");
    let linked = root.join("linked.json");
    fs::write(&outside, r#"{"version":2,"nodes":[],"edges":[]}"#).unwrap();
    symlink(&outside, &linked).unwrap();

    let output = Command::new(env!("CARGO_BIN_EXE_ozagia-view"))
        .arg("--root")
        .arg(&root)
        .arg("--graph")
        .arg(&linked)
        .output()
        .expect("run view CLI");

    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("symlink"));
    fs::remove_dir_all(dir).unwrap();
}
