//! Explicit source signatures and cache identity for project configuration.
//! The caller supplies paths, stat metadata, and bytes; this module performs no I/O.
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::hash::Hash;
use std::path::PathBuf;
use std::sync::Arc;

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct SourceSignature {
    pub path: Option<PathBuf>,
    pub mtime_ns: i128,
    pub size: u64,
    pub sha256: Option<String>,
}

/// Mirrors Python `_source_signature(path, raw)` including absent/unreadable input.
pub fn source_signature(
    path: Option<PathBuf>,
    mtime_ns: Option<i128>,
    raw: Option<&[u8]>,
) -> SourceSignature {
    let Some(path) = path else {
        return SourceSignature {
            path: None,
            mtime_ns: 0,
            size: 0,
            sha256: None,
        };
    };
    let mtime_ns = mtime_ns.unwrap_or(0);
    match raw {
        None => SourceSignature {
            path: Some(path),
            mtime_ns,
            size: 0,
            sha256: None,
        },
        Some(bytes) => SourceSignature {
            path: Some(path),
            mtime_ns,
            size: bytes.len() as u64,
            sha256: Some(format!("{:x}", Sha256::digest(bytes))),
        },
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct ConfigCacheKey {
    pub root: PathBuf,
    pub legacy: SourceSignature,
    pub registry: SourceSignature,
}
impl ConfigCacheKey {
    pub fn new(root: PathBuf, legacy: SourceSignature, registry: SourceSignature) -> Self {
        Self {
            root,
            legacy,
            registry,
        }
    }
}

/// Small explicit cache abstraction. Equal keys return the original Arc allocation.
#[derive(Debug, Default)]
pub struct ConfigCache<T> {
    entries: HashMap<ConfigCacheKey, Arc<T>>,
}
impl<T> ConfigCache<T> {
    pub fn get(&self, key: &ConfigCacheKey) -> Option<Arc<T>> {
        self.entries.get(key).cloned()
    }
    pub fn insert(&mut self, key: ConfigCacheKey, value: T) -> Arc<T> {
        let value = Arc::new(value);
        self.entries.insert(key, Arc::clone(&value));
        value
    }
    pub fn get_or_insert_with(&mut self, key: ConfigCacheKey, build: impl FnOnce() -> T) -> Arc<T> {
        if let Some(value) = self.get(&key) {
            return value;
        }
        self.insert(key, build())
    }
    pub fn len(&self) -> usize {
        self.entries.len()
    }
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn explicit_signatures_cache_identity_and_invalidation() {
        let root = PathBuf::from("/repo");
        let absent = source_signature(None, None, None);
        let a = source_signature(Some("/repo/.ozagia.toml".into()), Some(7), Some(b"same"));
        let same = source_signature(Some("/repo/.ozagia.toml".into()), Some(7), Some(b"same"));
        let changed_bytes =
            source_signature(Some("/repo/.ozagia.toml".into()), Some(7), Some(b"diff"));
        let changed_time =
            source_signature(Some("/repo/.ozagia.toml".into()), Some(8), Some(b"same"));
        let switched = source_signature(Some("/else/config.toml".into()), Some(7), Some(b"same"));
        assert_eq!(a, same);
        assert_ne!(a, changed_bytes); // equal length and mtime, different digest
        assert_ne!(a, changed_time);
        assert_ne!(a, switched);
        let key = ConfigCacheKey::new(root.clone(), a, absent.clone());
        let mut cache = ConfigCache::default();
        let first = cache.get_or_insert_with(key.clone(), || 42);
        let hit = cache.get_or_insert_with(key, || 99);
        assert!(Arc::ptr_eq(&first, &hit));
        let invalidated = ConfigCacheKey::new(root.clone(), changed_bytes, absent.clone());
        let miss = cache.get_or_insert_with(invalidated, || 43);
        assert!(!Arc::ptr_eq(&first, &miss));
        let changed_path = ConfigCacheKey::new(root.clone(), switched, absent.clone());
        let path_miss = cache.get_or_insert_with(changed_path, || 44);
        assert!(!Arc::ptr_eq(&first, &path_miss));
        let absent_key = ConfigCacheKey::new(root.clone(), absent.clone(), absent.clone());
        let absent_value = cache.get_or_insert_with(absent_key, || 45);
        assert!(!Arc::ptr_eq(&first, &absent_value));
        let present_after_absent = ConfigCacheKey::new(
            root.clone(),
            source_signature(Some("/repo/.ozagia.toml".into()), Some(7), Some(b"same")),
            absent.clone(),
        );
        let created = cache.get_or_insert_with(present_after_absent, || 46);
        assert!(Arc::ptr_eq(&first, &created));
        assert!(!Arc::ptr_eq(&absent_value, &created));
        let changed_timestamp = ConfigCacheKey::new(root.clone(), changed_time, absent.clone());
        let timestamp_miss = cache.get_or_insert_with(changed_timestamp, || 47);
        assert!(!Arc::ptr_eq(&first, &timestamp_miss));
        let other_root = ConfigCacheKey::new(
            PathBuf::from("/other"),
            source_signature(Some("/repo/.ozagia.toml".into()), Some(7), Some(b"same")),
            absent,
        );
        let root_miss = cache.get_or_insert_with(other_root, || 48);
        assert!(!Arc::ptr_eq(&first, &root_miss));
        assert_eq!(cache.len(), 6);
    }

    #[test]
    fn shared_python_signature_fixtures() {
        let cases: Vec<serde_json::Value> = serde_json::from_str(include_str!(
            "../../../fixtures/config-legacy-cache/cases.json"
        ))
        .unwrap();
        for case in cases {
            let path = case["path"].as_str().map(PathBuf::from);
            let mtime = case["mtime_ns"].as_i64().map(i128::from);
            let raw = case["bytes"].as_str().map(str::as_bytes);
            let got = source_signature(path.clone(), mtime, raw);
            assert_eq!(got.path, path, "{}", case["name"]);
            assert_eq!(got.mtime_ns, mtime.unwrap_or(0), "{}", case["name"]);
            assert_eq!(
                got.size,
                raw.map_or(0, |b| b.len() as u64),
                "{}",
                case["name"]
            );
            let expected = raw.map(|bytes| format!("{:x}", Sha256::digest(bytes)));
            assert_eq!(got.sha256, expected, "{}", case["name"]);
        }
    }
}
