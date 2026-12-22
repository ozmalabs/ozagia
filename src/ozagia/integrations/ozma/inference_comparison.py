"""Offline, privacy-preserving comparison of inference policies."""

from collections import defaultdict


_METRICS = ("input_tokens", "output_tokens", "elapsed_ms", "actual_micro_usd")


def _valid(sample):
    if not isinstance(sample, dict):
        return False
    if not isinstance(sample.get("policy"), str) or not sample["policy"]:
        return False
    if not isinstance(sample.get("case"), str) or not sample["case"]:
        return False
    verified = sample.get("verified")
    if "verified" not in sample or (verified is not None and not isinstance(verified, bool)):
        return False
    for key in _METRICS:
        value = sample.get(key)
        if type(value) is not int or value < 0:
            return False
    return True


def compare(samples, *, baseline, min_pairs=10):
    """Compare each policy against baseline over unique, matched cases.

    Returns aggregate counts and candidate-minus-baseline metric totals. Case
    identifiers are used only for matching and are never included in output.
    Invalid rows and duplicate policy/case observations are rejected (ignored).
    """
    if not isinstance(baseline, str) or not baseline:
        raise ValueError("baseline must be a non-empty policy name")
    if type(min_pairs) is not int or min_pairs < 1:
        raise ValueError("min_pairs must be a positive integer")
    if not isinstance(samples, (list, tuple)):
        raise ValueError("samples must be a list or tuple")

    unique = {}
    duplicates = set()
    invalid = 0
    for row in samples:
        if not _valid(row):
            invalid += 1
            continue
        key = (row["policy"], row["case"])
        if key in unique:
            duplicates.add(key)
        else:
            unique[key] = row
    for key in duplicates:
        del unique[key]

    by_case = defaultdict(dict)
    for (policy, case), row in unique.items():
        by_case[case][policy] = row
    candidates = sorted({p for p, _ in unique if p != baseline})
    comparisons = {}
    for policy in candidates:
        paired = [
            (rows[baseline], rows[policy])
            for rows in by_case.values()
            if baseline in rows and policy in rows
        ]
        verified = [
            (base, cand)
            for base, cand in paired
            if base["verified"] is not None and cand["verified"] is not None
        ]
        wins = sum(cand["verified"] and not base["verified"] for base, cand in verified)
        losses = sum(base["verified"] and not cand["verified"] for base, cand in verified)
        incomplete = sum(
            base["verified"] is None or cand["verified"] is None for base, cand in paired
        )
        totals = {key: sum(cand[key] - base[key] for base, cand in verified) for key in _METRICS}
        unmatched = sum((baseline in rows) != (policy in rows) for rows in by_case.values())
        comparisons[policy] = {
            "pairs": len(paired),
            "verified_pairs": len(verified),
            "wins": wins,
            "losses": losses,
            "ties": len(verified) - wins - losses,
            "unmatched": unmatched,
            "incomplete": incomplete,
            "deltas": totals,
            "eligible": len(verified) >= min_pairs
            and not (invalid or duplicates or incomplete or unmatched),
        }
    return {
        "baseline": baseline,
        "comparisons": comparisons,
        "invalid": invalid,
        "duplicates": len(duplicates),
        "promotion": "none",
    }
