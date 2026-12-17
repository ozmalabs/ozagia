use ozagia_report::graph_kind;
use serde_json::Value;

const FIXTURE: &str = include_str!("../fixtures/graph-kind/cases.json");

#[test]
fn shared_python_cases_match_graph_kind_detection() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let name = case["name"].as_str().unwrap();
        let before = case["graph"].clone();
        match graph_kind(&case["graph"]) {
            Ok(actual) => assert_eq!(Some(actual), case["expected"].as_str(), "{name}"),
            Err(error) => assert_eq!(
                Some(error.to_string()),
                case["error"].as_str().map(str::to_owned),
                "{name}"
            ),
        }
        assert_eq!(case["graph"], before, "{name}: input mutation");
    }
}
