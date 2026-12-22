"""Validate an offline inference calibration proposal without publishing it."""

from copy import deepcopy
from collections.abc import Mapping
import re

from ._delta.inference_mesh import materialize


def _same(left, right):
    """Compare JSON-shaped values without Python's bool/int equivalence."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    return left == right


def _graph(value, label):
    if type(value) is not dict or type(value.get("revision")) is not str:
        raise ValueError(f"Invalid {label} graph")
    if value.get("schema") != "org.ozma.inference-graph/1":
        raise ValueError(f"Invalid {label} graph schema")
    fields = {
        key: deepcopy(item) for key, item in value.items() if key not in ("schema", "revision")
    }
    try:
        checked = materialize(**fields)
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError(f"Invalid {label} graph") from exc
    if not _same(value, checked):
        raise ValueError(f"Invalid {label} graph revision or shape")
    return checked


def validate_candidate(baseline, proposal):
    """Return a detached candidate graph if proposal is a permitted calibration.

    Only supported ``quality`` entries of declared models and additive,
    nonnegative offer ``overhead_ms`` updates (capped at one hour) may change.
    The proposal is checked against its expected baseline revision and both
    graphs' canonical revisions. This function performs no approval/publication.
    """
    base = _graph(baseline, "baseline")
    if type(proposal) is not dict:
        raise ValueError("Invalid calibration proposal")
    required = {
        "schema",
        "expected",
        "policy",
        "min_samples",
        "trajectories",
        "quality",
        "latency",
        "changed",
        "graph",
        "promotion",
        "training_digest",
    }
    if proposal.keys() != required:
        raise ValueError("Invalid calibration proposal shape")
    if (
        proposal["schema"] != "ozagia.inference.calibration.v1"
        or type(proposal["expected"]) is not str
    ):
        raise ValueError("Invalid calibration proposal schema or expected revision")
    if proposal["expected"] != base["revision"]:
        raise ValueError("Calibration baseline revision mismatch")
    if proposal["promotion"] != "none":
        raise ValueError("Calibration proposal cannot promote")
    if (
        type(proposal["training_digest"]) is not str
        or re.fullmatch(r"[0-9a-f]{64}", proposal["training_digest"]) is None
    ):
        raise ValueError("Invalid training digest")
    if not isinstance(proposal["policy"], str) or not proposal["policy"]:
        raise ValueError("Invalid calibration policy")
    if type(proposal["changed"]) is not bool:
        raise ValueError("Invalid changed marker")

    candidate = _graph(proposal["graph"], "candidate")
    if type(proposal["min_samples"]) is not int or proposal["min_samples"] < 10:
        raise ValueError("Invalid calibration sample floor")
    if type(proposal["trajectories"]) is not int or proposal["trajectories"] < 0:
        raise ValueError("Invalid trajectory count")
    if proposal["changed"] and proposal["trajectories"] < proposal["min_samples"]:
        raise ValueError("Insufficient trajectories")

    quality, latency = proposal["quality"], proposal["latency"]
    if not isinstance(quality, Mapping) or not isinstance(latency, Mapping):
        raise ValueError("Invalid calibration support")
    q_updates, q_support = quality.get("updates"), quality.get("support")
    l_updates, l_support = latency.get("updates"), latency.get("support")
    if not all(isinstance(x, Mapping) for x in (q_updates, q_support, l_updates, l_support)):
        raise ValueError("Missing calibration support")
    if (
        type(quality.get("excluded")) is not int
        or quality["excluded"] < 0
        or type(latency.get("excluded")) is not int
        or latency["excluded"] < 0
    ):
        raise ValueError("Invalid excluded count")

    expected = deepcopy(base)
    for model, tasks in q_updates.items():
        if model not in base["models"] or not isinstance(tasks, Mapping) or not tasks:
            raise ValueError("Unsupported quality update")
        support = q_support.get(model)
        if not isinstance(support, Mapping):
            raise ValueError("Missing quality support")
        for task, score in tasks.items():
            if task not in base["models"][model]["quality"] or task not in support:
                raise ValueError("Unsupported quality update")
            count = support[task]
            if (
                type(count) is not int
                or not proposal["min_samples"] <= count <= proposal["trajectories"]
            ):
                raise ValueError("Insufficient quality support")
            if type(score) is not int or not 0 <= score <= 10000:
                raise ValueError("Invalid quality score")
            expected["models"][model]["quality"][task] = score

    for offer, delta in l_updates.items():
        if offer not in base["offers"] or type(delta) is not int or not 0 <= delta <= 60000:
            raise ValueError("Unsupported latency update")
        support = l_support.get(offer)
        if type(support) is not int or support < 0:
            raise ValueError("Missing latency support")
        if support < proposal["min_samples"] and delta != 0:
            raise ValueError("Insufficient latency support")
        current = base["offers"][offer].get("overhead_ms", 0)
        if current + delta > 3600000:
            raise ValueError("Latency overhead exceeds bound")
        if delta:
            expected["offers"][offer]["overhead_ms"] = current + delta

    # Support cannot authorize arbitrary omitted or extra node edits.
    fields = {key: value for key, value in expected.items() if key not in ("schema", "revision")}
    canonical = materialize(**fields)
    if not _same(candidate, canonical):
        raise ValueError("Candidate contains unauthorized graph changes")
    changed = candidate["revision"] != base["revision"]
    if proposal["changed"] is not changed:
        raise ValueError("Incorrect changed marker")
    return deepcopy(candidate)
