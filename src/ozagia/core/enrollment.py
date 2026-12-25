"""Read-only reconciliation for new, fully journaled portfolios. No snapshot grants."""

import json
import re
from hashlib import sha256

from ozagia.core.candidate_history import CandidateHistory
from ozagia.core.connected_fixture import REFRESH, SNAP, V76, V77, V78, V79, V80, V81, V82
from ozagia.core.control_ledger import Controls
from ozagia.core.followup_history import COUNTS, PREFIX, inspect
from ozagia.core.migration_delivery import BASE
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.selection_history import candidate_id, reconcile, storage_parents
from ozagia.core.stream_host import _plan_history, _plans
from ozagia.core.work_generation import StartHistory, digest

# Independent review must explicitly enroll each receipt-only successor.
# Keys are snapshot digests; values are exact graph/queue SHA-256 pairs.
SUCCESSORS = {V77: ('436438809a8f72b27f0945cfc7d85c536a39eee808e5e470af80b905f8cc90b2',
                    '21ac090472abae31421d8da51ee111b9c3b4e17c1f0216717616a28a1ecd6e2e')}
SUCCESSORS[V78] = ('c9daa80a7e324d0df71ea22047db08b2a716a365757f70ac1fe2e29e299b6793',
                   'f21a4e727c758f2bbac596264df34e2f1239677e4c56747d626658b2579af6ec')
SUCCESSORS[V79] = ('fe3a3ff682b83785feafe454dc21fdd8ca8166b04c44a5606298d0fd375a30fd',
                   'b80842071db15157c27e7d50b69025f1f1eeb0d42831ef30a19141e5b5337220')
SUCCESSORS[V80] = ('2aec040f04f7b5a1adfcba80b7f71eef5eb650f5e7df6951e9d0d58c7441d496',
                   '5b6b3d46105bb777acf8ff5d0923a98dfaca9219e1898a7570af05e63cecf874')
SUCCESSORS[V81] = ('b265579d1b1abd5dece39a2a33b74af0d9b56d7d1afc058b2f684d10f18119cd',
                   'f0b3d9e714d5a3ad02bd08df637b68a7f87fedfca3dd40c748d4f52bd2512aec')
SUCCESSORS[V82] = ('c506a4ae5d2b4d03390085a7ce18157b42fd85d96102401ea226436ed7ee7a0b',
                   '70fa1edc636a8689bf17da1a9620f6197a69389432adf3fa41be99d875318d19')
FOLLOWUP_SNAPSHOTS = frozenset({V77, V78, V79, V80, V81, V82})
SUITES = {PREFIX + k: v for k, v in {**COUNTS, "C1": 12, "C2": 16, "Q1": 18}.items()}
PROBES = {"ozma-sdk:meta:G07", "ozma-sdk:meta:G08"}
CONTROL_SET = "67ebd6556780a397e0cc7651f8fda19ef1becbcbb3c004ae80efd4db65f2dacb"


def compatible(snapshot, pair):
    from ozagia.core.connected_fixture import BINDINGS
    from ozagia.core.media_delivery import REVIEWED_SNAPSHOTS

    return (
        isinstance(pair, tuple)
        and len(pair) == 2
        and all(re.fullmatch("[0-9a-f]{64}", x) for x in pair)
        and snapshot not in (SNAP, REFRESH, V76)
        and snapshot in FOLLOWUP_SNAPSHOTS
        and snapshot in REVIEWED_SNAPSHOTS
        and snapshot in SUCCESSORS
        and SUCCESSORS[snapshot] == pair == BINDINGS.get(snapshot)
    )


def require_complete(report, inventory, probes, followups):
    require(report["joined"] and not report["pending_followups"] and not report["held_followups"])
    require(set(followups) == set(COUNTS) and set(inventory) == SUITES.keys() | PROBES)
    for task, (record, row) in inventory.items():
        require(record["status"] == row["status"] and row["task"] == task)
        if task in SUITES:
            require(
                row["status"]
                in (
                    ("suite_passed", "suite_reused") if task == PREFIX + "Q1" else ("suite_passed",)
                )
                and type(row["evidence"]["result"]["count"]) is int
                and row["evidence"]["result"]["count"] == SUITES[task]
            )
        else:
            require(row["status"] == "review_required")
    require(len(probes) == 66 and digest(sorted(probes)) == CONTROL_SET)


def require(ok):
    if not ok:
        raise ValueError("incomplete or inconsistent portfolio enrollment")


