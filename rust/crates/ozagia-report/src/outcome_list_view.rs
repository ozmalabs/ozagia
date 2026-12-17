//! Bounded, deterministic outcomes list assembly over supplied reader pages.

use crate::outcome_list::compact_outcome_list_row;
use ozagia_outcome_journal::{JournalScan, MAX_FOLLOW};
use serde_json::{Map, Value};
use std::collections::BTreeMap;

const MAX_ACTIVE: usize = 500;
const MAX_LIST_SCAN_PAGES: usize = 20;
const VIEW_SCHEMA: &str = "ozagia.outcomes.view.v1";

#[derive(Clone, Debug, PartialEq)]
struct Candidate {
    intent_id: String,
    last_seq: i64,
    last_event: Option<Value>,
}

fn seq(value: Option<&Value>) -> i64 {
    value.and_then(Value::as_i64).unwrap_or(0)
}

fn records(value: Option<&Value>) -> Vec<Map<String, Value>> {
    value
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_object)
        .cloned()
        .collect()
}

fn truthy(value: Option<&Value>) -> bool {
    match value {
        None | Some(Value::Null) | Some(Value::Bool(false)) => false,
        Some(Value::Bool(true)) => true,
        Some(Value::Number(number)) => number.as_f64().unwrap_or(0.0) != 0.0,
        Some(Value::String(text)) => !text.is_empty(),
        Some(Value::Array(items)) => !items.is_empty(),
        Some(Value::Object(items)) => !items.is_empty(),
    }
}

fn record_ref(record: &Map<String, Value>) -> Value {
    serde_json::json!({
        "seq": record.get("seq"),
        "record_id": record.get("record_id"),
        "event": record.get("event"),
        "timestamp": record.get("timestamp"),
    })
}

