"""Instruction maps in core: schema in both modes, digest, rendering, inheritance and the worker brief."""
from __future__ import annotations

import copy
import json

import pytest

from ozagia.core import instruction_map as imap
from ozagia.eval import instruction_ir as ir


def _map(**overrides):
    doc = {
        "schema": imap.SCHEMA,
        "id": "retry-fix",
        "goal": "Make the retry loop give up after five attempts.",
        "scope": {"write": ["src/retry.py", "tests/test_retry.py"], "read_only": ["docs/**"],
                  "forbidden": ["src/ozagia/core/**"]},
        "invariants": [{"id": "i1", "text": "Fail closed on unknown errors"}],
        "decisions": [{"id": "d1", "text": "Keep the five-attempt limit", "by": "matt",
                       "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "retry gives up after five attempts",
                        "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_retry.py"}],
        "questions": [{"id": "q1", "text": "Should backoff be jittered?"}],
        "rationale": {"d1": "Five was agreed in review."},
    }
    doc.update(overrides)
    return doc


# --------------------------------------------------------------------------- #
# schema, both modes
# --------------------------------------------------------------------------- #
def test_a_complete_map_is_valid_in_both_modes():
    assert imap.validate(_map()) == []
    assert imap.validate(_map(), "proposal") == []
    assert imap.validate(_map(), "strict") == imap.validate(_map())


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError, match="validation mode must be one of"):
        imap.validate(_map(), "lenient")


def test_a_criterion_without_a_verifier_is_a_proposal_gap_and_a_strict_error():
    doc = _map(acceptance=[{"id": "a1", "criterion": "it works", "verified_by": []}])
    assert imap.validate(doc, "proposal") == []
    assert imap.incomplete_acceptance(doc) == ["a1"]
    assert imap.validate(doc) == ["acceptance[0] needs at least one verifier"]


def test_structural_errors_are_reported_in_both_modes():
    doc = _map()
    doc["scope"]["write"] = ["/etc/passwd", "../outside.py"]
    doc["decisions"][0]["applies_to"] = ["nope"]
    doc["checks"][0]["extra"] = 1
    for mode in ("strict", "proposal"):
        errors = imap.validate(doc, mode)
        assert "scope.write entry '/etc/passwd' must be repo-relative" in errors
        assert "scope.write entry '../outside.py' must be repo-relative" in errors
        assert "decisions[0].applies_to names unknown id 'nope'" in errors
        assert "checks[0] has unknown field 'extra'" in errors


def test_a_verifier_must_be_a_check_or_a_test_id():
    doc = _map(acceptance=[{"id": "a1", "criterion": "x", "verified_by": ["c9", "tests/test_x.py::test_y"]}])
    assert imap.validate(doc, "proposal") == [
        "acceptance[0].verified_by entry 'c9' is neither a check id nor a test id"]


def test_control_and_bidirectional_characters_are_refused_in_any_text():
    for bad in ("goal\u202e", "retry\x07", "lone \ud800 surrogate"):
        assert any("control or bidirectional" in e or "valid UTF-8" in e
                   for e in imap.validate(_map(goal=bad)))
    doc = _map(rationale={"d1": "fine\x1b[31m"})
    assert any("rationale['d1'] contains control" in e for e in imap.validate(doc))


def test_the_size_bound_applies_to_the_canonical_form():
    big = _map(questions=[{"id": "q1", "text": "x" * (imap.MAX_MAP_BYTES + 1)}])
    errors = imap.validate(big, "proposal")
    assert any(e.startswith("map is ") and "limit is" in e for e in errors)


def test_the_eval_schema_is_the_core_schema():
    assert ir.SCHEMA == imap.SCHEMA == "ozagia.instruction_map.v0"
    assert ir.validate_map is imap.validate
    assert ir.incomplete_acceptance is imap.incomplete_acceptance
    assert ir.SCOPE_CATEGORIES == imap.SCOPE_CATEGORIES and ir.TOP_KEYS == imap.TOP_KEYS


# --------------------------------------------------------------------------- #
# canonical form and digest
# --------------------------------------------------------------------------- #
def test_the_digest_ignores_key_order_and_whitespace():
    doc = _map()
    reordered = dict(reversed(list(json.loads(json.dumps(doc, indent=4)).items())))
    assert imap.digest(doc) == imap.digest(reordered)
    assert imap.canonical(doc) == imap.canonical(reordered)
    assert ": " not in imap.canonical(doc) and ", " not in imap.canonical(doc)


