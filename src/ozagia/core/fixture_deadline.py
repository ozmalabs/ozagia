"""Bind the queue record to the fixture runner and original evidence lifetime."""

from hashlib import sha256
import json
import time


def version(state, packet, runner, *, now=None):
    now = time.time() if now is None else now
    task = packet["task"]["id"]
    snapshot = packet["snapshot"]
    scope = dict(task=packet["task"], revision=packet["revision"], runner=runner)
    prefix = "fixture-v3-" + sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    for generation in range(1024):
        job = f"{prefix}-{generation}"
        identity = sha256(json.dumps([snapshot, task, job]).encode()).hexdigest()
        path = state / (identity + ".json")
        if not path.exists():
            return job, None
        row = json.loads(path.read_bytes())
        if (
            row["snapshot"] != snapshot
            or row["task"] != task
            or row["dispatch_authorized"] is not False
        ):
            raise ValueError("unbound fixture record")
        if row["status"] not in ("suite_passed", "suite_reused"):
            return job, None  # never bypass an interruption or failure
        evidence = row["evidence"]
        observed = evidence["observed_at"]
        if (
            type(observed) is not int
            or observed > now
            or evidence["revision"] != packet["revision"]
            or evidence["snapshot"] != snapshot
            or evidence["task"] != task
            or evidence["status"] != row["status"]
            or evidence["dispatch_authorized"] is not False
            or evidence["approval"] is not None
        ):
            raise ValueError("unbound fixture result")
        if now >= observed + 86400:
            continue
        digest = evidence["scope_digest"]
        expected = dict(
            task=packet["task"],
            revision=packet["revision"],
            fixture=runner["fixture"],
            suite=runner["suite"],
            inputs=evidence["inputs"],
            runner=dict(runner, job=job),
        )
        if (
            digest
            != sha256(json.dumps(expected, sort_keys=True, allow_nan=False).encode()).hexdigest()
        ):
            raise ValueError("changed fixture runner")
        raw = (state / ("fixture-" + digest + ".json")).read_bytes()
        cache = json.loads(raw)
        original = evidence.get("source_snapshot", snapshot)
        if (
            sha256(raw).hexdigest() != evidence["source_sha256"]
            or cache["snapshot"] != original
            or cache["scope"] != expected
            or cache["result"] != evidence["result"]
            or cache["observed_at"] != observed
        ):
            raise ValueError("changed fixture observation")
        if row["status"] == "suite_reused":
            source = sha256(json.dumps([original, task, job]).encode()).hexdigest() + ".json"
            prior = json.loads((state / source).read_bytes())
            if (
                source != evidence["source_record"]
                or prior["status"] != "suite_passed"
                or prior["task"] != task
                or prior["snapshot"] != original
                or prior["dispatch_authorized"] is not False
                or prior["evidence"]["executed"] is not True
                or evidence["executed"] is not False
                or any(
                    prior["evidence"][k] != evidence[k]
                    for k in ("source_sha256", "scope_digest", "result", "observed_at")
                )
            ):
                raise ValueError("changed original execution")
        elif evidence["executed"] is not True:
            raise ValueError("execution missing")
        return job, observed + 86400
    raise ValueError("fixture generation limit")
