"""Local terminal confirmations for high-consequence outcome records."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from getpass import getuser
from typing import Any, Mapping

from .errors import OutcomeValidationError


def confirm_local_gate_decision(gate_id: str, decision: str,
                                gate_payload: Mapping[str, Any]) -> str:
    """Require an exact gate-specific TTY confirmation and return its actor."""
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise OutcomeValidationError(
            "decision recording requires an interactive terminal; "
            "noninteractive callers cannot approve gates")
    print("Operator decision for required gate:", file=sys.stderr)
    print(f"  gate: {gate_id}", file=sys.stderr)
    print(f"  target: {gate_payload.get('target') or '-'}", file=sys.stderr)
    print(f"  action digest: {gate_payload.get('action_digest') or '-'}",
          file=sys.stderr)
    if gate_payload.get("policy_version") == "consultation-resolution.v1":
        print(f"  consultation preview: {gate_payload.get('detail') or '-'}",
              file=sys.stderr)
    print(f"  decision: {decision}", file=sys.stderr)
    word = "APPROVE" if decision == "approved" else "REJECT"
    phrase = f"{word} {gate_id}"
    print(f"Type exactly {phrase!r} to record this decision: ",
          end="", file=sys.stderr, flush=True)
    response = sys.stdin.readline()
    if response.rstrip("\r\n") != phrase:
        raise OutcomeValidationError(
            "operator confirmation did not match; no decision recorded")
    uid = getattr(os, "getuid", None)
    if uid is not None:
        return f"local-tty-uid:{uid()}"
    return f"local-tty-user:{getuser()}"


def evidence_confirmation_digest(*, intent_id: str, evidence_id: str | None,
                                 source: str, method: str | None,
                                 freshness: str, revision_hash: str,
                                 refs: list[str],
                                 artifact_digest: str | None,
                                 coverage: str | None,
                                 detail: str | None) -> str:
    """Hash the complete evidence claim shown to the local operator."""
    payload = {
        "intent_id": intent_id,
        "evidence_id": evidence_id,
        "source": source,
        "method": method,
        "freshness": freshness,
        "revision_hash": revision_hash,
        "refs": refs,
        "artifact_digest": artifact_digest,
        "coverage": coverage,
        "detail": detail,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def confirm_local_evidence(*, intent_id: str, evidence_id: str | None,
                           source: str, method: str | None,
                           freshness: str, revision_hash: str,
                           refs: list[str], artifact_digest: str | None,
                           coverage: str | None, detail: str | None) -> str:
    """Require exact TTY confirmation for the complete evidence claim."""
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise OutcomeValidationError(
            "evidence recording requires an interactive terminal; "
            "noninteractive callers must use a fixed verifier")
    digest = evidence_confirmation_digest(
        intent_id=intent_id, evidence_id=evidence_id, source=source,
        method=method, freshness=freshness, revision_hash=revision_hash,
        refs=refs, artifact_digest=artifact_digest, coverage=coverage,
        detail=detail)
    print("Operator evidence claim:", file=sys.stderr)
    print(f"  intent/revision: {intent_id} / {revision_hash}",
          file=sys.stderr)
    print(f"  source/method/freshness: {source} / {method or '-'} / "
          f"{freshness}", file=sys.stderr)
    print(f"  evidence ID: {evidence_id or '-'}", file=sys.stderr)
    print(f"  refs: {json.dumps(refs, ensure_ascii=False)}", file=sys.stderr)
    print(f"  artifact digest: {artifact_digest or '-'}", file=sys.stderr)
    print(f"  coverage/detail: {coverage or '-'} / {detail or '-'}",
          file=sys.stderr)
    phrase = f"RECORD EVIDENCE {intent_id} {digest}"
    print(f"Type exactly {phrase!r} to record this evidence: ",
          end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().rstrip("\r\n") != phrase:
        raise OutcomeValidationError(
            "operator confirmation did not match; no evidence recorded")
    uid = getattr(os, "getuid", None)
    if uid is not None:
        return f"local-tty-uid:{uid()}"
    return f"local-tty-user:{getuser()}"


__all__ = ["confirm_local_evidence", "confirm_local_gate_decision",
           "evidence_confirmation_digest"]
