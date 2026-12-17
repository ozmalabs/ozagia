//! Opt-in path value helpers corresponding to Python `ozagia.config`.
//! No environment reads or filesystem writes are performed.
use std::path::{Component, Path, PathBuf};

mod section;
pub use section::{parse_config_section, ConfigSection, SectionError, SectionErrorKind};
mod project_mapping;
pub use project_mapping::{
    map_project_config, ProjectMapError, ProjectMapErrorKind, ProjectMapping,
};
mod legacy_flat;
pub use legacy_flat::{parse_legacy_flat, LegacyFlatConfig, LegacyFlatError};
mod legacy_models;
pub use legacy_models::{
    parse_legacy_models_slice, Environment, LegacyModelsSlice, ModelError, RemoteState, Service,
};
mod legacy_relays;
pub use legacy_relays::{parse_relays, Relay, RelayError, RelaySpec, Scalar};
mod legacy_runtime;
pub use legacy_runtime::{
    parse_runtime, RuntimeConfig, RuntimeError, RuntimeService, RuntimeTunnel,
};
mod legacy_migration;
pub use legacy_migration::{
    parse_legacy_migration, LegacyMigration, MigrationError, MigrationFsFacts, MigrationPair,
};
mod legacy_merge;
pub use legacy_merge::{
    merge_validated_sources, validate_then_merge, MergeResult, SourceInput, SourceKind,
    ValidatedSource,
};
mod legacy_cache;
pub use legacy_cache::{source_signature, ConfigCache, ConfigCacheKey, SourceSignature};
mod registry_validation;
pub use registry_validation::{validate_registry_value, validate_registry_value_at, RegistryError};

/// Select sources using the scoped-read path contract. All process inputs are
/// explicit and paths remain lexical, matching `Path.absolute()`.
pub fn scoped_config_sources(
    root: &Path,
    env_config: Option<&str>,
    env_state_dir: Option<&str>,
    cwd: &Path,
    home: &Path,
) -> Result<ConfigSources, ConfigError> {
    scoped_config_sources_with_users(
        root,
        env_config,
        env_state_dir,
        cwd,
        home,
        &std::collections::HashMap::new(),
    )
}

/// Variant that resolves `~user` using an explicit account-home snapshot.
/// Unmapped usernames fail closed instead of treating `~user` as a relative path.
pub fn scoped_config_sources_with_users(
    root: &Path,
    env_config: Option<&str>,
    env_state_dir: Option<&str>,
    cwd: &Path,
    home: &Path,
    user_homes: &std::collections::HashMap<String, PathBuf>,
) -> Result<ConfigSources, ConfigError> {
    let absolute = |path: &Path| {
        let joined = if path.is_absolute() {
            path.to_path_buf()
        } else {
            cwd.join(path)
        };
        lexical_absolute(&joined)
    };
    let root = absolute(root);
    let repo = root.join("ozagia/config.toml");
    let mut legacy = None;
    let mut kind = None;
    if let Some(value) = env_config.filter(|s| !s.is_empty()) {
        let expanded = if value == "~" {
            home.to_path_buf()
        } else if let Some(rest) = value.strip_prefix("~/") {
            home.join(rest)
        } else if let Some(rest) = value.strip_prefix('~') {
            let (user, suffix) = rest.split_once('/').unwrap_or((rest, ""));
            let user_home = user_homes
                .get(user)
                .ok_or_else(|| ConfigError(format!("no injected home for ~{user}")))?;
            user_home.join(suffix)
        } else {
            PathBuf::from(value)
        };
        let candidate = absolute(&expanded);
        if !candidate
            .components()
            .any(|part| part == std::path::Component::ParentDir)
            && candidate.starts_with(&root)
        {
            legacy = Some(candidate);
            kind = Some("env");
        }
    }
    if legacy.is_none() {
        let root_config = root.join(".ozagia.toml");
        if root_config.is_file() {
            legacy = Some(root_config);
            kind = Some("root");
        } else {
            let state = match env_state_dir.filter(|s| !s.is_empty()) {
                Some(s) => absolute(&root.join(s)),
                None => root.join(".ozagia"),
            };
            let state_config = state.join("config.toml");
            if state_config.is_file() {
                legacy = Some(state_config);
                kind = Some("state");
            }
        }
    }
    if legacy.as_ref() == Some(&repo) {
        legacy = None;
        kind = None;
    }
    let repo_exists = repo.is_file();
    let active = legacy.clone().or_else(|| repo_exists.then(|| repo.clone()));
    let precedence = [("legacy", legacy.is_some()), ("repo", repo_exists)]
        .into_iter()
        .filter_map(|(name, exists)| exists.then_some(name))
        .collect();
    let mut paths = Vec::new();
    if let Some(path) = &legacy {
        paths.push(path.clone());
    }
    if repo_exists {
        paths.push(repo.clone());
    }
    Ok(ConfigSources {
        root,
        legacy,
        legacy_kind: kind,
        repo_config: repo,
        repo_exists,
        active,
        precedence,
        paths,
    })
}

