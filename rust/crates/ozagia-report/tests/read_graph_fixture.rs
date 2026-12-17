use ozagia_report::{read_graph, GraphReadError};
use serde_json::Value;
use std::{
    fs,
    path::PathBuf,
    time::{SystemTime, UNIX_EPOCH},
};

const FIXTURE: &str = include_str!("../fixtures/read-graph/cases.json");

#[test]
fn shared_python_cases_match_graph_file_read_categories() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let root = std::env::temp_dir().join(format!(
        "ozagia-report-read-graph-{}-{nonce}",
        std::process::id()
    ));
    fs::create_dir(&root).unwrap();
    for (index, case) in cases.iter().enumerate() {
        let name = case["name"].as_str().unwrap();
        let relative = PathBuf::from(format!("case-{index}.json"));
        let path = root.join(&relative);
        if case["directory"].as_bool().unwrap_or(false) {
            fs::create_dir(&path).unwrap();
        } else if !case["missing"].as_bool().unwrap_or(false) {
            let bytes = match case.get("bytes") {
                Some(bytes) => bytes
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|byte| byte.as_u64().unwrap() as u8)
                    .collect::<Vec<_>>(),
                None => case["content"].as_str().unwrap().as_bytes().to_vec(),
            };
            fs::write(&path, bytes).unwrap();
        }
        let result = read_graph(&root, &relative, 1024);
        if let Some(expected) = case.get("expected") {
            assert_eq!(result.unwrap(), *expected, "case {name}");
        } else {
            let error = result.expect_err(name);
            if let (Some(expected), GraphReadError::Read { message, .. }) =
                (case.get("decode_error").and_then(Value::as_str), &error)
            {
                assert_eq!(message, expected, "case {name}");
            }
            if case["error_detail"] == "is_directory" {
                let expected = format!(
                    "[Errno 21] Is a directory: '{}'",
                    root.join(&relative).display()
                );
                assert!(
                    matches!(
                        &error,
                        GraphReadError::Read { message, .. } if message == &expected
                    ),
                    "case {name}: {error}"
                );
            }
            let kind = match error {
                GraphReadError::NotFound { .. } => "not_found",
                GraphReadError::Read { .. } => "read",
                GraphReadError::InvalidJson { .. } => "invalid_json",
                GraphReadError::NotObject { .. } => "not_object",
                GraphReadError::OutsideRoot { .. } => "outside_root",
                GraphReadError::TooLarge { .. } => "too_large",
                GraphReadError::InvalidLimit { .. } => "invalid_limit",
            };
            assert_eq!(Some(kind), case["error_kind"].as_str(), "case {name}");
        }
    }
    fs::remove_dir_all(root).unwrap();
}
