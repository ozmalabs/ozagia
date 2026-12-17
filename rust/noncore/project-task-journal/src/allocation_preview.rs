//! Deterministic resource-allocation preview over an existing B1 queue.
//!
//! This is a pure projection: caller-supplied estimates are applied in B1's
//! candidate order against caller-supplied shared pools. Nothing is reserved,
//! journaled, authorized, or dispatched.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

pub const ALLOCATION_PREVIEW_SCHEMA: &str = "ozagia.portfolio-allocation-preview.v1";

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct ResourceEstimate {
    pub project: String,
    pub task_id: String,
    pub budget: Option<u64>,
    pub capacity: Option<u64>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct AllocationRequest {
    pub expected_snapshot_digest: String,
    pub budget_available: u64,
    pub budget_unit: String,
    pub capacity_available: u64,
    pub capacity_unit: String,
    pub estimates: Vec<ResourceEstimate>,
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum CandidateDisposition {
    AllocatedInPreview,
    BudgetUnavailable,
    CapacityUnavailable,
    EstimateUnknown,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct CandidatePreview {
    pub id: String,
    pub project: String,
    pub status: String,
    pub readiness: String,
    pub blockers: Vec<String>,
    pub budget_required: Option<u64>,
    pub capacity_required: Option<u64>,
    pub disposition: CandidateDisposition,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct AllocationWarning {
    pub code: String,
    pub project: Option<String>,
    pub task_id: Option<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct AllocationPreview {
    pub schema: String,
    pub mode: String,
    pub snapshot_digest: String,
    pub budget_unit: String,
    pub budget_available: u64,
    pub budget_remaining: u64,
    pub capacity_unit: String,
    pub capacity_available: u64,
    pub capacity_remaining: u64,
    pub candidates: Vec<CandidatePreview>,
    pub warnings: Vec<AllocationWarning>,
    pub blocked: Vec<Value>,
    pub unknown: Vec<Value>,
    pub verified_done: Vec<Value>,
    pub ambiguous: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AllocationError {
    InvalidQueue,
    SnapshotMismatch,
    InvalidPool,
    InvalidEstimate,
    DuplicateEstimate,
    EstimateForNonCandidate,
}

fn valid_text(text: &str) -> bool {
    !text.trim().is_empty() && text.trim() == text && !text.chars().any(char::is_control)
}

fn terminal(status: &str) -> bool {
    let status = status.trim().to_ascii_lowercase();
    status.starts_with("done") || status.starts_with("complete")
}

fn rows(queue: &Value, name: &str) -> Result<Vec<Value>, AllocationError> {
    match queue.get(name) {
        Some(value) => value
            .as_array()
            .cloned()
            .ok_or(AllocationError::InvalidQueue),
        None => Ok(Vec::new()),
    }
}

fn validate_passthrough_rows(
    rows: &[Value],
    scope: &BTreeSet<String>,
) -> Result<(), AllocationError> {
    let mut previous_id: Option<&str> = None;
    for row in rows {
        let id = row
            .get("id")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let project = row
            .get("project")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let status = row
            .get("status")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let readiness = row
            .get("readiness")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let blockers = row
            .get("blockers")
            .and_then(Value::as_array)
            .ok_or(AllocationError::InvalidQueue)?;
        if !valid_text(id)
            || !valid_text(project)
            || !valid_text(status)
            || !valid_text(readiness)
            || !scope.contains(project)
            || blockers
                .iter()
                .any(|blocker| blocker.as_str().map_or(true, |value| !valid_text(value)))
            || previous_id.is_some_and(|previous| previous >= id)
        {
            return Err(AllocationError::InvalidQueue);
        }
        previous_id = Some(id);
    }
    Ok(())
}

/// Build a deterministic greedy preview without changing B1 classification.
/// Candidate order must be the sorted order emitted by `portfolio-queue`.
pub fn preview(
    queue: &Value,
    request: &AllocationRequest,
) -> Result<AllocationPreview, AllocationError> {
    if queue.get("schema").and_then(Value::as_str) != Some("ozagia.portfolio-queue.v1") {
        return Err(AllocationError::InvalidQueue);
    }
    let snapshot = queue
        .get("snapshot_digest")
        .and_then(Value::as_str)
        .filter(|value| valid_text(value))
        .ok_or(AllocationError::InvalidQueue)?;
    if !valid_text(&request.expected_snapshot_digest)
        || snapshot != request.expected_snapshot_digest
    {
        return Err(AllocationError::SnapshotMismatch);
    }
    if !valid_text(&request.budget_unit) || !valid_text(&request.capacity_unit) {
        return Err(AllocationError::InvalidPool);
    }

    let scope = queue
        .get("scope")
        .and_then(Value::as_array)
        .ok_or(AllocationError::InvalidQueue)?;
    let mut scope_ids = BTreeSet::new();
    for project in scope {
        let project = project.as_str().ok_or(AllocationError::InvalidQueue)?;
        if !valid_text(project) || !scope_ids.insert(project.to_owned()) {
            return Err(AllocationError::InvalidQueue);
        }
    }
    if scope_ids.is_empty() {
        return Err(AllocationError::InvalidQueue);
    }
    let candidates = rows(queue, "candidates")?;
    let blocked = rows(queue, "blocked")?;
    let unknown = rows(queue, "unknown")?;
    let verified_done = rows(queue, "verified_done")?;
    let ambiguous = queue
        .get("ambiguous")
        .map(|value| {
            value
                .as_array()
                .and_then(|rows| {
                    rows.iter()
                        .map(|row| row.as_str().map(str::to_owned))
                        .collect::<Option<Vec<_>>>()
                })
                .ok_or(AllocationError::InvalidQueue)
        })
        .transpose()?
        .unwrap_or_default();
    if ambiguous.iter().any(|id| !valid_text(id))
        || ambiguous.windows(2).any(|pair| pair[0] >= pair[1])
    {
        return Err(AllocationError::InvalidQueue);
    }
    validate_passthrough_rows(&blocked, &scope_ids)?;
    validate_passthrough_rows(&unknown, &scope_ids)?;
    validate_passthrough_rows(&verified_done, &scope_ids)?;

    let mut candidate_keys = BTreeSet::new();
    let mut previous_id: Option<&str> = None;
    for row in &candidates {
        let id = row
            .get("id")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let project = row
            .get("project")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let status = row
            .get("status")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let readiness = row
            .get("readiness")
            .and_then(Value::as_str)
            .ok_or(AllocationError::InvalidQueue)?;
        let blockers = row
            .get("blockers")
            .and_then(Value::as_array)
            .ok_or(AllocationError::InvalidQueue)?;
        if !valid_text(id)
            || !valid_text(project)
            || !valid_text(status)
            || !valid_text(readiness)
            || !scope_ids.contains(project)
            || terminal(status)
            || status == "unknown"
            || !matches!(readiness, "unblocked_unknown" | "unknown")
            || !blockers.is_empty()
            || previous_id.is_some_and(|previous| previous >= id)
            || !candidate_keys.insert((project.to_owned(), id.to_owned()))
        {
            return Err(AllocationError::InvalidQueue);
        }
        previous_id = Some(id);
    }
    let mut classified_ids: BTreeSet<String> = candidate_keys
        .iter()
        .map(|(_, task_id)| task_id.clone())
        .collect();
    for row in blocked.iter().chain(&unknown).chain(&verified_done) {
        let id = row["id"].as_str().ok_or(AllocationError::InvalidQueue)?;
        if !classified_ids.insert(id.to_owned()) {
            return Err(AllocationError::InvalidQueue);
        }
    }
    if ambiguous.iter().any(|id| classified_ids.contains(id)) {
        return Err(AllocationError::InvalidQueue);
    }

    let mut estimate_map = BTreeMap::new();
    for estimate in &request.estimates {
        if !valid_text(&estimate.project) || !valid_text(&estimate.task_id) {
            return Err(AllocationError::InvalidEstimate);
        }
        let key = (estimate.project.clone(), estimate.task_id.clone());
        if !candidate_keys.contains(&key) {
            return Err(AllocationError::EstimateForNonCandidate);
        }
        if estimate_map.insert(key, estimate).is_some() {
            return Err(AllocationError::DuplicateEstimate);
        }
    }

    let mut budget_remaining = request.budget_available;
    let mut capacity_remaining = request.capacity_available;
    let mut candidate_results = Vec::with_capacity(candidates.len());
    let mut warnings = vec![AllocationWarning {
        code: "allocation_is_preview_only".into(),
        project: None,
        task_id: None,
    }];
    for row in candidates {
        let id = row["id"].as_str().expect("validated candidate id");
        let project = row["project"]
            .as_str()
            .expect("validated candidate project");
        let key = (project.to_owned(), id.to_owned());
        let estimate = estimate_map.get(&key).copied();
        let budget = estimate.and_then(|value| value.budget);
        let capacity = estimate.and_then(|value| value.capacity);
        let disposition = match (budget, capacity) {
            (Some(budget), Some(capacity))
                if budget <= budget_remaining && capacity <= capacity_remaining =>
            {
                budget_remaining -= budget;
                capacity_remaining -= capacity;
                CandidateDisposition::AllocatedInPreview
            }
            (Some(budget), Some(_)) if budget > budget_remaining => {
                CandidateDisposition::BudgetUnavailable
            }
            (Some(_), Some(_)) => CandidateDisposition::CapacityUnavailable,
            _ => CandidateDisposition::EstimateUnknown,
        };
        if row["readiness"] == "unknown" {
            warnings.push(AllocationWarning {
                code: "b1_readiness_unknown_preserved".into(),
                project: Some(project.to_owned()),
                task_id: Some(id.to_owned()),
            });
        }
        let warning_code = match disposition {
            CandidateDisposition::AllocatedInPreview => None,
            CandidateDisposition::BudgetUnavailable => Some("budget_unavailable"),
            CandidateDisposition::CapacityUnavailable => Some("capacity_unavailable"),
            CandidateDisposition::EstimateUnknown => Some("resource_estimate_unknown"),
        };
        if let Some(code) = warning_code {
            warnings.push(AllocationWarning {
                code: code.to_owned(),
                project: Some(project.to_owned()),
                task_id: Some(id.to_owned()),
            });
        }
        candidate_results.push(CandidatePreview {
            id: id.to_owned(),
            project: project.to_owned(),
            status: row["status"]
                .as_str()
                .expect("validated candidate status")
                .to_owned(),
            readiness: row["readiness"]
                .as_str()
                .expect("validated candidate readiness")
                .to_owned(),
            blockers: Vec::new(),
            budget_required: budget,
            capacity_required: capacity,
            disposition,
        });
    }

    Ok(AllocationPreview {
        schema: ALLOCATION_PREVIEW_SCHEMA.to_owned(),
        mode: "preview_no_reservation".to_owned(),
        snapshot_digest: snapshot.to_owned(),
        budget_unit: request.budget_unit.clone(),
        budget_available: request.budget_available,
        budget_remaining,
        capacity_unit: request.capacity_unit.clone(),
        capacity_available: request.capacity_available,
        capacity_remaining,
        candidates: candidate_results,
        warnings,
        blocked,
        unknown,
        verified_done,
        ambiguous,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn allocation_fixture_preserves_b1_classes_and_greedily_previews_shared_pools() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/allocation-preview.v1.json")).unwrap();
        assert_eq!(
            fixture["schema"],
            "ozagia.portfolio-allocation-preview-fixture.v1"
        );
        let request: AllocationRequest =
            serde_json::from_value(fixture["request"].clone()).unwrap();
        let result = preview(&fixture["queue"], &request).unwrap();
        assert_eq!(serde_json::to_value(&result).unwrap(), fixture["expected"]);
        assert_eq!(result.mode, "preview_no_reservation");
        assert_eq!(result.candidates[0].readiness, "unblocked_unknown");
        assert_eq!(result.candidates[2].readiness, "unknown");
        assert_eq!(result.blocked.len(), 1);
        assert_eq!(result.unknown.len(), 1);
        assert_eq!(result.verified_done.len(), 1);
        assert_eq!(result.ambiguous, ["Q"]);
        assert_eq!(
            result
                .warnings
                .iter()
                .map(|warning| warning.code.as_str())
                .collect::<Vec<_>>(),
            [
                "allocation_is_preview_only",
                "budget_unavailable",
                "b1_readiness_unknown_preserved",
                "resource_estimate_unknown",
            ]
        );
    }

    #[test]
    fn allocation_preview_rejects_stale_unsorted_duplicate_and_mistyped_inputs() {
        let fixture: Value =
            serde_json::from_str(include_str!("../fixtures/allocation-preview.v1.json")).unwrap();
        let request: AllocationRequest =
            serde_json::from_value(fixture["request"].clone()).unwrap();
        let mut stale = request.clone();
        stale.expected_snapshot_digest = "sha256:stale".into();
        assert_eq!(
            preview(&fixture["queue"], &stale),
            Err(AllocationError::SnapshotMismatch)
        );

        let mut unsorted = fixture["queue"].clone();
        unsorted["candidates"].as_array_mut().unwrap().reverse();
        assert_eq!(
            preview(&unsorted, &request),
            Err(AllocationError::InvalidQueue)
        );

        let mut duplicate = request.clone();
        duplicate.estimates.push(duplicate.estimates[0].clone());
        assert_eq!(
            preview(&fixture["queue"], &duplicate),
            Err(AllocationError::DuplicateEstimate)
        );

        let mut extra = request.clone();
        extra.estimates.push(ResourceEstimate {
            project: "sdk".into(),
            task_id: "missing".into(),
            budget: Some(1),
            capacity: Some(1),
        });
        assert_eq!(
            preview(&fixture["queue"], &extra),
            Err(AllocationError::EstimateForNonCandidate)
        );

        let mut duplicate_class = fixture["queue"].clone();
        let blocked_row = duplicate_class["blocked"][0].clone();
        duplicate_class["unknown"]
            .as_array_mut()
            .unwrap()
            .push(blocked_row);
        assert_eq!(
            preview(&duplicate_class, &request),
            Err(AllocationError::InvalidQueue)
        );

        let mut empty_scope = fixture["queue"].clone();
        empty_scope["scope"] = serde_json::json!([]);
        assert_eq!(
            preview(&empty_scope, &request),
            Err(AllocationError::InvalidQueue)
        );
    }
}
