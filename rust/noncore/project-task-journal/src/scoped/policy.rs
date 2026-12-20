//! Read-only policy for the offline journal. No enrollment or signing API.
use super::{
    append_scoped, AppendReceipt, Approval, AuthorityView, ClaimCapability, Error, FileJournal,
    Portfolio, Signature, Signatures, Trust, VerifyingKey,
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::OpenOptions,
    io::Read,
    os::unix::{
        fs::{MetadataExt, OpenOptionsExt},
        io::AsRawFd,
    },
    path::Path,
};

const MAX_BYTES: u64 = 65536;
const DENIED: Error = Error::InvalidApproval("trust policy unavailable, revoked or stale");

/// Independently provisioned checkpoint. Do not recover this from the file
/// being validated. Exact digest prevents same-epoch policy substitution.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Checkpoint {
    pub root: [u8; 32],
    pub epoch: u64,
    pub digest: [u8; 32],
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    pub rubric: [u8; 32],
    pub verifier: [u8; 32],
    pub trust: Trust,
    pub portfolio_id: String,
    pub project_id: String,
    pub valid_from: u64,
    pub expires_at: u64,
    pub revoked_receipts: Vec<String>,
    pub suspended: bool,
}

impl Policy {
    pub fn review_bytes(&self) -> Result<Vec<u8>, Error> {
        serde_json::to_vec(&("ozagia.offline-trust.v1", self)).map_err(|_| DENIED)
    }

    fn allows(&self, request: &Approval, now: u64) -> bool {
        !self.suspended
            && self.valid_from <= now
            && now < self.expires_at
            && self.valid_from <= request.now
            && request.expires_at <= self.expires_at
            && self.portfolio_id == request.address.portfolio_id
            && self.project_id == request.address.project_id
            && !self.revoked_receipts.contains(&request.receipt)
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope {
    policy: Policy,
    signature: Vec<u8>,
}

fn verify(raw: &[u8], pin: &Checkpoint) -> Result<Policy, Error> {
    if raw.len() as u64 > MAX_BYTES || pin.epoch == 0 || Sha256::digest(raw)[..] != pin.digest {
        return Err(DENIED);
    }
    if raw.first() != Some(&b'{') {
        return Err(DENIED);
    }
    let envelope: Envelope = serde_json::from_slice(raw).map_err(|_| DENIED)?;
    let policy = envelope.policy;
    let trust = &policy.trust;
    if pin.epoch != trust.epoch
        || [trust.issuer, trust.operator, trust.g2, pin.root].contains(&policy.verifier)
        || VerifyingKey::from_bytes(&policy.verifier)
            .map_err(|_| DENIED)?
            .is_weak()
        || [trust.issuer, trust.operator, trust.g2].contains(&pin.root)
        || policy.valid_from >= policy.expires_at
        || policy.revoked_receipts.iter().any(|r| r.trim().is_empty())
    {
        return Err(DENIED);
    }
    let key = VerifyingKey::from_bytes(&pin.root).map_err(|_| DENIED)?;
    let signature = Signature::from_slice(&envelope.signature).map_err(|_| DENIED)?;
    key.verify_strict(&policy.review_bytes()?, &signature)
        .map_err(|_| DENIED)?;
    Ok(policy)
}

fn read(path: &Path) -> Result<Vec<u8>, Error> {
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| DENIED)?;
    let meta = file.metadata().map_err(|_| DENIED)?;
    if !meta.is_file() || meta.nlink() != 1 || meta.mode() & 0o022 != 0 || meta.len() > MAX_BYTES {
        return Err(DENIED);
    }
    let mut bytes = Vec::new();
    file.take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| DENIED)?;
    if bytes.len() as u64 != meta.len() {
        return Err(DENIED);
    }
    Ok(bytes)
}

/// External administrators must take an exclusive flock on the same private
/// directory across policy replacement and checkpoint publication. The
/// directory is provisioned separately from user workspaces and the journal.
pub struct PolicyStore<'a> {
    pub head: &'a super::JournalHead,
    pub workspace: &'a Path,
    pub directory: &'a Path,
    pub checkpoint: &'a Checkpoint,
}

impl PolicyStore<'_> {
    pub fn append(
        &self,
        target: (&FileJournal, super::lifecycle::Step),
        proof: &Signatures,
        view: AuthorityView<'_>,
        portfolio: Portfolio<'_>,
        request: &Approval,
        mut recheck: impl FnMut(&AuthorityView<'_>, &Checkpoint) -> Option<u64>,
    ) -> Result<(ClaimCapability, AppendReceipt), Error> {
        let dir = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
            .open(self.directory)
            .map_err(|_| DENIED)?;
        let meta = dir.metadata().map_err(|_| DENIED)?;
        let journal_dir = target
            .0
            .path()
            .parent()
            .ok_or(DENIED)?
            .canonicalize()
            .map_err(|_| DENIED)?;
        if !meta.is_dir()
            || self.workspace.canonicalize().map_err(|_| DENIED)? != self.workspace
            || !self.workspace.is_dir()
            || self.workspace.starts_with(self.directory)
            || self.directory.starts_with(self.workspace)
            || journal_dir.starts_with(self.workspace)
            || journal_dir.starts_with(self.directory)
            || request.workspace_paths.len() != 1
            || !request
                .attempt_id
                .as_ref()
                .is_some_and(|id| !id.trim().is_empty())
            || meta.mode() & 0o077 != 0
            || self.directory.canonicalize().map_err(|_| DENIED)? != self.directory
        {
            return Err(DENIED);
        }
        // SAFETY: dir remains open through append; dropping the file releases the shared lock.
        if unsafe { libc::flock(dir.as_raw_fd(), libc::LOCK_SH | libc::LOCK_NB) } != 0 {
            return Err(DENIED);
        }
        let path = self.directory.join("policy.json");
        let raw = read(&path)?;
        let policy = verify(&raw, self.checkpoint)?;
        if !policy.allows(request, view.now) {
            return Err(DENIED);
        }
        use super::lifecycle::Step;
        if matches!(&target.1,Step::Verdict{rubric,..} if *rubric!=policy.rubric) {
            return Err(DENIED);
        }
        let expected = match &target.1 {
            Step::Claim | Step::Decision => None,
            Step::Start { base } => Some(*base),
            Step::Reconciled { workspace }
            | Step::Verdict { workspace, .. }
            | Step::Commit { workspace, .. } => Some(*workspace),
        };
        append_scoped(
            target.0,
            &policy.trust,
            proof,
            view,
            portfolio,
            request,
            (
                self.checkpoint.digest,
                target.1,
                (&policy, self.head),
                |current: &AuthorityView<'_>, _: &Trust| {
                    let now = recheck(current, self.checkpoint)?;
                    if let Some(expected) = expected {
                        let [name] = request.workspace_paths.as_slice() else {
                            return None;
                        };
                        let product = self.workspace.join(name);
                        if product.canonicalize().ok()? != product
                            || !product.starts_with(self.workspace)
                            || Sha256::digest(read(&product).ok()?)[..] != expected
                        {
                            return None;
                        }
                    }
                    let identity = self.directory.symlink_metadata().ok()?;
                    if !identity.is_dir()
                        || identity.dev() != meta.dev()
                        || identity.ino() != meta.ino()
                        || identity.mode() & 0o077 != 0
                        || read(&path).ok()? != raw
                        || !policy.allows(request, now)
                    {
                        return None;
                    }
                    Some(now)
                },
            ),
        )
    }
}
