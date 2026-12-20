"""Reconcile renewal status against durable verifier output without issuing receipts."""

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

from ozagia.core.receipt_refresh import renewal_plan
from ozagia.core.renewal_review import _read, _unique, renewal_diff

class RenewalDue(RuntimeError):
    """An upcoming receipt entered the review window during a round."""


def inventory(receipts, graph):
    expected = graph["ci_evidence"]
    if (
        len(receipts) != len(expected)
        or {r["task"] for r in receipts} != expected.keys()
        or any(dict(expected[r["task"]], task=r["task"]) != r for r in receipts)
    ):
        raise ValueError("receipt inventory mismatch")


def verify(state, graph, receipts, report, now, verifiers, inspect):
    """Re-read the original scope and reservation. Only the host chooses inspection code."""
    inventory(receipts, graph)
    evaluated = datetime.fromisoformat(report["evaluated_at"])
    plan = renewal_plan(graph, report["snapshot"], evaluated)
    current = renewal_plan(graph, report['snapshot'], now)
    if (
        evaluated > now
        or any(b["phase"] == "expired" for b in current["batches"])
        or json.dumps({k:report[k] for k in plan},sort_keys=True) != json.dumps(plan,sort_keys=True)
        or {k.removesuffix("_verification") for k in report if k.endswith("_verification")}
        != verifiers.keys()
    ):
        raise ValueError("changed renewal schedule")
    root = Path(state).resolve()
    checks = {}
    for name, (revision, tasks, verifier) in verifiers.items():
        row = report[name + "_verification"]
        (batch,) = [b for b in plan["batches"] if b["tasks"] == sorted(tasks)]
        if (
            not re.fullmatch("[a-f0-9]{64}", verifier)
            or row["verifier"] != verifier
            or row["tasks"] != batch["tasks"]
            or batch["revision"] != revision
        ):
            raise ValueError("invalid verifier binding")
        checks[name] = row
        if batch["phase"] == "upcoming" or row["status"] == "outside_window":
            if row["status"] == "outside_window" and now < datetime.fromisoformat(
                batch["expires_at"]
            ):
                raise ValueError("premature outside-window status")
            if (
                row["status"] != ("upcoming" if batch["phase"] == "upcoming" else "outside_window")
                or row["record"] is not None
                or row["artifacts"] is not None
                or "integrity" in row
            ):
                raise ValueError("unexpected renewal evidence")
            continue
        scope = dict(
            snapshot=plan["snapshot"],
            revision=revision,
            tasks=batch["tasks"],
            verifier=verifier,
            expires_at=batch["expires_at"],
        )
        identity = sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
        stem = "revalidation-" + identity
        folder = name + "-revalidation-" + plan["snapshot"] + "-" + verifier
        if (
            batch["phase"] != "due"
            or row["record"] != stem + ".json"
            or row["artifacts"] != folder
            or row["status"] not in ("blocked", "interrupted", "review_required")
        ):
            raise ValueError("unbound renewal record")
        marker = json.loads(_read(root, stem + ".started"), object_pairs_hook=_unique)
        final = json.loads(_read(root, stem + ".finished"), object_pairs_hook=_unique)
        record = json.loads(_read(root, row["record"]), object_pairs_hook=_unique)
        if (
            marker != scope
            or json.dumps(final, sort_keys=True) != json.dumps(record, sort_keys=True)
            or record["scope"] != scope
            or record["status"] != row["status"]
            or record["approval"] is not None
            or record["dispatch_authorized"] is not False
        ):
            raise ValueError("changed renewal history")
        if row["status"] == "review_required":
            proof = inspect(name, root / row["record"], root.parent / folder, plan, verifier, now)
            if proof != row["integrity"] or proof["finished_at"] != record["finished_at"]:
                raise ValueError("changed renewal inspection")
        elif "integrity" in row:
            raise ValueError("unverified renewal claim")
    if json.dumps(report['preview'],sort_keys=True) != json.dumps(renewal_diff(receipts,plan,checks,now),sort_keys=True):
        raise ValueError("changed renewal preview")
    if current['batches'] != plan['batches']:
        raise RenewalDue('renewal deadline reached; reassess before using this report')
