//! Pure parser for legacy `[relays]` configuration.
//!
//! TOML maps are key-sorted by default, so callers pass the table's original
//! key order explicitly when preserving the Python parser's tuple ordering.
use std::collections::BTreeSet;

#[derive(Debug, Clone, PartialEq)]
pub struct RelaySpec {
    pub kind: String,
    pub options: Vec<(String, Scalar)>,
    pub name: Option<String>,
}
#[derive(Debug, Clone, PartialEq)]
pub enum Scalar {
    String(String),
    Integer(i64),
    Boolean(bool),
}
#[derive(Debug, Clone, PartialEq)]
pub struct Relay {
    pub name: String,
    pub specs: Vec<RelaySpec>,
    pub allowed_kinds: Vec<String>,
    pub max_timeout_s: f64,
    pub command_allowlist: Option<Vec<Vec<String>>>,
    pub max_output_bytes: i64,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RelayError {
    pub message: String,
}
impl std::fmt::Display for RelayError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}
impl std::error::Error for RelayError {}
fn err(s: impl Into<String>) -> RelayError {
    RelayError { message: s.into() }
}
fn config_name(s: &str) -> bool {
    let mut c = s.chars();
    matches!(c.next(), Some('A'..='Z' | 'a'..='z'))
        && s.len() <= 64
        && c.all(|x| x.is_ascii_alphanumeric() || x == '_' || x == '-')
}
fn sensitive(s: &str) -> bool {
    let s = s.to_ascii_lowercase();
    [
        "secret",
        "password",
        "passwd",
        "token",
        "credential",
        "accesskey",
        "access_key",
        "access-key",
        "privatekey",
        "private_key",
        "private-key",
        "apikey",
        "api_key",
        "api-key",
        "authorization",
        "environment",
        "env_var",
        "env-var",
        "envvars",
        "env-vars",
    ]
    .iter()
    .any(|x| s.contains(x))
}
fn table<'a>(
    v: &'a toml::Value,
    where_: &str,
) -> Result<&'a toml::map::Map<String, toml::Value>, RelayError> {
    v.as_table()
        .ok_or_else(|| err(format!("{where_}: [relays] must contain named tables")))
}
fn argv(v: &toml::Value, where_: &str) -> Result<Vec<String>, RelayError> {
    let a = v.as_array().ok_or_else(|| {
        err(format!(
            "{where_}: command_allowlist must be a non-empty argv list"
        ))
    })?;
    if a.is_empty() || a.len() > 128 {
        return Err(err(format!(
            "{where_}: command_allowlist must be a non-empty argv list"
        )));
    }
    let shells = ["sh", "bash", "dash", "zsh", "fish", "cmd", "powershell"];
    let mut out = Vec::new();
    let mut total = 0;
    for (i, x) in a.iter().enumerate() {
        let s = x.as_str().ok_or_else(|| {
            err(format!(
                "{where_}: command_allowlist contains an unsafe argv value"
            ))
        })?;
        if s.is_empty()
            || s.chars().count() > 4096
            || s.chars()
                .any(|c| c == '\0' || (c as u32) < 32 || ";&|`$<>\\\n\r".contains(c))
        {
            return Err(err(format!(
                "{where_}: command_allowlist contains an unsafe argv value"
            )));
        }
        let base = s.rsplit('/').next().unwrap_or(s).to_ascii_lowercase();
        if i == 0 && (s.chars().any(char::is_whitespace) || shells.contains(&base.as_str())) {
            return Err(err(format!(
                "{where_}: command_allowlist must not use a shell command string"
            )));
        }
        if s.split_once('=').is_some_and(|(k, _)| {
            !k.is_empty()
                && k.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
                && k.chars()
                    .next()
                    .is_some_and(|c| c.is_ascii_alphabetic() || c == '_')
        }) {
            return Err(err(format!(
                "{where_}: command_allowlist must not contain environment assignments"
            )));
        }
        let key = s.split('=').next().unwrap_or(s);
        if (s.starts_with('-') && s != "-")
            || s.contains('=') && s.split_once('=').is_some_and(|(k, _)| s.len() > k.len())
        {
            if sensitive(key.trim_start_matches('-')) {
                return Err(err(format!(
                    "{where_}: command_allowlist must not contain credential-like arguments"
                )));
            }
        }
        total += s.len();
        if total > 32768 {
            return Err(err(format!(
                "{where_}: command_allowlist exceeds the supported size"
            )));
        }
        out.push(s.to_owned());
    }
    let first = out[0]
        .rsplit('/')
        .next()
        .unwrap_or(&out[0])
        .to_ascii_lowercase();
    if shells.contains(&first.as_str())
        || (out.len() > 1
            && shells.contains(&first.as_str())
            && ["-c", "/c", "-Command"].contains(&out[1].as_str()))
    {
        return Err(err(format!(
            "{where_}: command_allowlist must not invoke a shell"
        )));
    }
    Ok(out)
}

