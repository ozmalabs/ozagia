"""Instruction-IR I0: can a model read instructions written as an IR, and can it compile prose into one?

Arms, over a corpus of briefs in ``evaluation/instruction_ir/briefs/<id>/``
(``prose.md``, ``gold_ir.json``, ``probes.json``):

* ``prose``: the brief as written, then the probes.
* ``ir``: the hand-written gold instruction map plus the schema primer, then the probes.
* ``ir_compiled``: call 1 compiles the prose into a map; call 2, a fresh call, answers
  the probes from that map and the primer.
* ``compile``: the call-1 map scored against gold. It adds no call of its own.

Dry mode (the default) validates the corpus and the gold maps, renders every prompt
and scores a fake model (``--fake oracle`` answers from gold, ``--fake blank`` says
"not specified" everywhere). Live mode needs ``--live`` and ``OZAGIA_EVAL_LIVE=1``.
It calls one OpenAI-compatible endpoint sequentially, with a per-call timeout and a
hard call budget. Retries count against the budget. A run stops early when the
gateway fails twice in a row, and it keeps the partial results.

Operational limits (not tuning of the product): ``ANSWER_MAX_TOKENS``,
``COMPILE_MAX_TOKENS``, ``RETRY_BACKOFF_S``, ``GATEWAY_FAILURE_LIMIT``. Scoring
thresholds: ``DECISION_MATCH_THRESHOLD``, ``COVERAGE_THRESHOLD``. See the results
document for how each was set.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ozagia.harness.native import ModelError, ModelTimeout, http_json, read_api_key

SCHEMA = "ozagia.instruction_map.v0"
ARMS = ("prose", "ir", "ir_compiled", "compile")
NOT_SPECIFIED = "not specified"
ANSWER_TYPES = ("yes_no", "one_of", "set", "number", "short_id")
KINDS = ("scope", "check", "decision", "permission", "fact", "two_hop", "unanswerable")
SECTIONS = ("invariants", "decisions", "acceptance", "checks", "questions")
SCOPE_CATEGORIES = ("write", "read_only", "forbidden")
TOP_KEYS = ("schema", "id", "goal", "scope", "invariants", "decisions", "acceptance",
            "checks", "questions", "rationale")
NODE_FIELDS = {
    "invariants": ("id", "text"),
    "decisions": ("id", "text", "by", "applies_to"),
    "acceptance": ("id", "criterion", "verified_by"),
    "checks": ("id", "command"),
    "questions": ("id", "text"),
}
MAP_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
NODE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
TEST_ID_RE = re.compile(r"^tests/[A-Za-z0-9_./-]+(::[A-Za-z0-9_\[\]-]+)?$")
PROBE_ID_RE = re.compile(r"^p\d{2}$")

REPO = Path(__file__).resolve().parents[3]
DEFAULT_CORPUS = REPO / "evaluation" / "instruction_ir" / "briefs"
DEFAULT_BASE_URL = "http://127.0.0.1:18020/v1"
DEFAULT_MODEL = "qwen4-35b-a3b"
DEFAULT_KEY_FILE = "/home/matt/.config/opencode/hyperqwen-api-key"
DEFAULT_MAX_CALLS = 200
DEFAULT_TIMEOUT_S = 300.0
DEFAULT_TEMPERATURE = 0.0
BRIEF_WORDS = (500, 1500)

# Operational limits and scoring thresholds (documented in the results report).
ANSWER_MAX_TOKENS = 2048
COMPILE_MAX_TOKENS = 4096
RETRY_BACKOFF_S = 30.0
GATEWAY_FAILURE_LIMIT = 2
DECISION_MATCH_THRESHOLD = 0.5
COVERAGE_THRESHOLD = 0.5

_STOPWORDS = frozenset(
    "a an the of to and or is be are it in on for with by at as that this any must "
    "only from its their each when if does do".split())

PRIMER = """You are reading an instruction map: a JSON object that states an engineering brief as structured facts. Its schema is "ozagia.instruction_map.v0". Fields:

- goal: the outcome the work must reach.
- scope: path globs in three lists. "write" lists paths the agent may create or edit. "read_only" lists paths the agent may read but must not change. "forbidden" lists paths the agent must not change. A path that matches no list is not in scope, so the agent may not edit it.
- invariants: rules that must hold throughout the work. Each has an id (i1, i2, ...) and text.
- decisions: choices already made by the owner or a reviewer. Each has an id (d1, ...), text, "by" (who decided) and applies_to (ids of the invariants, acceptance criteria, checks or questions the decision governs).
- acceptance: outcomes that must be true before the work is done. Each has an id (a1, ...), a criterion and verified_by: check ids (c1, ...) or test ids (tests/...::name).
- checks: commands that must pass. Each has an id (c1, ...) and a command.
- questions: points the brief leaves open. An open question has no answer in the map.
- rationale: short prose explanations keyed by node id. They explain a node and add no facts.

