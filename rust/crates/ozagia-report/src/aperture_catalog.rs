//! Deterministic aperture catalog resolution from caller-supplied TOML.
//!
//! Repository discovery and filesystem access belong to the host. This module
//! accepts already-read, root-relative override names and contents, merges
//! built-ins using Python's recursive table/list replacement rules, and
//! validates every resolved definition.

use std::collections::BTreeMap;

use serde_json::{Map, Value};

use crate::{validate_aperture, ApertureError};

const BUILTINS: &str = include_str!("../fixtures/builtin-apertures.v1.json");

fn catalog_error(message: impl Into<String>) -> ApertureError {
    ApertureError(message.into())
}

/// Return the validated built-in catalog keyed by aperture ID.
pub fn builtin_apertures() -> Result<BTreeMap<String, Value>, ApertureError> {
    let parsed: Value = serde_json::from_str(BUILTINS)
        .map_err(|error| catalog_error(format!("built-in aperture catalog: {error}")))?;
    let entries = parsed
        .as_object()
        .ok_or_else(|| catalog_error("built-in aperture catalog must be an object"))?;
    let mut output = BTreeMap::new();
    for (id, definition) in entries {
        let normalized = validate_aperture(definition)
            .map_err(|error| catalog_error(format!("built-in aperture {id}: {error}")))?;
        if normalized.get("id").and_then(Value::as_str) != Some(id.as_str()) {
            return Err(catalog_error(format!(
                "built-in aperture catalog key does not match id: {id}"
            )));
        }
        output.insert(id.clone(), normalized);
    }
    Ok(output)
}

/// Resolve built-ins and repository overrides.
///
/// Each item is `(filename, UTF-8 TOML contents)`, where filename is the
/// already-authorized basename of a `*.toml` file. The caller owns directory
/// discovery and safe bounded reads. Inputs are sorted by filename so duplicate
/// IDs resolve deterministically, matching the Python loader's sorted paths.
pub fn resolve_apertures(
    overrides: &[(String, String)],
) -> Result<BTreeMap<String, Value>, ApertureError> {
    let builtins = builtin_apertures()?;
    let mut output = builtins.clone();
    let mut ordered = overrides.iter().collect::<Vec<_>>();
    ordered.sort_by(|left, right| left.0.cmp(&right.0));

    for (filename, contents) in ordered {
        if filename.contains('/') || filename.contains('\\') {
            return Err(catalog_error(format!(
                "{filename}: expected a basename, not a path"
            )));
        }
        let stem = filename
            .strip_suffix(".toml")
            .filter(|stem| !stem.is_empty())
            .ok_or_else(|| catalog_error(format!("{filename}: expected a *.toml filename")))?;
        let parsed: toml::Value = toml::from_str(contents)
            .map_err(|error| catalog_error(format!("{filename}: {error}")))?;
        let data = serde_json::to_value(parsed)
            .map_err(|error| catalog_error(format!("{filename}: {error}")))?;
        let Some(mut data) = data.as_object().cloned() else {
            return Err(catalog_error(format!(
                "{filename}: aperture must be a table"
            )));
        };
        let id = match data.get("id") {
            None => stem.to_owned(),
            Some(Value::String(id)) => id.clone(),
            Some(_) => String::new(),
        };
        if !data.contains_key("id") {
            data.insert("id".to_owned(), Value::String(id.clone()));
        }
        let base = builtins
            .get(&id)
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default();
        let merged = merge_objects(base, data);
        let definition = validate_aperture(&Value::Object(merged))
            .map_err(|error| catalog_error(format!("{filename}: {error}")))?;
        let resolved_id = definition
            .get("id")
            .and_then(Value::as_str)
            .ok_or_else(|| catalog_error(format!("{filename}: id must be a string")))?;
        output.insert(resolved_id.to_owned(), definition);
    }
    Ok(output)
}

fn merge_objects(mut base: Map<String, Value>, overlay: Map<String, Value>) -> Map<String, Value> {
    for (key, value) in overlay {
        match (base.get_mut(&key), value) {
            (Some(Value::Object(existing)), Value::Object(replacement)) => {
                *existing = merge_objects(std::mem::take(existing), replacement);
            }
            (_, replacement) => {
                base.insert(key, replacement);
            }
        }
    }
    base
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builtins_are_valid_and_keyed_by_their_normalized_ids() {
        let catalog = builtin_apertures().unwrap();
        assert_eq!(catalog.len(), 5);
        for (id, aperture) in catalog {
            assert_eq!(aperture["id"], id);
        }
    }

    #[test]
    fn recursive_override_merges_tables_and_replaces_lists() {
        let catalog = resolve_apertures(&[(
            "architecture.toml".into(),
            "title = 'Local architecture'\n[limits]\nmax_nodes = 17\n".into(),
        )])
        .unwrap();
        let aperture = &catalog["architecture"];
        assert_eq!(aperture["title"], "Local architecture");
        assert_eq!(aperture["limits"]["max_nodes"], 17);
        assert_eq!(aperture["limits"]["max_edges"], 1200);
        assert_eq!(aperture["render"]["layout"], "layered");
    }

    #[test]
    fn list_override_replaces_builtin_list_and_custom_ids_start_empty() {
        let catalog = resolve_apertures(&[
            (
                "architecture.toml".into(),
                "[resolves]\nnodes = ['CustomNode']".into(),
            ),
            (
                "local.toml".into(),
                "title = 'Local'\n[resolves]\nnodes = ['LocalNode']".into(),
            ),
        ])
        .unwrap();
        assert_eq!(
            catalog["architecture"]["resolves"]["nodes"],
            serde_json::json!(["CustomNode"])
        );
        assert_eq!(
            catalog["local"]["resolves"]["nodes"],
            serde_json::json!(["LocalNode"])
        );
        assert_eq!(catalog["local"]["description"], "");
    }

    #[test]
    fn sorted_filename_order_and_duplicate_ids_are_stable() {
        let values = vec![
            ("z-last.toml".into(), "id = 'custom'\ntitle = 'last'".into()),
            (
                "a-first.toml".into(),
                "id = 'custom'\ntitle = 'first'".into(),
            ),
        ];
        let catalog = resolve_apertures(&values).unwrap();
        assert_eq!(catalog["custom"]["title"], "last");
    }

    #[test]
    fn malformed_overrides_fail_with_the_filename() {
        let error = resolve_apertures(&[("broken.toml".into(), "id = [".into())])
            .unwrap_err()
            .to_string();
        assert!(error.starts_with("broken.toml:"));
    }

    #[test]
    fn override_names_must_be_basenames() {
        let error = resolve_apertures(&[("nested/local.toml".into(), "title='x'".into())])
            .unwrap_err()
            .to_string();
        assert!(error.contains("expected a basename"));
    }
}