/// Parse relay values. `source_order` records original TOML table order.
pub fn parse_relays(
    value: &toml::Value,
    source: &str,
    source_order: &[String],
) -> Result<Vec<Relay>, RelayError> {
    let relay_table = value.get("relays").unwrap_or(value);
    let root = table(relay_table, source)?;
    if root.len() > 100 {
        return Err(err(format!(
            "{source}: [relays] exceeds the 100-table limit"
        )));
    }
    let mut names = source_order.to_vec();
    for n in root.keys() {
        if !names.contains(n) {
            names.push(n.clone())
        }
    }
    let mut out = Vec::new();
    for name in names {
        let Some(v) = root.get(&name) else { continue };
        let section = format!("{source} [relays.{name}]");
        if !config_name(&name) {
            return Err(err(format!(
                "{source}: [relays] name must be a bounded name"
            )));
        }
        let t = v
            .as_table()
            .ok_or_else(|| err(format!("{source}: [relays.{name}] must be a table")))?;
        if let Some(k) = t.keys().find(|k| {
            !([
                "specs",
                "allowed_kinds",
                "max_timeout_s",
                "command_allowlist",
                "max_output_bytes",
            ]
            .contains(&k.as_str()))
        }) {
            return Err(err(format!("{section}: unknown key(s): {k}")));
        }
        let a = t
            .get("specs")
            .and_then(toml::Value::as_array)
            .ok_or_else(|| {
                err(format!(
                    "{section}: specs must be a non-empty array of tables"
                ))
            })?;
        if !(1..=16).contains(&a.len()) {
            return Err(err(format!(
                "{section}: specs must contain 1 to 16 entries"
            )));
        }
        let mut specs = Vec::new();
        let (mut sn, mut sig) = (BTreeSet::new(), BTreeSet::new());
        for (i, raw) in a.iter().enumerate() {
            let loc = format!("{section} specs[{i}]");
            let st = raw
                .as_table()
                .ok_or_else(|| err(format!("{loc}: entry must be an inline table")))?;
            if let Some(k) = st
                .keys()
                .find(|k| !(["kind", "options", "name"].contains(&k.as_str())))
            {
                return Err(err(format!("{loc}: unknown key(s): {k}")));
            }
            let kind = st
                .get("kind")
                .and_then(toml::Value::as_str)
                .filter(|s| config_name(s))
                .ok_or_else(|| err(format!("{loc}: kind must be a bounded name")))?
                .to_owned();
            let name = match st.get("name") {
                None => None,
                Some(x) => {
                    let s = x
                        .as_str()
                        .filter(|x| config_name(x))
                        .ok_or_else(|| err(format!("{loc}: name must be a bounded name")))?;
                    if !sn.insert(s.to_owned()) {
                        return Err(err(format!("{loc}: duplicate relay spec name")));
                    }
                    Some(s.to_owned())
                }
            };
            let mut options = Vec::new();
            if let Some(ov) = st.get("options") {
                let ot = ov
                    .as_table()
                    .filter(|x| x.len() <= 32)
                    .ok_or_else(|| err(format!("{loc}: options must be a bounded table")))?;
                for (k, x) in ot {
                    if !config_name(k) || sensitive(k) || k == "proxy_command" {
                        return Err(err(format!("{loc}: unsafe relay option key")));
                    }
                    let val = if let Some(s) = x.as_str() {
                        if s.is_empty()
                            || s.len() > 256
                            || !s
                                .bytes()
                                .all(|b| b.is_ascii_alphanumeric() || b"_./:@#*?+[]-".contains(&b))
                        {
                            return Err(err(format!(
                                "{loc}: options.{k} must be a bounded non-secret structural string"
                            )));
                        }
                        Scalar::String(s.to_owned())
                    } else if let Some(b) = x.as_bool() {
                        Scalar::Boolean(b)
                    } else if let Some(i) = x.as_integer().filter(|i| (0..=65535).contains(i)) {
                        Scalar::Integer(i)
                    } else {
                        return Err(err(format!("{loc}: relay options must be bounded scalars")));
                    };
                    options.push((k.clone(), val));
                }
            }
            options.sort_by(|a, b| a.0.cmp(&b.0));
            let signature = format!("{kind}:{options:?}");
            if !sig.insert(signature) {
                return Err(err(format!("{loc}: duplicate relay spec")));
            }
            specs.push(RelaySpec {
                kind,
                options,
                name,
            });
        }
        let kinds: Vec<_> = specs.iter().map(|s| s.kind.clone()).collect();
        let allowed = if let Some(x) = t.get("allowed_kinds") {
            let a = x.as_array().ok_or_else(|| {
                err(format!(
                    "{section}: allowed_kinds must be a list of strings"
                ))
            })?;
            let mut z = Vec::new();
            for v in a {
                let s = v.as_str().filter(|s| config_name(s)).ok_or_else(|| {
                    err(format!("{section}: allowed_kinds must be a bounded name"))
                })?;
                z.push(s.to_owned())
            }
            z
        } else {
            let mut z = Vec::new();
            for k in &kinds {
                if !z.contains(k) {
                    z.push(k.clone())
                }
            }
            z
        };
        if allowed.is_empty()
            || allowed.len() > 16
            || allowed.iter().collect::<BTreeSet<_>>().len() != allowed.len()
        {
            return Err(err(format!(
                "{section}: allowed_kinds must be a unique non-empty list"
            )));
        }
        if allowed.iter().any(|k| !kinds.contains(k)) {
            return Err(err(format!(
                "{section}: allowed_kinds must name configured spec kinds"
            )));
        }
        let timeout = match t.get("max_timeout_s") {
            None => 30.0,
            Some(x) => {
                let n = x
                    .as_float()
                    .or_else(|| x.as_integer().map(|n| n as f64))
                    .filter(|n| *n > 0.0 && *n <= 86400.0)
                    .ok_or_else(|| {
                        err(format!(
                            "{section}: max_timeout_s must be between 0 and 86400"
                        ))
                    })?;
                n
            }
        };
        let output = match t.get("max_output_bytes") {
            None => 4096,
            Some(x) => x
                .as_integer()
                .filter(|n| (0..=65536).contains(n))
                .ok_or_else(|| {
                    err(format!(
                        "{section}: max_output_bytes is outside the supported range"
                    ))
                })?,
        };
        let allow = if let Some(x) = t.get("command_allowlist") {
            let a = x
                .as_array()
                .filter(|a| !a.is_empty() && a.len() <= 64)
                .ok_or_else(|| {
                    err(format!(
                        "{section}: command_allowlist must be a bounded list"
                    ))
                })?;
            let mut v = Vec::new();
            for p in a {
                let p = argv(p, &section)?;
                if v.contains(&p) {
                    return Err(err(format!(
                        "{section}: command_allowlist contains duplicates"
                    )));
                }
                v.push(p)
            }
            Some(v)
        } else {
            None
        };
        out.push(Relay {
            name,
            specs,
            allowed_kinds: allowed,
            max_timeout_s: timeout,
            command_allowlist: allow,
            max_output_bytes: output,
        });
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};
    #[test]
    fn relay_defaults_sorted_options_and_explicit_order() {
        let v:toml::Value="[relays.zed]\nspecs=[{kind='ssh',options={z=2,a='x'}}]\n[relays.alpha]\nspecs=[{kind='local'}]".parse().unwrap();
        let r = parse_relays(&v, "x", &["zed".into(), "alpha".into()]).unwrap();
        assert_eq!(r[0].name, "zed");
        assert_eq!(r[0].specs[0].options[0].0, "a");
        assert_eq!(r[0].max_timeout_s, 30.0);
    }
    #[test]
    fn relay_rejects_duplicate_signatures_and_shell() {
        for input in [
            "[relays.r]\nspecs=[{kind='x'},{kind='x'}]",
            "[relays.r]\nspecs=[{kind='x'}]\ncommand_allowlist=[['sh','-c','x']]",
        ] {
            let v: toml::Value = input.parse().unwrap();
            assert!(parse_relays(&v, "x", &[]).is_err());
        }
    }

    #[test]
    fn shared_python_oracle_fixtures() {
        let cases: Vec<Value> = include_str!("../../../fixtures/config-legacy-relays/cases.jsonl")
            .lines()
            .map(|line| serde_json::from_str(line).expect("fixture JSON parses"))
            .collect();
        let expected: Vec<Value> = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-relays/expected.json"
        ))
        .expect("Python oracle projections parse");
        for (case, oracle) in cases.iter().zip(expected.iter()) {
            let input = case["toml"].as_str().unwrap();
            let value: toml::Value = input.parse().unwrap();
            let order: Vec<String> = case["order"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap().to_owned())
                .collect();
            let result = parse_relays(&value, "defaults", &order);
            let actual = match result {
                Ok(relays) => json!({"id": case["id"], "ok": relays.iter().map(|r| json!({
                    "name":r.name,"specs":r.specs.iter().map(|s|json!({"kind":s.kind,"name":s.name,"options":s.options.iter().map(|(k,v)|json!([k,match v {Scalar::String(x)=>json!(x),Scalar::Integer(x)=>json!(x),Scalar::Boolean(x)=>json!(x)}])).collect::<Vec<_>>() })).collect::<Vec<_>>(),
                    "allowed_kinds":r.allowed_kinds,"max_timeout_s":r.max_timeout_s,"command_allowlist":r.command_allowlist,"max_output_bytes":r.max_output_bytes
                })).collect::<Vec<_>>() }),
                Err(error) => json!({"id":case["id"],"error":error.to_string()}),
            };
            assert_eq!(&actual, oracle, "fixture {}", case["id"]);
        }
    }
}
