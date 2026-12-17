use ozagia_report::compact_outcome_list_row;
use serde_json::Value;

const FIXTURE: &str = include_str!("../fixtures/outcome-list/cases.json");

#[test]
fn shared_python_cases_match_compact_outcome_rows() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let name = case["name"].as_str().unwrap();
        let before = case["detail"].clone();
        let fallback = case.get("fallback_event");
        let actual = compact_outcome_list_row(&case["detail"], fallback);
        assert_eq!(actual, case["expected"], "case {name}");
        assert_eq!(case["detail"], before, "case {name}: input mutation");
    }
}
