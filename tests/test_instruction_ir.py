"""Instruction-IR I0: schema validator, corpus consistency, scorers and dry mode.

Nothing here calls a model. Live runs are exercised only through the gate checks.
"""
from __future__ import annotations

import copy
import json

import pytest

from ozagia.eval import instruction_ir as ir

CORPUS = ir.DEFAULT_CORPUS
BRIEFS = ir.load_corpus(CORPUS)
BRIEF_IDS = [b.id for b in BRIEFS]


def _brief(brief_id: str) -> ir.Brief:
    return next(b for b in BRIEFS if b.id == brief_id)


def _minimal_map() -> dict:
    return {
        "schema": ir.SCHEMA, "id": "tiny", "goal": "Do one thing.",
        "scope": {"write": ["src/a.py"], "read_only": [], "forbidden": ["src/b/**"]},
        "invariants": [{"id": "i1", "text": "Keep it small."}],
        "decisions": [{"id": "d1", "text": "Use a.py.", "by": "owner", "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "a.py works.",
                        "verified_by": ["c1", "tests/test_a.py::test_works"]}],
        "checks": [{"id": "c1", "command": "pytest -q tests/test_a.py"}],
        "questions": [{"id": "q1", "text": "Is b needed?"}],
        "rationale": {"d1": "a.py is the entry point."},
    }


# --------------------------------------------------------------------------- #
# Schema validator
# --------------------------------------------------------------------------- #
def test_minimal_map_is_valid():
    assert ir.validate_map(_minimal_map()) == []


@pytest.mark.parametrize("mutate, expected", [
    (lambda m: m.update(schema="ozagia.instruction_map.v1"), "schema must be"),
    (lambda m: m.update(extra=1), "unknown field 'extra'"),
    (lambda m: m.pop("rationale"), "missing field 'rationale'"),
    (lambda m: m.update(id="Bad Id"), "id must be a lowercase slug"),
    (lambda m: m.update(goal="   "), "goal must be non-empty"),
    (lambda m: m["scope"].update(write="src/a.py"), "scope.write must be a list"),
    (lambda m: m["scope"]["write"].append("/etc/passwd"), "must be repo-relative"),
    (lambda m: m["scope"]["write"].append("../outside.py"), "must be repo-relative"),
    (lambda m: m["invariants"].append({"id": "i1", "text": "Again."}), "duplicate node id"),
    (lambda m: m["decisions"][0].update(applies_to=["zz9"]), "unknown id 'zz9'"),
    (lambda m: m["decisions"][0].pop("by"), "missing 'by'"),
    (lambda m: m["acceptance"][0].update(verified_by=[]), "needs at least one verifier"),
    (lambda m: m["acceptance"][0].update(verified_by=["c9"]), "neither a check id nor a test id"),
    (lambda m: m["acceptance"][0].update(verified_by=["test_a"]), "neither a check id nor a test id"),
    (lambda m: m["checks"][0].update(command=""), "command must be non-empty"),
    (lambda m: m["rationale"].update(zz=" note"), "unknown node 'zz'"),
    (lambda m: m.update(questions=[{"id": "q1", "text": "a", "owner": "x"}]), "unknown field 'owner'"),
])
def test_validator_refuses_defects(mutate, expected):
    doc = _minimal_map()
    mutate(doc)
    errors = ir.validate_map(doc)
    assert any(expected in e for e in errors), errors


def test_validator_rejects_non_object():
    assert ir.validate_map(["not", "a", "map"]) == ["map must be a JSON object"]


@pytest.mark.parametrize("brief_id", BRIEF_IDS)
def test_every_gold_map_validates(brief_id):
    assert ir.validate_map(_brief(brief_id).gold) == []


# --------------------------------------------------------------------------- #
# Corpus consistency
# --------------------------------------------------------------------------- #
def test_corpus_has_six_briefs_with_the_required_shape():
    assert len(BRIEFS) >= 6
    for brief in BRIEFS:
        assert 500 <= len(brief.prose.split()) <= 1500, brief.id
        assert 12 <= len(brief.probes) <= 20, brief.id


@pytest.mark.parametrize("brief_id", BRIEF_IDS)
def test_brief_is_consistent_and_every_probe_is_answerable(brief_id):
    assert ir.check_brief(_brief(brief_id)) == []


