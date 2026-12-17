use ozagia_report::{read_graph, GraphReadError};
use std::{fs, path::Path, time::SystemTime};

fn temp_root() -> std::path::PathBuf {
    let nonce = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let root = std::env::temp_dir().join(format!(
        "ozagia-report-read-security-{}-{nonce}",
        std::process::id()
    ));
    fs::create_dir(&root).unwrap();
    root
}

#[test]
fn graph_read_enforces_root_and_caller_byte_limit() {
    let root = temp_root();
    fs::write(root.join("graph.json"), br#"{"ok":true}"#).unwrap();

    assert!(matches!(
        read_graph(&root, Path::new("../outside.json"), 1024),
        Err(GraphReadError::OutsideRoot { .. })
    ));
    assert!(matches!(
        read_graph(&root, Path::new("graph.json"), 4),
        Err(GraphReadError::TooLarge { limit: 4, .. })
    ));
    assert!(matches!(
        read_graph(&root, Path::new("graph.json"), -1),
        Err(GraphReadError::InvalidLimit { .. })
    ));

    fs::remove_dir_all(root).unwrap();
}

#[cfg(unix)]
#[test]
fn graph_read_refuses_symlinked_graph_files() {
    use std::os::unix::fs::symlink;

    let root = temp_root();
    fs::write(root.join("graph.json"), br#"{"ok":true}"#).unwrap();
    symlink(root.join("graph.json"), root.join("link.json")).unwrap();
    assert!(matches!(
        read_graph(&root, Path::new("link.json"), 1024),
        Err(GraphReadError::Read { .. })
    ));
    fs::remove_dir_all(root).unwrap();
}
