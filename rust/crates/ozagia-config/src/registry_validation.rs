//! Raw TOML value checks for the project and security settings that cross the
//! Rust configuration boundary. This module has no ambient process inputs.
use toml::Value;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RegistryError(pub String);

impl std::fmt::Display for RegistryError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

fn err(s: impl Into<String>) -> RegistryError {
    RegistryError(s.into())
}
fn text(v: &Value, max: usize, empty: bool) -> Result<String, RegistryError> {
    let s = v.as_str().ok_or_else(|| err("must be a string"))?.trim();
    if s.is_empty() && !empty {
        return Err(err("must not be empty"));
    }
    if s.chars().count() > max {
        return Err(err(format!("must be at most {max} characters")));
    }
    if s.chars().any(|c| (c as u32) < 32 || c == '\u{7f}') {
        return Err(err("must not contain control characters"));
    }
    Ok(s.to_owned())
}
fn list<'a>(v: &'a Value, max: usize, what: &str) -> Result<&'a [Value], RegistryError> {
    let a = v.as_array().ok_or_else(|| err("must be a list"))?;
    if a.len() > max {
        return Err(err(format!("must contain at most {max} {what}")));
    }
    Ok(a)
}
fn unique(xs: Vec<String>) -> Vec<String> {
    let mut out = Vec::new();
    for x in xs {
        if !out.contains(&x) {
            out.push(x);
        }
    }
    out
}
fn relative(s: String, allow_root: bool) -> Result<String, RegistryError> {
    let p = s.replace('\\', "/");
    if p.starts_with('/')
        || (p.as_bytes().get(1) == Some(&b':')
            && p.as_bytes()[0].is_ascii_alphabetic()
            && p.as_bytes().get(2) == Some(&b'/'))
    {
        return Err(err("must be relative to the repository root"));
    }
    let parts: Vec<_> = p
        .split('/')
        .filter(|x| !x.is_empty() && *x != ".")
        .collect();
    if parts.contains(&"..") {
        return Err(err("must stay inside the repository root"));
    }
    if parts.is_empty() {
        return if allow_root {
            Ok(".".into())
        } else {
            Err(err("must name a path inside the repository root"))
        };
    }
    Ok(parts.join("/"))
}
fn choice(s: String, choices: &[&str]) -> Result<Value, RegistryError> {
    if choices.contains(&s.as_str()) {
        Ok(Value::String(s))
    } else {
        Err(err(format!("must be one of {}", choices.join(", "))))
    }
}
fn string_list(v: &Value, limit: usize, chars: usize) -> Result<Vec<String>, RegistryError> {
    let a = list(v, limit, "entries")?;
    let mut out = Vec::new();
    for x in a {
        let s = text(x, chars, false)?;
        if s.contains(['\r', '\n', '\t']) {
            return Err(err("entries must be single-line strings"));
        }
        out.push(s);
    }
    Ok(unique(out))
}
fn glob_list(v: &Value) -> Result<Value, RegistryError> {
    let a = list(v, 200, "patterns")?;
    let mut r = Vec::new();
    for x in a {
        let s = text(x, 256, false)?.replace('\\', "/");
        if s.starts_with('/') || (s.len() > 2 && s.as_bytes()[1] == b':' && s.as_bytes()[2] == b'/')
        {
            return Err(err("globs must be relative to the repository root"));
        }
        if s.split('/').any(|p| p == "..") {
            return Err(err("globs must stay inside the repository root"));
        }
        r.push(s);
    }
    Ok(Value::Array(
        unique(r).into_iter().map(Value::String).collect(),
    ))
}
fn mapped(key: &str) -> bool {
    matches!(
        key,
        "index.source_dirs"
            | "index.map_dirs"
            | "index.test_dirs"
            | "index.import_roots"
            | "iac.roots"
            | "review.layers"
            | "index.docs"
            | "index.docs_all"
            | "index.key_docs"
            | "index.command_docs"
            | "index.changed_exclude"
            | "index.entrypoint_prefixes"
            | "iac.skip_globs"
            | "security.exclude"
            | "index.skip_dirs"
            | "memory.skip_dirs"
            | "index.path_prefixes"
            | "adapters.modules"
            | "reads.structured_outline_lines"
            | "reads.outline_lines"
            | "reads.structured_outline_bytes"
            | "reads.outline_bytes"
            | "reads.repeat"
            | "tests.select"
            | "testing.captured"
            | "tests.cache"
            | "testing.cache"
            | "jobs.enabled"
            | "lint.enabled"
            | "migration.infer"
            | "security.enabled"
            | "security.allow_network"
            | "security.block_secrets"
            | "lint.timeout_s"
            | "lint.python"
            | "lint.rust"
            | "migration.python"
            | "migration.rust"
            | "security.tools"
            | "security.max_findings"
            | "security.fail_on"
            | "security.secret_allowlist"
            | "security.finding_allowlist"
    )
}

