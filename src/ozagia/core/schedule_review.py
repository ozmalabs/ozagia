"""Independently reconstruct a local scheduler preview before recording starts."""

from fractions import Fraction
from hashlib import sha256
import json


def scopes(item):
    project = item["project"]
    return [
        "global",
        "project/" + project,
        "stream/" + project + "/" + item["stream"],
        *("pool/" + name for name in item["pools"]),
    ]


def require(ok):
    if not ok:
        raise ValueError("unbound scheduler preview")


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def verify(request, result):
    limits = request["limits"]
    now = request["now_ms"]
    done = set(request["completed"])
    jobs = {item["id"]: item for item in request["jobs"]}
    require(len(jobs) == len(request["jobs"]) <= 4096 and not done.intersection(jobs))
    free = {key: dict(row["capacity"]) for key, row in limits.items()}
    starts = {key: row["starts"] for key, row in limits.items()}
    due = {key: row["next_ms"] for key, row in limits.items()}
    require(free["global"]["slots"] <= 4 and free["global"]["heavy"] <= 1)
    selected = []
    deferred = {}
    waiting = set()

    def refusal(item):
        for key in scopes(item):
            for unit, amount in sorted(item["demand"].items()):
                if unit not in free.get(key, {}):
                    return f"unknown:{key}:{unit}"
                if free[key][unit] < amount:
                    return f"capacity:{key}:{unit}"
        return None

    def charge(item):
        for key in scopes(item):
            for unit, amount in item["demand"].items():
                free[key][unit] -= amount

    for identity, item in jobs.items():
        heavy = item["stream"] in ("suite", "coverage")
        expected = {"slots": 1, "heavy": 1} if heavy else {"slots": 1}
        require(canonical(item["demand"]) == canonical(expected))
        pools = item["pools"]
        require(len(pools) == len(set(pools)) and ("offline" if heavy else "inventory") in pools)
        if heavy and item["project"] in ("ozma-sdk", "ozma-sdk-coherence"):
            require("sdk" in pools)
        if item["running"]:
            require(refusal(item) is None)
            charge(item)
        elif missing := next((k for k in item["needs"] if k not in done), None):
            deferred[identity] = "needs:" + missing
        else:
            waiting.add(identity)

    while waiting:
        ready = []
        for identity in waiting:
            item = jobs[identity]
            reason = refusal(item)
            keys = scopes(item)
            if not reason:
                deadline = max(due[k] for k in keys)
                if deadline > now:
                    reason = f"rate:{deadline}"
            if reason:
                deferred[identity] = reason
            else:
                rank = tuple(Fraction(starts[k] + 1, limits[k]["weight"]) for k in keys[1:3])
                ready.append((rank, identity))
        if not ready:
            break
        _, winner = min(ready)
        waiting.remove(winner)
        selected.append(winner)
        charge(jobs[winner])
        for key in scopes(jobs[winner]):
            starts[key] += 1
            due[key] = now + limits[key]["interval_ms"]

    deadline = min((int(v[5:]) for v in deferred.values() if v.startswith("rate:")), default=None)
    expected = dict(
        snapshot=request["snapshot"],
        selected=selected,
        deferred=deferred,
        remaining=free,
        next_ms=deadline,
        dispatch_authorized=False,
    )
    require(canonical(result) == canonical(expected))


# Only this exact historical journal prefix used the two-slot host policy.
EARLY = "818f5921c6d8274eca8e367b0ee15284df5c0f67b7783d56babcedd47e0190aa"


