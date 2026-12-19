"""Resolve immutable control records without borrowing a different task or snapshot."""

from hashlib import sha256
import json


def control_path(state, task, revision, snapshot, probe):
    raw = json.dumps(probe, sort_keys=True).encode()
    old = state / ("probe-" + sha256(raw).hexdigest() + ".json")
    scope = dict(task=task, revision=revision, snapshot=snapshot, probe=probe)

    def matches(path):
        row = json.loads(path.read_bytes())
        if row.get("probe") != probe or not row.get("outcome"):
            raise ValueError("changed control record")
        if row["outcome"].startswith("interrupted") and not row.get("snapshot"):
            raise ValueError("unscoped interrupted control needs reconciliation")
        return all(row.get(k) == v for k, v in scope.items())

    identity = sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    path = state / ("probe-" + identity + ".json")
    if path.exists():
        if not matches(path):
            raise ValueError("unbound scoped control")
        return path
    if old.exists() and matches(old):
        return old
    return path
