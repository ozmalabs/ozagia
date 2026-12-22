"""Read-only readiness report for a privately rehearsed receipt successor."""

from datetime import datetime, timezone
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from ozagia.core import connected_fixture, enrollment, followup_history, media_delivery
from ozagia.core.receipt_refresh import expiry_marker, renewal_plan
from ozagia.core.renewal_review import _read, _unique


def _require(ok, detail):
    if not ok:
        raise ValueError("Invalid recovery " + detail)


def _read_json(path):
    return json.loads(_read(path.parent, path.name), object_pairs_hook=_unique)


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _compare(before, after, old_queue, queue, changed):
    """Require exactly the same members, tasks and queue apart from receipt times."""
    expected = json.loads(_canonical(before))
    _require(before["snapshot_digest"] != after["snapshot_digest"], "unchanged snapshot")
    for field in ("manifest", "manifest_digest", "snapshot_digest"):
        expected[field] = after[field]
    pending = set(changed)
    for task in expected["tasks"]:
        key = task["id"]
        if key in changed:
            _require(
                key in pending
                and _canonical(task["ci"]) == _canonical(expected["ci_evidence"][key]),
                "task evidence",
            )
            pending.remove(key)
            task["ci"]["observed_at"] = changed[key]
            expected["ci_evidence"][key] = task["ci"]
    _require(not pending and _canonical(expected) == _canonical(after), "graph delta")
    _require(
        old_queue["snapshot_digest"] == before["snapshot_digest"]
        and _canonical(dict(old_queue, snapshot_digest=after["snapshot_digest"]))
        == _canonical(queue),
        "queue delta",
    )


def inspect_rehearsal(
    prior, stage, state, *, load, project, clock=lambda: datetime.now(timezone.utc)
):
    """The host supplies trusted importers and projector. No binding or receipt is issued."""
    prior, stage, state = map(Path, (prior, stage, state))
    root = prior.parent
    _require(
        prior.name.startswith("portfolio-v")
        and prior.name[11:].isdigit()
        and stage.parent == root
        and stage.name.startswith(".receipt-")
        and stage.name.endswith("-stage")
        and stage.resolve() == stage
        and state.resolve() == state
        and state.parent == root
        and state.name.startswith("private-v")
        and not stage.stat().st_mode & 0o077,
        "paths",
    )
    version = int(prior.name[11:]) + 1
    destination = root / f"portfolio-v{version}"
    _require(not destination.exists() and not destination.is_symlink(), "destination")
    paths = [
        base / name
        for base in (prior, stage)
        for name in ("portfolio.json", "graph.json", "queue.json")
    ]
    raw = [_read(path.parent, path.name) for path in paths]
    old, before, old_queue, new, after, queue = [
        json.loads(x, object_pairs_hook=_unique) for x in raw
    ]
    rows = {r["task"]: r for r in old["ci"]}
    fresh = [r for r in new["ci"] if _canonical(rows.get(r["task"])) != _canonical(r)]
    binding = expiry_marker(root, old["ci"], fresh, clock())
    changes = {r["task"]: r["observed_at"] for r in fresh}
    _require(
        _canonical(
            dict(
                old,
                ci=[
                    dict(r, observed_at=changes[r["task"]]) if r["task"] in changes else r
                    for r in old["ci"]
                ],
            )
        )
        == _canonical(new),
        "manifest delta",
    )
    _require(
        before["manifest_digest"] == sha256(raw[0]).hexdigest()
        and after["manifest_digest"] == sha256(raw[3]).hexdigest(),
        "manifest identity",
    )
    imported = load(stage / "portfolio.json")
    _require(
        _canonical(imported) == _canonical(after)
        and _canonical(project(after)) == _canonical(queue)
        and _canonical(project(before)) == _canonical(old_queue),
        "projection",
    )
    _compare(before, after, old_queue, queue, changes)
    snapshot = after["snapshot_digest"]
    enrollment_report = enrollment.inspect_enrollment(state, after, complete=True)
    history = followup_history.audit(state, snapshot, _read_json(state / "latest.json"))
    review = _read_json(state / "review.json")
    _require(
        review["snapshot"] == snapshot
        and review["approval"] is None
        and review["dispatch_authorized"] is False,
        "control scope",
    )
    controls = Counter(review["coverage"].values())
    controls.update(row["outcome"] for row in review["shared"].values())
    # Publication serializes the importer's insertion order, not the staged
    # graph file's sorted key order. Equal JSON objects can have different pins.
    future = dict(imported, manifest=str(destination / "portfolio.json"))
    pair = (
        sha256(json.dumps(future, indent=2, allow_nan=False).encode()).hexdigest(),
        sha256(raw[5]).hexdigest(),
    )
    bindings = dict(
        graph_queue=connected_fixture.BINDINGS.get(snapshot) == pair,
        selection_history=enrollment.SUCCESSORS.get(snapshot) == pair,
        sdk_followups=snapshot in enrollment.FOLLOWUP_SNAPSHOTS,
        media=snapshot in media_delivery.REVIEWED_SNAPSHOTS,
    )
    _require(
        enrollment.inspect_enrollment(state, after, complete=True) == enrollment_report
        and followup_history.audit(state, snapshot, _read_json(state / 'latest.json')) == history
        and _canonical(_read_json(state / 'review.json')) == _canonical(review)
        and _canonical(project(after)) == _canonical(queue)
        and not destination.exists() and not destination.is_symlink(),
        'changed rehearsal',
    )
    now = clock()
    _require(
        json.dumps(load(stage / "portfolio.json")) == json.dumps(imported)
        and binding == expiry_marker(root, old["ci"], fresh, now)
        and raw == [_read(path.parent, path.name) for path in paths],
        "changed inputs",
    )
    plan = renewal_plan(after, snapshot, now)
    _require(all(b["phase"] != "expired" for b in plan["batches"]), "expired candidate")
    return dict(
        snapshot=snapshot,
        graph=pair[0],
        queue=pair[1],
        changes=len(changes),
        selection=enrollment_report["selection"],
        starts=enrollment_report["starts"],
        followups=history,
        reported_controls=dict(controls),
        bindings=bindings,
        missing=sorted(k for k, v in bindings.items() if not v),
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )
