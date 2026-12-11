"""Instruction maps: the canonical, structured form of a brief (schema ``ozagia.instruction_map.v0``).

A map states a goal, the paths the work may touch, invariants, decisions made by named people,
acceptance criteria with the checks that verify them, commands that must pass and open questions.
Rationale is prose attached to a node. It explains the node and adds no obligation.

This module is pure data handling (standard library only). It validates maps, gives them a
canonical JSON form and digest, renders them for models and people, and applies inherited rules.
Storage in a goal's journal is in :mod:`ozagia.core.instruction_store`. The eval harness
(:mod:`ozagia.eval.instruction_ir`) imports the schema from here, so there is one definition.

Rendering (:func:`render_requirements`) is the form measured best for models: an explicit,
numbered requirements list derived from the map. :func:`render_prose` is for people.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any, Iterable, Mapping

SCHEMA = "ozagia.instruction_map.v0"
VALIDATION_MODES = ("strict", "proposal")
SCOPE_CATEGORIES = ("write", "read_only", "forbidden")
SECTIONS = ("invariants", "decisions", "acceptance", "checks", "questions")
TOP_KEYS = ("schema", "id", "goal", "scope", "invariants", "decisions", "acceptance",
            "checks", "questions", "rationale")
NODE_FIELDS = {
    "invariants": ("id", "text"),
    "decisions": ("id", "text", "by", "applies_to"),
    "acceptance": ("id", "criterion", "verified_by"),
    "checks": ("id", "command"),
    "questions": ("id", "text"),
}
# Fields a node may carry but need not. ``derived_from`` marks an invariant inherited from a base rule set.
OPTIONAL_NODE_FIELDS = {"invariants": ("derived_from",)}
MAP_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
NODE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
TEST_ID_RE = re.compile(r"^tests/[A-Za-z0-9_./-]+(::[A-Za-z0-9_\[\]-]+)?$")
# Control, bidirectional-override and lone-surrogate characters. A run request refuses these
# (see ``agent_bridge``), so a map that contains them could never run.
_CONTROL_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
# A map is written and read as one document. The bound equals the console's mutation body limit
# (``console.MAX_MUTATION_BODY``), the largest JSON document the console accepts in one request.
MAX_MAP_BYTES = 16_384
INHERITED_PREFIX = "inh_"


class InstructionMapError(ValueError):
    """A map or base rule set that cannot be used."""


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate(doc: Any, mode: str = "strict") -> list[str]:
    """Schema errors for an instruction map. An empty list means valid.

    ``strict`` is the rule for a map that may be confirmed or run: every acceptance node names at
    least one verifier. ``proposal`` is for a map a model compiled or a person has not confirmed. An
    acceptance node with no verifier is allowed there; :func:`incomplete_acceptance` lists those nodes.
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
        allowed = set(fields) | set(OPTIONAL_NODE_FIELDS.get(section, ()))
        for i, item in enumerate(items):
            where = f"{section}[{i}]"
            if not isinstance(item, dict):
                errs.append(f"{where} must be an object")
                continue
            for key in sorted(set(item) - allowed):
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
            if "derived_from" in item and not _nonempty(item["derived_from"]):
                errs.append(f"{where}.derived_from must be a non-empty reference")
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
    errs.extend(_text_errors(doc))
    return errs


def incomplete_acceptance(doc: Any) -> list[str]:
    """Ids of acceptance nodes that name no verifier. A confirmed map has none; a proposal may."""
    if not isinstance(doc, dict) or not isinstance(doc.get("acceptance"), list):
        return []
    return [item["id"] for item in doc["acceptance"]
            if isinstance(item, dict) and isinstance(item.get("id"), str)
            and isinstance(item.get("verified_by"), list) and not item["verified_by"]]


def _text_errors(doc: Mapping[str, Any]) -> list[str]:
    """Size, and control characters in any text, for an otherwise well-formed map."""
    errs: list[str] = []
    try:
        size = len(canonical(doc).encode("utf-8"))
    except (TypeError, ValueError):
        return ["map must be JSON text with valid UTF-8"]
    if size > MAX_MAP_BYTES:
        errs.append(f"map is {size} bytes; the limit is {MAX_MAP_BYTES}")
    for where, value in _leaves(doc):
        if isinstance(value, str) and _CONTROL_RE.search(value):
            errs.append(f"{where} contains control or bidirectional characters")
    return errs


def _leaves(doc: Mapping[str, Any]) -> Iterable[tuple[str, Any]]:
    yield "goal", doc.get("goal")
    scope = doc.get("scope")
    if isinstance(scope, dict):
        for cat in SCOPE_CATEGORIES:
            for i, glob in enumerate(scope.get(cat) if isinstance(scope.get(cat), list) else []):
                yield f"scope.{cat}[{i}]", glob
    for section, fields in NODE_FIELDS.items():
        for i, item in enumerate(doc.get(section) if isinstance(doc.get(section), list) else []):
            if isinstance(item, dict):
                for key in fields:
                    if key in ("applies_to", "verified_by"):
                        continue
                    yield f"{section}[{i}].{key}", item.get(key)
    rationale = doc.get("rationale")
    if isinstance(rationale, dict):
        for key, text in rationale.items():
            yield f"rationale[{key!r}]", text


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _require_valid(doc: Any, mode: str) -> None:
    errors = validate(doc, mode)
    if errors:
        raise InstructionMapError("; ".join(errors[:5]))


