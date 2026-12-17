//! Pure parser for the `[runtime.services]` and `[runtime.tunnels]` tables.
//!
//! The caller supplies relay names and table order. This module performs no
//! filesystem or environment access and never resolves secret references.
use std::collections::BTreeSet;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RuntimeService {
    pub name: String,
    pub command: Vec<String>,
    pub workdir: Option<String>,
    pub relay: Option<String>,
    pub mode: String,
    pub description: String,
    pub env: Vec<(String, String)>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RuntimeTunnel {
    pub name: String,
    pub relay: String,
    pub target: String,
    pub local_port: i64,
    pub description: String,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RuntimeConfig {
    pub services: Vec<RuntimeService>,
    pub tunnels: Vec<RuntimeTunnel>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RuntimeError(pub String);
impl std::fmt::Display for RuntimeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for RuntimeError {}
fn err(s: impl Into<String>) -> RuntimeError {
    RuntimeError(s.into())
}

fn config_name(s: &str) -> bool {
    let mut b = s.bytes();
    matches!(b.next(), Some(c) if c.is_ascii_alphabetic())
        && s.len() <= 64
        && b.all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
}
fn repo_dir(s: &str) -> Result<String, RuntimeError> {
    let s = s.replace('\\', "/");
    if s.is_empty()
        || s.starts_with('/')
        || s.as_bytes().get(1) == Some(&b':') && s.as_bytes().get(2) == Some(&b'/')
        || s.bytes()
            .any(|b| b == b'*' || b == b'?' || b == b'[' || b == b']')
    {
        return Err(err("workdir must be a repository-relative directory"));
    }
    let mut parts = Vec::new();
    for p in s.split('/') {
        if p == ".." {
            if parts.pop().is_none() {
                return Err(err("workdir must stay inside the repository root"));
            }
        } else if !p.is_empty() && p != "." {
            parts.push(p);
        }
    }
    Ok(if parts.is_empty() {
        ".".into()
    } else {
        parts.join("/")
    })
}
fn sensitive(s: &str) -> bool {
    let s = s.to_ascii_lowercase();
    [
        "secret",
        "password",
        "passwd",
        "token",
        "credential",
        "access_key",
        "access-key",
        "private_key",
        "private-key",
        "api_key",
        "api-key",
        "authorization",
        "environment",
        "env_var",
    ]
    .iter()
    .any(|x| s.contains(x))
}
fn secret_ref(s: &str) -> bool {
    if s.chars().count() > 1024
        || s.chars().any(|c| (c as u32) < 32 || c as u32 == 127)
        || !s.starts_with("secret://")
    {
        return false;
    }
    let Some((provider, rest)) = s[9..].split_once('/') else {
        return false;
    };
    if rest.is_empty()
        || !provider
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    {
        return false;
    }
    let parts: Vec<_> = rest.split('/').collect();
    if parts
        .iter()
        .any(|p| p.is_empty() || p.contains("..") || p.contains('%') || p.contains('\\'))
    {
        return false;
    }
    match provider.to_ascii_lowercase().as_str() {
        "env" => {
            parts.len() == 1
                && parts[0]
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'_')
        }
        "keyring" => {
            parts.len() == 2
                && parts.iter().all(|p| {
                    p.bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"_.@+-".contains(&b))
                })
        }
        "pass" => {
            parts.len() <= 8
                && parts.iter().all(|p| {
                    p.bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"_./@+-".contains(&b))
                })
        }
        "op" => {
            parts.len() == 3
                && parts.iter().all(|p| {
                    p.bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"_.@+-".contains(&b))
                })
        }
        "session" => {
            parts.len() == 1
                && parts[0]
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
        }
        "file" => true,
        _ => false,
    }
}
fn argv(v: &toml::Value) -> Result<Vec<String>, RuntimeError> {
    let a = v
        .as_array()
        .ok_or_else(|| err("command must be a non-empty argv list"))?;
    if a.is_empty() || a.len() > 128 {
        return Err(err("command must be a non-empty argv list"));
    }
    let shells = ["sh", "bash", "dash", "zsh", "fish", "cmd", "powershell"];
    let mut out: Vec<String> = Vec::new();
    let mut total = 0usize;
    for (i, value) in a.iter().enumerate() {
        let s = value
            .as_str()
            .ok_or_else(|| err("command contains an unsafe argv value"))?;
        if s.is_empty()
            || s.len() > 4096
            || s.chars().any(|c| c.is_control())
            || s.chars().any(|c| ";&|`$<>\\\n\r".contains(c))
        {
            return Err(err("command contains an unsafe argv value"));
        }
        if i == 0
            && (s.chars().any(char::is_whitespace)
                || shells.contains(
                    &s.rsplit('/')
                        .next()
                        .unwrap_or(s)
                        .to_ascii_lowercase()
                        .as_str(),
                ))
        {
            return Err(err("command must not use a shell command string"));
        }
        if s.split_once('=').is_some_and(|(k, _)| {
            !k.is_empty()
                && k.bytes()
                    .next()
                    .is_some_and(|b| b.is_ascii_alphabetic() || b == b'_')
                && k.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
        }) || sensitive(s.split_once('=').map_or(s, |(k, _)| k))
            && (s.starts_with('-') || s.contains('='))
        {
            return Err(err(
                "command contains credential-like arguments or an environment assignment",
            ));
        }
        total += s.len();
        if total > 32768 {
            return Err(err("command exceeds the supported size"));
        }
        out.push(s.into());
    }
    let first = out[0]
        .rsplit('/')
        .next()
        .unwrap_or(&out[0])
        .to_ascii_lowercase();
    if shells.contains(&first.as_str())
        || out.len() > 1 && first == "powershell" && out[1] == "-Command"
        || out.len() > 1
            && ["sh", "bash", "dash", "zsh", "fish", "cmd"].contains(&first.as_str())
            && ["-c", "/c"].contains(&out[1].as_str())
    {
        return Err(err("command must not invoke a shell"));
    }
    Ok(out)
}
fn description(v: Option<&toml::Value>) -> Result<String, RuntimeError> {
    let Some(v) = v else { return Ok(String::new()) };
    let s = v
        .as_str()
        .ok_or_else(|| err("description must be bounded structural text"))?;
    if s.is_empty()
        || s.len() > 256
        || sensitive(s)
        || !s
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b" _.,:/@#*?+[]-".contains(&b))
    {
        return Err(err("description must be bounded structural text"));
    }
    Ok(s.trim().into())
}
fn entries<'a>(
    v: Option<&'a toml::Value>,
    section: &str,
    order: Option<&[String]>,
) -> Result<Vec<(&'a str, &'a toml::value::Table)>, RuntimeError> {
    let Some(v) = v else { return Ok(vec![]) };
    let t = v
        .as_table()
        .ok_or_else(|| err(format!("[{section}] must contain named tables")))?;
    if t.len() > 100 {
        return Err(err(format!("[{section}] exceeds the 100-table limit")));
    }
    let mut names: Vec<&str> = if let Some(order) = order {
        order
            .iter()
            .filter_map(|n| t.keys().find(|key| *key == n).map(String::as_str))
            .collect()
    } else {
        t.keys().map(String::as_str).collect()
    };
    for n in t.keys() {
        if !names.contains(&n.as_str()) {
            names.push(n);
        }
    }
    names
        .into_iter()
        .map(|n| {
            if !config_name(n) {
                return Err(err(format!("[{section}] name must be a bounded name")));
            }
            let x = t[n]
                .as_table()
                .ok_or_else(|| err(format!("[{section}.{n}] must be a table")))?;
            Ok((n, x))
        })
        .collect()
}

