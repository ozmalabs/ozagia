use ozagia_report::project_snapshot;
use serde_json::Value;

const FIXTURE: &str = include_str!("../fixtures/project-workspace/cases.json");

#[test]
fn shared_python_cases_match_project_workspace_snapshot() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let name = case["name"].as_str().unwrap();
        let input = case["input"].clone();
        let actual = project_snapshot(&input).unwrap_or_else(|error| {
            panic!("case {name}: projection failed: {error}");
        });
        assert_eq!(actual, case["expected"], "case {name}");
        assert_eq!(input, case["input"], "case {name}: input mutation");
    }
}