def test_the_digest_is_a_sha256_of_the_canonical_utf8_form():
    import hashlib

    doc = _map(goal="Ship the café fix")
    expected = hashlib.sha256(imap.canonical(doc).encode("utf-8")).hexdigest()
    assert imap.digest(doc) == expected
    assert len(expected) == 64 and "café" in imap.canonical(doc)


def test_any_field_change_changes_the_digest():
    base = imap.digest(_map())
    changed = _map()
    changed["decisions"][0]["by"] = "someone-else"
    assert imap.digest(changed) != base
    assert imap.digest(_map(rationale={"d1": "Five was agreed in review!"})) != base


def test_a_digest_refuses_what_is_not_json():
    with pytest.raises(imap.InstructionMapError):
        imap.digest({"x": float("nan")})


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #
def test_requirements_list_restates_scope_invariants_decisions_acceptance_and_commands():
    out = imap.render_requirements(_map())
    lines = out["text"].splitlines()
    assert lines[0] == "Goal: Make the retry loop give up after five attempts."
    assert lines[2] == "Requirements:"
    assert lines[3] == "1. You may create or edit only these paths: src/retry.py, tests/test_retry.py."
    assert "2. You may read but not change: docs/**." in lines
    assert "3. You must not change: src/ozagia/core/**." in lines
    assert "4. Invariant i1: Fail closed on unknown errors." in lines
    assert ("5. Decision d1, decided by matt: Keep the five-attempt limit. It applies to a1." in lines)
    assert ("6. Done when a1: retry gives up after five attempts. Verified by c1 "
            "(`python -m pytest -q tests/test_retry.py`)." in lines)
    assert "7. Run c1: `python -m pytest -q tests/test_retry.py`. It must pass." in lines
    assert "8. Open question q1: Should backoff be jittered? Report on it; do not decide it." in lines
    numbers = [int(line.split(".", 1)[0]) for line in lines if line[:1].isdigit()]
    assert numbers == list(range(1, len(numbers) + 1))


def test_rationale_is_omitted_and_its_node_ids_are_reported():
    doc = _map(rationale={"d1": "Five was agreed in review.", "i1": "Unknown errors may hide data loss."})
    out = imap.render_requirements(doc)
    assert out["omitted"] == ["d1", "i1"]
    assert "agreed in review" not in out["text"] and "hide data loss" not in out["text"]


def test_rendering_is_deterministic():
    assert imap.render_requirements(_map()) == imap.render_requirements(copy.deepcopy(_map()))


def test_a_criterion_with_no_check_says_so_in_a_proposal_rendering():
    doc = _map(acceptance=[{"id": "a1", "criterion": "it works", "verified_by": []}])
    assert "No check is named for this criterion yet." in imap.render_requirements(doc)["text"]


def test_an_empty_write_scope_is_stated_as_no_edit_permission():
    doc = _map(scope={"write": [], "read_only": [], "forbidden": []})
    assert imap.render_requirements(doc)["text"].splitlines()[3] == (
        "1. No path is in write scope, so you may not edit any file.")


def test_render_refuses_an_invalid_map():
    with pytest.raises(imap.InstructionMapError):
        imap.render_requirements(_map(goal=""))


def test_the_prose_view_keeps_rationale_under_its_node():
    prose = imap.render_prose(_map())
    assert "Decisions" in prose and "  d1 (decided by matt): Keep the five-attempt limit" in prose
    assert "      Why: Five was agreed in review." in prose
    assert "Open questions (not decided)" in prose and "q1: Should backoff be jittered?" in prose


def test_the_prose_view_marks_inherited_invariants():
    doc = imap.inherit(_map(), [{"id": "AGENTS.md#fail-closed", "text": "Fail closed."}])
    assert "Inherited from: AGENTS.md#fail-closed" in imap.render_prose(doc)


# --------------------------------------------------------------------------- #
# inheritance
# --------------------------------------------------------------------------- #
RULE = {"id": "AGENTS.md#core-stdlib", "text": "The core uses the standard library only."}


def test_inherit_adds_each_base_rule_as_an_invariant_with_derived_from():
    out = imap.inherit(_map(), [RULE])
    inherited = [item for item in out["invariants"] if "derived_from" in item]
    assert inherited == [{"id": imap.inherited_node_id(RULE["id"]), "text": RULE["text"],
                          "derived_from": RULE["id"]}]
    assert imap.validate(out) == []


