use ozagia_report::{build_view, ViewOptions};
use serde_json::Value;

const FIXTURE: &str = include_str!("../fixtures/view/cases.json");

#[test]
fn shared_python_cases_match_complete_projection() {
    let fixture: Value = serde_json::from_str(FIXTURE).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let name = case["name"].as_str().unwrap();
        let before = case["graph"].clone();
        let options = &case["options"];
        let options = ViewOptions {
            root: options["root"].as_str().map(str::to_owned),
            depth: options.get("depth").cloned(),
            scope_root: options.get("scope_root").cloned(),
            source: options["source"].as_str().map(str::to_owned),
        };
        match build_view(&case["graph"], &case["aperture"], &options) {
            Ok(actual) => {
                assert!(
                    case.get("error").is_none(),
                    "case {name}: unexpected success"
                );
                assert_eq!(actual, case["expected"], "case {name}");
            }
            Err(error) => {
                assert_eq!(
                    Some(&Value::String(error.to_string())),
                    case.get("error"),
                    "case {name}"
                );
                assert!(
                    case.get("expected").is_none(),
                    "case {name}: unexpected output oracle"
                );
            }
        }
        assert_eq!(case["graph"], before, "case {name}: input mutation");
    }
}
