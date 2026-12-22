"""Offline calibration summaries for recorded inference latency forecasts.

Only opaque hashes of deployment bindings and task names are exposed. This
module reads usage rows and never changes inference policy.
"""

from collections import defaultdict
from collections.abc import Mapping
import hashlib
import json
import math


def _positive_number(value, label):
    if type(value) is not int or not 0 <= value <= 10**15:
        raise ValueError(f"Invalid {label}")
    return value


def _hash_pair(binding, task):
    encoded = json.dumps([binding, task], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _percentile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def timing_report(rows, *, min_samples=10):
    """Compare selection latency estimates with receipt elapsed milliseconds.

    ``rows`` must contain usage rows for exactly one principal. Settled rows
    with both a forecast and receipt contribute signed error (actual minus
    forecast); all rows remain represented in coverage counts. Group keys are
    SHA-256 hashes over the recorded deployment binding and task, never raw IDs.
    """
    if type(min_samples) is not int or min_samples < 1:
        raise ValueError("min_samples must be a positive integer")
    rows = list(rows)
    principals = set()
    seen = set()
    groups = defaultdict(
        lambda: {"rows": 0, "settled": 0, "unresolved": 0, "missing_forecast": 0, "errors": []}
    )
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("usage rows must be mappings")
        request = row.get("request")
        if not isinstance(request, str) or not request or request in seen:
            raise ValueError("Expected unique request IDs")
        seen.add(request)
        if not isinstance(row.get("principal"), str) or not row["principal"]:
            raise ValueError("Missing principal")
        principals.add(row.get("principal"))
        if len(principals) > 1:
            raise ValueError("Scope usage to one principal")
        decision = row.get("decision")
        if not isinstance(decision, Mapping):
            raise ValueError("Invalid decision")
        selection = decision.get("selection")
        demand = decision.get("demand")
        if not isinstance(selection, Mapping) or not isinstance(demand, Mapping):
            raise ValueError("Invalid recorded selection")
        binding = decision.get("offer")
        task = demand.get("task")
        if not isinstance(binding, Mapping) or not binding or not isinstance(task, str) or not task:
            raise ValueError("Invalid deployment binding or task")
        if demand.get("id", request) != request:
            raise ValueError("Mismatched demand")
        stable = {
            k: v
            for k, v in binding.items()
            if k not in {"tokens_s", "ttft_ms", "switch_ms", "enabled"}
        }
        group = groups[_hash_pair(stable, task)]
        group["rows"] += 1
        metrics = selection.get("metrics")
        forecast = None
        if isinstance(metrics, Mapping) and "latency" in metrics:
            forecast = _positive_number(metrics["latency"], "latency forecast")
        receipt = row.get("receipt")
        if receipt is None or row.get("actual") is None:
            group["unresolved"] += 1
        else:
            if (
                not isinstance(receipt, Mapping)
                or receipt.get("id", request) != request
                or receipt.get("offer") != selection.get("offer")
            ):
                raise ValueError("Invalid receipt")
            actual = _positive_number(receipt.get("elapsed_ms"), "receipt elapsed time")
            group["settled"] += 1
            if forecast is None:
                group["missing_forecast"] += 1
            else:
                group["errors"].append(actual - forecast)

    result = {}
    for key, group in sorted(groups.items()):
        errors = group["errors"]
        summary = {
            "rows": group["rows"],
            "settled": group["settled"],
            "unresolved": group["unresolved"],
            "missing_forecast": group["missing_forecast"],
            "samples": len(errors),
            "sufficient_samples": len(errors) >= min_samples,
        }
        if errors:
            summary.update(
                p50_abs_error_ms=_percentile([abs(value) for value in errors], 0.5),
                p90_abs_error_ms=_percentile([abs(value) for value in errors], 0.9),
                signed_bias_ms=sum(errors) / len(errors),
            )
        else:
            summary.update(p50_abs_error_ms=None, p90_abs_error_ms=None, signed_bias_ms=None)
        result[key] = summary
    return {"groups": result, "rows": len(rows), "min_samples": min_samples}
