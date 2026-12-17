use ozagia_report::build_outcome_list;
use serde_json::Value;
use std::collections::BTreeMap;

const FIXTURE: &str = include_str!("../fixtures/outcome-list-view/cases.json");

#[test]
fn shared_python_cases_match_bounded_outcome_list_view() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    for case in fixture["cases"].as_array().unwrap() {
        let name = case["name"].as_str().unwrap();
        let details = case["details"]
            .as_object()
            .unwrap()
            .iter()
            .map(|(key, value)| (key.clone(), value.clone()))
            .collect::<BTreeMap<_, _>>();
        let actual = build_outcome_list(
            &case["active_page"],
            case["follow_pages"].as_array().unwrap(),
            &details,
            case["limit"].as_u64().unwrap() as usize,
        )
        .unwrap();
        assert_eq!(actual, case["expected"], "case {name}");
    }
}
