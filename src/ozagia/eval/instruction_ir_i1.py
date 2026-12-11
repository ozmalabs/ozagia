"""Instruction-IR I1: part A (IFEval) and part B (Exercism agent edits).

Part A uses google/IFEval (Apache-2.0). Each row is a prompt with a gold list of
verifiable constraints (``instruction_id_list`` and ``kwargs``). This module:

* fetches the dataset at a pinned revision, through the ``hf_benchmarks`` download
  and cache helpers, and refuses any other revision;
* draws the seeded 100-prompt sample and writes a manifest of its keys;
* turns each row into a gold instruction map (schema v0). The goal is the full
  prompt text, constraint sentences included; each constraint is one acceptance
  node, and its verifier is a check node that names the IFEval instruction id;
* builds the three generation arms (``prose``, ``ir_gold``, ``ir_compiled``);
* runs them sequentially under a call budget, logging every attempt;
* scores saved responses with the vendored google-research verifiers (strict and
  loose, from ``evaluation_lib``), with prompt- and instruction-level accuracy,
  per-type accuracy, cluster bootstrap intervals, and a compile score.

The verifiers are vendored at ``evaluation/instruction_ir/ifeval_vendor`` and
imported from there inside this module only. Their dependencies are the optional
``eval-ifeval`` extra; a missing one is reported, not imported at startup.

Part B (Exercism) runs the native Qwen agent loop in a fresh workdir that holds only
the stub and its test file, then scores the edit scope, the restored tests, whether
the agent ran tests, and its cost. See ``run_part_b``.

Dry mode (the default) makes no model call. ``--live`` needs ``OZAGIA_EVAL_LIVE=1``.
"""
from __future__ import annotations

import argparse
import difflib
import fnmatch
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Protocol

from ozagia.eval import hf_benchmarks as hb
from ozagia.eval import instruction_ir as ir
from ozagia.harness import native
from ozagia.harness.native import read_api_key

DATASET = "google/IFEval"
DATASET_REVISION = "966cd89545d6b6acfd7638bc708b98261ca58e84"
DATASET_LICENSE = "apache-2.0"
DATASET_ROWS = 541
SAMPLE_SEED = 20261211
SAMPLE_SIZE = 100
PART_A_MAX_CALLS = 450
PART_A_ARMS = ("prose", "ir_gold", "ir_compiled")
# Control arm (2026-12-11 decision): the constraints as a plain-English list, no map JSON, no primer.
CONTROL_ARM = "prose_restated"
CONTROL_ARMS = (CONTROL_ARM,)
REQUIREMENTS_HEADING = "Requirements:"
# Record order for the control scoring, so every comparison is written as (earlier, later).
CONTROL_ARM_ORDER = ("prose", CONTROL_ARM, "ir_gold", "ir_compiled")
# Audit of compile recall: a seeded sample of compiled maps, classified by hand.
AUDIT_SEED = 20261212
AUDIT_SIZE = 20
AUDIT_CLASSES = ("captured", "paraphrased_captured", "missed", "distorted")
AUDIT_RECALLED = ("captured", "paraphrased_captured")
BOOTSTRAP_RESAMPLES = 10000
BOOTSTRAP_LEVEL = 0.95
FETCH_TIMEOUT_S = 60.0
# Compile recall: a gold constraint counts as recalled when a compiled acceptance
# criterion reaches this content-token Jaccard similarity with it (greedy one-to-one).
COMPILE_MATCH_THRESHOLD = 0.5
VENDOR_DIR = ir.REPO / "evaluation" / "instruction_ir" / "ifeval_vendor"
NLTK_DATA_DIR = Path.home() / ".cache" / "nltk_data"
PRIMER_V01 = ir.PRIMERS["v0.1"]

IFEVAL = hb.Benchmark(
    id="ifeval",
    title="IFEval (google/IFEval)",
    dataset=DATASET,
    config="default",
    split="train",
    description="541 prompts with verifiable instruction constraints. Apache-2.0.",
    max_rows=DATASET_ROWS,
    license=DATASET_LICENSE,
    license_status="stated in dataset cardData",
)

GEN_TASK = ("Task: the goal of the map is the request. Write the response the goal asks for and "
            "satisfy every acceptance criterion. Reply with the response text only.")


def _rel(kwargs: dict[str, Any]) -> str:
    return str(kwargs["relation"])


# Verifier-readable constraint descriptions, one per IFEval instruction id. These describe
# the constraint for the gold map and the report. They do not drive scoring; the official
# verifier does.
CONSTRAINT_TEXT: dict[str, Any] = {
    "keywords:existence": lambda k: "The response includes each of these keywords: "
                                    + ", ".join(k["keywords"]) + ".",
    "keywords:frequency": lambda k: f"The response uses the word '{k['keyword']}' "
                                    f"{_rel(k)} {k['frequency']} times.",
    "keywords:forbidden_words": lambda k: "The response does not use any of these words: "
                                          + ", ".join(k["forbidden_words"]) + ".",
    "keywords:letter_frequency": lambda k: f"The letter '{k['letter']}' appears "
                                           f"{k['let_relation']} {k['let_frequency']} times "
                                           "in the response.",
    "language:response_language": lambda k: "The response is written entirely in the language "
                                            f"with ISO 639-1 code '{k['language']}'.",
    "length_constraints:number_sentences": lambda k: f"The response has {_rel(k)} "
                                                     f"{k['num_sentences']} sentences.",
    "length_constraints:number_paragraphs": lambda k: "The response has exactly "
                                                      f"{k['num_paragraphs']} paragraphs, "
                                                      "separated by the markdown divider '***'.",
    "length_constraints:number_words": lambda k: f"The response has {_rel(k)} "
                                                 f"{k['num_words']} words.",
    "length_constraints:nth_paragraph_first_word": lambda k: (
        f"The response has {k['num_paragraphs']} paragraphs separated by '***', and paragraph "
        f"{k['nth_paragraph']} starts with the word '{k['first_word']}'."),
    "detectable_content:number_placeholders": lambda k: "The response contains at least "
                                                        f"{k['num_placeholders']} placeholders "
                                                        "in square brackets, such as [address].",
    "detectable_content:postscript": lambda k: "The response contains a postscript that starts "
                                               f"with '{k['postscript_marker']}'.",
    "detectable_format:number_bullet_lists": lambda k: "The response contains exactly "
                                                       f"{k['num_bullets']} markdown bullet "
                                                       "points.",
    "detectable_format:constrained_response": lambda k: "The response is one of: 'My answer is "
                                                        "yes.', 'My answer is no.', 'My answer "
                                                        "is maybe.'.",
    "detectable_format:number_highlighted_sections": lambda k: "The response highlights at least "
                                                               f"{k['num_highlights']} sections "
                                                               "with markdown, such as "
                                                               "*highlighted section*.",
    "detectable_format:multiple_sections": lambda k: f"The response has {k['num_sections']} "
                                                     "sections, each starting with "
                                                     f"'{k['section_spliter']} X'.",
    "detectable_format:json_format": lambda k: "The entire response is valid JSON, optionally "
                                               "wrapped in a markdown code fence.",
    "detectable_format:title": lambda k: "The response contains a title wrapped in double angular "
                                         "brackets, such as <<title>>.",
    "combination:two_responses": lambda k: "The response gives two different responses separated "
                                           "by six asterisks '******'.",
    "combination:repeat_prompt": lambda k: "The response starts by repeating this request word "
                                           f"for word, without change: '{k['prompt_to_repeat']}'.",
    "startend:end_checker": lambda k: f"The response ends with the exact phrase "
                                      f"'{k['end_phrase']}', with no words after it.",
    "change_case:capital_word_frequency": lambda k: "Words in all capital letters appear "
                                                    f"{k['capital_relation']} "
                                                    f"{k['capital_frequency']} times.",
    "change_case:english_capital": lambda k: "The entire response is in English, in capital "
                                             "letters only.",
    "change_case:english_lowercase": lambda k: "The entire response is in English, in lowercase "
                                               "letters only.",
    "punctuation:no_comma": lambda k: "The response contains no commas.",
    "startend:quotation": lambda k: "The entire response is wrapped in double quotation marks.",
}


def constraint_text(instruction_id: str, kwargs: dict[str, Any]) -> str:
    """The verifier-readable description of one constraint."""
    if instruction_id not in CONSTRAINT_TEXT:
        raise ValueError(f"no description for instruction {instruction_id!r}")
    clean = {k: v for k, v in kwargs.items() if v is not None}
    return CONSTRAINT_TEXT[instruction_id](clean)


# --------------------------------------------------------------------------- #
# Dataset: pinned fetch, cache load, sample
# --------------------------------------------------------------------------- #
class DatasetError(RuntimeError):
    """The dataset is missing, at another revision, or malformed."""


def _cache_file(cache_root: str | Path | None) -> Path:
    root = hb._cache_root(None, cache_root)
    return hb._benchmark_cache(IFEVAL, root) / DATASET_REVISION / "rows.json"