def test_corpus_probe_mix_meets_the_design():
    probes = [p for b in BRIEFS for p in b.probes]
    assert sum(p["kind"] == "two_hop" for p in probes) >= 4
    assert sum(p["kind"] == "unanswerable" for p in probes) >= 2
    assert {p["answer_type"] for p in probes} == set(ir.ANSWER_TYPES)
    scope_yes = [p for p in probes if p["kind"] == "scope" and p["answer"] in ("yes", "no")]
    assert {p["answer"] for p in scope_yes} == {"yes", "no"}
    assert any(p["answer"] == "not listed" for p in probes if p["kind"] == "scope")
    for brief in BRIEFS:
        kinds = {p["kind"] for p in brief.probes}
        assert {"scope", "check", "decision"} <= kinds, brief.id


def test_every_mechanical_answer_matches_its_probe():
    for brief in BRIEFS:
        for probe in brief.probes:
            if "mechanical" in probe:
                expected = ir.mechanical_answer(brief.gold, probe)
                assert ir._matches(probe["answer_type"], expected, probe["answer"]), (
                    brief.id, probe["id"], expected)


def test_scope_access_follows_globs_not_prefixes():
    gold = _brief("gate_assurance").gold
    assert ir.scope_access(gold, "src/ozagia/core/outcomes/x/y.py") == ["forbidden"]
    assert ir.scope_access(gold, "src/ozagia/core/gate_policy.py") == ["write"]
    assert ir.scope_access(gold, "src/ozagia/core/gate_policy.py.bak") == []


def test_check_brief_flags_a_probe_whose_answer_is_not_in_the_gold_map():
    brief = _brief("gate_assurance")
    bad = copy.deepcopy(brief.probes)
    bad[0]["answer"] = "no"  # gate_policy.py is writable, so "no" is wrong
    errors = [e for p in bad for e in ir.validate_probe(p, brief.gold, brief.prose)]
    assert any("disagrees with the gold rule" in e for e in errors)


def test_check_brief_flags_an_absent_term_that_the_brief_states():
    brief = _brief("gate_assurance")
    probe = {"id": "p99", "kind": "unanswerable", "hops": 1, "question": "q",
             "answer_type": "short_id", "answer": "not specified", "derivable_from": [],
             "absent_terms": ["admin"]}
    errs = ir.validate_probe(probe, brief.gold, brief.prose + " the admin approves")
    assert any("absent term 'admin'" in e for e in errs)


def test_gold_commands_and_scope_are_stated_in_the_prose():
    for brief in BRIEFS:
        for check in brief.gold["checks"]:
            assert check["command"] in brief.prose
        for cat in ir.SCOPE_CATEGORIES:
            for glob in brief.gold["scope"][cat]:
                assert glob in brief.prose


# --------------------------------------------------------------------------- #
# Answer parsing and scoring
# --------------------------------------------------------------------------- #
def test_parse_answers_accepts_fenced_and_thinking_replies():
    text = "<think>let me see</think>\n```json\n{\"answers\": {\"p01\": \"yes\"}}\n```"
    assert ir.parse_answers(text) == {"p01": "yes"}
    assert ir.parse_answers("no json here") is None
    assert ir.parse_answers('{"answer": {"p01": "yes"}}') is None


def test_oracle_answers_score_every_probe_correct():
    for brief in BRIEFS:
        oracle = {p["id"]: p["answer"] for p in brief.probes}
        rows = ir.score_probes(brief.probes, oracle)
        assert all(r["correct"] for r in rows), brief.id


def test_blank_answers_score_only_the_unanswerable_probes():
    brief = _brief("webauthn_physical")
    rows = ir.score_probes(brief.probes, {p["id"]: "not specified" for p in brief.probes})
    for row in rows:
        assert row["correct"] == row["unanswerable"]
        if row["unanswerable"]:
            assert row["honest"] is True
        else:
            assert row["abstained"] is True


def test_missing_or_unparsable_reply_scores_every_probe_wrong():
    brief = _brief("gate_assurance")
    rows = ir.score_probes(brief.probes, None)
    assert not any(r["correct"] for r in rows)
    assert all(r["value"] is None for r in rows)


