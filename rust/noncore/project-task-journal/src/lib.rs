//! Disposable file-backed replay contract for the project task journal.
//!
//! The prototype exercises transition, lock, append, and replay semantics in
//! temp state. It is not connected to project data or runtime dispatch and is
//! not a production authority.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::OpenOptions;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

pub type SourceRevisionVector = BTreeMap<String, String>;
const RECORD_SCHEMA_V1: &str = "ozagia.project-task-journal.record.v1";
const RECORD_SCHEMA_V2: &str = "ozagia.project-task-journal.record.v2";
/// Legacy v1 schema identifier retained for consumers of the original hash fixture.
pub const RECORD_SCHEMA: &str = RECORD_SCHEMA_V1;
pub const MAX_RECORD_BYTES: usize = 1024 * 1024;
pub const MAX_JOURNAL_BYTES: u64 = 64 * 1024 * 1024;

pub mod admission_adapter;
pub mod allocation_preview;
pub mod audit_reader;
pub mod import_preview;
pub mod process_intent;
pub mod qualified_adapter;
pub mod route_evidence;
#[cfg(all(unix, feature = "scoped"))]
pub mod scoped;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq, PartialOrd, Ord)]
pub struct TaskAddress {
    pub portfolio_id: String,
    pub project_id: String,
    pub plan_id: String,
    pub task_id: String,
}

