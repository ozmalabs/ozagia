from hashlib import sha256
import json

import pytest
from ozagia.core.schedule_review import audit_idle

from ozagia.core import stream_host as host


@pytest.mark.parametrize(
    "fault", ["counter", "deadline", "running", "missing_log", "duplicate_usage"]
)
def test_serialized_preflight(tmp_path, monkeypatch, fault):
    binary = tmp_path / "scheduler"
    binary.write_bytes(b"fixture")
    limits = host.resource_limits(["a"])
    jobs = [host.job("next", "a", "plan", [], pools=["inventory"])]
    prior = dict(
        snapshot="s",
        selected=[],
        deferred={},
        next_ms=None,
        dispatch_authorized=False,
        now_ms=50,
        remaining={k: v["capacity"] for k, v in limits.items()},
    )
    if fault != "missing_log":
        (tmp_path / "stream-events.jsonl").write_text(json.dumps(prior) + "\n")
    usage = tmp_path / "stream-usage.json"
    if fault == "running":
        jobs[0]["running"] = True
    if fault == "duplicate_usage":
        usage.write_text('{"global":{},"global":{}}')
    if fault in ("deadline", "counter"):
        usage.write_text(json.dumps({"global": dict(starts=int(fault == "counter"), next_ms=10)}))
    monkeypatch.setattr(
        host.subprocess, "check_output", lambda *a, **kw: pytest.fail("scheduler invoked")
    )
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises((ValueError, FileNotFoundError)):
        host.schedule(
            tmp_path,
            binary,
            sha256(binary.read_bytes()).hexdigest(),
            "s",
            limits,
            jobs,
            [],
            now_ms=100,
            serialized=True,
        )
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "global",
        "project",
        "pool",
        "stream",
        "deadline",
        "journal",
        "selected",
        "policy",
        "transfer",
        "clock",
        "legacy",
        "rate",
        "overdraw",
        "bool",
    ],
)
def test_idle_resources(tmp_path, fault):
    projects = ["ozma-sdk", "ozma-sdk-coherence"]
    graph = dict(snapshot_digest="s", members=[dict(id=p) for p in projects])
    limits = host.resource_limits(
        projects,
        weights={"project/ozma-sdk-coherence": 2, "stream/ozma-sdk-coherence/suite": 2},
        intervals={"stream/ozma-sdk/coverage": 2000, "stream/ozma-sdk-coherence/coverage": 1000},
    )
    usage = {
        k: dict(starts=1, next_ms=10)
        for k in ["global", "project/ozma-sdk", "stream/ozma-sdk/suite", "pool/sdk", "pool/offline"]
    }
    if fault == "global":
        usage["global"]["starts"] = 2
    if fault == "project":
        usage["project/ozma-sdk"]["starts"] = 0
    if fault == "pool":
        usage["pool/sdk"]["starts"] = 0
    if fault == "stream":
        usage["stream/ozma-sdk/suite"]["starts"] = 0
    if fault == "transfer":
        usage["stream/ozma-sdk/coverage"] = usage.pop("stream/ozma-sdk/suite")
    if fault == "clock":
        usage["stream/ozma-sdk/suite"]["next_ms"] = 9
    for k, v in limits.items():
        v.update(usage.get(k, dict(starts=0, next_ms=0)))
    if fault == "policy":
        limits["global"]["capacity"]["heavy"] = 2
    if fault == "deadline":
        limits["pool/sdk"]["next_ms"] = 0
    event = dict(
        snapshot="s",
        selected=[],
        deferred={},
        next_ms=None,
        dispatch_authorized=False,
        now_ms=11,
        remaining={k: v["capacity"] for k, v in limits.items()},
    )
    if fault == "selected":
        event["selected"] = ["unexpected"]
    prior = dict(
        event,
        selected=["one"],
        now_ms=10,
        remaining={k: dict(v) for k, v in event["remaining"].items()},
    )
    for k in ("global", "project/ozma-sdk", "stream/ozma-sdk/suite", "pool/sdk", "pool/offline"):
        prior["remaining"][k]["slots"] -= 1
        prior["remaining"][k]["heavy"] -= 1
    if fault == "legacy":
        prior["remaining"]["global"]["slots"] = 1
        prior["remaining"]["pool/inventory"]["slots"] = 2
    if fault == "rate":
        prior.update(deferred={"wait": "rate:100"}, next_ms=100)
    if fault == "overdraw":
        prior["remaining"]["global"]["heavy"] = -1
    if fault == "bool":
        prior["remaining"]["stream/ozma-sdk/suite"]["slots"] = False
    (tmp_path / "stream-events.jsonl").write_text(
        json.dumps(prior)
        + "\n"
        + json.dumps(dict(event, now_ms=12) if fault == "journal" else event)
        + "\n"
    )
    (tmp_path / "stream-usage.json").write_text(json.dumps(usage))
    (tmp_path / "streams.json").write_text(json.dumps(dict(event, jobs=[], limits=limits)))
    if fault == "valid":
        assert audit_idle(tmp_path, graph)
    else:
        with pytest.raises(ValueError):
            audit_idle(tmp_path, graph)


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "weight",
        "duplicate",
        "needs",
        "running",
        "capacity",
        "remaining",
        "deadline",
        "pool",
        "heavy",
        "authority",
        "unknown",
        "duplicate_field",
    ],
)
def test_scheduler_before_debit(tmp_path, monkeypatch, fault):
    binary = tmp_path / "scheduler"
    binary.write_bytes(b"fixture")
    limits = host.resource_limits(["a", "b", "c", "ozma-sdk"], weights={"project/b": 2})
    jobs = [host.job(k, k, "suite", [], heavy=True, pools=["offline"]) for k in ["a", "b"]]
    running = host.job("active", "c", "review", [], pools=["inventory"])
    running["running"] = True
    jobs.extend(
        [
            running,
            host.job("blocked", "c", "plan", ["parent"], pools=["inventory"]),
            host.job("missing", "missing", "plan", [], pools=["inventory"]),
            host.job("later", "ozma-sdk", "review", [], pools=["inventory"]),
        ]
    )
    usage = tmp_path / "stream-usage.json"
    usage.write_text(json.dumps({"stream/ozma-sdk/review": dict(starts=1, next_ms=200)}))
    remaining = {k: dict(v["capacity"]) for k, v in limits.items()}
    for key in ("global", "project/b", "stream/b/suite", "pool/offline"):
        remaining[key]["slots"] -= 1
        remaining[key]["heavy"] -= 1
    for key in ("global", "project/c", "stream/c/review", "pool/inventory"):
        remaining[key]["slots"] -= 1
    result = dict(
        snapshot="s",
        selected=["b"],
        remaining=remaining,
        next_ms=200,
        dispatch_authorized=False,
        deferred={
            "a": "capacity:global:heavy",
            "blocked": "needs:parent",
            "later": "rate:200",
            "missing": "unknown:project/missing:slots",
        },
    )
    if fault == "weight":
        result["selected"] = ["a"]
    if fault == "duplicate":
        result["selected"] *= 2
    if fault == "needs":
        result["selected"].append("blocked")
    if fault == "running":
        result["selected"].append("active")
    if fault == "capacity":
        result["selected"].append("a")
    if fault == "remaining":
        remaining["pool/offline"]["slots"] = False
    if fault == "deadline":
        result["next_ms"] = None
    if fault == "pool":
        jobs[0]["pools"] = []
    if fault == "heavy":
        del jobs[0]["demand"]["heavy"]
    if fault == "authority":
        result["dispatch_authorized"] = 0
    if fault == "unknown":
        del result["deferred"]["missing"]
    raw = json.dumps(result)
    if fault == "duplicate_field":
        raw = '{"selected":[], ' + raw[1:]
    monkeypatch.setattr(host.subprocess, "check_output", lambda *a, **k: raw.encode())

    def run():
        return host.schedule(
            tmp_path,
            binary,
            sha256(binary.read_bytes()).hexdigest(),
            "s",
            limits,
            jobs,
            [],
            now_ms=100,
        )

    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    if fault == "valid":
        assert run() == result
        charged = json.loads(usage.read_bytes())
        assert charged["global"]["starts"] == 1 and "project/c" not in charged
        return
    with pytest.raises(ValueError):
        run()
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