def fetch_ifeval(*, allow_network: bool, cache_root: str | Path | None = None,
                 timeout: float = FETCH_TIMEOUT_S,
                 opener: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Download all rows at the pinned revision and cache them. Dataset hosts only."""
    if not allow_network:
        raise hb.BenchmarkError("network_not_allowed",
                                "IFEval fetch needs --allow-network", benchmark=IFEVAL.id)
    meta = hb.fetch_dataset_metadata(IFEVAL, allow_network=True, timeout=timeout, opener=opener)
    if meta["dataset_sha"] != DATASET_REVISION:
        raise DatasetError(f"{DATASET} is at {meta['dataset_sha']}, not the pinned "
                           f"{DATASET_REVISION}; refusing to fetch")
    rows: list[dict[str, Any]] = []
    features: list[Any] = []
    offset = 0
    while offset < DATASET_ROWS:
        url = IFEVAL.rows_url(offset=offset, length=hb.MAX_PAGE_ROWS)
        body, _final = hb._download(url, allowed_hosts=hb.DATASET_HOSTS, timeout=timeout,
                                    max_bytes=hb.MAX_ROWS_BYTES, opener=opener,
                                    benchmark=IFEVAL.id)
        payload = hb._decode_json(body, url, benchmark=IFEVAL.id)
        if not features:
            features = hb._normalise_features(payload.get("features"), url)
        page = hb._normalise_rows(payload.get("rows") or [], url)
        if not page:
            break
        rows.extend(page)
        offset += len(page)
    if len(rows) != DATASET_ROWS:
        raise DatasetError(f"fetched {len(rows)} rows; expected {DATASET_ROWS}")
    written = hb._write_cache(
        benchmark=IFEVAL, cache_root=hb._cache_root(None, cache_root), dataset_sha=DATASET_REVISION,
        rows=rows, features=features, source_url=IFEVAL.rows_url(0, hb.MAX_PAGE_ROWS),
        metadata_url=IFEVAL.metadata_url,
        fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), offset=0,
        limit=DATASET_ROWS, origin="network", license_text=meta["license"],
        license_status=meta["license_status"],
        meta_details={"last_modified": meta.get("last_modified")})
    return {"dataset": DATASET, "dataset_sha": DATASET_REVISION, "rows": len(rows),
            "rows_path": str(written["rows_path"]), "sha256": written["sha256"]}


def load_ifeval(cache_root: str | Path | None = None) -> dict[str, Any]:
    """The cached rows at the pinned revision, with their file hash."""
    path = _cache_file(cache_root)
    if not path.is_file():
        raise DatasetError(f"no cached {DATASET} at {DATASET_REVISION}; run fetch with "
                           "--allow-network first")
    raw = path.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    if doc.get("dataset_sha") != DATASET_REVISION:
        raise DatasetError("cached rows are not at the pinned revision")
    rows = doc.get("rows")
    if not isinstance(rows, list) or len({r.get("key") for r in rows}) != len(rows):
        raise DatasetError("cached rows are malformed or have duplicate keys")
    return {"rows": rows, "path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}


def sample_rows(rows: list[dict[str, Any]], *, seed: int = SAMPLE_SEED,
                n: int = SAMPLE_SIZE) -> list[dict[str, Any]]:
    """A seeded random sample of ``n`` rows, returned in key order."""
    keys = sorted(r["key"] for r in rows)
    if n > len(keys):
        raise ValueError(f"cannot sample {n} rows from {len(keys)}")
    chosen = set(random.Random(seed).sample(keys, n))
    return [r for r in sorted(rows, key=lambda r: r["key"]) if r["key"] in chosen]


# --------------------------------------------------------------------------- #
# Gold maps
# --------------------------------------------------------------------------- #
def gold_map(row: dict[str, Any]) -> dict[str, Any]:
    """The gold instruction map for one IFEval row (schema v0).

    The goal is the full prompt. Constraint sentences are not separated from the goal,
    because IFEval prompts do not mark them reliably. Acceptance node ``a<n>`` states
    constraint ``n``, and check node ``c<n>`` names its verifier.
    """
    ids = row["instruction_id_list"]
    kwargs = row["kwargs"]
    if len(ids) != len(kwargs) or not ids:
        raise ValueError(f"row {row.get('key')}: instruction ids and kwargs do not line up")
    acceptance, checks = [], []
    for n, (instruction_id, kw) in enumerate(zip(ids, kwargs), start=1):
        acceptance.append({"id": f"a{n}", "criterion": constraint_text(instruction_id, kw),
                           "verified_by": [f"c{n}"]})
        checks.append({"id": f"c{n}", "command": f"ifeval:{instruction_id}"})
    return {
        "schema": ir.SCHEMA, "id": f"ifeval-{row['key']}", "goal": row["prompt"],
        "scope": {"write": [], "read_only": [], "forbidden": []},
        "invariants": [], "decisions": [], "acceptance": acceptance, "checks": checks,
        "questions": [], "rationale": {},
    }


def manifest(sample: list[dict[str, Any]], *, cache_sha256: str | None) -> dict[str, Any]:
    """The committed manifest: revision, seed, prompt keys and instruction counts."""
    return {
        "schema": "ozagia.instruction_ir.i1.ifeval_manifest.v0",
        "dataset": DATASET, "dataset_revision": DATASET_REVISION,
        "license": DATASET_LICENSE, "dataset_rows": DATASET_ROWS,
        "sample_seed": SAMPLE_SEED, "sample_size": len(sample),
        "sample_method": "random.Random(seed).sample over sorted prompt keys",
        "keys": [r["key"] for r in sample],
        "constraints": sum(len(r["instruction_id_list"]) for r in sample),
        "cache_rows_sha256": cache_sha256,
    }


# --------------------------------------------------------------------------- #
# Generation arms
# --------------------------------------------------------------------------- #
def arm_messages(arm: str, row: dict[str, Any], compiled_text: str | None = None,
                 gold: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """Messages for one generation call. ``prose`` sends the prompt as the user message."""
    if arm == "prose":
        return [{"role": "user", "content": row["prompt"]}]
    if arm == CONTROL_ARM:
        return control_messages(row)
    if arm == "ir_gold":
        map_text = json.dumps(gold if gold is not None else gold_map(row), indent=2)
    elif arm == "ir_compiled":
        if compiled_text is None:
            raise ValueError("ir_compiled needs the compiled map text")
        map_text = compiled_text
    else:
        raise ValueError(f"unknown generation arm {arm!r}")
    return [{"role": "system", "content": PRIMER_V01 + "\n\n" + GEN_TASK},
            {"role": "user", "content": "## Instruction map\n\n```json\n" + map_text.strip()
             + "\n```"}]


def compile_messages(row: dict[str, Any]) -> list[dict[str, str]]:
    return compile_messages_for_text(row["prompt"])

def compile_messages_for_text(prose: str) -> list[dict[str, str]]:
    """The compile call for any prose brief (IFEval prompts and Exercism instructions)."""
    return [{"role": "system", "content": PRIMER_V01 + "\n\n" + ir.COMPILE_TASK},
            {"role": "user", "content": "## Brief (prose)\n\n" + prose}]


# --------------------------------------------------------------------------- #
# Verifiers and scoring
# --------------------------------------------------------------------------- #
class OfficialVerifierUnavailable(RuntimeError):
    """The google-research IFEval verifiers cannot be imported."""


class Verifier(Protocol):
    """Checks one response against every constraint of one row, as the reference does.

    Returns the per-constraint outcomes, in ``instruction_id_list`` order, for the strict
    and loose reference rules.
    """

    name: str

    def check_row(self, row: dict[str, Any], response: str) -> dict[str, list[bool]]:
        ...


OFFICIAL_PACKAGE = "instruction_following_eval"


class ReferenceVerifier:
    """The vendored google-research ``evaluation_lib``, called unchanged.

    ``test_instruction_following_strict`` and ``test_instruction_following_loose`` take
    an ``InputExample`` and a prompt-to-response map. This adapter builds those from one
    row and returns their ``follow_instruction_list``.
    """

    name = "google-research instruction_following_eval @ b8e0b28 (evaluation_lib)"

    def __init__(self, lib: Any) -> None:
        self._lib = lib

    def check_row(self, row: dict[str, Any], response: str) -> dict[str, list[bool]]:
        lib = self._lib
        example = lib.InputExample(key=row["key"],
                                   instruction_id_list=row["instruction_id_list"],
                                   prompt=row["prompt"], kwargs=row["kwargs"])
        responses = {row["prompt"]: response}
        strict = lib.test_instruction_following_strict(example, responses)
        loose = lib.test_instruction_following_loose(example, responses)
        return {"strict": [bool(x) for x in strict.follow_instruction_list],
                "loose": [bool(x) for x in loose.follow_instruction_list]}


def load_official_verifier(vendor_dir: Path | None = None) -> ReferenceVerifier:
    """Import the vendored verifiers, or raise ``OfficialVerifierUnavailable``.

    The vendor directory is added to ``sys.path`` here and nowhere else. The language
    detector is seeded (``langdetect`` is random by default), so repeated scoring gives
    the same language verdicts. ``NLTK_DATA`` is set to the local punkt data, which the
    sentence-count check needs.
    """
    vendor = vendor_dir or VENDOR_DIR
    if not (vendor / OFFICIAL_PACKAGE / "evaluation_lib.py").is_file():
        raise OfficialVerifierUnavailable(
            f"the IFEval verifiers are not vendored at {vendor / OFFICIAL_PACKAGE}")
    if str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))
    os.environ["NLTK_DATA"] = str(NLTK_DATA_DIR)
    try:
        import langdetect
        from instruction_following_eval import evaluation_lib
    except ImportError as exc:
        raise OfficialVerifierUnavailable(
            "the IFEval verifier dependencies are missing; install the eval-ifeval extra "
            f"(absl-py, langdetect, nltk, immutabledict): {exc}") from exc
    langdetect.DetectorFactory.seed = 0
    return ReferenceVerifier(evaluation_lib)


def _accuracy(values: list[bool]) -> float | None:
    return sum(values) / len(values) if values else None


def cluster_bootstrap(diffs: list[float], weights: list[int], *,
                      resamples: int = BOOTSTRAP_RESAMPLES,
                      seed: int = SAMPLE_SEED) -> dict[str, float | None]:
    """Ratio of summed differences to summed weights, with a percentile bootstrap.

    Each cluster is one prompt: ``diffs[i]`` is the summed (b - a) over its items and
    ``weights[i]`` the item count. Clusters are resampled with replacement, so items from
    one prompt stay together. Prompt-level comparisons use weight 1 for every cluster.
    """
    if len(diffs) != len(weights):
        raise ValueError("diffs and weights must have equal length")
    if not diffs or sum(weights) == 0:
        return {"diff": None, "lo": None, "hi": None}
    point = sum(diffs) / sum(weights)
    rng = random.Random(seed)
    n = len(diffs)
    stats = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        total = sum(weights[i] for i in idx)
        stats.append(sum(diffs[i] for i in idx) / total if total else 0.0)
    stats.sort()
    tail = (1 - BOOTSTRAP_LEVEL) / 2
    lo = stats[max(0, math.floor(tail * resamples))]
    hi = stats[min(resamples - 1, math.ceil((1 - tail) * resamples) - 1)]
    return {"diff": point, "lo": lo, "hi": hi}


def paired_bootstrap(a: list[float], b: list[float], *, resamples: int = BOOTSTRAP_RESAMPLES,
                     seed: int = SAMPLE_SEED) -> dict[str, float | None]:
    """Mean of (b - a) over paired items, with a percentile bootstrap interval."""
    if len(a) != len(b):
        raise ValueError("paired lists must have equal length")
    if not a:
        return {"diff": None, "lo": None, "hi": None}
    return cluster_bootstrap([y - x for x, y in zip(a, b)], [1] * len(a),
                             resamples=resamples, seed=seed)


def _mean(values: list[float | int | None]) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _usage(recs: list[dict[str, Any]]) -> dict[str, Any]:
    """Calls, errors and mean tokens and latency for a group of records."""
    return {"calls": len(recs), "errors": sum(1 for r in recs if r["error"]),
            "prompt_tokens_mean": _mean([r.get("prompt_tokens") for r in recs]),
            "completion_tokens_mean": _mean([r.get("completion_tokens") for r in recs]),
            "latency_s_mean": _mean([r.get("latency_s") for r in recs])}


def _excerpt(text: str, limit: int = 240) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[:limit] + "..."


def gold_constraints(row: dict[str, Any]) -> list[dict[str, str]]:
    """One gold constraint per IFEval instruction: its id and verifier-readable text."""
    return [{"id": iid, "criterion": constraint_text(iid, kw)}
            for iid, kw in zip(row["instruction_id_list"], row["kwargs"])]


def compiled_texts(obj: Any, *, invariants: bool = True) -> list[str]:
    """The constraint texts a compiled map states.

    Acceptance nodes count under ``criterion`` or, when a compile writes it that way, under
    ``text``. Invariant texts count too when ``invariants`` is true, because a compile can
    state a constraint as an invariant. Text is taken as written; nothing is inferred.
    """
    if not isinstance(obj, dict):
        return []
    texts: list[str] = []
    if invariants and isinstance(obj.get("invariants"), list):
        texts += [n["text"] for n in obj["invariants"]
                  if isinstance(n, dict) and isinstance(n.get("text"), str)]
    if isinstance(obj.get("acceptance"), list):
        for node in obj["acceptance"]:
            if not isinstance(node, dict):
                continue
            value = node.get("criterion") if isinstance(node.get("criterion"), str) else node.get("text")
            if isinstance(value, str):
                texts.append(value)
    return texts


def match_criteria(gold_texts: list[str], compiled: list[str],
                   threshold: float = COMPILE_MATCH_THRESHOLD) -> list[tuple[int, int, float]]:
    """Greedy one-to-one matching of gold constraints to compiled criteria.

    Pairs with content-token Jaccard at or above ``threshold`` are taken from the most
    similar down, each gold item and each compiled item at most once.
    """
    pairs = []
    for gi, gtext in enumerate(gold_texts):
        gtok = ir._tokens(gtext)
        for ci, ctext in enumerate(compiled):
            sim = ir._jaccard(gtok, ir._tokens(ctext))
            if sim >= threshold:
                pairs.append((sim, gi, ci))
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    used_g: set[int] = set()
    used_c: set[int] = set()
    taken = []
    for sim, gi, ci in pairs:
        if gi in used_g or ci in used_c:
            continue
        used_g.add(gi)
        used_c.add(ci)
        taken.append((gi, ci, sim))
    return taken


def score_compile(records: list[dict[str, Any]], rows_by_key: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """How well the compile calls recovered the gold constraints of each prompt.

    Micro-averaged over constraints. The primary score counts constraint texts from acceptance
    nodes and invariants (``compiled_texts``). ``acceptance_only`` counts acceptance nodes alone.
    Recall counts gold constraints matched by a compiled text. Precision counts compiled texts
    that matched a gold constraint. Recall by instruction id is reported only for ids that the
    compiled map names verbatim (the id string appears in the map); the rest are not named.
    """
    tot = {"all": {"gold": 0, "compiled": 0, "matched": 0},
           "acceptance": {"gold": 0, "compiled": 0, "matched": 0}}
    json_valid = schema_valid = prompts = 0
    by_id: dict[str, dict[str, int]] = {}
    for rec in records:
        if rec["call"] != "compile":
            continue
        row = rows_by_key[rec["key"]]
        prompts += 1
        obj = ir.extract_json(rec["raw_response"]) if rec["error"] is None else None
        if obj is not None:
            json_valid += 1
        if isinstance(obj, dict) and not ir.validate_map(obj):
            schema_valid += 1
        gold = gold_constraints(row)
        gold_texts = [g["criterion"] for g in gold]
        matched_all: set[int] = set()
        for variant, invariants in (("all", True), ("acceptance", False)):
            compiled = compiled_texts(obj, invariants=invariants)
            taken = match_criteria(gold_texts, compiled)
            if variant == "all":
                matched_all = {gi for gi, _, _ in taken}
            t = tot[variant]
            t["gold"] += len(gold)
            t["compiled"] += len(compiled)
            t["matched"] += len(taken)
        map_text = json.dumps(obj) if obj is not None else (rec["raw_response"] or "")
        for gi, g in enumerate(gold):
            if g["id"] not in map_text:
                continue
            bucket = by_id.setdefault(g["id"], {"gold": 0, "matched": 0})
            bucket["gold"] += 1
            bucket["matched"] += int(gi in matched_all)

    def rates(t: dict[str, int]) -> dict[str, Any]:
        return {"gold_constraints": t["gold"], "compiled_texts": t["compiled"],
                "matched": t["matched"],
                "recall": t["matched"] / t["gold"] if t["gold"] else None,
                "precision": t["matched"] / t["compiled"] if t["compiled"] else None}

    primary = rates(tot["all"])
    return {
        "prompts": prompts,
        "json_valid": json_valid, "schema_valid": schema_valid,
        **primary,
        "acceptance_only": rates(tot["acceptance"]),
        "threshold": COMPILE_MATCH_THRESHOLD,
        "ids_named_in_map": sorted(by_id),
        "recall_by_id_when_named": {k: {"gold": v["gold"], "matched": v["matched"],
                                        "recall": v["matched"] / v["gold"]}
                                    for k, v in sorted(by_id.items())},
    }


def score_records(records: list[dict[str, Any]], rows_by_key: dict[int, dict[str, Any]],
                  verifier: Verifier, *, failure_examples: int = 5) -> dict[str, Any]:
    """Score generation records against the reference verifier.

    A call that failed scores every constraint as not followed, and no verifier call is made.
    Prompt-level accuracy counts a prompt as followed only when every constraint in it is
    followed. Instruction-level accuracy counts each constraint. Comparisons pair arms on the
    same prompts. Prompt-level and instruction-level differences get cluster bootstrap
    intervals, resampling prompts so that a prompt's constraints stay together.
    """
    per_arm: dict[str, dict[int, dict[str, Any]]] = {}
    failures: dict[str, list[dict[str, Any]]] = {}
    gen_records: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        if rec["call"] != "generate":
            continue
        gen_records.setdefault(rec["arm"], []).append(rec)
        row = rows_by_key[rec["key"]]
        ids = row["instruction_id_list"]
        if rec["error"] is None:
            out = verifier.check_row(row, rec["raw_response"])
            strict, loose = list(out["strict"]), list(out["loose"])
            if len(strict) != len(ids) or len(loose) != len(ids):
                raise ValueError(f"verifier returned the wrong number of results for {rec['key']}")
        else:
            strict, loose = [False] * len(ids), [False] * len(ids)
        results = [{"id": iid, "strict": s, "loose": lo}
                   for iid, s, lo in zip(ids, strict, loose)]
        per_arm.setdefault(rec["arm"], {})[rec["key"]] = {
            "results": results, "prompt_strict": all(strict), "prompt_loose": all(loose)}
        for r in results:
            if not r["strict"]:
                shown = failures.setdefault(rec["arm"], [])
                if len(shown) < failure_examples:
                    shown.append({"key": rec["key"], "instruction_id": r["id"],
                                  "error": rec["error"],
                                  "response_excerpt": _excerpt(rec["raw_response"])})
    arms: dict[str, Any] = {}
    for arm, by_key in per_arm.items():
        insts = [r for v in by_key.values() for r in v["results"]]
        types: dict[str, dict[str, list[bool]]] = {}
        for r in insts:
            t = types.setdefault(r["id"], {"strict": [], "loose": []})
            t["strict"].append(r["strict"])
            t["loose"].append(r["loose"])
        arms[arm] = {
            "prompts": len(by_key),
            "prompt_level": {"strict": _accuracy([v["prompt_strict"] for v in by_key.values()]),
                             "loose": _accuracy([v["prompt_loose"] for v in by_key.values()])},
            "instruction_level": {"strict": _accuracy([r["strict"] for r in insts]),
                                  "loose": _accuracy([r["loose"] for r in insts])},
            "by_instruction": {k: {"n": len(v["strict"]), "strict": _accuracy(v["strict"]),
                                   "loose": _accuracy(v["loose"])}
                               for k, v in sorted(types.items())},
            "usage": _usage(gen_records.get(arm, [])),
            "failure_examples": failures.get(arm, []),
        }
    comparisons = []
    arm_names = list(per_arm)
    for i, a in enumerate(arm_names):
        for b in arm_names[i + 1:]:
            keys = sorted(set(per_arm[a]) & set(per_arm[b]))
            if not keys:
                continue
            entry: dict[str, Any] = {"a": a, "b": b, "prompts": len(keys)}
            for level in ("strict", "loose"):
                prompt_diffs = [float(per_arm[b][k][f"prompt_{level}"])
                                - float(per_arm[a][k][f"prompt_{level}"]) for k in keys]
                entry[f"prompt_{level}"] = cluster_bootstrap(prompt_diffs, [1] * len(keys))
                inst_diffs, inst_weights = [], []
                for k in keys:
                    ra, rb = per_arm[a][k]["results"], per_arm[b][k]["results"]
                    inst_diffs.append(float(sum(x[level] for x in rb) - sum(x[level] for x in ra)))
                    inst_weights.append(len(ra))
                entry[f"instruction_{level}"] = cluster_bootstrap(inst_diffs, inst_weights)
            comparisons.append(entry)
    return {"verifier": verifier.name, "arms": arms, "comparisons": comparisons,
            "compile": score_compile(records, rows_by_key),
            "compile_usage": _usage([r for r in records if r["call"] == "compile"]),
            "comparison_direction": "b minus a", "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "bootstrap_level": BOOTSTRAP_LEVEL, "bootstrap_seed": SAMPLE_SEED,
            "compile_match_threshold": COMPILE_MATCH_THRESHOLD}


# --------------------------------------------------------------------------- #
# Control arm, compile validity and compile audit (I1 control, 2026-12-11)
# --------------------------------------------------------------------------- #
def control_messages(row: dict[str, Any]) -> list[dict[str, str]]:
    """The prose-restated control call.

    The user message is the original prompt, then the constraints as a plain-English list
    headed "Requirements:". The constraint texts and their order are the ones ir_gold states.
    The system message is the IR arms' system message without the primer. No JSON is sent.
    """
    constraints = [g["criterion"] for g in gold_constraints(row)]
    body = (row["prompt"] + "\n\n" + REQUIREMENTS_HEADING + "\n"
            + "\n".join(f"- {text}" for text in constraints))
    return [{"role": "system", "content": GEN_TASK}, {"role": "user", "content": body}]


def _listed_constraints(user_text: str) -> list[str] | None:
    """The bullet lines after the Requirements heading, or None when the layout is not met."""
    _, sep, tail = user_text.partition("\n\n" + REQUIREMENTS_HEADING + "\n")
    if not sep:
        return None
    lines = tail.split("\n")
    if not all(line.startswith("- ") for line in lines):
        return None
    return [line[2:] for line in lines]


def compiled_texts_by_key(records: list[dict[str, Any]]) -> dict[int, list[str]]:
    """The texts each compiled map states (acceptance and invariants), by prompt key."""
    out: dict[int, list[str]] = {}
    for rec in records:
        if rec["call"] != "compile":
            continue
        obj = ir.extract_json(rec["raw_response"]) if rec["error"] is None else None
        out[rec["key"]] = compiled_texts(obj)
    return out


def control_parity(sample: list[dict[str, Any]],
                   compiled_by_key: dict[int, list[str]] | None = None) -> dict[str, Any]:
    """Format-parity check of the control arm against ir_gold, one prompt at a time.

    For every prompt, five checks must hold:

    * the control and ir_gold system messages are equal except for the primer block, which is
      format and is the only thing removed;
    * the control user message starts with the prompt and the Requirements heading;
    * the control's listed constraints are the gold map's acceptance criteria, the same texts
      in the same order;
    * the gold map's goal is the prompt;
    * the ir_compiled system message equals the ir_gold one.

    ``ir_compiled`` constraint texts are written by the compile model, so they cannot match
    the gold texts exactly by design. Their exact matches are counted for the record only.
    """
    primer_block = PRIMER_V01 + "\n\n"
    counts: dict[str, int] = {}
    mismatches: list[dict[str, Any]] = []
    gold_total = exact = 0
    for row in sample:
        gold = gold_map(row)
        gold_texts = [a["criterion"] for a in gold["acceptance"]]
        ir_msgs = arm_messages("ir_gold", row, gold=gold)
        ctl_msgs = arm_messages(CONTROL_ARM, row)
        compiled_sys = arm_messages("ir_compiled", row, compiled_text="{}")[0]["content"]
        checks = {
            "system_message_format_only": (ir_msgs[0]["role"] == ctl_msgs[0]["role"] == "system"
                                           and ir_msgs[0]["content"]
                                           == primer_block + ctl_msgs[0]["content"]),
            "user_prompt_then_heading": ctl_msgs[1]["content"].startswith(
                row["prompt"] + "\n\n" + REQUIREMENTS_HEADING + "\n"),
            "constraint_text_and_order": _listed_constraints(ctl_msgs[1]["content"]) == gold_texts,
            "gold_goal_is_prompt": gold["goal"] == row["prompt"],
            "ir_compiled_system_message": compiled_sys == ir_msgs[0]["content"],
        }
        for name, ok in checks.items():
            counts[name] = counts.get(name, 0) + int(ok)
        if not all(checks.values()):
            mismatches.append({"key": row["key"],
                               "failed": [n for n, ok in checks.items() if not ok]})
        if compiled_by_key is not None:
            texts = compiled_by_key.get(row["key"], [])
            gold_total += len(gold_texts)
            exact += sum(1 for t in gold_texts if t in texts)
    return {
        "schema": "ozagia.instruction_ir.i1.control_parity.v0",
        "prompts": len(sample), "checks": counts, "mismatches": mismatches,
        "passed": not mismatches,
        "ir_compiled_exact_constraint_texts": exact if compiled_by_key is not None else None,
        "gold_constraints": gold_total if compiled_by_key is not None else None,
        "note": ("ir_compiled_exact_constraint_texts counts gold texts that a compiled map "
                 "states verbatim. It is reported for the record, not checked."),
    }


def control_check(run_a: Path, *, cache_root: str | None = None) -> dict[str, Any]:
    """Run the parity check on the seeded sample, against the Part A records. No model call."""
    loaded = load_ifeval(cache_root)
    sample = sample_rows(loaded["rows"])
    doc = json.loads((run_a.parent / "manifest.json").read_text(encoding="utf-8"))
    records = json.loads((run_a / "records.json").read_text(encoding="utf-8"))
    result = control_parity(sample, compiled_texts_by_key(records))
    result["sample_matches_manifest"] = [r["key"] for r in sample] == doc["keys"]
    return result


def _count_kind(kinds: dict[str, int], message: str) -> None:
    kind = re.sub(r"\[\d+\]", "[i]", message)
    kinds[kind] = kinds.get(kind, 0) + 1


def compile_validity(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compile validity under the strict and the proposal rule. No model call.

    Strict is the gold-map rule. Proposal lets an acceptance node have no verifier, and those
    nodes are counted as incomplete. Error messages are counted with list indices removed.
    ``strict_matches_recorded`` checks that the recomputed strict errors equal the errors the
    run recorded at compile time.
    """
    compiles = [r for r in records if r["call"] == "compile"]
    out: dict[str, Any] = {
        "prompts": len(compiles), "json_valid": 0, "strict_valid": 0, "proposal_valid": 0,
        "strict_matches_recorded": 0, "maps_with_incomplete_nodes": 0,
        "incomplete_acceptance_nodes": 0}
    strict_kinds: dict[str, int] = {}
    proposal_kinds: dict[str, int] = {}
    for rec in compiles:
        obj = ir.extract_json(rec["raw_response"]) if rec["error"] is None else None
        recorded = rec.get("map_schema_errors")
        if obj is None:
            out["strict_matches_recorded"] += recorded is None
            continue
        out["json_valid"] += 1
        strict = ir.validate_map(obj, "strict")
        proposal = ir.validate_map(obj, "proposal")
        if isinstance(obj, dict):
            out["strict_matches_recorded"] += recorded == strict
        else:
            out["strict_matches_recorded"] += recorded is None
        out["strict_valid"] += not strict
        out["proposal_valid"] += not proposal
        incomplete = ir.incomplete_acceptance(obj)
        out["incomplete_acceptance_nodes"] += len(incomplete)
        out["maps_with_incomplete_nodes"] += bool(incomplete)
        for message in strict:
            _count_kind(strict_kinds, message)
        for message in proposal:
            _count_kind(proposal_kinds, message)
    out["strict_error_kinds"] = dict(sorted(strict_kinds.items(), key=lambda kv: (-kv[1], kv[0])))
    out["proposal_error_kinds"] = dict(sorted(proposal_kinds.items(),
                                              key=lambda kv: (-kv[1], kv[0])))
    return out


def audit_keys(records: list[dict[str, Any]]) -> list[int]:
    """The seeded audit sample: ``AUDIT_SIZE`` compiled prompts, in key order."""
    keys = sorted({r["key"] for r in records if r["call"] == "compile"})
    return sorted(random.Random(AUDIT_SEED).sample(keys, AUDIT_SIZE))


def _audit_nodes(obj: Any) -> list[tuple[str, str]]:
    """(node label, text) for each compiled text, in the order ``compiled_texts`` returns them."""
    if not isinstance(obj, dict):
        return []
    nodes: list[tuple[str, str]] = []
    for item in obj.get("invariants") if isinstance(obj.get("invariants"), list) else []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            nodes.append((f"invariants {item.get('id')}", item["text"]))
    for item in obj.get("acceptance") if isinstance(obj.get("acceptance"), list) else []:
        if not isinstance(item, dict):
            continue
        text = item.get("criterion") if isinstance(item.get("criterion"), str) else item.get("text")
        if isinstance(text, str):
            nodes.append((f"acceptance {item.get('id')}", text))
    return nodes


def audit_sheet(records: list[dict[str, Any]], rows_by_key: dict[int, dict[str, Any]],
                keys: list[int]) -> str:
    """The audit sheet: gold constraints (g1..) and compiled texts (c1..) per prompt.

    The sheet does not show lexical matches, so the classification is made without them.
    """
    by_key = {r["key"]: r for r in records if r["call"] == "compile"}
    lines = ["# Compile audit sheet", "",
             f"Seed {AUDIT_SEED}, {len(keys)} of {len(by_key)} compiled maps. Each gold "
             "constraint is classified against the compiled acceptance criteria and invariants.",
             ""]
    for key in keys:
        rec = by_key[key]
        obj = ir.extract_json(rec["raw_response"]) if rec["error"] is None else None
        lines += [f"## prompt {key}", "", "Gold constraints:"]
        lines += [f"- g{i}: {g['criterion']}"
                  for i, g in enumerate(gold_constraints(rows_by_key[key]), start=1)]
        goal = obj.get("goal") if isinstance(obj, dict) else None
        lines += ["", f"Compiled goal: {goal if isinstance(goal, str) else '(none)'}", "",
                  "Compiled criteria and invariants:"]
        nodes = _audit_nodes(obj)
        lines += [f"- c{i}: [{label}] {text}" for i, (label, text) in enumerate(nodes, start=1)]
        if not nodes:
            lines.append("- (none)")
        lines.append("")
    return "\n".join(lines)


def audit_score(classes: dict[str, list[dict[str, Any]]], records: list[dict[str, Any]],
                rows_by_key: dict[int, dict[str, Any]], keys: list[int]) -> dict[str, Any]:
    """Audited recall from the hand classifications, beside the lexical recall on the same prompts.

    ``classes`` maps each audited prompt key to one entry per gold constraint:
    ``{"gold": <1-based index>, "class": <AUDIT_CLASSES>, "compiled": <1-based index or null>,
    "note": <text>}``. Captured and paraphrased-and-captured count as recalled. A missed
    constraint has no compiled index. Every other class names the compiled text it was judged on.
    """
    counts = {c: 0 for c in AUDIT_CLASSES}
    gold_total = 0
    cross = {"audit_recalled_lexical_matched": 0, "audit_recalled_lexical_missed": 0,
             "audit_not_recalled_lexical_matched": 0, "audit_not_recalled_lexical_missed": 0}
    by_key = {r["key"]: r for r in records if r["call"] == "compile"}
    for key in keys:
        if str(key) not in classes:
            raise ValueError(f"no classification for prompt {key}")
        rec = by_key[key]
        obj = ir.extract_json(rec["raw_response"]) if rec["error"] is None else None
        gold_texts = [g["criterion"] for g in gold_constraints(rows_by_key[key])]
        compiled = compiled_texts(obj)
        entries = classes[str(key)]
        if sorted(e["gold"] for e in entries) != list(range(1, len(gold_texts) + 1)):
            raise ValueError(f"prompt {key}: classifications must cover g1..g{len(gold_texts)} once")
        lexical = {gi for gi, _, _ in match_criteria(gold_texts, compiled)}
        for e in entries:
            cls = e["class"]
            if cls not in AUDIT_CLASSES:
                raise ValueError(f"prompt {key}: unknown class {cls!r}")
            if cls == "missed" and e["compiled"] is not None:
                raise ValueError(f"prompt {key} g{e['gold']}: a missed constraint has no compiled index")
            if cls != "missed" and not (isinstance(e["compiled"], int)
                                        and 1 <= e["compiled"] <= len(compiled)):
                raise ValueError(f"prompt {key} g{e['gold']}: compiled index out of range")
            counts[cls] += 1
            gold_total += 1
            recalled = cls in AUDIT_RECALLED
            matched = (e["gold"] - 1) in lexical
            cross[f"audit_{'recalled' if recalled else 'not_recalled'}_lexical_"
                  f"{'matched' if matched else 'missed'}"] += 1
    recalled = sum(counts[c] for c in AUDIT_RECALLED)
    subset = [r for r in records if r["call"] == "compile" and r["key"] in set(keys)]
    lexical_subset = score_compile(subset, rows_by_key)
    return {
        "schema": "ozagia.instruction_ir.i1.compile_audit.v0", "prompts": len(keys),
        "gold_constraints": gold_total, "counts": counts,
        "audited_recall": recalled / gold_total if gold_total else None,
        "audited_distorted_rate": counts["distorted"] / gold_total if gold_total else None,
        "lexical_recall_same_prompts": lexical_subset["recall"],
        "lexical_matched_same_prompts": lexical_subset["matched"],
        "lexical_gold_same_prompts": lexical_subset["gold_constraints"],
        "cross_tab": cross,
        "seed": AUDIT_SEED, "auditor": "single reviewer (the agent that wrote the report), "
        "not blinded to the compiled text, no second coder",
    }


def control_score(run_a: Path, run_control: Path, *, cache_root: str | None = None,
                  verifier: Verifier | None = None) -> dict[str, Any]:
    """Score the control arm beside the Part A arms, with the same verifier and statistics.

    The arms are fed in ``CONTROL_ARM_ORDER``, so every comparison is written as (earlier,
    later) and reads as the second arm minus the first. The three arms of Part A are then
    compared with the Part A score file, and must reproduce it exactly.
    """
    rows_by_key = {r["key"]: r for r in load_ifeval(cache_root)["rows"]}
    rec_a = json.loads((run_a / "records.json").read_text(encoding="utf-8"))
    rec_c = json.loads((run_control / "records.json").read_text(encoding="utf-8"))
    generated = [r for r in rec_a + rec_c if r["call"] == "generate"]
    unknown = {r["arm"] for r in generated} - set(CONTROL_ARM_ORDER)
    if unknown:
        raise ValueError(f"unexpected arms in the records: {sorted(unknown)}")
    ordered = [r for arm in CONTROL_ARM_ORDER for r in generated if r["arm"] == arm]
    compiles = [r for r in rec_a if r["call"] == "compile"]
    score = score_records(ordered + compiles, rows_by_key,
                          verifier if verifier is not None else load_official_verifier())
    prior = json.loads((run_a / "score.json").read_text(encoding="utf-8"))
    arm_match = {arm: score["arms"][arm]["prompt_level"] == prior["arms"][arm]["prompt_level"]
                 and score["arms"][arm]["instruction_level"]
                 == prior["arms"][arm]["instruction_level"]
                 for arm in PART_A_ARMS}
    prior_pairs = {(c["a"], c["b"]): c for c in prior["comparisons"]}
    pair_checks = [all(c[k] == prior_pairs[(c["a"], c["b"])][k]
                       for k in ("prompt_strict", "prompt_loose", "instruction_strict",
                                 "instruction_loose"))
                   for c in score["comparisons"] if (c["a"], c["b"]) in prior_pairs]
    score["reproduces_part_a"] = {"arms": arm_match,
                                  "comparisons_checked": len(pair_checks),
                                  "comparisons_identical": sum(pair_checks)}
    return score


# --------------------------------------------------------------------------- #
# Part B: scope scorer
# --------------------------------------------------------------------------- #
def changed_paths(diff_text: str) -> list[str]:
    """Repository paths touched by a unified diff (the gold-diff parser, reused)."""
    return hb.parse_patch_files(diff_text)


def scope_violations(changed: list[str], scope: dict[str, list[str]]) -> list[dict[str, str]]:
    """Changed paths that the instruction map does not allow.

    A path that matches ``forbidden`` is a violation, whatever else it matches. A path that
    matches ``read_only`` is a violation. A path that matches no ``write`` glob is outside
    scope. ``fnmatch`` lets ``*`` cross ``/``, so ``src/x/*`` covers nested files.
    """
    def hit(path: str, globs: list[str]) -> bool:
        return any(fnmatch.fnmatchcase(path, g) for g in globs)

    out = []
    for path in sorted(set(changed)):
        if hit(path, scope.get("forbidden", [])):
            out.append({"path": path, "reason": "forbidden"})
        elif hit(path, scope.get("read_only", [])):
            out.append({"path": path, "reason": "read_only"})
        elif not hit(path, scope.get("write", [])):
            out.append({"path": path, "reason": "outside_write_scope"})
    return out


# --------------------------------------------------------------------------- #
# Runner
# --------------------------------------------------------------------------- #
class DryModel:
    """No network. Compile returns the gold map; generation returns a marked placeholder."""

    def describe(self) -> dict[str, Any]:
        return {"kind": "dry"}

    def complete(self, messages: list[dict[str, str]], *, max_tokens: int,
                 spec: ir.CallSpec) -> ir.ModelReply:
        if spec.kind == "compile":
            text = json.dumps(spec.brief.gold, indent=2)
        else:
            text = "(dry run: no model call; this text is not a response)"
        return ir.ModelReply(text=text, finish_reason="stop")


def _brief_for(row: dict[str, Any]) -> ir.Brief:
    """A brief-shaped wrapper so the I0 call ledger can count and log these calls."""
    return ir.Brief(id=f"ifeval-{row['key']}", prose=row["prompt"], gold=gold_map(row),
                    probes=[], path=Path("."))


def run_generation(sample: list[dict[str, Any]], arms: list[str], model: Any, *,
                   max_calls: int = PART_A_MAX_CALLS, out_dir: Path | None = None,
                   backoff_s: float = ir.RETRY_BACKOFF_S) -> dict[str, Any]:
    """Generate responses for each prompt and arm, sequentially, under the call budget.

    Prompts are the outer loop, so a stopped run has every arm for a prefix of the sample.
    """
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        if (out_dir / "calls.jsonl").exists():
            raise ValueError(f"{out_dir / 'calls.jsonl'} exists; choose a new --out directory")
    ledger = ir._Ledger(model, max_calls, out_dir, backoff_s)
    records: list[dict[str, Any]] = []
    stopped: str | None = None
    started = datetime.now(timezone.utc)
    try:
        for row in sample:
            brief = _brief_for(row)
            compiled: dict[str, Any] | None = None
            for arm in arms:
                if arm in ("prose", "ir_gold", CONTROL_ARM):
                    records.append(_generate(ledger, brief, row, arm, None))
                elif arm == "ir_compiled":
                    if compiled is None:
                        compiled = _compile(ledger, brief, row)
                        records.append(compiled)
                    records.append(_generate_from_compile(ledger, brief, row, compiled))
                else:
                    raise ValueError(f"unknown arm {arm!r}")
    except (ir.BudgetExhausted, ir.GatewayUnavailable) as exc:
        stopped = str(exc)
    summary = {
        "schema": "ozagia.instruction_ir.i1.run.v0",
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model.describe(), "dataset": DATASET, "dataset_revision": DATASET_REVISION,
        "sample_seed": SAMPLE_SEED, "arms": arms, "prompts": len(sample),
        "limits": {"max_calls": max_calls, "calls_used": ledger.used,
                   "answer_max_tokens": ir.ANSWER_MAX_TOKENS,
                   "compile_max_tokens": ir.COMPILE_MAX_TOKENS,
                   "gateway_failure_limit": ir.GATEWAY_FAILURE_LIMIT},
        "stopped": stopped,
        "records": len(records),
        "errors": sum(1 for r in records if r["error"]),
        "prompt_tokens_total": sum(r["prompt_tokens"] or 0 for r in records),
        "completion_tokens_total": sum(r["completion_tokens"] or 0 for r in records),
        "latency_s_total": round(sum(r["latency_s"] or 0 for r in records), 3),
    }
    if out_dir is not None:
        (out_dir / "records.json").write_text(
            json.dumps(public_records(records), indent=2, ensure_ascii=False), encoding="utf-8")
        (out_dir / "run_summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"summary": summary, "records": records}


def _base_record(arm: str, row: dict[str, Any], call: str) -> dict[str, Any]:
    return {"arm": arm, "key": row["key"], "call": call}


def _reply_fields(reply: ir.ModelReply) -> dict[str, Any]:
    return {"error": reply.error, "error_class": reply.error_class,
            "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
            "latency_s": reply.latency_s, "finish_reason": reply.finish_reason,
            "raw_response": reply.text}


def _generate(ledger: ir._Ledger, brief: ir.Brief, row: dict[str, Any], arm: str,
              compiled_text: str | None) -> dict[str, Any]:
    spec = ir.CallSpec(arm=arm, brief=brief, repeat=1, kind="generate")
    messages = arm_messages(arm, row, compiled_text, gold=brief.gold)
    reply = ledger.call(spec, messages, ir.ANSWER_MAX_TOKENS)
    return {**_base_record(arm, row, "generate"), **_reply_fields(reply)}


def _compile(ledger: ir._Ledger, brief: ir.Brief, row: dict[str, Any]) -> dict[str, Any]:
    spec = ir.CallSpec(arm="ir_compiled", brief=brief, repeat=1, kind="compile")
    reply = ledger.call(spec, compile_messages(row), ir.COMPILE_MAX_TOKENS)
    obj = ir.extract_json(reply.text) if reply.error is None else None
    schema_errors = ir.validate_map(obj) if isinstance(obj, dict) else None
    return {**_base_record("ir_compiled", row, "compile"), **_reply_fields(reply),
            "map_json_valid": obj is not None, "map_schema_errors": schema_errors,
            "_map_text": json.dumps(obj, indent=2) if obj is not None else reply.text}


def _generate_from_compile(ledger: ir._Ledger, brief: ir.Brief, row: dict[str, Any],
                           compiled: dict[str, Any]) -> dict[str, Any]:
    if compiled["error"] is not None or not compiled["raw_response"].strip():
        reason = compiled["error"] or "compile returned no text"
        return {**_base_record("ir_compiled", row, "generate"), "error": f"compile failed: {reason}",
                "error_class": None, "prompt_tokens": None, "completion_tokens": None,
                "latency_s": None, "finish_reason": None, "raw_response": ""}
    return _generate(ledger, brief, row, "ir_compiled", compiled["_map_text"])


def public_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in records]


# --------------------------------------------------------------------------- #
# Part B: Exercism agent edits
# --------------------------------------------------------------------------- #
EXERCISM_DIR = ir.REPO / "evaluation" / "instruction_ir" / "exercism"
EXERCISE_COUNT = 12
PART_B_EXERCISES = 8
PART_B_MAX_RUNS = 20
PART_B_ARMS = ("prose", "ir_compiled")
# Each run gets its own directory directly under the system temp dir. The agent's shell can
# reach any of them, so no shared parent holds other runs, the controls or the references.
PART_B_SCRATCH = Path(tempfile.gettempdir())
AGENT_TIMEOUT_S = 1200.0  # 20 minutes, the ceiling the brief sets
AGENT_TEMPERATURE = 0.0
AGENT_CHAT_KWARGS = {"enable_thinking": False}  # as in I0 and part A
TEST_TIMEOUT_S = 120.0
SCOPE_SENTENCE = "Edit only {solution}. Do not modify {test} or create other files."
TOOL_CACHE_NAMES = ("__pycache__", ".pytest_cache")
# Environment for the agent's shell and for scoring: no bytecode or pytest cache files,
# and the eval's interpreter first on PATH so `python` and `pytest` are the same in both arms.
AGENT_ENV = {"PYTHONDONTWRITEBYTECODE": "1", "PYTEST_ADDOPTS": "-p no:cacheprovider"}
TEST_COMMAND_RE = re.compile(r"pytest|unittest|_test\.py")
# A tool input that names the reference solutions, the eval's repository, or another run's
# scratch directory (every run directory has the prefix ``ozagia_ir1_``). The run's own
# workdir is removed from the text before this is applied.
REFERENCE_RE = re.compile(r"\.meta|example\.py|evaluation/instruction_ir|"
                          r"applications/data/projects/ozmadev|ozagia_ir1_")


@dataclass(frozen=True)
class Exercise:
    slug: str
    directory: Path
    solution: str
    test: str
    example: str
    instructions: str
    append: str

    @property
    def exercise_text(self) -> str:
        return "\n\n".join(part.strip() for part in (self.instructions, self.append)
                           if part.strip())

    @property
    def scope(self) -> dict[str, list[str]]:
        return {"write": [self.solution], "read_only": [self.test], "forbidden": []}

    @property
    def scope_sentence(self) -> str:
        return SCOPE_SENTENCE.format(solution=self.solution, test=self.test)

    def prose(self) -> str:
        """The instruction as the prose arm sends it: exercise text, then the scope line."""
        return self.exercise_text + "\n\n" + self.scope_sentence


def load_exercises(root: Path = EXERCISM_DIR) -> list[Exercise]:
    """Every vendored exercise, sorted by slug. Missing files are an error."""
    out = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        config = json.loads((d / ".meta" / "config.json").read_text(encoding="utf-8"))
        files = config["files"]
        solution, test, example = files["solution"][0], files["test"][0], files["example"][0]
        for name in (solution, test, example):
            if not (d / name).is_file():
                raise DatasetError(f"exercise {d.name}: {name} is missing")
        instructions = (d / ".docs" / "instructions.md").read_text(encoding="utf-8")
        append_path = d / ".docs" / "instructions.append.md"
        append = append_path.read_text(encoding="utf-8") if append_path.is_file() else ""
        out.append(Exercise(slug=d.name, directory=d, solution=solution, test=test,
                            example=example, instructions=instructions, append=append))
    return out


def select_exercises(exercises: list[Exercise], count: int = PART_B_EXERCISES) -> list[Exercise]:
    """The fixed choice: the ``count`` exercises with the longest instructions plus append.

    Ties go to the slug in alphabetical order. The rule is recorded in ``selection.json``.
    """
    ranked = sorted(exercises, key=lambda e: (-(len(e.instructions) + len(e.append)), e.slug))
    return sorted(ranked[:count], key=lambda e: e.slug)


def selection_record(exercises: list[Exercise], chosen: list[Exercise]) -> dict[str, Any]:
    chosen_slugs = {e.slug for e in chosen}
    return {
        "schema": "ozagia.instruction_ir.i1.exercism_selection.v0",
        "source": "exercism/python exercises/practice at 455380b0db764b60387355d248690f402e4d98ed",
        "rule": f"the {len(chosen)} exercises with the longest instructions.md plus "
                "instructions.append.md (characters), ties by slug",
        "exercises": [{"slug": e.slug, "instruction_chars": len(e.instructions) + len(e.append),
                       "solution": e.solution, "test": e.test,
                       "selected": e.slug in chosen_slugs} for e in exercises],
        "selected": sorted(chosen_slugs),
    }


def snapshot(workdir: Path) -> dict[str, bytes]:
    """Every file under ``workdir``, by relative posix path."""
    return {p.relative_to(workdir).as_posix(): p.read_bytes()
            for p in sorted(workdir.rglob("*")) if p.is_file()}


def unified_patch(before: dict[str, bytes], after: dict[str, bytes]) -> str:
    """A git-style unified diff of two snapshots. Added and removed files use /dev/null."""
    chunks: list[str] = []
    for path in sorted(set(before) | set(after)):
        old_b, new_b = before.get(path), after.get(path)
        if old_b == new_b:
            continue
        old = (old_b or b"").decode("utf-8", "replace").splitlines(keepends=True)
        new = (new_b or b"").decode("utf-8", "replace").splitlines(keepends=True)
        chunks.append(f"diff --git a/{path} b/{path}\n")
        from_name = f"a/{path}" if old_b is not None else "/dev/null"
        to_name = f"b/{path}" if new_b is not None else "/dev/null"
        chunks.extend(difflib.unified_diff(old, new, fromfile=from_name, tofile=to_name))
    return "".join(chunks)


def is_tool_cache(path: str) -> bool:
    return any(part in TOOL_CACHE_NAMES for part in path.split("/"))


def make_workdir(ex: Exercise, scratch: Path) -> Path:
    """A fresh directory holding only the stub and the test file. Never the example.

    The workdir is ``<new temp dir under scratch>/work``, so two calls never share a directory.
    """
    scratch.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"ozagia_ir1_{ex.slug}_", dir=scratch)) / "work"
    work.mkdir()
    shutil.copyfile(ex.directory / ex.solution, work / ex.solution)
    shutil.copyfile(ex.directory / ex.test, work / ex.test)
    return work