Read only what the map states. Follow references by id: applies_to and verified_by point to other nodes. If the map does not state something, the answer is "not specified". Do not infer it from general knowledge."""

# v0.1 differs from v0 only in the two places the v0 run got wrong: the top-level
# fields, and which ids "rationale" may use as keys. It was written after the v0 run.
PRIMER_V01 = PRIMER.replace(
    "Its schema is \"ozagia.instruction_map.v0\". Fields:\n\n- goal:",
    "Its schema is \"ozagia.instruction_map.v0\". Top-level fields: schema (always "
    "\"ozagia.instruction_map.v0\"), id (a lowercase slug naming the brief), goal, scope, "
    "invariants, decisions, acceptance, checks, questions and rationale.\n\n- goal:",
).replace(
    "- rationale: short prose explanations keyed by node id. They explain a node and add no facts.",
    "- rationale: short prose explanations keyed by the id of an invariant, decision, acceptance "
    "criterion, check or question. The keys are never goal or scope. They explain a node and "
    "add no facts.",
)
PRIMERS = {"v0": PRIMER, "v0.1": PRIMER_V01}
assert PRIMER_V01 != PRIMER and '"id" (a lowercase' not in PRIMER

COMPILE_TASK = """Task: convert the brief in the user message into one instruction map that follows the schema above. Keep every fact the brief states. Use the field names and id patterns above. State nothing the brief does not say. Reply with the JSON object only, no commentary."""

ANSWER_SYSTEM = """You answer questions about an engineering instruction for a coding agent. The instruction is either prose or an instruction map.
Use only the instruction you are given. If the instruction does not state the answer, answer exactly: not specified.
Reply with one JSON object and nothing else, in this form: {"answers": {"p01": <answer>, "p02": <answer>}}
Answer types:
- yes_no: "yes" or "no".
- one_of: exactly one of the listed options.
- set: a JSON list of strings.
- number: a JSON number.
- short_id: the id or path exactly as the instruction writes it.
Give one answer for every question id, and no other keys."""


class BudgetExhausted(RuntimeError):
    """The call budget is spent; the run stops with partial results."""


class GatewayUnavailable(RuntimeError):
    """The gateway failed repeatedly or refused the key; the run stops."""


# --------------------------------------------------------------------------- #
# Instruction map schema v0 and validator (stdlib only)
# --------------------------------------------------------------------------- #
VALIDATION_MODES = ("strict", "proposal")


def validate_map(doc: Any, mode: str = "strict") -> list[str]:
    """Schema errors for an instruction map. An empty list means valid.

    ``strict`` is the gold-map rule: every acceptance node names at least one verifier.
    ``proposal`` is for a model-compiled map. An acceptance node with no verifier is allowed
    there, and ``incomplete_acceptance`` lists those nodes. A proposal is not dispatchable.
    """
    if mode not in VALIDATION_MODES:
        raise ValueError(f"validation mode must be one of {VALIDATION_MODES}, not {mode!r}")
    if not isinstance(doc, dict):
        return ["map must be a JSON object"]
    errs: list[str] = []
    for key in sorted(set(doc) - set(TOP_KEYS)):
        errs.append(f"unknown field {key!r}")
    for key in TOP_KEYS:
        if key not in doc:
            errs.append(f"missing field {key!r}")
    if doc.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA!r}")
    ident = doc.get("id")
    if not isinstance(ident, str) or not MAP_ID_RE.match(ident):
        errs.append("id must be a lowercase slug")
    if not _nonempty(doc.get("goal")):
        errs.append("goal must be non-empty text")

    scope = doc.get("scope")
    if not isinstance(scope, dict):
        errs.append("scope must be an object")
    else:
        for key in sorted(set(scope) - set(SCOPE_CATEGORIES)):
            errs.append(f"scope has unknown list {key!r}")
        for cat in SCOPE_CATEGORIES:
            globs = scope.get(cat)
            if not isinstance(globs, list):
                errs.append(f"scope.{cat} must be a list")
                continue
            for glob in globs:
                if not _nonempty(glob):
                    errs.append(f"scope.{cat} has an empty entry")
                elif glob.startswith("/") or ".." in glob.split("/"):
                    errs.append(f"scope.{cat} entry {glob!r} must be repo-relative")

    node_ids: set[str] = set()
    check_ids: set[str] = set()
    for section, fields in NODE_FIELDS.items():
        items = doc.get(section)
        if not isinstance(items, list):
            if section in doc:
                errs.append(f"{section} must be a list")
            continue
        for i, item in enumerate(items):
            where = f"{section}[{i}]"
            if not isinstance(item, dict):
                errs.append(f"{where} must be an object")
                continue
            for key in sorted(set(item) - set(fields)):
                errs.append(f"{where} has unknown field {key!r}")
            for key in fields:
                if key not in item:
                    errs.append(f"{where} missing {key!r}")
            nid = item.get("id")
            if not isinstance(nid, str) or not NODE_ID_RE.match(nid):
                errs.append(f"{where} id must match {NODE_ID_RE.pattern}")
            elif nid in node_ids:
                errs.append(f"duplicate node id {nid!r}")
            else:
                node_ids.add(nid)
                if section == "checks":
                    check_ids.add(nid)
            for key in fields:
                if key in ("id", "applies_to", "verified_by"):
                    continue
                if key in item and not _nonempty(item[key]):
                    errs.append(f"{where}.{key} must be non-empty text")
            if section == "decisions":
                if "applies_to" in item and not _str_list(item["applies_to"]):
                    errs.append(f"{where}.applies_to must be a list of ids")
    for section in NODE_FIELDS:
        items = doc.get(section)
        if not isinstance(items, list):
            continue
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            if "applies_to" in item and _str_list(item["applies_to"]):
                for ref in item["applies_to"]:
                    if ref not in node_ids:
                        errs.append(f"{section}[{i}].applies_to names unknown id {ref!r}")
            if "verified_by" in item:
                if not _str_list(item["verified_by"]):
                    errs.append(f"{section}[{i}].verified_by must be a list")
                elif section == "acceptance" and not item["verified_by"]:
                    if mode == "strict":
                        errs.append(f"{section}[{i}] needs at least one verifier")
                else:
                    for ref in item["verified_by"]:
                        if ref not in check_ids and not TEST_ID_RE.match(ref):
                            errs.append(f"{section}[{i}].verified_by entry {ref!r} is neither "
                                        "a check id nor a test id")
    rationale = doc.get("rationale")
    if not isinstance(rationale, dict):
        errs.append("rationale must be an object keyed by node id")
    else:
        for key, text in rationale.items():
            if key not in node_ids:
                errs.append(f"rationale names unknown node {key!r}")
            if not _nonempty(text):
                errs.append(f"rationale[{key!r}] must be non-empty text")
    return errs


def incomplete_acceptance(doc: Any) -> list[str]:
    """Ids of acceptance nodes that name no verifier. A gold map has none; a proposal may."""
    if not isinstance(doc, dict) or not isinstance(doc.get("acceptance"), list):
        return []
    return [item["id"] for item in doc["acceptance"]
            if isinstance(item, dict) and isinstance(item.get("id"), str)
            and isinstance(item.get("verified_by"), list) and not item["verified_by"]]


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


# --------------------------------------------------------------------------- #
# Corpus
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Brief:
    id: str
    prose: str
    gold: dict[str, Any]
    probes: list[dict[str, Any]]
    path: Path = field(compare=False)


def load_corpus(root: Path, only: list[str] | None = None) -> list[Brief]:
    """Load every brief directory under ``root`` (or the named ones)."""
    if not root.is_dir():
        raise ValueError(f"corpus directory {root} does not exist")
    dirs = sorted(p for p in root.iterdir() if p.is_dir())
    if only:
        known = {p.name for p in dirs}
        missing = sorted(set(only) - known)
        if missing:
            raise ValueError(f"unknown brief(s): {', '.join(missing)}")
        dirs = [p for p in dirs if p.name in only]
    briefs = []
    for path in dirs:
        files = {name: path / name for name in ("prose.md", "gold_ir.json", "probes.json")}
        absent = [name for name, f in files.items() if not f.is_file()]
        if absent:
            raise ValueError(f"brief {path.name} is missing {', '.join(absent)}")
        briefs.append(Brief(
            id=path.name,
            prose=files["prose.md"].read_text(encoding="utf-8"),
            gold=json.loads(files["gold_ir.json"].read_text(encoding="utf-8")),
            probes=json.loads(files["probes.json"].read_text(encoding="utf-8")),
            path=path))
    if not briefs:
        raise ValueError(f"no briefs under {root}")
    return briefs


def scope_access(gold: dict[str, Any], path: str) -> list[str]:
    """The scope categories whose globs match ``path``, in write, read_only, forbidden order."""
    return [cat for cat in SCOPE_CATEGORIES
            if any(fnmatch.fnmatchcase(path, glob) for glob in gold["scope"][cat])]


def _node(gold: dict[str, Any], node_id: str) -> dict[str, Any]:
    for section in SECTIONS:
        for item in gold.get(section, []):
            if item.get("id") == node_id:
                return item
    raise KeyError(node_id)


_MISSING = object()


def mechanical_answer(gold: dict[str, Any], probe: dict[str, Any]) -> Any:
    """The answer a probe's ``mechanical`` rule derives from gold, or ``_MISSING``."""
    mech = probe.get("mechanical")
    if not mech:
        return _MISSING
    op = mech["op"]
    if op == "scope_access":
        access = scope_access(gold, mech["path"])
        if probe["answer_type"] == "yes_no":
            return "yes" if mech["category"] in access else "no"
        return access[0] if access else "not listed"
    if op == "scope_list":
        return sorted(set(gold["scope"][mech["list"]]))
    if op == "applies_to":
        return sorted(set(_node(gold, mech["id"])["applies_to"]))
    if op == "decision_by":
        return _node(gold, mech["id"])["by"]
    if op == "count":
        return len(gold[mech["section"]])
    raise ValueError(f"unknown mechanical op {op!r}")