/// Parse runtime tables. `relay_names` includes local and explicitly supplied cross-file names.
pub fn parse_runtime(
    data: &toml::Value,
    relay_names: &BTreeSet<String>,
    service_order: Option<&[String]>,
    tunnel_order: Option<&[String]>,
) -> Result<RuntimeConfig, RuntimeError> {
    let empty = toml::value::Table::new();
    let runtime = match data.get("runtime") {
        None => &empty,
        Some(v) => v
            .as_table()
            .ok_or_else(|| err("[runtime] must be a table"))?,
    };
    if let Some(k) = runtime
        .keys()
        .find(|k| !["services", "tunnels"].contains(&k.as_str()))
    {
        return Err(err(format!("unknown key(s) in [runtime]: {k}")));
    }
    let mut services = Vec::new();
    for (name, t) in entries(runtime.get("services"), "runtime.services", service_order)? {
        let allowed = ["command", "workdir", "relay", "mode", "description", "env"];
        if let Some(k) = t.keys().find(|k| !allowed.contains(&k.as_str())) {
            return Err(err(format!(
                "unknown key(s) in [runtime.services.{name}]: {k}"
            )));
        }
        let command = argv(
            t.get("command")
                .ok_or_else(|| err(format!("[runtime.services.{name}]: command is required")))?,
        )?;
        let workdir = t
            .get("workdir")
            .map(|v| {
                let s = v.as_str().ok_or_else(|| err("workdir must be a string"))?;
                repo_dir(s)
            })
            .transpose()?;
        let relay = t
            .get("relay")
            .map(|v| {
                v.as_str()
                    .ok_or_else(|| err("relay must be a bounded name"))
            })
            .transpose()?
            .map(str::to_owned);
        if let Some(r) = &relay {
            if !config_name(r) {
                return Err(err("relay must be a bounded name"));
            }
            if !relay_names.contains(r) {
                return Err(err(format!("relay {r:?} is not configured")));
            }
        }
        let mode = t.get("mode").map_or(Ok("background"), |v| {
            v.as_str()
                .ok_or_else(|| err("mode must be background or foreground"))
        })?;
        if !["background", "foreground"].contains(&mode) {
            return Err(err("mode must be background or foreground"));
        }
        let description = description(t.get("description"))?;
        let mut env = Vec::new();
        if let Some(v) = t.get("env") {
            let e = v
                .as_table()
                .ok_or_else(|| err("env must be a table of names to strings"))?;
            if e.len() > 64 {
                return Err(err("env exceeds the 64-entry limit"));
            }
            for (n, v) in e {
                if n.is_empty()
                    || n.len() > 128
                    || !n.bytes().enumerate().all(|(i, b)| {
                        if i == 0 {
                            b.is_ascii_alphabetic() || b == b'_'
                        } else {
                            b.is_ascii_alphanumeric() || b == b'_'
                        }
                    })
                {
                    return Err(err("env name is invalid"));
                }
                let x = v
                    .as_str()
                    .ok_or_else(|| err("env value must be a non-empty string"))?;
                if x.is_empty() {
                    return Err(err("env value must be a non-empty string"));
                }
                if x.chars().count() > 4096 {
                    return Err(err("env value exceeds 4096 characters"));
                }
                if x.chars().any(|c| c.is_control()) {
                    return Err(err("env value contains a control character"));
                }
                if x.starts_with("secret://") {
                    if !secret_ref(x) {
                        return Err(err("invalid secret reference"));
                    }
                } else if sensitive(n) {
                    return Err(err("credential-like env name requires secret://"));
                }
                env.push((n.clone(), x.into()));
            }
        }
        env.sort();
        services.push(RuntimeService {
            name: name.into(),
            command,
            workdir,
            relay,
            mode: mode.into(),
            description,
            env,
        });
    }
    let mut tunnels = Vec::new();
    for (name, t) in entries(runtime.get("tunnels"), "runtime.tunnels", tunnel_order)? {
        let allowed = ["relay", "target", "local_port", "description"];
        if let Some(k) = t.keys().find(|k| !allowed.contains(&k.as_str())) {
            return Err(err(format!(
                "unknown key(s) in [runtime.tunnels.{name}]: {k}"
            )));
        }
        let relay = t
            .get("relay")
            .and_then(toml::Value::as_str)
            .ok_or_else(|| err("relay and target are required"))?;
        if !config_name(relay) {
            return Err(err("relay must be a bounded name"));
        }
        if !relay_names.contains(relay) {
            return Err(err(format!("relay {relay:?} is not configured")));
        }
        let target = t
            .get("target")
            .and_then(toml::Value::as_str)
            .ok_or_else(|| err("relay and target are required"))?;
        if target.len() > 259 {
            return Err(err("target must be HOST:PORT"));
        }
        let (host, port) = target
            .rsplit_once(':')
            .ok_or_else(|| err("target must be HOST:PORT"))?;
        if host.is_empty()
            || host.len() > 253
            || port.is_empty()
            || port.len() > 5
            || !port.bytes().all(|b| b.is_ascii_digit())
        {
            return Err(err("target must be HOST:PORT"));
        }
        let labels: Vec<_> = host.split('.').collect();
        if labels.iter().any(|l| {
            l.is_empty()
                || l.len() > 63
                || !l.bytes().next().is_some_and(|b| b.is_ascii_alphanumeric())
                || !l.bytes().last().is_some_and(|b| b.is_ascii_alphanumeric())
                || !l.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
        }) {
            return Err(err("target host is invalid"));
        }
        let port: u32 = port
            .parse()
            .map_err(|_| err("target port is outside 1..65535"))?;
        if !(1..=65535).contains(&port) {
            return Err(err("target port is outside 1..65535"));
        }
        let local = t.get("local_port").map_or(Ok(0i64), |v| {
            v.as_integer()
                .ok_or_else(|| err("local_port is outside 0..65535"))
        })?;
        if !(0..=65535).contains(&local) {
            return Err(err("local_port is outside 0..65535"));
        }
        tunnels.push(RuntimeTunnel {
            name: name.into(),
            relay: relay.into(),
            target: format!("{host}:{port}"),
            local_port: local,
            description: description(t.get("description"))?,
        });
    }
    Ok(RuntimeConfig { services, tunnels })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn parse(s: &str) -> Result<RuntimeConfig, RuntimeError> {
        let v = s.parse::<toml::Value>().unwrap();
        parse_runtime(&v, &["local".into()].into(), None, None)
    }
    #[test]
    fn accepts_service_and_tunnel() {
        let x=parse("[runtime.services.api]\ncommand=['python','-m','app']\nworkdir='src/./api'\nmode='foreground'\n[runtime.services.api.env]\nTOKEN='secret://env/APP_TOKEN'\n[runtime.tunnels.db]\nrelay='local'\ntarget='db.example:00080'\n").unwrap();
        assert_eq!(x.services[0].workdir.as_deref(), Some("src/api"));
        assert_eq!(x.services[0].env[0].0, "TOKEN");
        assert_eq!(x.tunnels[0].target, "db.example:80");
    }
    #[test]
    fn rejects_unsafe_argv_and_unconfigured_relay() {
        assert!(parse("[runtime.services.x]\ncommand=['sh','-c','id']").is_err());
        assert!(parse("[runtime.services.x]\ncommand=['run']\nrelay='other'").is_err());
    }
    #[test]
    fn rejects_bad_secret_and_host() {
        assert!(parse("[runtime.services.x]\ncommand=['run']\n[runtime.services.x.env]\nTOKEN='secret://unknown/a' ").is_err());
        assert!(parse("[runtime.tunnels.db]\nrelay='local'\ntarget='-bad:22'").is_err());
    }
    #[test]
    fn shared_python_oracle_fixtures() {
        for line in include_str!("../../../fixtures/config-legacy-runtime/cases.jsonl").lines() {
            let c: serde_json::Value = serde_json::from_str(line).unwrap();
            let value = c["toml"].as_str().unwrap().parse::<toml::Value>().unwrap();
            let relays: BTreeSet<String> = c["relays"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap().to_owned())
                .collect();
            let services: Vec<String> = c["services_order"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap().to_owned())
                .collect();
            let tunnels: Vec<String> = c["tunnels_order"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap().to_owned())
                .collect();
            let result = parse_runtime(&value, &relays, Some(&services), Some(&tunnels));
            if c["error"] == true {
                assert!(result.is_err(), "{} unexpectedly succeeded", c["id"]);
                continue;
            }
            let result = result.unwrap();
            let actual = serde_json::json!({
                "services":result.services.iter().map(|x|serde_json::json!({"name":x.name,"command":x.command,"workdir":x.workdir,"relay":x.relay,"mode":x.mode,"description":x.description,"env":x.env})).collect::<Vec<_>>(),
                "tunnels":result.tunnels.iter().map(|x|serde_json::json!({"name":x.name,"relay":x.relay,"target":x.target,"local_port":x.local_port,"description":x.description})).collect::<Vec<_>>()
            });
            assert_eq!(actual, c["expect"], "fixture {}", c["id"]);
        }
    }
}
