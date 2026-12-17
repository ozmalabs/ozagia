use ozagia_report::{builtin_apertures, validate_aperture};
use serde_json::Value;

#[test]
fn embedded_builtins_are_complete_and_normalized() {
    let expected: Value =
        serde_json::from_str(include_str!("../fixtures/builtin-apertures.json")).unwrap();
    let builtins = builtin_apertures().unwrap();
    assert_eq!(serde_json::to_value(&builtins).unwrap(), expected);
    assert_eq!(
        builtins.keys().map(String::as_str).collect::<Vec<_>>(),
        [
            "architecture",
            "consensus",
            "evidence",
            "impact",
            "timeline"
        ]
    );
    for definition in builtins.values() {
        assert_eq!(validate_aperture(definition).unwrap(), *definition);
    }
}