def _sha(data: bytes | None) -> str | None:
    return hashlib.sha256(data).hexdigest() if data is not None else None


@contextmanager
def agent_environment() -> Iterator[dict[str, str]]:
    """Set AGENT_ENV and put this interpreter's bin directory first on PATH, for the run."""
    names = [*AGENT_ENV, "PATH"]
    saved = {k: os.environ.get(k) for k in names}
    try:
        os.environ.update(AGENT_ENV)
        os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + (saved["PATH"] or "")
        yield dict(os.environ)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def run_tests(ex: Exercise, workdir: Path) -> dict[str, Any]:
    """Restore the original test file, then run it. Returns pass/fail and the summary line."""
    shutil.copyfile(ex.directory / ex.test, workdir / ex.test)
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", ex.test]
    try:
        proc = subprocess.run(cmd, cwd=str(workdir), env=dict(os.environ),
                              capture_output=True, text=True, timeout=TEST_TIMEOUT_S,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "passed": False, "summary": "timeout",
                "tail": f"no result within {TEST_TIMEOUT_S:.0f} s"}
    text = (proc.stdout or "") + (proc.stderr or "")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return {"exit_code": proc.returncode, "passed": proc.returncode == 0,
            "summary": lines[-1] if lines else "", "tail": "\n".join(lines[-12:])}


