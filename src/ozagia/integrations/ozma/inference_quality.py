"""Conservative offline quality updates from settled inference trajectories."""

from collections import defaultdict
from collections.abc import Mapping


def quality_updates(graph, rows, outcomes, *, min_samples=10):
    """Return shrunk model/task quality estimates; never publish a graph.

    The outcome map is the trusted output of ``inference_qualification._load_run``.
    A sample is one complete trajectory whose attempts all bind to the same
    model, task, and policy and have valid final receipts.
    """
    if type(min_samples) is not int or min_samples < 1:
        raise ValueError("min_samples must be a positive integer")
    if not isinstance(graph, Mapping) or not isinstance(graph.get("models"), Mapping):
        raise ValueError("invalid inference graph")
    if not isinstance(rows, (list, tuple)) or not isinstance(outcomes, Mapping):
        raise ValueError("expected usage rows and trusted outcomes")

    grouped = defaultdict(list)
    seen = set()
    excluded = 0
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("usage rows must be mappings")
        request = row.get("request")
        if not isinstance(request, str) or not request or request in seen:
            raise ValueError("expected unique request IDs")
        seen.add(request)
        outcome = outcomes.get(request)
        if not isinstance(outcome, Mapping):
            excluded += 1
            continue
        trajectory = outcome.get("trajectory")
        if not isinstance(trajectory, str) or not trajectory:
            raise ValueError("invalid trusted trajectory")
        grouped[trajectory].append((row, outcome))
    missing = {outcomes[k]["trajectory"] for k in set(outcomes) - seen}
    excluded += len(missing)

    samples = defaultdict(list)
    for trajectory, attempts in grouped.items():
        if trajectory in missing:
            continue
        bindings = set()
        valid = True
        ordered = []
        seqs = []
        for row, outcome in attempts:
            decision = row.get("decision")
            receipt = row.get("receipt")
            if not isinstance(decision, Mapping) or not isinstance(receipt, Mapping):
                valid = False
                break
            selection = decision.get("selection")
            demand = decision.get("demand")
            if not isinstance(selection, Mapping) or not isinstance(demand, Mapping):
                valid = False
                break
            key = selection.get("offer")
            binding = decision.get("offer")
            if (
                not isinstance(binding, Mapping)
                or not isinstance(key, str)
                or graph["offers"].get(key) != binding
                or receipt.get("offer") != key
                or demand.get("revision") != graph["revision"]
                or demand.get("id") != row["request"]
            ):
                valid = False
                break
            model, task = binding.get("model"), demand.get("task")
            policy = outcome.get("policy")
            if not all(isinstance(v, str) and v for v in (model, task, policy)):
                valid = False
                break
            if (
                receipt.get("id") != row.get("request")
                or type(row.get("actual")) is not int
                or row["actual"] < 0
                or type(outcome.get("verified")) is not bool
                or not isinstance(outcome.get("evidence"), str)
                or not outcome["evidence"].strip()
            ):
                valid = False
                break
            if any(
                type(receipt.get(k)) is not int or receipt[k] < 0
                for k in ("input", "output", "elapsed_ms")
            ):
                valid = False
                break
            bindings.add((model, task, policy))
            seq = outcome.get("sequence")
            if type(seq) is not int or seq < 0:
                valid = False
                break
            seqs.append(seq)
            ordered.append((seq, outcome["verified"]))
        if not valid or len(bindings) != 1 or len(set(seqs)) != len(seqs):
            excluded += 1
            continue
        model, task, _policy = next(iter(bindings))
        if model not in graph["models"] or task not in graph["models"][model]["quality"]:
            excluded += 1
            continue
        ordered.sort()
        samples[(model, task)].append(int(ordered[-1][1]))

    updates, support = {}, {}
    for (model, task), values in sorted(samples.items()):
        n = len(values)
        support.setdefault(model, {})[task] = n
        if n < min_samples:
            continue
        prior = graph["models"][model]["quality"][task]
        if type(prior) is not int or not 0 <= prior <= 10000:
            raise ValueError("invalid graph quality prior")
        # Ten prior pseudo-observations shrink sparse empirical rates toward
        # the existing graph estimate.
        score = (prior * 10 + sum(values) * 10000) // (10 + n)
        updates.setdefault(model, {})[task] = score
    return {"updates": updates, "support": support, "excluded": excluded}
