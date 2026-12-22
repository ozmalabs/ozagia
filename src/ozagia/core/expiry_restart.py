"""Read-only inspection of a published successor under an expiry pause."""

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from ozagia.core.connected_fixture import BINDINGS
from ozagia.core.receipt_refresh import confirm_publication, expiry_marker
from ozagia.core.review_portfolio import current_portfolio
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.round_owner import check_lock


def _require(condition, detail):
    if not condition:
        raise ValueError("Invalid expiry restart " + detail)


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def inspect_restart(root, *, previous, snapshot, marker, pid, load, project, clock):
    """Validate the published successor and paused watcher without changing either."""
    root = Path(root)
    _require(root.is_absolute() and root.resolve() == root, "root")
    _require(type(pid) is int and pid > 1, "pid")
    _require(
        all(
            type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
            for value in (previous, snapshot)
        ),
        "digest pins",
    )

    state = root / "ozagia-rounds"
    status_raw = _read(state, "event-status.json")
    status = json.loads(status_raw, object_pairs_hook=_unique)
    fd = status.get("owner_fd")
    _require(
        status.get("phase") == "paused"
        and type(status.get("pid")) is int
        and status["pid"] == pid
        and type(fd) is int
        and fd >= 3,
        "paused owner",
    )

    def guard():
        check_lock(state / "event.lock", fd, pid=pid)
        _require(_read(state, "event-status.json") == status_raw, "changed owner")
        _require(not (state / "STOP").exists() and not (state / "STOP").is_symlink(), "STOP")
        _require(not any(state.glob("*" + snapshot + "*")), "successor journal")
        for line in _read(state, "stream-events.jsonl").splitlines():
            _require(
                json.loads(line, object_pairs_hook=_unique)["snapshot"] != snapshot,
                "successor event",
            )

    guard()
    folder = current_portfolio(root)
    version = int(folder.name[11:])
    _require(version > 75 and folder.is_dir() and not folder.is_symlink(), "successor")
    prior = root / f"portfolio-v{version - 1}"

    before_raw = _read(prior, "portfolio.json")
    prior_graph = _read(prior, "graph.json")
    prior_queue = _read(prior, "queue.json")
    before = json.loads(before_raw, object_pairs_hook=_unique)
    baseline = json.loads(prior_graph, object_pairs_hook=_unique)
    _require(
        BINDINGS.get(previous) == (sha256(prior_graph).hexdigest(), sha256(prior_queue).hexdigest())
        and baseline["snapshot_digest"] == previous
        and baseline["manifest_digest"] == sha256(before_raw).hexdigest()
        and baseline["manifest"] == str(prior / "portfolio.json"),
        "previous pin",
    )

    count = confirm_publication(folder, snapshot)
    manifest_raw = _read(folder, "portfolio.json")
    graph_raw = _read(folder, "graph.json")
    queue_raw = _read(folder, "queue.json")
    after = json.loads(manifest_raw, object_pairs_hook=_unique)
    graph = json.loads(graph_raw, object_pairs_hook=_unique)
    queue = json.loads(queue_raw, object_pairs_hook=_unique)
    _require(
        graph["snapshot_digest"] == snapshot and queue["snapshot_digest"] == snapshot,
        "published snapshot",
    )

    old_rows = {row["task"]: row for row in before["ci"]}
    changes = {
        row["task"]: row
        for row in after["ci"]
        if _canonical(row) != _canonical(old_rows.get(row["task"]))
    }
    _require(len(changes) == count, "change inventory")
    now = clock()
    _require(isinstance(now, datetime), "clock")
    _require(
        expiry_marker(root, before["ci"], list(changes.values()), now) == marker, "expiry marker"
    )

    _require(
        _canonical(load(folder / "portfolio.json")) == _canonical(graph)
        and _canonical(project(graph)) == _canonical(queue),
        "actual projection",
    )
    _require(current_portfolio(root) == folder, "changed publication")

    # Recheck all source/control bytes after callbacks and validation.
    _require(
        _read(prior, "portfolio.json") == before_raw
        and _read(prior, "graph.json") == prior_graph
        and _read(prior, "queue.json") == prior_queue
        and _read(folder, "portfolio.json") == manifest_raw
        and _read(folder, "graph.json") == graph_raw
        and _read(folder, "queue.json") == queue_raw
        and _read(state, "event-status.json") == status_raw,
        "changed source bytes",
    )
    guard()
    _require(
        expiry_marker(root, before["ci"], list(changes.values()), clock()) == marker,
        "changed expiry marker",
    )
    return dict(
        snapshot=snapshot,
        previous=previous,
        pid=pid,
        changes=len(changes),
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )
