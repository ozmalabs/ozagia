"""Checks on an instruction map before dispatch (``instruction_map.dispatch_check``).

Each rule has a passing fixture, a failing fixture, and, for a block, the escape: a decision whose
``conflicts_with`` (or ``applies_to``, for an override) resolves the finding. The lexicon is tested
on its own, and the brief for a coordinator worker is checked against the same rules.
"""
from __future__ import annotations

import copy

import pytest

from ozagia.core import instruction_map as imap
from ozagia.core.instruction_map import InstructionMapError


def _good():
    """A map with no findings at all."""
    return {
        "schema": imap.SCHEMA, "id": "scorer-fix", "goal": "Make the scorer handle empty input.",
        "scope": {"write": ["src/scorer.py"], "read_only": ["docs/**"], "forbidden": ["secrets/**"]},
        "invariants": [{"id": "i1", "text": "Never return a negative score"}],
        "decisions": [{"id": "d1", "text": "Empty input scores zero", "by": "matt", "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "empty input scores zero", "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_scorer.py"}],
        "questions": [], "rationale": {},
    }


def _codes(findings, severity=None):
    return [(f["code"], f["severity"], f["nodes"]) for f in findings
            if severity is None or f["severity"] == severity]


def _decision(id_, text, applies_to=("a1",), conflicts_with=None):
    item = {"id": id_, "text": text, "by": "owner", "applies_to": list(applies_to)}
    if conflicts_with is not None:
        item["conflicts_with"] = list(conflicts_with)
    return item


def _with(doc, **changes):
    out = copy.deepcopy(doc)
    out.update(changes)
    return out


def test_a_good_map_has_no_findings():
    assert imap.dispatch_check(_good()) == []
    assert imap.dispatch_check(_good(), scope_root="/repo", inherited=[]) == []


# --------------------------------------------------------------------------- #
# unverified_acceptance and unknown_check (no decision escape: validate refuses them at confirmation)
# --------------------------------------------------------------------------- #
def test_an_acceptance_with_no_verifier_blocks():
    doc = _good()
    doc["acceptance"][0]["verified_by"] = []
    assert _codes(imap.dispatch_check(doc), "block") == [("unverified_acceptance", "block", ["a1"])]


def test_a_verifier_that_is_a_check_or_a_test_path_passes():
    doc = _good()
    doc["acceptance"][0]["verified_by"] = ["c1", "tests/test_scorer.py::test_empty"]
    assert imap.dispatch_check(doc) == []


def test_a_verifier_that_is_neither_a_check_nor_a_test_path_blocks():
    doc = _good()
    doc["acceptance"][0]["verified_by"] = ["c9"]
    assert _codes(imap.dispatch_check(doc), "block") == [("unknown_check", "block", ["a1"])]


# --------------------------------------------------------------------------- #
# scope_conflict
# --------------------------------------------------------------------------- #
def test_a_write_path_that_is_also_forbidden_blocks():
    doc = _good()
    doc["scope"] = {"write": ["src/scorer.py", "secrets/key.py"], "read_only": [], "forbidden": ["secrets/*"]}
    assert _codes(imap.dispatch_check(doc), "block") == [
        ("scope_conflict", "block", ["secrets/key.py", "secrets/*"])]


def test_a_write_path_next_to_a_forbidden_path_it_does_not_match_passes():
    doc = _good()
    doc["scope"] = {"write": ["src/scorer.py"], "read_only": [], "forbidden": ["secrets/*"]}
    assert imap.dispatch_check(doc) == []


def test_a_write_and_forbidden_overlap_is_resolved_by_a_decision_that_names_both():
    doc = _good()
    doc["scope"] = {"write": ["src/scorer.py", "secrets/key.py"], "read_only": [], "forbidden": ["secrets/*"]}
    doc["decisions"].append(_decision("d2", "Edit the key file; the forbid list is out of date.", applies_to=[],
                                      conflicts_with=["secrets/key.py", "secrets/*"]))
    assert imap.dispatch_check(doc) == []


def test_a_resolution_that_names_only_one_side_does_not_clear_the_conflict():
    doc = _good()
    doc["scope"] = {"write": ["src/scorer.py", "secrets/key.py"], "read_only": [], "forbidden": ["secrets/*"]}
    doc["decisions"].append(_decision("d2", "Edit the key file.", applies_to=[], conflicts_with=["secrets/key.py"]))
    assert _codes(imap.dispatch_check(doc), "block") == [
        ("scope_conflict", "block", ["secrets/key.py", "secrets/*"])]


def test_a_forbidden_entry_that_covers_the_whole_write_scope_blocks():
    doc = _good()
    doc["scope"] = {"write": ["src/scorer.py"], "read_only": [], "forbidden": ["src/*"]}
    assert _codes(imap.dispatch_check(doc), "block") == [("scope_conflict", "block", ["src/*"])]


def test_a_covering_forbidden_entry_is_resolved_by_a_decision_naming_it():
    doc = _good()
    doc["scope"] = {"write": ["src/scorer.py"], "read_only": [], "forbidden": ["src/*"]}
    doc["decisions"].append(_decision("d2", "Scorer edits are allowed despite the forbid entry.",
                                      applies_to=[], conflicts_with=["src/*"]))
    assert imap.dispatch_check(doc) == []


def test_a_forbidden_entry_that_covers_part_of_the_write_scope_does_not_cover_all_of_it():
    doc = _good()
    doc["scope"] = {"write": ["src/scorer.py", "lib/x.py"], "read_only": [], "forbidden": ["src/*"]}
    assert _codes(imap.dispatch_check(doc), "block") == [
        ("scope_conflict", "block", ["src/scorer.py", "src/*"])]


def test_a_write_path_outside_the_scope_root_blocks_only_when_a_root_is_given():
    doc = _good()
    doc["scope"]["write"] = ["../other/x.py"]
    assert imap.dispatch_check(doc) == []  # no scope_root: not checked here (validate rejects "..")
    assert _codes(imap.dispatch_check(doc, scope_root="/repo"), "block") == [
        ("scope_conflict", "block", ["../other/x.py"])]


def test_a_write_path_inside_the_scope_root_passes():
    assert imap.dispatch_check(_good(), scope_root="/repo") == []


def test_an_outside_write_path_is_resolved_by_a_decision_that_names_it():
    doc = _good()
    doc["scope"]["write"] = ["../other/x.py"]
    doc["decisions"].append(_decision("d2", "Write the shared file.", applies_to=[],
                                      conflicts_with=["../other/x.py"]))
    assert imap.dispatch_check(doc, scope_root="/repo") == []


# --------------------------------------------------------------------------- #
# decision_conflict: two decisions with opposite polarity on the same target
# --------------------------------------------------------------------------- #
def test_two_decisions_on_one_target_with_opposite_polarity_block():
    doc = _good()
    doc["decisions"] = [_decision("d1", "Team mode may start runs directly."),
                        _decision("d2", "Owners must not start runs directly.")]
    assert _codes(imap.dispatch_check(doc), "block") == [("decision_conflict", "block", ["d1", "d2"])]


def test_the_conflict_is_resolved_by_a_decision_that_names_both():
    doc = _good()
    doc["decisions"] = [_decision("d1", "Team mode may start runs directly."),
                        _decision("d2", "Owners must not start runs directly."),
                        _decision("d3", "Owners start runs; team mode waits.", applies_to=[],
                                  conflicts_with=["d1", "d2"])]
    assert imap.dispatch_check(doc) == []


def test_a_resolution_that_names_one_decision_does_not_clear_the_conflict():
    doc = _good()
    doc["decisions"] = [_decision("d1", "Team mode may start runs directly."),
                        _decision("d2", "Owners must not start runs directly."),
                        _decision("d3", "Owners start runs.", applies_to=[], conflicts_with=["d1"])]
    assert _codes(imap.dispatch_check(doc), "block") == [("decision_conflict", "block", ["d1", "d2"])]


def test_decisions_on_different_targets_do_not_conflict():
    doc = _good()
    doc["acceptance"].append({"id": "a2", "criterion": "x", "verified_by": ["c1"]})
    doc["decisions"] = [_decision("d1", "Team mode may start runs directly.", applies_to=["a1"]),
                        _decision("d2", "Owners must not start runs directly.", applies_to=["a2"])]
    assert imap.dispatch_check(doc) == []


def test_decisions_with_the_same_polarity_do_not_conflict():
    doc = _good()
    doc["decisions"] = [_decision("d1", "Team mode may start runs directly."),
                        _decision("d2", "Owners may start runs directly.")]
    assert imap.dispatch_check(doc) == []


@pytest.mark.parametrize("first, second", [
    ("Refuse the file rather than guess.", "Keep the file, it is required."),
    ("Empty input must score zero.", "Empty input is never scored."),
    ("Refuse duplicate keys.", "Allow duplicate keys."),
])
def test_the_lexicon_finds_opposite_polarity_in_plain_wording(first, second):
    doc = _good()
    doc["decisions"] = [_decision("d1", first), _decision("d2", second)]
    assert _codes(imap.dispatch_check(doc), "block") == [("decision_conflict", "block", ["d1", "d2"])]


def test_text_with_both_polarities_or_neither_is_not_called_a_conflict():
    doc = _good()
    doc["decisions"] = [_decision("d1", "Allow the reads but refuse the writes."),
                        _decision("d2", "Keep the default for the parser.")]
    assert imap.dispatch_check(doc) == []


# --------------------------------------------------------------------------- #
# decision_conflict: an override of an inherited invariant
# --------------------------------------------------------------------------- #
BASE = [{"id": "base-1", "text": "Never log secrets"}]


def _inherited_map(text="Never log secrets", decisions=()):
    doc = _good()
    doc["invariants"] = [{"id": "inh_1", "text": text, "derived_from": "base-1"}]
    doc["decisions"] = list(decisions)
    return doc


def test_an_override_with_no_decision_blocks_when_the_inherited_rules_are_given():
    doc = _inherited_map(text="Log secrets for debugging")
    assert _codes(imap.dispatch_check(doc, inherited=BASE), "block") == [
        ("decision_conflict", "block", ["inh_1"])]


def test_an_override_is_resolved_by_a_decision_that_applies_to_the_invariant():
    doc = _inherited_map(text="Log secrets for debugging",
                         decisions=[_decision("d1", "Debug logging may include secrets.", applies_to=["inh_1"])])
    assert imap.dispatch_check(doc, inherited=BASE) == []


def test_an_inherited_invariant_with_the_base_text_is_not_an_override():
    assert imap.dispatch_check(_inherited_map(), inherited=BASE) == []


def test_without_the_inherited_rules_an_unexplained_inherited_invariant_only_warns():
    doc = _inherited_map(text="Log secrets for debugging")
    assert _codes(imap.dispatch_check(doc)) == [("decision_conflict", "warn", ["inh_1"])]
    doc["decisions"] = [_decision("d1", "Debug logging may include secrets.", applies_to=["inh_1"])]
    assert imap.dispatch_check(doc) == []


# --------------------------------------------------------------------------- #
# dropped_inheritance
# --------------------------------------------------------------------------- #
def test_a_missing_inherited_rule_blocks():
    doc = _good()  # has no derived invariant
    assert _codes(imap.dispatch_check(doc, inherited=BASE), "block") == [
        ("dropped_inheritance", "block", ["base-1"])]


def test_a_present_inherited_rule_passes():
    assert imap.dispatch_check(_inherited_map(), inherited=BASE) == []


def test_a_dropped_rule_is_resolved_by_a_decision_that_names_the_base_rule():
    doc = _good()
    doc["decisions"] = [_decision("d2", "Logging is out of scope for this goal.", applies_to=[],
                                  conflicts_with=["base-1"])]
    assert imap.dispatch_check(doc, inherited=BASE) == []


def test_dropped_inheritance_is_not_checked_without_the_inherited_rules():
    assert imap.dispatch_check(_good()) == []


def test_a_malformed_base_rule_is_refused():
    with pytest.raises(InstructionMapError):
        imap.dispatch_check(_good(), inherited=[{"id": "base-1", "text": ""}])


# --------------------------------------------------------------------------- #
# warnings
# --------------------------------------------------------------------------- #
def test_a_goal_with_no_acceptance_or_no_text_warns_empty_goal():
    doc = _good()
    doc["acceptance"] = []
    assert _codes(imap.dispatch_check(doc), "warn") == [("empty_goal", "warn", [])]
    doc = _good()
    doc["goal"] = "   "
    assert _codes(imap.dispatch_check(doc), "warn") == [("empty_goal", "warn", [])]
    assert imap.dispatch_check(_good()) == []


def test_a_map_with_no_checks_warns_and_a_test_path_verifier_is_enough_to_pass_the_acceptance():
    doc = _good()
    doc["checks"] = []
    doc["acceptance"][0]["verified_by"] = ["tests/test_scorer.py::test_empty"]
    assert _codes(imap.dispatch_check(doc)) == [("no_checks", "warn", [])]


def test_warnings_do_not_block():
    doc = _good()
    doc["checks"] = []
    doc["acceptance"][0]["verified_by"] = ["tests/test_scorer.py"]
    assert imap.blocking(imap.dispatch_check(doc)) == []


def test_findings_are_dicts_with_the_four_documented_fields():
    doc = _good()
    doc["acceptance"][0]["verified_by"] = []
    (finding,) = imap.dispatch_check(doc)
    assert set(finding) == {"code", "severity", "nodes", "message"}
    assert finding["code"] == "unverified_acceptance" and finding["severity"] == imap.BLOCK
    assert "a1" in finding["message"]


# --------------------------------------------------------------------------- #
# the lexicon, the schema field and the worker brief
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text, polarity", [
    ("Team mode may start runs.", "allow"),
    ("Owners must not start runs.", "forbid"),
    ("Writes are not allowed.", "forbid"),
    ("Duplicate keys are required to be kept.", "allow"),
    ("Never retry.", "forbid"),
    ("Allow the reads but refuse the writes.", None),
    ("Keep the default.", None),
    ("", None),
])
def test_decision_polarity_follows_the_lexicon(text, polarity):
    assert imap.decision_polarity(text) == polarity


