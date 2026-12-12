"""Instruction-IR primer v0.2: primer registration, artifact_named, scoring, budget and sheets.

Offline only. The live compile path is never run here: the tests use a fake model, and the
gate tests stop before any key is read.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1
from ozagia.eval import instruction_ir_primer02 as p2

V01_SHA256 = "de294d1e093274f22b230f1ea93d2f0dd84a991066e4f9cd31e631635657bc64"
V0_SHA256 = "6c0490356720061f0468c7b6edf6abce66191f1620e395f4481233a536a86437"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Primer registration
# --------------------------------------------------------------------------- #
def test_v0_and_v01_are_unchanged_and_still_selectable():
    assert set(ir.PRIMERS) == {"v0", "v0.1", "v0.2"}
    assert _sha(ir.PRIMERS["v0"]) == V0_SHA256
    assert _sha(ir.PRIMERS["v0.1"]) == V01_SHA256


def test_v02_differs_from_v01_by_one_goal_sentence():
    import difflib

    diff = [line for line in difflib.ndiff(ir.PRIMER_V01.splitlines(), ir.PRIMER_V02.splitlines())
            if line[:1] in "+-"]
    assert [line[:1] for line in diff] == ["-", "+"]
    assert diff[0][2:] == "- goal: the outcome the work must reach."
    added = diff[1][2:]
    assert added.startswith("- goal: the outcome the work must reach. The goal must name the kind")
    assert "a liability waiver" in added and "a JSON object" in added and "a Python module" in added


def test_compile_messages_with_v01_equal_the_i1_compile_call():
    prose = "Write a limerick about tides. Use no commas."
    row = {"prompt": prose}
    assert p2.compile_messages(prose, ir.PRIMER_V01) == i1.compile_messages(row)


def test_compile_messages_with_v02_carry_the_new_goal_sentence():
    messages = p2.compile_messages("Draft a lease.", ir.PRIMER_V02)
    assert messages[0]["role"] == "system" and ir.PRIMER_V02 in messages[0]["content"]
    assert messages[1]["content"].endswith("Draft a lease.")


# --------------------------------------------------------------------------- #
# artifact_nouns and artifact_named
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("prose, nouns", [
    ("Draft a liability waiver for the gym.", {"waiver"}),
    ("Write a Python module that parses CSV files.", {"module"}),
    ("Write a 300+ word summary of the report.", {"summary"}),
    ("Write a short, funny poem about cats.", {"poem"}),
    ("Write exactly 3 paragraphs about the sea.", {"paragraph"}),
    ("Give a JSON object with keys a and b.", {"object"}),
    ("Write a rap song, then a haiku.", {"song"}),
    ("Write an article named How to rest.", {"article"}),
    ("Write a title wrapped in double quotes.", {"title"}),
    ("Create a table to compare three plans.", {"table"}),
    ("Write a policies summary.", {"summary"}),
])
def test_artifact_nouns_from_produce_verbs(prose, nouns):
    assert set(p2.artifact_nouns(prose)) == nouns


@pytest.mark.parametrize("prose", [
    "What is the capital of France?",
    "Write in lowercase letters.",
    "Make sure the answer is short.",
    "",
])
def test_no_output_kind_means_no_artifact_nouns(prose):
    assert p2.artifact_nouns(prose) == frozenset()


def test_artifact_named_reads_the_goal_text():
    prose = "Draft a liability waiver for the gym."
    assert p2.artifact_named({"goal": "Draft a liability waiver for the gym's visitors."}, prose) is True
    assert p2.artifact_named({"goal": "Waivers for gym visitors."}, prose) is True  # stemmed
    assert p2.artifact_named({"goal": "Record the terms of use for the gym."}, prose) is False


def test_artifact_named_is_none_when_the_prose_names_no_output():
    assert p2.artifact_named({"goal": "Answer the question."}, "What is 2 + 2?") is None


def test_artifact_named_is_false_without_a_goal_when_the_prose_names_one():
    assert p2.artifact_named({"checks": []}, "Draft a liability waiver.") is False
    assert p2.artifact_named(None, "Draft a liability waiver.") is False


def test_stem_handles_plurals():
    assert p2._stem("policies") == "policy"
    assert p2._stem("essays") == "essay"
    assert p2._stem("class") == "class"


# --------------------------------------------------------------------------- #
# Invented checks and the paired bootstrap
# --------------------------------------------------------------------------- #
def test_invented_checks_in_ifeval_are_commands_outside_the_ifeval_ids():
    allowed = p2._allowed_checks("ifeval")
    obj = {"checks": [{"id": "c1", "command": "ifeval:keywords:existence"},
                      {"id": "c2", "command": "pytest -q"},
                      {"id": "c3", "command": None}]}
    assert p2.invented_checks(obj, allowed) == ["pytest -q", None]


def test_infobench_has_no_vocabulary_so_its_checks_are_not_scored():
    assert p2.invented_checks({"checks": [{"command": "pytest -q"}]}, p2._allowed_checks("infobench")) is None


def test_ratio_bootstrap_identical_arms_give_zero_and_a_shift_is_found():
    same = [(1, 2, 1, 2)] * 5
    res = p2.ratio_bootstrap(same, resamples=200)
    assert res["diff"] == 0.0 and res["lo"] == 0.0 and res["hi"] == 0.0
    shifted = [(0, 2, 2, 2)] * 6
    res = p2.ratio_bootstrap(shifted, resamples=200)
    assert res["diff"] == pytest.approx(1.0) and res["lo"] == pytest.approx(1.0)


def test_ratio_bootstrap_is_deterministic_for_a_seed():
    clusters = [(i % 3, 3, (i + 1) % 3, 3) for i in range(20)]
    assert p2.ratio_bootstrap(clusters, resamples=300) == p2.ratio_bootstrap(clusters, resamples=300)


def test_bootstrap_settings_are_the_stated_ones():
    assert p2.BOOTSTRAP_RESAMPLES == 10000
    assert p2.BOOTSTRAP_LEVEL == 0.95


# --------------------------------------------------------------------------- #
# The v0.1 baseline is re-scored from the saved records and matches the reports
# --------------------------------------------------------------------------- #
def test_v01_rescore_reproduces_the_saved_ifeval_and_infobench_numbers():
    base = p2.load_base_records("ifeval") + p2.load_base_records("infobench")
    for corpus, expected in (
            ("ifeval", {"gold": 157, "matched": 67, "compiled_texts": 606, "strict_valid": 13,
                        "proposal_valid": 83}),
            ("infobench", {"gold": 638, "matched": 232, "compiled_texts": 880, "strict_valid": 15,
                           "proposal_valid": 69})):
        rows = [p2.item_scores(it, {r["id"]: r for r in base if r["corpus"] == corpus}[it.id])
                for it in p2.load_items(corpus)]
        agg = p2.aggregate(rows)
        assert {k: agg[k] for k in expected} == expected, corpus


def test_items_match_the_saved_manifests():
    assert [it.key for it in p2.load_items("ifeval")] == sorted(
        json.loads((p2.I1_DIR / "manifest.json").read_text())["keys"])
    assert len(p2.load_items("infobench")) == 100


# --------------------------------------------------------------------------- #
# Compile runs: budget, stop rules and logging (fake model only)
# --------------------------------------------------------------------------- #
class FakeModel:
    """Returns one map per call, or an error from ``fail_on`` onward."""

    def __init__(self, fail_on: int | None = None) -> None:
        self.calls = 0
        self.fail_on = fail_on

    def describe(self) -> dict[str, Any]:
        return {"kind": "fake"}

    def complete(self, messages, *, max_tokens, spec):
        self.calls += 1
        if self.fail_on is not None and self.calls >= self.fail_on:
            return ir.ModelReply(text="", error="HTTP 503", error_class="http")
        goal = "Draft a liability waiver for item %d." % self.calls
        return ir.ModelReply(text=json.dumps({"schema": ir.SCHEMA, "id": "t", "goal": goal}),
                             finish_reason="stop", prompt_tokens=5, completion_tokens=7,
                             latency_s=0.0)


def _items(n: int) -> list[p2.Item]:
    return [p2.Item("infobench", f"row{i}", f"Draft a liability waiver {i}.", {"id": f"row{i}"})
            for i in range(n)]


def test_run_compile_logs_each_call_and_keeps_the_records(tmp_path: Path):
    summary = p2.run_compile(tmp_path / "out", _items(3), primer_id="v0.2", model=FakeModel(),
                             max_calls=3, backoff_s=0.0)
    assert summary["records"] == 3 and summary["calls_used"] == 3 and summary["stopped"] is None
    assert summary["primer_sha256"] == _sha(ir.PRIMER_V02)
    log = (tmp_path / "out" / "calls.jsonl").read_text().splitlines()
    assert len(log) == 3
    records = json.loads((tmp_path / "out" / "records.json").read_text())
    assert all(r["call"] == "compile" and r["primer"] == "v0.2" for r in records)
    assert p2.artifact_named(ir.extract_json(records[0]["raw_response"]), "Draft a liability waiver 0.") is True


def test_run_compile_stops_at_the_first_error_reply(tmp_path: Path):
    summary = p2.run_compile(tmp_path / "out", _items(4), primer_id="v0.2",
                             model=FakeModel(fail_on=2), max_calls=4, backoff_s=0.0)
    assert summary["records"] == 2
    assert summary["stopped"] and "compile error" in summary["stopped"]


def test_run_compile_refuses_an_existing_log_and_an_over_cap_budget(tmp_path: Path):
    out = tmp_path / "out"
    p2.run_compile(out, _items(1), primer_id="v0.1", model=FakeModel(), max_calls=1, backoff_s=0.0)
    with pytest.raises(ValueError, match="exists"):
        p2.run_compile(out, _items(1), primer_id="v0.1", model=FakeModel(), max_calls=1, backoff_s=0.0)
    with pytest.raises(ValueError, match="max_calls"):
        p2.run_compile(tmp_path / "big", _items(1), primer_id="v0.2", model=FakeModel(),
                       max_calls=p2.COMPILE_CAP + 1, backoff_s=0.0)


def test_planned_compile_calls_fit_the_owner_cap():
    planned = p2.CALLS_PER_CORPUS * len(p2.CORPORA)
    assert planned == 200 and planned <= p2.COMPILE_CAP


def test_live_path_needs_the_gate_and_only_the_owner_gateway(monkeypatch):
    monkeypatch.delenv("OZAGIA_EVAL_LIVE", raising=False)
    assert p2.live_gate(True) is not None
    assert p2.live_gate(False) is None
    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    assert p2.live_gate(True) is None
    with pytest.raises(ValueError, match="gateway"):
        p2.live_model("unused", "https://example.invalid/v1", ir.DEFAULT_MODEL, 1.0)
    with pytest.raises(ValueError, match="model"):
        p2.live_model("unused", ir.DEFAULT_BASE_URL, "other-model", 1.0)


# --------------------------------------------------------------------------- #
# Audit sheets: same items as the earlier audits, no labels and no lexical matches
# --------------------------------------------------------------------------- #
def _v01_as_new(corpus: str) -> list[dict[str, Any]]:
    """The saved v0.1 compile records in the shape the sheet builder reads."""
    return [r for r in p2.load_base_records(corpus)]


def test_audit_sheets_use_the_saved_items_and_show_no_matches(tmp_path: Path):
    new = _v01_as_new("ifeval") + _v01_as_new("infobench")
    out = p2.audit_sheets(new, tmp_path)
    assert out["ifeval"]["items"] == 20 and out["infobench"]["items"] == 25
    ifeval = (tmp_path / "ifeval" / "audit_sheet.md").read_text(encoding="utf-8")
    infobench = (tmp_path / "infobench" / "audit_sheet.md").read_text(encoding="utf-8")
    for sheet in (ifeval, infobench):
        low = sheet.lower()
        assert "lexical" not in low and "jaccard" not in low and "matched" not in low
    assert ifeval.count("## prompt ") == 20
    assert infobench.count("\n## ") == 25


def test_audit_sheets_refuse_records_that_do_not_reproduce_the_saved_draw(tmp_path: Path):
    new = [r for r in _v01_as_new("ifeval") if r["key"] != p2.load_items("ifeval")[0].key]
    new = [dict(r, call="compile") for r in new]
    # Dropping one prompt changes the seeded draw over the remaining keys.
    with pytest.raises((ValueError, KeyError)):
        p2.audit_sheets(new + _v01_as_new("infobench"), tmp_path)
