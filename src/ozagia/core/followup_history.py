"""Reconcile SDK follow-up selections before invoking or consuming a callback."""

from hashlib import sha256
import json
import re

from ozagia.core.connected_fixture import V76
from ozagia.core.migration_delivery import BASE
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.work_generation import digest, _publish

PREFIX = "ozma-sdk-coherence:sdk-coherence-01:"
COUNTS = {"C0": 4, "C3": 2, "D0.1": 20}
PARENTS = {
    "C0": "1efd3244cb4d994c51f83a54fbb8ebdf6458d38c9a238583ee4b46003e568c9a",
    "C3": "cec9eb7f7ef21a84cc327e32ba6af4aa796b3899f81e203ba0e97b09da09e5b9",
    "D0.1": "240bdb9723b139e8f48c898c1ae33a3461038716b8030e6444fdda648c3e5ff3",
}
RECORDS = {
    "C0": "8c591a6be8233d1454af16b44d114f51eacb5e349d7926282dcda826ba5cc61a",
    "C3": "0413adbed07595fe15dd78bc3ac4cc6f1aee9a7bec512372ea0ec411d4a584dc",
    "D0.1": "c939b44915a0630b2d900c11266c84c1d19481dd77a853cc138e74c4020bc44c",
}
EVIDENCE = {
    "C0": "c45f794ad683c6e61aa52d3728dbbb36f84fcfa8bc21d7563d088b7d3de3a137",
    "C3": "83ce53067858c2672a00743804b02b2deb6e3f663d06e4fa6cac2f931a2b1f4b",
    "D0.1": "d23235d2a19d18c29bfd6f97dd2c1b9aab50cbc1d6a3877f48e83a980de7cafd",
}


def require(ok):
    if not ok:
        raise ValueError("reconcile SDK follow-up history")


def starts(state, snapshot):
    log = state / "stream-events.jsonl"
    require(log.resolve() == log and log.is_file() and log.stat().st_nlink == 1)
    selected = set()
    with log.open("rb") as events:
        for line in events:
            require(line.endswith(b"\n"))
            event = json.loads(line, object_pairs_hook=_unique)
            if event["snapshot"] != snapshot:
                continue
            ids = event["selected"]
            require(isinstance(ids, list) and all(isinstance(k, str) for k in ids))
            keys = set(ids).intersection(COUNTS)
            if not keys:
                continue
            require(
                len(ids) == 1
                and not selected.intersection(keys)
                and event["dispatch_authorized"] is False
                and digest(event["remaining"]["stream/ozma-sdk-coherence/suite"])
                == digest(dict(slots=0, heavy=0))
            )
            selected.update(keys)
    return selected


def evidence(name, value):
    result = dict(value)
    if name == "C3":
        tap = result.pop("report")
        require(digest(result) == EVIDENCE[name])
        duration = r"[0-9]+(?:\.[0-9]+)?"
        expected = "TAP version 13\n"
        for i, test in enumerate(result["tests"], 1):
            expected += f"# Subtest: {re.escape(test)}\nok {i} - {re.escape(test)}\n  ---\n  duration_ms: {duration}\n  [.]{{3}}\n"
        expected += (
            r"1\.\.3"
            + "\n# tests 3\n# suites 0\n# pass 3\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n# duration_ms "
            + duration
            + "\n"
        )
        require(re.fullmatch(expected, tap))
    require(digest(result) == EVIDENCE[name])


