//! Opt-in path value helpers corresponding to Python `ozagia.config`.
//! No environment reads or filesystem writes are performed.
use std::path::{Component, Path, PathBuf};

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
}
