//! Opt-in, caller-driven composition of the Rust project configuration APIs.
//!
//! The loader has no ambient filesystem, environment, or process access. The
//! caller supplies selected paths, raw bytes, metadata, ordering, root facts,
//! and migration filesystem facts. Python remains the production authority.
use ozagia_config::{
    map_project_config, parse_legacy_flat, parse_legacy_migration, parse_legacy_models_slice,
    parse_relays, parse_runtime, source_signature, validate_registry_value,
    validate_registry_value_at, validate_then_merge, ConfigCache, ConfigCacheKey, LegacyFlatConfig,
    LegacyMigration, LegacyModelsSlice, MergeResult, MigrationFsFacts, Relay, RuntimeConfig,
    SourceKind, SourceSignature,
};
use ozagia_config::{read_scoped_config_sources_with_metadata, ConfigSources};
use ozagia_security_config::{self as security, Policy};
use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

pub const MAX_CONFIG_BYTES: usize = 2 * 1024 * 1024;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SourceBytes {
    pub path: PathBuf,
    pub bytes: Vec<u8>,
    pub mtime_ns: i128,
    /// `false` represents a selected but unreadable source (signature retained,
    /// parse fails closed for project configuration).
    pub readable: bool,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct SourceOrder {
    /// TOML table key order captured by the caller before deserialization.
    pub models: BTreeMap<String, Vec<String>>,
    pub relays: Vec<String>,
    pub runtime_services: Vec<String>,
    pub runtime_tunnels: Vec<String>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct RootFacts {
    pub has_src: bool,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct LoaderInputs {
    pub root: PathBuf,
    /// Explicitly selected historical file; never discovered by this API.
    pub legacy: Option<SourceBytes>,
    /// Explicit `<root>/ozagia/config.toml` source when present.
    pub registry: Option<SourceBytes>,
    pub root_facts: RootFacts,
    pub migration_facts: MigrationFsFacts,
    /// Separate ordering snapshots keyed by source path.
    pub order: BTreeMap<PathBuf, SourceOrder>,
    /// Injected environment snapshot for security policy only. Pass an empty
    /// map to disable environment overrides.
    pub security_environment: BTreeMap<String, String>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct LoadedConfig {
    pub merged: MergeResult,
    pub legacy_flat: Option<LegacyFlatConfig>,
    pub relays: Vec<Relay>,
    pub runtime: RuntimeConfig,
    pub migration: LegacyMigration,
    pub models: LegacyModelsSlice,
    pub security: Policy,
    pub signatures: (SourceSignature, SourceSignature),
    pub cache_key: ConfigCacheKey,
    /// Parsed values keyed by source kind. Retained to support diagnostics and
    /// downstream adapters without reopening source paths.
    pub source_values: BTreeMap<&'static str, toml::Value>,
}

impl Default for LoadedConfig {
    fn default() -> Self {
        Self {
            merged: MergeResult {
                values: toml::Table::new(),
                unmapped: Vec::new(),
                adapter_base: None,
                active_path: None,
                legacy_path: None,
                registry_path: None,
                cross_environment_names: Default::default(),
                cross_relay_names: Default::default(),
            },
            legacy_flat: None,
            relays: Vec::new(),
            runtime: RuntimeConfig {
                services: Vec::new(),
                tunnels: Vec::new(),
            },
            migration: LegacyMigration::default(),
            models: LegacyModelsSlice {
                remote_states: Vec::new(),
                environments: Vec::new(),
                services: Vec::new(),
            },
            security: security::resolve(None, None, &BTreeMap::new()),
            signatures: (
                source_signature(None, None, None),
                source_signature(None, None, None),
            ),
            cache_key: ConfigCacheKey::new(
                PathBuf::new(),
                source_signature(None, None, None),
                source_signature(None, None, None),
            ),
            source_values: BTreeMap::new(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LoadError(pub String);
impl std::fmt::Display for LoadError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for LoadError {}

fn source_text(source: &SourceBytes) -> Result<&str, LoadError> {
    if !source.readable {
        return Err(LoadError(format!(
            "{}: source is unreadable",
            source.path.display()
        )));
    }
    if source.bytes.len() > MAX_CONFIG_BYTES {
        return Err(LoadError(format!(
            "{}: configuration exceeds the 2 MiB limit",
            source.path.display()
        )));
    }
    std::str::from_utf8(&source.bytes)
        .map_err(|_| LoadError(format!("{}: invalid UTF-8", source.path.display())))
}

fn parse_source(source: &SourceBytes) -> Result<toml::Value, LoadError> {
    let text = source_text(source)?;
    toml::from_str(text).map_err(|_| LoadError(format!("{}: invalid TOML", source.path.display())))
}

impl SourceOrder {
    /// Capture declaration order from selected bytes, including inline tables.
    /// Insert the result into `LoaderInputs::order` under `source.path` before
    /// loading. The snapshot applies only to those bytes. This reads no files
    /// and leaves schema validation to `load`.
    pub fn from_source(source: &SourceBytes) -> Result<Self, LoadError> {
        let document = source_text(source)?
            .parse::<toml_edit::DocumentMut>()
            .map_err(|_| LoadError(format!("{}: invalid TOML", source.path.display())))?;
        let root = document.as_table();
        let keys = |item: Option<&toml_edit::Item>| -> Vec<String> {
            item.and_then(toml_edit::Item::as_table_like)
                .map(|table| table.iter().map(|(key, _)| key.to_owned()).collect())
                .unwrap_or_default()
        };
        let runtime = root.get("runtime").and_then(toml_edit::Item::as_table_like);
        let mut order = Self::default();
        for section in ["environments", "services"] {
            let names = keys(root.get(section));
            if !names.is_empty() {
                order.models.insert(section.to_owned(), names);
            }
        }
        order.relays = keys(root.get("relays"));
        order.runtime_services = keys(runtime.and_then(|table| table.get("services")));
        order.runtime_tunnels = keys(runtime.and_then(|table| table.get("tunnels")));
        Ok(order)
    }
}

fn validate_source_sizes(inputs: &LoaderInputs) -> Result<(), LoadError> {
    for source in [inputs.legacy.as_ref(), inputs.registry.as_ref()]
        .into_iter()
        .flatten()
    {
        if source.bytes.len() > MAX_CONFIG_BYTES {
            return Err(LoadError(format!(
                "{}: configuration exceeds the 2 MiB limit",
                source.path.display()
            )));
        }
    }
    Ok(())
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct LoaderFacts {
    pub root_facts: RootFacts,
    pub migration_facts: MigrationFsFacts,
    pub order: BTreeMap<PathBuf, SourceOrder>,
    pub security_environment: BTreeMap<String, String>,
}

/// Read previously selected config paths through the no-follow 2 MiB boundary,
/// then compose the loader from those bytes. Source discovery remains explicit
/// at the caller, so environment and home-directory policy are not hidden here.
pub fn load_scoped_sources(
    sources: &ConfigSources,
    facts: LoaderFacts,
) -> Result<LoadedConfig, LoadError> {
    load(&scoped_inputs(sources, facts)?)
}

/// Like `load_scoped_sources`, with the shared cache applied after reading the
/// current bytes and computing content signatures.
pub fn load_cached_scoped_sources(
    sources: &ConfigSources,
    facts: LoaderFacts,
    cache: &mut ConfigCache<LoadedConfig>,
) -> Result<std::sync::Arc<LoadedConfig>, LoadError> {
    load_cached(&scoped_inputs(sources, facts)?, cache)
}

fn scoped_inputs(sources: &ConfigSources, facts: LoaderFacts) -> Result<LoaderInputs, LoadError> {
    let raw = read_scoped_config_sources_with_metadata(sources)
        .map_err(|e| LoadError(format!("configuration sources cannot be read safely: {e}")))?;
    let by_path: BTreeMap<PathBuf, (Vec<u8>, i128)> = raw
        .into_iter()
        .map(|(path, bytes, mtime_ns)| (path, (bytes, mtime_ns)))
        .collect();
    let make_source = |path: Option<&PathBuf>| -> Result<Option<SourceBytes>, LoadError> {
        let Some(path) = path else { return Ok(None) };
        let (bytes, mtime_ns) = by_path.get(path).ok_or_else(|| {
            LoadError(format!(
                "selected config source {} was not read",
                path.display()
            ))
        })?;
        Ok(Some(SourceBytes {
            path: path.clone(),
            bytes: bytes.clone(),
            mtime_ns: *mtime_ns,
            readable: true,
        }))
    };
    Ok(LoaderInputs {
        root: sources.root.clone(),
        legacy: make_source(sources.legacy.as_ref())?,
        registry: make_source(sources.repo_exists.then_some(&sources.repo_config))?,
        root_facts: facts.root_facts,
        migration_facts: facts.migration_facts,
        order: facts.order,
        security_environment: facts.security_environment,
    })
}

/// Select config files from explicit process snapshots and load them through
/// bounded no-follow reads. Environment variables are values supplied by the
/// caller; this function never reads the process environment.
pub fn select_and_load_scoped(
    root: &Path,
    env_config: Option<&str>,
    env_state_dir: Option<&str>,
    cwd: &Path,
    home: &Path,
    user_homes: &HashMap<String, PathBuf>,
    facts: LoaderFacts,
) -> Result<LoadedConfig, LoadError> {
    let sources = ozagia_config::scoped_config_sources_with_users(
        root,
        env_config,
        env_state_dir,
        cwd,
        home,
        user_homes,
    )
    .map_err(|error| LoadError(error.to_string()))?;
    load_scoped_sources(&sources, facts)
}

fn cleaned_legacy(
    value: &toml::Value,
    path: &Path,
) -> Result<(toml::Table, Vec<(String, String)>), LoadError> {
    let table = value
        .as_table()
        .ok_or_else(|| LoadError(format!("{}: document must be a table", path.display())))?;
    let mut out = table.clone();
    let mut unmapped = Vec::new();
    if let Some(sec) = out.remove("security") {
        if let Some(sec) = sec.as_table() {
            for (key, value) in sec {
                if ![
                    "enabled",
                    "tools",
                    "allow_network",
                    "fail_on",
                    "exclude",
                    "max_findings",
                    "block_secrets",
                    "secret_allowlist",
                    "finding_allowlist",
                ]
                .contains(&key.as_str())
                    || value.is_table()
                {
                    unmapped.push((
                        format!("security.{key}"),
                        if value.is_table() {
                            "nested table is not mapped"
                        } else {
                            "not a supported security setting"
                        }
                        .into(),
                    ));
                }
            }
        } else {
            unmapped.push(("security".into(), "must be a table".into()));
        }
    }
    out.remove("secrets");
    if table.contains_key("secrets") {
        unmapped.push(("secrets".into(), "read by ozagia.core.secrets".into()));
    }
    for (key, reason) in [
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
        ("mesh", "read by ozagia.core.mesh"),
        ("ozma_mesh", "read by ozagia.core.ozma_mesh"),
        ("outcomes", "read by local outcomes integration policy"),
    ] {
        if out.remove(key).is_some() {
            unmapped.push((key.into(), reason.into()));
        }
    }
    if let Some(testing) = out.remove("testing") {
        let mut doc = toml::Table::new();
        doc.insert("testing".into(), testing);
        let mapped = map_project_config(&doc, &path.display().to_string())
            .map_err(|e| LoadError(e.message))?;
        for (section, value) in mapped.values {
            let dst = out
                .entry(section.clone())
                .or_insert_with(|| toml::Value::Table(toml::Table::new()));
            let (Some(dst), Some(src)) = (dst.as_table_mut(), value.as_table()) else {
                return Err(LoadError(format!(
                    "{}: [testing] aliases conflict",
                    path.display()
                )));
            };
            for (key, value) in src {
                validate_registry_value_at(
                    &format!("{section}.{key}"),
                    value,
                    &path.display().to_string(),
                )
                .map_err(|error| LoadError(error.to_string()))?;
                if dst.contains_key(key) {
                    return Err(LoadError(format!(
                        "{}: [testing] and [{section}] define the same value; use one",
                        path.display()
                    )));
                }
                dst.insert(key.clone(), value.clone());
            }
        }
        unmapped.extend(mapped.unmapped);
    }
    unmapped.sort();
    Ok((out, unmapped))
}

fn resolve_policy(
    legacy: Option<(&Path, &toml::Value)>,
    registry: Option<(&Path, &toml::Value)>,
    env: &BTreeMap<String, String>,
) -> Policy {
    let owned: Vec<(
        String,
        BTreeMap<String, toml::Value>,
        BTreeMap<String, toml::Value>,
        bool,
    )> = [legacy, registry]
        .into_iter()
        .flatten()
        .map(|(p, v)| {
            let section = |n: &str| {
                v.get(n)
                    .and_then(toml::Value::as_table)
                    .map(|t| t.iter().map(|(k, x)| (k.clone(), x.clone())).collect())
                    .unwrap_or_default()
            };
            (
                p.display().to_string(),
                section("security"),
                section("secrets"),
                false,
            )
        })
        .collect();
    let to_source = |i: usize| security::Source {
        path: &owned[i].0,
        security: &owned[i].1,
        secrets: &owned[i].2,
        parse_error: owned[i].3,
    };
    match (legacy.is_some(), registry.is_some()) {
        (true, true) => security::resolve(Some(to_source(0)), Some(to_source(1)), env),
        (true, false) => security::resolve(Some(to_source(0)), None, env),
        (false, true) => security::resolve(None, Some(to_source(0)), env),
        (false, false) => security::resolve(None, None, env),
    }
}

/// Parse, validate each file independently, then merge and resolve policy.
/// All selected inputs and environmental facts are explicit; no path is opened.
pub fn load(inputs: &LoaderInputs) -> Result<LoadedConfig, LoadError> {
    validate_source_sizes(inputs)?;
    let legacy_sig = inputs
        .legacy
        .as_ref()
        .map(|s| {
            source_signature(
                Some(s.path.clone()),
                Some(s.mtime_ns),
                s.readable.then_some(s.bytes.as_slice()),
            )
        })
        .unwrap_or_else(|| source_signature(None, None, None));
    let registry_sig = inputs
        .registry
        .as_ref()
        .map(|s| {
            source_signature(
                Some(s.path.clone()),
                Some(s.mtime_ns),
                s.readable.then_some(s.bytes.as_slice()),
            )
        })
        .unwrap_or_else(|| source_signature(None, None, None));
    let key = ConfigCacheKey::new(
        inputs.root.clone(),
        legacy_sig.clone(),
        registry_sig.clone(),
    );
    let legacy_value = inputs.legacy.as_ref().map(parse_source).transpose()?;
    let registry_value = inputs.registry.as_ref().map(parse_source).transpose()?;
    let (legacy_values, legacy_unmapped) = match (&legacy_value, &inputs.legacy) {
        (Some(v), Some(s)) => cleaned_legacy(v, &s.path)?,
        _ => (toml::Table::new(), vec![]),
    };
    let (registry_values, registry_unmapped) = match (&registry_value, &inputs.registry) {
        (Some(v), Some(s)) => {
            let t = v.as_table().ok_or_else(|| {
                LoadError(format!("{}: document must be a table", s.path.display()))
            })?;
            if let Some(security) = t.get("security") {
                let fields = security.as_table().ok_or_else(|| {
                    LoadError(format!("{}: [security] must be a table", s.path.display()))
                })?;
                for (name, value) in fields {
                    if [
                        "enabled",
                        "tools",
                        "allow_network",
                        "fail_on",
                        "exclude",
                        "max_findings",
                        "block_secrets",
                        "secret_allowlist",
                        "finding_allowlist",
                    ]
                    .contains(&name.as_str())
                    {
                        validate_registry_value(&format!("security.{name}"), value).map_err(
                            |error| {
                                LoadError(format!(
                                    "{}: [security] {name}: {error}",
                                    s.path.display()
                                ))
                            },
                        )?;
                    }
                }
            }
            let m = map_project_config(t, &s.path.display().to_string())
                .map_err(|e| LoadError(e.message))?;
            (m.values, m.unmapped)
        }
        _ => (toml::Table::new(), vec![]),
    };
    let li = inputs.legacy.as_ref().map(|s| ozagia_config::SourceInput {
        path: s.path.clone(),
        values: legacy_values,
        unmapped: legacy_unmapped,
    });
    let ri = inputs
        .registry
        .as_ref()
        .map(|s| ozagia_config::SourceInput {
            path: s.path.clone(),
            values: registry_values,
            unmapped: registry_unmapped,
        });
    let merged = validate_then_merge(
        &inputs.root,
        li,
        ri,
        |path, kind, table, env_names, relay_names| {
            let label = path.display().to_string();
            let value = toml::Value::Table(table.clone());
            let order = inputs.order.get(path).cloned().unwrap_or_default();
            if kind == SourceKind::Legacy || kind == SourceKind::Registry {
                parse_legacy_flat(&value, inputs.root_facts.has_src, &label)
                    .map_err(|e| LoadError(e.message))?;
            }
            parse_legacy_models_slice(&value, &label, env_names, &order.models)
                .map_err(|e| LoadError(e.message))?;
            if value.get("relays").is_some() {
                parse_relays(&value, &label, &order.relays)
                    .map_err(|e| LoadError(e.to_string()))?;
            }
            parse_runtime(
                &value,
                relay_names,
                Some(&order.runtime_services),
                Some(&order.runtime_tunnels),
            )
            .map_err(|e| LoadError(e.to_string()))?;
            parse_legacy_migration(&value, &inputs.migration_facts, &label, true)
                .map_err(|e| LoadError(e.to_string()))?;
            if kind == SourceKind::Registry {
                if let Some(security) = registry_value
                    .as_ref()
                    .and_then(|document| document.get("security"))
                    .and_then(toml::Value::as_table)
                {
                    for (name, value) in security {
                        if [
                            "enabled",
                            "tools",
                            "allow_network",
                            "fail_on",
                            "exclude",
                            "max_findings",
                            "block_secrets",
                            "secret_allowlist",
                            "finding_allowlist",
                        ]
                        .contains(&name.as_str())
                            && !value.is_table()
                        {
                            validate_registry_value_at(&format!("security.{name}"), value, &label)
                                .map_err(|error| LoadError(error.to_string()))?;
                        }
                    }
                }
                for (section, value) in table {
                    if matches!(
                        section.as_str(),
                        "runtime" | "environments" | "services" | "relays"
                    ) {
                        continue;
                    }
                    if let Some(fields) = value.as_table() {
                        for (name, v) in fields {
                            let dotted = format!("{section}.{name}");
                            if dotted == "reads.repeat_by_harness" {
                                if let Some(h) = v.as_table() {
                                    for (key, value) in h {
                                        validate_registry_value_at(
                                            &format!("reads.repeat_by_harness.{key}"),
                                            value,
                                            &label,
                                        )
                                        .map_err(|e| LoadError(e.to_string()))?;
                                    }
                                }
                            } else {
                                validate_registry_value_at(&dotted, v, &label)
                                    .map_err(|e| LoadError(e.to_string()))?;
                            }
                        }
                    }
                }
            }
            Ok(())
        },
    )?;
    let policy = resolve_policy(
        inputs
            .legacy
            .as_ref()
            .zip(legacy_value.as_ref())
            .map(|(s, v)| (s.path.as_path(), v)),
        inputs
            .registry
            .as_ref()
            .zip(registry_value.as_ref())
            .map(|(s, v)| (s.path.as_path(), v)),
        &inputs.security_environment,
    );
    let merged_value = toml::Value::Table(merged.values.clone());
    let mut order = SourceOrder::default();
    for source in [inputs.legacy.as_ref(), inputs.registry.as_ref()]
        .into_iter()
        .flatten()
    {
        if let Some(o) = inputs.order.get(&source.path) {
            for (k, vs) in &o.models {
                let dst = order.models.entry(k.clone()).or_default();
                for v in vs {
                    if !dst.contains(v) {
                        dst.push(v.clone())
                    }
                }
            }
            for (dst, src) in [
                (&mut order.relays, &o.relays),
                (&mut order.runtime_services, &o.runtime_services),
                (&mut order.runtime_tunnels, &o.runtime_tunnels),
            ] {
                for v in src {
                    if !dst.contains(v) {
                        dst.push(v.clone())
                    }
                }
            }
        }
    }
    let flat = parse_legacy_flat(&merged_value, inputs.root_facts.has_src, "<merged>")
        .map_err(|e| LoadError(e.message))?;
    let models = parse_legacy_models_slice(
        &merged_value,
        "<merged>",
        &merged.cross_environment_names,
        &order.models,
    )
    .map_err(|e| LoadError(e.message))?;
    let relays = if merged_value.get("relays").is_some() {
        parse_relays(&merged_value, "<merged>", &order.relays)
            .map_err(|e| LoadError(e.to_string()))?
    } else {
        Vec::new()
    };
    let runtime = parse_runtime(
        &merged_value,
        &merged.cross_relay_names,
        Some(&order.runtime_services),
        Some(&order.runtime_tunnels),
    )
    .map_err(|e| LoadError(e.to_string()))?;
    let migration =
        parse_legacy_migration(&merged_value, &inputs.migration_facts, "<merged>", false)
            .map_err(|e| LoadError(e.to_string()))?;
    let mut source_values = BTreeMap::new();
    if let Some(v) = legacy_value {
        source_values.insert("legacy", v);
    }
    if let Some(v) = registry_value {
        source_values.insert("registry", v);
    }
    Ok(LoadedConfig {
        merged,
        legacy_flat: Some(flat),
        models,
        relays,
        runtime,
        migration,
        security: policy,
        signatures: (legacy_sig, registry_sig),
        cache_key: key,
        source_values,
    })
}

/// Cache-aware composition. Source paths, metadata and bytes are supplied by
/// the caller; a hit is returned before parsing any bytes. This crate does not
/// select files or perform bounded/no-follow reads itself.
pub fn load_cached(
    inputs: &LoaderInputs,
    cache: &mut ConfigCache<LoadedConfig>,
) -> Result<std::sync::Arc<LoadedConfig>, LoadError> {
    // Python's project-config signature deliberately excludes the security
    // environment snapshot. Avoid reusing policy whenever that snapshot is
    // present instead of changing the shared Python-compatible key contract.
    if !inputs.security_environment.is_empty()
        || inputs.root_facts != RootFacts::default()
        || inputs.migration_facts != MigrationFsFacts::default()
        || !inputs.order.is_empty()
    {
        return load(inputs).map(std::sync::Arc::new);
    }
    let key = cache_key(inputs)?;
    if let Some(hit) = cache.get(&key) {
        return Ok(hit);
    }
    let value = load(inputs)?;
    Ok(cache.insert(key, value))
}

/// Compute cache identity from explicit source paths, mtimes, and raw bytes.
pub fn cache_key(inputs: &LoaderInputs) -> Result<ConfigCacheKey, LoadError> {
    validate_source_sizes(inputs)?;
    let signature = |source: Option<&SourceBytes>| match source {
        Some(s) => source_signature(
            Some(s.path.clone()),
            Some(s.mtime_ns),
            s.readable.then_some(s.bytes.as_slice()),
        ),
        None => source_signature(None, None, None),
    };
    Ok(ConfigCacheKey::new(
        inputs.root.clone(),
        signature(inputs.legacy.as_ref()),
        signature(inputs.registry.as_ref()),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn source_order_matches_python_and_survives_loading() {
        let fixtures = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../fixtures/config-source-order/cases.json"
        );
        let cases: Vec<serde_json::Value> =
            serde_json::from_str(&std::fs::read_to_string(fixtures).unwrap()).unwrap();
        assert!(!cases.is_empty());
        for case in cases {
            let source = SourceBytes {
                path: "/repo/.ozagia.toml".into(),
                bytes: case["toml"].as_str().unwrap().as_bytes().to_vec(),
                mtime_ns: 1,
                readable: true,
            };
            let order = SourceOrder::from_source(&source).unwrap();
            let captured = serde_json::json!({
                "environments": order.models.get("environments").cloned().unwrap_or_default(),
                "services": order.models.get("services").cloned().unwrap_or_default(),
                "relays": &order.relays,
                "runtime_services": &order.runtime_services,
                "runtime_tunnels": &order.runtime_tunnels,
            });
            assert_eq!(captured, case["expected"], "{}", case["id"]);
            let loaded = load(&LoaderInputs {
                root: "/repo".into(),
                order: BTreeMap::from([(source.path.clone(), order)]),
                legacy: Some(source),
                ..Default::default()
            })
            .unwrap();
            let actual = serde_json::json!({
                "environments": loaded.models.environments.iter().map(|x| &x.name).collect::<Vec<_>>(),
                "services": loaded.models.services.iter().map(|x| &x.name).collect::<Vec<_>>(),
                "relays": loaded.relays.iter().map(|x| &x.name).collect::<Vec<_>>(),
                "runtime_services": loaded.runtime.services.iter().map(|x| &x.name).collect::<Vec<_>>(),
                "runtime_tunnels": loaded.runtime.tunnels.iter().map(|x| &x.name).collect::<Vec<_>>(),
            });
            assert_eq!(actual, case["expected"], "{}", case["id"]);
        }
    }

    #[test]
    fn source_order_checks_input_before_parsing() {
        let mut source = SourceBytes {
            path: "fixture.toml".into(),
            bytes: Vec::new(),
            mtime_ns: 1,
            readable: false,
        };
        assert!(SourceOrder::from_source(&source)
            .unwrap_err()
            .0
            .contains("unreadable"));
        source.readable = true;
        assert_eq!(
            SourceOrder::from_source(&source).unwrap(),
            SourceOrder::default()
        );
        for (bytes, message) in [
            (
                vec![0xff; MAX_CONFIG_BYTES + 1],
                "configuration exceeds the 2 MiB limit",
            ),
            (vec![0xff], "invalid UTF-8"),
            (b"[broken".to_vec(), "invalid TOML"),
        ] {
            source.bytes = bytes;
            assert_eq!(
                SourceOrder::from_source(&source).unwrap_err().0,
                format!("fixture.toml: {message}")
            );
        }
    }

    #[test]
    fn explicit_fixture_loads_merges_validates_and_preserves_paths() {
        let fixtures = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../fixtures/config-legacy-loader/"
        );
        let cases: serde_json::Value = serde_json::from_str(
            &std::fs::read_to_string(format!("{fixtures}cases.json")).unwrap(),
        )
        .unwrap();
        for c in cases.as_array().unwrap() {
            let legacy_bytes = c["legacy"]
                .as_str()
                .map(|s| s.as_bytes().to_vec())
                .or_else(|| {
                    c["legacy_bytes"].as_array().map(|bytes| {
                        bytes
                            .iter()
                            .map(|byte| byte.as_u64().unwrap() as u8)
                            .collect()
                    })
                });
            let legacy = legacy_bytes.map(|bytes| SourceBytes {
                path: "/repo/.ozagia.toml".into(),
                bytes,
                mtime_ns: 10,
                readable: true,
            });
            let registry = c["registry"].as_str().map(|s| SourceBytes {
                path: "/repo/ozagia/config.toml".into(),
                bytes: s.as_bytes().to_vec(),
                mtime_ns: 20,
                readable: true,
            });
            let result = load(&LoaderInputs {
                root: "/repo".into(),
                legacy,
                registry,
                root_facts: RootFacts { has_src: true },
                ..Default::default()
            });
            if let Some(expected_error) = c["expected_error"].as_str() {
                let error = result.unwrap_err().0;
                let rust_error = c["rust_error"].as_str().unwrap_or(expected_error);
                assert!(
                    error.contains(rust_error),
                    "{}",
                    format!("{}: expected {rust_error:?}, got {error:?}", c["id"])
                );
                continue;
            }
            if let Some(kind) = c["expected_error_kind"].as_str() {
                let error = result.unwrap_err().0;
                assert!(error.contains(".ozagia.toml"), "{}: {error}", c["id"]);
                match kind {
                    "toml" => assert!(error.contains("invalid TOML"), "{}: {error}", c["id"]),
                    "utf8" => assert!(error.contains("invalid UTF-8"), "{}: {error}", c["id"]),
                    _ => panic!("unknown expected error kind {kind}"),
                }
                continue;
            }
            let got = result.unwrap();
            let active = if c["expected"]["active_kind"] == "legacy" {
                Some(Path::new("/repo/.ozagia.toml"))
            } else {
                Some(Path::new("/repo/ozagia/config.toml"))
            };
            assert_eq!(got.merged.active_path.as_deref(), active, "{}", c["id"]);
            assert_eq!(
                got.security.security["enabled"].as_bool(),
                c["expected"]["security_enabled"].as_bool(),
                "{}",
                c["id"]
            );
            assert_eq!(
                got.security.origins["security.enabled"],
                c["expected"]["security_origin"].as_str().unwrap(),
                "{}",
                c["id"]
            );
            assert_eq!(
                got.security.security["max_findings"].as_integer(),
                c["expected"]["max_findings"].as_i64(),
                "{}",
                c["id"]
            );
            assert_eq!(
                got.security.origins["security.max_findings"],
                c["expected"]["max_findings_origin"].as_str().unwrap(),
                "{}",
                c["id"]
            );
            assert_eq!(
                got.security.origins["secrets.providers"],
                c["expected"]["secret_providers_origin"].as_str().unwrap(),
                "{}",
                c["id"]
            );
            let providers: Vec<_> = got.security.secrets["providers"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap())
                .collect();
            let expected_providers: Vec<_> = c["expected"]["secret_providers"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap())
                .collect();
            assert_eq!(providers, expected_providers, "{}", c["id"]);
            let expected_unmapped: Vec<(String, String)> = c["expected"]["unmapped"]
                .as_array()
                .unwrap()
                .iter()
                .map(|pair| {
                    (
                        pair[0].as_str().unwrap().to_owned(),
                        pair[1].as_str().unwrap().to_owned(),
                    )
                })
                .collect();
            assert_eq!(got.merged.unmapped, expected_unmapped, "{}", c["id"]);
            assert_eq!(
                got.merged.values["index"]["source_dirs"]
                    .as_array()
                    .unwrap()[0]
                    .as_str(),
                Some("src"),
                "{}",
                c["id"]
            );
            let dirs: Vec<_> = got
                .legacy_flat
                .as_ref()
                .unwrap()
                .source_dirs
                .iter()
                .map(String::as_str)
                .collect();
            let expected: Vec<_> = c["expected"]["source_dirs"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap())
                .collect();
            assert_eq!(dirs, expected, "{}", c["id"]);
            assert_eq!(
                got.legacy_flat.as_ref().unwrap().tests_select,
                c["expected"]["tests_select"].as_str().unwrap(),
                "{}",
                c["id"]
            );
            assert_eq!(
                got.signatures.0.sha256.is_some(),
                c["legacy"].as_str().is_some(),
                "{}",
                c["id"]
            );
        }
    }

    #[test]
    fn cache_hit_precedes_parsing_and_returns_shared_allocation() {
        let bytes = "[index]\nsource_dirs=['src']\n";
        let inputs = LoaderInputs {
            root: "/repo".into(),
            registry: Some(SourceBytes {
                path: "/repo/ozagia/config.toml".into(),
                bytes: bytes.as_bytes().to_vec(),
                mtime_ns: 9,
                readable: true,
            }),
            root_facts: RootFacts::default(),
            ..Default::default()
        };
        let mut cache = ConfigCache::default();
        let first = load_cached(&inputs, &mut cache).unwrap();
        let hit = load_cached(&inputs, &mut cache).unwrap();
        assert!(std::sync::Arc::ptr_eq(&first, &hit));
        let mut with_env = inputs.clone();
        with_env
            .security_environment
            .insert("OZAGIA_SECRET_PROVIDERS".into(), "file".into());
        let env_result = load_cached(&with_env, &mut cache).unwrap();
        assert!(!std::sync::Arc::ptr_eq(&first, &env_result));
        assert_eq!(
            env_result.security.secrets["providers"].as_array().unwrap()[0].as_str(),
            Some("file")
        );
        let mut invalid = inputs.clone();
        invalid.registry.as_mut().unwrap().readable = false;
        assert!(load_cached(&invalid, &mut cache).is_err());
    }

    #[test]
    fn source_byte_limit_accepts_exact_boundary_and_rejects_plus_one() {
        let source = SourceBytes {
            path: "/repo/.ozagia.toml".into(),
            bytes: vec![b' '; MAX_CONFIG_BYTES],
            mtime_ns: 0,
            readable: true,
        };
        assert!(parse_source(&source).is_ok());
        let mut oversized = source;
        oversized.bytes.push(b' ');
        assert!(parse_source(&oversized)
            .unwrap_err()
            .0
            .contains("2 MiB limit"));
    }

    #[test]
    fn every_loader_entry_checks_size_before_signature_or_cache_lookup() {
        let inputs = LoaderInputs {
            root: "/repo".into(),
            registry: Some(SourceBytes {
                path: "/repo/ozagia/config.toml".into(),
                bytes: vec![b' '; MAX_CONFIG_BYTES + 1],
                mtime_ns: 0,
                readable: true,
            }),
            ..Default::default()
        };
        for result in [
            load(&inputs).map(|_| ()),
            cache_key(&inputs).map(|_| ()),
            load_cached(&inputs, &mut ConfigCache::default()).map(|_| ()),
        ] {
            assert!(result.unwrap_err().0.contains("2 MiB limit"));
        }
    }

    #[test]
    fn selected_source_reader_uses_bounded_scoped_boundary() {
        let root = std::env::temp_dir().join(format!("ozagia-loader-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        let legacy_path = root.join(".ozagia.toml");
        std::fs::write(&legacy_path, "[index]\nsource_dirs=['src']\n").unwrap();
        let sources = ConfigSources {
            root: root.clone(),
            legacy: Some(legacy_path.clone()),
            legacy_kind: Some("root"),
            repo_config: root.join("ozagia/config.toml"),
            repo_exists: false,
            active: Some(legacy_path.clone()),
            precedence: vec!["legacy"],
            paths: vec![legacy_path],
        };
        let mut cache = ConfigCache::default();
        let loaded =
            load_cached_scoped_sources(&sources, LoaderFacts::default(), &mut cache).unwrap();
        let cached =
            load_cached_scoped_sources(&sources, LoaderFacts::default(), &mut cache).unwrap();
        assert!(std::sync::Arc::ptr_eq(&loaded, &cached));
        let safe_snapshot = read_scoped_config_sources_with_metadata(&sources).unwrap();
        assert_eq!(loaded.signatures.0.mtime_ns, safe_snapshot[0].2);
        assert_eq!(
            loaded.legacy_flat.as_ref().unwrap().source_dirs,
            vec!["src"]
        );
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn explicit_selection_inputs_reach_bounded_loader() {
        let root = std::env::temp_dir().join(format!("ozagia-select-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        std::fs::write(root.join(".ozagia.toml"), "[index]\nsource_dirs=['src']\n").unwrap();
        let loaded = select_and_load_scoped(
            &root,
            None,
            None,
            &root,
            &root,
            &HashMap::new(),
            LoaderFacts::default(),
        )
        .unwrap();
        assert_eq!(loaded.merged.active_path, Some(root.join(".ozagia.toml")));
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn injected_root_facts_and_order_bypass_source_only_cache() {
        let bytes = "[runtime.services.alpha]\ncommand=['run','alpha']\n[runtime.services.beta]\ncommand=['run','beta']\n";
        let inputs = LoaderInputs {
            root: "/repo".into(),
            registry: Some(SourceBytes {
                path: "/repo/ozagia/config.toml".into(),
                bytes: bytes.as_bytes().to_vec(),
                mtime_ns: 9,
                readable: true,
            }),
            ..Default::default()
        };
        let mut cache = ConfigCache::default();
        let base = load_cached(&inputs, &mut cache).unwrap();
        let mut with_root_fact = inputs.clone();
        with_root_fact.root_facts.has_src = true;
        let changed = load_cached(&with_root_fact, &mut cache).unwrap();
        assert!(!std::sync::Arc::ptr_eq(&base, &changed));
        assert_ne!(
            base.legacy_flat.as_ref().unwrap().import_roots,
            changed.legacy_flat.as_ref().unwrap().import_roots
        );

        let mut with_order = inputs.clone();
        with_order.order.insert(
            PathBuf::from("/repo/ozagia/config.toml"),
            SourceOrder {
                runtime_services: vec!["beta".into(), "alpha".into()],
                ..Default::default()
            },
        );
        let ordered = load_cached(&with_order, &mut cache).unwrap();
        assert!(!std::sync::Arc::ptr_eq(&base, &ordered));
        assert_eq!(ordered.runtime.services[0].name, "beta");

        let mut with_migration_fact = inputs.clone();
        with_migration_fact
            .migration_facts
            .directories
            .insert("py".into());
        let changed_facts = load_cached(&with_migration_fact, &mut cache).unwrap();
        assert!(!std::sync::Arc::ptr_eq(&base, &changed_facts));
    }
}
