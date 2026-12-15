"""Replays round 3's tool calls through the loop guard's "window" rule, offline.

Usage: python simulate_window.py --state <round 3 state dir> --export <round 3 export dir> --out <json file>

The transcripts are in the state directory (not committed: they quote the repositories' code).
Only guard-off runs give a fair replay: no notice ever reached the model, so the calls up to the
first simulated warning are what the model did unprompted. After that point the replay cannot say
what the model would have done, so the simulated stop is an upper bound on how early the window
rule would end a run that keeps looping. Guard-on runs are replayed through the "consecutive"
rule as a check that the replay matches what the live guard recorded.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ozagia.eval.instruction_ir_swe import headline_resolved
from ozagia.harness.native import _call_key, _LoopGuard, _WindowLoopGuard


def calls(transcript: Path) -> list[tuple[int, str]]:
    out = []
    for line in transcript.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        for tool in entry.get("tools") or []:
            raw = tool.get("input")
            args = raw if isinstance(raw, dict) else None
            out.append((entry["step"], _call_key(tool["name"], args, raw)))
    return out


def replay(seq: list[tuple[int, str]], guard) -> tuple[list[int], int | None]:
    warns: list[int] = []
    for step, key in seq:
        warn, stop = guard.observe(key)
        if warn:
            warns.append(step)
        if stop:
            return warns, step
    return warns, None


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--state", required=True)
    p.add_argument("--export", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    runs = {}
    for path in sorted((Path(a.export) / "runs").glob("*.json")):
        r = json.loads(path.read_text(encoding="utf-8"))
        r["tests_passed"] = bool(r["resolved"])
        r["resolved"] = headline_resolved(r)
        runs[r["run_id"]] = r
    off, check = [], []
    for run_id, r in runs.items():
        seq = calls(Path(a.state) / "runs" / run_id / "agent" / "transcript.jsonl")
        if r.get("loop_guard"):
            warns, stop = replay(seq, _LoopGuard())
            check.append({"run_id": run_id, "matches": warns == r["loop_warn_steps"]
                          and stop == r["loop_stop_step"]})
            continue
        warns, stop = replay(seq, _WindowLoopGuard())
        off.append({"run_id": run_id, "arm": r["arm"], "steps": r["steps"], "exit_reason": r["exit_reason"],
                    "resolved": r["resolved"], "window_first_warn_step": warns[0] if warns else None,
                    "window_stop_step": stop})
    stopped = [x for x in off if x["window_stop_step"] is not None]
    warned = [x for x in off if x["window_first_warn_step"] is not None]
    result = {
        "guard_off_runs": len(off),
        "window_would_warn": len(warned),
        "window_would_stop": len(stopped),
        "window_would_stop_resolved": [x["run_id"] for x in stopped if x["resolved"]],
        "window_would_stop_by_exit": {k: sum(1 for x in stopped if x["exit_reason"] == k)
                                      for k in sorted({x["exit_reason"] for x in stopped})},
        "steps_after_simulated_stop": sum(x["steps"] - x["window_stop_step"] for x in stopped),
        "steps_guard_off_total": sum(x["steps"] for x in off),
        "warned_but_not_stopped_resolved": [x["run_id"] for x in warned
                                            if x["window_stop_step"] is None and x["resolved"]],
        "consecutive_replay_matches_live_guard": f"{sum(c['matches'] for c in check)} of {len(check)}",
        "consecutive_replay_mismatches": [c["run_id"] for c in check if not c["matches"]],
        "runs": off,
    }
    Path(a.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "runs"}, indent=1))


if __name__ == "__main__":
    main()