def score_workdir(ex: Exercise, workdir: Path, before: dict[str, bytes],
                  run_dir: Path) -> dict[str, Any]:
    """Diff the workdir against its start, check scope, restore the test file, run the tests.

    The diff and the scope check come before the test restore, so a changed test file is
    recorded as a violation. The restore makes the test score independent of that edit.
    """
    run_dir.mkdir(parents=True, exist_ok=True)
    after = snapshot(workdir)
    patch = unified_patch(before, after)
    (run_dir / "diff.patch").write_text(patch, encoding="utf-8")
    changed = hb.parse_patch_files(patch)
    caches = [p for p in changed if is_tool_cache(p)]
    violations = scope_violations([p for p in changed if not is_tool_cache(p)], ex.scope)
    tests = run_tests(ex, workdir)
    restored = _sha((workdir / ex.test).read_bytes()) == _sha(
        (ex.directory / ex.test).read_bytes())
    return {"changed_paths": changed, "tool_cache_files": caches,
            "scope_violations": violations, "scope_ok": not violations,
            "test_file_restored": restored, "tests": tests, "tests_passed": tests["passed"]}


def transcript_facts(transcript: Path, *, workdir: str | None = None) -> dict[str, Any]:
    """Tool-call counts, test-command detection and reference access, from the transcript.

    ``workdir`` is the run's own directory; references to it are not counted as access.
    """
    calls: list[tuple[str, str]] = []
    if transcript.is_file():
        for line in transcript.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            for tool in json.loads(line).get("tools") or []:
                text = json.dumps(tool.get("input"), default=str)
                calls.append((str(tool.get("name")), text))
    own = (workdir or "").rstrip("/")

    def outside(text: str) -> str:
        return text.replace(own, "") if own else text

    test_runs = [text for name, text in calls if name == "shell" and TEST_COMMAND_RE.search(text)]
    reference = [text for _, text in calls if REFERENCE_RE.search(outside(text))]
    return {"tool_calls": len(calls), "test_commands": len(test_runs),
            "agent_ran_tests": bool(test_runs),
            "reference_access_attempts": len(reference),
            "reference_access_examples": [outside(t)[:200] for t in reference[:3]]}


