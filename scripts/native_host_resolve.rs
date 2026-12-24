use ozma_interaction::interface_intent::{resolve_candidates, Binding, Verdict};
use serde_json::{json, Value};
use std::io;

fn main() {
    let input: Value = serde_json::from_reader(io::stdin()).unwrap();
    let intent = &input["intent"];
    let snapshot = &input["snapshot"];
    let candidate = intent["content"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| Binding {
            subject: item["id"].as_str().unwrap().into(),
            surface: "qt".into(),
            generation: snapshot["generation"].as_u64().unwrap(),
            writer: false,
        })
        .collect();
    let result = resolve_candidates(intent, snapshot, &Default::default(), vec![candidate], 512);
    if result.result.verdict != Verdict::Admitted || result.selected_index != Some(0) {
        std::process::exit(1);
    }
    let ids: Vec<_> = result.result.bindings.iter().map(|b| &b.subject).collect();
    println!(
        "{}",
        json!({"surface":"qt", "subjects":ids, "verdict":"admitted"})
    );
}
