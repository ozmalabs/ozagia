"""Post-hoc analysis of the instruction-IR I0 runs (stdlib only).

Reads ``results.json``, ``calls.jsonl`` and the corpus, and prints the numbers used in
``docs/results/2026-12-11_instruction_ir_i0_qwen.md``. Nothing here calls a model.

    python analysis.py docs/results/instruction_ir_i0_qwen_2026-12-11
    python analysis.py docs/results/instruction_ir_i0_qwen_2026-12-11/primer_v0_1
"""
from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from pathlib import Path

from ozagia.eval.instruction_ir import DEFAULT_CORPUS, extract_json, load_corpus

BOOTSTRAP = 10000


def _pct(x: float) -> float:
    return round(100 * x, 1)


def per_kind(answers: list[dict], field: str) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for arm in sorted({a["arm"] for a in answers}):
        rows = [p for a in answers if a["arm"] == arm for p in a["probes"]]
        kinds: dict[str, list[bool]] = defaultdict(list)
        for p in rows:
            kinds[p["kind"]].append(bool(p[field]))
        out[arm] = {"all": _pct(sum(bool(p[field]) for p in rows) / len(rows))}
        out[arm].update({k: _pct(sum(v) / len(v)) for k, v in sorted(kinds.items())})
    return out


def paired(answers: list[dict], x: str, y: str, field: str) -> dict[str, float]:
    """Mean per-item difference (x minus y), item = (brief, probe), averaged over repeats."""
    items: dict[str, dict[tuple, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for a in answers:
        for p in a["probes"]:
            items[a["arm"]][(a["brief"], p["id"])].append(bool(p[field]))
    keys = sorted(set(items[x]) & set(items[y]))
    diffs = [sum(items[x][k]) / len(items[x][k]) - sum(items[y][k]) / len(items[y][k]) for k in keys]
    rnd = random.Random(7)
    boots = sorted(sum(rnd.choice(diffs) for _ in diffs) / len(diffs) for _ in range(BOOTSTRAP))
    return {
        "mean_pts": _pct(sum(diffs) / len(diffs)),
        "ci95_pts": [_pct(boots[int(0.025 * BOOTSTRAP)]), _pct(boots[int(0.975 * BOOTSTRAP)])],
        "items_better": sum(d > 0 for d in diffs), "items_worse": sum(d < 0 for d in diffs),
        "items": len(diffs),
    }


def determinism(answers: list[dict]) -> dict[str, str]:
    out = {}
    for arm in sorted({a["arm"] for a in answers}):
        by_brief: dict[str, list] = defaultdict(list)
        for a in answers:
            if a["arm"] == arm:
                by_brief[a["brief"]].append(a["answers"])
        same = sum(all(x == v[0] for x in v) for v in by_brief.values() if len(v) > 1)
        out[arm] = f"{same}/{len(by_brief)} briefs give identical answer sets in every repeat"
    return out


def compile_owner_check(calls: list[dict], briefs: dict) -> dict[str, int]:
    """Gold decision owners whose word appears in the compiled decision's ``by`` (substring)."""
    found = total = 0
    for r in calls:
        if r["call"] != "compile":
            continue
        obj = extract_json(r["raw_response"])
        if not isinstance(obj, dict):
            continue
        by = [str(d.get("by", "")).lower() for d in obj.get("decisions", []) if isinstance(d, dict)]
        for gold in briefs[r["brief"]].gold["decisions"]:
            total += 1
            found += any(gold["by"] in b for b in by)
    return {"found": found, "total": total}


def failures(answers: list[dict], arm: str, limit: int) -> list[str]:
    lines = []
    for a in answers:
        if a["arm"] != arm or a["repeat"] != 1:
            continue
        for p in a["probes"]:
            if not p["correct"]:
                lines.append(f"{a['brief']}/{p['id']} [{p['kind']}, {p['answer_type']}] "
                             f"gold {json.dumps(p['gold'])[:80]} got {json.dumps(p['value'])[:110]}")
    return lines[:limit]


def main(directory: str) -> None:
    root = Path(directory)
    results = json.loads((root / "results.json").read_text(encoding="utf-8"))
    calls = [json.loads(line) for line in (root / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    answers = results["answers"]
    briefs = {b.id: b for b in load_corpus(DEFAULT_CORPUS)}
    report = {
        "strict_by_kind": per_kind(answers, "correct"),
        "contains_by_kind": per_kind(answers, "contains"),
        "paired_strict": {
            f"{x}-{y}": paired(answers, x, y, "correct")
            for x, y in (("ir", "prose"), ("ir_compiled", "ir"), ("ir_compiled", "prose"))
            if {x, y} <= {a["arm"] for a in answers}
        },
        "paired_contains": {
            f"{x}-{y}": paired(answers, x, y, "contains")
            for x, y in (("ir", "prose"), ("ir_compiled", "ir"), ("ir_compiled", "prose"))
            if {x, y} <= {a["arm"] for a in answers}
        },
        "determinism": determinism(answers),
        "compile_owner_substring": compile_owner_check(calls, briefs),
        "failures_repeat1": {arm: failures(answers, arm, 40)
                             for arm in sorted({a["arm"] for a in answers})},
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
