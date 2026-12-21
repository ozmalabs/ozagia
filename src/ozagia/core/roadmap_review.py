"""Check SDK roadmap continuity and trace fixture examples without granting qualification."""

from hashlib import sha256
import json
from pathlib import Path
import re

from ozagia.core.plan_evidence import project_files
from ozagia.core.qualification_review import SOURCE, PREFIX
from ozagia.core.round_loop import save
from ozagia.core.sdk_evidence import CURRENT
from ozagia.core.work_generation import digest

LINK = "cb78be13565a06178239a2aeb1fd95b9e2354758"
ROADMAP = "docs/ozmads-roadmap.md"
FIXTURE = "conformance/golden/authority-boundaries.json"
SUITE = "conformance/suites/core/test_authority_boundaries.py"
C3 = "ozma-sdk-coherence:sdk-coherence-01:C3"
TASK = PREFIX + "D1–D2"
DIGESTS = [
    "acfd38e0014d8046b73698b622d38cc158da4d33a7290084517336a952aa5725",
    "cd8c1ba741b6e4af05e04cecd5848eddbb707435a0f0facb8837713d32764b59",
    "bb520509337e38111913fcbba655f974b29e4587d499d37a6cd8f3c961d134d4",
    "0b14ac1f7dbdda4fa55b62ead50879aa956a459cd2dd04a02c17dee810cc8622",
]
EXPECTED = {
    "read": ["Q02-active", "Q02-foreign-mesh", "Q03-denied", "Q09-revoked", "Q09-expired"],
    "receipt": ["Q04-same-instance", "Q03-other-instance", "Q09-withdrawn"],
}


def tables(documents):
    tables = []
    for raw in documents:
        rows = [line for line in raw.decode().splitlines() if re.match(r"^\| Q\d+ \|", line)]
        if [line.split(" | ")[0] for line in rows] != [f"| Q{i:02d}" for i in range(1, 14)]:
            raise ValueError("incomplete roadmap")
        tables.append(rows)
    if len(tables) != 3 or not tables[0] == tables[1] == tables[2]:
        raise ValueError("divergent qualification matrix")
    return tables[0]


def inspect(os_member, sdk, git):
    if sdk["id"] != "ozma-sdk" or sdk["revision"] != CURRENT:
        raise ValueError("unreviewed SDK")
    root = Path(sdk["root"])
    plan = project_files(os_member, [SOURCE], git)[SOURCE]
    if plan.count(b"https://github.com/ozmalabs/ozma-sdk/blob/cb78be1/docs/ozmads-roadmap.md") != 1:
        raise ValueError("changed SDK link")
    old = git(root, "show", LINK + ":" + ROADMAP)
    new = git(root, "show", CURRENT + ":" + ROADMAP)
    if new.count(("../" + FIXTURE).encode()) != 1 or b"seed D2 negative-path tests" not in new:
        raise ValueError("missing fixture reference")
    fixture = git(root, "show", CURRENT + ":" + FIXTURE)
    groups = json.loads(fixture)
    cases = {group: [v["id"] for v in items] for group, items in groups.items()}
    return dict(
        task=TASK,
        linked=LINK,
        current=CURRENT,
        matrix=tables([plan, old, new]),
        cases=cases,
        digests=[sha256(raw).hexdigest() for raw in (plan, old, new, fixture)],
        approval=None,
        dispatch_authorized=False,
    )


def check_suite(raw, link, snapshot, trees):
    row = json.loads(raw)
    ev = row["evidence"]
    if (
        sha256(raw).hexdigest() != link["sha256"]
        or link["inputs"] != digest(ev["inputs"])
        or any(
            x["task"] != C3
            or x["snapshot"] != snapshot
            or x["status"] != "suite_passed"
            or x["dispatch_authorized"] is not False
            for x in (row, ev)
        )
        or ev["revision"] != CURRENT
        or ev["executed"] is not True
        or ev["approval"] is not None
        or any(ev["inputs"][name] != value for name, value in trees.items())
    ):
        raise ValueError("unbound C3 suite")
    names = [
        "test_authority_boundaries.AuthorityBoundaries.test_" + name
        for name in ("receipt", "release")
    ]
    if ev["result"] != dict(
        count=2, tests=names, excluded=[], failures=0, failed_tests=[], errors=[]
    ):
        raise ValueError("unexpected authority inventory")
    return names


