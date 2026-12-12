"""Instruction-IR primer v0.2: compile the IFEval (I1) and InFoBench (I1b) samples again, with a
primer whose goal must name the artifact to produce, and compare the result with v0.1.

Scope. Compile calls only. The generation arms and the agent runs are not repeated. Each corpus
is the sample the earlier report used, so v0.1 and v0.2 can be compared item by item:

* ``ifeval``: the 100 prompts in ``docs/results/instruction_ir_i1_qwen_2026-12-11/sample_prompts.json``.
* ``infobench``: the 100 rows in
  ``docs/results/instruction_ir_i1b_qwen_2026-12-11/infobench/sample/sample.json``.

Scoring reuses the earlier lexical rule (content-token Jaccard at or above 0.5, greedy and one to
one, a lower bound). It adds validity under both rules, invented checks (IFEval only, see
``INVENTED_CHECK_NOTE``), and ``artifact_named``. Paired differences (v0.2 minus v0.1) use a
cluster bootstrap over prompts with 10,000 resamples and a 95% percentile interval.

``artifact_named`` is an approximation. It takes the artifact nouns from the prose (see
``artifact_nouns``) and asks whether the compiled goal contains one of them as a word. It cannot
tell a noun phrase that names the output from the same word used in another sense. The noun
rules were revised once, after reading the nouns they extracted from the 200 sampled prose
briefs and before any v0.2 compile was made. The revision removed adjectives, adverbs and
participles that were read as the output. No result was used to choose it.

Live calls need ``--live`` and ``OZAGIA_EVAL_LIVE=1``. The base URL is the owner's local gateway
only. The API key is read in process and never written to a log or a result.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1
from ozagia.eval import instruction_ir_i1b as i1b
from ozagia.eval.instruction_ir_l2_data import IFEVAL_IDS
from ozagia.harness.native import read_api_key

PRIMER_NEW = "v0.2"
PRIMER_BASE = "v0.1"
RESULTS_DIR = ir.REPO / "docs" / "results" / "instruction_ir_primer02_qwen_2026-12-11"
I1_DIR = ir.REPO / "docs" / "results" / "instruction_ir_i1_qwen_2026-12-11"
I1B_DIR = ir.REPO / "docs" / "results" / "instruction_ir_i1b_qwen_2026-12-11"
IFEVAL_SAMPLE = I1_DIR / "sample_prompts.json"
IFEVAL_BASE_RECORDS = I1_DIR / "partA" / "records.json"
IFEVAL_AUDIT_KEYS = I1_DIR / "compile" / "audit_keys.json"
INFOBENCH_SAMPLE = I1B_DIR / "infobench" / "sample" / "sample.json"
INFOBENCH_BASE_RECORDS = I1B_DIR / "infobench" / "compile" / "records.json"
INFOBENCH_AUDIT_IDS = I1B_DIR / "infobench" / "audit" / "audit_ids.json"
CORPORA = ("ifeval", "infobench")
# The owner's cap is 220 compile calls. This plan makes 100 per corpus, 200 in total.
COMPILE_CAP = 220
CALLS_PER_CORPUS = 100
BOOTSTRAP_RESAMPLES = i1.BOOTSTRAP_RESAMPLES
BOOTSTRAP_LEVEL = i1.BOOTSTRAP_LEVEL
BOOTSTRAP_SEED = i1.SAMPLE_SEED
INVENTED_CHECK_NOTE = (
    "Invented checks are scored for IFEval only. Its checks name the 25 IFEval ids as "
    "ifeval:<id>, so a command outside that set is invented. InFoBench has no verifier "
    "vocabulary, so its check commands are counted but not scored as invented.")

# --------------------------------------------------------------------------- #
# artifact_named: the heuristic
# --------------------------------------------------------------------------- #
# Verbs that introduce the output a prose brief asks for. "Write a liability waiver" gives the
# output kind "waiver". Written before any v0.2 compile was scored, and not changed since.
PRODUCE_VERBS = frozenset(
    "write draft create compose produce generate prepare design build develop make give "
    "provide craft author pen outline".split())
# Words that end the noun phrase after a produce verb ("a story about ...", "a letter to ...").
PHRASE_END = frozenset(
    "that which who whom whose for to on about with in of from and or as by at if when so "
    "into using including containing based between within without while than after before "
    "is are be will should must can could would please also then not no only up down out "
    "the a an it them wherein".split())
# Words skipped before the noun, while no noun word has been read yet: determiners, quantity
# words ("exactly 3 paragraphs", "at least 300 words").
LEADING_SKIP = frozenset(
    "a an the one some another me us my your exactly approximately roughly around at least "
    "most more than no less fewer over under".split())
# Heads that are not output kinds ("make sure", "give it").
NOT_ARTIFACT = frozenset(
    "sure it them they this that these those something anything everything use sense "
    "certain clear".split())
# A token is a word, a number-led token, or one punctuation character. The apostrophe is a
# punctuation token, so "it's" reads as "it" followed by a break.
_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+\-]*|[.,;:!?()\"'\[\]\n]")
_WORD_RE = re.compile(r"[a-z][a-z'\-]*")


def _stem(word: str) -> str:
    w = word.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def artifact_nouns(prose: str) -> frozenset[str]:
    """Output-kind nouns named in a prose brief, as stems. Empty when the prose names none.

    For each produce verb, the phrase after it is read token by token:

    * Leading determiners, quantity words and numbers are skipped while no noun word has been
      read ("a 500-word essay", "exactly 3 paragraphs").
    * The phrase ends at punctuation (a comma ends it only when the next word is an adjective
      or noun, "a short, funny poem"), at a word in ``PHRASE_END``, at a participle ("-ing") or
      a past participle ("-ed") after at least one word.
    * The last word read is the head noun. Heads in ``NOT_ARTIFACT`` are dropped.
    """
    tokens = _TOKEN_RE.findall(prose)
    nouns: set[str] = set()
    for i, tok in enumerate(tokens):
        if tok.lower() not in PRODUCE_VERBS:
            continue
        span: list[str] = []
        j = i + 1
        while j < len(tokens):
            t = tokens[j]
            low = t.lower()
            if t == ",":
                nxt = tokens[j + 1] if j + 1 < len(tokens) else ""
                if span and nxt[:1].isalpha() and nxt.lower() not in PHRASE_END:
                    j += 1
                    continue
                break
            if not t[0].isalnum():
                break  # other punctuation ends the phrase
            if t[0].isdigit():
                if span:
                    break  # "essay 300 words": the number ends the noun
                j += 1
                continue
            if not span and low in LEADING_SKIP:
                j += 1
                continue
            if low in PHRASE_END:
                break
            if span and (low.endswith("ing") or low.endswith("ed")):
                break
            span.append(t)
            j += 1
        if span and span[-1].lower() not in NOT_ARTIFACT:
            nouns.add(_stem(span[-1]))
    return frozenset(nouns)


def artifact_named(map_obj: Any, prose: str) -> bool | None:
    """Whether the compiled goal names the output kind the prose asks for.

    Returns None when the prose names no output kind (the check does not apply). Otherwise
    True when a word of the goal, after stemming, is one of the prose's artifact nouns. A map
    with no string goal counts as not named.
    """
    nouns = artifact_nouns(prose)
    if not nouns:
        return None
    goal = map_obj.get("goal") if isinstance(map_obj, dict) else None
    if not isinstance(goal, str):
        return False
    return any(_stem(w) in nouns for w in _WORD_RE.findall(goal.lower()))


# --------------------------------------------------------------------------- #
# Primer and compile messages
# --------------------------------------------------------------------------- #
def primer_text(primer_id: str) -> str:
    if primer_id not in ir.PRIMERS:
        raise ValueError(f"unknown primer {primer_id!r}")
    return ir.PRIMERS[primer_id]


def compile_messages(prose: str, primer: str) -> list[dict[str, str]]:
    """The compile call of I1 and I1b, with the primer given. With v0.1 it equals
    ``instruction_ir_i1.compile_messages_for_text``, which is tested."""
    return [{"role": "system", "content": primer + "\n\n" + ir.COMPILE_TASK},
            {"role": "user", "content": "## Brief (prose)\n\n" + prose}]


# --------------------------------------------------------------------------- #
# Corpora
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Item:
    corpus: str
    id: str
    prose: str
    row: dict[str, Any]

    @property
    def key(self) -> int | None:
        return self.row["key"] if self.corpus == "ifeval" else None


def load_items(corpus: str) -> list[Item]:
    """The sampled items of one corpus, in a fixed order. Raises if the sample is not as saved."""
    if corpus == "ifeval":
        rows = json.loads(IFEVAL_SAMPLE.read_text(encoding="utf-8"))
        manifest = json.loads((I1_DIR / "manifest.json").read_text(encoding="utf-8"))
        if sorted(r["key"] for r in rows) != sorted(manifest["keys"]) or len(rows) != CALLS_PER_CORPUS:
            raise ValueError("IFEval sample does not match the I1 manifest")
        return [Item("ifeval", str(r["key"]), r["prompt"], r)
                for r in sorted(rows, key=lambda r: r["key"])]
    if corpus == "infobench":
        rows = json.loads(INFOBENCH_SAMPLE.read_text(encoding="utf-8"))
        if len(rows) != CALLS_PER_CORPUS or len({r["id"] for r in rows}) != len(rows):
            raise ValueError("InFoBench sample is not 100 unique rows")
        return [Item("infobench", r["id"], i1b.infobench_prose(r), r)
                for r in sorted(rows, key=lambda r: r["id"])]
    raise ValueError(f"unknown corpus {corpus!r}")


def gold_texts(item: Item) -> list[str]:
    if item.corpus == "ifeval":
        return [g["criterion"] for g in i1.gold_constraints(item.row)]
    return [g["text"] for g in i1b.gold_requirements(item.row)]


# --------------------------------------------------------------------------- #
# Compile runs (sequential, budgeted, logged)
# --------------------------------------------------------------------------- #
def run_compile(out_dir: Path, items: list[Item], *, primer_id: str, model: Any,
                max_calls: int, backoff_s: float = ir.RETRY_BACKOFF_S) -> dict[str, Any]:
    """One compile call per item, in order. Stops at the budget, at a gateway failure, or at the
    first reply that carries an error. The records made so far are kept."""
    if max_calls < len(items) or max_calls > COMPILE_CAP:
        raise ValueError(f"max_calls must cover {len(items)} items and stay within {COMPILE_CAP}")
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "calls.jsonl").exists():
        raise ValueError(f"{out_dir / 'calls.jsonl'} exists; choose a new --out directory")
    primer = primer_text(primer_id)
    ledger = ir._Ledger(model, max_calls, out_dir, backoff_s)
    started = datetime.now(timezone.utc)
    records: list[dict[str, Any]] = []
    stopped: str | None = None
    try:
        for item in items:
            brief = ir.Brief(id=f"{item.corpus}-{item.id}", prose=item.prose, gold={},
                             probes=[], path=Path("."))
            spec = ir.CallSpec(arm=f"compile_{primer_id}", brief=brief, repeat=1, kind="compile")
            reply = ledger.call(spec, compile_messages(item.prose, primer), ir.COMPILE_MAX_TOKENS)
            obj = ir.extract_json(reply.text) if reply.error is None else None
            rec = {"corpus": item.corpus, "id": item.id, "call": "compile", "primer": primer_id,
                   "error": reply.error, "error_class": reply.error_class,
                   "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
                   "latency_s": reply.latency_s, "finish_reason": reply.finish_reason,
                   "raw_response": reply.text, "map_json_valid": isinstance(obj, dict)}
            if item.key is not None:
                rec["key"] = item.key
            records.append(rec)
            if reply.error is not None:
                stopped = f"compile error on {item.corpus} {item.id}: {reply.error}"
                break
    except (ir.BudgetExhausted, ir.GatewayUnavailable) as exc:
        stopped = str(exc)
    summary = {
        "schema": "ozagia.instruction_ir.primer02.compile_run.v0",
        "corpus": items[0].corpus if items else None, "primer": primer_id,
        "primer_sha256": hashlib.sha256(primer.encode("utf-8")).hexdigest(),
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model.describe(), "items_planned": len(items), "records": len(records),
        "calls_used": ledger.used, "max_calls": max_calls, "stopped": stopped,
        "errors": sum(1 for r in records if r["error"]),
        "prompt_tokens_total": sum(r["prompt_tokens"] or 0 for r in records),
        "completion_tokens_total": sum(r["completion_tokens"] or 0 for r in records),
        "latency_s_total": round(sum(r["latency_s"] or 0 for r in records), 3),
    }
    (out_dir / "records.json").write_text(json.dumps(records, indent=2, ensure_ascii=False),
                                          encoding="utf-8")
    (out_dir / "run_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
    return summary


def live_model(key_file: str, base_url: str, model_name: str, timeout_s: float) -> ir.LiveModel:
    if base_url.rstrip("/") != ir.DEFAULT_BASE_URL.rstrip("/"):
        raise ValueError("only the owner's local gateway is allowed for this run")
    if model_name != ir.DEFAULT_MODEL:
        raise ValueError("only the owner's model is allowed for this run")
    key = read_api_key(file=key_file)
    return ir.LiveModel(base_url=base_url, model=model_name, api_key=key, timeout_s=timeout_s,
                        temperature=ir.DEFAULT_TEMPERATURE, thinking=False)


def live_gate(live: bool) -> str | None:
    if live and os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        return "live model calls need --live and OZAGIA_EVAL_LIVE=1"
    return None


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #
def _allowed_checks(corpus: str) -> frozenset[str] | None:
    """The check commands a compile may name. None means the corpus has no vocabulary."""
    return frozenset(f"ifeval:{iid}" for iid in IFEVAL_IDS) if corpus == "ifeval" else None


def invented_checks(obj: Any, allowed: frozenset[str] | None) -> list[Any] | None:
    """Check commands outside ``allowed``, in map order. None when the corpus is not scored."""
    if allowed is None:
        return None
    checks = obj.get("checks") if isinstance(obj, dict) else None
    if not isinstance(checks, list):
        return []
    out: list[Any] = []
    for node in checks:
        command = node.get("command") if isinstance(node, dict) else None
        if not isinstance(command, str) or command not in allowed:
            out.append(command)
    return out


def item_scores(item: Item, record: dict[str, Any]) -> dict[str, Any]:
    """Every per-item figure for one compile record. Clusters are items (prompts or rows)."""
    obj = ir.extract_json(record["raw_response"]) if record["error"] is None else None
    is_map = isinstance(obj, dict)
    texts = i1.compiled_texts(obj) if is_map else []
    gold = gold_texts(item)
    matched = len(i1.match_criteria(gold, texts))
    allowed = _allowed_checks(item.corpus)
    bad = invented_checks(obj, allowed)
    nouns = artifact_nouns(item.prose)
    checks = obj.get("checks") if is_map and isinstance(obj.get("checks"), list) else []
    return {
        "id": item.id, "gold": len(gold), "compiled": len(texts), "matched": matched,
        "json_valid": is_map,
        "strict_valid": is_map and not ir.validate_map(obj, "strict"),
        "proposal_valid": is_map and not ir.validate_map(obj, "proposal"),
        "check_nodes": len(checks),
        "invented": None if bad is None else len(bad),
        "has_invented": None if bad is None else bool(bad),
        "artifact_applicable": bool(nouns),
        "artifact_named": artifact_named(obj, item.prose) if is_map else (False if nouns else None),
        "artifact_nouns": sorted(nouns),
    }


def load_base_records(corpus: str) -> list[dict[str, Any]]:
    """The v0.1 compile records of one corpus, as saved by I1 (ifeval) and I1b (infobench)."""
    path = IFEVAL_BASE_RECORDS if corpus == "ifeval" else INFOBENCH_BASE_RECORDS
    rows = json.loads(path.read_text(encoding="utf-8"))
    if corpus == "ifeval":
        rows = [r for r in rows if r["call"] == "compile"]
        for r in rows:
            r["corpus"] = "ifeval"
            r["id"] = str(r["key"])
    else:
        for r in rows:
            r["corpus"] = "infobench"
            r["call"] = "compile"
    return rows


def _check_base_map(record: dict[str, Any]) -> None:
    """The saved I1b map must equal the map parsed from its reply (both corpora are checked)."""
    if record["corpus"] == "infobench" and record.get("map") is not None:
        parsed = ir.extract_json(record["raw_response"])
        if parsed != record["map"]:
            raise ValueError(f"saved map differs from the reply for {record['id']}")


def score_corpus(corpus: str, base_records: list[dict[str, Any]],
                 new_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-item figures for both primers, aggregates, and paired differences."""
    items = {it.id: it for it in load_items(corpus)}
    base = {r["id"]: r for r in base_records if r["corpus"] == corpus}
    new = {r["id"]: r for r in new_records if r["corpus"] == corpus}
    if set(base) != set(items) or set(new) != set(items):
        raise ValueError(f"{corpus}: records do not cover the sample "
                         f"(v0.1 {len(base)}, v0.2 {len(new)}, sample {len(items)})")
    for r in base.values():
        _check_base_map(r)
    per = {"v0.1": [], "v0.2": []}
    for iid in sorted(items):
        per["v0.1"].append(item_scores(items[iid], base[iid]))
        per["v0.2"].append(item_scores(items[iid], new[iid]))
    return {
        "corpus": corpus, "items": len(items),
        "invented_note": INVENTED_CHECK_NOTE if corpus == "ifeval"
        else "InFoBench: check commands counted, not scored as invented.",
        "primary": "lexical, content-token Jaccard at or above "
                   f"{i1.COMPILE_MATCH_THRESHOLD}; a lower bound",
        "per_item": per,
        "aggregate": {name: aggregate(rows) for name, rows in per.items()},
        "paired": paired(per["v0.1"], per["v0.2"]),
    }


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    gold = sum(r["gold"] for r in rows)
    compiled = sum(r["compiled"] for r in rows)
    matched = sum(r["matched"] for r in rows)
    applicable = [r for r in rows if r["artifact_applicable"]]
    scored = [r for r in rows if r["invented"] is not None]
    return {
        "gold": gold, "compiled_texts": compiled, "matched": matched,
        "recall": matched / gold if gold else None,
        "precision": matched / compiled if compiled else None,
        "json_valid": sum(r["json_valid"] for r in rows),
        "strict_valid": sum(r["strict_valid"] for r in rows),
        "proposal_valid": sum(r["proposal_valid"] for r in rows),
        "check_nodes": sum(r["check_nodes"] for r in rows),
        "maps_with_invented_check": sum(r["has_invented"] for r in scored) if scored else None,
        "invented_checks": sum(r["invented"] for r in scored) if scored else None,
        "artifact_applicable": len(applicable),
        "artifact_named": sum(bool(r["artifact_named"]) for r in applicable),
        "artifact_named_rate": (sum(bool(r["artifact_named"]) for r in applicable) / len(applicable)
                                if applicable else None),
    }


