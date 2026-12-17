//! Pure mapping of one parsed versioned registry table to legacy config shape.
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProjectMapErrorKind {
    SectionType,
    ModelSectionType,
    ChoiceType,
    ChoiceValue,
    DuplicateAlias,
}
impl ProjectMapErrorKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::SectionType => "section_type",
            Self::ModelSectionType => "model_section_type",
            Self::ChoiceType => "choice_type",
            Self::ChoiceValue => "choice_value",
            Self::DuplicateAlias => "duplicate_alias",
        }
    }
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProjectMapError {
    pub source: String,
    pub kind: ProjectMapErrorKind,
    pub message: String,
}
#[derive(Debug, Clone, PartialEq)]
pub struct ProjectMapping {
    pub values: toml::Table,
    pub unmapped: Vec<(String, String)>,
}

const KEYS: &[(&str, &str, &str)] = &[
    ("index.source_dirs", "index", "source_dirs"),
    ("index.map_dirs", "index", "map_dirs"),
    ("index.test_dirs", "index", "test_dirs"),
    ("index.skip_dirs", "index", "skip_dirs"),
    ("index.docs", "index", "docs"),
    ("index.docs_all", "index", "docs_all"),
    ("index.key_docs", "index", "key_docs"),
    ("index.command_docs", "index", "command_docs"),
    ("index.import_roots", "index", "import_roots"),
    ("index.path_prefixes", "index", "path_prefixes"),
    ("index.changed_exclude", "index", "changed_exclude"),
    ("index.entrypoint_prefixes", "index", "entrypoint_prefixes"),
    ("memory.skip_dirs", "memory", "skip_dirs"),
    ("adapters.modules", "adapters", "modules"),
    (
        "reads.structured_outline_lines",
        "reads",
        "structured_outline_lines",
    ),
    (
        "reads.structured_outline_bytes",
        "reads",
        "structured_outline_bytes",
    ),
    ("reads.outline_lines", "reads", "outline_lines"),
    ("reads.outline_bytes", "reads", "outline_bytes"),
    ("reads.repeat", "reads", "repeat"),
    ("reads.repeat_by_harness", "reads", "repeat_by_harness"),
    ("tests.select", "tests", "select"),
    ("tests.cache", "tests", "cache"),
    ("testing.captured", "tests", "select"),
    ("testing.cache", "tests", "cache"),
    ("jobs.enabled", "jobs", "enabled"),
    ("lint.enabled", "lint", "enabled"),
    ("lint.timeout_s", "lint", "timeout_s"),
    ("lint.python", "lint", "python"),
    ("lint.rust", "lint", "rust"),
    ("iac.roots", "iac", "roots"),
    ("iac.skip_globs", "iac", "skip_globs"),
    ("review.layers", "review", "layers"),
    ("migration.python", "migration", "python"),
    ("migration.rust", "migration", "rust"),
    ("migration.infer", "migration", "infer"),
];
const MODELS: &[&str] = &["environments", "services", "relays", "runtime"];
const OWNED: &[(&str, &str)] = &[
    ("invariants", "read by ozagia.core.project_invariants"),
    ("test_coverage", "read by ozagia.core.testing"),
    ("hints", "read by ozagia.core.library_hints"),
    ("models", "read by ozagia.core.models"),
    (
        "ui",
        "UI presentation setting; not part of the index configuration",
    ),
    ("resources", "read by ozagia.core.resources"),
    ("resource_grants", "read by ozagia.core.resource_grants"),
    ("worktrees", "read by the worktree modules"),
    ("markdown", "read by the Markdown routing modules"),
    ("files", "read by the file-ledger and cleanup modules"),
    ("tasks", "read by the bounded-task modules"),
    ("tools", "read by ozagia.core.toolchain"),
    ("secrets", "read by ozagia.core.secrets"),
    ("mesh", "read by ozagia.core.mesh"),
    ("ozma_mesh", "read by ozagia.core.ozma_mesh"),
    ("outcomes", "read by local outcomes integration policy"),
];
const OWNED_KEYS: &[(&str,&str)] = &[
 ("lint.trust_project_venv","user-level lint setting (scope user)"),("review.min_reviewers","read by the review modules"),("review.require_clean","read by the review modules"),("testing.mode","read by ozagia.core.testing"),("testing.fallback","read by ozagia.core.testing"),("testing.max_tests","read by ozagia.core.testing"),("testing.timeout_s","read by ozagia.core.testing"),("iac.remote_states","an array of tables has no registry equivalent yet"),("migration.pairs","an array of tables has no registry equivalent yet; keep [[migration.pairs]] in .ozagia.toml"),
];

