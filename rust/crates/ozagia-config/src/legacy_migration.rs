//! Legacy `[migration]` parser with injected filesystem facts.
//!
//! The caller supplies directory existence and resolved symlink destinations;
//! this module performs no ambient filesystem access.
use std::collections::BTreeSet;

const STATUSES: &[&str] = &[
    "planned",
    "in_progress",
    "ported",
    "diverged",
    "dropped",
    "extra",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MigrationPair {
    pub python: String,
    pub rust: String,
    pub status: Option<String>,
}
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct LegacyMigration {
    pub python: Option<String>,
    pub rust: Option<String>,
    pub infer: bool,
    pub pairs: Vec<MigrationPair>,
}
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct MigrationFsFacts {
    /// Repository-relative directories that exist after symlink resolution.
    pub directories: BTreeSet<String>,
    /// Resolved destination for a path containing a symlink. `None` means the
    /// resolution escapes the repository root.
    pub resolved: std::collections::BTreeMap<String, Option<String>>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MigrationError(pub String);
impl std::fmt::Display for MigrationError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for MigrationError {}

/// Parse a complete legacy-shaped document. `partial` permits either tree
/// directory to be supplied by the other configuration source.
pub fn parse_legacy_migration(
    value: &toml::Value,
    facts: &MigrationFsFacts,
    source: &str,
    partial: bool,
) -> Result<LegacyMigration, MigrationError> {
    let root = value
        .as_table()
        .ok_or_else(|| MigrationError(format!("{source}: document must be a table")))?;
    let Some(raw) = root.get("migration") else {
        return Ok(LegacyMigration::default());
    };
    let location = format!("{source} [migration]");
    let table = raw
        .as_table()
        .ok_or_else(|| MigrationError(format!("{location}: must be a table")))?;
    if let Some(k) = table
        .keys()
        .find(|k| !["python", "rust", "infer", "pairs"].contains(&k.as_str()))
    {
        return Err(MigrationError(format!("{location}: unknown key(s): {k}")));
    }
    let mut output = LegacyMigration::default();
    for key in ["python", "rust"] {
        if let Some(value) = table.get(key) {
            let text = value
                .as_str()
                .filter(|s| !s.trim().is_empty())
                .ok_or_else(|| {
                    MigrationError(format!("{location}: {key} must name a directory"))
                })?;
            let path = normalize(text, key, &location)?;
            let resolved = match facts.resolved.get(&path) {
                Some(None) => {
                    return Err(MigrationError(format!(
                        "{location}: {key} directory {path:?} is outside the repository root"
                    )))
                }
                Some(Some(target)) => target,
                None => &path,
            };
            if !facts.directories.contains(resolved) {
                return Err(MigrationError(format!(
                    "{location}: {key} directory {path:?} does not exist"
                )));
            }
            if key == "python" {
                output.python = Some(path);
            } else {
                output.rust = Some(path);
            }
        }
    }
    output.infer = match table.get("infer") {
        None => false,
        Some(v) => v
            .as_bool()
            .ok_or_else(|| MigrationError(format!("{location}: infer must be true or false")))?,
    };
    let pairs = match table.get("pairs") {
        None => &[][..],
        Some(v) => v.as_array().ok_or_else(|| {
            MigrationError(format!("{location}: pairs must be an array of tables"))
        })?,
    };
    if pairs.len() > 1000 {
        return Err(MigrationError(format!(
            "{location}: pairs exceeds the 1000-item limit"
        )));
    }
    let mut py = BTreeSet::new();
    let mut rs = BTreeSet::new();
    let mut pair_set = BTreeSet::new();
    for (index, item) in pairs.iter().enumerate() {
        let entry = format!("{location} [[migration.pairs]] entry {index}");
        let map = item
            .as_table()
            .ok_or_else(|| MigrationError(format!("{entry}: must be a table")))?;
        if let Some(k) = map
            .keys()
            .find(|k| !["python", "rust", "status"].contains(&k.as_str()))
        {
            return Err(MigrationError(format!("{entry}: unknown key(s): {k}")));
        }
        let symbol = |k: &str| -> Result<String, MigrationError> {
            let v = map
                .get(k)
                .and_then(toml::Value::as_str)
                .ok_or_else(|| MigrationError(format!("{entry}: python and rust are required")))?;
            if !valid_symbol(v) {
                return Err(MigrationError(format!(
                    "{entry}: {k} must be a dotted or `::` symbol path"
                )));
            }
            Ok(v.to_owned())
        };
        if !map.contains_key("python") || !map.contains_key("rust") {
            return Err(MigrationError(format!(
                "{entry}: python and rust are required"
            )));
        }
        let p = symbol("python")?;
        let r = symbol("rust")?;
        let status = match map.get("status") {
            None => None,
            Some(toml::Value::String(s)) if STATUSES.contains(&s.as_str()) => Some(s.clone()),
            Some(v) => {
                return Err(MigrationError(format!(
                    "{entry}: unknown status {v:?}; expected one of {}",
                    STATUSES.join(", ")
                )))
            }
        };
        if pair_set.contains(&(p.clone(), r.clone())) {
            return Err(MigrationError(format!("{entry}: duplicate pair")));
        }
        if py.contains(&p) {
            return Err(MigrationError(format!(
                "{entry}: duplicate python symbol {p:?}"
            )));
        }
        if rs.contains(&r) {
            return Err(MigrationError(format!(
                "{entry}: duplicate rust symbol {r:?}"
            )));
        }
        py.insert(p.clone());
        rs.insert(r.clone());
        pair_set.insert((p.clone(), r.clone()));
        output.pairs.push(MigrationPair {
            python: p,
            rust: r,
            status,
        });
    }
    if !partial && (output.python.is_none() || output.rust.is_none()) {
        return Err(MigrationError(format!(
            "{location}: python and rust trees are required when the section is present"
        )));
    }
    Ok(output)
}

fn normalize(value: &str, key: &str, location: &str) -> Result<String, MigrationError> {
    let s = value.trim().replace('\\', "/");
    if s.starts_with('/') {
        return Err(MigrationError(format!(
            "{location}: {key} entry {value:?} must be inside the root"
        )));
    }
    let mut parts: Vec<&str> = Vec::new();
    for part in s.split('/') {
        match part {
            "" | "." => (),
            ".." => {
                if parts.pop().is_none() {
                    return Err(MigrationError(format!(
                        "{location}: {key} entry {value:?} must be inside the root"
                    )));
                }
            }
            p => parts.push(p),
        }
    }
    Ok(if parts.is_empty() {
        ".".into()
    } else {
        parts.join("/")
    })
}
fn valid_symbol(s: &str) -> bool {
    if s.is_empty() {
        return false;
    }
    let bytes = s.as_bytes();
    let mut i = 0;
    loop {
        let start = i;
        if i >= bytes.len() || !(bytes[i].is_ascii_alphabetic() || bytes[i] == b'_') {
            return false;
        }
        i += 1;
        while i < bytes.len() && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
            i += 1;
        }
        if i == bytes.len() {
            return true;
        }
        if bytes[i] == b'.' {
            i += 1;
        } else if bytes.get(i..i + 2) == Some(b"::") {
            i += 2;
        } else {
            return false;
        }
        if i == start || i >= bytes.len() {
            return false;
        }
    }
}

#[cfg(test)]
mod fixtures {
    use super::*;
    #[test]
    fn shared_python_fixtures() {
        let cases: Vec<serde_json::Value> = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-migration/cases.json"
        ))
        .unwrap();
        let expected: serde_json::Value = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-migration/expected.json"
        ))
        .unwrap();
        for case in cases {
            let id = case["id"].as_str().unwrap();
            let input: toml::Value = serde_json::from_value(case["data"].clone()).unwrap();
            let facts = MigrationFsFacts {
                directories: case["directories"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|x| x.as_str().unwrap().to_owned())
                    .collect(),
                resolved: case["resolved"]
                    .as_object()
                    .unwrap()
                    .iter()
                    .map(|(k, v)| (k.clone(), v.as_str().map(str::to_owned)))
                    .collect(),
            };
            let got = parse_legacy_migration(
                &input,
                &facts,
                "fixture",
                case["partial"].as_bool().unwrap(),
            );
            assert_eq!(
                expected[id],
                match got {
                    Ok(v) =>
                        serde_json::json!({"ok":{"python":v.python,"rust":v.rust,"infer":v.infer,"pairs":v.pairs.iter().map(|p|serde_json::json!({"python":p.python,"rust":p.rust,"status":p.status})).collect::<Vec<_>>()}}),
                    Err(_) => serde_json::json!({"error":true}),
                },
                "fixture {id}"
            );
        }
    }
}