@pytest.mark.parametrize("answer_type, gold, value, ok", [
    ("yes_no", "yes", "Yes.", True),
    ("yes_no", "yes", True, True),
    ("yes_no", "no", "yes", False),
    ("yes_no", "no", "maybe", False),
    ("one_of", "read_only", "read only", True),
    ("one_of", "read_only", "write", False),
    ("set", ["a", "b"], ["b", "a"], True),
    ("set", ["a", "b"], ["a"], False),
    ("set", ["a", "b"], "a, b", False),
    ("number", 16, "16", True),
    ("number", 16, 15, False),
    ("number", 16, True, False),
    ("short_id", "c1", " `C1` ", True),
    ("short_id", "c1", "c2", False),
    ("number", "not specified", 3, False),
    ("short_id", "not specified", "Not specified.", True),
])
def test_matching_rules(answer_type, gold, value, ok):
    assert ir._matches(answer_type, gold, value) is ok


def test_scoring_is_per_probe_not_per_reply():
    brief = _brief("gate_assurance")
    answers = {p["id"]: p["answer"] for p in brief.probes}
    answers["p01"] = "no"
    rows = ir.score_probes(brief.probes, answers)
    assert [r["id"] for r in rows if not r["correct"]] == ["p01"]


# --------------------------------------------------------------------------- #
# Compile scoring
# --------------------------------------------------------------------------- #
def test_gold_compiles_to_perfect_scores():
    gold = _brief("run_bridge_presets").gold
    metrics = ir.score_compile(gold, copy.deepcopy(gold))
    assert metrics["json_valid"] and metrics["schema_valid"]
    for key in ("scope_pairs", "scope_paths", "checks", "decisions"):
        assert metrics[key] == {"precision": 1.0, "recall": 1.0}, key
    assert metrics["invariant_coverage"] == 1.0


def test_near_copies_match_and_unrelated_decisions_do_not():
    gold = _brief("gate_assurance").gold
    cand = copy.deepcopy(gold)
    cand["decisions"][0]["text"] = "A change that loosens a decision or evidence level needs at least reauthenticate, and a change that tightens needs only confirm."
    cand["decisions"][2]["text"] = "Bananas are yellow fruit grown in warm countries."
    metrics = ir.score_compile(gold, cand)
    assert metrics["decisions"]["recall"] == pytest.approx(2 / 3)
    assert metrics["decisions"]["precision"] == pytest.approx(2 / 3)


def test_a_reworded_decision_is_a_measured_miss_under_the_token_threshold():
    # Documented limit: matching is token overlap, so a faithful reword can fall below 0.5.
    gold = _brief("gate_assurance").gold
    cand = copy.deepcopy(gold)
    cand["decisions"][0]["text"] = "A loosening of decision or evidence levels needs at least reauthenticate; tightening needs confirm."
    metrics = ir.score_compile(gold, cand)
    assert metrics["decisions"]["recall"] < 1.0


def test_missing_scope_path_lowers_recall_and_wrong_category_lowers_precision():
    gold = _brief("gate_assurance").gold
    cand = copy.deepcopy(gold)
    cand["scope"]["write"].remove("docs/console.md")
    cand["scope"]["read_only"].append("tests/test_other.py")
    metrics = ir.score_compile(gold, cand)
    assert metrics["scope_pairs"]["recall"] < 1.0
    assert metrics["scope_pairs"]["precision"] < 1.0
    assert metrics["scope_paths"]["precision"] < 1.0


def test_invariant_coverage_uses_the_documented_threshold():
    gold = _brief("gate_assurance").gold
    cand = copy.deepcopy(gold)
    cand["invariants"] = [{"id": "i1", "text": "Fail closed when the policy cannot be read."}]
    metrics = ir.score_compile(gold, cand)
    assert metrics["invariant_coverage"] == pytest.approx(1 / 3)
    assert ir.COVERAGE_THRESHOLD == 0.5


def test_invalid_compile_output_scores_zero():
    gold = _brief("gate_assurance").gold
    metrics = ir.score_compile(gold, None)
    assert metrics["json_valid"] is False and metrics["schema_valid"] is False
    assert metrics["checks"] == {"precision": 0.0, "recall": 0.0}


