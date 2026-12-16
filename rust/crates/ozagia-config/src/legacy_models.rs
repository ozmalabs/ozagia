//! First I0l slice: remote state, environment, and service model parsing.
//!
//! This module has no ambient filesystem or environment access. The remaining
//! I0l branches (relays, runtime, and migration) are deliberately not claimed
//! by this slice and must be added before the DAG node can close.
use std::collections::BTreeSet;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ModelError {
    pub source: String,
    pub message: String,
}
impl std::fmt::Display for ModelError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.source, self.message)
    }
}
impl std::error::Error for ModelError {}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RemoteState {
    pub consumer: String,
    pub name: String,
    pub producer: String,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Environment {
    pub name: String,
    pub paths: Vec<String>,
    pub namespaces: Vec<String>,
    pub account_alias: Option<String>,
    pub region: Option<String>,
    pub cluster: Option<String>,
    pub risk: Option<String>,
    pub pipelines: Vec<String>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Service {
    pub name: String,
    pub chart: Option<String>,
    pub values_globs: Vec<String>,
    pub buildspec: Option<String>,
    pub pipeline: Option<String>,
    pub namespace: Option<String>,
    pub environment: Option<String>,
    pub paths: Vec<String>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LegacyModelsSlice {
    pub remote_states: Vec<RemoteState>,
    pub environments: Vec<Environment>,
    pub services: Vec<Service>,
}

fn error(source: &str, message: impl Into<String>) -> ModelError {
    ModelError {
        source: source.into(),
        message: message.into(),
    }
}
fn table<'a>(
    v: &'a toml::Value,
    key: &str,
    source: &str,
) -> Result<&'a toml::map::Map<String, toml::Value>, ModelError> {
    v.get(key).map_or(Ok(empty_table()), |x| {
        x.as_table()
            .ok_or_else(|| error(source, format!("[{key}] must be a table")))
    })
}
fn empty_table() -> &'static toml::map::Map<String, toml::Value> {
    static EMPTY: std::sync::OnceLock<toml::map::Map<String, toml::Value>> =
        std::sync::OnceLock::new();
    EMPTY.get_or_init(Default::default)
}
fn structural(v: &toml::Value, key: &str, source: &str) -> Result<String, ModelError> {
    let s = v.as_str().ok_or_else(|| {
        error(
            source,
            format!("{key} must be a bounded non-secret structural string"),
        )
    })?;
    let valid = !s.is_empty()
        && s.len() <= 256
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_./:@#*?+[]-".contains(&b))
        && !s.replace('\\', "/").split('/').any(|p| p == "..");
    if !valid {
        return Err(error(
            source,
            format!("{key} must be a bounded non-secret structural string"),
        ));
    }
    Ok(s.to_owned())
}
fn path_pattern(v: &toml::Value, key: &str, source: &str) -> Result<String, ModelError> {
    let mut s = structural(v, key, source)?;
    s = s.replace('\\', "/");
    if s.starts_with('/')
        || s.as_bytes().get(1) == Some(&b':') && s.as_bytes().get(2) == Some(&b'/')
        || s.split('/').any(|p| p == "..")
    {
        return Err(error(
            source,
            format!("{key} must stay inside the repository root"),
        ));
    }
    Ok(s)
}
fn repo_dir(v: &toml::Value, key: &str, source: &str) -> Result<String, ModelError> {
    let s = path_pattern(v, key, source)?;
    if s.bytes().any(|b| b"*?[]".contains(&b)) {
        return Err(error(
            source,
            format!("{key} entries must be repository-relative directories"),
        ));
    }
    let mut parts = Vec::new();
    for p in s.split('/') {
        if p.is_empty() || p == "." {
            continue;
        }
        if p == ".." {
            parts.pop();
        } else {
            parts.push(p);
        }
    }
    Ok(if parts.is_empty() {
        ".".into()
    } else {
        parts.join("/")
    })
}
fn list(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    where_: &str,
    limit: usize,
) -> Result<Vec<toml::Value>, ModelError> {
    let Some(v) = t.get(key) else {
        return Ok(vec![]);
    };
    let a = v
        .as_array()
        .ok_or_else(|| error(where_, format!("{key} must be a list of strings")))?;
    if a.len() > limit {
        return Err(error(
            where_,
            format!("{key} exceeds the {limit}-item limit"),
        ));
    }
    if a.iter().any(|x| !x.is_str()) {
        return Err(error(where_, format!("{key} must be a list of strings")));
    }
    Ok(a.clone())
}
fn dedup(v: Vec<String>) -> Vec<String> {
    let mut seen = BTreeSet::new();
    v.into_iter().filter(|x| seen.insert(x.clone())).collect()
}
fn named<'a>(
    root: &'a toml::map::Map<String, toml::Value>,
    key: &str,
    source: &str,
    source_order: Option<&[String]>,
) -> Result<Vec<(&'a str, &'a toml::map::Map<String, toml::Value>)>, ModelError> {
    let Some(v) = root.get(key) else {
        return Ok(vec![]);
    };
    let t = v
        .as_table()
        .ok_or_else(|| error(source, format!("[{key}] must contain named tables")))?;
    if t.len() > 100 {
        return Err(error(
            source,
            format!("[{key}] exceeds the 100-table limit"),
        ));
    }
    let mut entries: Vec<_> = if let Some(order) = source_order {
        let mut ordered = Vec::with_capacity(t.len());
        for name in order {
            if let Some((key, value)) = t.iter().find(|(key, _)| *key == name) {
                ordered.push((key.as_str(), value));
            }
        }
        for (name, value) in t {
            if !order.iter().any(|item| item == name) {
                ordered.push((name, value));
            }
        }
        ordered
    } else {
        t.iter()
            .map(|(name, value)| (name.as_str(), value))
            .collect()
    };
    entries
        .drain(..)
        .map(|(n, v)| {
            let valid = !n.is_empty()
                && n.len() <= 256
                && n.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_./:@#*?+[]-".contains(&b))
                && !n.replace('\\', "/").split('/').any(|p| p == "..");
            if !valid {
                return Err(error(
                    source,
                    "name must be a bounded non-secret structural string",
                ));
            }
            let x = v
                .as_table()
                .ok_or_else(|| error(source, format!("[{key}.{n}] must be a table")))?;
            let allowed: &[&str] = if key == "environments" {
                &[
                    "paths",
                    "namespaces",
                    "account_alias",
                    "region",
                    "cluster",
                    "risk",
                    "pipelines",
                ]
            } else {
                &[
                    "chart",
                    "values_globs",
                    "buildspec",
                    "pipeline",
                    "namespace",
                    "environment",
                    "paths",
                ]
            };
            if let Some(unknown) = x.keys().find(|k| !allowed.contains(&k.as_str())) {
                return Err(error(
                    source,
                    format!("unknown key(s) in [{key}.{n}]: {unknown}"),
                ));
            }
            Ok((n, x))
        })
        .collect()
}
fn optional(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    where_: &str,
    path: bool,
) -> Result<Option<String>, ModelError> {
    match t.get(key) {
        None => Ok(None),
        Some(v) => {
            if path {
                repo_dir(v, key, where_).map(Some)
            } else {
                structural(v, key, where_).map(Some)
            }
        }
    }
}
fn string_list(
    t: &toml::map::Map<String, toml::Value>,
    key: &str,
    where_: &str,
    path: bool,
) -> Result<Vec<String>, ModelError> {
    let vals = list(t, key, where_, 100)?;
    let mut out = Vec::new();
    for v in vals {
        out.push(if path {
            repo_dir(&v, key, where_)?
        } else {
            structural(&v, key, where_)?
        });
    }
    Ok(dedup(out))
}

