use ozagia_report::replay_outcome_history;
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
fn journal_replay_matches_python_inspection_history_oracle() {
    let fixture: Value =
        serde_json::from_str(include_str!("../fixtures/outcome-history/cases.json")).unwrap();
    assert_eq!(fixture["schema"], "ozagia.outcomes.history-fixtures.v1");
    for case in fixture["cases"].as_array().unwrap() {
        let actual = replay_outcome_history(
            case["journal_bytes"].as_str().unwrap().as_bytes(),
            case["intent_id"].as_str().unwrap(),
        )
        .unwrap();
        assert_eq!(
            actual,
            case["expected"],
            "case {}: {}",
            case["name"],
            first_difference("$", &actual, &case["expected"]).unwrap_or_default()
        );
    }
}

#[test]
fn journal_replay_fails_closed_for_missing_intent_and_corrupt_bytes() {
    let fixture: Value =
        serde_json::from_str(include_str!("../fixtures/outcome-history/cases.json")).unwrap();
    let case = &fixture["cases"][0];
    let bytes = case["journal_bytes"].as_str().unwrap().as_bytes();
    assert!(replay_outcome_history(bytes, "absent-intent").is_err());
    assert!(replay_outcome_history(b"{\"not\":\"canonical\"}\n", "any").is_err());
}
