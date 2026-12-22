"""Pure, conservative calibration updates for Mesh.usage latency forecasts.

For each graph offer, use the lower median of nonnegative elapsed-minus-forecast
residuals (including zero for fast calls). Cap the increase at 60 seconds per
revision. This adds an allowance for recurring underestimation without allowing fast
calls or negative residuals to lower an existing estimate. Requiring a sample
floor and matching both graph revision and complete deployment binding avoids
cross-topology calibration. Tool-loop/token counts are deliberately ignored:
only settled receipt elapsed time is measured, not throughput.
"""

from collections.abc import Mapping


_MAX = 10**15


def _integer(value, label, *, minimum=0):
    if type(value) is not int or not minimum <= value <= _MAX:
        raise ValueError(f"Invalid {label}")
    return value


def _binding(value):
    if not isinstance(value, Mapping) or not value:
        raise ValueError("Invalid deployment binding")
    # SDK deployment bindings are JSON-shaped. Reject ambiguous or mutable
    # values rather than coercing them into a match.
    if any(not isinstance(key, str) or not key for key in value):
        raise ValueError("Invalid deployment binding")
    return dict(value)


def latency_updates(graph, rows, *, min_samples=10):
    """Return per-offer additive latency allowances from settled usage rows.

    ``graph`` is the current SDK graph mapping (revision and offers); each offer
    carries its deployment binding. Rows use the ``Mesh.usage()`` recording
    shape: decision revision/offer/selection and a settled receipt. Rows from
    other revisions or deployments are excluded, not treated as calibration
    evidence. Invalid structure and duplicate request IDs raise ``ValueError``.
    The function only returns a proposal; it never edits or publishes a graph.
    """
    if type(min_samples) is not int or min_samples < 1:
        raise ValueError("min_samples must be a positive integer")
    if not isinstance(graph, Mapping):
        raise ValueError("graph must be a mapping")
    revision = graph.get("revision")
    offers = graph.get("offers")
    if not isinstance(revision, str) or not revision:
        raise ValueError("Invalid graph revision")
    if not isinstance(offers, Mapping):
        raise ValueError("Invalid graph offers")
    deployments = {}
    for offer_id, offer in offers.items():
        if not isinstance(offer_id, str) or not offer_id or not isinstance(offer, Mapping):
            raise ValueError("Invalid graph offer")
        deployments[offer_id] = _binding(offer)

    residuals = {offer_id: [] for offer_id in deployments}
    seen = set()
    excluded = 0
    try:
        iterator = iter(rows)
    except TypeError as exc:
        raise ValueError("rows must be iterable") from exc
    for row in iterator:
        if not isinstance(row, Mapping):
            raise ValueError("usage rows must be mappings")
        request = row.get("request")
        if not isinstance(request, str) or not request or request in seen:
            raise ValueError("Expected unique request IDs")
        seen.add(request)
        decision = row.get("decision")
        if not isinstance(decision, Mapping):
            raise ValueError("Invalid usage decision")
        demand = decision.get("demand")
        if (
            not isinstance(demand, Mapping)
            or demand.get("id") != request
            or demand.get("revision") != revision
        ):
            excluded += 1
            continue
        selection = decision.get("selection")
        offer_id = selection.get("offer") if isinstance(selection, Mapping) else None
        if not isinstance(offer_id, str) or offer_id not in deployments:
            excluded += 1
            continue
        binding = decision.get("offer")
        if not isinstance(binding, Mapping) or dict(binding) != deployments[offer_id]:
            excluded += 1
            continue
        receipt, actual_marker = row.get("receipt"), row.get("actual")
        if receipt is None or actual_marker is None:
            excluded += 1
            continue
        _integer(actual_marker, "actual charge")
        if not isinstance(receipt, Mapping) or receipt.get("id") != request:
            raise ValueError("Invalid settled receipt")
        if receipt.get("offer") != offer_id:
            raise ValueError("Mismatched receipt offer")
        actual = _integer(receipt.get("elapsed_ms"), "receipt elapsed time")
        if not isinstance(selection, Mapping):
            raise ValueError("Invalid recorded selection")
        metrics = selection.get("metrics")
        if not isinstance(metrics, Mapping):
            raise ValueError("Invalid selection metrics")
        forecast = _integer(metrics.get("latency"), "latency forecast")
        residuals[offer_id].append(max(0, actual - forecast))

    updates, support = {}, {}
    for offer_id, values in residuals.items():
        support[offer_id] = len(values)
        if len(values) < min_samples:
            updates[offer_id] = 0
            continue
        ordered = sorted(values)
        updates[offer_id] = min(
            60000,
            ordered[(len(ordered) - 1) // 2],
            3600000 - deployments[offer_id].get("overhead_ms", 0),
        )
    return {"updates": updates, "support": support, "excluded": excluded}
