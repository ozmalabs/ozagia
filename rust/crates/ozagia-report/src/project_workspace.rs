//! Pure per-project workspace assembly over caller supplied read projections.
//!
//! Journal replay and project registration discovery remain host concerns.
//! This layer mirrors `core/outcomes/project_workspace.py` after the host has
//! obtained the list view, materialized state and source cursor facts.

use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet};

const MAX_DEPENDENCY_CANDIDATES: usize = 64;
const MAX_ATTEMPTS_PER_WORK: usize = 5;

fn object(value: &Value) -> &Map<String, Value> {
    value.as_object().unwrap_or_else(|| static_empty_object())
}

fn static_empty_object() -> &'static Map<String, Value> {
    static EMPTY: std::sync::OnceLock<Map<String, Value>> = std::sync::OnceLock::new();
    EMPTY.get_or_init(Map::new)
}

fn array(value: Option<&Value>) -> &[Value] {
    value
        .and_then(Value::as_array)
        .map(Vec::as_slice)
        .unwrap_or(&[])
}

fn text(value: Option<&Value>) -> Option<&str> {
    value.and_then(Value::as_str)
}

fn work_row(item: &Value, blocked_by: Vec<Value>) -> Value {
    let details = object(&item["details"]);
    let description = text(details.get("description"))
        .unwrap_or("")
        .chars()
        .take(4000)
        .collect::<String>();
    serde_json::json!({
        "work_id": item.get("work_id"),
        "title": item.get("title"),
        "kind": item.get("kind"),
        "description": description,
        "state": item.get("state"),
        "revision_hash": item.get("revision_hash"),
        "depends_on": array(item.get("depends_on")),
        "dependencies_ready": blocked_by.is_empty(),
        "blocked_by": blocked_by,
    })
}

fn intent_row(
    summary: &Value,
    source: &Value,
    journal_path: &str,
    current_work: &[Value],
    work_count: usize,
) -> Value {
    let mut output = object(summary).clone();
    let evidence = array(summary.get("evidence_refs"));
    let verified = evidence
        .iter()
        .filter(|row| row.get("verified").and_then(Value::as_bool) == Some(true))
        .cloned()
        .collect::<Vec<_>>();
    let pending = evidence
        .iter()
        .filter(|row| row.get("verified").and_then(Value::as_bool) != Some(true))
        .cloned()
        .collect::<Vec<_>>();
    output.insert(
        "evidence".into(),
        serde_json::json!({"verified": verified, "pending": pending}),
    );
    output.insert("source_cursor".into(), summary["cursor"].clone());
    output.insert(
        "source_journal".into(),
        Value::String(journal_path.to_owned()),
    );
    output.insert("source_state".into(), source["journal_state"].clone());
    output.insert(
        "events_truncated".into(),
        summary
            .get("events_truncated")
            .cloned()
            .unwrap_or(Value::Bool(false)),
    );
    output.insert(
        "current_revision_work".into(),
        Value::Array(current_work.to_vec()),
    );
    output.insert(
        "current_revision_work_total".into(),
        Value::from(work_count as u64),
    );
    output.insert(
        "current_revision_work_omitted".into(),
        Value::from(work_count.saturating_sub(current_work.len()) as u64),
    );
    output.insert(
        "dependency_candidates_truncated".into(),
        Value::Bool(work_count > MAX_DEPENDENCY_CANDIDATES),
    );
    Value::Object(output)
}