# --------------------------------------------------------------------------- #
# Canonical form and digest
# --------------------------------------------------------------------------- #
def canonical(doc: Any) -> str:
    """The canonical JSON text: sorted keys, no insignificant whitespace, UTF-8 characters kept."""
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(doc: Any) -> str:
    """SHA-256 (hex) of the canonical form. Equal maps give equal digests; any field change gives another."""
    try:
        data = canonical(doc).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise InstructionMapError("the map is not JSON text with valid UTF-8") from exc
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- #
# Inheritance
# --------------------------------------------------------------------------- #
def inherited_node_id(base_id: str) -> str:
    """The node id an inherited base rule gets: a fixed function of the base rule's ID."""
    return INHERITED_PREFIX + hashlib.sha256(base_id.encode("utf-8")).hexdigest()[:12]


def inherit(doc: Mapping[str, Any], base_rules: Iterable[Mapping[str, str]]) -> dict[str, Any]:
    """The map with every base rule present as an inherited invariant.

    ``base_rules`` is a list of ``{"id": ..., "text": ...}``. Each rule the map lacks is added as
    an invariant with ``derived_from`` set to the rule's ID, so a brief cannot drop it silently.

    An inherited invariant whose text the map changed is an override. An override needs a decision
    whose ``applies_to`` names that invariant. Without one, this raises :class:`InstructionMapError`.
    Inheritance never removes a node.
    """
    if not isinstance(doc, Mapping):
        raise InstructionMapError("map must be a JSON object")
    out = copy.deepcopy(dict(doc))
    invariants = out.get("invariants")
    if not isinstance(invariants, list):
        raise InstructionMapError("invariants must be a list")
    decisions = out.get("decisions") if isinstance(out.get("decisions"), list) else []
    decided = {ref for item in decisions if isinstance(item, dict)
               for ref in (item.get("applies_to") if isinstance(item.get("applies_to"), list) else [])}
    present = {item["derived_from"]: item for item in invariants
               if isinstance(item, dict) and isinstance(item.get("derived_from"), str)}
    for rule in base_rules:
        base_id, text = rule.get("id"), rule.get("text")
        if not _nonempty(base_id) or not _nonempty(text):
            raise InstructionMapError("a base rule needs a non-empty id and text")
        existing = present.get(base_id)
        if existing is None:
            invariants.append({"id": inherited_node_id(base_id), "text": text, "derived_from": base_id})
        elif existing.get("text") != text and existing.get("id") not in decided:
            raise InstructionMapError(
                f"invariant {existing.get('id')!r} changes inherited rule {base_id!r} without a "
                "decision that applies to it")
    return out


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def render_requirements(doc: Mapping[str, Any]) -> dict[str, Any]:
    """The map as the requirements text a model is given, and the node ids left out.

    The text is the goal, then a numbered ``Requirements:`` list in map order: scope, invariants,
    decisions with their owner, acceptance criteria with their checks, commands, open questions.
    Rationale is intent only, so it is not rendered; its node ids are returned in ``omitted``.
    Deterministic: the same map always gives the same text.
    """
    _require_valid(doc, "proposal")
    checks = {item["id"]: item["command"] for item in doc["checks"]}
    scope = doc["scope"]
    items: list[str] = []
    if scope["write"]:
        items.append("You may create or edit only these paths: " + _join(scope["write"]) + ".")
    else:
        items.append("No path is in write scope, so you may not edit any file.")
    if scope["read_only"]:
        items.append("You may read but not change: " + _join(scope["read_only"]) + ".")
    if scope["forbidden"]:
        items.append("You must not change: " + _join(scope["forbidden"]) + ".")
    for item in doc["invariants"]:
        items.append(f"Invariant {item['id']}: {_sentence(item['text'])}")
    for item in doc["decisions"]:
        line = f"Decision {item['id']}, decided by {_one_line(item['by'])}: {_sentence(item['text'])}"
        if item["applies_to"]:
            line += " It applies to " + _join(item["applies_to"]) + "."
        items.append(line)
    for item in doc["acceptance"]:
        verifiers = [f"{ref} (`{_one_line(checks[ref])}`)" if ref in checks else ref
                     for ref in item["verified_by"]]
        tail = ("Verified by " + "; ".join(verifiers) + "." if verifiers
                else "No check is named for this criterion yet.")
        items.append(f"Done when {item['id']}: {_sentence(item['criterion'])} {tail}")
    for item in doc["checks"]:
        items.append(f"Run {item['id']}: `{_one_line(item['command'])}`. It must pass.")
    for item in doc["questions"]:
        items.append(f"Open question {item['id']}: {_sentence(item['text'])} "
                     "Report on it; do not decide it.")
    lines = [f"Goal: {_sentence(doc['goal'])}", "", "Requirements:"]
    lines += [f"{number}. {item}" for number, item in enumerate(items, 1)]
    return {"text": "\n".join(lines), "omitted": sorted(doc["rationale"])}