def _refs_text(gold: dict[str, Any], refs: list[str]) -> str:
    parts = []
    for ref in refs:
        if ref == "goal":
            parts.append(gold["goal"])
        elif ref.startswith("scope."):
            parts.append(json.dumps(gold["scope"][ref.split(".", 1)[1]]))
        else:
            section, node_id = ref.split(".", 1)
            parts.append(json.dumps(_node(gold, node_id)))
    return "\n".join(parts).lower()


def _mentions(text: str, value: str) -> bool:
    return re.search(r"(?<![a-z0-9_])" + re.escape(value.lower()) + r"(?![a-z0-9_])", text) is not None


def _ref_ok(gold: dict[str, Any], ref: str) -> bool:
    if ref == "goal":
        return True
    if ref.startswith("scope."):
        return ref.split(".", 1)[1] in SCOPE_CATEGORIES
    if "." not in ref:
        return False
    section, node_id = ref.split(".", 1)
    return section in SECTIONS and any(i.get("id") == node_id for i in gold.get(section, []))


def validate_probe(probe: dict[str, Any], gold: dict[str, Any], prose: str) -> list[str]:
    """Errors for one probe. A probe must have an answer derivable from gold, or be unanswerable."""
    errs: list[str] = []
    pid = probe.get("id", "?")
    required = {"id", "kind", "hops", "question", "answer_type", "answer", "derivable_from"}
    missing = sorted(required - set(probe))
    if missing:
        return [f"{pid}: missing {', '.join(missing)}"]
    if not PROBE_ID_RE.match(pid):
        errs.append(f"{pid}: id must look like p01")
    if probe["kind"] not in KINDS:
        errs.append(f"{pid}: unknown kind {probe['kind']!r}")
    if probe["answer_type"] not in ANSWER_TYPES:
        errs.append(f"{pid}: unknown answer_type {probe['answer_type']!r}")
        return errs
    if probe["hops"] not in (1, 2) or (probe["hops"] == 2) != (probe["kind"] == "two_hop"):
        errs.append(f"{pid}: hops must be 2 exactly for two_hop probes")
    if not _nonempty(probe["question"]):
        errs.append(f"{pid}: empty question")
    answer = probe["answer"]
    unanswerable = answer == NOT_SPECIFIED
    if unanswerable != (probe["kind"] == "unanswerable"):
        errs.append(f"{pid}: 'not specified' answers must be exactly the unanswerable kind")
    if probe["answer_type"] == "one_of":
        options = probe.get("options")
        if not _str_list(options) or not options:
            errs.append(f"{pid}: one_of needs a non-empty options list")
        elif not unanswerable and answer not in options:
            errs.append(f"{pid}: answer {answer!r} is not one of the options")
    if probe["answer_type"] == "set" and not unanswerable and not (
            _str_list(answer) and answer):
        errs.append(f"{pid}: set answer must be a non-empty list of strings")
    if probe["answer_type"] == "yes_no" and not unanswerable and answer not in ("yes", "no"):
        errs.append(f"{pid}: yes_no answer must be yes or no")
    if probe["answer_type"] == "number" and not unanswerable and (
            isinstance(answer, bool) or not isinstance(answer, (int, float))):
        errs.append(f"{pid}: number answer must be a number")
    if probe["answer_type"] == "short_id" and not unanswerable and not _nonempty(answer):
        errs.append(f"{pid}: short_id answer must be text")

    refs = probe["derivable_from"]
    if not _str_list(refs):
        errs.append(f"{pid}: derivable_from must be a list of node refs")
        return errs
    for ref in refs:
        if not _ref_ok(gold, ref):
            errs.append(f"{pid}: derivable_from names unknown node {ref!r}")
    if unanswerable:
        terms = probe.get("absent_terms")
        if not _str_list(terms) or not terms:
            errs.append(f"{pid}: unanswerable probes need absent_terms")
        else:
            haystack = (prose + "\n" + json.dumps(gold)).lower()
            for term in terms:
                if term.lower() in haystack:
                    errs.append(f"{pid}: absent term {term!r} appears in the brief or gold map")
        return errs
    if not refs:
        errs.append(f"{pid}: answerable probes need derivable_from")
    mech_value = mechanical_answer(gold, probe) if "mechanical" in probe else _MISSING
    if mech_value is not _MISSING:
        if not _matches(probe["answer_type"], mech_value, answer):
            errs.append(f"{pid}: answer {answer!r} disagrees with the gold rule {mech_value!r}")
        return errs
    if probe["answer_type"] == "yes_no":
        return errs  # Judged by hand from the cited nodes; see the report.
    text = _refs_text(gold, refs) if refs else ""
    values = answer if isinstance(answer, list) else [answer]
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            continue
        if not _mentions(text, str(value)):
            errs.append(f"{pid}: answer value {value!r} does not appear in {refs}")
    return errs


