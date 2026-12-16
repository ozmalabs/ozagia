//! Typed parser for the flat, legacy-shaped project settings.
//!
//! This module is intentionally not wired into the public crate yet. It takes
//! parsed TOML values and explicit root facts; it performs no ambient I/O.
use std::collections::BTreeSet;

const GENERIC_SKIP: &[&str] = &[
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "node_modules",
    "target",
    "build",
    "dist",
    ".worktrees",
    ".claude",
    ".ozagia",
];
const DEFAULT_IAC_SKIP: &[&str] = &["*.backup.last", "*.backup", "*.bak", "*.orig"];

#[derive(Debug, Clone, PartialEq)]
pub struct LegacyFlatConfig {
    pub source_dirs: Vec<String>,
    pub test_dirs: Vec<String>,
    pub map_dirs: Vec<String>,
    pub skip_dirs: BTreeSet<String>,
    pub memory_skip_dirs: BTreeSet<String>,
    pub docs: Vec<String>,
    pub docs_all: Vec<String>,
    pub key_docs: Vec<String>,
    pub command_docs: Vec<String>,
    pub import_roots: Vec<String>,
    pub path_prefixes: Vec<String>,
    pub changed_exclude: Vec<String>,
    pub entrypoint_prefixes: Vec<String>,
    pub adapters: Vec<String>,
    pub structured_outline_lines: i64,
    pub structured_outline_bytes: i64,
    pub outline_lines: i64,
    pub outline_bytes: i64,
    pub repeat: Option<String>,
    pub repeat_by_harness: Vec<(String, String)>,
    pub jobs_enabled: bool,
    pub tests_select: String,
    pub tests_cache: bool,
    pub lint_enabled: Option<bool>,
    pub lint_timeout_s: f64,
    pub lint_python: Option<String>,
    pub lint_rust: Option<String>,
    pub iac_roots: Vec<String>,
    pub iac_skip_globs: Vec<String>,
    pub review_layers: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LegacyFlatError {
    pub source: String,
    pub message: String,
}
impl std::fmt::Display for LegacyFlatError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.source, self.message)
    }
}
impl std::error::Error for LegacyFlatError {}