/// Validate one strict raw TOML value, returning its Python-compatible normalized value.
pub fn validate_registry_value(key: &str, v: &Value) -> Result<Value, RegistryError> {
    if let Some(n) = key.strip_prefix("reads.repeat_by_harness.") {
        let valid = !n.is_empty()
            && n.len() <= 64
            && n.as_bytes()[0].is_ascii_alphabetic()
            && n.bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b));
        if !valid {
            return Err(err("must be a bounded harness name"));
        }
        return choice(text(v, 64, false)?, &["stub", "note", "off"]);
    }
    if !mapped(key) {
        return Err(err(format!("unknown or unsupported registry key {key:?}")));
    }
    let out = match key {
        "index.source_dirs" | "index.map_dirs" | "index.test_dirs" | "index.import_roots"
        | "iac.roots" | "review.layers" => {
            let a = list(v, 100, "directories")?;
            if key == "index.source_dirs" && a.is_empty() {
                return Err(err("must contain at least one directory"));
            }
            let mut r = Vec::new();
            for x in a {
                let p = relative(text(x, 512, false)?, true)?;
                if p.chars().any(|c| "*?[]".contains(c)) {
                    return Err(err("entries must be directories, not glob patterns"));
                }
                r.push(p);
            }
            Value::Array(unique(r).into_iter().map(Value::String).collect())
        }
        "index.docs"
        | "index.docs_all"
        | "index.key_docs"
        | "index.command_docs"
        | "index.changed_exclude"
        | "index.entrypoint_prefixes"
        | "iac.skip_globs"
        | "security.exclude" => glob_list(v)?,
        "index.skip_dirs" | "memory.skip_dirs" => {
            let a = list(v, 200, "names")?;
            let mut r = Vec::new();
            for x in a {
                let s = text(x, 128, false)?;
                if s.contains('/') || s.contains('\\') || s == "." || s == ".." {
                    return Err(err("entries must be single directory names"));
                }
                r.push(s);
            }
            Value::Array(unique(r).into_iter().map(Value::String).collect())
        }
        "index.path_prefixes" => {
            let a = list(v, 100, "path prefixes")?;
            let mut r = Vec::new();
            for x in a {
                let s = text(x, 128, false)?.replace('\\', "/");
                if s == "." || s == ".." || s.contains('/') {
                    return Err(err("entries must be single path components"));
                }
                if s.chars().any(|c| "*?[]".contains(c)) {
                    return Err(err("entries must be path components, not globs"));
                }
                r.push(s);
            }
            Value::Array(unique(r).into_iter().map(Value::String).collect())
        }
        "adapters.modules" => {
            let r = string_list(v, 100, 256)?;
            for s in &r {
                let Some((m, a)) = s.split_once(':') else {
                    return Err(err("entries must be \"module:attr\" adapter names"));
                };
                let ok = |x: &str| {
                    !x.is_empty() && {
                        let mut c = x.chars();
                        c.next()
                            .is_some_and(|z| z == '_' || z.is_ascii_alphabetic())
                            && c.all(|z| z == '_' || z == '.' || z.is_ascii_alphanumeric())
                    }
                };
                if !ok(m) || !ok(a) {
                    return Err(err("entries must be \"module:attr\" adapter names"));
                }
            }
            Value::Array(r.into_iter().map(Value::String).collect())
        }
        "reads.structured_outline_lines" | "reads.outline_lines" => integer(v, 0, 10_000_000)?,
        "reads.structured_outline_bytes" | "reads.outline_bytes" => integer(v, 0, 1_000_000_000)?,
        "security.max_findings" => integer(v, 1, 10_000)?,
        "reads.repeat" => choice(text(v, 64, false)?, &["stub", "note", "off"])?,
        "tests.select" | "testing.captured" => {
            let s = text(v, 64, false)?;
            choice(
                if s == "off" { "none".into() } else { s },
                &["none", "smoke", "affected", "package", "all"],
            )?
        }
        "tests.cache"
        | "testing.cache"
        | "jobs.enabled"
        | "lint.enabled"
        | "migration.infer"
        | "security.enabled"
        | "security.allow_network"
        | "security.block_secrets" => {
            if v.is_bool() {
                v.clone()
            } else {
                return Err(err("must be true or false"));
            }
        }
        "lint.timeout_s" => {
            let n = if let Some(i) = v.as_integer() {
                i as f64
            } else if let Some(f) = v.as_float() {
                f
            } else {
                return Err(err("must be a number"));
            };
            if !n.is_finite() || !(0.001..=600.0).contains(&n) {
                return Err(err("must be between 0.001 and 600"));
            }
            Value::Float(n)
        }
        "lint.python" => choice(text(v, 64, false)?, &["auto", "ruff", "off"])?,
        "lint.rust" => choice(text(v, 64, false)?, &["auto", "rustfmt", "off"])?,
        "migration.python" | "migration.rust" => {
            if v.as_str().is_some_and(|s| s.trim().is_empty()) {
                Value::String(String::new())
            } else {
                let p = relative(text(v, 512, false)?, true)?;
                if p.chars().any(|c| "*?[]".contains(c)) {
                    return Err(err("must be a directory, not a glob pattern"));
                }
                Value::String(p)
            }
        }
        "security.tools" => {
            let r = string_list(v, 32, 64)?;
            let allowed = [
                "bandit",
                "cargo",
                "gitleaks",
                "govulncheck",
                "npm",
                "osv-scanner",
                "pip-audit",
                "semgrep",
                "trivy",
            ];
            for s in &r {
                if !allowed.contains(&s.as_str()) {
                    return Err(err(format!("must be one of {}", allowed.join(", "))));
                }
            }
            Value::Array(r.into_iter().map(Value::String).collect())
        }
        "security.fail_on" => choice(
            text(v, 16, false)?,
            &["blocking", "high", "medium", "low", "never"],
        )?,
        "security.secret_allowlist" | "security.finding_allowlist" => {
            let r = string_list(v, 500, 256)?;
            for s in &r {
                if key.ends_with("finding_allowlist") && s.starts_with("sha256:") {
                    let h = &s[7..];
                    if h.len() != 16
                        || !h
                            .bytes()
                            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
                    {
                        return Err(err("sha256 entries must be exact sha256:<16 lowercase hex> finding fingerprints"));
                    }
                } else if s.starts_with("path:")
                    || s.starts_with("rule:")
                    || s.starts_with("sha256:")
                {
                    if s.split_once(':').unwrap().1.is_empty() {
                        return Err(err("allowlist entries need a value after the prefix"));
                    }
                } else {
                    return Err(err(if key.ends_with("finding_allowlist") {
                        "must start with sha256:, path: or rule:"
                    } else {
                        "must start with path:, rule: or sha256:"
                    }));
                }
            }
            Value::Array(r.into_iter().map(Value::String).collect())
        }
        _ => unreachable!(),
    };
    Ok(out)
}