/// Parse the covered I0l branches. Source is retained in all failures.
pub fn parse_legacy_models_slice(
    value: &toml::Value,
    source: &str,
    extra_environment_names: &BTreeSet<String>,
    model_order: &std::collections::BTreeMap<String, Vec<String>>,
) -> Result<LegacyModelsSlice, ModelError> {
    let root = value
        .as_table()
        .ok_or_else(|| error(source, "document must be a table"))?;
    let mut remote_states = Vec::new();
    let iac = table(value, "iac", source)?;
    if let Some(v) = iac.get("remote_states") {
        let a = v
            .as_array()
            .ok_or_else(|| error(source, "[iac]: remote_states must be an array of tables"))?;
        if a.len() > 256 {
            return Err(error(
                source,
                "[iac]: remote_states exceeds the 256-item limit",
            ));
        }
        let mut seen = BTreeSet::new();
        for (i, x) in a.iter().enumerate() {
            let loc = format!("{source} [iac.remote_states[{i}]]");
            let t = x
                .as_table()
                .ok_or_else(|| error(&loc, "entry must be a table"))?;
            if let Some(unknown) = t
                .keys()
                .find(|k| !["consumer", "name", "producer"].contains(&k.as_str()))
            {
                return Err(error(&loc, format!("unknown key(s): {unknown}")));
            }
            if t.len() != 3
                || !["consumer", "name", "producer"]
                    .iter()
                    .all(|k| t.contains_key(*k))
            {
                return Err(error(&loc, "consumer, name and producer are required"));
            }
            let c = repo_dir(&t["consumer"], "consumer", &loc)?;
            let n = structural(&t["name"], "name", &loc)?;
            let p = repo_dir(&t["producer"], "producer", &loc)?;
            if !seen.insert((c.clone(), n.clone())) {
                return Err(error(&loc, "duplicate consumer/name mapping"));
            }
            remote_states.push(RemoteState {
                consumer: c,
                name: n,
                producer: p,
            });
        }
    }
    let mut environments = Vec::new();
    for (n, t) in named(
        root,
        "environments",
        source,
        model_order.get("environments").map(Vec::as_slice),
    )? {
        let loc = format!("{source} [environments.{n}]");
        let paths = string_list(t, "paths", &loc, true)?;
        let namespaces = string_list(t, "namespaces", &loc, false)?;
        let pipelines = string_list(t, "pipelines", &loc, false)?;
        environments.push(Environment {
            name: n.into(),
            paths,
            namespaces,
            account_alias: optional(t, "account_alias", &loc, false)?,
            region: optional(t, "region", &loc, false)?,
            cluster: optional(t, "cluster", &loc, false)?,
            risk: optional(t, "risk", &loc, false)?,
            pipelines,
        });
    }
    let env_names: BTreeSet<String> = environments
        .iter()
        .map(|x| x.name.clone())
        .chain(extra_environment_names.iter().cloned())
        .collect();
    let mut services = Vec::new();
    for (n, t) in named(
        root,
        "services",
        source,
        model_order.get("services").map(Vec::as_slice),
    )? {
        let loc = format!("{source} [services.{n}]");
        let values = list(t, "values_globs", &loc, 100)?
            .iter()
            .map(|v| path_pattern(v, "values_globs", &loc))
            .collect::<Result<Vec<_>, _>>()?;
        let environment = optional(t, "environment", &loc, false)?;
        if environment.as_ref().is_some_and(|x| !env_names.contains(x)) {
            return Err(error(
                &loc,
                format!(
                    "environment {:?} is not configured",
                    environment.as_ref().unwrap()
                ),
            ));
        }
        services.push(Service {
            name: n.into(),
            chart: optional(t, "chart", &loc, true)?,
            values_globs: dedup(values),
            buildspec: optional(t, "buildspec", &loc, true)?,
            pipeline: optional(t, "pipeline", &loc, true)?,
            namespace: optional(t, "namespace", &loc, false)?,
            environment,
            paths: string_list(t, "paths", &loc, true)?,
        });
    }
    Ok(LegacyModelsSlice {
        remote_states,
        environments,
        services,
    })
}