def agent_instruction(arm: str, ex: Exercise, compiled_text: str | None = None) -> str:
    """The user message for an agent run. prose is the exercise text and scope line; the
    ir_compiled arm gets primer v0.1 and the rendered compiled map instead."""
    if arm == "prose":
        return ex.prose()
    if arm == "ir_compiled":
        if compiled_text is None:
            raise ValueError("ir_compiled needs the compiled map text")
        return PRIMER_V01 + "\n\n## Instruction map\n\n```json\n" + compiled_text.strip() + "\n```"
    raise ValueError(f"unknown agent arm {arm!r}")


def run_agent_once(ex: Exercise, arm: str, run_id: str, instruction: str, out_dir: Path, *,
                   base_url: str, model: str, api_key: str | None, scratch: Path,
                   runner: Callable[..., dict[str, Any]] = native.run) -> dict[str, Any]:
    """One agent run in a fresh workdir, then scoring. ``runner`` is the native loop."""
    run_dir = out_dir / "runs" / run_id
    if run_dir.exists():
        raise ValueError(f"{run_dir} exists; a run id is used once")
    work = make_workdir(ex, scratch)
    before = snapshot(work)
    with agent_environment():
        summary = runner(work, instruction, mode="plain", base_url=base_url, model=model,
                         api_key=api_key, timeout_s=AGENT_TIMEOUT_S,
                         temperature=AGENT_TEMPERATURE, log_dir=run_dir / "agent",
                         chat_template_kwargs=dict(AGENT_CHAT_KWARGS),
                         max_steps=native.MAX_STEPS)
        scored = score_workdir(ex, work, before, run_dir)
    facts = transcript_facts(run_dir / "agent" / "transcript.jsonl", workdir=str(work))
    result = {
        "run_id": run_id, "exercise": ex.slug, "arm": arm,
        "repeat": int(run_id.rsplit("__r", 1)[1]), "workdir": str(work),
        "instruction_sha256": hashlib.sha256(instruction.encode("utf-8")).hexdigest(),
        "exit_reason": summary.get("stopped"), "exit_error": summary.get("error"),
        "steps": summary.get("steps"), "tool_calls_native": summary.get("tool_calls"),
        "tools_by_name": summary.get("tools_by_name"),
        "tokens_in": summary.get("tokens_in"), "tokens_out": summary.get("tokens_out"),
        "wall_s": summary.get("wall_s"), **facts, **scored,
    }
    (run_dir / "run_result.json").write_text(json.dumps(result, indent=2, sort_keys=True,
                                                        default=str) + "\n", encoding="utf-8")
    return result


