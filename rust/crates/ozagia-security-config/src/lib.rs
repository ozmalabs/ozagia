//! Opt-in policy resolution over already parsed configuration values.
//! Diagnostics contain only fixed categories and source labels, never values.
use std::collections::{BTreeMap, BTreeSet};
use toml::Value;

pub const SECURITY_KEYS: &[&str] = &[
    "enabled",
    "tools",
    "allow_network",
    "fail_on",
    "exclude",
    "max_findings",
    "block_secrets",
    "secret_allowlist",
    "finding_allowlist",
];
pub const SECRETS_KEYS: &[&str] = &[
    "providers",
    "allow_cli",
    "allow_network",
    "allow_absolute_files",
    "max_bytes",
    "redact_output",
];
pub const MAX_DIAGNOSTICS: usize = 128;
pub const MAX_CONFIG_BYTES: i64 = 1_048_576;

#[derive(Clone, Debug, PartialEq)]
pub struct Source<'a> {
    pub path: &'a str,
    pub security: &'a BTreeMap<String, Value>,
    pub secrets: &'a BTreeMap<String, Value>,
    pub parse_error: bool,
}
#[derive(Clone, Debug, PartialEq)]
pub struct Diagnostic {
    pub source: String,
    pub section: &'static str,
    pub key: Option<String>,
    pub code: &'static str,
}
#[derive(Clone, Debug, PartialEq)]
pub struct Policy {
    pub security: BTreeMap<String, Value>,
    pub secrets: BTreeMap<String, Value>,
    pub origins: BTreeMap<String, String>,
    pub diagnostics: Vec<Diagnostic>,
    pub strict_repo_error: bool,
    pub unknown_secrets: Vec<String>,
}

fn text(s: &str) -> Value {
    Value::String(s.into())
}
fn boolv(v: bool) -> Value {
    Value::Boolean(v)
}
fn int(v: i64) -> Value {
    Value::Integer(v)
}
fn diag(
    out: &mut Vec<Diagnostic>,
    source: &str,
    section: &'static str,
    key: Option<&str>,
    code: &'static str,
) {
    if out.len() < MAX_DIAGNOSTICS {
        out.push(Diagnostic {
            source: source.chars().take(256).collect(),
            section,
            key: key.map(|k| k.chars().take(128).collect()),
            code,
        });
    }
}
fn default_security() -> BTreeMap<String, Value> {
    [
        ("enabled", boolv(true)),
        ("tools", Value::Array(vec![])),
        ("allow_network", boolv(false)),
        ("fail_on", text("high")),
        (
            "exclude",
            Value::Array(
                ["tests/**", "test/**", "docs/**", "vendor/**"]
                    .iter()
                    .map(|s| text(s))
                    .collect(),
            ),
        ),
        ("max_findings", int(200)),
        ("block_secrets", boolv(true)),
        ("secret_allowlist", Value::Array(vec![])),
        ("finding_allowlist", Value::Array(vec![])),
    ]
    .into_iter()
    .map(|(k, v)| (k.into(), v))
    .collect()
}
fn default_secrets() -> BTreeMap<String, Value> {
    [
        ("providers", Value::Array(vec![text("env"), text("file")])),
        ("allow_cli", Value::Array(vec![])),
        ("allow_network", boolv(false)),
        ("allow_absolute_files", boolv(false)),
        ("max_bytes", int(4096)),
        ("redact_output", boolv(true)),
    ]
    .into_iter()
    .map(|(k, v)| (k.into(), v))
    .collect()
}
fn strings(v: &Value) -> Option<Vec<String>> {
    v.as_array()?
        .iter()
        .map(|x| x.as_str().map(str::to_owned))
        .collect()
}
fn security_valid(k: &str, v: &Value) -> Option<Value> {
    ozagia_config::validate_registry_value(&format!("security.{k}"), v).ok()
}

fn python_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Boolean(true) => "True".into(),
        Value::Boolean(false) => "False".into(),
        Value::Integer(n) => n.to_string(),
        Value::Float(n) => n.to_string(),
        Value::Array(xs) => format!(
            "[{}]",
            xs.iter().map(python_repr).collect::<Vec<_>>().join(", ")
        ),
        Value::Table(table) => format!(
            "{{{}}}",
            table
                .iter()
                .map(|(key, value)| format!(
                    "{}: {}",
                    python_repr(&Value::String(key.clone())),
                    python_repr(value)
                ))
                .collect::<Vec<_>>()
                .join(", ")
        ),
        Value::Datetime(d) => d.to_string(),
    }
}