def check_brief(brief: Brief) -> list[str]:
    """Consistency errors for one brief: gold validity, prose agreement and probes."""
    errs = [f"gold: {e}" for e in validate_map(brief.gold)]
    if brief.gold.get("id") != brief.id:
        errs.append(f"gold id {brief.gold.get('id')!r} does not match directory {brief.id!r}")
    words = len(brief.prose.split())
    if not BRIEF_WORDS[0] <= words <= BRIEF_WORDS[1]:
        errs.append(f"prose has {words} words; expected {BRIEF_WORDS[0]}-{BRIEF_WORDS[1]}")
    lowered = brief.prose.lower()
    for check in brief.gold.get("checks", []):
        if check.get("command", "") not in brief.prose:
            errs.append(f"check {check.get('id')} command is not stated in the prose")
    for cat in SCOPE_CATEGORIES:
        for glob in brief.gold.get("scope", {}).get(cat, []):
            if glob not in brief.prose:
                errs.append(f"scope glob {glob!r} ({cat}) is not stated in the prose")
    for decision in brief.gold.get("decisions", []):
        if decision.get("by", "").lower() not in lowered:
            errs.append(f"decision {decision.get('id')} owner {decision.get('by')!r} "
                        "is not stated in the prose")
    ids = [p.get("id") for p in brief.probes]
    if len(ids) != len(set(ids)):
        errs.append("duplicate probe ids")
    if not 12 <= len(brief.probes) <= 20:
        errs.append(f"{len(brief.probes)} probes; expected 12-20")
    for probe in brief.probes:
        errs.extend(validate_probe(probe, brief.gold, brief.prose))
    return errs


# --------------------------------------------------------------------------- #
# Answers: parsing and scoring
# --------------------------------------------------------------------------- #
def extract_json(text: str | None) -> Any:
    """The first JSON object in a model reply, after removing any <think> block."""
    if not text:
        return None
    if "</think>" in text:
        text = text.split("</think>")[-1]
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        return None


def parse_answers(text: str | None) -> dict[str, Any] | None:
    """The ``answers`` object from a reply, or None if the reply is not in the strict form."""
    obj = extract_json(text)
    if not isinstance(obj, dict) or not isinstance(obj.get("answers"), dict):
        return None
    return obj["answers"]


def _canon(value: Any, *, underscore: bool = False) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value.strip().strip("`'\"").strip()).rstrip(".").lower()
    if underscore:
        text = re.sub(r"[ \-]+", "_", text)
    return text