def render_prose(doc: Mapping[str, Any]) -> str:
    """A readable plain-text view of the map for people, with rationale under each node."""
    _require_valid(doc, "proposal")
    rationale = doc["rationale"]
    scope = doc["scope"]
    lines = ["Goal", "  " + " ".join(doc["goal"].split()), "", "Scope"]
    for cat, label in (("write", "Write"), ("read_only", "Read only"), ("forbidden", "Forbidden")):
        lines.append(f"  {label}: " + (", ".join(scope[cat]) if scope[cat] else "none"))
    lines.append("")

    def why(node_id: str) -> list[str]:
        return [f"      Why: {rationale[node_id].strip()}"] if node_id in rationale else []

    def section(title: str, rows: list[list[str]]) -> None:
        if rows:
            lines.append(title)
            for row in rows:
                lines.extend(row)
            lines.append("")

    section("Invariants", [
        [f"  {item['id']}: {item['text'].strip()}"]
        + ([f"      Inherited from: {item['derived_from']}"] if "derived_from" in item else [])
        + why(item["id"])
        for item in doc["invariants"]])
    section("Decisions", [
        [f"  {item['id']} (decided by {item['by'].strip()}): {item['text'].strip()}"]
        + ([f"      Applies to: {', '.join(item['applies_to'])}"] if item["applies_to"] else [])
        + why(item["id"])
        for item in doc["decisions"]])
    section("Acceptance criteria", [
        [f"  {item['id']}: {item['criterion'].strip()}",
         "      Verified by: " + (", ".join(item["verified_by"]) if item["verified_by"]
                                  else "nothing named yet")]
        + why(item["id"])
        for item in doc["acceptance"]])
    section("Checks", [[f"  {item['id']}: {item['command'].strip()}"] + why(item["id"])
                       for item in doc["checks"]])
    section("Open questions (not decided)", [[f"  {item['id']}: {item['text'].strip()}"] + why(item["id"])
                                              for item in doc["questions"]])
    return "\n".join(lines).rstrip() + "\n"


def brief_for_worker(doc: Mapping[str, Any], worker_scope: Mapping[str, Any]) -> str:
    """Requirements text for one coordinator worker, with its scope narrowed from the map's.

    ``worker_scope`` is ``{"write": [...], "read_only": [...], "forbidden": [...]}``, where ``write``
    is required and the other two are optional. A worker may only get write paths the map allows
    (exact glob match), and read-only paths the map allows to be read or written. Forbidden paths
    are the map's plus the worker's. Anything else raises :class:`InstructionMapError`.

    Not called yet: the coordinator's worker briefs are not wired to it (see the I2 report).
    """
    _require_valid(doc, "strict")
    unknown = sorted(set(worker_scope) - set(SCOPE_CATEGORIES))
    if unknown:
        raise InstructionMapError(f"worker scope has unknown list {unknown[0]!r}")
    if "write" not in worker_scope:
        raise InstructionMapError("worker scope needs a write list")
    for cat in SCOPE_CATEGORIES:
        values = worker_scope.get(cat, [])
        if not _str_list(values):
            raise InstructionMapError(f"worker scope {cat} must be a list of paths")
    map_scope = doc["scope"]
    write = list(worker_scope["write"])
    if not set(write) <= set(map_scope["write"]):
        raise InstructionMapError("the worker may not write a path the map does not allow")
    read_only = list(worker_scope.get("read_only", []))
    if not set(read_only) <= set(map_scope["write"]) | set(map_scope["read_only"]):
        raise InstructionMapError("the worker may not read a path the map does not allow")
    forbidden = sorted(set(map_scope["forbidden"]) | set(worker_scope.get("forbidden", [])))
    narrowed = copy.deepcopy(dict(doc))
    narrowed["scope"] = {"write": write, "read_only": read_only, "forbidden": forbidden}
    return render_requirements(narrowed)["text"]


def _sentence(text: str) -> str:
    """One line of text, ending in a full stop."""
    line = " ".join(text.split())
    return line if line[-1:] in (".", "!", "?") else line + "."


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _join(items: Iterable[str]) -> str:
    return ", ".join(_one_line(item) for item in items)


__all__ = [
    "INHERITED_PREFIX", "InstructionMapError", "MAP_ID_RE", "MAX_MAP_BYTES", "NODE_FIELDS",
    "NODE_ID_RE", "OPTIONAL_NODE_FIELDS", "SCHEMA", "SCOPE_CATEGORIES", "SECTIONS", "TEST_ID_RE",
    "TOP_KEYS", "VALIDATION_MODES", "brief_for_worker", "canonical", "digest", "inherit",
    "inherited_node_id", "incomplete_acceptance", "render_prose", "render_requirements", "validate",
]