fn python_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'")),
        _ => python_str(v),
    }
}
fn legacy_int(v: &Value, default: i64) -> i64 {
    match v {
        Value::Boolean(value) => i64::from(*value),
        Value::Integer(value) => *value,
        Value::Float(value) if value.is_finite() => {
            if *value <= 1.0 {
                1
            } else if *value >= 1_000.0 {
                1_000
            } else {
                *value as i64
            }
        }
        Value::String(value) => {
            let s = value.trim();
            let digits = s.strip_prefix(['+', '-']).unwrap_or(s);
            let bytes = digits.as_bytes();
            let valid_underscores = bytes.iter().enumerate().all(|(i, byte)| {
                *byte != b'_'
                    || (i > 0
                        && i + 1 < bytes.len()
                        && bytes[i - 1].is_ascii_digit()
                        && bytes[i + 1].is_ascii_digit())
            });
            if valid_underscores {
                s.replace('_', "").parse::<i64>().unwrap_or(default)
            } else {
                default
            }
        }
        _ => default,
    }
}
fn secret_valid(k: &str, v: &Value) -> Option<Value> {
    match k {
        "providers" | "allow_cli" => {
            let xs = strings(v)?;
            let allowed: &[&str] = if k == "providers" {
                &["env", "file", "keyring", "pass", "op"]
            } else {
                &["pass", "op"]
            };
            let mut seen = BTreeSet::new();
            let values: Vec<_> = xs
                .iter()
                .map(|s| s.trim().to_lowercase())
                .filter(|s| !s.is_empty())
                .collect();
            values
                .iter()
                .all(|s| allowed.contains(&s.as_str()))
                .then(|| {
                    Value::Array(
                        values
                            .into_iter()
                            .filter(|s| seen.insert(s.clone()))
                            .map(|s| text(&s))
                            .collect(),
                    )
                })
        }
        "allow_network" | "allow_absolute_files" | "redact_output" => v.as_bool().map(boolv),
        "max_bytes" => {
            let n = v.as_integer()?;
            (n > 0).then(|| int(n.min(MAX_CONFIG_BYTES)))
        }
        _ => None,
    }
}