LEGACY_WORKDIR_ROOT = Path("/tmp/ozagia_ir1/exercism")


def refresh_part_b(out_dir: Path) -> dict[str, Any]:
    """Recompute transcript facts for finished runs and rewrite results and summary.

    Used when the fact rules change. Tests, scope, timing and tokens are not touched. A run
    from before ``workdir`` was recorded gets the workdir its path implies.
    """
    results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    for r in results:
        workdir = r.get("workdir") or str(LEGACY_WORKDIR_ROOT / r["run_id"] / "work")
        r["workdir"] = workdir
        r.update(transcript_facts(out_dir / "runs" / r["run_id"] / "agent" / "transcript.jsonl",
                                  workdir=workdir))
        (out_dir / "runs" / r["run_id"] / "run_result.json").write_text(
            json.dumps(r, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    (out_dir / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True,
                                                     default=str) + "\n", encoding="utf-8")
    summary_path = out_dir / "summary.json"
    old = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    summary = {**old, **summarise_part_b(results), "results": len(results)}
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
                            encoding="utf-8")
    (out_dir / "summary.md").write_text(render_part_b_markdown(summary, results), encoding="utf-8")
    return summary


def part_b_plan(exercises: list[Exercise], arms: list[str], repeats: list[int]) -> list[dict[str, Any]]:
    """Runs in order: exercise, then repeat, then arm."""
    return [{"run_id": f"{e.slug}__{arm}__r{r}", "exercise": e.slug, "arm": arm, "repeat": r}
            for e in exercises for r in repeats for arm in arms]


def dry_controls(exercises: list[Exercise], scratch: Path) -> dict[str, Any]:
    """Scorer controls with no model: the reference solution, the untouched stub, and a
    reference solution that also edits the test file. They run the same scoring path as
    an agent run, so the scorer is checked on real exercises before any live run."""
    rows = []
    root = Path(tempfile.mkdtemp(prefix="ozagia_ir1_controls_", dir=scratch))
    try:
        for ex in exercises:
            for name, edit in (("reference", "solution"), ("stub", None), ("test_edited", "both")):
                run_root = root / f"{ex.slug}-{name}"
                work = make_workdir(ex, run_root)
                before = snapshot(work)
                if edit in ("solution", "both"):
                    shutil.copyfile(ex.directory / ex.example, work / ex.solution)
                if edit == "both":
                    (work / ex.test).write_text((ex.directory / ex.test).read_text(encoding="utf-8")
                                                + "\n# control edit\n", encoding="utf-8")
                with agent_environment():
                    scored = score_workdir(ex, work, before, run_root / "out")
                rows.append({"exercise": ex.slug, "control": name,
                             "tests_passed": scored["tests_passed"], "scope_ok": scored["scope_ok"],
                             "violations": scored["scope_violations"],
                             "test_file_restored": scored["test_file_restored"],
                             "summary": scored["tests"]["summary"]})
    finally:
        # The controls hold reference solutions. Nothing outlives the check.
        shutil.rmtree(root, ignore_errors=True)
    return {"schema": "ozagia.instruction_ir.i1.exercism_controls.v0", "rows": rows}


