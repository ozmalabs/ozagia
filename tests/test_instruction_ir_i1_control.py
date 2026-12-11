"""Instruction-IR I1 control (2026-12-11): the prose_restated arm, format parity, proposal
compile validity, the compile audit and control scoring.

Offline. Rows are the fixture rows in tests/fixtures/instruction_ir_i1/. No model is called,
and the verifier is faked where scoring is checked, so nothing needs the network.
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest

from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1

FIXTURES = Path(__file__).parent / "fixtures" / "instruction_ir_i1"


@pytest.fixture
def rows() -> list[dict]:
    return json.loads((FIXTURES / "ifeval_rows.json").read_text(encoding="utf-8"))


def _map(acceptance: list[dict], checks: list[dict] | None = None) -> dict:
    return {"schema": ir.SCHEMA, "id": "t", "goal": "Do it.",
            "scope": {"write": ["a.py"], "read_only": [], "forbidden": []},
            "invariants": [], "decisions": [], "acceptance": acceptance,
            "checks": checks or [], "questions": [], "rationale": {}}


def _compile_rec(key: int, raw: str | None, error: str | None = None) -> dict:
    obj = json.loads(raw) if raw and error is None and raw.lstrip().startswith("{") else None
    recorded = ir.validate_map(obj) if isinstance(obj, dict) else None
    return {"arm": "ir_compiled", "key": key, "call": "compile", "error": error,
            "raw_response": raw or "", "map_schema_errors": recorded,
            "map_json_valid": obj is not None}


# --------------------------------------------------------------------------- #
# Control prompt builder and format parity
# --------------------------------------------------------------------------- #
def test_control_restates_the_gold_constraints_in_order(rows):
    for row in rows:
        msgs = i1.control_messages(row)
        assert [m["role"] for m in msgs] == ["system", "user"]
        assert msgs[0]["content"] == i1.GEN_TASK
        user = msgs[1]["content"]
        head, sep, tail = user.partition("\n\nRequirements:\n")
        assert sep and head == row["prompt"]
        assert tail.split("\n") == ["- " + g["criterion"] for g in i1.gold_constraints(row)]


def test_control_sends_no_map_json_and_no_primer(rows):
    for row in rows:
        msgs = i1.control_messages(row)
        text = "\n".join(m["content"] for m in msgs)
        assert ir.PRIMER_V01 not in text
        assert "## Instruction map" not in text
        assert "```json" not in msgs[1]["content"]


def test_format_parity_is_the_primer_block_and_nothing_else(rows):
    for row in rows:
        gold = i1.gold_map(row)
        ir_sys = i1.arm_messages("ir_gold", row, gold=gold)[0]["content"]
        ctl_sys = i1.arm_messages(i1.CONTROL_ARM, row)[0]["content"]
        assert ir_sys == ir.PRIMER_V01 + "\n\n" + ctl_sys
        assert i1.arm_messages("ir_compiled", row, compiled_text="{}")[0]["content"] == ir_sys


def test_parity_check_passes_on_every_fixture_row(rows):
    result = i1.control_parity(rows)
    assert result["passed"] and result["mismatches"] == []
    assert set(result["checks"].values()) == {len(rows)}
    assert result["ir_compiled_exact_constraint_texts"] is None


def test_parity_check_reports_a_control_that_reorders_its_constraints(rows, monkeypatch):
    real = i1.control_messages

    def reversed_list(row):
        msgs = real(row)
        head, sep, tail = msgs[1]["content"].partition("\n\nRequirements:\n")
        msgs[1]["content"] = head + sep + "\n".join(reversed(tail.split("\n")))
        return msgs

    monkeypatch.setattr(i1, "control_messages", reversed_list)
    result = i1.control_parity(rows)
    # A reversal changes the order only where the texts are not a palindrome.
    changed = [r for r in rows
               if list(reversed([g["criterion"] for g in i1.gold_constraints(r)]))
               != [g["criterion"] for g in i1.gold_constraints(r)]]
    assert changed and not result["passed"]
    assert all("constraint_text_and_order" in m["failed"] for m in result["mismatches"])
    assert len(result["mismatches"]) == len(changed)


def test_parity_check_counts_exact_compiled_texts_when_given(rows):
    # Every constraint text distinct and at least two, so each can match at most once.
    row = next(r for r in rows
               if len({g["criterion"] for g in i1.gold_constraints(r)})
               == len(r["instruction_id_list"]) >= 2)
    gold_texts = [g["criterion"] for g in i1.gold_constraints(row)]
    result = i1.control_parity([row], {row["key"]: gold_texts[:1]})
    assert result["gold_constraints"] == len(gold_texts)
    assert result["ir_compiled_exact_constraint_texts"] == 1
    assert result["passed"]


def test_control_runs_one_sequential_call_per_prompt(rows, tmp_path):
    summary = i1.run_generation(rows, [i1.CONTROL_ARM], i1.DryModel(),
                                out_dir=tmp_path / "control", backoff_s=0.0)["summary"]
    assert summary["stopped"] is None and summary["limits"]["calls_used"] == len(rows)
    records = json.loads((tmp_path / "control" / "records.json").read_text(encoding="utf-8"))
    assert {(r["arm"], r["call"]) for r in records} == {(i1.CONTROL_ARM, "generate")}
    logged = [json.loads(line) for line in
              (tmp_path / "control" / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [entry["messages"][0]["content"] for entry in logged] == [i1.GEN_TASK] * len(rows)


def test_cli_accepts_the_control_arm_and_no_other_name():
    args = i1.build_parser().parse_args(["run", "--arms", "prose_restated", "--out", "x"])
    assert args.arms == ["prose_restated"]
    with pytest.raises(SystemExit):
        i1.build_parser().parse_args(["run", "--arms", "prose_unknown", "--out", "x"])


# --------------------------------------------------------------------------- #
# Control scoring: the arm order gives (earlier, later) comparisons
# --------------------------------------------------------------------------- #
class _AllPass:
    name = "fake verifier"

    def check_row(self, row, response):
        n = len(row["instruction_id_list"])
        return {"strict": [True] * n, "loose": [True] * n}


def test_scoring_pairs_the_control_with_each_arm_in_the_documented_order(rows):
    records = []
    for row in rows:
        for arm in i1.CONTROL_ARM_ORDER:
            records.append({"arm": arm, "key": row["key"], "call": "generate", "error": None,
                            "raw_response": "text", "prompt_tokens": 1,
                            "completion_tokens": 1, "latency_s": 0.1})
    rows_by_key = {r["key"]: r for r in rows}
    score = i1.score_records(records, rows_by_key, _AllPass())
    pairs = {(c["a"], c["b"]) for c in score["comparisons"]}
    assert ("prose", i1.CONTROL_ARM) in pairs            # restatement effect
    assert (i1.CONTROL_ARM, "ir_gold") in pairs          # format effect
    assert (i1.CONTROL_ARM, "ir_compiled") in pairs      # compiled vs control
    assert all(c["prompt_strict"]["diff"] == 0.0 for c in score["comparisons"])


# --------------------------------------------------------------------------- #
# Proposal compile validity (no model call)
# --------------------------------------------------------------------------- #
def test_compile_validity_reports_strict_and_proposal_separately():
    complete = _map([{"id": "a1", "criterion": "a.py works.", "verified_by": ["c1"]}],
                    checks=[{"id": "c1", "command": "pytest -q"}])
    unverified = _map([{"id": "a1", "criterion": "a.py works.", "verified_by": []}])
    text_key = _map([{"id": "a1", "text": "a.py works.", "verified_by": []}])
    records = [
        _compile_rec(1, json.dumps(complete)),
        _compile_rec(2, json.dumps(unverified)),
        _compile_rec(3, json.dumps(text_key)),
        _compile_rec(4, "not json"),
        _compile_rec(5, None, error="timeout"),
    ]
    out = i1.compile_validity(records)
    assert out["prompts"] == 5
    assert out["json_valid"] == 3
    assert out["strict_valid"] == 1
    assert out["proposal_valid"] == 2
    # The text-keyed map also has an acceptance node with no verifier.
    assert out["incomplete_acceptance_nodes"] == 2
    assert out["maps_with_incomplete_nodes"] == 2
    assert out["strict_matches_recorded"] == 5
    assert out["strict_error_kinds"]["acceptance[i] needs at least one verifier"] == 2
    assert "acceptance[i] needs at least one verifier" not in out["proposal_error_kinds"]


def test_gold_maps_are_still_strict_about_verifiers(rows):
    gold = i1.gold_map(rows[0])
    assert ir.validate_map(gold) == []
    gold["acceptance"][0]["verified_by"] = []
    assert ir.validate_map(gold) == ["acceptance[0] needs at least one verifier"]


# --------------------------------------------------------------------------- #
# Compile audit: seeded sample, sheet labels, arithmetic
# --------------------------------------------------------------------------- #
def test_audit_sample_is_seeded_sized_and_drawn_from_compiles():
    records = [_compile_rec(k, "{}") for k in range(1, 101)]
    keys = i1.audit_keys(records)
    assert keys == i1.audit_keys(records)
    assert len(keys) == i1.AUDIT_SIZE and set(keys) <= set(range(1, 101))
    assert keys == sorted(random.Random(i1.AUDIT_SEED).sample(list(range(1, 101)), i1.AUDIT_SIZE))


def test_audit_sheet_labels_follow_the_compiled_text_order(rows):
    row = rows[0]
    obj = _map([{"id": "a1", "criterion": "First.", "verified_by": ["c1"]},
                {"id": "a2", "criterion": "Second.", "verified_by": ["c1"]}],
               checks=[{"id": "c1", "command": "pytest -q"}])
    obj["invariants"] = [{"id": "i1", "text": "Invariant."}]
    records = [_compile_rec(row["key"], json.dumps(obj))]
    sheet = i1.audit_sheet(records, {row["key"]: row}, [row["key"]])
    labels = [(int(m.group(1)), m.group(2))
              for m in (re.match(r"^- c(\d+): \[[^\]]*\] (.*)$", ln) for ln in sheet.splitlines())
              if m]
    assert [text for _, text in sorted(labels)] == i1.compiled_texts(obj)


def _audit_fixture(rows):
    row = next(r for r in rows if len(r["instruction_id_list"]) >= 2)
    gold = [g["criterion"] for g in i1.gold_constraints(row)]
    obj = _map([{"id": "a1", "criterion": gold[0], "verified_by": ["c1"]},
                {"id": "a2", "criterion": "Something else entirely.", "verified_by": ["c1"]}],
               checks=[{"id": "c1", "command": "pytest -q"}])
    return row, gold, [_compile_rec(row["key"], json.dumps(obj))]


def test_audit_score_counts_classes_and_pairs_the_lexical_score(rows):
    row, gold, records = _audit_fixture(rows)
    classes = {str(row["key"]): [
        {"gold": g, "class": "captured" if g == 1 else "missed",
         "compiled": 1 if g == 1 else None, "note": ""} for g in range(1, len(gold) + 1)]}
    out = i1.audit_score(classes, records, {row["key"]: row}, [row["key"]])
    assert out["gold_constraints"] == len(gold)
    assert out["counts"]["captured"] == 1 and out["counts"]["missed"] == len(gold) - 1
    assert out["audited_recall"] == pytest.approx(1 / len(gold))
    assert out["lexical_recall_same_prompts"] == pytest.approx(1 / len(gold))
    assert out["cross_tab"]["audit_recalled_lexical_matched"] == 1


def test_audit_score_refuses_incomplete_or_inconsistent_classifications(rows):
    row, gold, records = _audit_fixture(rows)
    rows_by_key = {row["key"]: row}
    full = [{"gold": g, "class": "missed", "compiled": None, "note": ""}
            for g in range(1, len(gold) + 1)]
    with pytest.raises(ValueError, match="cover"):
        i1.audit_score({str(row["key"]): full[:-1]}, records, rows_by_key, [row["key"]])
    bad_missed = [dict(e) for e in full]
    bad_missed[0] = {"gold": 1, "class": "missed", "compiled": 1, "note": ""}
    with pytest.raises(ValueError, match="no compiled index"):
        i1.audit_score({str(row["key"]): bad_missed}, records, rows_by_key, [row["key"]])
    out_of_range = [dict(e) for e in full]
    out_of_range[0] = {"gold": 1, "class": "captured", "compiled": 9, "note": ""}
    with pytest.raises(ValueError, match="out of range"):
        i1.audit_score({str(row["key"]): out_of_range}, records, rows_by_key, [row["key"]])
    with pytest.raises(ValueError, match="unknown class"):
        i1.audit_score({str(row["key"]): [dict(full[0], **{"class": "guessed"})] + full[1:]},
                       records, rows_by_key, [row["key"]])
