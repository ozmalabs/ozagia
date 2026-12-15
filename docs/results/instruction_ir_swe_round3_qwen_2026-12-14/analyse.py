"""Round 3 analysis from the redacted exports (runs/*.json) of rounds 2 and 3.

Usage: python analyse.py --r2 <round2 export dir> --r3 <round3 export dir> --out <json file>

Round 2 had no loop guard, so its runs count as guard off. Every test is exact and two-sided
(McNemar on discordant pairs), from ozagia.eval.instruction_ir_swe.mcnemar_exact.
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from ozagia.eval.instruction_ir_swe import ARMS, mcnemar_exact

R2_FINGERPRINT = "b15497-bce42efb5"


def load(export: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((export / "runs").glob("*.json"))]


def key(run: dict) -> tuple[str, str]:
    return run["instance_id"], run["arm"]


def guard_of(run: dict) -> bool:
    return bool(run.get("loop_guard"))


def mcnemar_block(pairs: list[tuple[bool, bool]], direction: str) -> dict:
    """pairs are (first, second) resolved flags; the difference is second minus first."""
    only_first = sum(1 for a, b in pairs if a and not b)
    only_second = sum(1 for a, b in pairs if b and not a)
    return {"direction": direction, "pairs": len(pairs),
            "resolved_first": sum(a for a, _ in pairs), "resolved_second": sum(b for _, b in pairs),
            "only_first": only_first, "only_second": only_second,
            "mcnemar_exact_p": round(mcnemar_exact(only_first, only_second), 4)}


def run_stats(runs: list[dict]) -> dict:
    steps = [r["steps"] for r in runs if r.get("steps") is not None]
    return {"runs": len(runs), "resolved": sum(bool(r["resolved"]) for r in runs),
            "steps_mean": round(statistics.mean(steps), 1) if steps else None,
            "steps_median": statistics.median(steps) if steps else None,
            "exit_reasons": dict(sorted(Counter(str(r["exit_reason"]) for r in runs).items())),
            "step_cap_hits": sum(bool(r.get("steps_cap_hit")) for r in runs),
            "loop_warned_runs": sum(bool(r.get("loop_warned")) for r in runs),
            "loop_stopped_runs": sum(bool(r.get("loop_stopped")) for r in runs)}


def guard_effect(r3: list[dict]) -> dict:
    off = {key(r): r for r in r3 if not guard_of(r)}
    on = {key(r): r for r in r3 if guard_of(r)}
    keys = sorted(k for k in off if k in on)
    out: dict = {"direction": "guard on minus guard off", "pairs": len(keys)}
    out["overall"] = mcnemar_block([(bool(off[k]["resolved"]), bool(on[k]["resolved"])) for k in keys],
                                   "guard off (first), guard on (second)")
    out["steps_paired_diff_mean"] = round(statistics.mean(on[k]["steps"] - off[k]["steps"] for k in keys), 1)
    out["steps_paired_diff_median"] = statistics.median(on[k]["steps"] - off[k]["steps"] for k in keys)
    out["guard_off"] = run_stats([off[k] for k in keys])
    out["guard_on"] = run_stats([on[k] for k in keys])
    out["by_arm"] = {}
    for arm in ARMS:
        ks = [k for k in keys if k[1] == arm]
        out["by_arm"][arm] = mcnemar_block([(bool(off[k]["resolved"]), bool(on[k]["resolved"])) for k in ks],
                                           "guard off (first), guard on (second)")
    out["loop_stops_on"] = [{"run_id": on[k]["run_id"], "resolved": bool(on[k]["resolved"]),
                             "loop_stop_step": on[k].get("loop_stop_step"),
                             "guard_off_resolved": bool(off[k]["resolved"]),
                             "guard_off_exit": off[k]["exit_reason"], "guard_off_steps": off[k]["steps"]}
                            for k in keys if on[k].get("loop_stopped")]
    return out


def arm_comparisons(runs: list[dict]) -> dict:
    by = {key(r): r for r in runs}
    ids = sorted({k[0] for k in by})
    result = {}
    for a, b in (("prose", "prose_requirements"), ("prose_requirements", "ir_compiled"),
                 ("prose", "ir_compiled")):
        pairs = [(bool(by[(i, a)]["resolved"]), bool(by[(i, b)]["resolved"]))
                 for i in ids if (i, a) in by and (i, b) in by]
        result[f"{b} minus {a}"] = mcnemar_block(pairs, f"{b} (second) minus {a} (first)")
    return result


def arm_table(runs: list[dict]) -> dict:
    return {arm: run_stats([r for r in runs if r["arm"] == arm]) for arm in ARMS}


def round_compare(r2: list[dict], r3_off: list[dict]) -> dict:
    a = {key(r): r for r in r2}
    b = {key(r): r for r in r3_off}
    keys = sorted(k for k in a if k in b)
    return {"direction": "round 3 guard off minus round 2 (runtime change only)",
            "pairs": len(keys),
            "overall": mcnemar_block([(bool(a[k]["resolved"]), bool(b[k]["resolved"])) for k in keys],
                                     "round 2 (first), round 3 guard off (second)"),
            "by_arm": {arm: mcnemar_block([(bool(a[k]["resolved"]), bool(b[k]["resolved"]))
                                           for k in keys if k[1] == arm],
                                          "round 2 (first), round 3 guard off (second)") for arm in ARMS},
            "round2": {arm: run_stats([r for r in r2 if r["arm"] == arm]) for arm in ARMS},
            "round3_guard_off": {arm: run_stats([r for r in r3_off if r["arm"] == arm]) for arm in ARMS},
            "steps_paired_diff_mean": round(statistics.mean(b[k]["steps"] - a[k]["steps"] for k in keys), 1),
            "same_instruction_hash": sum(a[k].get("instruction_sha256") == b[k].get("instruction_sha256")
                                         for k in keys),
            "same_instance_set": sorted({k[0] for k in a}) == sorted({k[0] for k in b})}


def model_error_unresolved(runs: list[dict]) -> list[dict]:
    """Sensitivity: a model-side error (native exit_reason ``error`` after model output) counted as
    not resolved, the literal round 2 decision. The primary numbers keep the scorer's result."""
    out = []
    for r in runs:
        r = dict(r)
        if r.get("exit_reason") == "error" and (r.get("steps") or 0) > 0:
            r["resolved"] = False
        out.append(r)
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--r2", required=True)
    p.add_argument("--r3", required=True)
    p.add_argument("--out", required=True)
    args = p.parse_args()
    r2, r3 = load(Path(args.r2)), load(Path(args.r3))
    r3_off = [r for r in r3 if not guard_of(r)]
    r3_on = [r for r in r3 if guard_of(r)]
    fingerprints = {"round2": dict(Counter(fp for r in r2 for fp in (r.get("system_fingerprint") or []))),
                    "round3": dict(Counter(fp for r in r3 for fp in (r.get("system_fingerprint") or []))),
                    "round2_value": R2_FINGERPRINT}
    fingerprints["round3_by_call_values"] = dict(Counter(
        fp for r in r3 for fp in (r.get("system_fingerprint_by_call") or [])))
    result = {
        "round3_runs": len(r3), "round2_runs": len(r2),
        "round3_guard_off_runs": len(r3_off), "round3_guard_on_runs": len(r3_on),
        "guard_effect": guard_effect(r3),
        "arms_guard_off": {"table": arm_table(r3_off), "comparisons": arm_comparisons(r3_off)},
        "arms_guard_on": {"table": arm_table(r3_on), "comparisons": arm_comparisons(r3_on)},
        "round2_vs_round3_guard_off": round_compare(r2, r3_off),
        "sensitivity_model_error_unresolved": {
            "guard_effect": guard_effect(model_error_unresolved(r3))["overall"],
            "arms_guard_on": arm_comparisons([r for r in model_error_unresolved(r3) if guard_of(r)]),
            "arms_guard_off": arm_comparisons([r for r in model_error_unresolved(r3) if not guard_of(r)]),
            "round2_vs_round3_guard_off": round_compare(model_error_unresolved(r2),
                                                        [r for r in model_error_unresolved(r3) if not guard_of(r)])["overall"]},
        "fingerprints": fingerprints,
        "provenance_missing_runs": sum(1 for r in r3 if r.get("provenance_missing")),
    }
    Path(args.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"round3_runs": len(r3), "guard_effect_pairs": result["guard_effect"]["pairs"]}))


if __name__ == "__main__":
    main()