fn lexical_absolute(path: &Path) -> PathBuf {
    let mut result = PathBuf::new();
    for component in path.components() {
        match component {
            Component::Prefix(prefix) => result.push(prefix.as_os_str()),
            Component::RootDir => result.push(component.as_os_str()),
            Component::CurDir => {}
            Component::ParentDir => result.push(".."),
            Component::Normal(part) => result.push(part),
        }
    }
    result
}

/// Read each selected source via the bounded, no-follow filesystem boundary.
/// Any read error fails the operation without exposing a partial source set.
pub fn read_scoped_config_sources(
    sources: &ConfigSources,
) -> Result<Vec<(PathBuf, Vec<u8>)>, ozagia_fs::ReadError> {
    let mut result = Vec::new();
    for path in &sources.paths {
        result.push((
            path.clone(),
            ozagia_fs::read_bytes(&sources.root, path, 2 * 1024 * 1024)?,
        ));
    }
    Ok(result)
}

/// Read selected sources and retain the modification time obtained from the
/// same no-follow file handle as each byte snapshot.
pub fn read_scoped_config_sources_with_metadata(
    sources: &ConfigSources,
) -> Result<Vec<(PathBuf, Vec<u8>, i128)>, ozagia_fs::ReadError> {
    let mut result = Vec::new();
    for path in &sources.paths {
        let (bytes, mtime_ns) =
            ozagia_fs::read_bytes_with_metadata(&sources.root, path, 2 * 1024 * 1024)?;
        result.push((path.clone(), bytes, mtime_ns));
    }
    Ok(result)
}

/// Ordinary configuration source selection. Files are only probed; contents
/// are never opened or parsed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ConfigSources {
    pub root: PathBuf,
    pub legacy: Option<PathBuf>,
    pub legacy_kind: Option<&'static str>,
    pub repo_config: PathBuf,
    pub repo_exists: bool,
    pub active: Option<PathBuf>,
    pub precedence: Vec<&'static str>,
    pub paths: Vec<PathBuf>,
}