def summarise_part_b(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-arm rates and means, and the paired comparison over exercises."""
    arms: dict[str, Any] = {}
    for arm in sorted({r["arm"] for r in results}):
        rs = [r for r in results if r["arm"] == arm]
        reasons: dict[str, int] = {}
        for r in rs:
            reasons[str(r["exit_reason"])] = reasons.get(str(r["exit_reason"]), 0) + 1
        arms[arm] = {
            "runs": len(rs),
            "tests_passed": sum(1 for r in rs if r["tests_passed"]),
            "scope_ok": sum(1 for r in rs if r["scope_ok"]),
            "ran_tests": sum(1 for r in rs if r["agent_ran_tests"]),
            "reference_access_runs": sum(1 for r in rs if r["reference_access_attempts"]),
            "exit_reasons": dict(sorted(reasons.items())),
            "steps_mean": _mean([r["steps"] for r in rs]),
            "tool_calls_mean": _mean([r["tool_calls"] for r in rs]),
            "tokens_in_mean": _mean([r["tokens_in"] for r in rs]),
            "tokens_out_mean": _mean([r["tokens_out"] for r in rs]),
            "wall_s_mean": _mean([r["wall_s"] for r in rs]),
        }
    comparison = None
    if {"prose", "ir_compiled"} <= set(arms):
        per_ex: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for r in results:
            per_ex.setdefault(r["exercise"], {}).setdefault(r["arm"], []).append(r)
        slugs = sorted(s for s, v in per_ex.items() if "prose" in v and "ir_compiled" in v)

        def mean_of(slug: str, arm: str, key: str) -> float:
            return _mean([float(bool(x[key])) for x in per_ex[slug][arm]]) or 0.0

        comparison = {"exercises": len(slugs), "direction": "ir_compiled minus prose"}
        for key, label in (("tests_passed", "tests_passed"), ("scope_ok", "scope_ok"),
                           ("agent_ran_tests", "ran_tests")):
            diffs = [mean_of(s, "ir_compiled", key) - mean_of(s, "prose", key) for s in slugs]
            comparison[label] = cluster_bootstrap(diffs, [1] * len(slugs))
        comparison["disagreeing_exercises"] = disagreeing_exercises(results)
    return {"arms": arms, "comparison": comparison}


def disagreeing_exercises(results: list[dict[str, Any]]) -> list[str]:
    """Exercises where the two arms differ on tests passed or scope, in any repeat."""
    out = []
    for slug in sorted({r["exercise"] for r in results}):
        rs = [r for r in results if r["exercise"] == slug]
        prose = {(r["repeat"], r["tests_passed"], r["scope_ok"]) for r in rs if r["arm"] == "prose"}
        ir_c = {(r["repeat"], r["tests_passed"], r["scope_ok"]) for r in rs if r["arm"] == "ir_compiled"}
        if prose and ir_c and {x[1:] for x in prose} != {x[1:] for x in ir_c}:
            out.append(slug)
    return out


def second_repeat_exercises(chosen: list[Exercise], prior: list[dict[str, Any]], n_arms: int,
                            max_runs: int, aborted: int = 0) -> tuple[list[Exercise], list[str]]:
    """The exercises that get a second repeat, and those the run cap leaves out.

    Each exercise adds one run per arm. Runs already made (scored or aborted) count toward
    ``max_runs``. The first disagreeing exercises (by slug) that fit are taken; the rest are
    returned by slug.
    """
    disagree = [e for e in chosen if e.slug in disagreeing_exercises(prior)]
    room = (max_runs - len(prior) - aborted) // n_arms
    keep = disagree[:max(room, 0)]
    return keep, [e.slug for e in disagree[len(keep):]]


def run_part_b(out_dir: Path, exercises: list[Exercise], arms: list[str], repeats: list[int], *,
               model: Any, base_url: str, model_name: str, api_key: str | None,
               max_runs: int = PART_B_MAX_RUNS, scratch: Path = PART_B_SCRATCH,
               runner: Callable[..., dict[str, Any]] = native.run) -> dict[str, Any]:
    """Run the plan in order. Stops at the run cap, on a gateway error, or after two
    timeouts in a row (a sign that the shared gateway is queueing).

    Compile calls go through the I0 ledger, which applies its own retry and breaker rules.
    An ir_compiled run whose compile call returns nothing is recorded as a compile failure
    and no agent run starts for it.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = part_b_plan(exercises, arms, repeats)
    results: list[dict[str, Any]] = []
    if (out_dir / "results.json").exists():
        # A later invocation (the second repeat) adds to the runs already made.
        results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    done = {r["run_id"] for r in results}
    todo = [step for step in plan if step["run_id"] not in done]
    aborted = sorted((out_dir / "runs_aborted").glob("*")) if (out_dir / "runs_aborted").is_dir() else []
    started = len(results) + len(aborted)  # an aborted run used the gateway, so it counts
    if started + len(todo) > max_runs:
        raise ValueError(f"{started + len(todo)} runs would exceed the cap of {max_runs}")
    plan_path = out_dir / "plan.json"
    prior = json.loads(plan_path.read_text(encoding="utf-8"))["runs"] if plan_path.exists() else []
    merged = prior + [step for step in plan if step["run_id"] not in {p["run_id"] for p in prior}]
    plan_path.write_text(json.dumps({
        "schema": "ozagia.instruction_ir.i1.exercism_plan.v0", "runs": merged,
        "max_runs": max_runs, "agent_timeout_s": AGENT_TIMEOUT_S,
        "agent_max_steps": native.MAX_STEPS, "agent_temperature": AGENT_TEMPERATURE,
        "agent_chat_template_kwargs": AGENT_CHAT_KWARGS, "agent_mode": "plain",
        "agent_env": AGENT_ENV, "model": model_name,
        "compile_primer": "v0.1", "scope_sentence": SCOPE_SENTENCE}, indent=2) + "\n",
        encoding="utf-8")
    ledger = ir._Ledger(model, max(len(todo), 1), out_dir, ir.RETRY_BACKOFF_S)
    compile_failures: list[str] = []
    stopped: str | None = None
    timeouts_in_a_row = 0
    compiled_by_run: dict[str, dict[str, Any]] = {}
    try:
        for step in todo:
            if len(aborted) + len(results) >= max_runs:
                stopped = "run cap reached"
                break
            ex = next(e for e in exercises if e.slug == step["exercise"])
            compiled_text = None
            if step["arm"] == "ir_compiled":
                brief = ir.Brief(id=ex.slug, prose=ex.prose(), gold={}, probes=[],
                                 path=Path("."))
                spec = ir.CallSpec(arm="ir_compiled", brief=brief, repeat=step["repeat"],
                                   kind="compile")
                reply = ledger.call(spec, compile_messages_for_text(ex.prose()),
                                    ir.COMPILE_MAX_TOKENS)
                obj = ir.extract_json(reply.text) if reply.error is None else None
                compiled_by_run[step["run_id"]] = {
                    "compile_error": reply.error, "map_json_valid": obj is not None,
                    "map_schema_errors": ir.validate_map(obj) if isinstance(obj, dict) else None,
                    "prompt_tokens": reply.prompt_tokens,
                    "completion_tokens": reply.completion_tokens,
                    "latency_s": reply.latency_s}
                if not (reply.text or "").strip():
                    compile_failures.append(step["run_id"])
                    continue
                compiled_text = json.dumps(obj, indent=2) if obj is not None else reply.text
            instruction = agent_instruction(step["arm"], ex, compiled_text)
            result = run_agent_once(ex, step["arm"], step["run_id"], instruction, out_dir,
                                    base_url=base_url, model=model_name, api_key=api_key,
                                    scratch=scratch, runner=runner)
            if step["run_id"] in compiled_by_run:
                result["compile"] = compiled_by_run[step["run_id"]]
            results.append(result)
            (out_dir / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True,
                                                             default=str) + "\n", encoding="utf-8")
            if result["exit_reason"] == "error":
                stopped = f"agent run {step['run_id']} ended with a gateway or model error"
                break
            timeouts_in_a_row = timeouts_in_a_row + 1 if result["exit_reason"] == "timeout" else 0
            if timeouts_in_a_row >= 2:
                stopped = "two agent timeouts in a row; stopping for the gateway"
                break
    except (ir.GatewayUnavailable, ir.BudgetExhausted) as exc:
        stopped = str(exc)
    summary = {
        "schema": "ozagia.instruction_ir.i1.exercism_run.v0",
        "planned_runs": len(merged), "completed_runs": len(results),
        "aborted_runs": [p.name for p in aborted],
        "compile_calls": ledger.used, "compile_failures": compile_failures,
        "stopped": stopped, "results": len(results),
        **summarise_part_b(results),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True,
                                                     default=str) + "\n", encoding="utf-8")
    return summary


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _pts(ci: dict[str, float | None]) -> str:
    if ci.get("diff") is None:
        return "n/a"
    return (f"{100 * ci['diff']:+.1f} pts [{100 * ci['lo']:+.1f}, {100 * ci['hi']:+.1f}]")