/// Parse flat settings from a TOML document value. `root_has_src` supplies the
/// only filesystem fact needed here; `source` is used solely for diagnostics.
pub fn parse_legacy_flat(
    value: &toml::Value,
    root_has_src: bool,
    source: &str,
) -> Result<LegacyFlatConfig, LegacyFlatError> {
    let root = table(value, "document", source)?;
    const SECTIONS: &[(&str, &[&str])] = &[
        (
            "index",
            &[
                "source_dirs",
                "test_dirs",
                "map_dirs",
                "skip_dirs",
                "docs",
                "docs_all",
                "key_docs",
                "command_docs",
                "import_roots",
                "path_prefixes",
                "changed_exclude",
                "entrypoint_prefixes",
            ],
        ),
        ("memory", &["skip_dirs"]),
        (
            "reads",
            &[
                "structured_outline_lines",
                "structured_outline_bytes",
                "outline_lines",
                "outline_bytes",
                "repeat",
                "repeat_by_harness",
            ],
        ),
        ("jobs", &["enabled"]),
        ("tests", &["select", "cache"]),
        ("lint", &["enabled", "timeout_s", "python", "rust"]),
        ("iac", &["roots", "skip_globs", "remote_states"]),
        ("review", &["layers"]),
        ("adapters", &["modules"]),
    ];
    for (name, allowed) in SECTIONS {
        if let Some(v) = root.get(*name) {
            let t = table(v, name, source)?;
            if let Some(k) = t.keys().find(|k| !allowed.contains(&k.as_str())) {
                return Err(err(source, format!("unknown key(s) in [{name}]: {k}")));
            }
        }
    }
    for k in root.keys() {
        if !SECTIONS.iter().any(|(n, _)| n == k)
            && ![
                "adapters",
                "environments",
                "services",
                "relays",
                "runtime",
                "migration",
            ]
            .contains(&k.as_str())
        {
            return Err(err(source, format!("unknown section [{k}]")));
        }
    }
    let index = sub(root, "index");
    let memory = sub(root, "memory");
    let reads = sub(root, "reads");
    let iac = sub(root, "iac");
    let adapters_table = sub(root, "adapters");
    let lint = sub(root, "lint");
    let tests = sub(root, "tests");
    let dirs = |key: &str, default: &[&str]| -> Result<Vec<String>, LegacyFlatError> {
        let raw = strings(index, key, source)?
            .unwrap_or_else(|| default.iter().map(|s| s.to_string()).collect());
        dedup(
            raw.into_iter()
                .map(|v| rel_dir(&v, key, source))
                .collect::<Result<Vec<_>, _>>()?,
        )
    };
    let source_dirs = dirs("source_dirs", &["."])?;
    let test_dirs = dirs("test_dirs", &["tests"])?;
    let map_default = uncovered(source_dirs.iter().chain(&test_dirs).cloned().collect());
    let map_dirs = dirs(
        "map_dirs",
        &map_default.iter().map(String::as_str).collect::<Vec<_>>(),
    )?;
    let mut skip = BTreeSet::from_iter(GENERIC_SKIP.iter().map(|s| s.to_string()));
    for (section, t, key) in [
        ("index", index, "skip_dirs"),
        ("memory", memory, "skip_dirs"),
    ] {
        for v in strings(t, key, source)?.unwrap_or_default() {
            if v.is_empty() || v.contains('/') {
                return Err(err(
                    source,
                    format!("[{section}] {key} entries are directory names, got {v:?}"),
                ));
            }
            if section == "index" {
                skip.insert(v);
            }
        }
    }
    let mut memory_skip = skip.clone();
    for v in strings(memory, "skip_dirs", source)?.unwrap_or_default() {
        if v.is_empty() || v.contains('/') {
            return Err(err(
                source,
                format!("[memory] skip_dirs entries are directory names, got {v:?}"),
            ));
        }
        memory_skip.insert(v);
    }
    let string_default = |key: &str, default: &[&str]| -> Result<Vec<String>, LegacyFlatError> {
        Ok(strings(index, key, source)?
            .unwrap_or_else(|| default.iter().map(|x| x.to_string()).collect()))
    };
    let key_docs = string_default("key_docs", &["README.md"])?;
    let docs = string_default("docs", &["README.md", "docs/**/*.md"])?;
    let docs_all = string_default("docs_all", &["**/*.md"])?;
    let command_docs = string_default(
        "command_docs",
        &key_docs.iter().map(String::as_str).collect::<Vec<_>>(),
    )?;
    let changed_exclude = string_default(
        "changed_exclude",
        &["__pycache__/", ".pytest_cache/", ".ozagia/"],
    )?;
    let entrypoint_prefixes =
        string_default("entrypoint_prefixes", &["scripts/", "tools/", "bin/"])?;
    let adapters = strings(adapters_table, "modules", source)?
        .unwrap_or_default()
        .into_iter()
        .map(|item| item.trim().to_string())
        .filter(|item| !item.is_empty())
        .collect();
    let import_roots = dirs("import_roots", if root_has_src { &["src"] } else { &[] })?;
    let mut prefix_default: Vec<String> = source_dirs
        .iter()
        .chain(&test_dirs)
        .filter(|d| d.as_str() != ".")
        .map(|d| d.split('/').next().unwrap().to_string())
        .collect();
    prefix_default.push("docs".into());
    let path_prefixes = dedup(strings(index, "path_prefixes", source)?.unwrap_or(prefix_default))?;
    for p in &path_prefixes {
        if p.is_empty() || p.contains('/') {
            return Err(err(
                source,
                format!("path_prefixes entries are single path components, got {p:?}"),
            ));
        }
    }
    let count = |key: &str, default: i64| -> Result<i64, LegacyFlatError> {
        match reads.get(key) {
            None => Ok(default),
            Some(v) => {
                let n = v.as_integer().filter(|n| *n >= 0).ok_or_else(|| {
                    err(
                        source,
                        format!("[reads] {key} must be a non-negative integer"),
                    )
                })?;
                Ok(n)
            }
        }
    };
    let repeat = reads
        .get("repeat")
        .map(|v| choice(v, &["stub", "note", "off"], "[reads] repeat", source))
        .transpose()?;
    let mut repeat_by_harness = Vec::new();
    if let Some(v) = reads.get("repeat_by_harness") {
        for (k, v) in table(v, "[reads] repeat_by_harness", source)? {
            repeat_by_harness.push((
                k.clone(),
                choice(
                    v,
                    &["stub", "note", "off"],
                    "[reads] repeat_by_harness",
                    source,
                )?,
            ));
        }
    }
    let jobs_enabled = boolean(sub(root, "jobs"), "enabled", false, source, "[jobs]")?;
    let tests_select = tests
        .get("select")
        .map(|v| choice(v, &["all", "affected"], "[tests] select", source))
        .transpose()?
        .unwrap_or("all".into());
    let tests_cache = boolean(tests, "cache", false, source, "[tests]")?;
    let lint_enabled = optional_bool(lint, "enabled", source, "[lint]")?;
    let lint_timeout_s = match lint.get("timeout_s") {
        None => 3.0,
        Some(v) => {
            let n = v
                .as_float()
                .or_else(|| v.as_integer().map(|x| x as f64))
                .filter(|x| *x > 0.0 && *x <= 600.0)
                .ok_or_else(|| {
                    err(
                        source,
                        "[lint] timeout_s must be a number of seconds in (0, 600]",
                    )
                })?;
            n
        }
    };
    let lint_python = optional_choice(lint, "python", &["ruff", "off"], source)?;
    let lint_rust = optional_choice(lint, "rust", &["rustfmt", "off"], source)?;
    let iac_roots = dedup(
        config_list(iac, "roots", 100, source)?
            .iter()
            .map(|v| repo_dir(v, "roots", source))
            .collect::<Result<Vec<_>, _>>()?,
    )?;
    let mut iac_skip_globs = DEFAULT_IAC_SKIP
        .iter()
        .map(|s| s.to_string())
        .collect::<Vec<_>>();
    for v in config_list(iac, "skip_globs", 100, source)? {
        iac_skip_globs.push(path_pattern(&v, "skip_globs", source)?);
    }
    iac_skip_globs = dedup(iac_skip_globs)?;
    let review_layers = dedup(
        strings(sub(root, "review"), "layers", source)?
            .unwrap_or_default()
            .iter()
            .map(|v| rel_dir(v, "layers", source))
            .collect::<Result<Vec<_>, _>>()?,
    )?;
    Ok(LegacyFlatConfig {
        source_dirs,
        test_dirs,
        map_dirs,
        skip_dirs: skip,
        memory_skip_dirs: memory_skip,
        docs,
        docs_all,
        key_docs,
        command_docs,
        import_roots,
        path_prefixes,
        changed_exclude,
        entrypoint_prefixes,
        adapters,
        structured_outline_lines: count("structured_outline_lines", 2000)?,
        structured_outline_bytes: count("structured_outline_bytes", 65536)?,
        outline_lines: count("outline_lines", 400)?,
        outline_bytes: count("outline_bytes", 40960)?,
        repeat,
        repeat_by_harness,
        jobs_enabled,
        tests_select,
        tests_cache,
        lint_enabled,
        lint_timeout_s,
        lint_python,
        lint_rust,
        iac_roots,
        iac_skip_globs,
        review_layers,
    })
}