def inspect(state, snapshot, latest):
    require(latest["snapshot"] == snapshot)
    folder = state / ("shared-" + snapshot)
    selected = starts(state, snapshot)
    require(
        not folder.is_symlink()
        and {p.name for p in folder.glob("followup-*")}
        == {"followup-" + n + ".json" for n in selected}
    )
    if snapshot == V76:
        require(selected == set(RECORDS))
    records = {}
    eligible = set()
    for name, count in COUNTS.items():
        task = PREFIX + name
        row = latest["candidates"].get(task)
        if not row or row["disposition"] != "suite_passed" or row["revision"] != BASE:
            require(name not in selected)
            continue
        require(re.fullmatch("[0-9a-f]{64}\\.json", row["record"]))
        raw = _read(state, row["record"])
        parent = json.loads(raw, object_pairs_hook=_unique)
        suite = parent["evidence"]
        require(
            all(
                x["snapshot"] == snapshot
                and x["task"] == task
                and x["status"] == "suite_passed"
                and x["dispatch_authorized"] is False
                for x in (parent, suite)
            )
            and suite["approval"] is None
            and suite["revision"] == BASE
            and suite["executed"] is True
            and suite["result"]["count"] == count
            and not suite["result"]["errors"]
            and not suite["result"]["failures"]
        )
        if snapshot == V76:
            require(sha256(raw).hexdigest() == PARENTS[name])
        eligible.add(name)
        if name not in selected:
            continue
        raw = _read(folder, "followup-" + name + ".json")
        if snapshot == V76:
            require(sha256(raw).hexdigest() == RECORDS[name])
        saved = json.loads(raw, object_pairs_hook=_unique)
        status = saved["status"]
        require(status in ("interrupted", "blocked", "review_required"))
        expected = dict(
            snapshot=snapshot,
            task=task,
            revision=BASE,
            approval=None,
            dispatch_authorized=False,
            status=status,
        )
        if status == "review_required":
            evidence(name, saved["evidence"])
            expected["evidence"] = saved["evidence"]
        require(digest(saved) == digest(expected))
        records[name] = dict(record=sha256(raw).hexdigest(), parent=digest(parent), status=status)
    return eligible, records


def advance(state, graph, result, allocate, sdk, git, callbacks):
    from ozagia.core.stream_host import job

    snapshot = graph["snapshot_digest"]
    eligible, records = inspect(state, snapshot, result)
    require(callbacks.keys() == COUNTS.keys())
    pending = eligible - records.keys()
    statuses = {k: v["status"] for k, v in records.items()}
    if not pending:
        return False, statuses
    jobs = [
        job(n, "ozma-sdk-coherence", "suite", [PREFIX + n], heavy=True, pools=["offline", "sdk"])
        for n in sorted(pending)
    ]
    selection = allocate(jobs, {PREFIX + n for n in eligible})
    ids = selection["selected"]
    require(
        selection["dispatch_authorized"] is False
        and len(ids) <= 1
        and set(ids) <= pending
        and starts(state, snapshot) == records.keys() | set(ids)
    )
    for name in ids:
        path = state / ("shared-" + snapshot) / ("followup-" + name + ".json")
        require(not path.exists() and not path.is_symlink())
        row = dict(
            task=PREFIX + name,
            revision=BASE,
            snapshot=snapshot,
            status="interrupted",
            approval=None,
            dispatch_authorized=False,
        )
        _publish(path, row)
        try:
            value = callbacks[name](sdk, git)
            evidence(name, value)
        except Exception:
            _publish(path, dict(row, status="blocked"))
            statuses[name] = "blocked"
            continue
        _publish(path, dict(row, status="review_required", evidence=value))
        statuses[name] = "review_required"
    return bool(ids), statuses


def audit(state, snapshot, latest):
    eligible, records = inspect(state, snapshot, latest)
    review = json.loads(_read(state, "review.json"), object_pairs_hook=_unique)
    require(
        eligible == records.keys()
        and all(v["status"] == "review_required" for v in records.values())
        and review["snapshot"] == snapshot
        and review["approval"] is None
        and review["dispatch_authorized"] is False
        and review["followup"] == dict.fromkeys(records, "review_required")
    )
    return digest(records)


def attention(state, snapshot):
    if not (state / "latest.json").exists() or not (state / "review.json").exists():
        return {}
    latest = json.loads(_read(state, "latest.json"), object_pairs_hook=_unique)
    if latest["snapshot"] != snapshot:
        return {}
    _, records = inspect(state, snapshot, latest)
    return {
        "followup:" + k: v["status"] for k, v in records.items() if v["status"] != "review_required"
    }
