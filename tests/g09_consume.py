"""Read-only G09 fixture worker. Its only input is an audited fixture projection."""

import hashlib
import json
import sys


SDK = "05ebf951180f7b2a18e675c0b0fb3ca76ee49441"
SNAPSHOT = "3eb5cd8c7d2353f6616b7cf831496b4b0b2ade84f44c01198a3c7efed22ddfb1"
GRAPH = "aeeb3c8b6f388fa63a784dee3480c050469a04803c33cc6012dab3ad9a8ab2e7"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def consume(state, product, rubric):
    claim = state["claim"]
    rows = state["rows"]
    address = dict(
        portfolio_id="offline-fixture", project_id="ozma-sdk", plan_id="meta", task_id="G07"
    )
    if (
        state["cursor"] != 6
        or state["revision"] != 1
        or state["cancelled"] is not False
        or claim["address"] != address
        or claim["snapshot_digest"] != SNAPSHOT
        or claim["source_revisions"]["ozma-sdk"] != SDK
        or product["revision"] != SDK
        or product["scope"] != "fixture-only"
        or product["task"] != "ozma-sdk:meta:G07"
        or [r["kind"] for r in rows] != ["decision", "start", "finish", "verdict"]
        or any(r["scope"] != GRAPH or r["task_revision"] != SNAPSHOT for r in rows)
    ):
        raise ValueError("stale or uncommitted producer")
    trace = rows[0]["data"]["route"]["trace"]
    vector = sha((json.dumps(product, sort_keys=True) + "\n").encode())
    receipt = sha(json.dumps(rows[3], sort_keys=True, separators=(",", ":")).encode())
    verdict = rows[3]["data"]
    if (
        trace["fixture_prerequisites"] != ["G06", "G07"]
        or trace["G06_at_import"] != "verified_done"
        or trace["real_dependent"] != "blocked"
        or product["ci"] != "unknown"
        or product["owners"] != dict.fromkeys(["Studio", "Ozagia", "OzmaOS", "controller"])
        or rows[2]["data"]["workspace"] != vector
        or verdict["workspace"] != vector
        or verdict["evidence"] != [vector]
        or verdict["result"] != "accepted"
        or verdict["dimensions"]["fixture"] is not True
        or verdict["rubric"] != rubric
        or state["verdict"] != receipt
        or state["commit"] != receipt
    ):
        raise ValueError("unbound evidence join")
    return dict(
        task="G09",
        scope="historical fixture only",
        revision=SDK,
        vector=vector,
        check=rubric,
        receipt=receipt,
        invariant="missing owner attestations stay unknown",
        fixture_result="passed",
        owner_evidence="unobservable",
        real_dependent="blocked",
        dispatch_authorized=False,
        acceptance=None,
        live_handover=False,
    )


if __name__ == "__main__":
    data = sys.stdin.buffer.read(65537)
    if len(data) > 65536:
        raise ValueError("oversized projection")
    print(json.dumps(consume(**json.loads(data))))