def paired(base: list[dict[str, Any]], new: list[dict[str, Any]]) -> dict[str, Any]:
    """Paired differences, v0.2 minus v0.1, over the same items."""
    pairs = list(zip(base, new))
    out = {
        "recall": ratio_bootstrap([(a["matched"], a["gold"], b["matched"], b["gold"])
                                   for a, b in pairs]),
        "precision": ratio_bootstrap([(a["matched"], a["compiled"], b["matched"], b["compiled"])
                                      for a, b in pairs]),
        "strict_valid": ratio_bootstrap([(a["strict_valid"], 1, b["strict_valid"], 1)
                                         for a, b in pairs]),
        "proposal_valid": ratio_bootstrap([(a["proposal_valid"], 1, b["proposal_valid"], 1)
                                           for a, b in pairs]),
    }
    if all(a["invented"] is not None for a, _ in pairs):
        out["maps_with_invented_check"] = ratio_bootstrap(
            [(a["has_invented"], 1, b["has_invented"], 1) for a, b in pairs])
    app = [(a, b) for a, b in pairs if a["artifact_applicable"]]
    out["artifact_named"] = ratio_bootstrap(
        [(bool(a["artifact_named"]), 1, bool(b["artifact_named"]), 1) for a, b in app])
    out["artifact_applicable_items"] = len(app)
    return out