def test_inherit_is_idempotent_and_does_not_change_the_input():
    original = _map()
    once = imap.inherit(original, [RULE])
    assert imap.inherit(once, [RULE]) == once
    assert original == _map()


def test_a_map_cannot_drop_an_inherited_rule_silently():
    out = imap.inherit(_map(invariants=[]), [RULE])
    assert [item["derived_from"] for item in out["invariants"]] == [RULE["id"]]


def test_changing_an_inherited_invariant_needs_a_decision_that_applies_to_it():
    node = imap.inherited_node_id(RULE["id"])
    base = imap.inherit(_map(), [RULE])
    overridden = copy.deepcopy(base)
    for item in overridden["invariants"]:
        if item.get("derived_from") == RULE["id"]:
            item["text"] = "The core may use a parser library."
    with pytest.raises(imap.InstructionMapError, match="without a decision that applies to it"):
        imap.inherit(overridden, [RULE])
    overridden["decisions"].append({"id": "d2", "text": "Allow the parser extra for this brief.",
                                    "by": "matt", "applies_to": [node]})
    accepted = imap.inherit(overridden, [RULE])
    assert any(item["text"] == "The core may use a parser library." for item in accepted["invariants"])


def test_inherit_refuses_bad_base_rules_and_non_maps():
    with pytest.raises(imap.InstructionMapError, match="needs a non-empty id and text"):
        imap.inherit(_map(), [{"id": "", "text": "x"}])
    with pytest.raises(imap.InstructionMapError, match="must be a JSON object"):
        imap.inherit(["not a map"], [RULE])


def test_derived_from_is_only_allowed_on_invariants_as_a_reference():
    doc = _map(checks=[{"id": "c1", "command": "x", "derived_from": "AGENTS.md"}])
    assert any("unknown field 'derived_from'" in e for e in imap.validate(doc))
    doc = _map(invariants=[{"id": "i1", "text": "x", "derived_from": ""}])
    assert any("derived_from must be a non-empty reference" in e for e in imap.validate(doc))


# --------------------------------------------------------------------------- #
# coordinator integration point
# --------------------------------------------------------------------------- #
def test_a_worker_brief_is_narrowed_to_the_workers_write_paths():
    text = imap.brief_for_worker(_map(), {"write": ["src/retry.py"]})
    assert "1. You may create or edit only these paths: src/retry.py." in text.splitlines()
    assert "tests/test_retry.py" not in text.splitlines()[3]
    assert "2. You must not change: src/ozagia/core/**." in text.splitlines()


def test_a_worker_brief_cannot_widen_the_map_scope():
    with pytest.raises(imap.InstructionMapError, match="may not write"):
        imap.brief_for_worker(_map(), {"write": ["src/other.py"]})
    with pytest.raises(imap.InstructionMapError, match="may not read"):
        imap.brief_for_worker(_map(), {"write": ["src/retry.py"], "read_only": ["secrets/**"]})
    with pytest.raises(imap.InstructionMapError, match="needs a write list"):
        imap.brief_for_worker(_map(), {"read_only": ["docs/**"]})
    with pytest.raises(imap.InstructionMapError, match="unknown list"):
        imap.brief_for_worker(_map(), {"write": [], "admin": []})


def test_a_worker_brief_adds_forbidden_paths_and_keeps_the_maps():
    text = imap.brief_for_worker(_map(), {"write": ["src/retry.py"], "forbidden": ["src/retry_old.py"]})
    assert "src/ozagia/core/**" in text and "src/retry_old.py" in text



def test_ids_with_a_trailing_newline_are_refused():
    # `$` also matches before a final newline, so ids must match in full
    # (found by the ozma-sdk schema comparison, ozma-sdk#43).
    assert imap.validate(_map(id="retry-fix\n"))
    assert imap.validate(_map(questions=[{"id": "q1\n", "text": "Should backoff be jittered?"}]))
    assert imap.validate(_map(acceptance=[{"id": "a1", "criterion": "retry gives up after five attempts",
                                           "verified_by": ["tests/test_retry.py\n"]}],
                              checks=[], decisions=[], rationale={}))
    assert not imap.validate(_map(acceptance=[{"id": "a1", "criterion": "retry gives up after five attempts",
                                               "verified_by": ["tests/test_retry.py"]}],
                                  checks=[], decisions=[], rationale={}))
