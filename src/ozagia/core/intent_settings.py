"""Reviewed, revision-bound proposals for the existing settings owner.

This adapter never writes settings itself: apply and rollback go through the
typed repository settings transaction primitives.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from ozagia.core import settings


@dataclass(frozen=True)
class Proposal:
    root: Path
    values: Mapping[str, Any]
    base_digest: str
    proposal_digest: str
    existed: bool
    diff: str
    confirmed: bool = False


@dataclass(frozen=True)
class Applied:
    proposal: Proposal
    before: bytes
    after_digest: str
    result: Mapping[str, Any]


def propose(root: str | Path, values: Mapping[str, Any]) -> Proposal:
    """Validate/render a typed repo-scope settings diff, without applying it."""
    root = Path(root).resolve()
    preview = settings.preview_values(root, values, scope="repo")
    return Proposal(root, dict(values), preview["preimage_sha256"],
                    preview["proposal_sha256"], preview["preimage_exists"],
                    preview["diff"])


def review(proposal: Proposal, *, reviewed_diff: str,
           base_digest: str) -> Proposal:
    """Bind explicit review to the exact diff and preimage revision."""
    if reviewed_diff != proposal.diff or base_digest != proposal.base_digest:
        raise settings.SettingsError("review does not match proposal diff and base revision")
    fresh = propose(proposal.root, proposal.values)
    if (fresh.base_digest, fresh.proposal_digest, fresh.diff) != (
            proposal.base_digest, proposal.proposal_digest, proposal.diff):
        raise settings.SettingsError("settings changed since proposal; preview again")
    return Proposal(proposal.root, proposal.values, proposal.base_digest,
                    proposal.proposal_digest, proposal.existed, proposal.diff, True)


def apply(proposal: Proposal) -> Applied:
    """Apply only a reviewed, still-current proposal and return rollback evidence."""
    if not proposal.confirmed:
        raise settings.SettingsError("proposal requires explicit review")
    path = settings.repo_config_path(proposal.root)
    before = path.read_bytes() if path.is_file() else b""
    result = settings.set_values_if_digest(
        proposal.root, proposal.values, proposal.base_digest,
        expected_proposal_sha256=proposal.proposal_digest,
        expected_exists=proposal.existed)
    after = path.read_bytes() if path.is_file() else b""
    return Applied(proposal, before, hashlib.sha256(after).hexdigest(), result)


def readback(applied: Applied) -> dict[str, dict[str, Any]]:
    """Read effective values from the real settings owner."""
    return {key: settings.get(applied.proposal.root, key) for key in applied.proposal.values}


def rollback(applied: Applied) -> Mapping[str, Any]:
    """Restore exact preimage bytes only if the applied revision is unchanged."""
    return settings.restore_repo_bytes_if_digest(
        applied.proposal.root, applied.before, applied.after_digest,
        expected_restored_sha256=applied.proposal.base_digest,
        restore_exists=applied.proposal.existed, expected_exists=True)
