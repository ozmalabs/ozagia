use ozagia_report::render_json;
use serde_json::{Map, Number, Value};

const FIXTURE: &str = include_str!("../fixtures/render-json/cases.json");

#[test]
fn shared_python_cases_match_exact_json_bytes() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let name = case["name"].as_str().unwrap();
        if let Some(view_json) = case.get("view_json").and_then(Value::as_str) {
            let view: Value = serde_json::from_str(view_json).unwrap();
            let error = render_json(&view).expect_err("out-of-range float must be refused");
            assert_eq!(
                error.to_string(),
                case["error"].as_str().unwrap(),
                "case {name}"
            );
            continue;
        }
        let before = case["view"].clone();
        let actual = render_json(&case["view"]).unwrap();
        assert_eq!(actual, case["expected"].as_str().unwrap(), "case {name}");
        assert_eq!(case["view"], before, "case {name}: input mutation");
    }
}

#[test]
fn programmatically_created_floats_match_python_exponents() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    for case in fixture["programmatic_floats"].as_array().unwrap() {
        let value = case["value"].as_f64().unwrap();
        let mut view = Map::new();
        view.insert(
            "value".to_owned(),
            Value::Number(Number::from_f64(value).unwrap()),
        );
        assert_eq!(
            render_json(&Value::Object(view)).unwrap(),
            case["expected"].as_str().unwrap(),
            "float {}",
            case["value"]
        );
    }
}
