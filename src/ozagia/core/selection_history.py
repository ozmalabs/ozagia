"""Match every v76 scheduler selection to durable evidence before further admission."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from ozagia.core.candidate_history import CandidateHistory, identity
from ozagia.core.connected_fixture import REFRESH, SNAP, V76
from ozagia.core.control_ledger import Controls
from ozagia.core.followup_history import COUNTS, PREFIX
from ozagia.core.migration_delivery import BASE
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.work_generation import StartHistory, digest

LEGACY_ROWS = "fda52a3ce7f645d7be439f0801fdba6ab14227016d2c53ba34bcf72ab1b9c27a"
LEGACY_EVENTS = "99b55b01847249cf127dbd9b38608c45bc4cce9bcf94c352ccce80780adba291"


def candidate_id(snapshot, task, version):
    require("!" not in task)
    return task + "!" + identity(snapshot, task, version)


def select_candidate(state, snapshot, items, done, jobs, allocate):
    """Keep original task order for scheduler ties, with the version in the durable ID."""
    names = {candidate_id(snapshot, item["id"], jobs[item["id"]][0]): item["id"] for item in items}
    require(len(names) == len(items) == len(set(names.values())))
    log = state / "stream-events.jsonl"
    require(log.resolve() == log and log.stat().st_nlink == 1)
    with log.open("rb") as events:
        for line in events:
            require(line.endswith(b"\n"))
            event = json.loads(line, object_pairs_hook=_unique)
            if event["snapshot"] == snapshot:
                require(not names.keys() & set(event["selected"]))
    batch = [dict(item, id=name) for item, name in zip(items, names, strict=True)]
    result = allocate(batch, done)
    picked = result["selected"]
    require(
        result["dispatch_authorized"] is False and isinstance(picked, list) and len(picked) <= 1
    )
    if not picked:
        return []
    (key,) = picked
    require(key in names)
    require(log.resolve() == log and log.stat().st_nlink == 1)
    count = 0
    last = None
    with log.open("rb") as events:
        for line in events:
            require(line.endswith(b"\n"))
            last = json.loads(line, object_pairs_hook=_unique)
            if last["snapshot"] == snapshot and key in last["selected"]:
                count += 1
    require(
        count == 1
        and last["snapshot"] == snapshot
        and last["selected"] == [key]
        and digest({k: v for k, v in last.items() if k != "now_ms"}) == digest(result)
        and last["dispatch_authorized"] is False
        and digest(last["remaining"]["stream/" + names[key].split(":")[0] + "/suite"])
        == digest(dict(slots=0, heavy=0))
    )
    return [names[key]]


def candidate_groups(snapshot, rows, events):
    """Separate the exact historical sets from individually identifiable new selections."""
    tasks = {v["task"] for v in rows.values()}
    historical = []
    versioned = set()
    for event in events:
        for key in event["selected"]:
            if key in tasks:
                historical.append(event)
            elif "!" in key:
                task, record = key.rsplit("!", 1)
                require(record in rows and record not in versioned and task == rows[record]["task"])
                versioned.add(record)
    legacy = {k: v for k, v in rows.items() if k not in versioned}
    require(digest(legacy) == LEGACY_ROWS and digest(historical) == LEGACY_EVENTS)
    groups = {}
    for record, item in rows.items():
        task = item["task"]
        require(record == identity(snapshot, task, item["version"]))
        key = task if record in legacy else candidate_id(snapshot, task, item["version"])
        groups.setdefault(key, []).append(digest([record, item]))
    return groups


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


BASELINE = "ozma-sdk:storage:baseline"
OWNER_TEST = "conformance/suites/core/test_storage_reference.py"
OWNER_SHA = "1bdc3491969c14e13427c874a6847cc6e48a157df0d33b9c84edda061e39d23d"


def storage_parents(rows, events, *, review=None):
    """Reconstruct triggers at selection time, then check all eventual consumers at drain."""
    position = {key: i for i, event in enumerate(events) for key in event["selected"]}
    consumers = {}
    checks = {}
    baseline = None
    for name, row in rows.items():
        key = Path(name).stem.removeprefix("probe-")
        if key == "storage-suite":
            baseline = row
        elif not name.startswith("probe-"):
            checks[key] = row
        elif (
            row["outcome"] == "survived"
            and row["probe"].get("source") == "tools/storage_reference.py"
            and "modules" in row["probe"]
        ):
            probe = dict(
                row["probe"],
                modules=["test_storage_reference"],
                exclude=[],
                test=OWNER_TEST,
                test_sha256=OWNER_SHA,
            )
            shared = sha256(json.dumps(probe, sort_keys=True).encode()).hexdigest()
            require(key in position)
            consumers.setdefault(shared, {})[key] = dict(task=row["task"], record=name)

    def earlier(key, parents):
        require(key in position)
        prior = sorted(p for p in parents if position[p] < position[key])
        require(prior)
        return prior

    result = {}
    if baseline is not None:
        result[BASELINE] = earlier(BASELINE, [p for group in consumers.values() for p in group])
    for key, row in checks.items():
        require(
            baseline is not None
            and key in consumers
            and digest(row["probe"]["inputs"]) == digest(baseline["inputs"])
        )
        result[key] = earlier(key, consumers[key])
    if review is not None:
        require(set(review) == set(consumers) == set(checks))
        for key, group in consumers.items():
            item = review[key]
            require(
                item["outcome"] == checks[key]["outcome"]
                and sorted(map(digest, item["parents"])) == sorted(map(digest, group.values()))
            )
    return result


def audit(state, graph, *, recover_owner=None):
    snapshot = graph["snapshot_digest"]
    if snapshot in (SNAP, REFRESH):
        return None  # Earlier portfolios contain pre-journal enrollments.
    if snapshot != V76:
        from ozagia.core.enrollment import audit_successor

        return audit_successor(state, graph, recover_owner)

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
    log = state / "stream-events.jsonl"
    require(log.resolve() == log and log.stat().st_nlink == 1)
    events = []
    with log.open("rb") as stream:
        for line in stream:
            require(line.endswith(b"\n"))
            event = json.loads(line, object_pairs_hook=_unique)
            if event["snapshot"] == snapshot and event["selected"]:
                events.append(event)
    grouped = candidate_groups(snapshot, candidates.rows, events)
    for task, versions in grouped.items():
        add(task, task.split(":")[0], ["suite"], ["shared:join"], versions)

    controls = Controls(state, snapshot, BASE, allow_prepared=recover_owner is not None)
    require(controls.path.is_file() and controls.marker.is_file())
    records = {
        name: load(name) if checksum is not None else controls.prepared["result"]
        for name, checksum in controls.entries.items()
    }
    triggers = storage_parents(
        records, events, review=load("review.json")["shared"] if recover_owner is None else None
    )
    for name, checksum in controls.entries.items():
        prepared = controls.prepared if checksum is None else None
        if prepared:
            require(prepared["name"] == name)
            checksum = prepared["product"]
        key = Path(name).stem.removeprefix("probe-")
        if name.startswith("probe-"):
            task = records[name]["task"]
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
        add(key, project, ["coverage"], parents + triggers.get(key, []), [checksum])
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
    binding = reconcile(expected, events)
    if controls.prepared:
        controls.publish(recover_owner)
    return binding