def verify(work, sdk, git, report, matrix, link):
    root = Path(sdk["root"])
    if (
        report["digests"] != DIGESTS
        or report["cases"] != EXPECTED
        or report["linked"] != LINK
        or report["current"] != CURRENT
        or report["task"] != TASK
        or report["approval"] is not None
        or report["dispatch_authorized"] is not False
    ):
        raise ValueError("changed authority cases")
    rows = [
        f"| {key} | {row['fault']} | {row['required']} | {row['gate']} |"
        for key, row in sorted(matrix.items())
    ]
    if (
        rows != report["matrix"]
        or len(rows) != 13
        or any(x["qualified"] is not False for x in matrix.values())
    ):
        raise ValueError("unbound qualification matrix")
    trees = {
        name: git(root, "rev-parse", CURRENT + ":" + name).decode().strip()
        for name in ("conformance", "tools", "spec", "python")
    }
    if not re.fullmatch(r"[0-9a-f]{64}\.json", link["record"]):
        raise ValueError("invalid C3 path")
    names = check_suite((work.state / link["record"]).read_bytes(), link, work.snapshot, trees)
    suite = git(root, "show", CURRENT + ":" + SUITE).decode()
    for group in EXPECTED:
        if suite.count(f"for case in golden('authority-boundaries')['{group}']:") != 1:
            raise ValueError("changed fixture reader")
    return dict(
        verified=True,
        tests=names,
        suite=link["record"],
        trees=trees,
        fixture_cases=8,
        related=["Q02", "Q03", "Q04", "Q09"],
        qualified=[],
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def register(work, graph, git, *, packages, controller_packages, typescript):
    stages = json.loads((work.state / "implementation.json").read_bytes())
    if stages["snapshot"] != work.snapshot:
        raise ValueError("stale requirements")
    entries = stages["requirements"]
    row = entries.get(TASK, {})
    link = entries.get(C3, {}).get("suite_evidence")
    matrix = row.get("qualification_review")
    if row.get("stage") != "adapter_required" or not link or not matrix:
        return
    members = {m["id"]: m for m in graph["members"]}
    sdk = members["ozma-sdk"]
    if sdk["revision"] != CURRENT:
        return
    scope = [TASK, LINK, CURRENT, EXPECTED, DIGESTS]
    key = work.add(
        "ozmaos",
        "roadmap-comparison-v1",
        scope,
        lambda: inspect(members["ozmaos"], sdk, git),
        parents=[row["check"], matrix["matrix"]],
    )
    row.update(observation=key, stage="comparison_" + work.records[key]["status"])
    if key in work.results:
        check = work.add(
            "ozmaos",
            "roadmap-check-v1",
            [scope, link],
            lambda: verify(work, sdk, git, work.results[key], work.results[matrix["matrix"]], link),
            parents=[key, matrix["verification"], entries[C3]["check"]],
        )
        row.update(verification=check, stage="verification_" + work.records[check]["status"])
        if check in work.results and work.results[check]["verified"] is True:
            row.update(
                stage="evidence_review",
                ods_qualified=False,
                outstanding=[
                    "ODS implementation pin",
                    "independent declaration readers",
                    "Q01 mandatory negatives",
                ],
            )
    if row["stage"] == "evidence_review":
        from ozagia.core import measurement_review

        measurement_review.register(work, entries, sdk, git)
        from ozagia.core import qualification_bundle

        qualification_bundle.register(work, entries)
        from ozagia.core import disposition_review

        disposition_review.register(work, entries, sdk, git)
        from ozagia.core import storage_comparison

        storage_comparison.register(work, entries)
        from ozagia.core import operator_evidence

        operator_evidence.register(work, entries)
        from ozagia.core import os_lease_review
        os_lease_review.register(work, stages, members['ozmaos'])
    from ozagia.core import proposal_reconciliation

    proposal_reconciliation.register(work, stages, graph, git)
    from ozagia.core import delivery_ci, migration_delivery, plan_delivery, sdk_drift

    migration_delivery.register(work, stages, members['ozma-sdk-coherence'])
    delivery_ci.register(work, stages)
    sdk_drift.register(work, stages, members['ozma-sdk-coherence'], packages)
    from ozagia.core import sdk_rollback
    sdk_rollback.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_delta
    sdk_delta.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_expiry
    sdk_expiry.register(work, members['ozma-sdk'], packages)
    from ozagia.core import sdk_lease_review
    sdk_lease_review.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_integration
    sdk_integration.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_base_ci
    sdk_base_ci.register(work, stages)
    from ozagia.core import sdk_minimum
    sdk_minimum.register(work, stages, members['ozma-sdk'])
    from ozagia.core import sdk_range
    sdk_range.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_provider_matrix
    sdk_provider_matrix.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_tip
    sdk_tip.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_tracking
    sdk_tracking.register(work, stages)
    from ozagia.core import integration_results
    integration_results.register(work, stages, members['ozma-sdk'])
    from ozagia.core import sdk_history
    sdk_history.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_successors
    sdk_successors.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_local_dispatch
    sdk_local_dispatch.register(work, stages, members['ozma-sdk'], packages)
    from ozagia.core import sdk_lost_ack
    sdk_lost_ack.register(work, stages, members['ozma-sdk'])
    plan_delivery.register(work, stages, members['ozagia'])
    from ozagia.core import intent_review
    intent_review.register(work, stages, members['ozma-sdk-coherence'], graph)
    from ozagia.core import delta_portfolio
    delta_portfolio.register(work, graph, stages, members['ozma-sdk'])
    from ozagia.core import media_delivery, media_handoff, media_impact, media_regeneration

    media_delivery.register(work, stages, members['ozma-media'])
    media_handoff.register(work, stages)
    media_impact.register(work, stages, graph)
    from ozagia.core import media_hls_review
    media_hls_review.register(work, stages, members['ozma-controller'], controller_packages)
    from ozagia.core import controller_hls
    controller_hls.register(work, stages, members['ozma-controller'], controller_packages)
    media_regeneration.register(work, stages, members['ozma-media'])
    from ozagia.core import inventory_repair
    inventory_repair.register(work, stages, members['ozma-controller'])
    from ozagia.core import openapi_repair
    openapi_repair.register(work, stages, members['ozma-controller'], controller_packages)
    from ozagia.core import schema_repair
    schema_repair.register(work, stages, members['ozma-controller'])
    from ozagia.core import mobile_projection
    mobile_projection.register(work, stages, members['ozma-controller'], typescript)
    from ozagia.core import consumer_intake

    consumer_intake.register(work, stages, graph)
    from ozagia.core import console_contract
    console_contract.register(work, stages, members, packages)
    save(work.state / "implementation.json", stages)