#[cfg(test)]
mod tests {
    use super::{parse_legacy_models_slice, LegacyModelsSlice};
    use serde_json::{json, Value as Json};
    use std::collections::BTreeSet;

    fn projection(value: LegacyModelsSlice) -> Json {
        json!({
            "remote_states": value.remote_states.into_iter().map(|x| json!({"consumer":x.consumer,"name":x.name,"producer":x.producer})).collect::<Vec<_>>(),
            "environments": value.environments.into_iter().map(|x| json!({"name":x.name,"paths":x.paths,"namespaces":x.namespaces,"account_alias":x.account_alias,"region":x.region,"cluster":x.cluster,"risk":x.risk,"pipelines":x.pipelines})).collect::<Vec<_>>(),
            "services": value.services.into_iter().map(|x| json!({"name":x.name,"chart":x.chart,"values_globs":x.values_globs,"buildspec":x.buildspec,"pipeline":x.pipeline,"namespace":x.namespace,"environment":x.environment,"paths":x.paths})).collect::<Vec<_>>(),
        })
    }

    #[test]
    fn shared_model_slice_cases_match_python_projections() {
        let cases: Vec<Json> = include_str!("../../../fixtures/config-legacy-models/cases.jsonl")
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        let expected: Vec<Json> = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-models/expected.json"
        ))
        .unwrap();
        assert_eq!(cases.len(), expected.len());
        for (case, want) in cases.into_iter().zip(expected) {
            let id = case["id"].as_str().unwrap();
            let data: toml::Value = serde_json::from_value(case["data"].clone()).unwrap();
            let extras: BTreeSet<String> = case
                .get("extra_environment_names")
                .and_then(Json::as_array)
                .into_iter()
                .flatten()
                .map(|v| v.as_str().unwrap().to_owned())
                .collect();
            let model_order = case
                .get("model_order")
                .and_then(Json::as_object)
                .map(|m| {
                    m.iter()
                        .map(|(k, v)| {
                            (
                                k.clone(),
                                v.as_array()
                                    .unwrap()
                                    .iter()
                                    .map(|x| x.as_str().unwrap().to_owned())
                                    .collect(),
                            )
                        })
                        .collect()
                })
                .unwrap_or_default();
            let got = parse_legacy_models_slice(&data, id, &extras, &model_order);
            if want.get("error").is_some() {
                let error = got.expect_err(&format!("{id} should be rejected"));
                assert!(
                    error.source.starts_with(id),
                    "source context for {id}: {}",
                    error.source
                );
            } else {
                assert_eq!(projection(got.unwrap()), want["ok"], "case {id}");
            }
        }
    }
}
