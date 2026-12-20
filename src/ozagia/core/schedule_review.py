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
    starts = 0
    log = state / "stream-events.jsonl"
    require(log.resolve() == log and log.stat().st_nlink == 1)
    last = None
    with log.open("rb") as events:
        for line in events:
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
    require(
        canonical(last)
        == canonical({k: v for k, v in event.items() if k not in ("jobs", "limits")})
    )

    def count(key):
        return policy[key]["starts"]

    require(starts == count("global") == sum(count("project/" + p) for p in projects))
    pools = {"inventory": 0, "offline": 0, "sdk": 0}
    for project in projects:
        prefix = "stream/" + project + "/"
        light = sum(count(prefix + k) for k in ("plan", "join", "review"))
        heavy = sum(count(prefix + k) for k in ("suite", "coverage"))
        require(light + heavy == count("project/" + project))
        pools["inventory"] += light
        pools["offline"] += heavy
        if project in ("ozma-sdk", "ozma-sdk-coherence"):
            pools["sdk"] += heavy
    require(all(count("pool/" + p) == v for p, v in pools.items()))
    # The event clock advances on a no-work restart; the usage and limits must not.
    return sha256(canonical([event["snapshot"], policy, usage]).encode()).hexdigest()
