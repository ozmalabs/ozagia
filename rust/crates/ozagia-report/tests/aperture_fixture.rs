use ozagia_report::validate_aperture;
use serde_json::Value;

const FIXTURE: &str = include_str!("../fixtures/aperture-validation/cases.json");

#[test]
fn shared_python_cases_match_normalization_and_error_text() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(!cases.is_empty());

    for case in cases {
        let name = case["name"].as_str().unwrap();
        let input = &case["input"];
        let before = input.clone();
        match validate_aperture(input) {
            Ok(actual) => {
                assert_eq!(
                    Some(&actual),
                    case.get("expected"),
                    "case {name}: normalized output"
                );
                assert!(
                    case.get("error").is_none(),
                    "case {name}: unexpected error oracle"
                );
            }
            Err(error) => {
                assert_eq!(
                    Some(&Value::String(error.to_string())),
                    case.get("error"),
                    "case {name}: error text"
                );
                assert!(
                    case.get("expected").is_none(),
                    "case {name}: unexpected output oracle"
                );
            }
        }
        assert_eq!(input, &before, "case {name}: input mutation");
    }
}
