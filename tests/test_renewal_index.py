from datetime import datetime, timedelta, timezone
import json

import pytest

from ozagia.core.renewal_checks import check_batches
from ozagia.core.renewal_index import verify, inventory
from ozagia.core.receipt_refresh import renewal_plan
from ozagia.core.renewal_review import renewal_diff


def fixture(state):
    now = datetime(2026, 1, 2, tzinfo=timezone.utc)
    key = "sdk:plan:a"
    pin = "a" * 64
    receipt = dict(
        state="passed",
        observed_at=(now - timedelta(hours=23)).isoformat(),
        revision="r",
        observed_revision="r",
        max_age_seconds=86400,
    )
    graph = dict(
        ok=True,
        snapshot_digest="s",
        members=[dict(id="sdk", revision="r", observed=dict(state="clean", head="r"))],
        ci_evidence={key: receipt},
    )
    previous = [dict(receipt, task=key)]
    plan = renewal_plan(graph, "s", now)
    bindings = {"sdk": ("r", [key], pin)}
    checks = check_batches(
        state, plan, "s", {"sdk": (*bindings["sdk"], lambda: {key: "b" * 64})}, clock=lambda: now
    )
    row = checks["sdk"]
    data = json.loads((state / row["record"]).read_bytes())
    proof = dict(
        status="integrity_checked",
        scope=data["scope"],
        finished_at=data["finished_at"],
        approval=None,
        dispatch_authorized=False,
        manifest_sha256="b" * 64,
        checked_counts={"tests": 1},
    )
    row.update(integrity=proof.copy(), artifacts="sdk-revalidation-s-" + pin)
    plan.update(sdk_verification=row, preview=renewal_diff(previous, plan, checks, now))
    return state, graph, previous, plan, now, bindings, lambda *_: proof


def test_reinspection_never_reissues_or_rewrites(tmp_path):
    args = fixture(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    verify(*args)
    verify(*args)
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}


def test_equal_count_duplicate_cannot_replace_missing_task():
    with pytest.raises(ValueError, match="inventory"):
        inventory([{"task": "a"}] * 2, dict(ci_evidence={"a": {}, "b": {}}))


@pytest.mark.parametrize(
    "fault",
    [
        "marker",
        "confirmation",
        "boolean_count",
        "record",
        "scope",
        "adapter",
        "preview",
        "count",
        "deadline",
        "outside",
        "authority",
    ],
)
def test_stale_review_rejected(tmp_path, fault):
    args = fixture(tmp_path)
    report = args[3]
    row = report["sdk_verification"]
    path = tmp_path / row["record"]
    if fault == "marker":
        path.with_suffix(".started").write_text("{}")
    elif fault == "confirmation":
        path.with_suffix(".finished").write_text("{}")
    elif fault == "boolean_count":
        row["integrity"]["checked_counts"] = {"tests": True}
    elif fault == "record":
        path.unlink()
    elif fault == "scope":
        row["artifacts"] = "elsewhere"
    elif fault == "adapter":
        row["verifier"] = "c" * 64
    elif fault == "preview":
        report["preview"]["changes"].clear()
    elif fault == "count":
        row["integrity"]["checked_counts"] = {"tests": 2}
    elif fault == "deadline":
        report["next_event"] = None
    elif fault == "outside":
        row["status"] = "outside_window"
    else:
        report["approval"] = "yes"
    with pytest.raises(ValueError):
        verify(*args)
