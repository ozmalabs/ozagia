use ozagia_report::node_dates;
use serde_json::Value;

const FIXTURE: &str = include_str!("../fixtures/node-dates/cases.json");

#[test]
fn shared_python_cases_match_timeline_date_projection() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let name = case["name"].as_str().unwrap();
        let before = case["nodes"].clone();
        let actual = node_dates(case["nodes"].as_array().unwrap())
            .unwrap_or_else(|error| panic!("case {name}: {error}"));
        assert_eq!(
            serde_json::to_value(actual).unwrap(),
            case["expected"],
            "case {name}"
        );
        assert_eq!(case["nodes"], before, "case {name}: input mutation");
    }
}