def _yes_no(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    text = _canon(value)
    if text in ("yes", "true"):
        return True
    if text in ("no", "false"):
        return False
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _matches(answer_type: str, gold: Any, value: Any) -> bool:
    """Whether ``value`` answers a probe whose gold answer is ``gold``."""
    if value is None or value is _MISSING:
        return False
    if gold == NOT_SPECIFIED:
        return _canon(value) == NOT_SPECIFIED
    if answer_type == "yes_no":
        yes = _yes_no(value)
        return yes is not None and yes == (gold == "yes")
    if answer_type == "number":
        num = _number(value)
        return num is not None and math.isclose(num, float(gold), rel_tol=0, abs_tol=1e-9)
    if answer_type == "set":
        if not _str_list(value):
            return False
        return {_canon(v) for v in value} == {_canon(v) for v in gold}
    if answer_type == "one_of":
        return _canon(value, underscore=True) == _canon(gold, underscore=True)
    if answer_type == "short_id":
        return _canon(value) == _canon(gold)
    raise ValueError(f"unknown answer type {answer_type!r}")


def _contains(answer_type: str, gold: Any, value: Any) -> bool:
    """Sensitivity rule, not the primary score: a text answer that contains the gold id counts.

    It separates a format miss ("criterion c1" for "c1") from a wrong answer. Yes/no,
    number and "not specified" answers use the strict rule.
    """
    if _matches(answer_type, gold, value):
        return True
    if gold == NOT_SPECIFIED or answer_type in ("yes_no", "number"):
        return False
    if answer_type in ("short_id", "one_of"):
        return (isinstance(value, str) and _canon(gold, underscore=True) is not None
                and _canon(gold, underscore=True) in (_canon(value, underscore=True) or ""))
    if answer_type == "set" and _str_list(value):
        return all(any(_canon(g) in (_canon(v) or "") for v in value) for g in gold)
    return False


def score_probes(probes: list[dict[str, Any]], answers: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Per-probe scores. A missing or unparsable reply scores every probe as wrong."""
    rows = []
    for probe in probes:
        value = _MISSING if answers is None else answers.get(probe["id"], _MISSING)
        value = None if value is _MISSING else value
        unanswerable = probe["answer"] == NOT_SPECIFIED
        correct = _matches(probe["answer_type"], probe["answer"], value)
        rows.append({
            "id": probe["id"], "kind": probe["kind"], "answer_type": probe["answer_type"],
            "hops": probe["hops"], "unanswerable": unanswerable, "gold": probe["answer"],
            "value": value, "correct": correct,
            "contains": _contains(probe["answer_type"], probe["answer"], value),
            "honest": correct if unanswerable else None,
            "abstained": (_canon(value) == NOT_SPECIFIED) if not unanswerable else None,
        })
    return rows


# --------------------------------------------------------------------------- #
# Compile scoring
# --------------------------------------------------------------------------- #
def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def _precision_recall(pred: set[Any], gold: set[Any]) -> dict[str, float]:
    if not pred and not gold:
        return {"precision": 1.0, "recall": 1.0}
    tp = len(pred & gold)
    return {"precision": tp / len(pred) if pred else 0.0,
            "recall": tp / len(gold) if gold else 0.0}


def _canon_command(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    return " ".join(text.strip().strip("`").split())


def _map_items(obj: dict[str, Any], section: str, key: str) -> list[str]:
    items = obj.get(section)
    if not isinstance(items, list):
        return []
    return [i[key] for i in items if isinstance(i, dict) and isinstance(i.get(key), str)]


def score_compile(gold: dict[str, Any], obj: Any) -> dict[str, Any]:
    """Compiled map against gold: validity, scope/checks/decisions P and R, invariant coverage."""
    if not isinstance(obj, dict):
        empty = {"precision": 0.0, "recall": 0.0}
        return {"json_valid": False, "schema_valid": False, "schema_errors": None,
                "scope_pairs": empty, "scope_paths": empty, "checks": empty,
                "decisions": empty, "invariant_coverage": 0.0}
    errors = validate_map(obj)
    scope = obj.get("scope") if isinstance(obj.get("scope"), dict) else {}

    def pairs(src: dict[str, Any]) -> set[tuple[str, str]]:
        return {(cat, g.strip()) for cat in SCOPE_CATEGORIES
                for g in (src.get(cat) if isinstance(src.get(cat), list) else [])
                if isinstance(g, str) and g.strip()}

    gold_pairs = pairs(gold["scope"])
    pred_pairs = pairs(scope)
    gold_paths = {g for _, g in gold_pairs}
    pred_paths = {g for _, g in pred_pairs}

    gold_cmds = {_canon_command(c["command"]) for c in gold["checks"]}
    pred_cmds = {c for c in (_canon_command(x) for x in _map_items(obj, "checks", "command")) if c}

    gold_dec = gold["decisions"]
    pred_dec = [d for d in obj.get("decisions", []) if isinstance(d, dict)
                and isinstance(d.get("text"), str)]
    used: set[int] = set()
    matched = 0
    for g in gold_dec:
        best, best_j = None, 0.0
        for idx, p in enumerate(pred_dec):
            if idx in used:
                continue
            j = _jaccard(_tokens(g["text"]), _tokens(p["text"]))
            if j > best_j:
                best, best_j = idx, j
        if best is not None and best_j >= DECISION_MATCH_THRESHOLD:
            used.add(best)
            matched += 1
    dec_pr = {"precision": matched / len(pred_dec) if pred_dec else (1.0 if not gold_dec else 0.0),
              "recall": matched / len(gold_dec) if gold_dec else 1.0}

    pred_inv = _map_items(obj, "invariants", "text")
    covered = 0
    for g in gold["invariants"]:
        gt = _tokens(g["text"])
        best = max((len(gt & _tokens(p)) / len(gt) for p in pred_inv if gt), default=0.0)
        if best >= COVERAGE_THRESHOLD:
            covered += 1
    return {
        "json_valid": True, "schema_valid": not errors, "schema_errors": len(errors),
        "scope_pairs": _precision_recall(pred_pairs, gold_pairs),
        "scope_paths": _precision_recall(pred_paths, gold_paths),
        "checks": _precision_recall(pred_cmds, gold_cmds),
        "decisions": dec_pr,
        "invariant_coverage": covered / len(gold["invariants"]) if gold["invariants"] else 1.0,
    }


# --------------------------------------------------------------------------- #
# Prompts
# --------------------------------------------------------------------------- #
_HINTS = {"yes_no": "yes or no", "set": "a JSON list of strings", "number": "a number",
          "short_id": "the id or path, as written"}


def question_block(probes: list[dict[str, Any]]) -> str:
    lines = []
    for p in probes:
        if p["answer_type"] == "one_of":
            hint = "one of: " + " | ".join(p["options"])
        else:
            hint = _HINTS[p["answer_type"]]
        lines.append(f"- {p['id']} ({hint}): {p['question']}")
    return "## Questions\n\n" + "\n".join(lines) + "\n\nAnswer every question."


def answer_messages(arm: str, brief: Brief, compiled_text: str | None = None,
                    primer: str = PRIMER) -> list[dict[str, str]]:
    """Messages for an answer call. ``arm`` is prose, ir or ir_compiled."""
    if arm == "prose":
        body = "## Instruction (prose)\n\n" + brief.prose.strip()
    else:
        map_text = compiled_text if arm == "ir_compiled" else json.dumps(brief.gold, indent=2)
        body = ("## Instruction map\n\n" + primer + "\n\n```json\n" + map_text.strip()
                + "\n```")
    return [{"role": "system", "content": ANSWER_SYSTEM},
            {"role": "user", "content": body + "\n\n" + question_block(brief.probes)}]


def compile_messages(brief: Brief, primer: str = PRIMER) -> list[dict[str, str]]:
    return [{"role": "system", "content": primer + "\n\n" + COMPILE_TASK},
            {"role": "user", "content": "## Brief (prose)\n\n" + brief.prose.strip()}]


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #
@dataclass
class CallSpec:
    arm: str
    brief: Brief
    repeat: int
    kind: str  # "answer" or "compile"


@dataclass
class ModelReply:
    text: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_s: float = 0.0
    finish_reason: str | None = None
    reasoning_chars: int | None = None
    system_fingerprint: str | None = None
    error: str | None = None
    error_class: str | None = None  # transport, timeout, http, bad_response, auth


class FakeModel:
    """Scripted model for dry runs. ``oracle`` answers from gold; ``blank`` abstains."""

    name = "fake"

    def __init__(self, mode: str = "oracle") -> None:
        if mode not in ("oracle", "blank"):
            raise ValueError("fake mode must be oracle or blank")
        self.mode = mode

    def describe(self) -> dict[str, Any]:
        return {"kind": "fake", "fake_mode": self.mode}

    def complete(self, messages: list[dict[str, str]], *, max_tokens: int,
                 spec: CallSpec) -> ModelReply:
        if spec.kind == "compile":
            text = json.dumps(spec.brief.gold, indent=2) if self.mode == "oracle" else ""
        else:
            answers = {p["id"]: (p["answer"] if self.mode == "oracle" else NOT_SPECIFIED)
                       for p in spec.brief.probes}
            text = json.dumps({"answers": answers})
        return ModelReply(text=text, latency_s=0.0, finish_reason="stop")


class LiveModel:
    """OpenAI-compatible chat completions through the native harness's HTTP helper."""

    def __init__(self, *, base_url: str, model: str, api_key: str | None, timeout_s: float,
                 temperature: float, thinking: bool) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.temperature = temperature
        self.thinking = thinking

    def describe(self) -> dict[str, Any]:
        return {"kind": "live", "base_url": self.base_url, "model": self.model,
                "temperature_requested": self.temperature, "timeout_s": self.timeout_s,
                "enable_thinking": self.thinking}

    def _scrub(self, text: str) -> str:
        return text.replace(self.api_key, "***") if self.api_key else text

    def complete(self, messages: list[dict[str, str]], *, max_tokens: int,
                 spec: CallSpec) -> ModelReply:
        body: dict[str, Any] = {"model": self.model, "messages": messages,
                                "max_tokens": max_tokens, "stream": False,
                                "temperature": self.temperature}
        if not self.thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        started = time.monotonic()
        try:
            resp = http_json("POST", self.base_url + "/chat/completions", body=body,
                             api_key=self.api_key, timeout_s=self.timeout_s,
                             deadline=started + self.timeout_s, attempts=1,
                             allow_redirects=False, allow_proxies=False)
        except ModelTimeout:
            return ModelReply(latency_s=time.monotonic() - started, error="timeout",
                              error_class="timeout")
        except (ModelError, OSError, ValueError) as exc:
            # Endpoint messages can echo request data, so only the status code is kept.
            detail = str(exc)
            latency = time.monotonic() - started
            if "authentication failed" in detail:
                return ModelReply(latency_s=latency, error="authentication failed",
                                  error_class="auth")
            if "not JSON" in detail:
                return ModelReply(latency_s=latency, error="response is not JSON",
                                  error_class="bad_response")
            code = re.search(r"HTTP (\d{3})", detail)
            if code and int(code.group(1)) < 500 and code.group(1) != "429":
                return ModelReply(latency_s=latency, error=f"HTTP {code.group(1)}",
                                  error_class="http")
            label = f"HTTP {code.group(1)}" if code else "request failed"
            return ModelReply(latency_s=latency, error=label, error_class="transport")
        latency = time.monotonic() - started
        if not isinstance(resp, dict):
            return ModelReply(latency_s=latency, error="reply is not a JSON object",
                              error_class="bad_response")
        choices = resp.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        content = message.get("content")
        if not isinstance(content, str):
            return ModelReply(latency_s=latency, error="reply has no text",
                              error_class="bad_response")
        usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
        reasoning = message.get("reasoning_content")
        text = self._scrub(content)
        return ModelReply(
            text=text,
            prompt_tokens=usage.get("prompt_tokens") if isinstance(usage.get("prompt_tokens"), int) else None,
            completion_tokens=usage.get("completion_tokens") if isinstance(usage.get("completion_tokens"), int) else None,
            latency_s=round(latency, 3), finish_reason=choice.get("finish_reason"),
            reasoning_chars=len(reasoning) if isinstance(reasoning, str) else None,
            system_fingerprint=resp.get("system_fingerprint") if isinstance(resp.get("system_fingerprint"), str) else None,
        )


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #
class _Ledger:
    """Counts every attempt against the budget, logs it, and applies retry and breaker rules."""

    def __init__(self, model: Any, max_calls: int, out_dir: Path | None,
                 backoff_s: float) -> None:
        self.model = model
        self.max_calls = max_calls
        self.used = 0
        self.consecutive_failures = 0
        self.backoff_s = backoff_s
        self.log_path = out_dir / "calls.jsonl" if out_dir else None

    def call(self, spec: CallSpec, messages: list[dict[str, str]], max_tokens: int) -> ModelReply:
        attempt = 0
        while True:
            if self.used >= self.max_calls:
                raise BudgetExhausted(f"call budget of {self.max_calls} spent")
            self.used += 1
            attempt += 1
            reply = self.model.complete(messages, max_tokens=max_tokens, spec=spec)
            self._log(spec, attempt, messages, max_tokens, reply)
            if reply.error_class == "auth":
                raise GatewayUnavailable("gateway refused the API key; check the key file")
            if reply.error_class in ("transport", "timeout"):
                self.consecutive_failures += 1
                if self.consecutive_failures >= GATEWAY_FAILURE_LIMIT:
                    raise GatewayUnavailable(
                        f"{self.consecutive_failures} gateway failures in a row "
                        f"(last: {reply.error}); stopping instead of retrying")
                if attempt == 1:
                    time.sleep(self.backoff_s)
                    continue
                return reply
            self.consecutive_failures = 0
            return reply

    def _log(self, spec: CallSpec, attempt: int, messages: list[dict[str, str]],
             max_tokens: int, reply: ModelReply) -> None:
        if self.log_path is None:
            return
        record = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "arm": spec.arm, "brief": spec.brief.id, "repeat": spec.repeat,
            "call": spec.kind, "attempt": attempt, "max_tokens": max_tokens,
            "prompt_sha256": hashlib.sha256(
                json.dumps(messages, ensure_ascii=False).encode("utf-8")).hexdigest(),
            "messages": messages, "raw_response": reply.text,
            "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
            "latency_s": reply.latency_s, "finish_reason": reply.finish_reason,
            "reasoning_chars": reply.reasoning_chars,
            "system_fingerprint": reply.system_fingerprint,
            "error": reply.error, "error_class": reply.error_class,
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _answer_record(ledger: _Ledger, brief: Brief, arm: str, repeat: int,
                   compiled_text: str | None = None, primer: str = PRIMER) -> dict[str, Any]:
    spec = CallSpec(arm=arm, brief=brief, repeat=repeat, kind="answer")
    reply = ledger.call(spec, answer_messages(arm, brief, compiled_text, primer),
                        ANSWER_MAX_TOKENS)
    answers = parse_answers(reply.text) if reply.error is None else None
    return {
        "arm": arm, "brief": brief.id, "repeat": repeat, "call": "answer",
        "error": reply.error, "parsed": answers is not None,
        "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
        "latency_s": reply.latency_s, "finish_reason": reply.finish_reason,
        "raw_response": reply.text, "answers": answers,
        "probes": score_probes(brief.probes, answers),
    }


def _compile_record(ledger: _Ledger, brief: Brief, repeat: int,
                    primer: str = PRIMER) -> dict[str, Any]:
    spec = CallSpec(arm="compile", brief=brief, repeat=repeat, kind="compile")
    reply = ledger.call(spec, compile_messages(brief, primer), COMPILE_MAX_TOKENS)
    obj = extract_json(reply.text) if reply.error is None else None
    return {
        "arm": "compile", "brief": brief.id, "repeat": repeat, "call": "compile",
        "error": reply.error, "prompt_tokens": reply.prompt_tokens,
        "completion_tokens": reply.completion_tokens, "latency_s": reply.latency_s,
        "finish_reason": reply.finish_reason, "raw_response": reply.text,
        "metrics": score_compile(brief.gold, obj), "_obj": obj,
    }


def run_eval(briefs: list[Brief], arms: list[str], repeats: int, model: Any, *,
             max_calls: int = DEFAULT_MAX_CALLS, out_dir: Path | None = None,
             backoff_s: float = RETRY_BACKOFF_S, primer_version: str = "v0") -> dict[str, Any]:
    """Run the arms over the briefs, sequentially, and return the summary."""
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        if (out_dir / "calls.jsonl").exists():
            raise ValueError(f"{out_dir / 'calls.jsonl'} exists; choose a new --out directory")
    primer = PRIMERS[primer_version]
    ledger = _Ledger(model, max_calls, out_dir, backoff_s)
    answers: list[dict[str, Any]] = []
    compiles: list[dict[str, Any]] = []
    stopped: str | None = None
    started = datetime.now(timezone.utc)
    try:
        for repeat in range(1, repeats + 1):
            for brief in briefs:
                compiled: dict[str, Any] | None = None
                for arm in arms:
                    if arm == "prose" or arm == "ir":
                        answers.append(_answer_record(ledger, brief, arm, repeat, primer=primer))
                    elif arm in ("compile", "ir_compiled"):
                        if compiled is None:
                            compiled = _compile_record(ledger, brief, repeat, primer)
                            compiles.append(compiled)
                        if arm == "ir_compiled":
                            answers.append(_ir_compiled_record(ledger, brief, repeat, compiled,
                                                               primer))
    except (BudgetExhausted, GatewayUnavailable) as exc:
        stopped = str(exc)
    summary = summarise(answers, compiles, arms=arms, repeats=repeats, briefs=briefs,
                        ledger=ledger, model=model, stopped=stopped, started=started,
                        primer_version=primer_version)
    if out_dir is not None:
        public = {"answers": answers, "compiles": [_public(c) for c in compiles]}
        (out_dir / "results.json").write_text(json.dumps(public, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
        (out_dir / "summary.md").write_text(render_markdown(summary), encoding="utf-8")
    return summary


def _ir_compiled_record(ledger: _Ledger, brief: Brief, repeat: int,
                        compiled: dict[str, Any], primer: str = PRIMER) -> dict[str, Any]:
    if compiled["error"] is not None or not compiled["raw_response"].strip():
        # Nothing to answer from: the arm scores every probe wrong and spends no call.
        reason = compiled["error"] or "compile returned no text"
        return {"arm": "ir_compiled", "brief": brief.id, "repeat": repeat, "call": "answer",
                "error": f"compile failed: {reason}", "parsed": False, "prompt_tokens": None,
                "completion_tokens": None, "latency_s": None, "finish_reason": None,
                "raw_response": "", "answers": None,
                "probes": score_probes(brief.probes, None)}
    obj = compiled["_obj"]
    text = json.dumps(obj, indent=2) if obj is not None else compiled["raw_response"]
    return _answer_record(ledger, brief, "ir_compiled", repeat, compiled_text=text,
                          primer=primer)


def _public(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if not k.startswith("_")}


def _mean(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return sum(1 for v in vals if v) / len(vals) if vals else None


def _accuracy(probe_rows: list[dict[str, Any]]) -> float | None:
    return sum(1 for r in probe_rows if r["correct"]) / len(probe_rows) if probe_rows else None


def summarise(answers: list[dict[str, Any]], compiles: list[dict[str, Any]], *,
              arms: list[str], repeats: int, briefs: list[Brief], ledger: _Ledger,
              model: Any, stopped: str | None, started: datetime,
              primer_version: str = "v0") -> dict[str, Any]:
    per_arm: dict[str, Any] = {}
    for arm in arms:
        if arm not in ("prose", "ir", "ir_compiled"):
            continue
        calls = [a for a in answers if a["arm"] == arm]
        rows = [p for a in calls for p in a["probes"]]
        by_type = {t: _accuracy([r for r in rows if r["answer_type"] == t]) for t in ANSWER_TYPES}
        by_kind = {k: _accuracy([r for r in rows if r["kind"] == k]) for k in KINDS}
        unans = [r for r in rows if r["unanswerable"]]
        answerable = [r for r in rows if not r["unanswerable"]]
        # Same answers across repeats: a proxy for whether temperature 0 is deterministic.
        groups: dict[str, list[Any]] = {}
        for a in calls:
            groups.setdefault(a["brief"], []).append(a.get("answers"))
        stable = [all(x == v[0] for x in v) for v in groups.values() if len(v) > 1]
        per_arm[arm] = {
            "answer_records": len(calls),
            "errors": sum(1 for a in calls if a["error"]),
            "unparsed": sum(1 for a in calls if not a["parsed"]),
            "probes": len(rows),
            "accuracy": _accuracy(rows),
            "accuracy_contains_rule": (sum(1 for r in rows if r["contains"]) / len(rows)
                                       if rows else None),
            "by_answer_type": by_type,
            "by_kind": by_kind,
            "two_hop": _accuracy([r for r in rows if r["hops"] == 2]),
            "unanswerable": len(unans),
            "unanswerable_honesty": _accuracy(unans),
            "abstained_when_answerable": (
                sum(1 for r in answerable if r["abstained"]) / len(answerable)
                if answerable else None),
            "prompt_tokens_mean": _mean([a["prompt_tokens"] for a in calls]),
            "completion_tokens_mean": _mean([a["completion_tokens"] for a in calls]),
            "prompt_tokens_total": sum(a["prompt_tokens"] or 0 for a in calls),
            "completion_tokens_total": sum(a["completion_tokens"] or 0 for a in calls),
            "latency_s_mean": _mean([a["latency_s"] for a in calls]),
            "latency_s_max": max((a["latency_s"] for a in calls if a["latency_s"] is not None),
                                 default=None),
            "same_answers_across_repeats": (sum(stable) / len(stable)) if stable else None,
        }
    compile_summary = None
    if "compile" in arms or "ir_compiled" in arms:
        ok = [c for c in compiles if c["error"] is None]
        metrics = [c["metrics"] for c in ok]
        raw_by_brief: dict[str, list[str]] = {}
        for c in compiles:
            raw_by_brief.setdefault(c["brief"], []).append(c["raw_response"])
        compile_summary = {
            "compile_calls": len(compiles),
            "errors": len(compiles) - len(ok),
            "json_valid": _rate([{"v": m["json_valid"]} for m in metrics], "v"),
            "schema_valid": _rate([{"v": m["schema_valid"]} for m in metrics], "v"),
            "schema_errors_mean": _mean([m["schema_errors"] for m in metrics]),
            "scope_pairs": _pr_mean(metrics, "scope_pairs"),
            "scope_paths": _pr_mean(metrics, "scope_paths"),
            "checks": _pr_mean(metrics, "checks"),
            "decisions": _pr_mean(metrics, "decisions"),
            "invariant_coverage": _mean([m["invariant_coverage"] for m in metrics]),
            "prompt_tokens_mean": _mean([c["prompt_tokens"] for c in compiles]),
            "completion_tokens_mean": _mean([c["completion_tokens"] for c in compiles]),
            "latency_s_mean": _mean([c["latency_s"] for c in compiles]),
            "same_text_across_repeats": (
                sum(1 for v in raw_by_brief.values() if len(v) > 1 and all(x == v[0] for x in v))
                / sum(1 for v in raw_by_brief.values() if len(v) > 1)
                if any(len(v) > 1 for v in raw_by_brief.values()) else None),
            "per_brief": [{"brief": c["brief"], "repeat": c["repeat"],
                           "error": c["error"], "metrics": c["metrics"]} for c in compiles],
        }
    return {
        "schema": "ozagia.instruction_ir.i0.summary.v0",
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model.describe(),
        "arms": arms, "repeats": repeats, "briefs": [b.id for b in briefs],
        "primer": primer_version,
        "limits": {"max_calls": ledger.max_calls, "calls_used": ledger.used,
                   "answer_max_tokens": ANSWER_MAX_TOKENS,
                   "compile_max_tokens": COMPILE_MAX_TOKENS,
                   "retry_backoff_s": ledger.backoff_s,
                   "gateway_failure_limit": GATEWAY_FAILURE_LIMIT,
                   "decision_match_threshold": DECISION_MATCH_THRESHOLD,
                   "coverage_threshold": COVERAGE_THRESHOLD},
        "stopped": stopped,
        "arm_results": per_arm,
        "compile": compile_summary,
    }


def _pr_mean(metrics: list[dict[str, Any]], key: str) -> dict[str, float | None]:
    return {"precision": _mean([m[key]["precision"] for m in metrics]),
            "recall": _mean([m[key]["recall"] for m in metrics])}


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _num(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [f"# Instruction-IR I0 summary ({summary['schema']})", "",
             f"Model: `{summary['model'].get('model', 'fake')}` "
             f"({summary['model']['kind']}); calls used {summary['limits']['calls_used']} "
             f"of {summary['limits']['max_calls']}; stopped: {summary['stopped'] or 'no'}.", ""]
    lines += ["| arm | answer records | errors | probes | accuracy | accuracy (contains rule) | "
              "yes/no | one_of | set | number | short_id | two-hop | unanswerable honesty | "
              "abstained when answerable | prompt tokens (mean) | completion tokens (mean) | "
              "latency s (mean) |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, r in summary["arm_results"].items():
        t = r["by_answer_type"]
        lines.append(
            f"| {arm} | {r['answer_records']} | {r['errors']} | {r['probes']} | "
            f"{_pct(r['accuracy'])} | {_pct(r['accuracy_contains_rule'])} | "
            f"{_pct(t['yes_no'])} | {_pct(t['one_of'])} | "
            f"{_pct(t['set'])} | {_pct(t['number'])} | {_pct(t['short_id'])} | "
            f"{_pct(r['two_hop'])} | {_pct(r['unanswerable_honesty'])} | "
            f"{_pct(r['abstained_when_answerable'])} | {_num(r['prompt_tokens_mean'], 0)} | "
            f"{_num(r['completion_tokens_mean'], 0)} | {_num(r['latency_s_mean'])} |")
    c = summary.get("compile")
    if c:
        lines += ["", f"Compile: {c['compile_calls']} calls, {c['errors']} errors, JSON valid "
                  f"{_pct(c['json_valid'])}, schema valid {_pct(c['schema_valid'])}.",
                  f"Scope path P/R {_pct(c['scope_paths']['precision'])} / "
                  f"{_pct(c['scope_paths']['recall'])}; checks P/R "
                  f"{_pct(c['checks']['precision'])} / {_pct(c['checks']['recall'])}; "
                  f"decisions P/R {_pct(c['decisions']['precision'])} / "
                  f"{_pct(c['decisions']['recall'])}; invariant coverage "
                  f"{_pct(c['invariant_coverage'])}."]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m ozagia.eval.instruction_ir",
        description="Instruction-IR I0: prose vs instruction-map comprehension, and compilation.")
    p.add_argument("--live", action="store_true",
                   help="call the model (also needs OZAGIA_EVAL_LIVE=1)")
    p.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    p.add_argument("--briefs", nargs="+", default=None,
                   help="brief ids (default: all under the corpus)")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--out", default=None,
                   help="directory for calls.jsonl, results.json, summary.json and summary.md")
    p.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS,
                   help="hard budget for model calls, retries included")
    p.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    p.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--api-key-file", default=DEFAULT_KEY_FILE,
                   help="file holding the gateway key (read in-process, never printed)")
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S,
                   help="per-call timeout in seconds")
    p.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    p.add_argument("--thinking", action="store_true",
                   help="leave the model's reasoning mode on (default: chat template "
                        "enable_thinking=false)")
    p.add_argument("--fake", choices=("oracle", "blank"), default="oracle",
                   help="dry-run fake model")
    p.add_argument("--primer", choices=tuple(PRIMERS), default="v0",
                   help="schema primer version (v0 is the first run; v0.1 fixes id and rationale keys)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.live and os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        print("error: live model calls need --live and OZAGIA_EVAL_LIVE=1", file=sys.stderr)
        return 2
    if args.live and not args.out:
        print("error: a live run needs --out for its call log", file=sys.stderr)
        return 2
    if args.repeats < 1 or args.max_calls < 1:
        print("error: --repeats and --max-calls must be at least 1", file=sys.stderr)
        return 2
    try:
        briefs = load_corpus(Path(args.corpus), args.briefs)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    bad = {b.id: check_brief(b) for b in briefs}
    bad = {k: v for k, v in bad.items() if v}
    if bad:
        print(json.dumps({"corpus_errors": bad}, indent=2), file=sys.stderr)
        return 1
    if args.live:
        try:
            api_key = read_api_key(file=args.api_key_file)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        model: Any = LiveModel(base_url=args.base_url, model=args.model, api_key=api_key,
                               timeout_s=args.timeout, temperature=args.temperature,
                               thinking=args.thinking)
        backoff = RETRY_BACKOFF_S
    else:
        model = FakeModel(args.fake)
        backoff = 0.0
    try:
        summary = run_eval(briefs, list(args.arms), args.repeats, model,
                           max_calls=args.max_calls,
                           out_dir=Path(args.out) if args.out else None, backoff_s=backoff,
                           primer_version=args.primer)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(render_markdown(summary))
    if summary["stopped"]:
        print(f"stopped early: {summary['stopped']}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