def ratio_bootstrap(clusters: list[tuple[float, float, float, float]], *,
                    resamples: int = BOOTSTRAP_RESAMPLES,
                    seed: int = BOOTSTRAP_SEED) -> dict[str, Any]:
    """(sum of v0.2 numerators / sum of v0.2 denominators) minus the same for v0.1, over the
    clusters, with a percentile bootstrap that resamples clusters with replacement."""
    if not clusters:
        return {"diff": None, "lo": None, "hi": None, "clusters": 0}

    def stat(sel: list[int]) -> float:
        na = sum(clusters[i][0] for i in sel)
        da = sum(clusters[i][1] for i in sel)
        nb = sum(clusters[i][2] for i in sel)
        db = sum(clusters[i][3] for i in sel)
        return (nb / db if db else 0.0) - (na / da if da else 0.0)

    n = len(clusters)
    point = stat(list(range(n)))
    rng = random.Random(seed)
    stats = sorted(stat([rng.randrange(n) for _ in range(n)]) for _ in range(resamples))
    tail = (1 - BOOTSTRAP_LEVEL) / 2
    lo = stats[max(0, math.floor(tail * resamples))]
    hi = stats[min(resamples - 1, math.ceil((1 - tail) * resamples) - 1)]
    return {"diff": point, "lo": lo, "hi": hi, "clusters": n}