fn err(source: &str, kind: ProjectMapErrorKind, message: String) -> ProjectMapError {
    ProjectMapError {
        source: source.into(),
        kind,
        message: format!("{source}: {message}"),
    }
}
/// Map a TOML root table. `source` is explicit and included in every error.
pub fn map_project_config(
    data: &toml::Table,
    source: &str,
) -> Result<ProjectMapping, ProjectMapError> {
    let mut values: BTreeMap<String, toml::Table> = BTreeMap::new();
    let mut origins: BTreeMap<(String, String), String> = BTreeMap::new();
    let mut unmapped = Vec::new();
    for (section, value) in data {
        if section == "security" {
            let Some(t) = value.as_table() else {
                return Err(err(
                    source,
                    ProjectMapErrorKind::SectionType,
                    "[security] must be a table".into(),
                ));
            };
            for (name, v) in t {
                if matches!(
                    name.as_str(),
                    "enabled"
                        | "tools"
                        | "allow_network"
                        | "fail_on"
                        | "exclude"
                        | "max_findings"
                        | "block_secrets"
                        | "secret_allowlist"
                        | "finding_allowlist"
                ) && v.as_table().is_none()
                {
                } else {
                    unmapped.push((
                        format!("security.{name}"),
                        if v.is_table() {
                            "nested table is not mapped"
                        } else {
                            "not a supported security setting"
                        }
                        .into(),
                    ))
                }
            }
            continue;
        }
        if let Some((_, reason)) = OWNED.iter().find(|(s, _)| *s == section) {
            unmapped.push((section.clone(), (*reason).into()));
            continue;
        }
        if MODELS.contains(&section.as_str()) {
            if value.as_table().is_none() {
                let m = if section == "runtime" {
                    "must be a table"
                } else {
                    "must contain named tables"
                };
                return Err(err(
                    source,
                    ProjectMapErrorKind::ModelSectionType,
                    format!("[{section}] {m}"),
                ));
            }
            values.insert(section.clone(), value.as_table().unwrap().clone());
            continue;
        }
        let keys: BTreeSet<_> = KEYS
            .iter()
            .map(|(k, _, _)| k.split('.').next().unwrap())
            .chain(std::iter::once("testing"))
            .collect();
        if !keys.contains(section.as_str()) {
            unmapped.push((
                section.clone(),
                "not part of the project configuration".into(),
            ));
            continue;
        }
        let Some(table) = value.as_table() else {
            return Err(err(
                source,
                ProjectMapErrorKind::SectionType,
                format!("[{section}] must be a table"),
            ));
        };
        for (name, v) in table {
            let dotted = format!("{section}.{name}");
            if v.is_table() && dotted != "reads.repeat_by_harness" {
                unmapped.push((dotted, "nested table is not mapped".into()));
                continue;
            }
            let Some((_, target_section, target_name)) = KEYS.iter().find(|(k, _, _)| *k == dotted)
            else {
                let why = OWNED_KEYS
                    .iter()
                    .find(|(k, _)| *k == dotted)
                    .map(|(_, r)| *r)
                    .unwrap_or("not mapped into the project configuration");
                unmapped.push((dotted, why.into()));
                continue;
            };
            let mut mapped = v.clone();
            if matches!(dotted.as_str(), "testing.captured" | "tests.select") {
                let Some(s) = v.as_str() else {
                    return Err(err(
                        source,
                        ProjectMapErrorKind::ChoiceType,
                        format!("[{section}] {name} must be a string"),
                    ));
                };
                let norm = s.trim().to_lowercase();
                let val=match norm.as_str(){"all"|"none"|"off"|"package"=>"all","affected"|"smoke"=>"affected",_=>return Err(err(source,ProjectMapErrorKind::ChoiceValue,format!("[{section}] {name} must be one of affected, all, none, off, package, smoke")))};
                mapped = toml::Value::String(val.into())
            }
            if matches!(dotted.as_str(), "lint.python" | "lint.rust") && v.as_str() == Some("auto")
            {
                continue;
            }
            if matches!(
                dotted.as_str(),
                "index.map_dirs"
                    | "index.import_roots"
                    | "index.path_prefixes"
                    | "index.command_docs"
            ) && v.as_array().is_some_and(|a| a.is_empty())
            {
                continue;
            }
            let target = (target_section.to_string(), target_name.to_string());
            if let Some(previous) = origins.get(&target) {
                return Err(err(
                    source,
                    ProjectMapErrorKind::DuplicateAlias,
                    format!("[{previous}] and [{dotted}] define the same value; use one"),
                ));
            }
            values
                .entry(target.0.clone())
                .or_default()
                .insert(target.1.clone(), mapped);
            origins.insert(target, dotted);
        }
    }
    unmapped.sort();
    let mut result = toml::Table::new();
    for (s, t) in values {
        result.insert(s, toml::Value::Table(t));
    }
    Ok(ProjectMapping {
        values: result,
        unmapped,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};
    #[test]
    fn shared_project_mapping_fixtures() {
        let root = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../fixtures/config-project-map/"
        );
        let manifest = std::fs::read_to_string(format!("{root}manifest.tsv")).unwrap();
        let mut count = 0;
        for line in manifest
            .lines()
            .filter(|l| !l.is_empty() && !l.starts_with('#'))
        {
            let f: Vec<_> = line.split('|').collect();
            assert_eq!(f.len(), 3, "{line}");
            let input = std::fs::read_to_string(format!("{root}{}", f[1])).unwrap();
            let parsed: toml::Value = toml::from_str(&input).unwrap();
            let got = map_project_config(parsed.as_table().unwrap(), "registry.toml");
            let expected: Value = serde_json::from_str(f[2]).unwrap();
            let actual = match got {
                Ok(m) => json!({"values":m.values,"unmapped":m.unmapped}),
                Err(e) => {
                    assert!(e.message.contains(&e.source), "{}", e.message);
                    json!({"error":e.kind.as_str(),"source":e.source})
                }
            };
            assert_eq!(actual, expected, "{}", f[0]);
            count += 1;
        }
        assert_eq!(count, 11);
    }
}