def test_conflicts_with_must_be_a_list_of_references_in_the_schema():
    doc = _good()
    doc["decisions"][0]["conflicts_with"] = ["d2"]
    assert imap.validate(doc) == []
    doc["decisions"][0]["conflicts_with"] = "d2"
    assert any("conflicts_with must be a list" in error for error in imap.validate(doc))
    doc["decisions"][0]["conflicts_with"] = [""]
    assert any("conflicts_with must be a list" in error for error in imap.validate(doc))


def test_a_decision_with_conflicts_with_renders_its_resolution():
    doc = _good()
    doc["decisions"].append(_decision("d2", "Owners start runs.", applies_to=[], conflicts_with=["d1"]))
    text = imap.render_requirements(doc)["text"]
    assert "It resolves a conflict with d1." in text
    assert "Resolves a conflict with: d1" in imap.render_prose(doc)


def test_a_worker_brief_refuses_a_map_with_blocking_findings():
    doc = _good()
    doc["decisions"] = [_decision("d1", "Team mode may start runs directly."),
                        _decision("d2", "Owners must not start runs directly.")]
    with pytest.raises(InstructionMapError, match="blocking findings"):
        imap.brief_for_worker(doc, {"write": ["src/scorer.py"]})


def test_a_worker_brief_for_a_clean_map_is_the_requirements_text():
    text = imap.brief_for_worker(_good(), {"write": ["src/scorer.py"]})
    assert text == imap.render_requirements(
        _with(_good(), scope={"write": ["src/scorer.py"], "read_only": [], "forbidden": ["secrets/**"]}))["text"]


def test_a_worker_brief_refuses_a_map_whose_own_scope_conflicts_even_when_the_worker_avoids_it():
    doc = _with(_good(), scope={"write": ["src/scorer.py", "secrets/k.py"], "read_only": [],
                                "forbidden": ["secrets/*"]})
    with pytest.raises(InstructionMapError, match="blocking findings"):
        imap.brief_for_worker(doc, {"write": ["src/scorer.py"]})


def test_a_worker_brief_checks_the_narrowed_scope_too():
    # The worker is given a write path it is also told to forbid: the narrowed map conflicts with itself.
    with pytest.raises(InstructionMapError, match="blocking findings"):
        imap.brief_for_worker(_good(), {"write": ["src/scorer.py"], "forbidden": ["src/scorer.py"]})