def reconstruct(event, limits, usage, early):
    """The serialized watcher finishes its previous batch before requesting more work."""
    now = event["now_ms"]
    require(type(now) is int and 0 <= now < 2**64)
    remaining = event["remaining"]
    require(remaining.keys() == limits.keys())
    expected = {k: dict(v["capacity"]) for k, v in limits.items()}
    if early:
        for k in ("global", "pool/inventory"):
            expected[k]["slots"] = 2
    active = []
    for key in limits:
        if key.startswith("stream/") and remaining[key]["slots"] == 0:
            _, project, stream = key.split("/")
            heavy = stream in ("coverage", "suite")
            pools = ["pool/offline" if heavy else "pool/inventory"]
            if heavy and project in ("ozma-sdk", "ozma-sdk-coherence"):
                pools.append("pool/sdk")
            active.append((heavy, ["global", "project/" + project, key, *pools]))
    require(len(active) == len(event["selected"]))
    for heavy, keys in active:
        for key in keys:
            expected[key]["slots"] -= 1
            expected[key]["heavy"] -= int(heavy)
            require(min(expected[key].values()) >= 0)
            previous = usage.get(key, dict(starts=0, next_ms=0))
            require(now >= previous["next_ms"])
            usage[key] = dict(
                starts=previous["starts"] + 1, next_ms=now + limits[key]["interval_ms"]
            )
    require(canonical(expected) == canonical(remaining))
    delayed = [int(v[5:]) for v in event["deferred"].values() if v.startswith("rate:")]
    require(canonical(event["next_ms"]) == canonical(min(delayed, default=None)))
    require(all(d > now and any(v["next_ms"] == d for v in usage.values()) for d in delayed))


def audit_idle(state, graph):
    """Reconcile the final no-work preview with cumulative host usage and selections."""
    from ozagia.core.renewal_review import _read, _unique
    from ozagia.core.stream_host import resource_limits

    usage = json.loads(_read(state, "stream-usage.json"), object_pairs_hook=_unique)
    event = json.loads(_read(state, "streams.json"), object_pairs_hook=_unique)
    projects = [m["id"] for m in graph["members"]]
    require(
        len(set(projects)) == len(projects)
        and type(event["now_ms"]) is int
        and 0 <= event["now_ms"] < 2**64
    )
    limits = resource_limits(
        projects,
        weights={"project/ozma-sdk-coherence": 2, "stream/ozma-sdk-coherence/suite": 2},
        intervals={"stream/ozma-sdk-coherence/coverage": 1000, "stream/ozma-sdk/coverage": 2000},
    )
    require(
        usage.keys() <= limits.keys()
        and event["jobs"] == []
        and event["snapshot"] == graph["snapshot_digest"]
    )
    for value in usage.values():
        require(
            set(value) == {"starts", "next_ms"}
            and all(type(n) is int and 0 <= n < 2**64 for n in value.values())
        )
    policy = {k: dict(v, **usage.get(k, dict(starts=0, next_ms=0))) for k, v in limits.items()}
    require(canonical(event["limits"]) == canonical(policy))
    verify(
        dict(event, completed=[]),
        {k: v for k, v in event.items() if k not in ("jobs", "now_ms", "limits")},
    )
    last, starts, selection_digest = reconcile_usage(state, limits, usage)
    require(
        canonical(last)
        == canonical({k: v for k, v in event.items() if k not in ("jobs", "limits")})
    )
    require(starts == policy["global"]["starts"])
    # The event clock advances on a no-work restart; the usage and limits must not.
    return sha256(
        canonical([event["snapshot"], policy, usage, selection_digest]).encode()
    ).hexdigest()


def reconcile_usage(state, limits, usage):
    """Only for serialized batches: a running allocation must not be counted as a new start."""
    from ozagia.core.renewal_review import _unique

    starts = 0
    log = state / "stream-events.jsonl"
    require(log.resolve() == log and log.stat().st_nlink == 1)
    last = None
    recovered = {}
    prefix = sha256()
    legacy = False
    selections = sha256()
    with log.open("rb") as events:
        for number, line in enumerate(events, 1):
            require(line.endswith(b"\n"))
            last = json.loads(line, object_pairs_hook=_unique)
            ids = last["selected"]
            require(
                last["dispatch_authorized"] is False
                and isinstance(ids, list)
                and len(ids) <= 4
                and all(isinstance(k, str) for k in ids)
                and len(set(ids)) == len(ids)
            )
            starts += len(ids)
            if number == 1:
                legacy = last["remaining"]["global"]["slots"] + len(ids) == 2
            early = legacy and number <= 30
            if early:
                prefix.update(line)
            reconstruct(last, limits, recovered, early)
            if ids:
                selections.update(line)
    require(not legacy or prefix.hexdigest() == EARLY)
    require(canonical(recovered) == canonical(usage))
    return last, starts, selections.hexdigest()