impl ConfigSources {
    pub fn active_kind(&self) -> Option<&'static str> {
        if self.legacy.is_some() {
            Some("legacy")
        } else if self.repo_exists {
            Some("repo")
        } else {
            None
        }
    }

    pub fn paths(&self) -> &[PathBuf] {
        &self.paths
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ConfigError(pub String);

impl std::fmt::Display for ConfigError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

/// Select ordinary (non-scoped) config sources from explicit process inputs.
/// `cwd` and `home` are injected; no ambient environment or Git is consulted.
pub fn config_sources(
    root: &Path,
    env_config: Option<&str>,
    env_state_dir: Option<&str>,
    cwd: &Path,
    home: &Path,
) -> Result<ConfigSources, ConfigError> {
    let absolute_root = if root.is_absolute() {
        root.to_path_buf()
    } else {
        cwd.join(root)
    };
    let root = resolve(&absolute_root);
    let repo = root.join("ozagia/config.toml");
    let expand = |value: &str| -> PathBuf {
        let expanded = if value == "~" {
            home.to_path_buf()
        } else if let Some(rest) = value.strip_prefix("~/") {
            home.join(rest)
        } else {
            PathBuf::from(value)
        };
        resolve(&if expanded.is_absolute() {
            expanded
        } else {
            cwd.join(expanded)
        })
    };
    let mut legacy = None;
    let mut kind = None;
    let mut env_named_repo = false;
    if let Some(value) = env_config.filter(|s| !s.is_empty()) {
        let candidate = expand(value);
        if !candidate.is_file() {
            return Err(ConfigError(format!(
                "$OZAGIA_CONFIG names {}, which is not a file",
                candidate.display()
            )));
        } else if candidate == repo {
            // The versioned file keeps the repository schema.
            env_named_repo = true;
        } else {
            legacy = Some(candidate);
            kind = Some("env");
        }
    }
    if legacy.is_none() && !env_named_repo {
        let root_legacy = root.join(".ozagia.toml");
        if root_legacy.is_file() {
            legacy = Some(root_legacy);
            kind = Some("root");
        } else {
            let state = match env_state_dir.filter(|s| !s.is_empty()) {
                Some(s) => {
                    let p = PathBuf::from(s);
                    resolve(&if p.is_absolute() { p } else { root.join(p) })
                }
                None => root.join(".ozagia"),
            };
            let state_legacy = state.join("config.toml");
            if state_legacy.is_file() {
                legacy = Some(state_legacy);
                kind = Some("state");
            }
        }
    }
    let repo_exists = repo.is_file();
    let active = legacy.clone().or_else(|| repo_exists.then(|| repo.clone()));
    let precedence = [("legacy", legacy.is_some()), ("repo", repo_exists)]
        .into_iter()
        .filter_map(|(name, yes)| yes.then_some(name))
        .collect();
    let mut paths = Vec::new();
    if let Some(path) = &legacy {
        paths.push(path.clone());
    }
    if repo_exists {
        paths.push(repo.clone());
    }
    Ok(ConfigSources {
        root,
        legacy,
        legacy_kind: kind,
        repo_config: repo,
        repo_exists,
        active,
        precedence,
        paths,
    })
}

/// Resolve like `Path.resolve(strict=False)` by canonicalizing the longest
/// existing prefix and lexically applying the remaining components.
///
/// This uses the host filesystem's canonicalization and therefore follows
/// existing symlinks. If a path contains a dangling symlink or an inaccessible
/// component, behavior can differ from Python's platform-specific resolver.
pub fn resolve(path: &Path) -> PathBuf {
    let absolute = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()
            .unwrap_or_else(|_| PathBuf::from("."))
            .join(path)
    };
    let mut walked = PathBuf::new();
    for component in absolute.components() {
        match component {
            Component::Prefix(_) | Component::RootDir => walked.push(component.as_os_str()),
            Component::CurDir => {}
            Component::ParentDir => {
                if walked.exists() {
                    walked = walked.canonicalize().unwrap_or(walked);
                }
                walked.pop();
            }
            Component::Normal(part) => walked.push(part),
        }
    }
    let mut prefix = walked;
    let mut suffix = Vec::new();
    while !prefix.exists() {
        if let Some(name) = prefix.file_name() {
            suffix.push(name.to_os_string());
        }
        if !prefix.pop() {
            break;
        }
    }
    let mut result = prefix.canonicalize().unwrap_or(prefix);
    for component in suffix.iter().rev() {
        result.push(component);
    }
    result
}

/// State directory, using an explicitly supplied environment snapshot value.
pub fn state_dir(root: &Path, state_dir_override: Option<&Path>) -> PathBuf {
    match state_dir_override {
        Some(p) if p.as_os_str().is_empty() => resolve(root).join(".ozagia"),
        Some(p) if p.is_absolute() => resolve(p),
        Some(p) => resolve(&root.join(p)),
        None => resolve(root).join(".ozagia"),
    }
}