/// Validate a raw project setting and include the caller's source/table context.
pub fn validate_registry_value_at(
    key: &str,
    v: &Value,
    where_: &str,
) -> Result<Value, RegistryError> {
    validate_registry_value(key, v).map_err(|e| err(format!("{where_}: {e}")))
}
fn integer(v: &Value, min: i64, max: i64) -> Result<Value, RegistryError> {
    let Some(n) = v.as_integer() else {
        return Err(err("must be an integer"));
    };
    if n < min || n > max {
        return Err(err(format!("must be between {min} and {max}")));
    }
    Ok(v.clone())
}

#[cfg(test)]
mod tests {
    use super::validate_registry_value;

    #[test]
    fn shared_registry_cases_match_normalized_toml_values() {
        for (line_no, line) in
            include_str!("../../../fixtures/config-registry-validation/cases.tsv")
                .lines()
                .enumerate()
        {
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let fields: Vec<_> = line.splitn(3, '|').collect();
            assert_eq!(fields.len(), 3, "fixture line {}", line_no + 1);
            let value: toml::Value = format!("value = {}", fields[1]).parse().unwrap();
            let value = value.get("value").unwrap();
            let got = validate_registry_value(fields[0], value);
            if fields[2] == "!" {
                assert!(got.is_err(), "fixture line {} accepted", line_no + 1);
            } else {
                let expected: toml::Value = format!("value = {}", fields[2]).parse().unwrap();
                assert_eq!(
                    got.unwrap(),
                    expected.get("value").unwrap().clone(),
                    "fixture line {}",
                    line_no + 1
                );
            }
        }
    }
}