/// Assemble one project row. Input is a JSON object with `project`,
/// `journal_path`, `listing`, `materialized`, `source`, `before_cursor`, and
/// `after_cursor` fields. The inputs are never mutated.
pub fn project_snapshot(input: &Value) -> Result<Value, String> {
    let project = input
        .get("project")
        .and_then(Value::as_object)
        .ok_or("project must be an object")?;
    let project_id = text(project.get("project_id")).ok_or("project_id must be a string")?;
    let listing = input
        .get("listing")
        .and_then(Value::as_object)
        .ok_or("listing must be an object")?;
    let state = input
        .get("materialized")
        .and_then(Value::as_object)
        .ok_or("materialized must be an object")?;
    let mut source = input
        .get("source")
        .and_then(Value::as_object)
        .ok_or("source must be an object")?
        .clone();
    let journal_path = text(input.get("journal_path")).ok_or("journal_path must be a string")?;

    let intents = array(state.get("intents"));
    let current_intents = intents
        .iter()
        .filter_map(|intent| Some((text(intent.get("intent_id"))?, intent)))
        .collect::<BTreeMap<_, _>>();

    let mut current_work: BTreeMap<String, Vec<Value>> = BTreeMap::new();
    let mut work_counts: BTreeMap<String, usize> = BTreeMap::new();
    for item in array(state.get("work")) {
        let Some(intent_id) = text(item.get("intent_id")) else {
            continue;
        };
        let Some(intent) = current_intents.get(intent_id) else {
            continue;
        };
        if item.get("revision_hash") != intent.get("revision_hash") {
            continue;
        }
        let blocked_by = array(item.get("depends_on"))
            .iter()
            .filter(|dependency| {
                let Some(work_id) = dependency.as_str() else {
                    return true;
                };
                !array(state.get("work")).iter().any(|candidate| {
                    candidate.get("work_id").and_then(Value::as_str) == Some(work_id)
                        && candidate.get("state").and_then(Value::as_str) == Some("completed")
                })
            })
            .cloned()
            .collect::<Vec<_>>();
        let count = work_counts.entry(intent_id.to_owned()).or_default();
        if *count < MAX_DEPENDENCY_CANDIDATES {
            current_work
                .entry(intent_id.to_owned())
                .or_default()
                .push(work_row(item, blocked_by));
        }
        *count += 1;
    }

    let mut attempts_by_work: BTreeMap<String, Vec<Value>> = BTreeMap::new();
    let mut attempt_counts: BTreeMap<String, usize> = BTreeMap::new();
    for attempt in array(state.get("attempts")) {
        let Some(work_id) = text(attempt.get("work_id")) else {
            continue;
        };
        let Some(item) = current_work
            .values()
            .flat_map(|rows| rows.iter())
            .find(|row| row.get("work_id").and_then(Value::as_str) == Some(work_id))
        else {
            continue;
        };
        *attempt_counts.entry(work_id.to_owned()).or_default() += 1;
        let row = serde_json::json!({
            "attempt_id": attempt.get("attempt_id"),
            "state": attempt.get("state"),
            "outcome": attempt.get("outcome"),
            "worker_ref": attempt.get("worker_ref"),
            "assignment_ref": attempt.get("assignment_ref"),
            "started_at": attempt.get("started_at"),
            "finished_at": attempt.get("finished_at"),
            "evidence_refs": array(attempt.get("evidence_refs")),
            "finish_record_id": attempt.get("finish_record_id"),
            "revision_current": attempt.get("revision_hash") == item.get("revision_hash"),
            "last_seq": attempt.get("last_seq"),
        });
        let rows = attempts_by_work.entry(work_id.to_owned()).or_default();
        rows.push(row);
        if rows.len() > MAX_ATTEMPTS_PER_WORK {
            rows.remove(0);
        }
    }
    for rows in current_work.values_mut() {
        for row in rows {
            let work_id = text(row.get("work_id")).unwrap_or_default();
            let attempts = attempts_by_work.remove(work_id).unwrap_or_default();
            let count = attempt_counts.get(work_id).copied().unwrap_or(0);
            let mut work = object(row).clone();
            if !attempts.is_empty() {
                work.insert("attempts".into(), Value::Array(attempts));
            }
            work.insert("attempt_count".into(), Value::from(count as u64));
            work.insert(
                "attempts_truncated".into(),
                Value::Bool(count > MAX_ATTEMPTS_PER_WORK),
            );
            *row = Value::Object(work);
        }
    }

    let mut linked = Vec::new();
    let mut standalone = Vec::new();
    let mut other_project_linked = 0usize;
    let mut observed_cursors = BTreeSet::new();
    observed_cursors.insert(
        listing
            .get("cursor")
            .cloned()
            .unwrap_or(Value::Null)
            .to_string(),
    );
    observed_cursors.insert(
        state
            .get("cursor")
            .cloned()
            .unwrap_or(Value::Null)
            .to_string(),
    );
    for summary in array(listing.get("intents")) {
        let Some(intent_id) = text(summary.get("intent_id")).filter(|value| !value.is_empty())
        else {
            continue;
        };
        observed_cursors.insert(
            summary
                .get("cursor")
                .cloned()
                .unwrap_or(Value::Null)
                .to_string(),
        );
        let links = array(summary.get("project_links"));
        let active_links = links
            .iter()
            .filter(|row| row.is_object())
            .collect::<Vec<_>>();
        let matches_project = active_links
            .iter()
            .any(|row| row.get("project_id").and_then(Value::as_str) == Some(project_id));
        let work = current_work
            .get(intent_id)
            .map(Vec::as_slice)
            .unwrap_or(&[]);
        let count = work_counts.get(intent_id).copied().unwrap_or(0);
        if matches_project {
            linked.push(intent_row(
                summary,
                &Value::Object(source.clone()),
                journal_path,
                work,
                count,
            ));
        } else if active_links.is_empty() {
            standalone.push(intent_row(
                summary,
                &Value::Object(source.clone()),
                journal_path,
                work,
                count,
            ));
        } else {
            other_project_linked += 1;
        }
    }
    let before = input
        .get("before_cursor")
        .cloned()
        .unwrap_or(Value::Null)
        .to_string();
    let after = input
        .get("after_cursor")
        .cloned()
        .unwrap_or(Value::Null)
        .to_string();
    observed_cursors.insert(before.clone());
    observed_cursors.insert(after.clone());
    let consistent = before == after && observed_cursors.iter().all(|cursor| cursor == &before);
    source.insert(
        "cursor".into(),
        input.get("after_cursor").cloned().unwrap_or(Value::Null),
    );
    source.insert("stale_snapshot".into(), Value::Bool(!consistent));
    let mut omitted = object(listing.get("omitted").unwrap_or(&Value::Null)).clone();
    omitted.insert(
        "other_project_linked_intents".into(),
        Value::from(other_project_linked as u64),
    );
    Ok(serde_json::json!({
        "project": project,
        "source": source,
        "snapshot_consistent": consistent,
        "stale_snapshot": !consistent,
        "linked_intents": linked,
        "standalone_intents": standalone,
        "omitted": omitted,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn snapshot_assembles_work_evidence_and_project_classification() {
        let input = serde_json::json!({
            "project": {"project_id":"p", "name":"Project", "repository":"/repo/p"},
            "journal_path":"/repo/p/.ozagia/outcomes/journal.jsonl",
            "listing": {
                "cursor":5,
                "omitted":{"intents":0,"reason":"none"},
                "intents":[
                    {"intent_id":"linked","cursor":5,"project_links":[{"project_id":"p"}],
                     "evidence_refs":[{"reference":"verified","verified":true},{"reference":"pending","verified":false}]},
                    {"intent_id":"standalone","cursor":5,"project_links":[],"evidence_refs":[]},
                    {"intent_id":"elsewhere","cursor":5,"project_links":[{"project_id":"other"}]}
                ]
            },
            "materialized": {
                "cursor":5,
                "intents":[{"intent_id":"linked","revision_hash":"r1"},{"intent_id":"standalone","revision_hash":"r2"}],
                "work":[
                    {"work_id":"w1","intent_id":"linked","revision_hash":"r1","title":"Base","kind":"build","state":"queued","depends_on":[],"details":{"description":"description"}},
                    {"work_id":"w2","intent_id":"linked","revision_hash":"r1","title":"Check","kind":"test","state":"queued","depends_on":["w1"],"details":{}},
                    {"work_id":"stale","intent_id":"linked","revision_hash":"old","title":"Old","kind":"build","state":"queued","depends_on":[],"details":{}},
                    {"work_id":"w3","intent_id":"standalone","revision_hash":"r2","title":"Solo","kind":"build","state":"completed","depends_on":[],"details":{}}
                ],
                "attempts":[
                    {"attempt_id":"a1","work_id":"w1","revision_hash":"r1","state":"completed","outcome":"ok","worker_ref":"worker","assignment_ref":"assign","started_at":"s","finished_at":"f","evidence_refs":["ref"],"finish_record_id":"finish","last_seq":4},
                    {"attempt_id":"old-attempt","work_id":"stale","revision_hash":"old"}
                ]
            },
            "source":{"journal_state":"clean","cursor":5,"torn_bytes":0,"tail_truncated":false,"checked_at":"fixed"},
            "before_cursor":5,
            "after_cursor":5
        });
        let original = input.clone();
        let output = project_snapshot(&input).unwrap();
        assert_eq!(input, original);
        assert_eq!(output["snapshot_consistent"], true);
        assert_eq!(output["project"]["project_id"], "p");
        assert_eq!(output["linked_intents"][0]["intent_id"], "linked");
        assert_eq!(output["standalone_intents"][0]["intent_id"], "standalone");
        assert_eq!(output["omitted"]["other_project_linked_intents"], 1);
        let linked = &output["linked_intents"][0];
        assert_eq!(linked["evidence"]["verified"][0]["reference"], "verified");
        assert_eq!(linked["evidence"]["pending"][0]["reference"], "pending");
        assert_eq!(linked["current_revision_work_total"], 2);
        assert_eq!(
            linked["current_revision_work"][1]["blocked_by"],
            serde_json::json!(["w1"])
        );
        assert_eq!(linked["current_revision_work"][0]["attempt_count"], 1);
        assert_eq!(output["source"]["cursor"], 5);
        assert_eq!(output["source"]["stale_snapshot"], false);
    }

    #[test]
    fn changed_cursor_marks_the_project_snapshot_stale() {
        let input = serde_json::json!({
            "project":{"project_id":"p"}, "journal_path":"journal",
            "listing":{"cursor":1,"intents":[]},
            "materialized":{"cursor":1,"intents":[],"work":[],"attempts":[]},
            "source":{"journal_state":"clean"}, "before_cursor":1,"after_cursor":2
        });
        let output = project_snapshot(&input).unwrap();
        assert_eq!(output["snapshot_consistent"], false);
        assert_eq!(output["source"]["cursor"], 2);
        assert_eq!(output["source"]["stale_snapshot"], true);
    }
}
