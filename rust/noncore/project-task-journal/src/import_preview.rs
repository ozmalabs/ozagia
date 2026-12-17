//! Pure, deterministic projection of imported task rows before journal writes.
use crate::{SourceRevisionVector, TaskAddress};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::BTreeSet;

pub const SCHEMA: &str = "ozagia.project-task-import-preview.v1";

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RowStatus {
    Ready,
    Unresolved,
    Rejected,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ImportRow {
    pub source_id: String,
    pub status: RowStatus,
    pub task: Option<TaskAddress>,
    pub source_revisions: SourceRevisionVector,
    pub detail: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ImportPreview {
    pub schema: String,
    pub source_revisions: SourceRevisionVector,
    pub rows: Vec<ImportRow>,
    pub digest: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PreviewError {
    EmptySourceId,
    DuplicateSourceId(String),
    InvalidRow(String),
    InvalidRevision,
}

/// Build a stable preview without writing or discarding unresolved/rejected rows.
pub fn build_preview(
    rows: Vec<ImportRow>,
    source_revisions: SourceRevisionVector,
) -> Result<ImportPreview, PreviewError> {
    let valid_revision = |revisions: &SourceRevisionVector| {
        !revisions.is_empty()
            && revisions.iter().all(|(source, revision)| {
                !source.trim().is_empty()
                    && !revision.trim().is_empty()
                    && !source.chars().any(char::is_control)
                    && !revision.chars().any(char::is_control)
            })
    };
    if !valid_revision(&source_revisions) {
        return Err(PreviewError::InvalidRevision);
    }
    let mut ids = BTreeSet::new();
    for row in &rows {
        if row.source_id.trim().is_empty()
            || row.source_id.trim() != row.source_id
            || row.source_id.chars().any(char::is_control)
        {
            return Err(PreviewError::EmptySourceId);
        }
        if !valid_revision(&row.source_revisions) {
            return Err(PreviewError::InvalidRevision);
        }
        if let Some(task) = &row.task {
            if [
                &task.portfolio_id,
                &task.project_id,
                &task.plan_id,
                &task.task_id,
            ]
            .iter()
            .any(|part| {
                part.trim().is_empty()
                    || part.trim() != part.as_str()
                    || part.chars().any(char::is_control)
            }) {
                return Err(PreviewError::InvalidRow(row.source_id.clone()));
            }
        }
        if !ids.insert(row.source_id.clone()) {
            return Err(PreviewError::DuplicateSourceId(row.source_id.clone()));
        }
        match &row.status {
            RowStatus::Ready if row.task.is_none() || row.detail.is_some() => {
                return Err(PreviewError::InvalidRow(row.source_id.clone()))
            }
            RowStatus::Unresolved | RowStatus::Rejected
                if row.detail.as_deref().unwrap_or("").trim().is_empty() =>
            {
                return Err(PreviewError::InvalidRow(row.source_id.clone()))
            }
            _ => {}
        }
    }
    // serde_json's default map representation sorts object keys; this is a
    // compact canonical object so consumers can reproduce the digest.
    let payload = serde_json::to_vec(&serde_json::json!({
        "rows": rows,
        "schema": SCHEMA,
        "source_revisions": source_revisions,
    }))
    .expect("preview serialization is infallible");
    let digest = format!(
        "sha256:{}",
        Sha256::digest(payload)
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect::<String>()
    );
    Ok(ImportPreview {
        schema: SCHEMA.into(),
        source_revisions,
        rows,
        digest,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    fn task(id: &str) -> TaskAddress {
        TaskAddress {
            portfolio_id: "ozma".into(),
            project_id: "ozagia".into(),
            plan_id: "bootstrap".into(),
            task_id: id.into(),
        }
    }
    fn revisions() -> SourceRevisionVector {
        BTreeMap::from([("plan".into(), "rev-1".into())])
    }

    #[test]
    fn preview_retains_ready_unresolved_rejected_rows_and_is_deterministic() {
        let rows = vec![
            ImportRow {
                source_id: "task:1".into(),
                status: RowStatus::Ready,
                task: Some(task("1")),
                source_revisions: revisions(),
                detail: None,
            },
            ImportRow {
                source_id: "task:2".into(),
                status: RowStatus::Unresolved,
                task: None,
                source_revisions: revisions(),
                detail: Some("dependency token is prose".into()),
            },
            ImportRow {
                source_id: "task:3".into(),
                status: RowStatus::Rejected,
                task: None,
                source_revisions: revisions(),
                detail: Some("invalid namespace".into()),
            },
        ];
        let first = build_preview(rows.clone(), revisions()).unwrap();
        let second = build_preview(rows, revisions()).unwrap();
        assert_eq!(first, second);
        assert_eq!(first.rows.len(), 3);
        assert_eq!(first.digest, second.digest);
        assert_eq!(first.rows[1].source_id, "task:2");
        assert_eq!(first.rows[2].status, RowStatus::Rejected);
        let fixture: ImportPreview =
            serde_json::from_str(include_str!("../fixtures/import-preview.v1.json")).unwrap();
        assert_eq!(fixture, first);
    }

    #[test]
    fn preview_refuses_ambiguous_source_ids_and_invalid_row_shapes() {
        let row = ImportRow {
            source_id: "task:1".into(),
            status: RowStatus::Ready,
            task: Some(task("1")),
            source_revisions: revisions(),
            detail: None,
        };
        assert_eq!(
            build_preview(vec![row.clone(), row], revisions()),
            Err(PreviewError::DuplicateSourceId("task:1".into()))
        );
        assert!(matches!(
            build_preview(
                vec![ImportRow {
                    source_id: "task:2".into(),
                    status: RowStatus::Unresolved,
                    task: None,
                    source_revisions: revisions(),
                    detail: None
                }],
                revisions()
            ),
            Err(PreviewError::InvalidRow(_))
        ));
    }

    #[test]
    fn preview_digest_changes_with_source_revision_and_rejects_missing_provenance() {
        let row = ImportRow {
            source_id: "task:1".into(),
            status: RowStatus::Ready,
            task: Some(task("1")),
            source_revisions: revisions(),
            detail: None,
        };
        let a = build_preview(vec![row.clone()], revisions()).unwrap();
        let changed = BTreeMap::from([("plan".into(), "rev-2".into())]);
        let b = build_preview(vec![row], changed).unwrap();
        assert_ne!(a.digest, b.digest);
        assert_eq!(
            build_preview(vec![], BTreeMap::new()),
            Err(PreviewError::InvalidRevision)
        );
    }
}