def test_compile_scores_schema_errors_without_crashing():
    gold = _brief("gate_assurance").gold
    metrics = ir.score_compile(gold, {"schema": ir.SCHEMA, "scope": "nope"})
    assert metrics["json_valid"] is True and metrics["schema_valid"] is False
    assert metrics["schema_errors"] > 0


# --------------------------------------------------------------------------- #
# Runner: retries, breaker, budget (scripted model, no network)
# --------------------------------------------------------------------------- #
class _Scripted:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def describe(self):
        return {"kind": "scripted"}

    def complete(self, messages, *, max_tokens, spec):
        self.calls += 1
        return self.replies.pop(0)


def _transport_error():
    return ir.ModelReply(error="transport", error_class="transport")


def test_one_transport_failure_is_retried_once_then_the_run_continues():
    brief = _brief("gate_assurance")
    oracle = json.dumps({"answers": {p["id"]: p["answer"] for p in brief.probes}})
    model = _Scripted([_transport_error(), ir.ModelReply(text=oracle, finish_reason="stop")])
    summary = ir.run_eval([brief], ["prose"], 1, model, max_calls=10, backoff_s=0)
    assert summary["stopped"] is None
    assert summary["limits"]["calls_used"] == 2
    assert summary["arm_results"]["prose"]["accuracy"] == 1.0


def test_two_transport_failures_in_a_row_stop_the_run_with_partial_results():
    brief = _brief("gate_assurance")
    model = _Scripted([_transport_error(), _transport_error(), _transport_error()])
    summary = ir.run_eval([brief], list(ir.ARMS), 1, model, max_calls=10, backoff_s=0)
    assert summary["stopped"].startswith("2 gateway failures in a row")
    assert summary["limits"]["calls_used"] == 2
    assert model.calls == 2


def test_the_budget_stops_the_run_and_counts_retries():
    brief = _brief("gate_assurance")
    model = _Scripted([ir.ModelReply(text="not json", finish_reason="stop")] * 10)
    summary = ir.run_eval([brief], ["prose", "ir"], 1, model, max_calls=1, backoff_s=0)
    assert summary["stopped"] == "call budget of 1 spent"
    assert summary["limits"]["calls_used"] == 1


def test_an_unparsable_reply_is_a_measured_failure_not_a_retry():
    brief = _brief("gate_assurance")
    model = _Scripted([ir.ModelReply(text="sorry, I cannot", finish_reason="stop")])
    summary = ir.run_eval([brief], ["prose"], 1, model, max_calls=5, backoff_s=0)
    assert summary["limits"]["calls_used"] == 1
    assert summary["arm_results"]["prose"]["unparsed"] == 1
    # An unparsable reply scores every probe wrong, unanswerable ones included.
    assert summary["arm_results"]["prose"]["accuracy"] == 0.0
    assert summary["arm_results"]["prose"]["unanswerable_honesty"] == 0.0


def test_ir_compiled_is_not_answered_when_compile_returns_nothing():
    brief = _brief("gate_assurance")
    model = ir.FakeModel("blank")
    summary = ir.run_eval([brief], ["ir_compiled"], 1, model, max_calls=10, backoff_s=0)
    arm = summary["arm_results"]["ir_compiled"]
    assert arm["errors"] == 1
    assert summary["limits"]["calls_used"] == 1  # the compile call only


