"""Match every v76 scheduler selection to durable evidence before further admission."""

from collections import Counter
import json
from pathlib import Path

from ozagia.core.candidate_history import CandidateHistory
from ozagia.core.connected_fixture import V76
from ozagia.core.control_ledger import Controls
from ozagia.core.followup_history import COUNTS, PREFIX
from ozagia.core.migration_delivery import BASE
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.work_generation import StartHistory, digest


def require(ok):
    if not ok:
        raise ValueError("reconcile scheduler selections before admission")


def reconcile(expected, events):
    """Repeated candidate IDs represent distinct versioned records, never repeatable callbacks."""
    counts = Counter()
    timeline = []
    for event in events:
        ids = event["selected"]
        require(
            event["dispatch_authorized"] is False
            and isinstance(ids, list)
            and all(isinstance(k, str) for k in ids)
            and len(set(ids)) == len(ids) <= 4
        )
        if not ids:
            continue
        active = {
            k for k, v in event["remaining"].items() if k.startswith("stream/") and v["slots"] == 0
        }
        require(len(ids) == len(active))
        for key in ids:
            require(key in expected)
            item = expected[key]
            matches = active.intersection(item["streams"])
            require(
                len(matches) == 1
                and counts[key] < item["count"]
                and all(counts[p] for p in item["parents"])
            )
            active.remove(matches.pop())
        counts.update(ids)
        timeline.append(ids)
    require(dict(counts) == {k: v["count"] for k, v in expected.items()})
    return digest([expected, timeline])


def audit(state, graph):
    snapshot = graph["snapshot_digest"]
    if snapshot != V76:
        return None  # Earlier portfolios contain pre-journal enrollments.

    def load(name):
        return json.loads(_read(state, name), object_pairs_hook=_unique)

    expected = {}

    def add(key, project, streams, parents=(), records=()):
        require(key not in expected and records)
        expected[key] = dict(
            count=len(records),
            streams=["stream/" + project + "/" + s for s in streams],
            parents=sorted(parents),
            records=sorted(records),
        )

    plans = []
    for member in graph["members"]:
        for plan in member["plans"]:
            key = member["id"] + ":" + plan["id"]
            add(key, member["id"], ["plan"], records=[plan["digest"]])
            plans.append(key)
    add(
        "shared:join",
        "ozagia",
        ["join"],
        plans,
        [digest(load("plans-" + snapshot + "/shared.json"))],
    )
    candidates = CandidateHistory(state, snapshot, None)
    require(not candidates.legacy and candidates.path.is_file() and candidates.marker.is_file())
    grouped = {}
    for key, item in candidates.rows.items():
        grouped.setdefault(item["task"], []).append(digest([key, item]))
    for task, versions in grouped.items():
        add(task, task.split(":")[0], ["suite"], ["shared:join"], versions)

    controls = Controls(state, snapshot, BASE)
    require(controls.path.is_file() and controls.marker.is_file())
    for name, checksum in controls.entries.items():
        key = Path(name).stem.removeprefix("probe-")
        if name.startswith("probe-"):
            task = load(name)["task"]
            project = task.split(":")[0]
            parents = [task]
        else:
            project = "ozma-sdk"
            baseline = "ozma-sdk:storage:baseline"
            if key == "storage-suite":
                key = baseline
                parents = ["shared:join"]
            else:
                parents = [baseline]
        add(key, project, ["coverage"], parents, [checksum])
    for name in COUNTS:
        record = load("shared-" + snapshot + "/followup-" + name + ".json")
        add(name, "ozma-sdk-coherence", ["suite"], [PREFIX + name], [digest(record)])

    folder = state / ("generated-" + snapshot)
    require(
        (state / ("starts-" + snapshot)).is_dir()
        and _read(state, "starts-" + snapshot + ".initialized") == snapshot.encode()
    )
    history = StartHistory(state, snapshot)
    history.audit(folder)
    rows = {p.stem: load(folder.name + "/" + p.name) for p in folder.glob("*.json")}
    for key, row in rows.items():
        scope = row["scope"]
        for parent, value in scope["parents"].items():
            require(
                parent in rows
                and rows[parent]["status"] == "observed"
                and rows[parent]["digest"] == value
            )
        add(
            key,
            scope["project"],
            ["review", "suite"],
            ["shared:join", *scope["parents"]],
            [digest(row)],
        )
    log = state / "stream-events.jsonl"
    require(log.resolve() == log and log.stat().st_nlink == 1)
    with log.open("rb") as stream:

        def events():
            for line in stream:
                require(line.endswith(b"\n"))
                event = json.loads(line, object_pairs_hook=_unique)
                if event["snapshot"] == snapshot:
                    yield event

        return reconcile(expected, events())
