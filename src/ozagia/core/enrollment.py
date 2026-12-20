"""Read-only reconciliation for new, fully journaled portfolios. No snapshot grants."""

import json
import re

from ozagia.core.candidate_history import CandidateHistory
from ozagia.core.connected_fixture import REFRESH, SNAP, V76
from ozagia.core.control_ledger import Controls
from ozagia.core.followup_history import PREFIX, inspect
from ozagia.core.migration_delivery import BASE
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.selection_history import candidate_id, reconcile
from ozagia.core.stream_host import _plan_history, _plans
from ozagia.core.work_generation import StartHistory, digest


def require(ok):
    if not ok:
        raise ValueError("incomplete or inconsistent portfolio enrollment")


def inspect_enrollment(state, graph):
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
        require(task in tasks and row["revision"] == BASE and controls.path.exists())
        name = candidate_id(snapshot, task, row["version"])
        add(name, task.split(":")[0], ["suite"], ["shared:join"], [key, row])
        if row.get("status") in ("suite_passed", "review_required"):
            parents.setdefault(task, []).append(name)

    def parent(task):
        # A task-only reference cannot distinguish two successful versions.
        require(len(parents.get(task, ())) == 1)
        return parents[task][0]

    baseline = "ozma-sdk:storage:baseline"
    for name, checksum in controls.entries.items():
        key = name.split("/")[-1].removesuffix(".json").removeprefix("probe-")
        if checksum is None:
            require(controls.prepared and controls.prepared["name"] == name)
            checksum = controls.prepared["product"]
            row = controls.prepared["result"]
        else:
            row = load(name)
        if name.startswith("probe-"):
            task = row["task"]
            add(key, task.split(":")[0], ["coverage"], [parent(task)], checksum)
        elif key == "storage-suite":
            add(baseline, "ozma-sdk", ["coverage"], ["shared:join"], checksum)
        else:
            add(key, "ozma-sdk", ["coverage"], [baseline], checksum)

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
    return dict(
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