# --------------------------------------------------------------------------- #
# Audit sheets (blind: the sheet shows v0.2 maps only, no labels and no lexical matches)
# --------------------------------------------------------------------------- #
def audit_sheets(new_records: list[dict[str, Any]], out_root: Path) -> dict[str, Any]:
    """Write the two sheets with the saved audit items. Checks that the saved items are the
    ones the seeded draw gives for these records, so the same items are audited."""
    result: dict[str, Any] = {}
    compile_ifeval = [dict(r, call="compile") for r in new_records if r["corpus"] == "ifeval"]
    rows_by_key = {it.key: it.row for it in load_items("ifeval")}
    saved_keys = json.loads(IFEVAL_AUDIT_KEYS.read_text(encoding="utf-8"))
    if i1.audit_keys(compile_ifeval) != saved_keys:
        raise ValueError("the IFEval audit draw does not reproduce the I1 audit items")
    sheet = i1.audit_sheet(compile_ifeval, rows_by_key, saved_keys)
    (out_root / "ifeval").mkdir(parents=True, exist_ok=True)
    (out_root / "ifeval" / "audit_sheet.md").write_text(sheet, encoding="utf-8")
    result["ifeval"] = {"items": len(saved_keys), "keys": saved_keys}

    compile_ib = [r for r in new_records if r["corpus"] == "infobench"]
    rows_by_id = {it.id: it.row for it in load_items("infobench")}
    saved_ids = json.loads(INFOBENCH_AUDIT_IDS.read_text(encoding="utf-8"))
    ib_for_draw = [{"id": r["id"], "texts": r.get("texts")} for r in compile_ib]
    if i1b.audit_sample(ib_for_draw) != saved_ids:
        raise ValueError("the InFoBench audit draw does not reproduce the I1b audit items")
    ib_records = [dict(r, texts=i1.compiled_texts(ir.extract_json(r["raw_response"]))
                       if r["error"] is None else []) for r in compile_ib]
    sheet = i1b.audit_sheet(ib_records, rows_by_id, saved_ids)
    (out_root / "infobench").mkdir(parents=True, exist_ok=True)
    (out_root / "infobench" / "audit_sheet.md").write_text(sheet, encoding="utf-8")
    result["infobench"] = {"items": len(saved_ids), "ids": saved_ids}
    return result


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m ozagia.eval.instruction_ir_primer02",
                                description="Instruction-IR primer v0.2 compile re-run and scoring.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compile", help="compile one corpus with a primer (live needs the gate)")
    c.add_argument("--corpus", choices=CORPORA, required=True)
    c.add_argument("--primer", default=PRIMER_NEW, choices=sorted(ir.PRIMERS))
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--live", action="store_true")
    c.add_argument("--base-url", default=ir.DEFAULT_BASE_URL)
    c.add_argument("--model", default=ir.DEFAULT_MODEL)
    c.add_argument("--api-key-file", default=ir.DEFAULT_KEY_FILE)
    c.add_argument("--timeout", type=float, default=ir.DEFAULT_TIMEOUT_S)
    s = sub.add_parser("score", help="score v0.1 against v0.2 for both corpora")
    s.add_argument("--root", type=Path, default=RESULTS_DIR)
    a = sub.add_parser("sheets", help="write the blind audit sheets for v0.2")
    a.add_argument("--root", type=Path, default=RESULTS_DIR)
    return p


