//! Pure bytes-to-section parsing and merge contract for Python config sections.
use std::collections::BTreeMap;

/// Stable category for an input-source parsing error.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SectionErrorKind {
    InvalidUtf8,
    InvalidToml,
    NonTable,
}

impl SectionErrorKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::InvalidUtf8 => "invalid_utf8",
            Self::InvalidToml => "invalid_toml",
            Self::NonTable => "non_table",
        }
    }
}

/// Error attributed to the supplied repo or legacy byte layer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SectionError {
    pub source: &'static str,
    pub kind: SectionErrorKind,
    /// Exact for non-table errors; parser wording is implementation-specific.
    pub message: String,
}

/// Parsed section values, legacy-over-repo merge, origins, and raw source tables.
#[derive(Debug, Clone, PartialEq)]
pub struct ConfigSection {
    pub name: String,
    pub values: toml::Table,
    pub sources: BTreeMap<String, &'static str>,
    pub values_by_source: BTreeMap<&'static str, toml::Table>,
    pub errors: Vec<SectionError>,
}

/// Parse optional repo and legacy TOML bytes and merge one named table.
///
/// The repo layer is applied first and legacy second. Parsing failures are
/// returned as per-source errors while the other source remains usable.
/// This function performs no file, environment, or process access.
pub fn parse_config_section(
    section: &str,
    repo: Option<&[u8]>,
    legacy: Option<&[u8]>,
) -> ConfigSection {
    let mut result = ConfigSection {
        name: section.to_owned(),
        values: toml::Table::new(),
        sources: BTreeMap::new(),
        values_by_source: BTreeMap::new(),
        errors: Vec::new(),
    };
    for (source, bytes) in [("repo", repo), ("legacy", legacy)] {
        let Some(bytes) = bytes else { continue };
        let text = match std::str::from_utf8(bytes) {
            Ok(text) => text,
            Err(error) => {
                result.errors.push(SectionError {
                    source,
                    kind: SectionErrorKind::InvalidUtf8,
                    message: error.to_string(),
                });
                continue;
            }
        };
        let document: toml::Value = match toml::from_str(text) {
            Ok(document) => document,
            Err(error) => {
                result.errors.push(SectionError {
                    source,
                    kind: SectionErrorKind::InvalidToml,
                    message: error.to_string(),
                });
                continue;
            }
        };
        let Some(value) = document.get(section) else {
            continue;
        };
        let Some(table) = value.as_table() else {
            result.errors.push(SectionError {
                source,
                kind: SectionErrorKind::NonTable,
                message: format!("[{section}] must be a table"),
            });
            continue;
        };
        let table = table.clone();
        for (key, value) in &table {
            result.values.insert(key.clone(), value.clone());
            result.sources.insert(key.clone(), source);
        }
        result.values_by_source.insert(source, table);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    #[test]
    fn shared_section_fixtures() {
        let root = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../fixtures/config-section/"
        );
        let manifest = std::fs::read_to_string(format!("{root}manifest.tsv")).unwrap();
        let mut cases = 0;
        for line in manifest
            .lines()
            .filter(|line| !line.is_empty() && !line.starts_with('#'))
        {
            let fields: Vec<_> = line.split('|').collect();
            assert_eq!(fields.len(), 7, "{line}");
            let load =
                |name: &str| (name != "-").then(|| std::fs::read(format!("{root}{name}")).unwrap());
            let repo = load(fields[1]);
            let legacy = load(fields[2]);
            let actual = parse_config_section("runtime", repo.as_deref(), legacy.as_deref());
            let values = serde_json::to_value(&actual.values).unwrap();
            let origins = serde_json::to_value(&actual.sources).unwrap();
            let raw = serde_json::to_value(&actual.values_by_source).unwrap();
            let errors: Vec<Value> = actual
                .errors
                .iter()
                .map(|error| {
                    let mut item = json!({"source": error.source, "kind": error.kind.as_str()});
                    if error.kind == SectionErrorKind::NonTable {
                        item["message"] = json!(error.message);
                    }
                    item
                })
                .collect();
            let expected_values: Value = serde_json::from_str(fields[3]).unwrap();
            let expected_origins: Value = serde_json::from_str(fields[4]).unwrap();
            let expected_raw: Value = serde_json::from_str(fields[5]).unwrap();
            let expected_errors: Vec<Value> = serde_json::from_str(fields[6]).unwrap();
            assert_eq!(values, expected_values, "{} values", fields[0]);
            assert_eq!(origins, expected_origins, "{} origins", fields[0]);
            assert_eq!(raw, expected_raw, "{} raw", fields[0]);
            assert_eq!(errors, expected_errors, "{} errors", fields[0]);
            cases += 1;
        }
        assert_eq!(cases, 6);
    }
}
