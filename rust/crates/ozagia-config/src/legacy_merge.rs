//! Deterministic cross-file merge and provenance helpers for I0m.
//!
//! Callers parse and validate each source independently before constructing
//! `ValidatedSource`; this module never reads ambient paths or environment.
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SourceKind {
    Legacy,
    Registry,
}

/// Source values whose source-specific schema validation has already passed.
#[derive(Debug, Clone, PartialEq)]
pub struct ValidatedSource {
    pub path: PathBuf,
    pub kind: SourceKind,
    pub values: toml::Table,
    pub unmapped: Vec<(String, String)>,
}

/// Parsed source input used by `validate_then_merge`.
#[derive(Debug, Clone, PartialEq)]
pub struct SourceInput {
    pub path: PathBuf,
    pub values: toml::Table,
    pub unmapped: Vec<(String, String)>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct MergeResult {
    pub values: toml::Table,
    /// Sorted, de-duplicated union, matching Python `load_project_config`.
    pub unmapped: Vec<(String, String)>,
    pub adapter_base: Option<PathBuf>,
    pub active_path: Option<PathBuf>,
    pub legacy_path: Option<PathBuf>,
    pub registry_path: Option<PathBuf>,
    pub cross_environment_names: BTreeSet<String>,
    pub cross_relay_names: BTreeSet<String>,
}

fn names(table: Option<&toml::Value>) -> BTreeSet<String> {
    table
        .and_then(toml::Value::as_table)
        .map(|t| t.keys().cloned().collect())
        .unwrap_or_default()
}
fn named_merge(old: Option<&toml::Value>, new: &toml::Value) -> toml::Value {
    let mut out = old
        .and_then(toml::Value::as_table)
        .cloned()
        .unwrap_or_default();
    if let Some(incoming) = new.as_table() {
        for (name, value) in incoming {
            out.entry(name.clone()).or_insert_with(|| value.clone());
        }
    }
    toml::Value::Table(out)
}
fn merge_runtime(old: Option<&toml::Value>, new: &toml::Value) -> toml::Value {
    let mut out = old
        .and_then(toml::Value::as_table)
        .cloned()
        .unwrap_or_default();
    if let Some(incoming) = new.as_table() {
        for (key, value) in incoming {
            if matches!(key.as_str(), "services" | "tunnels") {
                out.insert(key.clone(), named_merge(out.get(key), value));
            } else {
                out.entry(key.clone()).or_insert_with(|| value.clone());
            }
        }
    }
    toml::Value::Table(out)
}
fn merge(legacy: &toml::Table, registry: &toml::Table) -> toml::Table {
    let mut out = legacy.clone();
    for (section, value) in registry {
        if matches!(section.as_str(), "environments" | "services" | "relays") {
            out.insert(section.clone(), named_merge(out.get(section), value));
        } else if section == "runtime" {
            out.insert(section.clone(), merge_runtime(out.get(section), value));
        } else if let Some(incoming) = value.as_table() {
            let dst = out
                .entry(section.clone())
                .or_insert_with(|| toml::Value::Table(toml::Table::new()));
            if let Some(dst) = dst.as_table_mut() {
                for (key, item) in incoming {
                    dst.entry(key.clone()).or_insert_with(|| item.clone());
                }
            }
        } else {
            out.entry(section.clone()).or_insert_with(|| value.clone());
        }
    }
    out
}

/// Merge already independently validated legacy and registry mappings.
/// `root` and all source paths are explicit. Pass names from the returned sets
/// to each source validator so cross-file environment/relay references work.
pub fn merge_validated_sources(
    root: &Path,
    legacy: Option<ValidatedSource>,
    registry: Option<ValidatedSource>,
) -> MergeResult {
    let legacy = legacy.filter(|s| s.kind == SourceKind::Legacy);
    let registry = registry.filter(|s| s.kind == SourceKind::Registry);
    let mut envs = BTreeSet::new();
    let mut relays = BTreeSet::new();
    for s in legacy.iter().chain(registry.iter()) {
        envs.extend(names(s.values.get("environments")));
        relays.extend(names(s.values.get("relays")));
    }
    let mut unmapped = BTreeSet::new();
    for s in legacy.iter().chain(registry.iter()) {
        unmapped.extend(s.unmapped.iter().cloned());
    }
    let values = match (&legacy, &registry) {
        (Some(l), Some(r)) => merge(&l.values, &r.values),
        (Some(l), None) => l.values.clone(),
        (None, Some(r)) => r.values.clone(),
        (None, None) => toml::Table::new(),
    };
    let adapter_base = if let Some(l) = &legacy {
        let declares = l
            .values
            .get("adapters")
            .and_then(toml::Value::as_table)
            .is_some_and(|a| a.contains_key("modules"));
        if declares {
            if l.path.file_name().is_some_and(|n| n == "config.toml")
                && l.path
                    .parent()
                    .and_then(Path::file_name)
                    .is_some_and(|n| n == "ozagia")
            {
                l.path
                    .parent()
                    .and_then(Path::parent)
                    .map(Path::to_path_buf)
            } else {
                l.path.parent().map(Path::to_path_buf)
            }
        } else if registry
            .as_ref()
            .is_some_and(|r| r.values.contains_key("adapters"))
        {
            Some(root.to_path_buf())
        } else {
            None
        }
    } else if registry
        .as_ref()
        .is_some_and(|r| r.values.contains_key("adapters"))
    {
        Some(root.to_path_buf())
    } else {
        None
    };
    let active_path = legacy
        .as_ref()
        .map(|s| s.path.clone())
        .or_else(|| registry.as_ref().map(|s| s.path.clone()));
    MergeResult {
        values,
        unmapped: unmapped.into_iter().collect(),
        adapter_base,
        active_path,
        legacy_path: legacy.map(|s| s.path),
        registry_path: registry.map(|s| s.path),
        cross_environment_names: envs,
        cross_relay_names: relays,
    }
}

/// Validate both raw source mappings with cross-file reference names before
/// allowing the merge. Validation runs legacy first, then registry, matching
/// Python `_parse` ordering. A failure returns before any merged result exists.
pub fn validate_then_merge<E>(
    root: &Path,
    legacy: Option<SourceInput>,
    registry: Option<SourceInput>,
    mut validate: impl FnMut(
        &Path,
        SourceKind,
        &toml::Table,
        &BTreeSet<String>,
        &BTreeSet<String>,
    ) -> Result<(), E>,
) -> Result<MergeResult, E> {
    let mut environments = BTreeSet::new();
    let mut relays = BTreeSet::new();
    for source in legacy.iter().chain(registry.iter()) {
        environments.extend(names(source.values.get("environments")));
        relays.extend(names(source.values.get("relays")));
    }
    if let Some(source) = &legacy {
        validate(
            &source.path,
            SourceKind::Legacy,
            &source.values,
            &environments,
            &relays,
        )?;
    }
    if let Some(source) = &registry {
        validate(
            &source.path,
            SourceKind::Registry,
            &source.values,
            &environments,
            &relays,
        )?;
    }
    let legacy = legacy.map(|s| ValidatedSource {
        path: s.path,
        kind: SourceKind::Legacy,
        values: s.values,
        unmapped: s.unmapped,
    });
    let registry = registry.map(|s| ValidatedSource {
        path: s.path,
        kind: SourceKind::Registry,
        values: s.values,
        unmapped: s.unmapped,
    });
    Ok(merge_validated_sources(root, legacy, registry))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn src(path: &str, kind: SourceKind, values: &str) -> ValidatedSource {
        ValidatedSource {
            path: path.into(),
            kind,
            values: toml::from_str(values).unwrap(),
            unmapped: vec![],
        }
    }
    #[test]
    fn legacy_entry_is_whole_but_new_names_and_flat_defaults_survive() {
        let l = src(
            "/r/.ozagia.toml",
            SourceKind::Legacy,
            "index = { source_dirs = ['legacy'] }\n[services.x]\nchart='old'\n",
        );
        let r=src("/r/ozagia/config.toml",SourceKind::Registry,"[index]\nsource_dirs=['new']\ntest_dirs=['tests']\n[services.x]\nenvironment='new'\n[services.y]\nchart='y'\n");
        let got = merge_validated_sources(Path::new("/r"), Some(l), Some(r));
        assert_eq!(got.values["services"]["x"]["chart"].as_str(), Some("old"));
        assert!(got.values["services"]["x"].get("environment").is_none());
        assert_eq!(
            got.values["index"]["source_dirs"][0].as_str(),
            Some("legacy")
        );
        assert_eq!(got.values["index"]["test_dirs"][0].as_str(), Some("tests"));
        assert!(got.values["services"].get("y").is_some());
    }
    #[test]
    fn cross_references_and_provenance_are_explicit() {
        let l = src(
            "/r/.ozagia.toml",
            SourceKind::Legacy,
            "[environments.old]\nregion='x'\n[adapters]\nmodules=['x:y']\n",
        );
        let r = src(
            "/r/ozagia/config.toml",
            SourceKind::Registry,
            "[relays.remote]\nspecs=[]\n",
        );
        let got = merge_validated_sources(Path::new("/r"), Some(l), Some(r));
        assert!(got.cross_environment_names.contains("old"));
        assert!(got.cross_relay_names.contains("remote"));
        assert_eq!(got.adapter_base, Some(PathBuf::from("/r")));
        assert_eq!(got.active_path, Some(PathBuf::from("/r/.ozagia.toml")));
    }

    #[test]
    fn shared_python_fixtures_match_merge_and_adapter_provenance() {
        let cases: Vec<serde_json::Value> = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-merge/cases.json"
        ))
        .unwrap();
        for case in cases {
            if case["validation_only"] == true {
                continue;
            }
            let source = |key: &str, kind| -> Option<ValidatedSource> {
                let values = case.get(key)?;
                let table: toml::Table = serde_json::from_value(values.clone()).unwrap();
                let path_key = if key == "legacy" {
                    "legacy_path"
                } else {
                    "registry_path"
                };
                let path = case.get(path_key)?.as_str()?;
                let unmapped_key = if key == "legacy" {
                    "legacy_unmapped"
                } else {
                    "registry_unmapped"
                };
                let unmapped = case
                    .get(unmapped_key)
                    .and_then(|x| x.as_array())
                    .map(|items| {
                        items
                            .iter()
                            .map(|item| {
                                (
                                    item[0].as_str().unwrap().to_owned(),
                                    item[1].as_str().unwrap().to_owned(),
                                )
                            })
                            .collect()
                    })
                    .unwrap_or_default();
                Some(ValidatedSource {
                    path: path.into(),
                    kind,
                    values: table,
                    unmapped,
                })
            };
            let root = PathBuf::from(case["root"].as_str().unwrap());
            let got = merge_validated_sources(
                &root,
                source("legacy", SourceKind::Legacy),
                source("registry", SourceKind::Registry),
            );
            let expected: toml::Table = serde_json::from_value(case["expected"].clone()).unwrap();
            assert_eq!(got.values, expected, "fixture {}", case["name"]);
            if let Some(items) = case.get("expected_unmapped").and_then(|x| x.as_array()) {
                let expected: Vec<(String, String)> = items
                    .iter()
                    .map(|item| {
                        (
                            item[0].as_str().unwrap().to_owned(),
                            item[1].as_str().unwrap().to_owned(),
                        )
                    })
                    .collect();
                assert_eq!(got.unmapped, expected, "unmapped fixture {}", case["name"]);
            }
            if let Some(base) = case.get("expected_adapter_base").and_then(|x| x.as_str()) {
                assert_eq!(got.adapter_base, Some(PathBuf::from(base)));
            }
            if case["name"] == "precedence_entries_unmapped" {
                assert_eq!(
                    got.cross_environment_names,
                    ["legacy-env", "registry-env"]
                        .into_iter()
                        .map(str::to_owned)
                        .collect()
                );
                assert_eq!(
                    got.cross_relay_names,
                    ["registry"].into_iter().map(str::to_owned).collect()
                );
            }
            if case["name"] == "registry-adapter-base"
                || case["name"] == "special-registry-legacy-path"
            {
                assert_eq!(got.adapter_base, Some(root));
            }
        }
    }

    #[test]
    fn validation_precedes_merge_and_receives_cross_file_names() {
        let legacy = SourceInput {
            path: "/r/.ozagia.toml".into(),
            values: toml::from_str("[services.same]\nchart='legacy'\n[environments.dev]").unwrap(),
            unmapped: vec![],
        };
        let registry = SourceInput {
            path: "/r/ozagia/config.toml".into(),
            values: toml::from_str("[services.same]\nenvironment='missing'\n[environments.other]")
                .unwrap(),
            unmapped: vec![],
        };
        let mut seen = Vec::new();
        let result = validate_then_merge(
            Path::new("/r"),
            Some(legacy),
            Some(registry),
            |path, kind, values, envs, _| {
                seen.push((path.to_path_buf(), kind));
                assert!(envs.contains("dev") && envs.contains("other"));
                if values["services"].get("same").is_some() && kind == SourceKind::Registry {
                    return Err("registry service rejected");
                }
                Ok(())
            },
        );
        assert_eq!(result.unwrap_err(), "registry service rejected");
        assert_eq!(
            seen,
            vec![
                (PathBuf::from("/r/.ozagia.toml"), SourceKind::Legacy),
                (PathBuf::from("/r/ozagia/config.toml"), SourceKind::Registry),
            ]
        );
    }

    #[test]
    fn invalid_registry_entry_is_rejected_even_when_legacy_would_shadow_it() {
        let cases: Vec<serde_json::Value> = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-merge/cases.json"
        ))
        .unwrap();
        let case = cases.iter().find(|c| c["validation_only"] == true).unwrap();
        let input = |key: &str, path_key: &str| SourceInput {
            path: case[path_key].as_str().unwrap().into(),
            values: serde_json::from_value(case[key].clone()).unwrap(),
            unmapped: vec![],
        };
        let result = validate_then_merge(
            Path::new(case["root"].as_str().unwrap()),
            Some(input("legacy", "legacy_path")),
            Some(input("registry", "registry_path")),
            |path, _, values, _, relays| {
                let value = toml::Value::Table(values.clone());
                crate::parse_runtime(&value, relays, None, None)
                    .map(|_| ())
                    .map_err(|error| format!("{}: {error}", path.display()))
            },
        );
        let error = result.unwrap_err();
        assert!(error.contains(case["expected_validation_error"].as_str().unwrap()));
    }
}