/// Join caller supplied components to the state directory. This is not a
/// confinement boundary: `..` components and symlinks may escape the directory.
pub fn state_path(root: &Path, state_dir_override: Option<&Path>, parts: &[&Path]) -> PathBuf {
    let mut result = state_dir(root, state_dir_override);
    for part in parts {
        result.push(part);
    }
    result
}

/// Return state directory relative to resolved root, or `None` when external.
pub fn state_rel(root: &Path, state_dir_override: Option<&Path>) -> Option<String> {
    let root = resolve(root);
    let state = state_dir(&root, state_dir_override);
    let rel = state.strip_prefix(&root).ok()?;
    if rel.as_os_str().is_empty() || rel == Path::new(".") {
        None
    } else {
        Some(rel.to_string_lossy().replace('\\', "/"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_scoped_source_fixtures() {
        let base =
            std::env::temp_dir().join(format!("ozagia-scoped-fixtures-{}", std::process::id()));
        let root = base.join("project");
        let cwd = root.join("work");
        let home = base.join("home");
        std::fs::create_dir_all(&cwd).unwrap();
        std::fs::create_dir_all(&home).unwrap();
        let mut count = 0;
        for line in include_str!("../../../fixtures/config-scoped.tsv")
            .lines()
            .filter(|l| !l.is_empty() && !l.starts_with('#'))
        {
            for path in [
                root.join(".ozagia.toml"),
                root.join("ozagia/config.toml"),
                root.join("custom-state/config.toml"),
                cwd.join("legacy.toml"),
                cwd.join("nested/legacy.toml"),
            ] {
                let _ = std::fs::remove_file(path);
            }
            for dir in [
                root.join("ozagia"),
                root.join("custom-state"),
                cwd.join("nested"),
            ] {
                std::fs::create_dir_all(dir).unwrap();
            }
            let fields: Vec<_> = line.split('|').collect();
            assert_eq!(fields.len(), 10, "{line}");
            match fields[1] {
                "repo" | "root_and_state" | "absolute_state" => {
                    std::fs::write(root.join("ozagia/config.toml"), b"").unwrap();
                }
                "state" => {
                    std::fs::write(root.join("custom-state/config.toml"), b"").unwrap();
                }
                _ => {}
            }
            if fields[1] == "root_and_state" {
                std::fs::write(root.join(".ozagia.toml"), b"").unwrap();
            }
            if fields[1] == "env" {
                std::fs::write(cwd.join("legacy.toml"), b"").unwrap();
            }
            if fields[1] == "absolute_state" {
                std::fs::write(root.join("custom-state/config.toml"), b"").unwrap();
            }
            let env = match fields[2] {
                "external" => Some(base.join("external.toml").to_string_lossy().into_owned()),
                "repo" => Some(
                    root.join("ozagia/config.toml")
                        .to_string_lossy()
                        .into_owned(),
                ),
                "relative" => Some("legacy.toml".to_owned()),
                "dot_relative" => Some("./legacy.toml".to_owned()),
                "parent" => Some(
                    root.join("../project/ozagia/config.toml")
                        .to_string_lossy()
                        .into_owned(),
                ),
                "inside_parent" => Some(
                    cwd.join("nested/../legacy.toml")
                        .to_string_lossy()
                        .into_owned(),
                ),
                "outside_parent" => Some(
                    root.join("../../outside.toml")
                        .to_string_lossy()
                        .into_owned(),
                ),
                _ => None,
            };
            if fields[2] == "inside_parent" {
                std::fs::write(cwd.join("legacy.toml"), b"").unwrap();
            }
            let state_owned;
            let state = if fields[3] == "custom-state" {
                Some("custom-state")
            } else if fields[3] == "absolute" {
                state_owned = root.join("custom-state").to_string_lossy().into_owned();
                Some(state_owned.as_str())
            } else {
                None
            };
            let selected =
                scoped_config_sources(&root, env.as_deref(), state, &cwd, &home).unwrap();
            assert_eq!(selected.legacy_kind.unwrap_or("none"), fields[4], "{line}");
            let rel = |path: Option<&Path>| {
                path.map(|p| {
                    p.strip_prefix(&base)
                        .unwrap()
                        .to_string_lossy()
                        .replace('\\', "/")
                })
                .unwrap_or_else(|| "~".into())
            };
            assert_eq!(
                selected.root.strip_prefix(&base).unwrap().to_string_lossy(),
                fields[5],
                "{line}"
            );
            assert_eq!(rel(selected.legacy.as_deref()), fields[6], "{line}");
            assert_eq!(rel(Some(&selected.repo_config)), fields[7], "{line}");
            assert_eq!(rel(selected.active.as_deref()), fields[8], "{line}");
            assert_eq!(
                selected
                    .paths
                    .iter()
                    .map(|p| rel(Some(p)))
                    .collect::<Vec<_>>()
                    .join(","),
                fields[9],
                "{line}"
            );
            count += 1;
        }
        assert_eq!(count, 10);
        let _ = std::fs::remove_dir_all(base);
    }

    #[test]
    fn scoped_selection_ignores_external_env_and_reads_bounded_sources() {
        let base = std::env::temp_dir().join(format!("ozagia-scoped-{}", std::process::id()));
        let root = base.join("project");
        let cwd = base.join("work");
        let home = base.join("home");
        std::fs::create_dir_all(&root).unwrap();
        std::fs::create_dir_all(&cwd).unwrap();
        std::fs::create_dir_all(&home).unwrap();
        std::fs::create_dir_all(root.join("ozagia")).unwrap();
        std::fs::write(root.join("ozagia/config.toml"), b"[x]\na=1\n").unwrap();
        let external = base.join("outside.toml");
        std::fs::write(&external, b"outside").unwrap();
        let selected =
            scoped_config_sources(&root, Some(external.to_str().unwrap()), None, &cwd, &home)
                .unwrap();
        assert_eq!(selected.active_kind(), Some("repo"));
        assert_eq!(read_scoped_config_sources(&selected).unwrap().len(), 1);
        let with_metadata = read_scoped_config_sources_with_metadata(&selected).unwrap();
        assert_eq!(with_metadata.len(), 1);
        assert_eq!(with_metadata[0].0, selected.paths[0]);
        assert_eq!(with_metadata[0].1, b"[x]\na=1\n");

        std::fs::write(root.join(".ozagia.toml"), b"[legacy]\nvalue=2\n").unwrap();
        let selected =
            scoped_config_sources(&root, Some("~/missing.toml"), None, &cwd, &home).unwrap();
        assert_eq!(selected.legacy_kind, Some("root"));

        std::fs::remove_file(root.join(".ozagia.toml")).unwrap();
        std::fs::create_dir_all(root.join("custom-state")).unwrap();
        std::fs::write(root.join("custom-state/config.toml"), b"[state]\nvalue=3\n").unwrap();
        let selected =
            scoped_config_sources(&root, None, Some("custom-state"), &cwd, &home).unwrap();
        assert_eq!(selected.legacy_kind, Some("state"));
        assert_eq!(read_scoped_config_sources(&selected).unwrap().len(), 2);
        let _ = std::fs::remove_dir_all(base);
    }

    #[test]
    fn tilde_user_requires_explicit_home_mapping() {
        let base = std::env::temp_dir().join(format!("ozagia-tilde-user-{}", std::process::id()));
        let root = base.join("project");
        let cwd = root.join("work");
        let home = base.join("home");
        std::fs::create_dir_all(&cwd).unwrap();
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(cwd.join("legacy.toml"), b"").unwrap();
        let users = std::collections::HashMap::from([("fixture".to_owned(), cwd.clone())]);
        let selected = scoped_config_sources_with_users(
            &root,
            Some("~fixture/legacy.toml"),
            None,
            &cwd,
            &home,
            &users,
        )
        .unwrap();
        assert_eq!(selected.legacy_kind, Some("env"));
        assert!(
            scoped_config_sources(&root, Some("~unknown/legacy.toml"), None, &cwd, &home).is_err()
        );
        let _ = std::fs::remove_dir_all(base);
    }

    #[test]
    fn scoped_read_fails_closed_for_oversize_and_symlink_sources() {
        let base = std::env::temp_dir().join(format!("ozagia-scoped-read-{}", std::process::id()));
        let root = base.join("project");
        let cwd = base.join("work");
        std::fs::create_dir_all(root.join("ozagia")).unwrap();
        std::fs::create_dir_all(&cwd).unwrap();
        let config = root.join("ozagia/config.toml");
        std::fs::write(&config, vec![b'x'; 2 * 1024 * 1024]).unwrap();
        let sources = scoped_config_sources(&root, None, None, &cwd, &base).unwrap();
        assert_eq!(
            read_scoped_config_sources(&sources).unwrap()[0].1.len(),
            2 * 1024 * 1024
        );
        std::fs::write(&config, vec![b'x'; 2 * 1024 * 1024 + 1]).unwrap();
        let sources = scoped_config_sources(&root, None, None, &cwd, &base).unwrap();
        assert!(read_scoped_config_sources(&sources).is_err());
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            let outside = base.join("outside");
            std::fs::write(&outside, b"outside").unwrap();
            std::fs::remove_file(&config).unwrap();
            symlink(&outside, &config).unwrap();
            assert!(read_scoped_config_sources(&sources).is_err());
            assert!(read_scoped_config_sources_with_metadata(&sources).is_err());
        }
        let _ = std::fs::remove_dir_all(base);
    }
    #[test]
    fn shared_fixtures() {
        let base = std::env::temp_dir().join(format!("ozagia-config-{}", std::process::id()));
        let root = base.join("project");
        let external = base.join("external");
        std::fs::create_dir_all(&root).unwrap();
        std::fs::create_dir_all(&external).unwrap();
        std::fs::create_dir_all(external.join("nested")).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            symlink(external.join("nested"), root.join("link")).unwrap();
        }
        let data = include_str!("../../../fixtures/config-paths.tsv");
        let mut count = 0;
        for line in data
            .lines()
            .filter(|l| !l.is_empty() && !l.starts_with('#'))
        {
            let f: Vec<_> = line.split('|').collect();
            assert_eq!(f.len(), 5, "{line}");
            #[cfg(not(unix))]
            if f[1] == "symlink_parent" {
                continue;
            }
            let ov = match f[1] {
                "~" => None,
                "empty" => Some(PathBuf::new()),
                "relative" => Some(PathBuf::from("shared-state")),
                "absolute" => Some(external.clone()),
                "same_root" => Some(PathBuf::from(".")),
                "symlink_parent" => Some(PathBuf::from("link/../resolved-state")),
                _ => panic!("unknown override {}", f[1]),
            };
            let ov_ref = ov.as_deref();
            let rel = state_rel(&root, ov_ref).unwrap_or_else(|| "~".into());
            assert_eq!(rel, f[2], "{line}");
            let parts: Vec<PathBuf> = f[3]
                .split('/')
                .filter(|p| *p != ".")
                .map(PathBuf::from)
                .collect();
            let refs: Vec<_> = parts.iter().map(PathBuf::as_path).collect();
            let result = state_path(&root, ov_ref, &refs);
            let expected_base = match f[1] {
                "absolute" => external.clone(),
                "same_root" => root.clone(),
                "symlink_parent" => external.join("resolved-state"),
                "relative" => root.join("shared-state"),
                _ => root.join(".ozagia"),
            };
            let expected = expected_base.join(f[4]);
            assert_eq!(result, expected, "{line}");
            count += 1;
        }
        #[cfg(unix)]
        assert_eq!(count, 7);
        #[cfg(not(unix))]
        assert_eq!(count, 6);
        let link = base.join("linked-root");
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            let _ = std::fs::remove_file(&link);
            symlink(&root, &link).unwrap();
            assert_eq!(state_rel(&link, None).as_deref(), Some(".ozagia"));
            let missing = link.join("missing/../later");
            assert_eq!(resolve(&missing), root.join("later"));
            assert_eq!(
                resolve(&root.join("link/../resolved-state")),
                external.join("resolved-state")
            );
        }
        let _ = std::fs::remove_dir_all(base);
    }

    #[test]
    fn shared_source_fixtures() {
        let base = std::env::temp_dir().join(format!("ozagia-sources-{}", std::process::id()));
        let root = base.join("project");
        let home = base.join("home");
        let cwd = base.join("work");
        std::fs::create_dir_all(&root).unwrap();
        std::fs::create_dir_all(&home).unwrap();
        std::fs::create_dir_all(&cwd).unwrap();
        let data = include_str!("../../../fixtures/config-sources.tsv");
        let mut count = 0;
        for row in data
            .lines()
            .filter(|l| !l.is_empty() && !l.starts_with('#'))
        {
            let f: Vec<_> = row.split('|').collect();
            assert_eq!(f.len(), 9, "{row}");
            let _ = std::fs::remove_dir_all(root.join(".ozagia"));
            let _ = std::fs::remove_dir_all(root.join("ozagia"));
            let _ = std::fs::remove_file(root.join(".ozagia.toml"));
            let _ = std::fs::remove_file(cwd.join("legacy.toml"));
            match f[1] {
                "root" | "both" => {
                    std::fs::write(root.join(".ozagia.toml"), "").unwrap();
                }
                _ => {}
            }
            match f[1] {
                "state" | "both" | "relative_state" => {
                    std::fs::create_dir_all(root.join("custom-state")).unwrap();
                    std::fs::write(root.join("custom-state/config.toml"), "").unwrap();
                }
                _ => {}
            }
            if ["repo", "both", "env_repo"].contains(&f[1]) {
                std::fs::create_dir_all(root.join("ozagia")).unwrap();
                std::fs::write(root.join("ozagia/config.toml"), "").unwrap();
            }
            if f[1] == "env" || f[1] == "relative_env" {
                std::fs::write(cwd.join("legacy.toml"), "").unwrap();
            }
            if f[1] == "missing_env" { /* missing intentionally */ }
            let env = match f[1] {
                "env" => Some(root.join("custom-env.toml").to_string_lossy().into_owned()),
                "missing_env" => Some("missing.toml".to_owned()),
                "env_repo" => Some(
                    root.join("ozagia/config.toml")
                        .to_string_lossy()
                        .into_owned(),
                ),
                "relative_env" => Some("legacy.toml".to_owned()),
                _ => None,
            };
            if f[1] == "env" {
                std::fs::write(root.join("custom-env.toml"), "").unwrap();
            }
            let state = ["state", "both", "relative_state"]
                .contains(&f[1])
                .then_some("custom-state");
            let input_root = if f[1] == "relative_root" {
                Path::new("project")
            } else {
                &root
            };
            let got = config_sources(input_root, env.as_deref(), state, &cwd, &home);
            if f[2] == "error" {
                let err = got.unwrap_err();
                assert_eq!(
                    err.0,
                    format!(
                        "$OZAGIA_CONFIG names {}, which is not a file",
                        cwd.join("missing.toml").display()
                    ),
                    "{row}"
                );
            } else {
                let got = got.unwrap();
                assert_eq!(got.active_kind().unwrap_or("none"), f[2], "{row}");
                assert_eq!(got.legacy_kind.unwrap_or("none"), f[3], "{row}");
                assert_eq!(got.precedence.join(","), f[4], "{row}");
                let relative = |path: &Path| {
                    path.strip_prefix(&base)
                        .unwrap()
                        .to_string_lossy()
                        .replace('\\', "/")
                };
                assert_eq!(relative(&got.root), f[6], "{row}");
                assert_eq!(
                    got.active.as_deref().map(relative).unwrap_or_default(),
                    f[7],
                    "{row}"
                );
                let actual_paths: Vec<_> = got.paths.iter().map(|path| relative(path)).collect();
                assert_eq!(actual_paths.join(","), f[8], "{row}");
            }
            count += 1;
        }
        assert_eq!(count, 11);
        let _ = std::fs::remove_dir_all(base);
    }
}
