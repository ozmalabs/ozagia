//! Deterministic aperture catalog resolution from caller-supplied TOML.
//!
//! Repository discovery and filesystem access belong to the host. This module
//! accepts already-read, root-relative override names and contents, merges
//! built-ins using Python's recursive table/list replacement rules, and
//! validates every resolved definition.

use std::{collections::BTreeMap, path::Path};

use serde_json::{Map, Value};

use crate::{validate_aperture, ApertureError};

pub const MAX_APERTURE_SOURCE_FILES: usize = 128;
pub const MAX_APERTURE_SOURCE_BYTES: usize = 1024 * 1024;
pub const MAX_APERTURE_TOTAL_SOURCE_BYTES: usize = 4 * 1024 * 1024;

const BUILTINS: &str = include_str!("../fixtures/builtin-apertures.v1.json");

fn error(field: &str, message: impl Into<String>) -> ApertureError {
    ApertureError(format!("{field}: {}", message.into()))
}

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

/// Parse and apply repository aperture files supplied as `(path, bytes)`.
///
/// The caller owns secure root selection and directory enumeration and should
/// obtain bytes through a bounded filesystem read. This function filters
/// `.toml` sources, applies them in path order, fills an omitted ID from the
/// filename, recursively overlays tables on the matching built-in, and
/// validates the resulting definition. It caps inputs at 128 files, 1 MiB per
/// file and 4 MiB total.
pub fn repo_apertures_from_sources<I, P, B>(
    sources: I,
) -> Result<BTreeMap<String, Value>, ApertureError>
where
    I: IntoIterator<Item = (P, B)>,
    P: Into<String>,
    B: AsRef<[u8]>,
{
    let mut sources = sources
        .into_iter()
        .map(|(path, bytes)| (path.into(), bytes))
        .filter(|(path, _)| path.ends_with(".toml"))
        .collect::<Vec<_>>();
    sources.sort_by(|left, right| left.0.cmp(&right.0));
    if sources.len() > MAX_APERTURE_SOURCE_FILES {
        return Err(error(
            "apertures",
            format!("exceeds {MAX_APERTURE_SOURCE_FILES} source files"),
        ));
    }

    let builtins = builtin_apertures()?;
    let mut output = BTreeMap::new();
    let mut total_bytes = 0usize;
    for (path, bytes) in sources {
        let bytes = bytes.as_ref();
        if bytes.len() > MAX_APERTURE_SOURCE_BYTES {
            return Err(ApertureError(format!(
                "{path}: exceeds the {MAX_APERTURE_SOURCE_BYTES}-byte read limit"
            )));
        }
        total_bytes = total_bytes.saturating_add(bytes.len());
        if total_bytes > MAX_APERTURE_TOTAL_SOURCE_BYTES {
            return Err(error(
                "apertures",
                format!("exceeds the {MAX_APERTURE_TOTAL_SOURCE_BYTES}-byte total limit"),
            ));
        }
        let source = std::str::from_utf8(bytes)
            .map_err(|error| ApertureError(format!("{path}: {error}")))?;
        let parsed: toml::Value =
            toml::from_str(source).map_err(|error| ApertureError(format!("{path}: {error}")))?;
        let mut definition = toml_to_json(parsed);
        let data = definition
            .as_object_mut()
            .ok_or_else(|| error("aperture", "must be a table/object"))?;
        if !data.contains_key("id") {
            let stem = Path::new(&path)
                .file_stem()
                .and_then(|stem| stem.to_str())
                .ok_or_else(|| ApertureError(format!("{path}: invalid aperture filename")))?;
            data.insert("id".to_owned(), Value::String(stem.to_owned()));
        }
        let base = data
            .get("id")
            .and_then(Value::as_str)
            .and_then(|id| builtins.get(id))
            .cloned()
            .unwrap_or_else(|| Value::Object(Map::new()));
        definition = merge_json(&base, &definition);
        let definition = validate_aperture(&definition)
            .map_err(|error| ApertureError(format!("{path}: {error}")))?;
        output.insert(definition["id"].as_str().unwrap().to_owned(), definition);
    }
    Ok(output)
}

/// Discover and load repository apertures below `root` using bounded,
/// no-follow filesystem operations. A missing aperture directory yields an
/// empty map. The Unix backend rejects symlinked path components; other
/// platforms currently fail closed through `ozagia-fs`.
pub fn repo_apertures(root: impl AsRef<Path>) -> Result<BTreeMap<String, Value>, ApertureError> {
    use std::ffi::OsStr;

    let root = root.as_ref();
    let directory = root.join("ozagia/apertures");
    let names = match ozagia_fs::read_dir_names(root, &directory, 4096) {
        Ok(names) => names,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            return Ok(BTreeMap::new());
        }
        Err(error) => {
            return Err(ApertureError(format!("{}: {error}", directory.display())));
        }
    };

    let mut sources = Vec::new();
    let mut total_bytes = 0usize;
    for name in names {
        if Path::new(&name).extension() != Some(OsStr::new("toml")) {
            continue;
        }
        if sources.len() >= MAX_APERTURE_SOURCE_FILES {
            return Err(error(
                "apertures",
                format!("exceeds {MAX_APERTURE_SOURCE_FILES} source files"),
            ));
        }
        name.to_str()
            .ok_or_else(|| error("apertures", "source filename is not valid UTF-8"))?;
        let path = directory.join(&name);
        let bytes = ozagia_fs::read_bytes(root, &path, MAX_APERTURE_SOURCE_BYTES as i64)
            .map_err(|error| ApertureError(format!("{}: {error}", path.display())))?;
        total_bytes = total_bytes.saturating_add(bytes.len());
        if total_bytes > MAX_APERTURE_TOTAL_SOURCE_BYTES {
            return Err(error(
                "apertures",
                format!("exceeds the {MAX_APERTURE_TOTAL_SOURCE_BYTES}-byte total limit"),
            ));
        }
        sources.push((path.to_string_lossy().into_owned(), bytes));
    }
    repo_apertures_from_sources(sources)
}

fn merge_json(base: &Value, override_value: &Value) -> Value {
    match (base.as_object(), override_value.as_object()) {
        (Some(base), Some(override_object)) => {
            let mut merged = base.clone();
            for (key, value) in override_object {
                let next = match merged.get(key) {
                    Some(existing) => merge_json(existing, value),
                    None => value.clone(),
                };
                merged.insert(key.clone(), next);
            }
            Value::Object(merged)
        }
        _ => override_value.clone(),
    }
}

fn toml_to_json(value: toml::Value) -> Value {
    match value {
        toml::Value::String(value) => Value::String(value),
        toml::Value::Integer(value) => Value::Number(value.into()),
        toml::Value::Float(value) => serde_json::Number::from_f64(value)
            .map(Value::Number)
            .unwrap_or_else(|| Value::Object(Map::new())),
        toml::Value::Boolean(value) => Value::Bool(value),
        // Python tomllib returns date/time objects, which aperture fields
        // reject. Keep a non-string/non-number JSON shape instead of turning
        // them into strings during serde conversion.
        toml::Value::Datetime(_) => Value::Object(Map::new()),
        toml::Value::Array(values) => Value::Array(values.into_iter().map(toml_to_json).collect()),
        toml::Value::Table(values) => Value::Object(
            values
                .into_iter()
                .map(|(key, value)| (key, toml_to_json(value)))
                .collect(),
        ),
    }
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