fn add(
    found: &mut BTreeMap<String, Candidate>,
    intent_id: &Value,
    sequence: &Value,
    event: Option<&Map<String, Value>>,
) {
    let Some(intent_id) = intent_id.as_str().filter(|id| !id.is_empty()) else {
        return;
    };
    let last_seq = seq(Some(sequence));
    let candidate = found
        .entry(intent_id.to_owned())
        .or_insert_with(|| Candidate {
            intent_id: intent_id.to_owned(),
            last_seq: 0,
            last_event: None,
        });
    if last_seq >= candidate.last_seq {
        candidate.last_seq = last_seq;
        if let Some(event) = event {
            candidate.last_event = Some(record_ref(event));
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct OutcomeDiscovery {
    pub candidates: Vec<Value>,
    pub scan_truncated: bool,
    pub gap: Option<Value>,
}

/// Reproduce Python `_discover` from an active page and the ordered pages
/// returned by successive `follow` calls. Extra pages after a terminal or
/// non-advancing page are ignored.
pub fn discover_outcome_intents(active_page: &Value, follow_pages: &[Value]) -> OutcomeDiscovery {
    let mut found = BTreeMap::new();
    for row in records(active_page.get("intents")) {
        add(
            &mut found,
            row.get("intent_id").unwrap_or(&Value::Null),
            row.get("last_seq").unwrap_or(&Value::Null),
            None,
        );
    }
    let mut after = 0i64;
    let mut gap = None;
    let mut scan_truncated = false;
    let mut continuation_unresolved = follow_pages.is_empty();
    for (index, page) in follow_pages.iter().take(MAX_LIST_SCAN_PAGES).enumerate() {
        if gap.is_none() && truthy(page.get("gap")) {
            gap = page.get("gap").cloned();
        }
        for record in records(page.get("records")) {
            add(
                &mut found,
                record.get("intent_id").unwrap_or(&Value::Null),
                record.get("seq").unwrap_or(&Value::Null),
                Some(&record),
            );
        }
        let cursor = seq(page.get("cursor"));
        if !truthy(page.get("more")) || cursor <= after {
            continuation_unresolved = false;
            break;
        }
        after = cursor;
        continuation_unresolved = true;
        if index + 1 == MAX_LIST_SCAN_PAGES {
            scan_truncated = true;
        }
    }
    if continuation_unresolved && follow_pages.len() < MAX_LIST_SCAN_PAGES {
        scan_truncated = true;
    }
    let mut ordered = found.into_values().collect::<Vec<_>>();
    ordered.sort_by(|left, right| {
        right
            .last_seq
            .cmp(&left.last_seq)
            .then_with(|| left.intent_id.cmp(&right.intent_id))
    });
    OutcomeDiscovery {
        candidates: ordered
            .into_iter()
            .map(|candidate| {
                serde_json::json!({
                    "intent_id": candidate.intent_id,
                    "last_seq": candidate.last_seq,
                    "last_event": candidate.last_event,
                })
            })
            .collect(),
        scan_truncated,
        gap,
    }
}

/// Discover intents from one validated journal snapshot using the same bounded
/// follow paging contract as the Python list view. The caller still supplies
/// the authoritative active-intent projection.
pub fn discover_outcome_intents_from_journal(
    active_page: &Value,
    scan: &JournalScan,
) -> Result<OutcomeDiscovery, String> {
    let mut pages = Vec::new();
    let mut cursor = 0i64;
    for _ in 0..MAX_LIST_SCAN_PAGES {
        let page = scan
            .follow(cursor, None, None, MAX_FOLLOW)
            .map_err(|error| error.to_string())?;
        let next = seq(page.get("cursor"));
        let more = truthy(page.get("more"));
        pages.push(page);
        if !more || next <= cursor {
            break;
        }
        cursor = next;
    }
    Ok(discover_outcome_intents(active_page, &pages))
}

/// Assemble `list_view` from reader pages and detail projections keyed by
/// intent ID. This function performs no journal reads or detail computation.
pub fn build_outcome_list(
    active_page: &Value,
    follow_pages: &[Value],
    details: &BTreeMap<String, Value>,
    limit: usize,
) -> Result<Value, String> {
    if !(1..=MAX_ACTIVE).contains(&limit) {
        return Err(format!("limit must be between 1 and {MAX_ACTIVE}"));
    }
    let discovery = discover_outcome_intents(active_page, follow_pages);
    let total = discovery.candidates.len();
    let selected = discovery.candidates.iter().take(limit);
    let mut rows = Vec::new();
    for candidate in selected {
        let intent_id = candidate["intent_id"]
            .as_str()
            .ok_or("discovered candidate has invalid intent ID")?;
        let detail = details
            .get(intent_id)
            .ok_or_else(|| format!("missing detail view for intent {intent_id}"))?;
        let fallback = candidate.get("last_event").filter(|value| !value.is_null());
        rows.push(compact_outcome_list_row(detail, fallback));
    }
    let omitted = total.saturating_sub(rows.len());
    let mut reasons = Vec::new();
    if omitted > 0 {
        reasons.push("limit");
    }
    if discovery.scan_truncated {
        reasons.push("journal scan bound");
    }
    if discovery.gap.is_some() {
        reasons.push("sequence gap");
    }
    Ok(serde_json::json!({
        "schema": VIEW_SCHEMA,
        "kind": "list",
        "count": rows.len(),
        "total": total,
        "truncated": omitted > 0 || discovery.scan_truncated,
        "cursor": active_page.get("cursor"),
        "intents": rows,
        "omitted": {
            "intents": omitted,
            "scan_truncated": discovery.scan_truncated,
            "gap": discovery.gap,
            "reason": if reasons.is_empty() { "none".to_owned() } else { reasons.join(", ") },
        },
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reaching_the_twenty_page_bound_preserves_scan_warning() {
        let pages = (1..=MAX_LIST_SCAN_PAGES)
            .map(|cursor| serde_json::json!({"cursor":cursor,"more":true,"records":[]}))
            .collect::<Vec<_>>();
        let discovery = discover_outcome_intents(&serde_json::json!({"intents": []}), &pages);
        assert!(discovery.scan_truncated);
    }

    #[test]
    fn missing_follow_evidence_does_not_claim_a_complete_scan() {
        let discovery = discover_outcome_intents(&serde_json::json!({"intents": []}), &[]);
        assert!(discovery.scan_truncated);
    }

    #[test]
    fn list_builder_rejects_invalid_bounds_and_missing_selected_details() {
        let active = serde_json::json!({"intents": [{"intent_id":"i","last_seq":1}]});
        let pages = [serde_json::json!({"cursor":1,"more":false,"records":[]})];
        assert!(build_outcome_list(&active, &pages, &BTreeMap::new(), 0).is_err());
        assert!(build_outcome_list(&active, &pages, &BTreeMap::new(), 1).is_err());
    }

    #[test]
    fn journal_reader_feeds_bounded_outcome_discovery() {
        let fixture: Value = serde_json::from_str(include_str!(
            "../../../noncore/outcome-journal/fixtures/follow.v1.json"
        ))
        .unwrap();
        let journal = fixture["cases"]
            .as_array()
            .unwrap()
            .iter()
            .find(|case| case["name"] == "paged")
            .unwrap()["journal"]
            .as_str()
            .unwrap();
        let scan = ozagia_outcome_journal::scan_bytes(Some(journal.as_bytes())).unwrap();
        let discovery =
            discover_outcome_intents_from_journal(&serde_json::json!({"intents": []}), &scan)
                .unwrap();
        assert_eq!(discovery.candidates.len(), 2);
        assert_eq!(discovery.candidates[0]["intent_id"], "intent-2");
        assert_eq!(discovery.candidates[0]["last_seq"], 5);
        assert_eq!(discovery.candidates[1]["intent_id"], "intent-1");
        assert_eq!(discovery.candidates[1]["last_seq"], 4);
        assert!(!discovery.scan_truncated);
    }
}