/// Caller-provided approval and resource facts retained on an admitted claim.
/// This is provenance, not an authentication credential or grant decision.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct AdmissionEvidence {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub authority_scope_sha256: Option<String>,
    pub schema: String,
    pub operator_approval_ref: String,
    pub g2_approval_ref: String,
    pub graph_export_sha256: String,
    pub readiness: String,
    pub budget_required: u64,
    pub budget_available: u64,
    pub budget_unit: String,
    pub capacity_required: u64,
    pub capacity_available: u64,
    pub capacity_unit: String,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum CoordinatorAction {
    Pause,
    Steer,
    Resume,
    Revoke,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum CoordinatorStatus {
    Active,
    Paused,
    Revoked,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct CoordinatorState {
    pub epoch: u64,
    pub status: CoordinatorStatus,
    pub snapshot_digest: String,
    pub source_revisions: SourceRevisionVector,
    pub directive: Option<String>,
}

impl TaskAddress {
    fn valid_components(&self) -> bool {
        [
            &self.portfolio_id,
            &self.project_id,
            &self.plan_id,
            &self.task_id,
        ]
        .iter()
        .all(|part| {
            !part.is_empty() && part.trim() == part.as_str() && !part.chars().any(char::is_control)
        })
    }

    /// Collision-free journal key retaining all four owner namespaces.
    pub fn journal_key(&self) -> String {
        serde_json::to_string(self).expect("TaskAddress serialization is infallible")
    }
}

#[cfg(unix)]
use std::os::fd::AsRawFd;
#[cfg(unix)]
use std::os::fd::FromRawFd;
#[cfg(unix)]
use std::os::unix::ffi::OsStrExt;
#[cfg(unix)]
use std::os::unix::fs::OpenOptionsExt;
#[cfg(windows)]
use std::os::windows::io::AsRawHandle;

#[cfg(unix)]
struct JournalAccess {
    parent: std::fs::File,
    journal_name: std::ffi::CString,
    lock_name: std::ffi::CString,
}

#[cfg(unix)]
impl JournalAccess {
    fn new(path: &Path) -> Result<Self, Error> {
        use std::path::Component;
        let absolute = if path.is_absolute() {
            path.to_path_buf()
        } else {
            std::env::current_dir()
                .map_err(|e| Error::Io(e.to_string()))?
                .join(path)
        };
        let parent_path = absolute.parent().ok_or(Error::InvalidPath)?;
        let mut options = OpenOptions::new();
        options
            .read(true)
            .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC);
        let mut parent = options
            .open(Path::new("/"))
            .map_err(|e| Error::Io(e.to_string()))?;
        use std::os::unix::fs::MetadataExt;
        for component in parent_path.components() {
            let Component::Normal(name) = component else {
                if matches!(component, Component::RootDir | Component::CurDir) {
                    continue;
                }
                return Err(Error::InvalidPath);
            };
            let name = std::ffi::CString::new(name.as_bytes()).map_err(|_| Error::InvalidPath)?;
            let fd = unsafe {
                libc::openat(
                    parent.as_raw_fd(),
                    name.as_ptr(),
                    libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC,
                )
            };
            if fd < 0 {
                return Err(Error::Io(std::io::Error::last_os_error().to_string()));
            }
            let next = unsafe { std::fs::File::from_raw_fd(fd) };
            let metadata = next.metadata().map_err(|e| Error::Io(e.to_string()))?;
            let mode = metadata.mode();
            if !metadata.is_dir() || (mode & 0o022 != 0 && mode & libc::S_ISVTX == 0) {
                return Err(Error::InvalidPath);
            }
            parent = next;
        }
        let file_name = absolute.file_name().ok_or(Error::InvalidPath)?.as_bytes();
        let journal_name = std::ffi::CString::new(file_name).map_err(|_| Error::InvalidPath)?;
        let mut lock_bytes = file_name.to_vec();
        lock_bytes.extend_from_slice(b".lock");
        let lock_name = std::ffi::CString::new(lock_bytes).map_err(|_| Error::InvalidPath)?;
        Ok(Self {
            parent,
            journal_name,
            lock_name,
        })
    }

    fn open_name(&self, name: &std::ffi::CStr, flags: i32) -> Result<std::fs::File, Error> {
        let fd = unsafe {
            libc::openat(
                self.parent.as_raw_fd(),
                name.as_ptr(),
                flags | libc::O_NOFOLLOW | libc::O_CLOEXEC,
                0o600,
            )
        };
        if fd < 0 {
            let error = std::io::Error::last_os_error();
            return Err(if error.kind() == std::io::ErrorKind::NotFound {
                Error::NotFound
            } else {
                Error::Io(error.to_string())
            });
        }
        let file = unsafe { std::fs::File::from_raw_fd(fd) };
        let metadata = file.metadata().map_err(|e| Error::Io(e.to_string()))?;
        use std::os::unix::fs::MetadataExt;
        if !metadata.is_file()
            || metadata.nlink() != 1
            || metadata.uid() != unsafe { libc::geteuid() }
            || metadata.mode() & 0o077 != 0
        {
            return Err(Error::InvalidPath);
        }
        Ok(file)
    }
    fn open_lock(&self) -> Result<std::fs::File, Error> {
        self.open_name(&self.lock_name, libc::O_CREAT | libc::O_RDWR)
    }
    fn open_read(&self) -> Result<std::fs::File, Error> {
        self.open_name(&self.journal_name, libc::O_RDONLY)
    }
    fn open_append(&self) -> Result<std::fs::File, Error> {
        self.open_name(
            &self.journal_name,
            libc::O_CREAT | libc::O_WRONLY | libc::O_APPEND,
        )
    }
    fn truncate(&self, length: u64) -> Result<(), Error> {
        let file = self.open_name(&self.journal_name, libc::O_WRONLY)?;
        file.set_len(length).map_err(|e| Error::Io(e.to_string()))?;
        file.sync_all().map_err(|e| Error::Io(e.to_string()))
    }
    fn sync_parent(&self) -> Result<(), Error> {
        self.parent
            .sync_all()
            .map_err(|e| Error::CommitUncertain(e.to_string()))
    }
}

#[cfg(windows)]
struct JournalAccess;

#[cfg(windows)]
impl JournalAccess {
    fn new(_path: &Path) -> Result<Self, Error> {
        Err(Error::UnsupportedPlatform)
    }
    fn open_lock(&self) -> Result<std::fs::File, Error> {
        Err(Error::UnsupportedPlatform)
    }
    fn open_read(&self) -> Result<std::fs::File, Error> {
        Err(Error::UnsupportedPlatform)
    }
    fn open_append(&self) -> Result<std::fs::File, Error> {
        Err(Error::UnsupportedPlatform)
    }
    fn truncate(&self, _length: u64) -> Result<(), Error> {
        Err(Error::UnsupportedPlatform)
    }
    fn sync_parent(&self) -> Result<(), Error> {
        Err(Error::UnsupportedPlatform)
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Event {
    Preview {
        task: String,
        revision: u64,
        paths: Vec<String>,
    },
    Claim {
        task: String,
        revision: u64,
        owner: String,
        generation: u64,
        expires_at: u64,
    },
    /// One atomic, snapshot-qualified preview+claim. This is a journal
    /// contract event, not evidence that the caller had production authority.
    QualifiedClaim {
        task: String,
        address: TaskAddress,
        snapshot_digest: String,
        source_revisions: SourceRevisionVector,
        revision: u64,
        paths: Vec<String>,
        owner: String,
        generation: u64,
        expires_at: u64,
        idempotency: String,
        receipt: String,
        /// Absent on legacy B2 claims, preserving their serialized bytes/hash.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        admission: Option<AdmissionEvidence>,
    },
    /// Durable per-task coordinator control, fenced by task revision and epoch.
    CoordinatorControl {
        task: String,
        address: TaskAddress,
        snapshot_digest: String,
        source_revisions: SourceRevisionVector,
        expected_revision: u64,
        expected_epoch: u64,
        epoch: u64,
        action: CoordinatorAction,
        directive: Option<String>,
        approval_ref: String,
        idempotency: String,
        receipt: String,
    },
    Cancel {
        task: String,
        generation: u64,
    },
    Commit {
        task: String,
        revision: u64,
        generation: u64,
        idempotency: String,
        receipt: String,
    },
    Import {
        task: String,
        address: TaskAddress,
        source_revisions: SourceRevisionVector,
        expected_revision: u64,
        idempotency: String,
        event_id: String,
        role_route_id: String,
        attempt_id: Option<String>,
        phase: String,
        transition: String,
        evidence_refs: Vec<String>,
        receipt: String,
    },
    /// Captured request provenance only. Recording this event never authorizes
    /// or dispatches the described operation and does not advance the task.
    ProcessIntentEvidence {
        task: String,
        revision: u64,
        attempt_id: String,
        phase: String,
        intent: process_intent::ProcessIntent,
        receipt: String,
    },
    /// Original structured outcome evidence retained for replay and
    /// reconciliation. The reducer output is a read projection only.
    RouteOutcomeEvidence {
        task: String,
        revision: u64,
        attempt_id: String,
        phase: String,
        scope: String,
        event_id: String,
        evidence: serde_json::Value,
        receipt: String,
    },
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct State {
    pub revisions: BTreeMap<String, u64>,
    pub paths: BTreeMap<String, Vec<String>>,
    pub claims: BTreeMap<String, Claim>,
    pub coordinator: BTreeMap<String, CoordinatorState>,
    pub receipts: BTreeMap<String, String>,
    pub imports: BTreeMap<TaskAddress, Event>,
    pub process_intents: BTreeMap<String, Event>,
    pub route_outcomes: BTreeMap<(String, String), Vec<serde_json::Value>>,
    pub events: Vec<Event>,
    operation_indexes: BTreeMap<String, usize>,
    decision_floor: u64,
    head_hash: Option<String>,
    idempotency_records: BTreeMap<String, (Event, AppendReceipt)>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Claim {
    pub owner: String,
    pub generation: u64,
    pub expires_at: u64,
    pub cancelled: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    StaleRevision,
    Claimed,
    Paused,
    Expired,
    Cancelled,
    Fenced,
    IdempotencyConflict,
    UnknownTask,
    Io(String),
    CorruptJournal,
    NotFound,
    BoundsExceeded,
    UnsupportedPlatform,
    CommitUncertain(String),
    InvalidAddress,
    InvalidPath,
}

/// Small disposable JSONL journal used by replay, fencing, and crash-recovery
/// tests. It uses an OS lock, but lacks hostile-path and permission hardening
/// and is not a production writer.
pub struct FileJournal {
    path: PathBuf,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AppendReceipt {
    pub parent_hash: Option<String>,
    pub seq: u64,
    pub record_hash: String,
    pub receipt_id: Option<String>,
    pub duplicate: bool,
}

fn idempotency_key(event: &Event) -> Option<&str> {
    match event {
        Event::Commit { idempotency, .. }
        | Event::Import { idempotency, .. }
        | Event::QualifiedClaim { idempotency, .. }
        | Event::CoordinatorControl { idempotency, .. } => Some(idempotency),
        Event::ProcessIntentEvidence { intent, .. } => Some(&intent.call_id),
        Event::RouteOutcomeEvidence { event_id, .. } => Some(event_id),
        _ => None,
    }
}

fn domain_receipt(event: &Event) -> Option<String> {
    match event {
        Event::Commit { receipt, .. }
        | Event::Import { receipt, .. }
        | Event::QualifiedClaim { receipt, .. }
        | Event::CoordinatorControl { receipt, .. }
        | Event::ProcessIntentEvidence { receipt, .. }
        | Event::RouteOutcomeEvidence { receipt, .. } => Some(receipt.clone()),
        _ => None,
    }
}

fn canonical_json<T: Serialize>(value: &T) -> Result<Vec<u8>, Error> {
    let value = serde_json::to_value(value).map_err(|e| Error::Io(e.to_string()))?;
    serde_json::to_vec(&value).map_err(|e| Error::Io(e.to_string()))
}

fn validate_task_key(task: &str) -> Result<(), Error> {
    let address: TaskAddress = serde_json::from_str(task).map_err(|_| Error::InvalidAddress)?;
    if address.journal_key() == task {
        Ok(())
    } else {
        Err(Error::InvalidAddress)
    }
}

fn canonical_repo_path(path: &str) -> Result<(), Error> {
    if path.is_empty() || path.starts_with('/') || path.contains('\\') || path.contains('\0') {
        return Err(Error::InvalidPath);
    }
    for component in path.split('/') {
        if component.is_empty()
            || component == "."
            || component == ".."
            || component
                .chars()
                .any(|c| c.is_control() || matches!(c, '<' | '>' | ':' | '"' | '|' | '?' | '*'))
            || component.ends_with('.')
            || component.ends_with(' ')
        {
            return Err(Error::InvalidPath);
        }
        let stem = component
            .split('.')
            .next()
            .unwrap_or_default()
            .trim_end_matches(['.', ' '])
            .to_ascii_uppercase();
        if matches!(stem.as_str(), "CON" | "PRN" | "AUX" | "NUL")
            || ["COM", "LPT"].iter().any(|prefix| {
                stem.strip_prefix(prefix).is_some_and(|suffix| {
                    suffix.len() == 1
                        && suffix
                            .as_bytes()
                            .first()
                            .is_some_and(|digit| (b'1'..=b'9').contains(digit))
                })
            })
        {
            return Err(Error::InvalidPath);
        }
    }
    Ok(())
}

#[cfg(unix)]
struct JournalLock(std::fs::File);

#[cfg(unix)]
impl JournalLock {
    fn acquire(access: &JournalAccess) -> Result<Self, Error> {
        use std::os::raw::c_int;
        extern "C" {
            fn flock(fd: c_int, operation: c_int) -> c_int;
        }
        let file = access.open_lock()?;
        if unsafe { flock(file.as_raw_fd(), 2) } != 0 {
            return Err(Error::Io(std::io::Error::last_os_error().to_string()));
        }
        Ok(Self(file))
    }
}

#[cfg(unix)]
impl Drop for JournalLock {
    fn drop(&mut self) {
        use std::os::raw::c_int;
        extern "C" {
            fn flock(fd: c_int, operation: c_int) -> c_int;
        }
        let _ = unsafe { flock(self.0.as_raw_fd(), 8) };
    }
}

#[cfg(windows)]
struct JournalLock {
    file: std::fs::File,
    overlapped: windows_sys::Win32::System::IO::OVERLAPPED,
}

#[cfg(windows)]
impl JournalLock {
    fn acquire(access: &JournalAccess) -> Result<Self, Error> {
        use windows_sys::Win32::Foundation::HANDLE;
        use windows_sys::Win32::Storage::FileSystem::{LockFileEx, LOCKFILE_EXCLUSIVE_LOCK};
        let file = access.open_lock()?;
        let mut overlapped: windows_sys::Win32::System::IO::OVERLAPPED =
            unsafe { std::mem::zeroed() };
        if unsafe {
            LockFileEx(
                file.as_raw_handle() as HANDLE,
                LOCKFILE_EXCLUSIVE_LOCK,
                0,
                1,
                0,
                &mut overlapped,
            )
        } == 0
        {
            return Err(Error::Io(std::io::Error::last_os_error().to_string()));
        }
        Ok(Self { file, overlapped })
    }
}

#[cfg(windows)]
impl Drop for JournalLock {
    fn drop(&mut self) {
        use windows_sys::Win32::Foundation::HANDLE;
        use windows_sys::Win32::Storage::FileSystem::UnlockFileEx;
        let _ = unsafe {
            UnlockFileEx(
                self.file.as_raw_handle() as HANDLE,
                0,
                1,
                0,
                &mut self.overlapped,
            )
        };
    }
}

#[derive(Serialize, Deserialize)]
struct JournalRecord {
    schema: String,
    seq: u64,
    prev_hash: Option<String>,
    event: Event,
    hash: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    decision_time: Option<u64>,
}

fn record_hash(
    schema: &str,
    seq: u64,
    prev_hash: &Option<String>,
    event: &Event,
) -> Result<String, Error> {
    let body = canonical_json(&serde_json::json!({
        "schema": schema,
        "seq": seq,
        "prev_hash": prev_hash,
        "event": event,
    }))?;
    Ok(format!("{:x}", Sha256::digest(body)))
}

fn record_hash_at(
    schema: &str,
    seq: u64,
    prev_hash: &Option<String>,
    event: &Event,
    decision_time: u64,
) -> Result<String, Error> {
    let body = canonical_json(&serde_json::json!({
        "schema": schema,
        "seq": seq,
        "prev_hash": prev_hash,
        "event": event,
        "decision_time": decision_time,
    }))?;
    Ok(format!("{:x}", Sha256::digest(body)))
}

impl FileJournal {
    pub fn new(path: impl Into<PathBuf>) -> Self {
        Self { path: path.into() }
    }

    #[cfg(test)]
    fn lock_path(&self) -> PathBuf {
        let name = self.path.file_name().unwrap_or_default().to_string_lossy();
        self.path.with_file_name(format!("{name}.lock"))
    }

    /// Validate against the latest replayed state while holding the
    /// cross-process journal lock, then append+sync one integrity-chained
    /// record. A repeated idempotent event returns successfully without a
    /// second record. `now` is supplied by the caller's pinned clock.
    pub fn append(&self, event: &Event, now: u64) -> Result<AppendReceipt, Error> {
        self.append_with_parent_sync(event, now, |access| access.sync_parent())
    }

    fn append_with_parent_sync(
        &self,
        event: &Event,
        now: u64,
        sync_parent: impl FnOnce(&JournalAccess) -> Result<(), Error>,
    ) -> Result<AppendReceipt, Error> {
        if matches!(event, Event::QualifiedClaim { admission: Some(a), .. } if a.authority_scope_sha256.is_some())
        {
            return Err(Error::Fenced);
        }
        self.append_checked(
            event,
            false,
            |state| {
                let task = match event {
                    Event::Cancel { .. } | Event::CoordinatorControl { .. } => return Ok(now),
                    Event::Preview { task, .. }
                    | Event::Claim { task, .. }
                    | Event::QualifiedClaim { task, .. }
                    | Event::Commit { task, .. }
                    | Event::Import { task, .. }
                    | Event::ProcessIntentEvidence { task, .. }
                    | Event::RouteOutcomeEvidence { task, .. } => task,
                };
                if state.events.iter().any(|e| {
                    matches!(e,Event::QualifiedClaim{task:t,admission:Some(a),..}
                if t==task && a.authority_scope_sha256.is_some())
                }) {
                    return Err(Error::Fenced);
                }
                Ok(now)
            },
            sync_parent,
        )
    }

    /// Offline scoped admission only. Recheck the external fence under the
    /// journal lock, including on retry. A historical receipt alone cannot
    /// establish an active claim. The caller holds its authority transaction
    /// until this method returns; the callback must not re-enter this journal.
    #[cfg(all(unix, feature = "scoped"))]
    fn append_scoped_transition(
        &self,
        claim_event: &Event,
        event: &Event,
        fence: impl FnOnce(&State) -> Result<u64, Error>,
    ) -> Result<AppendReceipt, Error> {
        let Event::QualifiedClaim {
            task,
            revision,
            owner,
            generation,
            expires_at,
            paths,
            admission: Some(evidence),
            idempotency,
            ..
        } = claim_event
        else {
            return Err(Error::InvalidAddress);
        };
        if evidence.authority_scope_sha256.is_none() {
            return Err(Error::Fenced);
        }
        self.append_checked(
            event,
            true,
            |state| {
                let now = fence(state)?;
                if event != claim_event {
                    match event {
                        Event::RouteOutcomeEvidence {
                            task: t,
                            revision: r,
                            ..
                        } if t == task && r == revision => (),
                        Event::Commit {
                            task: t,
                            revision: r,
                            generation: g,
                            ..
                        } if t == task && r == revision && g == generation => (),
                        _ => return Err(Error::Fenced),
                    }
                    if !state
                        .idempotency_records
                        .get(idempotency)
                        .is_some_and(|(prior, _)| prior == claim_event)
                    {
                        return Err(Error::Fenced);
                    }
                }
                if now >= *expires_at {
                    return Err(Error::Expired);
                }
                if now < state.decision_floor {
                    return Err(Error::Fenced);
                }
                if state.coordinator.get(task).is_some_and(|control| {
                    control.status != CoordinatorStatus::Active || control.directive.is_some()
                }) {
                    return Err(Error::Fenced);
                }
                if state.idempotency_records.contains_key(idempotency) {
                    let claim = state.claims.get(task).ok_or(Error::UnknownTask)?;
                    if claim.cancelled {
                        return Err(Error::Cancelled);
                    }
                    if claim.generation != *generation
                        || claim.owner != *owner
                        || claim.expires_at != *expires_at
                        || state.paths.get(task) != Some(paths)
                    {
                        return Err(Error::Fenced);
                    }
                    if state.revisions.get(task) != Some(revision) {
                        return Err(Error::StaleRevision);
                    }
                }
                Ok(now)
            },
            |access| access.sync_parent(),
        )
    }

    fn append_checked(
        &self,
        event: &Event,
        strict: bool,
        check: impl FnOnce(&State) -> Result<u64, Error>,
        sync_parent: impl FnOnce(&JournalAccess) -> Result<(), Error>,
    ) -> Result<AppendReceipt, Error> {
        let access = JournalAccess::new(&self.path)?;
        let _lock = JournalLock::acquire(&access)?;
        let mut state = self.replay_unlocked(&access, strict)?;
        let now = check(&state)?;
        if let Some(key) = idempotency_key(event) {
            if let Some((previous_event, receipt)) = state.idempotency_records.get(key) {
                if previous_event == event {
                    let mut receipt = receipt.clone();
                    receipt.duplicate = true;
                    return Ok(receipt);
                }
                return Err(Error::IdempotencyConflict);
            }
        }
        let old_len = state.events.len();
        state.apply(event.clone(), now)?;
        if state.events.len() == old_len {
            return Err(Error::CorruptJournal);
        }
        let seq = old_len as u64 + 1;
        let prev_hash = state.head_hash.clone();
        let hash = record_hash_at(RECORD_SCHEMA_V2, seq, &prev_hash, event, now)?;
        let record = JournalRecord {
            schema: RECORD_SCHEMA_V2.into(),
            seq,
            hash: hash.clone(),
            prev_hash,
            event: event.clone(),
            decision_time: Some(now),
        };
        let mut bytes = canonical_json(&record)?;
        if bytes.len() > MAX_RECORD_BYTES {
            return Err(Error::BoundsExceeded);
        }
        bytes.push(b'\n');
        let mut file = access.open_append()?;
        let new_len = file
            .metadata()
            .map_err(|e| Error::Io(e.to_string()))?
            .len()
            .checked_add(bytes.len() as u64)
            .ok_or(Error::BoundsExceeded)?;
        if new_len > MAX_JOURNAL_BYTES {
            return Err(Error::BoundsExceeded);
        }
        file.write_all(&bytes)
            .map_err(|e| Error::CommitUncertain(e.to_string()))?;
        file.sync_all()
            .map_err(|e| Error::CommitUncertain(e.to_string()))?;
        sync_parent(&access)?;
        let receipt = AppendReceipt {
            parent_hash: record.prev_hash,
            seq,
            record_hash: hash,
            receipt_id: domain_receipt(event),
            duplicate: false,
        };
        if let Some(key) = idempotency_key(event) {
            state
                .idempotency_records
                .insert(key.to_owned(), (event.clone(), receipt.clone()));
        }
        Ok(receipt)
    }

    /// Replay complete JSONL records. Only an incomplete final record is
    /// truncated; malformed complete records fail closed.
    pub fn replay(&self) -> Result<State, Error> {
        let access = JournalAccess::new(&self.path)?;
        let _lock = JournalLock::acquire(&access)?;
        self.replay_unlocked(&access, false)
    }

    fn replay_unlocked(&self, access: &JournalAccess, strict: bool) -> Result<State, Error> {
        let mut bytes = Vec::new();
        match access.open_read() {
            Ok(file) => file
                .take(MAX_JOURNAL_BYTES + 1)
                .read_to_end(&mut bytes)
                .map_err(|e| Error::Io(e.to_string()))?,
            Err(Error::NotFound) => return Ok(State::default()),
            Err(error) => return Err(error),
        };
        if bytes.len() as u64 > MAX_JOURNAL_BYTES {
            return Err(Error::BoundsExceeded);
        }
        let complete_len = match bytes.iter().rposition(|b| *b == b'\n') {
            Some(index) => index + 1,
            None => 0,
        };
        if complete_len < bytes.len() && (strict || complete_len == 0) {
            return Err(Error::CorruptJournal);
        }
        let mut state = State::default();
        let mut expected_prev = None;
        for (expected_seq, terminated) in
            (1..).zip(bytes[..complete_len].split_inclusive(|b| *b == b'\n'))
        {
            let line = &terminated[..terminated.len() - 1];
            if line.len() > MAX_RECORD_BYTES {
                return Err(Error::BoundsExceeded);
            }
            let record: JournalRecord =
                serde_json::from_slice(line).map_err(|_| Error::CorruptJournal)?;
            // Typed decoding can discard unknown fields or supply missing defaults.
            // Reject any such change before replay, retry or tail repair.
            if canonical_json(&record)? != line {
                return Err(Error::CorruptJournal);
            }
            let valid_hash = match record.schema.as_str() {
                RECORD_SCHEMA_V1 if record.decision_time.is_none() => {
                    record.hash
                        == record_hash(
                            &record.schema,
                            record.seq,
                            &record.prev_hash,
                            &record.event,
                        )?
                }
                RECORD_SCHEMA_V2 if record.decision_time.is_some() => {
                    record.hash
                        == record_hash_at(
                            &record.schema,
                            record.seq,
                            &record.prev_hash,
                            &record.event,
                            record.decision_time.expect("v2 decision time checked"),
                        )?
                }
                _ => false,
            };
            if !valid_hash || record.seq != expected_seq || record.prev_hash != expected_prev {
                return Err(Error::CorruptJournal);
            }
            let previous_events = state.events.len();
            if record.schema == RECORD_SCHEMA_V1 {
                state.apply_legacy_v1(record.event.clone())?;
            } else {
                state.apply(
                    record.event.clone(),
                    record.decision_time.expect("v2 decision time checked"),
                )?;
            }
            if state.events.len() != previous_events + 1 {
                return Err(Error::CorruptJournal);
            }
            let receipt = AppendReceipt {
                parent_hash: record.prev_hash,
                seq: record.seq,
                record_hash: record.hash.clone(),
                receipt_id: domain_receipt(&record.event),
                duplicate: false,
            };
            if let Some(key) = idempotency_key(&record.event) {
                if state
                    .idempotency_records
                    .insert(key.to_owned(), (record.event.clone(), receipt))
                    .is_some()
                {
                    return Err(Error::CorruptJournal);
                }
            }
            expected_prev = Some(record.hash);
            state.head_hash = expected_prev.clone();
        }
        if complete_len < bytes.len() {
            if state.events.iter().any(|event| {
                matches!(event, Event::QualifiedClaim { admission: Some(a), .. }
                    if a.authority_scope_sha256.is_some())
            }) {
                return Err(Error::CorruptJournal);
            }
            access.truncate(complete_len as u64)?;
        }
        Ok(state)
    }

    pub fn path(&self) -> &Path {
        &self.path
    }
}

impl State {
    fn ensure_coordinator_admission(
        &self,
        task: &str,
        admission: Option<&AdmissionEvidence>,
        snapshot_digest: &str,
        source_revisions: &SourceRevisionVector,
    ) -> Result<(), Error> {
        let Some(control) = self.coordinator.get(task) else {
            return Ok(());
        };
        match control.status {
            CoordinatorStatus::Paused => return Err(Error::Paused),
            CoordinatorStatus::Revoked => return Err(Error::Cancelled),
            CoordinatorStatus::Active => {}
        }
        if admission.is_none()
            || control.snapshot_digest != snapshot_digest
            || &control.source_revisions != source_revisions
        {
            return Err(Error::StaleRevision);
        }
        Ok(())
    }

    pub fn preview(
        &mut self,
        task: &str,
        expected_revision: u64,
        paths: Vec<String>,
    ) -> Result<Event, Error> {
        if self.revisions.get(task).copied().unwrap_or(0) != expected_revision {
            return Err(Error::StaleRevision);
        }
        let event = Event::Preview {
            task: task.into(),
            revision: expected_revision,
            paths,
        };
        self.apply(event.clone(), 0)?;
        Ok(event)
    }

    fn conflicts_with_active_claim(&self, task: &str, paths: &[String], now: u64) -> bool {
        self.claims.iter().any(|(other, claim)| {
            // A legacy claim can predate its preview. An absent scope is not
            // evidence of disjoint paths, even for an otherwise valid claim.
            other != task
                && claim.expires_at > now
                && !claim.cancelled
                && match self.paths.get(other) {
                    Some(active) => overlaps(paths, active),
                    None => true,
                }
        })
    }

    pub fn claim(
        &mut self,
        task: &str,
        revision: u64,
        owner: &str,
        generation: u64,
        expires_at: u64,
        now: u64,
    ) -> Result<Event, Error> {
        if !self.paths.contains_key(task) {
            return Err(Error::UnknownTask);
        }
        if self.revisions.get(task).copied().unwrap_or(0) != revision {
            return Err(Error::StaleRevision);
        }
        if expires_at <= now {
            return Err(Error::Expired);
        }
        if self.conflicts_with_active_claim(task, &self.paths[task], now) {
            return Err(Error::Claimed);
        }
        if let Some(old) = self.claims.get(task) {
            if old.expires_at > now && !old.cancelled {
                return Err(Error::Claimed);
            }
            if generation <= old.generation {
                return Err(Error::Fenced);
            }
        }
        let event = Event::Claim {
            task: task.into(),
            revision,
            owner: owner.into(),
            generation,
            expires_at,
        };
        self.apply(event.clone(), now)?;
        Ok(event)
    }

    pub fn cancel(&mut self, task: &str, generation: u64) -> Result<Event, Error> {
        let event = Event::Cancel {
            task: task.into(),
            generation,
        };
        self.apply(event.clone(), 0)?;
        Ok(event)
    }

    pub fn commit(
        &mut self,
        task: &str,
        revision: u64,
        generation: u64,
        key: &str,
        receipt: &str,
        now: u64,
    ) -> Result<String, Error> {
        let event = Event::Commit {
            task: task.into(),
            revision,
            generation,
            idempotency: key.into(),
            receipt: receipt.into(),
        };
        self.apply(event, now)?;
        Ok(receipt.into())
    }

    #[allow(clippy::too_many_arguments)] // Preserve the existing import API.
    pub fn import_once(
        &mut self,
        task: &str,
        address: TaskAddress,
        source_revisions: SourceRevisionVector,
        expected_revision: u64,
        key: &str,
        event_id: &str,
        role_route_id: &str,
        attempt_id: Option<&str>,
        phase: &str,
        transition: &str,
        evidence_refs: Vec<String>,
        receipt: &str,
    ) -> Result<String, Error> {
        if task != address.journal_key() {
            return Err(Error::InvalidAddress);
        }
        let event = Event::Import {
            task: task.into(),
            address,
            source_revisions,
            expected_revision,
            idempotency: key.into(),
            event_id: event_id.into(),
            role_route_id: role_route_id.into(),
            attempt_id: attempt_id.map(str::to_owned),
            phase: phase.into(),
            transition: transition.into(),
            evidence_refs,
            receipt: receipt.into(),
        };
        if let Event::Import { address, .. } = &event {
            if let Some(prior) = self.imports.get(address) {
                return if prior == &event {
                    Ok(receipt.into())
                } else {
                    Err(Error::IdempotencyConflict)
                };
            }
        }
        self.apply(event, 0)?;
        Ok(receipt.into())
    }

    pub fn apply(&mut self, event: Event, now: u64) -> Result<(), Error> {
        self.apply_with_legacy_rules(event, now, false)
    }

    fn apply_legacy_v1(&mut self, event: Event) -> Result<(), Error> {
        self.apply_with_legacy_rules(event, 0, true)
    }

    fn apply_with_legacy_rules(
        &mut self,
        event: Event,
        now: u64,
        legacy_v1: bool,
    ) -> Result<(), Error> {
        if idempotency_key(&event).is_some_and(str::is_empty)
            || domain_receipt(&event).is_some_and(|receipt| receipt.is_empty())
        {
            return Err(Error::InvalidAddress);
        }
        // Match FileJournal's single operation namespace. Only the original
        // event may reconcile a lost reply after revision or lease changes.
        if let Some(key) = idempotency_key(&event) {
            if let Some(index) = self.operation_indexes.get(key) {
                return if self.events.get(*index) == Some(&event) {
                    Ok(())
                } else {
                    Err(Error::IdempotencyConflict)
                };
            }
            if self.receipts.contains_key(key) || self.process_intents.contains_key(key) {
                return Err(Error::IdempotencyConflict);
            }
        }
        // Only accepted events advance the floor. Untimed cancellation and
        // historical receipt recovery must remain possible after clock loss.
        if now < self.decision_floor
            && matches!(
                event,
                Event::Claim { .. }
                    | Event::QualifiedClaim { .. }
                    | Event::Commit { .. }
                    | Event::CoordinatorControl {
                        action: CoordinatorAction::Steer | CoordinatorAction::Resume,
                        ..
                    }
            )
        {
            return Err(Error::Fenced);
        }
        match &event {
            Event::Preview {
                task,
                revision,
                paths,
            } => {
                validate_task_key(task)?;
                for path in paths {
                    canonical_repo_path(path)?;
                }
                if self.revisions.get(task).copied().unwrap_or(0) != *revision {
                    return Err(Error::StaleRevision);
                }
                if !legacy_v1
                    && self.claims.get(task).is_some_and(|claim| {
                        claim.expires_at > now
                            && !claim.cancelled
                            && self.paths.get(task) != Some(paths)
                    })
                {
                    return Err(Error::Claimed);
                }
                self.paths.insert(task.clone(), paths.clone());
                self.revisions.entry(task.clone()).or_insert(*revision);
            }
            Event::Claim {
                task,
                revision,
                owner,
                generation,
                expires_at,
            } => {
                validate_task_key(task)?;
                if self.coordinator.contains_key(task) {
                    return Err(Error::InvalidAddress);
                }
                if self.revisions.get(task).copied().unwrap_or(0) != *revision {
                    return Err(Error::StaleRevision);
                }
                if !legacy_v1 && !self.paths.contains_key(task) {
                    return Err(Error::UnknownTask);
                }
                if !legacy_v1
                    && self
                        .claims
                        .get(task)
                        .is_some_and(|claim| claim.expires_at > now && !claim.cancelled)
                {
                    return Err(Error::Claimed);
                }
                if self
                    .paths
                    .get(task)
                    .is_some_and(|paths| self.conflicts_with_active_claim(task, paths, now))
                {
                    return Err(Error::Claimed);
                }
                if self
                    .claims
                    .get(task)
                    .is_some_and(|c| *generation <= c.generation)
                {
                    return Err(Error::Fenced);
                }
                if *expires_at <= now {
                    return Err(Error::Expired);
                }
                self.claims.insert(
                    task.clone(),
                    Claim {
                        owner: owner.clone(),
                        generation: *generation,
                        expires_at: *expires_at,
                        cancelled: false,
                    },
                );
            }
            Event::QualifiedClaim {
                task,
                address,
                snapshot_digest,
                source_revisions,
                revision,
                paths,
                owner,
                generation,
                expires_at,
                idempotency,
                receipt,
                admission,
            } => {
                validate_task_key(task)?;
                self.ensure_coordinator_admission(
                    task,
                    admission.as_ref(),
                    snapshot_digest,
                    source_revisions,
                )?;
                if task != &address.journal_key() {
                    return Err(Error::InvalidAddress);
                }
                if snapshot_digest.is_empty()
                    || snapshot_digest.trim() != snapshot_digest
                    || snapshot_digest.chars().any(char::is_control)
                    || !address.valid_components()
                    || source_revisions.is_empty()
                    || source_revisions.iter().any(|(source, version)| {
                        source.trim().is_empty()
                            || source.trim() != source
                            || version.trim().is_empty()
                            || version.trim() != version
                            || source.chars().any(char::is_control)
                            || version.chars().any(char::is_control)
                    })
                    || owner.trim().is_empty()
                    || owner.trim() != owner
                    || owner.chars().any(char::is_control)
                    || idempotency.is_empty()
                    || idempotency.trim() != idempotency
                    || idempotency.chars().any(char::is_control)
                    || receipt.is_empty()
                    || receipt.trim() != receipt
                    || receipt.chars().any(char::is_control)
                    || paths.is_empty()
                {
                    return Err(Error::InvalidAddress);
                }
                if admission.as_ref().is_some_and(|evidence| {
                    evidence.schema != admission_adapter::ADMISSION_EVIDENCE_SCHEMA
                        || evidence.authority_scope_sha256.as_ref().is_some_and(|s| {
                            s.len() != 64 || !s.bytes().all(|c| c.is_ascii_hexdigit())
                        })
                        || evidence.operator_approval_ref.trim().is_empty()
                        || evidence.operator_approval_ref.trim() != evidence.operator_approval_ref
                        || evidence.operator_approval_ref.chars().any(char::is_control)
                        || evidence.g2_approval_ref.trim().is_empty()
                        || evidence.g2_approval_ref.trim() != evidence.g2_approval_ref
                        || evidence.g2_approval_ref.chars().any(char::is_control)
                        || evidence.graph_export_sha256.len() != 64
                        || !evidence
                            .graph_export_sha256
                            .bytes()
                            .all(|b| b.is_ascii_hexdigit())
                        || !matches!(evidence.readiness.as_str(), "unknown" | "unblocked_unknown")
                        || evidence.budget_required > evidence.budget_available
                        || evidence.budget_unit.trim().is_empty()
                        || evidence.budget_unit.trim() != evidence.budget_unit
                        || evidence.budget_unit.chars().any(char::is_control)
                        || evidence.capacity_required > evidence.capacity_available
                        || evidence.capacity_unit.trim().is_empty()
                        || evidence.capacity_unit.trim() != evidence.capacity_unit
                        || evidence.capacity_unit.chars().any(char::is_control)
                }) {
                    return Err(Error::InvalidAddress);
                }
                for path in paths {
                    canonical_repo_path(path)?;
                }
                if self.revisions.get(task).copied().unwrap_or(0) != *revision {
                    return Err(Error::StaleRevision);
                }
                if self
                    .claims
                    .get(task)
                    .is_some_and(|claim| claim.expires_at > now && !claim.cancelled)
                {
                    return Err(Error::Claimed);
                }
                if self
                    .claims
                    .get(task)
                    .is_some_and(|claim| *generation <= claim.generation)
                {
                    return Err(Error::Fenced);
                }
                if *expires_at <= now {
                    return Err(Error::Expired);
                }
                if self.conflicts_with_active_claim(task, paths, now) {
                    return Err(Error::Claimed);
                }
                self.paths.insert(task.clone(), paths.clone());
                self.revisions.entry(task.clone()).or_insert(*revision);
                self.claims.insert(
                    task.clone(),
                    Claim {
                        owner: owner.clone(),
                        generation: *generation,
                        expires_at: *expires_at,
                        cancelled: false,
                    },
                );
                self.receipts.insert(idempotency.clone(), receipt.clone());
            }
            Event::CoordinatorControl {
                task,
                address,
                snapshot_digest,
                source_revisions,
                expected_revision,
                expected_epoch,
                epoch,
                action,
                directive,
                approval_ref,
                idempotency,
                receipt,
            } => {
                validate_task_key(task)?;
                if task != &address.journal_key()
                    || !address.valid_components()
                    || snapshot_digest.is_empty()
                    || snapshot_digest.trim() != snapshot_digest
                    || snapshot_digest.chars().any(char::is_control)
                    || source_revisions.is_empty()
                    || source_revisions.iter().any(|(source, revision)| {
                        source.trim().is_empty()
                            || source.trim() != source
                            || revision.trim().is_empty()
                            || revision.trim() != revision
                            || source.chars().any(char::is_control)
                            || revision.chars().any(char::is_control)
                    })
                    || approval_ref.trim().is_empty()
                    || approval_ref.trim() != approval_ref
                    || approval_ref.chars().any(char::is_control)
                    || idempotency.trim().is_empty()
                    || idempotency.trim() != idempotency
                    || idempotency.chars().any(char::is_control)
                    || receipt.trim().is_empty()
                    || receipt.trim() != receipt
                    || receipt.chars().any(char::is_control)
                {
                    return Err(Error::InvalidAddress);
                }
                if self.revisions.get(task).copied().unwrap_or(0) != *expected_revision {
                    return Err(Error::StaleRevision);
                }
                let current = self.coordinator.get(task);
                let current_epoch = current.map_or(0, |state| state.epoch);
                if *expected_epoch != current_epoch
                    || *epoch != expected_epoch.checked_add(1).ok_or(Error::Fenced)?
                {
                    return Err(Error::Fenced);
                }
                if !matches!(action, CoordinatorAction::Pause | CoordinatorAction::Revoke) {
                    if let Some(current) = current {
                        if current.snapshot_digest != *snapshot_digest
                            || current.source_revisions != *source_revisions
                        {
                            return Err(Error::StaleRevision);
                        }
                    }
                }
                let current_status =
                    current.map_or(CoordinatorStatus::Active, |state| state.status);
                match action {
                    CoordinatorAction::Pause => {
                        if current_status != CoordinatorStatus::Active || directive.is_some() {
                            return Err(Error::Cancelled);
                        }
                    }
                    CoordinatorAction::Steer => {
                        let text = directive.as_deref().ok_or(Error::InvalidAddress)?;
                        if current_status != CoordinatorStatus::Paused
                            || text.trim().is_empty()
                            || text.trim() != text
                            || text.chars().any(char::is_control)
                            || text.len() > 4096
                        {
                            return Err(Error::InvalidAddress);
                        }
                    }
                    CoordinatorAction::Resume => {
                        if current_status != CoordinatorStatus::Paused || directive.is_some() {
                            return Err(Error::Cancelled);
                        }
                    }
                    CoordinatorAction::Revoke => {
                        if current_status == CoordinatorStatus::Revoked || directive.is_some() {
                            return Err(Error::Cancelled);
                        }
                    }
                }
                let next_status = match action {
                    CoordinatorAction::Pause | CoordinatorAction::Steer => {
                        CoordinatorStatus::Paused
                    }
                    CoordinatorAction::Resume => CoordinatorStatus::Active,
                    CoordinatorAction::Revoke => CoordinatorStatus::Revoked,
                };
                let next_directive = match action {
                    CoordinatorAction::Steer => directive.clone(),
                    _ => current.and_then(|state| state.directive.clone()),
                };
                self.coordinator.insert(
                    task.clone(),
                    CoordinatorState {
                        epoch: *epoch,
                        status: next_status,
                        snapshot_digest: snapshot_digest.clone(),
                        source_revisions: source_revisions.clone(),
                        directive: next_directive,
                    },
                );
                if *action == CoordinatorAction::Revoke {
                    if let Some(claim) = self.claims.get_mut(task) {
                        claim.cancelled = true;
                    }
                }
                self.receipts.insert(idempotency.clone(), receipt.clone());
            }
            Event::Cancel { task, generation } => {
                validate_task_key(task)?;
                let claim = self.claims.get_mut(task).ok_or(Error::UnknownTask)?;
                if claim.generation != *generation {
                    return Err(Error::Fenced);
                }
                claim.cancelled = true;
            }
            Event::Commit {
                task,
                revision,
                generation,
                idempotency,
                receipt,
            } => {
                validate_task_key(task)?;
                if self.revisions.get(task).copied().unwrap_or(0) != *revision {
                    return Err(Error::StaleRevision);
                }
                let claim = self.claims.get(task).ok_or(Error::UnknownTask)?;
                if claim.cancelled {
                    return Err(Error::Cancelled);
                }
                if claim.expires_at <= now {
                    return Err(Error::Expired);
                }
                if claim.generation != *generation {
                    return Err(Error::Fenced);
                }
                if !self.paths.contains_key(task) {
                    return Err(Error::UnknownTask);
                }
                let revision = self.revisions.get_mut(task).ok_or(Error::UnknownTask)?;
                *revision = revision.checked_add(1).ok_or(Error::BoundsExceeded)?;
                self.receipts.insert(idempotency.clone(), receipt.clone());
            }
            Event::Import {
                task,
                address,
                expected_revision,
                idempotency,
                receipt,
                ..
            } => {
                if task != &address.journal_key() {
                    return Err(Error::InvalidAddress);
                }
                if self.imports.contains_key(address) {
                    return Err(Error::IdempotencyConflict);
                }
                if self.revisions.get(task).copied().unwrap_or(0) != *expected_revision {
                    return Err(Error::StaleRevision);
                }
                self.imports.insert(address.clone(), event.clone());
                self.receipts.insert(idempotency.clone(), receipt.clone());
                *self.revisions.entry(task.clone()).or_insert(0) += 1;
            }
            Event::ProcessIntentEvidence {
                task,
                revision,
                attempt_id,
                phase,
                intent,
                receipt: _,
            } => {
                validate_task_key(task)?;
                if self.revisions.get(task).copied().unwrap_or(0) != *revision {
                    return Err(Error::StaleRevision);
                }
                if intent.schema != process_intent::PROCESS_INTENT_SCHEMA
                    || intent.call_id.is_empty()
                    || intent.call_id.chars().any(char::is_control)
                    || attempt_id.is_empty()
                    || attempt_id.chars().any(char::is_control)
                    || phase.is_empty()
                    || phase.chars().any(char::is_control)
                    || match &intent.workspace_digest {
                        process_intent::Fact::Known { value } => {
                            value.is_empty() || value.chars().any(char::is_control)
                        }
                        process_intent::Fact::Unknown { reason } => reason.is_empty(),
                    }
                {
                    return Err(Error::InvalidAddress);
                }
                self.process_intents
                    .insert(intent.call_id.clone(), event.clone());
            }
            Event::RouteOutcomeEvidence {
                task,
                revision,
                attempt_id,
                phase,
                scope,
                event_id,
                evidence,
                receipt,
            } => {
                validate_task_key(task)?;
                if self.revisions.get(task).copied().unwrap_or(0) != *revision {
                    return Err(Error::StaleRevision);
                }
                if attempt_id.is_empty()
                    || attempt_id.chars().any(char::is_control)
                    || phase.is_empty()
                    || phase.chars().any(char::is_control)
                    || scope.is_empty()
                    || scope.chars().any(char::is_control)
                    || event_id.is_empty()
                    || event_id.chars().any(char::is_control)
                    || receipt.is_empty()
                    || evidence.get("id").and_then(serde_json::Value::as_str)
                        != Some(event_id.as_str())
                    || evidence.get("scope").and_then(serde_json::Value::as_str)
                        != Some(scope.as_str())
                    || evidence.get("attempt").and_then(serde_json::Value::as_str)
                        != Some(attempt_id.as_str())
                    || evidence.get("phase").and_then(serde_json::Value::as_str)
                        != Some(phase.as_str())
                {
                    return Err(Error::InvalidAddress);
                }
                let key = (task.clone(), scope.clone());
                let mut records = self.route_outcomes.get(&key).cloned().unwrap_or_default();
                records.push(evidence.clone());
                route_evidence::replay(&records, scope).map_err(|_| Error::InvalidAddress)?;
                self.route_outcomes.insert(key, records);
                self.receipts.insert(event_id.clone(), receipt.clone());
            }
        }
        if let Some(key) = idempotency_key(&event) {
            self.operation_indexes.insert(key.into(), self.events.len());
        }
        self.decision_floor = self.decision_floor.max(now);
        self.events.push(event);
        Ok(())
    }

    pub fn replay(events: &[Event]) -> Result<Self, Error> {
        let mut state = State::default();
        for event in events {
            state.apply(event.clone(), 0)?;
        }
        Ok(state)
    }
}

fn overlaps(left: &[String], right: &[String]) -> bool {
    let a: BTreeSet<_> = left.iter().map(|p| p.to_lowercase()).collect();
    let b: BTreeSet<_> = right.iter().map(|p| p.to_lowercase()).collect();
    a.iter().any(|p| {
        b.contains(p)
            || b.iter()
                .any(|q| p.starts_with(&format!("{}/", q)) || q.starts_with(&format!("{}/", p)))
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Command;
    use std::sync::atomic::{AtomicU64, Ordering};

    fn journal_path() -> PathBuf {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        std::env::temp_dir().join(format!(
            "ozagia-project-journal-{}-{}.jsonl",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ))
    }

    fn remove_journal(journal: &FileJournal) {
        let _ = std::fs::remove_file(journal.path());
        let _ = std::fs::remove_file(journal.lock_path());
    }

    fn task_key(task_id: &str) -> String {
        TaskAddress {
            portfolio_id: "ozma".into(),
            project_id: "test-project".into(),
            plan_id: "test-plan".into(),
            task_id: task_id.into(),
        }
        .journal_key()
    }

    fn process_intent_event(call_id: &str) -> Event {
        let intent = process_intent::project_call(
            call_id,
            Some("workspace-sha256"),
            "Read",
            &serde_json::json!({"path": "README.md"}),
        )
        .unwrap();
        Event::ProcessIntentEvidence {
            task: task_key("a"),
            revision: 0,
            attempt_id: "attempt-1".into(),
            phase: "execution-requested".into(),
            intent,
            receipt: format!("receipt-{call_id}"),
        }
    }

    fn route_outcome_event(evidence: serde_json::Value) -> Event {
        let event_id = evidence["id"].as_str().unwrap().to_owned();
        Event::RouteOutcomeEvidence {
            task: task_key("a"),
            revision: 0,
            attempt_id: "a1".into(),
            phase: "implementation".into(),
            scope: "p1".into(),
            receipt: format!("receipt-{event_id}"),
            event_id,
            evidence,
        }
    }

    fn route_record(id: &str, kind: &str, data: serde_json::Value) -> serde_json::Value {
        serde_json::json!({"schema":route_evidence::SCHEMA,"scope":"p1","id":id,"task_revision":"r1","attempt":"a1","phase":"implementation","route_id":"local","recorded_at":1,"kind":kind,"data":data})
    }

    fn route_decision() -> serde_json::Value {
        let mut event = route_record(
            "d",
            "decision",
            serde_json::json!({"route":{"id":"local"},"graph_snapshot":"g1","policy":"p","estimator":"e","exclusions":[{"route_id":"remote","code":"quota_exhausted","decisive":true}],"predictions":[],"probability":0.5}),
        );
        event["operation_id"] = "route-decision-op".into();
        event["decisive_warnings"] =
            serde_json::json!([{"code":"quota_exhausted","decisive":true}]);
        event
    }

    fn route_start() -> serde_json::Value {
        route_record("s", "start", serde_json::json!({"workspace":"sha256:w1"}))
    }

    fn route_finish() -> serde_json::Value {
        let mut event = route_record(
            "f",
            "finish",
            serde_json::json!({"status":"completed","workspace":"sha256:w1","failure":null,"intervention":null,"measurements":{"operation_id":"route-op-1","recipient_effect":"observed"},"evidence":[]}),
        );
        event["acknowledgement"] = "lost".into();
        event["recipient_effect"] = "observed".into();
        event["recipient_effect_evidence"] = serde_json::json!(["sha256:recipient-observation"]);
        event
    }

    fn route_verdict(id: &str, result: &str, supersedes: serde_json::Value) -> serde_json::Value {
        route_record(
            id,
            "verdict",
            serde_json::json!({"result":result,"workspace":"sha256:w1","evidence":["sha256:test-receipt"],"rubric":"independent-v1","dimensions":if result == "reopened" { serde_json::json!({}) } else { serde_json::json!({"tests":true}) },"supersedes":supersedes}),
        )
    }

    #[test]
    fn structured_route_outcomes_replay_uncertainty_reopen_and_receipt_identity() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let decision = route_outcome_event(route_decision());
        let decision_receipt = journal.append(&decision, 0).unwrap();
        assert_eq!(decision_receipt.receipt_id.as_deref(), Some("receipt-d"));
        let start = route_outcome_event(route_start());
        let start_receipt = journal.append(&start, 0).unwrap();
        let duplicate = journal.append(&start, 100).unwrap();
        assert!(duplicate.duplicate);
        assert_eq!(duplicate.seq, start_receipt.seq);
        assert_eq!(duplicate.receipt_id, start_receipt.receipt_id);
        let replayed = journal.replay().unwrap();
        let pending = route_evidence::replay(
            &replayed.route_outcomes[&(task_key("a"), "p1".into())],
            "p1",
        )
        .unwrap();
        assert_eq!(pending.attempts[0].status, "uncertain");
        assert_eq!(
            pending.attempts[0].decision_event["data"]["graph_snapshot"],
            "g1"
        );

        for event in [
            route_finish(),
            route_verdict("v1", "accepted", serde_json::Value::Null),
            route_verdict("v2", "reopened", "v1".into()),
            route_verdict("v3", "accepted", "v2".into()),
        ] {
            journal.append(&route_outcome_event(event), 0).unwrap();
        }
        let replayed = journal.replay().unwrap();
        let projection = route_evidence::replay(
            &replayed.route_outcomes[&(task_key("a"), "p1".into())],
            "p1",
        )
        .unwrap();
        assert_eq!(projection.attempts[0].verdict_id.as_deref(), Some("v3"));
        assert_eq!(
            projection.attempts[0].recipient_operation_id.as_deref(),
            Some("route-op-1")
        );
        assert_eq!(
            projection.attempts[0].operation_id.as_deref(),
            Some("route-decision-op")
        );
        assert_eq!(
            projection.attempts[0].acknowledgement.as_deref(),
            Some("lost")
        );
        assert_eq!(
            projection.attempts[0].recipient_effect_evidence,
            vec![serde_json::json!("sha256:recipient-observation")]
        );
        assert_eq!(
            projection.attempts[0].decisive_warnings[0]["code"],
            "quota_exhausted"
        );
        assert_eq!(
            projection.attempts[0].recipient_effect.as_deref(),
            Some("observed")
        );
        assert_eq!(
            projection.attempts[0].decision_event["data"]["exclusions"][0]["code"],
            "quota_exhausted"
        );
        assert_eq!(projection.observations, vec!["v3"]);
        assert_eq!(replayed.receipts["v3"], "receipt-v3");
        remove_journal(&journal);
    }

    #[test]
    fn process_intent_evidence_replays_with_call_receipt_and_no_revision_change() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let event = process_intent_event("call-1");
        let first = journal.append(&event, 0).unwrap();
        let duplicate = journal.append(&event, 99).unwrap();
        assert!(duplicate.duplicate);
        assert_eq!(duplicate.seq, first.seq);
        assert_eq!(duplicate.record_hash, first.record_hash);
        assert_eq!(duplicate.receipt_id.as_deref(), Some("receipt-call-1"));
        let audit = audit_reader::read_bytes(&std::fs::read(&path).unwrap()).unwrap();
        assert_eq!(audit.cursor, 1);
        assert_eq!(audit.receipts["call-1"], "receipt-call-1");
        let replayed = journal.replay().unwrap();
        assert_eq!(
            replayed.revisions.get(&task_key("a")).copied().unwrap_or(0),
            0
        );
        assert_eq!(replayed.process_intents.len(), 1);
        assert!(replayed.process_intents.contains_key("call-1"));
        assert!(matches!(
            &replayed.process_intents["call-1"],
            Event::ProcessIntentEvidence { intent, .. } if intent.call_id == "call-1"
        ));
        let Event::ProcessIntentEvidence {
            intent, receipt, ..
        } = &replayed.process_intents["call-1"]
        else {
            panic!("replay must restore the original operation identity");
        };
        assert_eq!(intent.call_id, "call-1");
        assert_eq!(receipt, "receipt-call-1");
        assert_eq!(replayed.events.len(), 1);
        let mut conflict = event.clone();
        if let Event::ProcessIntentEvidence { phase, .. } = &mut conflict {
            *phase = "reopened".into();
        }
        assert_eq!(
            journal.append(&conflict, 0),
            Err(Error::IdempotencyConflict)
        );
        remove_journal(&journal);
    }

    #[test]
    fn process_intent_evidence_is_revision_bound_and_provenance_validated() {
        let mut state = State::default();
        let mut stale = process_intent_event("call-stale");
        if let Event::ProcessIntentEvidence { revision, .. } = &mut stale {
            *revision = 1;
        }
        assert_eq!(state.apply(stale, 0), Err(Error::StaleRevision));
        let mut malformed = process_intent_event("call-invalid");
        if let Event::ProcessIntentEvidence { phase, .. } = &mut malformed {
            phase.clear();
        }
        assert_eq!(state.apply(malformed, 0), Err(Error::InvalidAddress));
    }

    #[test]
    fn v1_record_replays_and_v2_decision_time_is_hash_authenticated() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let preview = Event::Preview {
            task: task_key("legacy-v1"),
            revision: 0,
            paths: vec!["src".into()],
        };
        let legacy = JournalRecord {
            schema: RECORD_SCHEMA_V1.into(),
            seq: 1,
            prev_hash: None,
            hash: record_hash(RECORD_SCHEMA_V1, 1, &None, &preview).unwrap(),
            event: preview,
            decision_time: None,
        };
        let mut bytes = canonical_json(&legacy).unwrap();
        bytes.push(b'\n');
        std::fs::write(&path, &bytes).unwrap();
        #[cfg(unix)]
        std::fs::set_permissions(&path, std::os::unix::fs::PermissionsExt::from_mode(0o600))
            .unwrap();
        assert_eq!(journal.replay().unwrap().events, vec![legacy.event]);

        let claim = Event::Claim {
            task: task_key("legacy-v1"),
            revision: 0,
            owner: "worker".into(),
            generation: 1,
            expires_at: 20,
        };
        let receipt = journal.append(&claim, 7).unwrap();
        assert_eq!(receipt.seq, 2);
        let appended = std::fs::read(&path).unwrap();
        let second: JournalRecord = serde_json::from_slice(
            appended[..appended.len() - 1]
                .split(|byte| *byte == b'\n')
                .nth(1)
                .unwrap(),
        )
        .unwrap();
        assert_eq!(second.schema, RECORD_SCHEMA_V2);
        assert_eq!(second.decision_time, Some(7));
        assert_eq!(
            journal.replay().unwrap().claims[&task_key("legacy-v1")].expires_at,
            20
        );

        let mut tampered: serde_json::Value = serde_json::from_slice(
            appended[..appended.len() - 1]
                .split(|byte| *byte == b'\n')
                .nth(1)
                .unwrap(),
        )
        .unwrap();
        tampered["decision_time"] = 6.into();
        let mut rewritten =
            appended[..appended.iter().rposition(|byte| *byte == b'\n').unwrap() + 1].to_vec();
        rewritten.extend(canonical_json(&tampered).unwrap());
        rewritten.push(b'\n');
        std::fs::write(&path, rewritten).unwrap();
        assert_eq!(journal.replay(), Err(Error::CorruptJournal));
        remove_journal(&journal);
    }

    #[test]
    fn backdated_resume_preserves_pause_across_reopen() {
        let journal = FileJournal::new(journal_path());
        let pause = clock_control(CoordinatorAction::Pause, 0);
        let resume = clock_control(CoordinatorAction::Resume, 1);
        journal.append(&pause, 20).unwrap();
        let bytes = std::fs::read(journal.path()).unwrap();
        let reopened = FileJournal::new(journal.path());
        assert_eq!(reopened.append(&resume, 19), Err(Error::Fenced));
        assert_eq!(std::fs::read(journal.path()).unwrap(), bytes);
        let state = reopened.replay().unwrap();
        assert_eq!(
            state.coordinator[&task_key("a")].status,
            CoordinatorStatus::Paused
        );
        let first = reopened.append(&resume, 20).unwrap();
        let retry = reopened.append(&resume, 19).unwrap();
        assert!(retry.duplicate);
        assert_eq!(first.record_hash, retry.record_hash);
        reopened
            .append(&clock_control(CoordinatorAction::Pause, 2), 1)
            .unwrap();
        assert_eq!(
            reopened.append(&clock_control(CoordinatorAction::Resume, 3), 2),
            Err(Error::Fenced)
        );
        reopened
            .append(&clock_control(CoordinatorAction::Revoke, 3), 1)
            .unwrap();
        assert_eq!(
            reopened.replay().unwrap().coordinator[&task_key("a")].status,
            CoordinatorStatus::Revoked
        );
        remove_journal(&journal);
    }

    fn clock_control(action: CoordinatorAction, epoch: u64) -> Event {
        let task = task_key("a");
        Event::CoordinatorControl {
            address: serde_json::from_str(&task).unwrap(),
            task,
            snapshot_digest: "snapshot".into(),
            source_revisions: BTreeMap::from([("source".into(), "rev".into())]),
            expected_revision: 0,
            expected_epoch: epoch,
            epoch: epoch + 1,
            directive: (action == CoordinatorAction::Steer).then(|| "verify only".into()),
            action,
            approval_ref: "fixture:control".into(),
            idempotency: format!("control-{epoch}"),
            receipt: format!("receipt-{epoch}"),
        }
    }

    #[test]
    fn backdated_steer_preserves_directive_and_epoch() {
        let mut state = seeded();
        state
            .apply(clock_control(CoordinatorAction::Pause, 0), 20)
            .unwrap();
        let before = state.clone();
        let steer = clock_control(CoordinatorAction::Steer, 1);
        assert_eq!(state.apply(steer.clone(), 19), Err(Error::Fenced));
        assert_eq!(state, before);
        state.apply(steer, 21).unwrap();
        let current = &state.coordinator[&task_key("a")];
        assert_eq!(current.epoch, 2);
        assert_eq!(current.directive.as_deref(), Some("verify only"));
    }

    #[test]
    fn control_rejects_empty_address_components() {
        for invalid in ["", " ", "a\nb", "trailing "] {
            let mut state = State::default();
            let mut event = clock_control(CoordinatorAction::Pause, 0);
            if let Event::CoordinatorControl { task, address, .. } = &mut event {
                address.project_id = invalid.into();
                *task = address.journal_key();
            }
            assert_eq!(state.apply(event, 1), Err(Error::InvalidAddress));
            assert_eq!(state, State::default());
        }
    }

    #[test]
    fn expired_commit_cannot_revive_after_overlapping_handoff() {
        let mut state = seeded();
        let old = task_key("a");
        let new = task_key("b");
        state.claim(&old, 0, "a", 1, 10, 1).unwrap();
        state.claim(&new, 0, "b", 1, 20, 10).unwrap();
        let before = state.clone();
        assert_eq!(
            state.commit(&old, 0, 1, "late", "old", 9),
            Err(Error::Fenced)
        );
        assert_eq!(state, before);
        state.commit(&new, 0, 1, "new", "ok", 11).unwrap();
        assert_eq!(state.commit(&new, 0, 1, "new", "ok", 7).unwrap(), "ok");
        assert_eq!(state.revisions[&new], 1);
    }

    #[test]
    fn replay_retains_claim_time_across_clock_regression() {
        let journal = FileJournal::new(journal_path());
        let mut state = seeded();
        for event in &state.events {
            journal.append(event, 0).unwrap();
        }
        let task = task_key("a");
        let claim = state.claim(&task, 0, "a", 1, 30, 20).unwrap();
        journal.append(&claim, 20).unwrap();
        let commit = Event::Commit {
            task,
            revision: 0,
            generation: 1,
            idempotency: "request".into(),
            receipt: "receipt".into(),
        };
        let before = std::fs::read(journal.path()).unwrap();
        let reopened = FileJournal::new(journal.path());
        assert_eq!(reopened.append(&commit, 19), Err(Error::Fenced));
        assert_eq!(std::fs::read(journal.path()).unwrap(), before);
        let first = reopened.append(&commit, 20).unwrap();
        let retry = reopened.append(&commit, 19).unwrap();
        assert!(retry.duplicate);
        assert_eq!(first.record_hash, retry.record_hash);
        assert_eq!(reopened.replay().unwrap().events.len(), 4);
        remove_journal(&journal);
    }

    #[test]
    fn backdated_claim_cannot_start_already_expired() {
        let mut state = seeded();
        let task = task_key("a");
        state.claim(&task, 0, "a", 1, 30, 20).unwrap();
        state.cancel(&task, 1).unwrap();
        let before = state.clone();
        assert_eq!(state.claim(&task, 0, "b", 2, 15, 10), Err(Error::Fenced));
        assert_eq!(state, before);
        state.claim(&task, 0, "b", 2, 40, 21).unwrap();
    }

    #[test]
    fn legacy_unknown_scope_blocks_new_claim_until_expiry() {
        let journal = legacy_unpreviewed();
        let task = task_key("next");
        let mut state = journal.replay().unwrap();
        let preview = state.preview(&task, 0, vec!["src".into()]).unwrap();
        journal.append(&preview, 1).unwrap();
        let bytes = std::fs::read(journal.path()).unwrap();
        assert_eq!(state.claim(&task, 0, "w", 1, 20, 2), Err(Error::Claimed));
        let claim = state.claim(&task, 0, "w", 1, 20, 10).unwrap();
        assert_eq!(journal.append(&claim, 2), Err(Error::Claimed));
        assert_eq!(std::fs::read(journal.path()).unwrap(), bytes);
        journal.append(&claim, 10).unwrap();
        assert_eq!(journal.replay().unwrap().events, state.events);
        remove_journal(&journal);
    }

    fn legacy_unpreviewed() -> FileJournal {
        let path = journal_path();
        let event = Event::Claim {
            task: task_key("legacy"),
            revision: 0,
            owner: "old".into(),
            generation: 1,
            expires_at: 10,
        };
        let record = JournalRecord {
            schema: RECORD_SCHEMA_V1.into(),
            seq: 1,
            prev_hash: None,
            hash: record_hash(RECORD_SCHEMA_V1, 1, &None, &event).unwrap(),
            event,
            decision_time: None,
        };
        let mut bytes = canonical_json(&record).unwrap();
        bytes.push(b'\n');
        std::fs::write(&path, bytes).unwrap();
        #[cfg(unix)]
        std::fs::set_permissions(&path, std::os::unix::fs::PermissionsExt::from_mode(0o600))
            .unwrap();
        FileJournal::new(path)
    }

    #[test]
    fn legacy_unknown_scope_blocks_qualified_claim() {
        let journal = legacy_unpreviewed();
        let task = task_key("next");
        let claim = Event::QualifiedClaim {
            address: serde_json::from_str(&task).unwrap(),
            task,
            snapshot_digest: "snapshot".into(),
            source_revisions: BTreeMap::from([("source".into(), "r1".into())]),
            revision: 0,
            paths: vec!["src".into()],
            owner: "new".into(),
            generation: 1,
            expires_at: 20,
            idempotency: "new-claim".into(),
            receipt: "new-receipt".into(),
            admission: None,
        };
        assert_eq!(journal.append(&claim, 2), Err(Error::Claimed));
        let cancel = Event::Cancel {
            task: task_key("legacy"),
            generation: 1,
        };
        journal.append(&cancel, 3).unwrap();
        journal.append(&claim, 4).unwrap();
        assert_eq!(journal.replay().unwrap().events.len(), 3);
        remove_journal(&journal);
    }

    #[test]
    fn legacy_unpreviewed_commit_fails_without_mutation() {
        let journal = legacy_unpreviewed();
        let mut state = journal.replay().unwrap();
        let before = state.clone();
        let bytes = std::fs::read(journal.path()).unwrap();
        let commit = Event::Commit {
            task: task_key("legacy"),
            revision: 0,
            generation: 1,
            idempotency: "commit".into(),
            receipt: "receipt".into(),
        };
        assert_eq!(state.apply(commit.clone(), 2), Err(Error::UnknownTask));
        assert_eq!(state, before);
        assert_eq!(journal.append(&commit, 2), Err(Error::UnknownTask));
        assert_eq!(std::fs::read(journal.path()).unwrap(), bytes);
        remove_journal(&journal);
    }

    #[test]
    fn claim_requires_stable_preview_and_replays_expired_handoff() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let task_a = task_key("claim-a");
        let task_b = task_key("claim-b");
        let claim_a = Event::Claim {
            task: task_a.clone(),
            revision: 0,
            owner: "worker-a".into(),
            generation: 1,
            expires_at: 10,
        };
        assert_eq!(journal.append(&claim_a, 2), Err(Error::UnknownTask));
        journal
            .append(
                &Event::Preview {
                    task: task_a.clone(),
                    revision: 0,
                    paths: vec!["src".into()],
                },
                1,
            )
            .unwrap();
        journal
            .append(
                &Event::Preview {
                    task: task_b.clone(),
                    revision: 0,
                    paths: vec!["src/lib.rs".into()],
                },
                1,
            )
            .unwrap();
        journal.append(&claim_a, 2).unwrap();
        let takeover = Event::Claim {
            task: task_a.clone(),
            revision: 0,
            owner: "worker-b".into(),
            generation: 2,
            expires_at: 20,
        };
        assert_eq!(journal.append(&takeover, 3), Err(Error::Claimed));
        let changed_preview = Event::Preview {
            task: task_a.clone(),
            revision: 0,
            paths: vec!["elsewhere".into()],
        };
        assert_eq!(journal.append(&changed_preview, 4), Err(Error::Claimed));
        let claim_b = Event::Claim {
            task: task_b,
            revision: 0,
            owner: "worker-c".into(),
            generation: 1,
            expires_at: 20,
        };
        assert_eq!(journal.append(&claim_b, 5), Err(Error::Claimed));
        journal.append(&claim_b, 11).unwrap();
        let replayed = journal.replay().unwrap();
        assert_eq!(replayed.claims[&task_a].expires_at, 10);
        assert_eq!(replayed.claims[&task_key("claim-b")].expires_at, 20);
        assert_eq!(replayed.paths[&task_a], vec!["src"]);
        remove_journal(&journal);
    }

    #[test]
    fn b3_public_contract_fixture_matches_exposed_types_and_invariants() {
        let fixture: serde_json::Value =
            serde_json::from_str(include_str!("../fixtures/b3-public-contract.v1.json")).unwrap();
        assert_eq!(
            fixture["schema"],
            "ozagia.project-task-journal.b3-public-contract.v1"
        );
        let address: TaskAddress =
            serde_json::from_value(fixture["task_address"]["example"].clone()).unwrap();
        assert_eq!(
            address.journal_key(),
            fixture["task_address"]["journal_key"].as_str().unwrap()
        );
        let revisions: SourceRevisionVector =
            serde_json::from_value(fixture["source_revision_vector"]["example"].clone()).unwrap();
        assert_eq!(revisions.len(), 2);
        let preview: import_preview::ImportPreview =
            serde_json::from_value(fixture["import_preview"]["example"].clone()).unwrap();
        let pinned_preview: import_preview::ImportPreview =
            serde_json::from_str(include_str!("../fixtures/import-preview.v1.json")).unwrap();
        assert_eq!(preview, pinned_preview);
        assert_eq!(preview.schema, import_preview::SCHEMA);
        assert_eq!(preview.rows.len(), 3);
        assert_eq!(preview.source_revisions, preview.rows[0].source_revisions);
        assert_eq!(
            fixture["atomic_claim"]["preview_and_claim_same_event"],
            true
        );
        assert_eq!(
            fixture["atomic_claim"]["prior_preview_record_required"],
            false
        );
        assert!(fixture["atomic_claim"]["event_fields"]
            .as_array()
            .unwrap()
            .iter()
            .any(|field| field == "SourceRevisionVector"));
        assert_eq!(
            fixture["atomic_claim"]["exact_retry"]["same_idempotency_different_event"],
            "idempotency_conflict"
        );
        assert_eq!(
            fixture["allocation_preview"]["schema"],
            allocation_preview::ALLOCATION_PREVIEW_SCHEMA
        );
        assert_eq!(fixture["allocation_preview"]["durable_reservation"], false);
        assert_eq!(fixture["allocation_preview"]["graph_write"], false);
        assert_eq!(
            fixture["allocation_preview"]["selection_meaning"],
            "queue_order_preview_not_impact_or_contribution_rank"
        );
        assert_eq!(
            fixture["allocation_preview"]["alternative_cost"],
            "not_compared_here"
        );
        assert_eq!(
            fixture["b4_replay_boundary"]
                ["lost_acknowledgement_separate_from_missing_recipient_effect"],
            true
        );
        assert_eq!(
            fixture["atomic_claim"]["higher_generation_displaces_live_claim"],
            false
        );
        assert_eq!(
            fixture["restart_and_receipts"]["decision_time_in_hash_chain"],
            true
        );
        assert_eq!(fixture["consumer_boundary"]["production_authority"], false);
    }

    #[test]
    fn qualified_adapter_binds_atomic_claim_with_receipt_and_provenance() {
        let fixture: serde_json::Value =
            serde_json::from_str(include_str!("../fixtures/qualified-candidate.v1.json")).unwrap();
        let queue = &fixture["queue"];
        for case in fixture["cases"].as_array().unwrap() {
            let address: TaskAddress = serde_json::from_value(case["address"].clone()).unwrap();
            let revisions: SourceRevisionVector =
                serde_json::from_value(case["source_revisions"].clone()).unwrap();
            let result = qualified_adapter::qualify_candidate(
                queue,
                case["expected_snapshot_digest"].as_str().unwrap(),
                address.clone(),
                revisions,
                case["expected_revision"].as_u64().unwrap(),
            );
            if case["expected"] == "qualified" {
                let qualified = result.unwrap();
                assert_eq!(qualified.address, address);
                assert_eq!(qualified.snapshot_digest, queue["snapshot_digest"]);
                assert_eq!(qualified.expected_revision, 0);
                let preview = qualified.preview_event(vec!["src/lib.rs".into()]);
                let claim = qualified.claim_event(
                    vec!["src/lib.rs".into()],
                    "worker-1",
                    7,
                    100,
                    "claim-request-1",
                    "claim-receipt-1",
                );
                assert!(matches!(preview, Event::Preview { revision: 0, .. }));
                let journal = FileJournal::new(journal_path());
                let first = journal.append(&claim, 5).unwrap();
                assert_eq!(first.receipt_id.as_deref(), Some("claim-receipt-1"));
                let retry = journal.append(&claim, 9).unwrap();
                assert!(retry.duplicate);
                assert_eq!(retry.seq, first.seq);
                assert_eq!(retry.record_hash, first.record_hash);
                let mut conflict = claim.clone();
                if let Event::QualifiedClaim { receipt, .. } = &mut conflict {
                    *receipt = "different-receipt".into();
                }
                assert_eq!(
                    journal.append(&conflict, 9),
                    Err(Error::IdempotencyConflict)
                );
                let second_address = TaskAddress {
                    portfolio_id: "ozma".into(),
                    project_id: "sdk".into(),
                    plan_id: "bootstrap".into(),
                    task_id: "B".into(),
                };
                let second = qualified_adapter::qualify_candidate(
                    queue,
                    queue["snapshot_digest"].as_str().unwrap(),
                    second_address,
                    serde_json::from_value(case["source_revisions"].clone()).unwrap(),
                    0,
                )
                .unwrap();
                assert_eq!(
                    journal.append(
                        &second.claim_event(
                            vec!["src/lib.rs".into()],
                            "worker-2",
                            1,
                            50,
                            "claim-request-2",
                            "claim-receipt-2",
                        ),
                        9,
                    ),
                    Err(Error::Claimed)
                );
                let replayed = journal.replay().unwrap();
                assert_eq!(replayed.paths[&address.journal_key()], vec!["src/lib.rs"]);
                assert_eq!(replayed.claims[&address.journal_key()].generation, 7);
                assert_eq!(replayed.receipts["claim-request-1"], "claim-receipt-1");
                assert!(matches!(
                    replayed.events.last().unwrap(),
                    Event::QualifiedClaim {
                        snapshot_digest,
                        source_revisions,
                        ..
                    } if snapshot_digest == "sha256:b3-fixture-snapshot-01" && source_revisions.len() == 2
                ));
                remove_journal(&journal);
                let Event::QualifiedClaim {
                    revision,
                    generation,
                    snapshot_digest,
                    source_revisions,
                    ..
                } = claim
                else {
                    panic!("qualified candidate did not produce a qualified claim")
                };
                assert_eq!(revision, 0);
                assert_eq!(generation, 7);
                assert_eq!(snapshot_digest, "sha256:b3-fixture-snapshot-01");
                assert_eq!(source_revisions.len(), 2);
            } else {
                let expected = match case["expected"].as_str().unwrap() {
                    "snapshot_mismatch" => qualified_adapter::QualificationError::SnapshotMismatch,
                    "ambiguous" => qualified_adapter::QualificationError::AmbiguousTask,
                    "out_of_scope" => qualified_adapter::QualificationError::OutOfScope,
                    "not_eligible" => qualified_adapter::QualificationError::NotEligible,
                    other => panic!("unknown fixture result: {other}"),
                };
                assert_eq!(result.unwrap_err(), expected);
            }
        }
    }

    #[test]
    fn qualified_adapter_requires_exact_b1_qualified_id_and_current_revision() {
        let fixture: serde_json::Value =
            serde_json::from_str(include_str!("../fixtures/qualified-candidate.v1.json")).unwrap();
        let case = &fixture["cases"][0];
        let address: TaskAddress = serde_json::from_value(case["address"].clone()).unwrap();
        let revisions: SourceRevisionVector =
            serde_json::from_value(case["source_revisions"].clone()).unwrap();
        let snapshot = case["expected_snapshot_digest"].as_str().unwrap();

        let mut stale = fixture["queue"].clone();
        stale["candidates"][0]["source_revision_state"] = "stale".into();
        assert_eq!(
            qualified_adapter::qualify_candidate(
                &stale,
                snapshot,
                address.clone(),
                revisions.clone(),
                0,
            ),
            Err(qualified_adapter::QualificationError::NotEligible)
        );

        let mut malformed = fixture["queue"].clone();
        malformed["candidates"][0]
            .as_object_mut()
            .unwrap()
            .remove("source_revision_state");
        assert_eq!(
            qualified_adapter::qualify_candidate(
                &malformed,
                snapshot,
                address.clone(),
                revisions.clone(),
                0,
            ),
            Err(qualified_adapter::QualificationError::InvalidQueue)
        );

        let mut ambiguous_delimiter = address;
        ambiguous_delimiter.project_id = "sdk:shadow".into();
        assert_eq!(
            qualified_adapter::qualify_candidate(
                &fixture["queue"],
                snapshot,
                ambiguous_delimiter,
                revisions,
                0,
            ),
            Err(qualified_adapter::QualificationError::InvalidAddress)
        );
    }

    fn seeded() -> State {
        let mut s = State::default();
        s.preview(&task_key("a"), 0, vec!["src/shared".into()])
            .unwrap();
        s.preview(&task_key("b"), 0, vec!["src/shared/file.rs".into()])
            .unwrap();
        s
    }
    #[test]
    fn expected_revision_preview_competing_overlap_and_expiry() {
        let mut s = seeded();
        assert_eq!(
            s.preview(&task_key("a"), 7, vec![]),
            Err(Error::StaleRevision)
        );
        s.claim(&task_key("a"), 0, "w1", 1, 10, 1).unwrap();
        assert_eq!(
            s.claim(&task_key("b"), 0, "w2", 1, 10, 1),
            Err(Error::Claimed)
        );
        assert!(s.claim(&task_key("b"), 0, "w2", 1, 20, 10).is_ok());
    }

    #[test]
    fn path_claims_reject_traversal_aliases_and_casefold_overlaps() {
        for invalid in [
            "",
            "/etc/passwd",
            "../secret",
            "src/../secret",
            "src//file.rs",
            "src/./file.rs",
            r"src\file.rs",
            "C:/secret",
            "src/file.rs:stream",
            "src/question?.rs",
            "src/quote\".rs",
            "src/pipe|name.rs",
            "src/control\u{0001}name.rs",
            "src/trailing.",
            "src/trailing ",
            "src/CON.txt",
            "src/LPT1.log",
        ] {
            assert_eq!(
                canonical_repo_path(invalid),
                Err(Error::InvalidPath),
                "{invalid:?}"
            );
        }

        let mut state = State::default();
        state
            .preview(&task_key("upper"), 0, vec!["src/Shared".into()])
            .unwrap();
        state
            .preview(&task_key("lower"), 0, vec!["src/shared/leaf.rs".into()])
            .unwrap();
        state
            .claim(&task_key("upper"), 0, "worktree-a", 1, 10, 1)
            .unwrap();
        assert_eq!(
            state.claim(&task_key("lower"), 0, "worktree-b", 1, 10, 1),
            Err(Error::Claimed)
        );
    }
    #[test]
    fn commit_retry_binds_task_revision_and_generation() {
        let mut state = seeded();
        let task = task_key("a");
        state.claim(&task, 0, "w", 1, 10, 1).unwrap();
        state.commit(&task, 0, 1, "key", "receipt", 2).unwrap();
        let before = state.clone();
        let path = journal_path();
        let journal = FileJournal::new(&path);
        for event in &state.events {
            journal.append(event, 2).unwrap();
        }
        let mut reopened = FileJournal::new(&path).replay().unwrap();
        let recovered = reopened.clone();
        let bytes = std::fs::read(&path).unwrap();
        for (target, revision, generation) in [
            (task_key("b"), 0, 1),
            (task.clone(), 1, 1),
            (task.clone(), 0, 2),
        ] {
            assert_eq!(
                state.commit(&target, revision, generation, "key", "receipt", 3),
                Err(Error::IdempotencyConflict)
            );
            assert_eq!(state, before);
            let changed = Event::Commit {
                task: target,
                revision,
                generation,
                idempotency: "key".into(),
                receipt: "receipt".into(),
            };
            assert_eq!(
                reopened.apply(changed.clone(), 3),
                Err(Error::IdempotencyConflict)
            );
            assert_eq!(journal.append(&changed, 3), Err(Error::IdempotencyConflict));
            assert_eq!(reopened, recovered);
        }
        assert_eq!(
            state.commit(&task, 0, 1, "key", "receipt", 11).unwrap(),
            "receipt"
        );
        assert_eq!(state, before);
        let original = state.events.last().unwrap();
        reopened.apply(original.clone(), 11).unwrap();
        assert_eq!(reopened, recovered);
        assert!(journal.append(original, 11).unwrap().duplicate);
        assert_eq!(std::fs::read(&path).unwrap(), bytes);
        remove_journal(&journal);
    }

    #[test]
    fn state_rejects_cross_kind_receipt_reuse() {
        let mut state = seeded();
        let task = task_key("a");
        state.claim(&task, 0, "w", 1, 10, 1).unwrap();
        state.apply(process_intent_event("shared"), 2).unwrap();
        let before = state.clone();
        assert_eq!(
            state.commit(&task, 0, 1, "shared", "receipt-shared", 3),
            Err(Error::IdempotencyConflict)
        );
        assert_eq!(state, before);
        state
            .commit(&task, 0, 1, "other", "receipt-other", 3)
            .unwrap();
        let before = state.clone();
        assert_eq!(
            state.apply(process_intent_event("other"), 4),
            Err(Error::IdempotencyConflict)
        );
        assert_eq!(state, before);
    }

    #[test]
    fn import_retry_cannot_alias_another_address() {
        let mut state = State::default();
        let import = |state: &mut State, id: &str| {
            let task = task_key(id);
            state.import_once(
                &task,
                serde_json::from_str(&task).unwrap(),
                BTreeMap::from([("source".into(), "r1".into())]),
                0,
                "import",
                "event",
                "route",
                None,
                "review",
                "claimed",
                vec![],
                "receipt",
            )
        };
        import(&mut state, "a").unwrap();
        let before = state.clone();
        assert_eq!(import(&mut state, "b"), Err(Error::IdempotencyConflict));
        assert_eq!(import(&mut state, "a").unwrap(), "receipt");
        assert_eq!(state, before);
    }

    #[test]
    fn lost_reply_duplicate_receipt_and_conflicting_retry() {
        let mut s = seeded();
        s.claim(&task_key("a"), 0, "w", 1, 10, 1).unwrap();
        assert_eq!(s.commit(&task_key("a"), 0, 1, "k", "r", 2).unwrap(), "r");
        assert_eq!(s.commit(&task_key("a"), 0, 1, "k", "r", 2).unwrap(), "r");
        assert_eq!(
            s.commit(&task_key("a"), 0, 1, "k", "other", 2),
            Err(Error::IdempotencyConflict)
        );
    }

    #[test]
    fn post_append_sync_failure_replays_and_returns_original_receipt_on_retry() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let task = task_key("sync-recovery");
        journal
            .append(
                &Event::Preview {
                    task: task.clone(),
                    revision: 0,
                    paths: vec![],
                },
                0,
            )
            .unwrap();
        journal
            .append(
                &Event::Claim {
                    task: task.clone(),
                    revision: 0,
                    owner: "worker".into(),
                    generation: 1,
                    expires_at: 100,
                },
                1,
            )
            .unwrap();
        let event = Event::Commit {
            task,
            revision: 0,
            generation: 1,
            idempotency: "sync-recovery-event".into(),
            receipt: "sync-recovery-receipt".into(),
        };
        assert!(matches!(
            journal.append_with_parent_sync(&event, 2, |_| {
                Err(Error::CommitUncertain(
                    "injected parent sync failure".into(),
                ))
            }),
            Err(Error::CommitUncertain(_))
        ));
        let replayed = journal.replay().unwrap();
        assert_eq!(replayed.events.last(), Some(&event));
        let receipt = journal.append(&event, 2).unwrap();
        assert!(receipt.duplicate);
        assert_eq!(receipt.receipt_id.as_deref(), Some("sync-recovery-receipt"));
        remove_journal(&journal);
    }
    #[test]
    fn cancellation_expiry_and_fencing_survive_replay() {
        let mut s = seeded();
        s.claim(&task_key("a"), 0, "w", 2, 5, 1).unwrap();
        let mut replayed = State::replay(&s.events).unwrap();
        assert_eq!(
            replayed.commit(&task_key("a"), 0, 1, "k", "r", 2),
            Err(Error::Fenced)
        );
        assert_eq!(
            replayed.commit(&task_key("a"), 0, 2, "k", "r", 5),
            Err(Error::Expired)
        );
        let mut cancelled = replayed;
        cancelled.cancel(&task_key("a"), 2).unwrap();
        assert_eq!(
            cancelled.commit(&task_key("a"), 0, 2, "k", "r", 3),
            Err(Error::Cancelled)
        );
    }
    #[test]
    fn crash_replay_reconstructs_single_receipt_and_revision() {
        let mut s = seeded();
        s.claim(&task_key("a"), 0, "w", 1, 10, 1).unwrap();
        s.commit(&task_key("a"), 0, 1, "k", "receipt-1", 2).unwrap();
        let replayed = State::replay(&s.events).unwrap();
        assert_eq!(replayed.revisions[&task_key("a")], 1);
        assert_eq!(replayed.receipts["k"], "receipt-1");
        assert_eq!(
            replayed
                .events
                .iter()
                .filter(|e| matches!(e, Event::Commit { .. }))
                .count(),
            1
        );
    }

    #[test]
    fn disposable_file_journal_replays_after_restart_and_truncates_torn_tail() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let mut s = State::default();
        let task = task_key("task");
        let preview = s.preview(&task, 0, vec!["src/main.rs".into()]).unwrap();
        journal.append(&preview, 0).unwrap();
        let claim = s.claim(&task, 0, "worker", 1, 100, 1).unwrap();
        journal.append(&claim, 1).unwrap();
        s.commit(&task, 0, 1, "event-1", "receipt-1", 2).unwrap();
        let commit = s.events.last().unwrap().clone();
        let committed = journal.append(&commit, 2).unwrap();
        let retried = journal.append(&commit, 2).unwrap(); // lost reply, same event ID
        assert!(!committed.duplicate);
        assert!(retried.duplicate);
        assert_eq!(committed.seq, retried.seq);
        assert_eq!(committed.record_hash, retried.record_hash);
        assert_eq!(retried.receipt_id.as_deref(), Some("receipt-1"));

        let mut file = OpenOptions::new().append(true).open(&path).unwrap();
        file.write_all(br#"{"kind":"commit"}"#).unwrap();
        file.sync_all().unwrap();
        drop(file);

        let restarted = FileJournal::new(&path).replay().unwrap();
        assert_eq!(restarted.revisions[&task], 1);
        assert_eq!(restarted.receipts["event-1"], "receipt-1");
        assert_eq!(restarted.events.len(), 3);
        let persisted = std::fs::read(&path).unwrap();
        assert!(persisted.ends_with(b"\n"));
        assert!(!persisted.windows(17).any(|w| w == br#"{"kind":"commit"}"#));
        remove_journal(&journal);
    }

    #[test]
    fn rejects_unbound_record_fields_before_replay_or_retry() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let event = process_intent_event("retry-check");
        journal.append(&event, 0).unwrap();
        let original = std::fs::read(&path).unwrap();
        for field in ["extra", "missing", "event"] {
            let mut row: serde_json::Value = serde_json::from_slice(&original).unwrap();
            match field {
                "extra" => row["approval"] = true.into(),
                "missing" => {
                    row.as_object_mut().unwrap().remove("prev_hash");
                }
                _ => row["event"]["approval"] = true.into(),
            }
            let mut bytes = canonical_json(&row).unwrap();
            bytes.push(b'\n');
            std::fs::write(&path, &bytes).unwrap();
            assert!(audit_reader::read_bytes(&bytes).is_err());
            assert_eq!(journal.replay(), Err(Error::CorruptJournal));
            assert_eq!(journal.append(&event, 1), Err(Error::CorruptJournal));
            assert_eq!(std::fs::read(&path).unwrap(), bytes);
        }
        remove_journal(&journal);
    }

    #[test]
    fn rejects_ambiguous_complete_lines_without_tail_repair() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let event = process_intent_event("tail-check");
        journal.append(&event, 0).unwrap();
        let original = std::fs::read(&path).unwrap();
        for prefix in [b"\n", b" "] {
            let bytes = [prefix.as_slice(), &original, b"{torn"].concat();
            std::fs::write(&path, &bytes).unwrap();
            assert!(audit_reader::read_bytes(&bytes).is_err());
            assert_eq!(journal.replay(), Err(Error::CorruptJournal));
            assert_eq!(journal.append(&event, 1), Err(Error::CorruptJournal));
            assert_eq!(std::fs::read(&path).unwrap(), bytes);
        }
        remove_journal(&journal);
    }

    #[test]
    fn rejects_empty_receipt_identity_before_append() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let task = task_key("identity");
        let mut state = State::default();
        let preview = state.preview(&task, 0, vec![]).unwrap();
        journal.append(&preview, 0).unwrap();
        let claim = state.claim(&task, 0, "worker", 1, 100, 1).unwrap();
        journal.append(&claim, 1).unwrap();
        let original = std::fs::read(&path).unwrap();
        for (idempotency, receipt) in [("", "receipt"), ("request", "")] {
            let event = Event::Commit {
                task: task.clone(),
                revision: 0,
                generation: 1,
                idempotency: idempotency.into(),
                receipt: receipt.into(),
            };
            assert!(journal.append(&event, 2).is_err());
            assert_eq!(std::fs::read(&path).unwrap(), original);
        }
        remove_journal(&journal);
    }

    #[test]
    fn disposable_file_journal_rejects_interior_corruption() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        journal
            .append(
                &Event::Preview {
                    task: task_key("corrupt"),
                    revision: 0,
                    paths: vec![],
                },
                0,
            )
            .unwrap();
        std::fs::write(&path, b"not-json\n\n").unwrap();
        assert_eq!(journal.replay(), Err(Error::CorruptJournal));
        remove_journal(&journal);
    }

    #[test]
    fn journal_rejects_oversized_records_before_append_or_replay() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let event = Event::Preview {
            task: task_key("oversized"),
            revision: 0,
            paths: vec![format!("src/{}", "a".repeat(MAX_RECORD_BYTES))],
        };
        assert_eq!(journal.append(&event, 0), Err(Error::BoundsExceeded));
        assert!(!path.exists());
        remove_journal(&journal);

        let path = journal_path();
        let journal = FileJournal::new(&path);
        journal
            .append(
                &Event::Preview {
                    task: task_key("oversized-record"),
                    revision: 0,
                    paths: vec![],
                },
                0,
            )
            .unwrap();
        let mut file = OpenOptions::new().append(true).open(&path).unwrap();
        file.write_all(&vec![b'x'; MAX_RECORD_BYTES + 1]).unwrap();
        file.write_all(b"\n").unwrap();
        file.sync_all().unwrap();
        assert_eq!(journal.replay(), Err(Error::BoundsExceeded));
        remove_journal(&journal);
    }

    #[test]
    fn journal_replay_bounds_total_bytes_before_reading_entire_file() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        journal
            .append(
                &Event::Preview {
                    task: task_key("oversized-journal"),
                    revision: 0,
                    paths: vec![],
                },
                0,
            )
            .unwrap();
        OpenOptions::new()
            .write(true)
            .open(&path)
            .unwrap()
            .set_len(MAX_JOURNAL_BYTES + 1)
            .unwrap();
        assert_eq!(journal.replay(), Err(Error::BoundsExceeded));
        remove_journal(&journal);
    }

    #[cfg(unix)]
    #[test]
    fn journal_and_lock_final_symlinks_are_rejected_without_touching_targets() {
        use std::os::unix::fs::symlink;
        let directory = journal_path().parent().unwrap().to_path_buf();
        let target = directory.join(format!("ozagia-journal-sentinel-{}", std::process::id()));
        std::fs::write(&target, b"leave this file untouched").unwrap();

        let journal_path =
            directory.join(format!("ozagia-journal-link-{}.jsonl", std::process::id()));
        let journal = FileJournal::new(&journal_path);
        symlink(&target, journal.lock_path()).unwrap();
        assert!(journal
            .append(
                &Event::Preview {
                    task: task_key("link"),
                    revision: 0,
                    paths: vec![]
                },
                0
            )
            .is_err());
        assert_eq!(
            std::fs::read(&target).unwrap(),
            b"leave this file untouched"
        );
        std::fs::remove_file(journal.lock_path()).unwrap();

        symlink(&target, &journal_path).unwrap();
        assert!(journal.replay().is_err());
        assert!(journal
            .append(
                &Event::Preview {
                    task: task_key("link"),
                    revision: 0,
                    paths: vec![]
                },
                0
            )
            .is_err());
        assert_eq!(
            std::fs::read(&target).unwrap(),
            b"leave this file untouched"
        );
        std::fs::remove_file(&journal_path).unwrap();
        let _ = std::fs::remove_file(journal.lock_path());
        std::fs::remove_file(target).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn symlinked_parent_directory_is_rejected_without_creating_journal() {
        use std::os::unix::fs::symlink;
        let directory = journal_path().parent().unwrap().to_path_buf();
        let link = directory.join(format!("ozagia-parent-link-{}", std::process::id()));
        symlink(&directory, &link).unwrap();
        let target = link.join("must-not-exist.jsonl");
        let journal = FileJournal::new(&target);
        assert!(journal.replay().is_err());
        assert!(!directory.join("must-not-exist.jsonl").exists());
        std::fs::remove_file(link).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn symlinked_ancestor_directory_is_rejected_without_creating_journal() {
        use std::os::unix::fs::symlink;
        let base =
            std::env::temp_dir().join(format!("ozagia-journal-ancestor-{}", std::process::id()));
        let real = base.join("real");
        std::fs::create_dir_all(real.join("child")).unwrap();
        let alias = base.join("alias");
        symlink(&real, &alias).unwrap();
        let journal_path = alias.join("child").join("journal.jsonl");
        let journal = FileJournal::new(&journal_path);
        assert!(journal.replay().is_err());
        assert!(!real.join("child/journal.jsonl").exists());
        std::fs::remove_file(alias).unwrap();
        std::fs::remove_dir_all(base).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn opened_directory_handle_fences_parent_rename_and_path_replacement() {
        use std::os::unix::fs::{symlink, PermissionsExt};
        let base =
            std::env::temp_dir().join(format!("ozagia-journal-pinned-{}", std::process::id()));
        let parent = base.join("parent");
        let moved = base.join("moved");
        let decoy = base.join("decoy");
        let _ = std::fs::remove_dir_all(&base);
        std::fs::create_dir_all(&parent).unwrap();
        std::fs::set_permissions(&base, std::fs::Permissions::from_mode(0o700)).unwrap();
        std::fs::set_permissions(&parent, std::fs::Permissions::from_mode(0o700)).unwrap();
        std::fs::create_dir(&decoy).unwrap();
        let journal_path = parent.join("journal.jsonl");
        let access = JournalAccess::new(&journal_path).unwrap();

        std::fs::rename(&parent, &moved).unwrap();
        symlink(&decoy, &parent).unwrap();
        drop(access.open_lock().unwrap());
        drop(access.open_append().unwrap());

        assert!(moved.join("journal.jsonl.lock").is_file());
        assert!(moved.join("journal.jsonl").is_file());
        assert!(!decoy.join("journal.jsonl.lock").exists());
        assert!(!decoy.join("journal.jsonl").exists());
        std::fs::remove_file(&parent).unwrap();
        std::fs::remove_dir_all(base).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn hardlinked_or_group_world_accessible_journals_are_rejected() {
        use std::os::unix::fs::PermissionsExt;
        let path = journal_path();
        let journal = FileJournal::new(&path);
        journal
            .append(
                &Event::Preview {
                    task: task_key("mode"),
                    revision: 0,
                    paths: vec![],
                },
                0,
            )
            .unwrap();
        let alias = path.with_extension("alias");
        std::fs::hard_link(&path, &alias).unwrap();
        assert!(journal.replay().is_err());
        std::fs::remove_file(&alias).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
        assert!(journal.replay().is_err());
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600)).unwrap();
        remove_journal(&journal);
    }

    #[cfg(unix)]
    #[test]
    fn shared_writable_non_sticky_parent_is_rejected() {
        use std::os::unix::fs::PermissionsExt;
        let directory =
            std::env::temp_dir().join(format!("ozagia-journal-open-{}", std::process::id()));
        std::fs::create_dir_all(&directory).unwrap();
        std::fs::set_permissions(&directory, std::fs::Permissions::from_mode(0o777)).unwrap();
        let journal = FileJournal::new(directory.join("journal.jsonl"));
        assert_eq!(journal.replay(), Err(Error::InvalidPath));
        std::fs::set_permissions(&directory, std::fs::Permissions::from_mode(0o700)).unwrap();
        std::fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn import_replay_is_idempotent_by_stable_source_id_and_revision() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let mut state = State::default();
        let address = TaskAddress {
            portfolio_id: "ozma".into(),
            project_id: "ozagia".into(),
            plan_id: "bootstrap".into(),
            task_id: "T-7".into(),
        };
        let mut other_project = address.clone();
        other_project.project_id = "ocelot".into();
        assert_ne!(address.journal_key(), other_project.journal_key());
        let task_key = address.journal_key();
        let source_revisions = BTreeMap::from([("source-checkout".into(), "src-r1".into())]);
        assert_eq!(
            state
                .import_once(
                    &task_key,
                    address.clone(),
                    source_revisions.clone(),
                    0,
                    "import-1",
                    "event-1",
                    "route-local",
                    Some("attempt-1"),
                    "implementation",
                    "claimed",
                    vec!["sha256:evidence".into()],
                    "receipt-1"
                )
                .unwrap(),
            "receipt-1"
        );
        let imported = state.events.last().unwrap().clone();
        let first = journal.append(&imported, 0).unwrap();
        assert_eq!(
            state
                .import_once(
                    &task_key,
                    address.clone(),
                    source_revisions.clone(),
                    0,
                    "import-1",
                    "event-1",
                    "route-local",
                    Some("attempt-1"),
                    "implementation",
                    "claimed",
                    vec!["sha256:evidence".into()],
                    "receipt-1"
                )
                .unwrap(),
            "receipt-1"
        );
        assert_eq!(state.revisions[&task_key], 1);
        assert_eq!(state.events.len(), 1);
        let retried = journal.append(&imported, 0).unwrap();
        assert!(retried.duplicate);
        assert_eq!(first.seq, retried.seq);
        assert_eq!(first.record_hash, retried.record_hash);
        assert_eq!(
            state.import_once(
                &task_key,
                address.clone(),
                BTreeMap::from([("source-checkout".into(), "src-r2".into())]),
                1,
                "import-2",
                "event-2",
                "route-local",
                Some("attempt-2"),
                "implementation",
                "claimed",
                vec![],
                "receipt-2"
            ),
            Err(Error::IdempotencyConflict)
        );
        let replayed = FileJournal::new(&path).replay().unwrap();
        assert_eq!(replayed.imports[&address], imported);
        assert_eq!(replayed.revisions[&task_key], 1);
        assert_eq!(replayed.events.len(), 1);
        remove_journal(&journal);
    }

    #[test]
    fn import_event_matches_the_window8_v1_consumer_fixture() {
        let fixture = include_str!("../fixtures/import-event.v1.json");
        let event: Event = serde_json::from_str(fixture).unwrap();
        let Event::Import {
            task,
            address,
            source_revisions,
            event_id,
            role_route_id,
            attempt_id,
            phase,
            transition,
            evidence_refs,
            ..
        } = &event
        else {
            panic!("fixture must be an import event");
        };
        assert_eq!(task, &address.journal_key());
        assert_eq!(address.portfolio_id, "ozma");
        assert_eq!(address.project_id, "ozagia");
        assert_eq!(address.plan_id, "bootstrap");
        assert_eq!(address.task_id, "T-7");
        assert_eq!(source_revisions["ozma-plan"], "e5afafa");
        assert_eq!(event_id, "event-import-T-7-a1b2c3");
        assert_eq!(role_route_id, "route-local-rust");
        assert_eq!(attempt_id.as_deref(), Some("attempt-42"));
        assert_eq!(phase, "implementation");
        assert_eq!(transition, "claimed");
        assert_eq!(evidence_refs, &["sha256:0123456789abcdef"]);
        let fixture_value: serde_json::Value = serde_json::from_str(fixture).unwrap();
        let event_value = serde_json::to_value(event).unwrap();
        assert_eq!(event_value, fixture_value);
    }

    #[test]
    fn record_envelope_hash_and_bytes_match_shared_python_canonical_fixture() {
        let fixture: serde_json::Value =
            serde_json::from_str(include_str!("../fixtures/record-envelope.v1.json")).unwrap();
        let record: JournalRecord = serde_json::from_value(fixture["record"].clone()).unwrap();
        assert_eq!(
            record.hash,
            record_hash(&record.schema, record.seq, &record.prev_hash, &record.event).unwrap()
        );
        assert_eq!(
            canonical_json(&record).unwrap(),
            fixture["canonical_line"].as_str().unwrap().as_bytes()
        );
    }

    #[test]
    fn file_journal_hash_chain_detects_record_tampering() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        journal
            .append(
                &Event::Preview {
                    task: task_key("task"),
                    revision: 0,
                    paths: vec!["src/a.rs".into()],
                },
                0,
            )
            .unwrap();
        let contents = std::fs::read(&path).unwrap();
        let changed = String::from_utf8(contents)
            .unwrap()
            .replace("src/a.rs", "src/b.rs");
        std::fs::write(&path, changed).unwrap();
        assert_eq!(journal.replay(), Err(Error::CorruptJournal));
        remove_journal(&journal);
    }

    #[test]
    fn competing_expected_revision_appends_serialize() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        journal
            .append(
                &Event::Preview {
                    task: task_key("task"),
                    revision: 0,
                    paths: vec![],
                },
                0,
            )
            .unwrap();
        journal
            .append(
                &Event::Claim {
                    task: task_key("task"),
                    revision: 0,
                    owner: "worker".into(),
                    generation: 1,
                    expires_at: 100,
                },
                1,
            )
            .unwrap();
        let barrier = std::sync::Arc::new(std::sync::Barrier::new(3));
        let mut workers = Vec::new();
        for (attempt, key) in [("attempt-a", "commit-a"), ("attempt-b", "commit-b")] {
            let worker_path = path.clone();
            let worker_barrier = barrier.clone();
            workers.push(std::thread::spawn(move || {
                let journal = FileJournal::new(worker_path);
                let event = Event::Commit {
                    task: task_key("task"),
                    revision: 0,
                    generation: 1,
                    idempotency: key.into(),
                    receipt: format!("receipt-{attempt}"),
                };
                worker_barrier.wait();
                journal.append(&event, 2)
            }));
        }
        barrier.wait();
        let results: Vec<_> = workers.into_iter().map(|w| w.join().unwrap()).collect();
        assert_eq!(results.iter().filter(|r| r.is_ok()).count(), 1);
        assert_eq!(
            results
                .iter()
                .filter(|r| **r == Err(Error::StaleRevision))
                .count(),
            1
        );
        let replayed = journal.replay().unwrap();
        assert_eq!(replayed.revisions[&task_key("task")], 1);
        assert_eq!(replayed.receipts.len(), 1);
        remove_journal(&journal);
    }

    #[test]
    fn journal_subprocess_writer() {
        let Ok(mode) = std::env::var("OZAGIA_JOURNAL_CHILD_MODE") else {
            return;
        };
        let path = PathBuf::from(std::env::var_os("OZAGIA_JOURNAL_CHILD_PATH").unwrap());
        let event: Event =
            serde_json::from_str(&std::env::var("OZAGIA_JOURNAL_CHILD_EVENT").unwrap()).unwrap();
        if mode == "contend" {
            let ready = PathBuf::from(std::env::var_os("OZAGIA_JOURNAL_CHILD_READY").unwrap());
            let gate = PathBuf::from(std::env::var_os("OZAGIA_JOURNAL_CHILD_GATE").unwrap());
            std::fs::write(ready, b"ready").unwrap();
            let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
            while !gate.exists() {
                assert!(
                    std::time::Instant::now() < deadline,
                    "parent did not release subprocess gate"
                );
                std::thread::sleep(std::time::Duration::from_millis(5));
            }
        }
        let journal = FileJournal::new(path);
        let result = journal.append(&event, 2);
        if mode == "exit-after-append" {
            assert!(result.is_ok(), "child append failed: {result:?}");
            std::process::exit(77);
        }
        let outcome = match result {
            Ok(_) => "committed",
            Err(Error::StaleRevision) => "stale",
            Err(error) => panic!("unexpected child append result: {error:?}"),
        };
        std::fs::write(
            std::env::var_os("OZAGIA_JOURNAL_CHILD_RESULT").unwrap(),
            outcome,
        )
        .unwrap();
    }

    #[test]
    fn separate_processes_fence_stale_commit_and_reconcile_lost_reply() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        let task = task_key("subprocess-race");
        journal
            .append(
                &Event::Preview {
                    task: task.clone(),
                    revision: 0,
                    paths: vec![],
                },
                0,
            )
            .unwrap();
        journal
            .append(
                &Event::Claim {
                    task: task.clone(),
                    revision: 0,
                    owner: "worker".into(),
                    generation: 1,
                    expires_at: 100,
                },
                1,
            )
            .unwrap();

        let gate = path.with_extension("go");
        let mut children = Vec::new();
        let mut ready_paths = Vec::new();
        let mut result_paths = Vec::new();
        for index in 0..2 {
            let ready = path.with_extension(format!("ready-{index}"));
            let result = path.with_extension(format!("result-{index}"));
            let event = Event::Commit {
                task: task.clone(),
                revision: 0,
                generation: 1,
                idempotency: format!("child-event-{index}"),
                receipt: format!("child-receipt-{index}"),
            };
            let child = Command::new(std::env::current_exe().unwrap())
                .args(["--exact", "tests::journal_subprocess_writer"])
                .env("OZAGIA_JOURNAL_CHILD_MODE", "contend")
                .env("OZAGIA_JOURNAL_CHILD_PATH", &path)
                .env(
                    "OZAGIA_JOURNAL_CHILD_EVENT",
                    serde_json::to_string(&event).unwrap(),
                )
                .env("OZAGIA_JOURNAL_CHILD_READY", &ready)
                .env("OZAGIA_JOURNAL_CHILD_GATE", &gate)
                .env("OZAGIA_JOURNAL_CHILD_RESULT", &result)
                .spawn()
                .unwrap();
            children.push(child);
            ready_paths.push(ready);
            result_paths.push(result);
        }
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
        while ready_paths.iter().any(|ready| !ready.exists()) {
            assert!(
                std::time::Instant::now() < deadline,
                "child processes did not reach the gate"
            );
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        std::fs::write(&gate, b"go").unwrap();
        for child in children {
            assert!(child.wait_with_output().unwrap().status.success());
        }
        let results: Vec<_> = result_paths
            .iter()
            .map(|result| std::fs::read_to_string(result).unwrap())
            .collect();
        assert_eq!(
            results.iter().filter(|r| r.as_str() == "committed").count(),
            1
        );
        assert_eq!(results.iter().filter(|r| r.as_str() == "stale").count(), 1);
        assert_eq!(journal.replay().unwrap().revisions[&task], 1);

        let lost_reply = Event::Commit {
            task: task.clone(),
            revision: 1,
            generation: 1,
            idempotency: "lost-reply-event".into(),
            receipt: "lost-reply-receipt".into(),
        };
        let child = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "tests::journal_subprocess_writer"])
            .env("OZAGIA_JOURNAL_CHILD_MODE", "exit-after-append")
            .env("OZAGIA_JOURNAL_CHILD_PATH", &path)
            .env(
                "OZAGIA_JOURNAL_CHILD_EVENT",
                serde_json::to_string(&lost_reply).unwrap(),
            )
            .spawn()
            .unwrap();
        assert_eq!(child.wait_with_output().unwrap().status.code(), Some(77));
        let before_retry = journal.replay().unwrap();
        assert_eq!(before_retry.revisions[&task], 2);
        let bytes = std::fs::read(&path).unwrap();
        let audit = audit_reader::read_bytes(&bytes).unwrap();
        assert_eq!(audit.cursor, 4);
        assert_eq!(audit.head_hash, before_retry.head_hash);
        assert_eq!(audit.receipts, before_retry.receipts);
        assert_eq!(audit.receipts["lost-reply-event"], "lost-reply-receipt");
        let receipt = journal.append(&lost_reply, 2).unwrap();
        assert_eq!(std::fs::read(&path).unwrap(), bytes);
        assert!(receipt.duplicate);
        assert_eq!(receipt.receipt_id.as_deref(), Some("lost-reply-receipt"));
        assert_eq!(journal.replay().unwrap().events.len(), 4);

        for path in ready_paths.into_iter().chain(result_paths).chain([gate]) {
            let _ = std::fs::remove_file(path);
        }
        remove_journal(&journal);
    }

    #[test]
    fn overlapping_worktree_claims_serialize_to_one_winner() {
        let path = journal_path();
        let journal = FileJournal::new(&path);
        journal
            .append(
                &Event::Preview {
                    task: task_key("task-a"),
                    revision: 0,
                    paths: vec!["src/shared".into()],
                },
                0,
            )
            .unwrap();
        journal
            .append(
                &Event::Preview {
                    task: task_key("task-b"),
                    revision: 0,
                    paths: vec!["src/shared/file.rs".into()],
                },
                0,
            )
            .unwrap();
        let barrier = std::sync::Arc::new(std::sync::Barrier::new(3));
        let mut workers = Vec::new();
        for (task, worktree) in [
            (task_key("task-a"), "worktree-a"),
            (task_key("task-b"), "worktree-b"),
        ] {
            let worker_path = path.clone();
            let worker_barrier = barrier.clone();
            workers.push(std::thread::spawn(move || {
                let journal = FileJournal::new(worker_path);
                let event = Event::Claim {
                    task: task.clone(),
                    revision: 0,
                    owner: worktree.into(),
                    generation: 1,
                    expires_at: 100,
                };
                worker_barrier.wait();
                journal.append(&event, 1)
            }));
        }
        barrier.wait();
        let results: Vec<_> = workers.into_iter().map(|w| w.join().unwrap()).collect();
        assert_eq!(results.iter().filter(|r| r.is_ok()).count(), 1);
        assert_eq!(
            results
                .iter()
                .filter(|r| **r == Err(Error::Claimed))
                .count(),
            1
        );
        assert_eq!(journal.replay().unwrap().claims.len(), 1);
        remove_journal(&journal);
    }
}