/// Resolve parsed section maps. `legacy` is the legacy source; repo is always validated first.
pub fn resolve(
    legacy: Option<Source<'_>>,
    repo: Option<Source<'_>>,
    env: &BTreeMap<String, String>,
) -> Policy {
    let mut p = Policy {
        security: default_security(),
        secrets: default_secrets(),
        origins: BTreeMap::new(),
        diagnostics: vec![],
        strict_repo_error: false,
        unknown_secrets: vec![],
    };
    for k in SECURITY_KEYS {
        p.origins.insert(format!("security.{k}"), "default".into());
    }
    for k in SECRETS_KEYS {
        p.origins.insert(format!("secrets.{k}"), "default".into());
    }
    if let Some(r) = repo {
        if r.parse_error {
            diag(&mut p.diagnostics, r.path, "security", None, "parse_error");
            p.strict_repo_error = true;
            diag(&mut p.diagnostics, r.path, "secrets", None, "parse_error");
        }
        for (k, v) in r.security {
            if let Some(x) = security_valid(k, v) {
                let x = if k == "max_findings" {
                    int(x.as_integer().unwrap_or(200).clamp(1, 1_000))
                } else {
                    x
                };
                p.security.insert(k.clone(), x);
                p.origins.insert(format!("security.{k}"), "repo".into());
            } else {
                diag(
                    &mut p.diagnostics,
                    r.path,
                    "security",
                    Some(k),
                    "invalid_value",
                );
                p.strict_repo_error = true;
            }
        }
        for (k, v) in r.secrets {
            if !SECRETS_KEYS.contains(&k.as_str()) {
                p.unknown_secrets.push(k.clone());
                continue;
            }
            if let Some(x) = secret_valid(k, v) {
                p.secrets.insert(k.clone(), x);
                p.origins.insert(format!("secrets.{k}"), "repo".into());
            } else {
                diag(
                    &mut p.diagnostics,
                    r.path,
                    "secrets",
                    Some(k),
                    "invalid_value",
                );
            }
        }
    }
    if let Some(l) = legacy {
        if l.parse_error {
            diag(&mut p.diagnostics, l.path, "security", None, "parse_error");
            diag(&mut p.diagnostics, l.path, "secrets", None, "parse_error");
        }
        for (k, v) in l.security {
            if let Some(x) = legacy_security(k, v) {
                p.security.insert(k.clone(), x);
                p.origins.insert(format!("security.{k}"), "legacy".into());
            }
        }
        for (k, v) in l.secrets {
            if !SECRETS_KEYS.contains(&k.as_str()) {
                p.unknown_secrets.push(k.clone());
                continue;
            }
            if let Some(x) = secret_valid(k, v) {
                p.secrets.insert(k.clone(), x);
                p.origins.insert(format!("secrets.{k}"), "legacy".into());
            } else {
                diag(
                    &mut p.diagnostics,
                    l.path,
                    "secrets",
                    Some(k),
                    "invalid_value",
                );
            }
        }
    }
    if let Some(raw) = env.get("OZAGIA_SECRET_PROVIDERS") {
        let vals: Vec<_> = raw
            .split(',')
            .filter(|x| !x.trim().is_empty())
            .map(|x| text(&x.trim().to_lowercase()))
            .collect();
        let vals: Option<Vec<String>> =
            vals.iter().map(|v| v.as_str().map(str::to_owned)).collect();
        let allowed_env = ["env", "file", "keyring", "pass", "op", "session"];
        let normalized: Vec<String> =
            vals.unwrap_or_default()
                .into_iter()
                .fold(Vec::new(), |mut acc, s| {
                    if !acc.contains(&s) {
                        acc.push(s);
                    }
                    acc
                });
        if normalized.iter().all(|s| allowed_env.contains(&s.as_str())) {
            let x = Value::Array(normalized.iter().map(|s| text(s)).collect());
            p.secrets.insert("providers".into(), x);
            p.origins.insert("secrets.providers".into(), "env".into());
        } else {
            diag(
                &mut p.diagnostics,
                "OZAGIA_SECRET_PROVIDERS",
                "secrets",
                Some("providers"),
                "invalid_environment",
            );
        }
    }
    if let Some(raw) = env.get("OZAGIA_ALLOW_SECRET_NETWORK") {
        match raw.trim().to_lowercase().as_str() {
            "1" | "true" | "yes" | "on" => {
                p.secrets.insert("allow_network".into(), boolv(true));
                p.origins
                    .insert("secrets.allow_network".into(), "env".into());
            }
            "0" | "false" | "no" | "off" => {
                p.secrets.insert("allow_network".into(), boolv(false));
                p.origins
                    .insert("secrets.allow_network".into(), "env".into());
            }
            _ => diag(
                &mut p.diagnostics,
                "OZAGIA_ALLOW_SECRET_NETWORK",
                "secrets",
                Some("allow_network"),
                "invalid_environment",
            ),
        }
    }
    p.unknown_secrets.sort();
    p.unknown_secrets.dedup();
    p.diagnostics.truncate(MAX_DIAGNOSTICS);
    p
}
fn legacy_security(k: &str, v: &Value) -> Option<Value> {
    match k {
        "enabled" | "allow_network" | "block_secrets" => v.as_bool().map(boolv),
        "fail_on" => {
            let falsey = matches!(v, Value::Boolean(false) | Value::Integer(0))
                || matches!(v, Value::Float(f) if *f == 0.0)
                || matches!(v, Value::String(s) if s.is_empty())
                || matches!(v, Value::Array(xs) if xs.is_empty())
                || matches!(v, Value::Table(table) if table.is_empty());
            let s = if falsey {
                String::new()
            } else {
                python_str(v).to_lowercase()
            };
            ["blocking", "high", "medium", "low", "never"]
                .contains(&s.as_str())
                .then(|| text(&s))
        }
        "max_findings" => {
            let n = legacy_int(v, 200).clamp(1, 1_000);
            Some(int(n))
        }
        "tools" | "exclude" | "secret_allowlist" | "finding_allowlist" => v
            .as_array()
            .map(|a| Value::Array(a.iter().filter_map(Value::as_str).map(text).collect())),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn source(path: &'static str, input: &str, parse_error: bool) -> Source<'static> {
        let parsed: Value = input.parse().unwrap();
        // Keep the parsed TOML alive in a leaked test allocation so the
        // borrowed section maps have the public Source lifetime.
        let parsed = Box::leak(Box::new(parsed));
        let security = parsed
            .get("security")
            .and_then(Value::as_table)
            .map(|t| t.iter().map(|(k, v)| (k.clone(), v.clone())).collect())
            .unwrap_or_default();
        let secrets = parsed
            .get("secrets")
            .and_then(Value::as_table)
            .map(|t| t.iter().map(|(k, v)| (k.clone(), v.clone())).collect())
            .unwrap_or_default();
        let security = Box::leak(Box::new(security));
        let secrets = Box::leak(Box::new(secrets));
        Source {
            path,
            security,
            secrets,
            parse_error,
        }
    }

    #[test]
    fn precedence_and_strict_repo_validation_are_independent() {
        let legacy = source(
            "legacy",
            "[security]\nenabled=false\n[secrets]\nproviders=['FILE']",
            false,
        );
        let repo = source(
            "repo",
            "[security]\nenabled='bad-canary'\nmax_findings=20\n[secrets]\nallow_network=true",
            false,
        );
        let p = resolve(Some(legacy), Some(repo), &BTreeMap::new());
        assert_eq!(p.security["enabled"], boolv(false));
        assert_eq!(p.origins["security.enabled"], "legacy");
        assert_eq!(p.security["max_findings"], int(20));
        assert!(p.strict_repo_error);
        assert_eq!(p.secrets["allow_network"], boolv(true));
        assert_eq!(p.secrets["providers"], Value::Array(vec![text("file")]));
    }

    #[test]
    fn environment_precedence_and_diagnostics_do_not_echo_values() {
        let base = Box::leak(Box::new(BTreeMap::from([
            ("providers".into(), Value::Array(vec![text("file")])),
            ("allow_network".into(), boolv(true)),
        ])));
        let env = BTreeMap::from([
            (
                "OZAGIA_SECRET_PROVIDERS".into(),
                "env,not-a-provider-CANARY".into(),
            ),
            (
                "OZAGIA_ALLOW_SECRET_NETWORK".into(),
                "CANARY_SECRET_VALUE".into(),
            ),
        ]);
        let p = resolve(
            None,
            Some(Source {
                path: "/repo/secret-canary.toml",
                security: &BTreeMap::new(),
                secrets: base,
                parse_error: false,
            }),
            &env,
        );
        assert_eq!(p.secrets["providers"], Value::Array(vec![text("file")]));
        assert_eq!(p.secrets["allow_network"], boolv(true));
        let diagnostics = format!("{:?}", p.diagnostics);
        assert!(!diagnostics.contains("CANARY"));
    }

    #[test]
    fn malformed_sources_have_bounded_value_free_diagnostics() {
        let values = BTreeMap::new();
        let p = resolve(
            None,
            Some(Source {
                path: "repo",
                security: &values,
                secrets: &values,
                parse_error: true,
            }),
            &BTreeMap::new(),
        );
        assert!(p.strict_repo_error);
        assert_eq!(p.diagnostics.len(), 2);
        assert!(p.diagnostics.iter().all(|d| d.code == "parse_error"));
        assert!(p.diagnostics.len() <= MAX_DIAGNOSTICS);
    }

    #[test]
    fn defaults_unknown_keys_and_legacy_normalization_match_contract() {
        let legacy = source(
            "legacy",
            "[security]\nfail_on=' HIGH '\nmax_findings=9000\n[secrets]\nproviders=[' FILE ', 'env', 'file']\nz_unknown='secret CANARY_VALUE'\na_unknown='another secret'",
            false,
        );
        let p = resolve(Some(legacy), None, &BTreeMap::new());
        assert_eq!(p.security["enabled"], boolv(true));
        assert_eq!(p.security["fail_on"], text("high"));
        assert_eq!(p.security["max_findings"], int(1000));
        assert_eq!(
            p.secrets["providers"],
            Value::Array(vec![text("file"), text("env")])
        );
        assert_eq!(p.unknown_secrets, vec!["a_unknown", "z_unknown"]);
        assert!(!format!("{:?}", p.diagnostics).contains("CANARY_VALUE"));
    }

    #[test]
    fn security_tool_list_matches_registry() {
        let names = [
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
        for name in names {
            assert!(
                security_valid("tools", &Value::Array(vec![text(name)])).is_some(),
                "{name}"
            );
        }
        for name in ["cargo-audit", "ruff"] {
            assert!(
                security_valid("tools", &Value::Array(vec![text(name)])).is_none(),
                "{name}"
            );
        }
    }

    #[test]
    fn env_accepts_session_and_valid_values_override_sources() {
        let repo = source(
            "repo",
            "[secrets]\nproviders=['file']\nallow_network=false",
            false,
        );
        let env = BTreeMap::from([
            ("OZAGIA_SECRET_PROVIDERS".into(), "FILE,session,file".into()),
            ("OZAGIA_ALLOW_SECRET_NETWORK".into(), " YES ".into()),
        ]);
        let p = resolve(None, Some(repo), &env);
        assert_eq!(
            p.secrets["providers"],
            Value::Array(vec![text("file"), text("session")])
        );
        assert_eq!(p.origins["secrets.providers"], "env");
        assert_eq!(p.secrets["allow_network"], boolv(true));
        assert_eq!(p.origins["secrets.allow_network"], "env");
    }

    #[test]
    fn diagnostics_are_capped_and_never_contain_bad_values() {
        let entries = (0..MAX_DIAGNOSTICS + 20)
            .map(|n| (format!("bad{n}"), text("SENSITIVE_CANARY")))
            .collect();
        let source = Source {
            path: "repo",
            security: Box::leak(Box::new(entries)),
            secrets: &BTreeMap::new(),
            parse_error: false,
        };
        let p = resolve(None, Some(source), &BTreeMap::new());
        assert_eq!(p.diagnostics.len(), MAX_DIAGNOSTICS);
        assert!(!format!("{:?}", p.diagnostics).contains("SENSITIVE_CANARY"));
    }

    #[test]
    fn shared_policy_values_match_expected_normalization() {
        let fixture = include_str!("../../../fixtures/security-config/policy-values.tsv");
        for (line_no, row) in fixture.lines().enumerate().skip(1) {
            let fields: Vec<_> = row.split('\t').collect();
            assert_eq!(fields.len(), 4, "fixture line {}", line_no + 1);
            let (section, key, input, expected) = (fields[0], fields[1], fields[2], fields[3]);
            let input: Value = format!("value = {input}")
                .parse::<Value>()
                .unwrap()
                .get("value")
                .unwrap()
                .clone();
            let got = if section == "security" {
                security_valid(key, &input)
            } else {
                secret_valid(key, &input)
            };
            if expected == "-" {
                assert!(
                    got.is_none(),
                    "unexpected acceptance on fixture line {}",
                    line_no + 1
                );
            } else {
                let expected: Value = format!("value = {expected}")
                    .parse::<Value>()
                    .unwrap()
                    .get("value")
                    .unwrap()
                    .clone();
                assert_eq!(got, Some(expected), "fixture line {}", line_no + 1);
            }
        }
    }

    #[test]
    fn strict_findings_validation_precedes_effective_cap() {
        let repo = source("repo", "[security]\nmax_findings=10000", false);
        let p = resolve(None, Some(repo), &BTreeMap::new());
        assert!(!p.strict_repo_error);
        assert_eq!(p.security["max_findings"], int(1000));
    }

    #[test]
    fn legacy_failure_choice_does_not_trim_and_lists_keep_only_strings() {
        let raw: Value = "[security]\nfail_on=' HIGH '\ntools=['one', true, 3, {a=1}]"
            .parse()
            .unwrap();
        let section = raw.get("security").unwrap().as_table().unwrap();
        assert_eq!(legacy_security("fail_on", &section["fail_on"]), None);
        assert_eq!(
            legacy_security("tools", &section["tools"]),
            Some(Value::Array(vec![text("one")]))
        );
    }

    #[test]
    fn legacy_finding_count_uses_python_integer_coercion() {
        for (raw, expected) in [
            ("true", 1),
            ("-4", 1),
            ("9000", 1_000),
            ("1500.9", 1_000),
            ("' 1_000 '", 1_000),
            ("'invalid'", 200),
        ] {
            let parsed: Value = format!("value = {raw}").parse().unwrap();
            assert_eq!(
                legacy_security("max_findings", &parsed["value"]),
                Some(int(expected))
            );
        }
    }
}