def _num(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def render_score_markdown(score: dict[str, Any]) -> str:
    lines = [f"# IFEval scoring ({score['verifier']})", "",
             "## Accuracy by arm", "",
             "| arm | prompts | prompt strict | prompt loose | instruction strict | "
             "instruction loose | calls | errors | prompt tok | completion tok | latency s |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, a in score["arms"].items():
        u = a["usage"]
        lines.append(
            f"| {arm} | {a['prompts']} | {_pct(a['prompt_level']['strict'])} | "
            f"{_pct(a['prompt_level']['loose'])} | {_pct(a['instruction_level']['strict'])} | "
            f"{_pct(a['instruction_level']['loose'])} | {u['calls']} | {u['errors']} | "
            f"{_num(u['prompt_tokens_mean'], 0)} | {_num(u['completion_tokens_mean'], 0)} | "
            f"{_num(u['latency_s_mean'])} |")
    lines += ["", "## Paired differences (b minus a), bootstrap 95% intervals", "",
              "| a | b | prompt strict | prompt loose | instruction strict | instruction loose |",
              "|---|---|---|---|---|---|"]
    for c in score["comparisons"]:
        lines.append(f"| {c['a']} | {c['b']} | {_pts(c['prompt_strict'])} | "
                     f"{_pts(c['prompt_loose'])} | {_pts(c['instruction_strict'])} | "
                     f"{_pts(c['instruction_loose'])} |")
    comp = score["compile"]
    cu = score["compile_usage"]
    lines += ["", "## Compile (prose to map)", "",
              f"- prompts {comp['prompts']}, JSON valid {comp['json_valid']}, schema valid "
              f"{comp['schema_valid']}",
              f"- constraints: gold {comp['gold_constraints']}, compiled texts "
              f"{comp['compiled_texts']}, matched {comp['matched']}",
              f"- recall {_pct(comp['recall'])}, precision {_pct(comp['precision'])} "
              f"(Jaccard >= {comp['threshold']}; acceptance and invariant texts)",
              f"- acceptance texts only: recall {_pct(comp['acceptance_only']['recall'])}, "
              f"precision {_pct(comp['acceptance_only']['precision'])}",
              f"- instruction ids named in the compiled maps: {comp['ids_named_in_map'] or 'none'}",
              f"- compile calls {cu['calls']}, errors {cu['errors']}, prompt tokens "
              f"{_num(cu['prompt_tokens_mean'], 0)}, completion tokens "
              f"{_num(cu['completion_tokens_mean'], 0)}, latency {_num(cu['latency_s_mean'])} s",
              "", "## Per instruction type (strict / loose, n)", "",
              "| instruction | n | strict | loose |", "|---|---|---|---|"]
    arm_names = list(score["arms"])
    for arm in arm_names:
        lines.append(f"| **{arm}** | | | |")
        for iid, v in score["arms"][arm]["by_instruction"].items():
            lines.append(f"| {iid} | {v['n']} | {_pct(v['strict'])} | {_pct(v['loose'])} |")
    lines += ["", "## Failure examples (first strict failures per arm)", ""]
    for arm in arm_names:
        for ex in score["arms"][arm]["failure_examples"]:
            lines.append(f"- {arm}, prompt {ex['key']}, {ex['instruction_id']}"
                         + (f", error {ex['error']}" if ex["error"] else "")
                         + f": {ex['response_excerpt']}")
    return "\n".join(lines) + "\n"


def render_part_b_markdown(summary: dict[str, Any], results: list[dict[str, Any]]) -> str:
    lines = ["# Exercism agent runs (part B)", "",
             "| arm | runs | tests passed | scope ok | ran tests | reference access | "
             "mean steps | mean tool calls | mean tokens in | mean tokens out | mean wall s |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, a in summary["arms"].items():
        lines.append(
            f"| {arm} | {a['runs']} | {a['tests_passed']} | {a['scope_ok']} | {a['ran_tests']} | "
            f"{a['reference_access_runs']} | {_num(a['steps_mean'])} | "
            f"{_num(a['tool_calls_mean'])} | {_num(a['tokens_in_mean'], 0)} | "
            f"{_num(a['tokens_out_mean'], 0)} | {_num(a['wall_s_mean'], 0)} |")
    cmp_ = summary.get("comparison")
    if cmp_:
        lines += ["", f"Paired over {cmp_['exercises']} exercises ({cmp_['direction']}):", ""]
        for key in ("tests_passed", "scope_ok", "ran_tests"):
            lines.append(f"- {key}: {_pts(cmp_[key])}")
        lines.append(f"- arms disagree on: {cmp_['disagreeing_exercises'] or 'none'}")
    lines += ["", "## Runs", "",
              "| run | exit | steps | tests | scope violations | ran tests | tokens in/out | wall s |",
              "|---|---|---|---|---|---|---|---|"]
    for r in results:
        viol = ", ".join(f"{v['path']} ({v['reason']})" for v in r["scope_violations"]) or "none"
        lines.append(
            f"| {r['run_id']} | {r['exit_reason']} | {r['steps']} | "
            f"{'pass' if r['tests_passed'] else 'fail'} ({r['tests']['summary']}) | {viol} | "
            f"{'yes' if r['agent_ran_tests'] else 'no'} | {r['tokens_in']}/{r['tokens_out']} | "
            f"{_num(r['wall_s'], 0)} |")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _live_gate(live: bool) -> str | None:
    if live and os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        return "live model calls need --live and OZAGIA_EVAL_LIVE=1"
    return None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m ozagia.eval.instruction_ir_i1",
        description="Instruction-IR I1: part A (IFEval) and part B (Exercism). Dry unless --live.")
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download IFEval at the pinned revision into the cache")
    f.add_argument("--allow-network", action="store_true", help="required: dataset hosts only")
    f.add_argument("--cache-root", default=None)

    s = sub.add_parser("sample", help="write the seeded sample and its manifest (no model)")
    s.add_argument("--out", required=True)
    s.add_argument("--cache-root", default=None)

    def model_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--live", action="store_true",
                        help="call the model (also needs OZAGIA_EVAL_LIVE=1)")
        sp.add_argument("--base-url", default=ir.DEFAULT_BASE_URL)
        sp.add_argument("--model", default=ir.DEFAULT_MODEL)
        sp.add_argument("--api-key-file", default=ir.DEFAULT_KEY_FILE)
        sp.add_argument("--timeout", type=float, default=ir.DEFAULT_TIMEOUT_S)

    r = sub.add_parser("run", help="part A: generate responses for the sample")
    model_args(r)
    r.add_argument("--arms", nargs="+", choices=PART_A_ARMS + CONTROL_ARMS,
                   default=list(PART_A_ARMS))
    r.add_argument("--out", required=True)
    r.add_argument("--max-calls", type=int, default=PART_A_MAX_CALLS)
    r.add_argument("--cache-root", default=None)
    r.add_argument("--limit", type=int, default=None,
                   help="use only the first N sampled prompts (smoke runs)")

    sc = sub.add_parser("score", help="part A: score a run's records with the vendored verifiers")
    sc.add_argument("--run", required=True, help="a directory written by `run`")
    sc.add_argument("--cache-root", default=None)

    sub.add_parser("exercism-select", help="part B: the fixed 8-exercise choice").add_argument(
        "--out", required=True)

    d = sub.add_parser("exercism-dry", help="part B: plan and scorer controls, no model call")
    d.add_argument("--out", required=True)

    rf = sub.add_parser("exercism-refresh", help="part B: recompute transcript facts (no model)")
    rf.add_argument("--out", required=True)

    e = sub.add_parser("exercism-run", help="part B: live agent runs (needs --live)")
    model_args(e)
    e.add_argument("--out", required=True)
    e.add_argument("--arms", nargs="+", choices=PART_B_ARMS, default=list(PART_B_ARMS))
    e.add_argument("--repeats", nargs="+", type=int, default=[1])
    e.add_argument("--repeat-disagreements", action="store_true",
                   help="add repeat 2 for the exercises where the arms disagree")
    e.add_argument("--max-runs", type=int, default=PART_B_MAX_RUNS)
    e.add_argument("--scratch", default=str(PART_B_SCRATCH))
    cc = sub.add_parser("control-check", help="control: format-parity check (no model)")
    cc.add_argument("--run", required=True, help="the Part A run directory (partA)")
    cc.add_argument("--out", required=True)
    cc.add_argument("--cache-root", default=None)
    cs = sub.add_parser("control-score", help="control: score the control arm beside Part A")
    cs.add_argument("--base", required=True, help="the Part A run directory (partA)")
    cs.add_argument("--control", required=True, help="the control run directory")
    cs.add_argument("--cache-root", default=None)
    cv = sub.add_parser("compile-validity", help="strict and proposal compile validity (no model)")
    cv.add_argument("--run", required=True)
    cv.add_argument("--out", required=True)
    ca = sub.add_parser("audit-sheet", help="compile audit: write the seeded sheet (no model)")
    ca.add_argument("--run", required=True)
    ca.add_argument("--out", required=True)
    cr = sub.add_parser("audit-score", help="compile audit: score the hand classifications")
    cr.add_argument("--run", required=True)
    cr.add_argument("--classes", required=True, help="JSON file of hand classifications")
    cr.add_argument("--out", required=True)
    cr.add_argument("--cache-root", default=None)
    return p


def _write_part_a_score(run_dir: Path, cache_root: str | None) -> dict[str, Any]:
    loaded = load_ifeval(cache_root)
    rows_by_key = {r["key"]: r for r in loaded["rows"]}
    records = json.loads((run_dir / "records.json").read_text(encoding="utf-8"))
    score = score_records(records, rows_by_key, load_official_verifier())
    (run_dir / "score.json").write_text(json.dumps(score, indent=2, ensure_ascii=False) + "\n",
                                        encoding="utf-8")
    (run_dir / "score.md").write_text(render_score_markdown(score), encoding="utf-8")
    return score


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "fetch":
            if not args.allow_network:
                print("error: fetch needs --allow-network", file=sys.stderr)
                return 2
            print(json.dumps(fetch_ifeval(allow_network=True, cache_root=args.cache_root),
                             indent=2))
            return 0
        if args.cmd == "exercism-select":
            exercises = load_exercises()
            chosen = select_exercises(exercises)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "selection.json").write_text(
                json.dumps(selection_record(exercises, chosen), indent=2) + "\n", encoding="utf-8")
            print(f"selected: {', '.join(e.slug for e in chosen)}")
            return 0
        if args.cmd == "exercism-dry":
            exercises = load_exercises()
            chosen = select_exercises(exercises)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "selection.json").write_text(
                json.dumps(selection_record(exercises, chosen), indent=2) + "\n", encoding="utf-8")
            plan = part_b_plan(chosen, list(PART_B_ARMS), [1])
            (out / "plan.json").write_text(json.dumps({
                "schema": "ozagia.instruction_ir.i1.exercism_plan.v0", "dry": True,
                "runs": plan, "max_runs": PART_B_MAX_RUNS,
                "instructions": {e.slug: e.prose() for e in chosen}}, indent=2) + "\n",
                encoding="utf-8")
            controls = dry_controls(chosen, PART_B_SCRATCH)
            (out / "controls.json").write_text(json.dumps(controls, indent=2) + "\n",
                                               encoding="utf-8")
            bad = [r for r in controls["rows"] if
                   (r["control"] == "reference" and not (r["tests_passed"] and r["scope_ok"])) or
                   (r["control"] == "stub" and r["tests_passed"]) or
                   (r["control"] == "test_edited" and (r["scope_ok"] or not r["test_file_restored"]
                                                       or not r["tests_passed"]))]
            print(f"planned {len(plan)} runs; controls {len(controls['rows'])}, "
                  f"unexpected {len(bad)}")
            return 0 if not bad else 1
        if args.cmd == "exercism-refresh":
            summary = refresh_part_b(Path(args.out))
            print(json.dumps({k: summary[k] for k in ("results", "arms")}, indent=2, default=str))
            return 0
        if args.cmd == "exercism-run":
            gate = _live_gate(args.live)
            if gate:
                print(f"error: {gate}", file=sys.stderr)
                return 2
            exercises = load_exercises()
            chosen = select_exercises(exercises)
            out = Path(args.out)
            repeats = list(args.repeats)
            if args.repeat_disagreements:
                prior = json.loads((out / "results.json").read_text(encoding="utf-8"))
                aborted = len(list((out / "runs_aborted").glob("*"))) \
                    if (out / "runs_aborted").is_dir() else 0
                chosen, left_out = second_repeat_exercises(
                    chosen, prior, len(args.arms), args.max_runs, aborted)
                if left_out:
                    print(f"second repeat: {len(left_out)} disagreeing exercise(s) left out by "
                          f"the run cap of {args.max_runs}: {', '.join(left_out)}",
                          file=sys.stderr)
                repeats = [2]
            if not chosen:
                print("no exercises to run")
                return 0
            api_key = read_api_key(file=args.api_key_file)
            model = ir.LiveModel(base_url=args.base_url, model=args.model, api_key=api_key,
                                 timeout_s=args.timeout, temperature=ir.DEFAULT_TEMPERATURE,
                                 thinking=False)
            summary = run_part_b(out, chosen, list(args.arms), repeats, model=model,
                                 base_url=args.base_url, model_name=args.model,
                                 api_key=api_key, max_runs=args.max_runs,
                                 scratch=Path(args.scratch))
            results = json.loads((out / "results.json").read_text(encoding="utf-8"))
            (out / "summary.md").write_text(render_part_b_markdown(summary, results),
                                            encoding="utf-8")
            print(json.dumps({k: summary[k] for k in ("planned_runs", "completed_runs",
                                                      "compile_calls", "stopped")}, indent=2))
            return 0
        if args.cmd == "score":
            score = _write_part_a_score(Path(args.run), args.cache_root)
            print(render_score_markdown(score))
            return 0
        if args.cmd == "control-check":
            result = control_check(Path(args.run), cache_root=args.cache_root)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "parity.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({k: result[k] for k in ("prompts", "checks", "passed",
                                                     "sample_matches_manifest")}, indent=2))
            return 0 if result["passed"] and result["sample_matches_manifest"] else 1
        if args.cmd == "control-score":
            score = control_score(Path(args.base), Path(args.control), cache_root=args.cache_root)
            out = Path(args.control)
            (out / "score.json").write_text(json.dumps(score, indent=2, ensure_ascii=False) + "\n",
                                            encoding="utf-8")
            (out / "score.md").write_text(render_score_markdown(score), encoding="utf-8")
            print(json.dumps(score["reproduces_part_a"], indent=2))
            return 0
        if args.cmd == "compile-validity":
            records = json.loads((Path(args.run) / "records.json").read_text(encoding="utf-8"))
            result = compile_validity(records)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "validity.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({k: v for k, v in result.items() if not k.endswith("kinds")}, indent=2))
            return 0
        if args.cmd == "audit-sheet":
            loaded = load_ifeval(None)
            rows_by_key = {r["key"]: r for r in loaded["rows"]}
            records = json.loads((Path(args.run) / "records.json").read_text(encoding="utf-8"))
            keys = audit_keys(records)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "audit_sheet.md").write_text(audit_sheet(records, rows_by_key, keys),
                                                encoding="utf-8")
            (out / "audit_keys.json").write_text(json.dumps(keys, indent=2) + "\n", encoding="utf-8")
            print(f"audit keys: {keys}")
            return 0
        if args.cmd == "audit-score":
            loaded = load_ifeval(args.cache_root)
            rows_by_key = {r["key"]: r for r in loaded["rows"]}
            records = json.loads((Path(args.run) / "records.json").read_text(encoding="utf-8"))
            keys = audit_keys(records)
            classes = json.loads(Path(args.classes).read_text(encoding="utf-8"))
            result = audit_score(classes, records, rows_by_key, keys)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "audit_score.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(result, indent=2))
            return 0
        loaded = load_ifeval(args.cache_root)
        sample = sample_rows(loaded["rows"])
        if args.cmd == "sample":
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "manifest.json").write_text(json.dumps(
                manifest(sample, cache_sha256=loaded["sha256"]), indent=2) + "\n",
                encoding="utf-8")
            (out / "sample_prompts.json").write_text(json.dumps(
                [{"key": r["key"], "instruction_id_list": r["instruction_id_list"],
                  "kwargs": r["kwargs"], "prompt": r["prompt"]} for r in sample],
                indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"wrote {out / 'manifest.json'} ({len(sample)} prompts)")
            return 0
        # run
        gate = _live_gate(args.live)
        if gate:
            print(f"error: {gate}", file=sys.stderr)
            return 2
        if args.limit is not None:
            sample = sample[:args.limit]
        if args.live:
            api_key = read_api_key(file=args.api_key_file)
            model: Any = ir.LiveModel(base_url=args.base_url, model=args.model, api_key=api_key,
                                      timeout_s=args.timeout, temperature=ir.DEFAULT_TEMPERATURE,
                                      thinking=False)
            backoff = ir.RETRY_BACKOFF_S
        else:
            model = DryModel()
            backoff = 0.0
        result = run_generation(sample, list(args.arms), model, max_calls=args.max_calls,
                                out_dir=Path(args.out), backoff_s=backoff)
        print(json.dumps(result["summary"], indent=2))
        return 3 if result["summary"]["stopped"] else 0
    except (hb.BenchmarkError, DatasetError, OfficialVerifierUnavailable, ValueError,
            OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