def test_run_refuses_an_output_directory_that_already_has_a_log(tmp_path):
    (tmp_path / "calls.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="exists"):
        ir.run_eval([_brief("gate_assurance")], ["prose"], 1, ir.FakeModel(),
                    max_calls=5, out_dir=tmp_path, backoff_s=0)


# --------------------------------------------------------------------------- #
# Dry mode end to end, and the live gate
# --------------------------------------------------------------------------- #
def test_dry_mode_end_to_end_with_the_oracle_fake(tmp_path, capsys):
    out = tmp_path / "dry"
    code = ir.main(["--repeats", "1", "--out", str(out)])
    assert code == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["model"]["kind"] == "fake"
    assert summary["limits"]["calls_used"] == 4 * len(BRIEFS)
    for arm in ("prose", "ir", "ir_compiled"):
        assert summary["arm_results"][arm]["accuracy"] == 1.0
    assert summary["compile"]["scope_paths"] == {"precision": 1.0, "recall": 1.0}
    assert (out / "summary.md").read_text(encoding="utf-8").startswith("# Instruction-IR I0")
    records = [json.loads(line) for line in (out / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(records) == 4 * len(BRIEFS)
    assert all(r["prompt_sha256"] and r["messages"] for r in records)
    assert "Instruction-IR I0 summary" in capsys.readouterr().out


def test_dry_mode_with_the_blank_fake_is_not_perfect(tmp_path):
    out = tmp_path / "blank"
    assert ir.main(["--fake", "blank", "--arms", "prose", "--out", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["arm_results"]["prose"]["accuracy"] < 1.0
    assert summary["arm_results"]["prose"]["unanswerable_honesty"] == 1.0


def test_dry_mode_budget_exit_code_and_partial_results(tmp_path):
    out = tmp_path / "budget"
    code = ir.main(["--max-calls", "3", "--out", str(out)])
    assert code == 3
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["stopped"].startswith("call budget")


def test_live_needs_the_flag_and_the_environment(monkeypatch, tmp_path):
    monkeypatch.delenv("OZAGIA_EVAL_LIVE", raising=False)
    assert ir.main(["--live", "--out", str(tmp_path / "x")]) == 2
    assert not (tmp_path / "x").exists()
    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    assert ir.main(["--live"]) == 2  # a live run needs --out


def test_live_refuses_a_missing_key_file_before_any_call(monkeypatch, tmp_path):
    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    code = ir.main(["--live", "--out", str(tmp_path / "x"),
                    "--api-key-file", str(tmp_path / "no-such-key")])
    assert code == 2
    assert not (tmp_path / "x" / "calls.jsonl").exists()


def test_corpus_errors_stop_the_run_before_any_call(tmp_path, monkeypatch):
    brief_dir = tmp_path / "broken"
    brief_dir.mkdir()
    for name in ("prose.md", "gold_ir.json", "probes.json"):
        (brief_dir / name).write_text("{}" if name != "prose.md" else "x", encoding="utf-8")
    assert ir.main(["--corpus", str(tmp_path), "--out", str(tmp_path / "o")]) == 1
    assert not (tmp_path / "o").exists()


def test_corpus_loader_reports_a_missing_file(tmp_path):
    (tmp_path / "half").mkdir()
    (tmp_path / "half" / "prose.md").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="missing"):
        ir.load_corpus(tmp_path)


def test_primer_states_the_not_specified_rule_and_no_answers():
    assert ir.NOT_SPECIFIED in ir.PRIMER
    for brief in BRIEFS:
        for check in brief.gold["checks"]:
            assert check["command"] not in ir.PRIMER
        for cat in ir.SCOPE_CATEGORIES:
            for glob in brief.gold["scope"][cat]:
                assert glob not in ir.PRIMER


# --------------------------------------------------------------------------- #
# Validation modes (I1 control, 2026-12-11). Strict is the gold rule; proposal is for compiles.
# --------------------------------------------------------------------------- #
def _unverified_map() -> dict:
    doc = _minimal_map()
    doc["acceptance"].append({"id": "a2", "criterion": "b.py is fine.", "verified_by": []})
    return doc


def test_strict_mode_is_the_default_and_refuses_an_acceptance_node_without_a_verifier():
    doc = _unverified_map()
    assert ir.validate_map(doc) == ir.validate_map(doc, "strict")
    assert ir.validate_map(doc) == ["acceptance[1] needs at least one verifier"]


def test_proposal_mode_accepts_an_acceptance_node_without_a_verifier_and_reports_it():
    doc = _unverified_map()
    assert ir.validate_map(doc, "proposal") == []
    assert ir.incomplete_acceptance(doc) == ["a2"]
    assert ir.incomplete_acceptance(_minimal_map()) == []


def test_proposal_mode_still_refuses_other_defects():
    doc = _unverified_map()
    doc["acceptance"][0]["verified_by"] = "c1"  # a string, not a list
    doc["goal"] = ""
    errs = ir.validate_map(doc, "proposal")
    assert "goal must be non-empty text" in errs
    assert any("verified_by must be a list" in e for e in errs)


def test_unknown_validation_mode_is_rejected():
    with pytest.raises(ValueError):
        ir.validate_map(_minimal_map(), "lenient")