fn err(source: &str, message: impl Into<String>) -> LegacyFlatError {
    LegacyFlatError {
        source: source.into(),
        message: message.into(),
    }
}
fn table<'a>(
    v: &'a toml::Value,
    where_: &str,
    source: &str,
) -> Result<&'a toml::map::Map<String, toml::Value>, LegacyFlatError> {
    v.as_table()
        .ok_or_else(|| err(source, format!("{where_} must be a table")))
}
fn sub<'a>(
    t: &'a toml::map::Map<String, toml::Value>,
    key: &str,
) -> &'a toml::map::Map<String, toml::Value> {
    t.get(key)
        .and_then(toml::Value::as_table)
        .unwrap_or_else(|| {
            static EMPTY: std::sync::OnceLock<toml::map::Map<String, toml::Value>> =
                std::sync::OnceLock::new();
            EMPTY.get_or_init(Default::default)
        })
}
fn strings(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    source: &str,
) -> Result<Option<Vec<String>>, LegacyFlatError> {
    match t.get(key) {
        None => Ok(None),
        Some(v) => v
            .as_array()
            .and_then(|a| a.iter().map(|x| x.as_str().map(str::to_owned)).collect())
            .map(Some)
            .ok_or_else(|| err(source, format!("{key} must be a list of strings"))),
    }
}
fn dedup(v: Vec<String>) -> Result<Vec<String>, LegacyFlatError> {
    let mut seen = BTreeSet::new();
    Ok(v.into_iter().filter(|x| seen.insert(x.clone())).collect())
}
fn rel_dir(v: &str, key: &str, source: &str) -> Result<String, LegacyFlatError> {
    let n = v.trim().replace('\\', "/");
    let mut parts = Vec::new();
    for p in n.split('/') {
        match p {
            "" | "." => {}
            ".." => {
                if parts.pop().is_none() {
                    return Err(err(
                        source,
                        format!("{key} entry {v:?} must be inside the root"),
                    ));
                }
            }
            _ => parts.push(p),
        }
    }
    if n.starts_with('/') {
        return Err(err(
            source,
            format!("{key} entry {v:?} must be inside the root"),
        ));
    }
    Ok(if parts.is_empty() {
        ".".into()
    } else {
        parts.join("/")
    })
}
fn path_pattern(v: &str, key: &str, source: &str) -> Result<String, LegacyFlatError> {
    if v.is_empty()
        || v.len() > 256
        || v.chars()
            .any(|c| !(c.is_ascii_alphanumeric() || "_./:@#*?+[]-\\".contains(c)))
    {
        return Err(err(
            source,
            format!("{key} must be a bounded non-secret structural string"),
        ));
    }
    let s = v.replace('\\', "/");
    if s.starts_with('/')
        || s.split('/').any(|p| p == "..")
        || s.as_bytes().get(1) == Some(&b':') && s.as_bytes().get(2) == Some(&b'/')
    {
        return Err(err(
            source,
            format!("{key} must stay inside the repository root"),
        ));
    }
    Ok(s)
}
fn repo_dir(v: &str, key: &str, source: &str) -> Result<String, LegacyFlatError> {
    let p = path_pattern(v, key, source)?;
    if p.chars().any(|c| "*?[]".contains(c)) {
        return Err(err(
            source,
            format!("{key} entries must be repository-relative directories"),
        ));
    }
    rel_dir(&p, key, source)
}
fn config_list(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    limit: usize,
    source: &str,
) -> Result<Vec<String>, LegacyFlatError> {
    let v = strings(t, key, source)?.unwrap_or_default();
    if v.len() > limit {
        return Err(err(
            source,
            format!("[iac] {key} exceeds the {limit}-item limit"),
        ));
    }
    Ok(v)
}
fn choice(
    v: &toml::Value,
    choices: &[&str],
    what: &str,
    source: &str,
) -> Result<String, LegacyFlatError> {
    let s = v.as_str().ok_or_else(|| {
        err(
            source,
            format!(
                "{what} must be one of {}",
                choices
                    .iter()
                    .map(|x| format!("\"{x}\""))
                    .collect::<Vec<_>>()
                    .join(", ")
            ),
        )
    })?;
    if choices.contains(&s) {
        Ok(s.to_string())
    } else {
        Err(err(
            source,
            format!(
                "{what} must be one of {}",
                choices
                    .iter()
                    .map(|x| format!("\"{x}\""))
                    .collect::<Vec<_>>()
                    .join(", ")
            ),
        ))
    }
}
fn boolean(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    default: bool,
    source: &str,
    section: &str,
) -> Result<bool, LegacyFlatError> {
    match t.get(key) {
        None => Ok(default),
        Some(v) => v
            .as_bool()
            .ok_or_else(|| err(source, format!("{section} {key} must be true or false"))),
    }
}
fn optional_bool(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    source: &str,
    section: &str,
) -> Result<Option<bool>, LegacyFlatError> {
    t.get(key)
        .map(|v| {
            v.as_bool()
                .ok_or_else(|| err(source, format!("{section} {key} must be true or false")))
                .map(Some)
        })
        .unwrap_or(Ok(None))
}
fn optional_choice(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    choices: &[&str],
    source: &str,
) -> Result<Option<String>, LegacyFlatError> {
    t.get(key)
        .map(|v| choice(v, choices, &format!("[lint] {key}"), source).map(Some))
        .unwrap_or(Ok(None))
}
fn uncovered(dirs: Vec<String>) -> Vec<String> {
    let mut out = Vec::new();
    for d in dirs {
        if !out.iter().any(|existing: &String| {
            existing == "." || &d == existing || d.starts_with(&format!("{existing}/"))
        }) {
            out.push(d);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::{parse_legacy_flat, LegacyFlatConfig};
    use serde_json::{json, Value as Json};

    fn projection(c: LegacyFlatConfig) -> Json {
        json!({
            "source_dirs": c.source_dirs,
            "test_dirs": c.test_dirs,
            "map_dirs": c.map_dirs,
            "skip_dirs": c.skip_dirs,
            "memory_skip_dirs": c.memory_skip_dirs,
            "docs": c.docs,
            "docs_all": c.docs_all,
            "key_docs": c.key_docs,
            "command_docs": c.command_docs,
            "import_roots": c.import_roots,
            "path_prefixes": c.path_prefixes,
            "changed_exclude": c.changed_exclude,
            "entrypoint_prefixes": c.entrypoint_prefixes,
            "adapters": c.adapters,
            "structured_outline_lines": c.structured_outline_lines,
            "structured_outline_bytes": c.structured_outline_bytes,
            "outline_lines": c.outline_lines,
            "outline_bytes": c.outline_bytes,
            "repeat": c.repeat,
            "repeat_by_harness": c.repeat_by_harness,
            "jobs_enabled": c.jobs_enabled,
            "tests_select": c.tests_select,
            "tests_cache": c.tests_cache,
            "lint_enabled": c.lint_enabled,
            "lint_timeout_s": c.lint_timeout_s,
            "lint_python": c.lint_python,
            "lint_rust": c.lint_rust,
            "iac_roots": c.iac_roots,
            "iac_skip_globs": c.iac_skip_globs,
            "review_layers": c.review_layers,
        })
    }

    #[test]
    fn shared_legacy_flat_cases_match_python_projections() {
        let cases: Vec<Json> = include_str!("../../../fixtures/config-legacy-flat/cases.jsonl")
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        let expected: Json = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-flat/expected.json"
        ))
        .unwrap();
        for case in cases {
            let id = case["id"].as_str().unwrap();
            let parsed: toml::Value = case["toml"].as_str().unwrap().parse().unwrap();
            let got = parse_legacy_flat(&parsed, case["root_has_src"].as_bool().unwrap(), id);
            let want = &expected[id];
            if want.get("error").is_some() {
                let error = got.expect_err(&format!("{id} should be rejected"));
                assert_eq!(error.source, id, "source context for {id}");
            } else {
                let got = projection(got.unwrap());
                assert_eq!(got, want["ok"], "case {id}");
            }
        }
    }
}