def _load_new(root: Path, corpus: str) -> list[dict[str, Any]]:
    path = root / corpus / "compile" / "records.json"
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "compile":
        items = load_items(args.corpus)
        if args.live:
            gate = live_gate(True)
            if gate:
                print(gate, file=sys.stderr)
                return 2
            model: Any = live_model(args.api_key_file, args.base_url, args.model, args.timeout)
        else:
            print(f"dry: {args.corpus} with {args.primer} would make {len(items)} compile calls; "
                  "no call made")
            return 0
        summary = run_compile(args.out, items, primer_id=args.primer, model=model,
                              max_calls=len(items))
        print(json.dumps({k: summary[k] for k in ("records", "calls_used", "errors", "stopped")}))
        return 0
    if args.cmd == "score":
        base = load_base_records("ifeval") + load_base_records("infobench")
        new = _load_new(args.root, "ifeval") + _load_new(args.root, "infobench")
        result = {"schema": "ozagia.instruction_ir.primer02.score.v0",
                  "primer": {"base": PRIMER_BASE, "new": PRIMER_NEW},
                  "bootstrap": {"resamples": BOOTSTRAP_RESAMPLES, "level": BOOTSTRAP_LEVEL,
                                "seed": BOOTSTRAP_SEED, "unit": "prompt or row"},
                  "corpora": {c: score_corpus(c, base, new) for c in CORPORA}}
        for c in CORPORA:
            (args.root / c / "score.json").write_text(
                json.dumps(result["corpora"][c], indent=2, ensure_ascii=False), encoding="utf-8")
        (args.root / "score.json").write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
        return 0
    if args.cmd == "sheets":
        new = _load_new(args.root, "ifeval") + _load_new(args.root, "infobench")
        out = audit_sheets(new, args.root)
        print(json.dumps({k: v["items"] for k, v in out.items()}))
        return 0
    raise AssertionError(args.cmd)


if __name__ == "__main__":
    raise SystemExit(main())