def inspect_enrollment(state, graph, *, complete=False):
    """Check the current prefix without creating directories, enrolling files or replaying work."""
    snapshot = graph["snapshot_digest"]
    require(re.fullmatch("[0-9a-f]{64}", snapshot))
    require(snapshot not in (SNAP, REFRESH, V76))

    def load(name):
        return json.loads(_read(state, name), object_pairs_hook=_unique)

    events = []
    log = state / "stream-events.jsonl"
    require(log.resolve() == log and log.is_file() and log.stat().st_nlink == 1)
    with log.open("rb") as stream:
        for line in stream:
            require(line.endswith(b"\n"))
            event = json.loads(line, object_pairs_hook=_unique)
            if event["snapshot"] == snapshot:
                require(
                    isinstance(event["selected"], list) and event["dispatch_authorized"] is False
                )
                if event["selected"]:
                    events.append(event)
    expected = {}

    def add(key, project, streams, parents, record):
        require(key not in expected)
        expected[key] = dict(
            count=1,
            streams=["stream/" + project + "/" + s for s in streams],
            parents=sorted(parents),
            records=[digest(record)],
        )

    plans = _plans(graph)
    out = state / ("plans-" + snapshot)
    require(plans and not out.is_symlink())
    if out.exists():
        starts, rows = _plan_history(state, graph, plans)
        for key, row in rows.items():
            add(key, plans[key][0]["id"], ["plan"], [], row)
        if "shared:join" in starts:
            add("shared:join", "ozagia", ["join"], plans, load(out.name + "/shared.json"))

    candidates = CandidateHistory(state, snapshot, None)
    controls = Controls(state, snapshot, BASE, allow_prepared=True)
    require(not candidates.legacy and (not controls.entries or controls.path.exists()))
    if candidates.path.exists():
        require(_read(state, candidates.marker.name) == snapshot.encode())
    parents = {}
    tasks = {task["id"] for task in graph["tasks"]}
    for key, row in candidates.rows.items():
        task = row["task"]
        require(
            task in tasks
            and task in SUITES.keys() | PROBES
            and row["revision"] == BASE
            and controls.path.exists()
        )
        name = candidate_id(snapshot, task, row["version"])
        add(name, task.split(":")[0], ["suite"], ["shared:join"], [key, row])
        if row.get("status") in ("suite_passed", "review_required"):
            parents.setdefault(task, []).append(name)

    def parent(task):
        # A task-only reference cannot distinguish two successful versions.
        require(len(parents.get(task, ())) == 1)
        return parents[task][0]

    baseline = "ozma-sdk:storage:baseline"
    probes = []
    control_rows = {}
    for name, checksum in controls.entries.items():
        key = name.split("/")[-1].removesuffix(".json").removeprefix("probe-")
        if checksum is None:
            require(controls.prepared and controls.prepared["name"] == name)
            checksum = controls.prepared["product"]
            row = controls.prepared["result"]
        else:
            row = load(name)
        control_rows[name] = row
        probes.append(
            [
                row.get("task", "shared"),
                sha256(json.dumps(row.get("probe"), sort_keys=True).encode()).hexdigest(),
            ]
        )
        if name.startswith("probe-"):
            task = row["task"]
            add(key, task.split(":")[0], ["coverage"], [parent(task)], checksum)
        elif key == "storage-suite":
            add(baseline, "ozma-sdk", ["coverage"], ["shared:join"], checksum)
        else:
            add(key, "ozma-sdk", ["coverage"], [baseline], checksum)

    triggers=storage_parents(control_rows,events,review=load('review.json')['shared'] if complete else None)
    for key,dependencies in triggers.items():
        expected[key]['parents']=sorted(expected[key]['parents']+dependencies)
    latest = load("latest.json") if (state / "latest.json").exists() else {}
    if latest.get("snapshot") != snapshot:
        latest = dict(snapshot=snapshot, candidates={})
    eligible, followups = inspect(state, snapshot, latest)
    for name, row in followups.items():
        task = PREFIX + name
        source = latest["candidates"][task]["record"].removesuffix(".json")
        require(parent(task) == task + "!" + source)
        add(name, "ozma-sdk-coherence", ["suite"], [parent(task)], row)

    folder = state / ("generated-" + snapshot)
    starts = state / ("starts-" + snapshot)
    marker = starts.with_suffix(".initialized")
    generated = {}
    require(not any(p.is_symlink() for p in (folder, starts, marker)))
    if any(p.exists() for p in (folder, starts, marker)):
        require(
            folder.is_dir() and starts.is_dir() and _read(state, marker.name) == snapshot.encode()
        )
        StartHistory(state, snapshot, readonly=True).audit(folder)
        generated = {p.stem: load(folder.name + "/" + p.name) for p in folder.glob("*.json")}
        for key, row in generated.items():
            scope = row["scope"]
            load(starts.name + "/" + key)
            for dep, checksum in scope["parents"].items():
                require(
                    dep in generated
                    and generated[dep]["status"] == "observed"
                    and generated[dep]["digest"] == checksum
                )
            add(key, scope["project"], ["review", "suite"], ["shared:join", *scope["parents"]], row)
    report = dict(
        snapshot=snapshot,
        selection=reconcile(expected, events),
        pending_followups=sorted(eligible - followups.keys()),
        held_followups=sorted(k for k, v in followups.items() if v["status"] != "review_required"),
        starts=len(expected),
        joined="shared:join" in expected,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )
    if complete:
        require(
            controls.prepared is None and candidates.path.exists() and marker.exists() and generated
        )
        require(
            all(
                row.get("status") in ("suite_passed", "suite_reused", "review_required")
                for row in candidates.rows.values()
            )
        )
        # Historical blocked versions remain evidence. Only active jobs must be observed.
        work = load("worklist.json")
        require(
            work["snapshot"] == snapshot
            and work["dispatch_authorized"] is False
            and work["approval"] is None
            and work["jobs"]
            and not work["deferred"]
            and all(
                key in generated and generated[key]["status"] == job["status"] == "observed"
                for key, job in work["jobs"].items()
            )
        )
        inventory = {}
        for task, packet in latest["candidates"].items():
            if packet.get("record"):
                key = packet["record"].removesuffix(".json")
                require(key in candidates.rows and candidates.rows[key]["task"] == task)
                inventory[task] = (candidates.rows[key], load(key + ".json"))
        require_complete(report, inventory, probes, followups)
    return report


def audit_successor(state, graph, recover_owner):
    from ozagia.core.connected_fixture import BINDINGS

    snapshot = graph["snapshot_digest"]
    require(compatible(snapshot, BINDINGS.get(snapshot)))
    report = inspect_enrollment(state, graph, complete=recover_owner is None)
    if recover_owner is not None:
        controls = Controls(state, snapshot, BASE, allow_prepared=True)
        if controls.prepared:
            controls.publish(recover_owner)
            require(inspect_enrollment(state, graph) == report)
    return report["selection"]
