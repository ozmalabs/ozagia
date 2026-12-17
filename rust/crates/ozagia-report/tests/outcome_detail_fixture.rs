use ozagia_report::build_outcome_detail;
use serde_json::Value;

fn first_difference(path: &str, left: &Value, right: &Value) -> Option<String> {
    if left == right {
        return None;
    }
    match (left, right) {
        (Value::Object(left), Value::Object(right)) => {
            for key in left.keys().chain(right.keys()) {
                match (left.get(key), right.get(key)) {
                    (Some(left), Some(right)) => {
                        if let Some(diff) = first_difference(&format!("{path}.{key}"), left, right)
                        {
                            return Some(diff);
                        }
                    }
                    (left, right) => return Some(format!("{path}.{key}: {left:?} != {right:?}")),
                }
            }
            None
        }
        (Value::Array(left), Value::Array(right)) => {
            for index in 0..left.len().max(right.len()) {
                match (left.get(index), right.get(index)) {
                    (Some(left), Some(right)) => {
                        if let Some(diff) =
                            first_difference(&format!("{path}[{index}]"), left, right)
                        {
                            return Some(diff);
                        }
                    }
                    (left, right) => {
                        return Some(format!("{path}[{index}]: {left:?} != {right:?}"))
                    }
                }
            }
            None
        }
        _ => Some(format!("{path}: {left:?} != {right:?}")),
    }
}

#[test]
fn shared_python_cases_match_outcome_detail_projection() {
    let fixture: Value =
        serde_json::from_str(include_str!("../fixtures/outcome-detail/cases.json")).unwrap();
    for case in fixture["cases"].as_array().unwrap() {
        let actual = build_outcome_detail(&case["page"]);
        assert_eq!(
            actual,
            case["expected"],
            "case {}: {}",
            case["name"],
            first_difference("$", &actual, &case["expected"]).unwrap_or_default()
        );
    }
}
