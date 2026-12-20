//! Pure queue qualification. No journal, approval, claim or dispatch API.
use ozagia_project_task_journal::{
    qualified_adapter::{qualify_candidate, QualificationError},
    SourceRevisionVector, TaskAddress,
};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::io;

fn main() {
    let input: Value = serde_json::from_reader(io::stdin()).unwrap();
    let graph = &input["graph"];
    let snapshot = graph["snapshot_digest"].as_str().unwrap();
    let mut vector = SourceRevisionVector::new();
    for source in graph["source_vector"].as_array().unwrap() {
        let key = source["id"].as_str().unwrap();
        let pin = source["observed"].as_str().unwrap();
        assert!(vector.insert(key.into(), pin.into()).is_none());
    }
    let mut decisions = BTreeMap::new();
    for task in graph["tasks"].as_array().unwrap() {
        let id = task["id"].as_str().unwrap();
        let address = TaskAddress {
            portfolio_id: "offline-review".into(),
            project_id: task["project"].as_str().unwrap().into(),
            plan_id: task["plan"].as_str().unwrap().into(),
            task_id: task["local_id"].as_str().unwrap().into(),
        };
        let result = qualify_candidate(&input["queue"], snapshot, address, vector.clone(), 0);
        let label = match result {
            Ok(candidate) => {
                assert_eq!(candidate.source_revisions, vector);
                assert_eq!(candidate.snapshot_digest, snapshot);
                "candidate"
            }
            Err(QualificationError::NotEligible) => "not_eligible",
            Err(error) => panic!("invalid projection: {error:?}"),
        };
        assert!(decisions.insert(id, label).is_none());
    }
    println!(
        "{}",
        json!({"snapshot":snapshot,"revisions":vector,"decisions":decisions,
               "dispatch_authorized":false,"approval":null})
    );
}
