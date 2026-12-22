"""Verification of signed inference rollout decisions."""

import re

from ._delta import delta_events

KIND = "org.ozma.inference-rollout/1"
_HASH = re.compile(r"[0-9a-f]{64}\Z")


def verify_decision(
    event, *, signer, key, mesh, action, expected, target, review_digest, generation, now_ms
):
    """Verify a pinned-key rollout authorization and return its ledger point."""
    record = delta_events.verify_event(event, keys={signer: key})
    if record["scope"] != "inference:" + mesh or record["kind"] != KIND:
        raise ValueError("unexpected inference decision stream")
    if record["parents"] != []:
        raise ValueError("inference decision must not have parents")
    if action not in ("promote", "rollback"):
        raise ValueError("invalid inference action")
    if not isinstance(expected, str) or not _HASH.fullmatch(expected):
        raise ValueError("invalid expected revision")
    if not isinstance(target, str) or not _HASH.fullmatch(target) or target == expected:
        raise ValueError("invalid target revision")
    if not isinstance(review_digest, str) or not _HASH.fullmatch(review_digest):
        raise ValueError("invalid review digest")
    if type(generation) is not int or generation < 0:
        raise ValueError("invalid generation")
    if type(now_ms) is not int or now_ms < 0:
        raise ValueError("invalid current time")
    ref = record["ref"]
    required = {
        "action",
        "expected",
        "target",
        "review_digest",
        "generation",
        "issued_ms",
        "expires_ms",
    }
    if type(ref) is not dict or set(ref) != required:
        raise ValueError("invalid inference decision reference")
    issued, expires = ref["issued_ms"], ref["expires_ms"]
    if (
        ref["action"] != action
        or ref["expected"] != expected
        or ref["target"] != target
        or ref["review_digest"] != review_digest
        or type(ref["generation"]) is not int
        or ref["generation"] != generation
    ):
        raise ValueError("inference decision does not match request")
    if (
        type(issued) is not int
        or type(expires) is not int
        or issued < 0
        or expires <= issued
        or expires - issued > 300_000
        or not issued <= now_ms < expires
    ):
        raise ValueError("inference decision is not currently valid")
    return record["point"]
