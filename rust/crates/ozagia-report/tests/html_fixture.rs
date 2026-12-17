use ozagia_report::render_html;
use serde_json::Value;

#[test]
fn shared_python_html_cases_match_exactly() {
    let cases: Value = serde_json::from_str(include_str!("../fixtures/html/cases.json")).unwrap();
    for case in cases.as_array().unwrap() {
        let title = case["title"].as_str();
        let actual = render_html(&case["view"], title).unwrap();
        let expected = case["expected_html"].as_str().unwrap();
        if actual != expected {
            let offset = actual
                .bytes()
                .zip(expected.bytes())
                .position(|(left, right)| left != right)
                .unwrap_or(actual.len().min(expected.len()));
            let start = offset.saturating_sub(60);
            let actual_excerpt = actual
                .get(start..actual.len().min(offset + 120))
                .unwrap_or("");
            let expected_excerpt = expected
                .get(start..expected.len().min(offset + 120))
                .unwrap_or("");
            panic!(
                "case {} differs at byte {offset}\nactual: {actual_excerpt:?}\nexpected: {expected_excerpt:?}",
                case["name"]
            );
        }
    }
}
