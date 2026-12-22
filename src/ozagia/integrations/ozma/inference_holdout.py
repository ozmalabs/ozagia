"""Score two forecasts against identical held-out observations, without rerouting."""

from collections import defaultdict

from .inference_candidate import _same
from .inference_qualification import qualify


def _summary(groups, minimum, scale=1):
    samples = [pair for pairs in groups.values() for pair in pairs]

    def mean(index):
        return sum(pair[index] for pair in samples) / (len(samples) * scale) if samples else None

    return dict(
        groups=len(groups),
        samples=len(samples),
        baseline=mean(0),
        candidate=mean(1),
        insufficient_groups=sum(len(pairs) < minimum for pairs in groups.values()),
        regressed_groups=sum(
            sum(a for a, _ in pairs) < sum(b for _, b in pairs) for pairs in groups.values()
        ),
    )


def evaluate(baseline, candidate, rows, outcomes, *, min_samples=10):
    """Evaluate only changed fields of a previously validated candidate graph."""
    rows = list(rows)
    report = qualify(rows, outcomes, min_samples=min_samples)
    if (
        len(report["policies"]) != 1
        or report["incomplete_evidence"]
        or any(p["unknown"] for p in report["policies"].values())
    ):
        raise ValueError("Incomplete evidence")
    latency = {
        k: []
        for k, offer in baseline["offers"].items()
        if offer.get("overhead_ms", 0) != candidate["offers"][k].get("overhead_ms", 0)
    }
    quality = {
        (m, t): []
        for m, model in baseline["models"].items()
        for t, v in model["quality"].items()
        if candidate["models"][m]["quality"][t] != v
    }
    grouped = defaultdict(list)
    for row in rows:
        decision = row["decision"]
        selection, demand, receipt = decision["selection"], decision["demand"], row["receipt"]
        key = selection["offer"]
        offer = baseline["offers"].get(key)
        if (
            not offer
            or demand["revision"] != baseline["revision"]
            or demand["id"] != row["request"]
            or not _same(offer, decision["offer"])
            or receipt["offer"] != key
            or receipt["id"] != row["request"]
        ):
            raise ValueError("Holdout deployment mismatch")
        forecast = selection["metrics"]["latency"]
        if type(forecast) is not int or forecast < 0:
            raise ValueError("Invalid forecast")
        if key in latency:
            delta = candidate["offers"][key]["overhead_ms"] - offer.get("overhead_ms", 0)
            error = receipt["elapsed_ms"] - forecast
            latency[key].append((abs(error), abs(error - delta)))
        outcome = outcomes[row["request"]]
        grouped[outcome["trajectory"]].append(
            (outcome["sequence"], outcome["verified"], offer["model"], demand["task"])
        )
    mixed = 0
    for attempts in grouped.values():
        if len({(m, t) for _, _, m, t in attempts}) != 1:
            mixed += 1
            continue
        _, verified, model, task = max(attempts)
        if (model, task) in quality:
            quality[model, task].append(
                tuple(
                    (g["models"][model]["quality"][task] - 10000 * verified) ** 2
                    for g in (baseline, candidate)
                )
            )
    return dict(
        latency_mae_ms=_summary(latency, min_samples),
        quality_brier=_summary(quality, min_samples, 10**8),
        mixed_trajectories=mixed,
        promotion="none",
    )
