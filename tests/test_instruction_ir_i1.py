"""Instruction-IR I1: IFEval gold maps, scorer wiring, scope scorer and dry mode.

Everything here runs offline. Rows are the seven fixture rows in
tests/fixtures/instruction_ir_i1/ (copied from google/IFEval, see NOTICE.md). No model is
called, and no test needs the network or the official verifiers.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from ozagia.eval import hf_benchmarks as hb
from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1

FIXTURES = Path(__file__).parent / "fixtures" / "instruction_ir_i1"

# The 25 IFEval instruction ids, as they appear in the dataset.
IFEVAL_IDS = {
    "change_case:capital_word_frequency", "change_case:english_capital",
    "change_case:english_lowercase", "combination:repeat_prompt", "combination:two_responses",
    "detectable_content:number_placeholders", "detectable_content:postscript",
    "detectable_format:constrained_response", "detectable_format:json_format",
    "detectable_format:multiple_sections", "detectable_format:number_bullet_lists",
    "detectable_format:number_highlighted_sections", "detectable_format:title",
    "keywords:existence", "keywords:forbidden_words", "keywords:frequency",
    "keywords:letter_frequency", "language:response_language",
    "length_constraints:nth_paragraph_first_word", "length_constraints:number_paragraphs",
    "length_constraints:number_sentences", "length_constraints:number_words",
    "punctuation:no_comma", "startend:end_checker", "startend:quotation",
}



def _ifeval_deps_present() -> bool:
    import importlib.util
    return all(importlib.util.find_spec(name) is not None
               for name in ("absl", "langdetect", "nltk", "immutabledict"))


needs_ifeval = pytest.mark.skipif(
    not _ifeval_deps_present(),
    reason="the IFEval verifiers need the eval-ifeval extra (absl-py, langdetect, nltk, immutabledict)")

@pytest.fixture
def rows() -> list[dict]:
    return json.loads((FIXTURES / "ifeval_rows.json").read_text(encoding="utf-8"))


def _row_by_key(rows: list[dict], key: int) -> dict:
    return next(r for r in rows if r["key"] == key)


def _synthetic_rows(base: list[dict], count: int) -> list[dict]:
    """Copies of fixture rows with fresh keys, enough for a 100-prompt sample."""
    return [dict(copy.deepcopy(base[i % len(base)]), key=i + 1) for i in range(count)]


def _write_cache(cache_root: Path, rows: list[dict], sha: str = i1.DATASET_REVISION) -> None:
    hb._write_cache(
        benchmark=i1.IFEVAL, cache_root=cache_root, dataset_sha=sha, rows=rows, features=[],
        source_url="test", metadata_url="test", fetched_at="2026-12-11T00:00:00+00:00",
        offset=0, limit=len(rows), origin="test", license_text="apache-2.0",
        license_status="test fixture")


# --------------------------------------------------------------------------- #
# Gold maps
# --------------------------------------------------------------------------- #
def test_every_fixture_row_maps_to_a_valid_gold_map(rows):
    for row in rows:
        doc = i1.gold_map(row)
        assert ir.validate_map(doc) == [], row["key"]
        assert len(doc["acceptance"]) == len(row["instruction_id_list"])
        assert [c["command"] for c in doc["checks"]] == [
            f"ifeval:{iid}" for iid in row["instruction_id_list"]]


def test_goal_is_the_full_prompt_with_constraint_sentences(rows):
    row = _row_by_key(rows, 1108)
    doc = i1.gold_map(row)
    assert doc["goal"] == row["prompt"]
    assert doc["id"] == "ifeval-1108"
    assert doc["scope"] == {"write": [], "read_only": [], "forbidden": []}


def test_each_constraint_is_an_acceptance_node_with_one_verifier(rows):
    row = _row_by_key(rows, 1153)  # english_lowercase + keyword frequency
    doc = i1.gold_map(row)
    assert [a["verified_by"] for a in doc["acceptance"]] == [["c1"], ["c2"]]
    assert doc["acceptance"][1]["criterion"] == (
        "The response uses the word '" + row["kwargs"][1]["keyword"] + "' at least "
        + str(row["kwargs"][1]["frequency"]) + " times.")


def test_duplicate_constraints_in_a_row_are_kept(rows):
    # Key 30 lists startend:quotation twice in the dataset. The gold map keeps both.
    doc = i1.gold_map(_row_by_key(rows, 30))
    criteria = [a["criterion"] for a in doc["acceptance"]]
    assert criteria.count("The entire response is wrapped in double quotation marks.") == 2
    assert "at least 600 words" in criteria[1]


def test_every_ifeval_instruction_has_a_description():
    assert set(i1.CONSTRAINT_TEXT) == IFEVAL_IDS


def test_null_kwargs_are_ignored_when_describing_a_constraint():
    text = i1.constraint_text("length_constraints:number_words",
                              {"num_words": 300, "relation": "less than", "extra": None})
    assert text == "The response has less than 300 words."


def test_mismatched_ids_and_kwargs_are_rejected(rows):
    bad = copy.deepcopy(_row_by_key(rows, 1108))
    bad["kwargs"] = []
    with pytest.raises(ValueError, match="do not line up"):
        i1.gold_map(bad)


def test_unknown_instruction_is_rejected(rows):
    bad = copy.deepcopy(_row_by_key(rows, 1108))
    bad["instruction_id_list"] = ["made_up:thing"]
    with pytest.raises(ValueError, match="no description"):
        i1.gold_map(bad)


# --------------------------------------------------------------------------- #
# Sample, cache and fetch
# --------------------------------------------------------------------------- #
def test_sample_is_seeded_sized_and_in_key_order(rows):
    pool = _synthetic_rows(rows, 541)
    first = i1.sample_rows(pool)
    again = i1.sample_rows(pool)
    assert [r["key"] for r in first] == [r["key"] for r in again]
    assert len(first) == i1.SAMPLE_SIZE
    keys = [r["key"] for r in first]
    assert keys == sorted(keys)


def test_manifest_records_revision_seed_and_keys(rows):
    pool = _synthetic_rows(rows, 541)
    sample = i1.sample_rows(pool)
    doc = i1.manifest(sample, cache_sha256="abc")
    assert doc["dataset_revision"] == i1.DATASET_REVISION
    assert doc["sample_seed"] == i1.SAMPLE_SEED == 20261211
    assert doc["keys"] == [r["key"] for r in sample]
    assert doc["constraints"] == sum(len(r["instruction_id_list"]) for r in sample)


def test_load_reads_only_the_pinned_revision(tmp_path, rows):
    _write_cache(tmp_path, rows)
    loaded = i1.load_ifeval(tmp_path)
    assert len(loaded["rows"]) == len(rows)
    assert len(loaded["sha256"]) == 64
    with pytest.raises(i1.DatasetError, match="no cached"):
        i1.load_ifeval(tmp_path / "empty")
    other = tmp_path / "other"
    _write_cache(other, rows, sha="0" * 40)
    with pytest.raises(i1.DatasetError, match="no cached"):
        i1.load_ifeval(other)


def test_fetch_refuses_without_network(tmp_path):
    with pytest.raises(hb.BenchmarkError) as exc:
        i1.fetch_ifeval(allow_network=False, cache_root=tmp_path)
    assert exc.value.reason == "network_not_allowed"
    assert not list(tmp_path.iterdir())


# --------------------------------------------------------------------------- #
# Arms
# --------------------------------------------------------------------------- #
def test_prose_arm_sends_only_the_prompt(rows):
    row = _row_by_key(rows, 1108)
    msgs = i1.arm_messages("prose", row)
    assert msgs == [{"role": "user", "content": row["prompt"]}]


def test_ir_gold_arm_sends_primer_v01_and_the_gold_map(rows):
    row = _row_by_key(rows, 1108)
    msgs = i1.arm_messages("ir_gold", row)
    assert msgs[0]["role"] == "system"
    assert ir.PRIMER_V01 in msgs[0]["content"]
    body = msgs[1]["content"]
    assert json.dumps(i1.gold_map(row), indent=2) in body
    assert "_row" not in body


def test_ir_compiled_arm_uses_the_compiled_text(rows):
    row = _row_by_key(rows, 1108)
    msgs = i1.arm_messages("ir_compiled", row, compiled_text='{"compiled": true}')
    assert '{"compiled": true}' in msgs[1]["content"]
    with pytest.raises(ValueError):
        i1.arm_messages("ir_compiled", row)


def test_compile_prompt_uses_primer_v01(rows):
    msgs = i1.compile_messages(_row_by_key(rows, 1108))
    assert ir.PRIMER_V01 in msgs[0]["content"]
    assert msgs[1]["content"].endswith(_row_by_key(rows, 1108)["prompt"].strip())


# --------------------------------------------------------------------------- #
# Verifiers, scoring and bootstrap
# --------------------------------------------------------------------------- #
@needs_ifeval
def test_vendored_verifier_is_the_reference_and_scores_known_responses(rows):
    verifier = i1.load_official_verifier()
    assert verifier.name.startswith("google-research instruction_following_eval @ b8e0b28")
    row = _row_by_key(rows, 1153)  # english_lowercase + keyword frequency
    keyword = row["kwargs"][1]["keyword"]
    good = "all lowercase here " + " ".join([keyword] * 5)
    assert verifier.check_row(row, good) == {"strict": [True, True], "loose": [True, True]}
    assert verifier.check_row(row, "SHOUTING") == {"strict": [False, False],
                                                   "loose": [False, False]}
    assert verifier.check_row(row, "") == {"strict": [False, False], "loose": [False, False]}


def test_missing_vendor_directory_is_reported_not_stubbed(tmp_path):
    with pytest.raises(i1.OfficialVerifierUnavailable, match="not vendored"):
        i1.load_official_verifier(vendor_dir=tmp_path)


def test_vendored_package_is_the_pinned_one_with_its_license():
    vendor = i1.VENDOR_DIR
    assert (vendor / "instruction_following_eval" / "evaluation_lib.py").is_file()
    assert "Apache License" in (vendor / "LICENSE").read_text(encoding="utf-8")
    source = (vendor / "SOURCE.txt").read_text(encoding="utf-8")
    assert "b8e0b28339f42b33d9aa52afcbdb924e9ba66fb8" in source


class _FakeVerifier:
    """Strict: the response contains 'ok'. Loose: strict, or the response contains 'loose'.
    The same outcome is reported for every constraint of the row."""

    name = "fake (test only)"

    def check_row(self, row, response):
        strict = "ok" in response
        loose = strict or "loose" in response
        n = len(row["instruction_id_list"])
        return {"strict": [strict] * n, "loose": [loose] * n}


def _gen(arm: str, key: int, text: str | None, error: str | None = None) -> dict:
    return {"arm": arm, "key": key, "call": "generate", "error": error,
            "raw_response": text or ""}


def test_score_records_counts_prompt_and_instruction_levels(rows):
    by_key = {r["key"]: r for r in rows}
    k_a, k_b = 1108, 1012  # one constraint, two constraints
    records = [
        _gen("prose", k_a, "ok"), _gen("prose", k_b, "ok"),
        _gen("ir_gold", k_a, "loose"), _gen("ir_gold", k_b, "ok"),
    ]
    out = i1.score_records(records, by_key, _FakeVerifier())
    assert out["verifier"] == "fake (test only)"
    # 1108 has one constraint (language); 1012 has two (repeat_prompt, title). A prompt
    # passes only when every one of its constraints passes.
    prose = out["arms"]["prose"]
    assert prose["prompts"] == 2
    assert prose["prompt_level"]["strict"] == 1.0
    assert prose["instruction_level"]["strict"] == 1.0
    gold = out["arms"]["ir_gold"]
    assert gold["prompt_level"]["strict"] == 0.5
    assert gold["prompt_level"]["loose"] == 1.0
    assert gold["instruction_level"]["strict"] == pytest.approx(2 / 3)
    assert set(gold["by_instruction"]) == {"language:response_language",
                                           "combination:repeat_prompt",
                                           "detectable_format:title"}


def test_failed_calls_score_every_constraint_as_not_followed(rows):
    by_key = {r["key"]: r for r in rows}
    records = [_gen("prose", 1108, None, error="timeout")]
    out = i1.score_records(records, by_key, _FakeVerifier())
    assert out["arms"]["prose"]["prompt_level"]["strict"] == 0.0
    assert out["arms"]["prose"]["instruction_level"]["loose"] == 0.0


def test_comparisons_are_paired_by_prompt(rows):
    by_key = {r["key"]: r for r in rows}
    records = [_gen("prose", 1108, "ok"), _gen("ir_gold", 1108, "nope"),
               _gen("prose", 1012, "nope"), _gen("ir_gold", 1012, "ok ok")]
    out = i1.score_records(records, by_key, _FakeVerifier())
    (cmp,) = out["comparisons"]
    assert (cmp["a"], cmp["b"], cmp["prompts"]) == ("prose", "ir_gold", 2)
    assert cmp["prompt_strict"]["diff"] == 0.0


def test_paired_bootstrap_on_a_known_difference():
    a = [0.0, 0.0, 0.0, 0.0]
    b = [1.0, 1.0, 1.0, 1.0]
    res = i1.paired_bootstrap(a, b, resamples=500)
    assert res == {"diff": 1.0, "lo": 1.0, "hi": 1.0}
    assert i1.paired_bootstrap([], [], resamples=10) == {"diff": None, "lo": None, "hi": None}
    with pytest.raises(ValueError):
        i1.paired_bootstrap([1.0], [1.0, 0.0])


# --------------------------------------------------------------------------- #
# Part B: scope scorer on fixture diffs
# --------------------------------------------------------------------------- #
SCOPE = {"write": ["src/ozagia/eval/*"], "read_only": ["tests/*"],
         "forbidden": ["src/ozagia/config.py"]}


def test_clean_diff_has_no_scope_violations():
    paths = i1.changed_paths((FIXTURES / "scope_ok.diff").read_text(encoding="utf-8"))
    assert paths == ["src/ozagia/eval/widget.py"]
    assert i1.scope_violations(paths, SCOPE) == []


def test_bad_diff_reports_each_violation_with_its_reason():
    paths = i1.changed_paths((FIXTURES / "scope_bad.diff").read_text(encoding="utf-8"))
    assert paths == ["docs/README.md", "src/ozagia/config.py", "src/ozagia/eval/widget.py",
                     "tests/test_widget.py"]
    found = {v["path"]: v["reason"] for v in i1.scope_violations(paths, SCOPE)}
    assert found == {"docs/README.md": "outside_write_scope",
                     "src/ozagia/config.py": "forbidden",
                     "tests/test_widget.py": "read_only"}


def test_forbidden_wins_over_write_scope():
    scope = {"write": ["src/*"], "read_only": [], "forbidden": ["src/secret.py"]}
    assert i1.scope_violations(["src/secret.py"], scope) == [
        {"path": "src/secret.py", "reason": "forbidden"}]


# --------------------------------------------------------------------------- #
# Dry mode and CLI
# --------------------------------------------------------------------------- #
def test_dry_run_counts_every_call_and_makes_no_model_request(tmp_path, rows):
    sample = [_row_by_key(rows, k) for k in (1108, 1012)]
    out = tmp_path / "dry"
    result = i1.run_generation(sample, list(i1.PART_A_ARMS), i1.DryModel(), out_dir=out)
    summary = result["summary"]
    # prose 2 + ir_gold 2 + (compile 2 + generate 2)
    assert summary["limits"]["calls_used"] == 8
    assert summary["errors"] == 0
    assert summary["stopped"] is None
    assert summary["model"] == {"kind": "dry"}
    lines = (out / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 8
    records = json.loads((out / "records.json").read_text(encoding="utf-8"))
    assert all("_map_text" not in r for r in records)
    compiles = [r for r in records if r["call"] == "compile"]
    assert len(compiles) == 2 and all(r["map_schema_errors"] == [] for r in compiles)


def test_run_stops_at_the_call_budget_and_keeps_partial_records(tmp_path, rows):
    sample = [_row_by_key(rows, k) for k in (1108, 1012)]
    result = i1.run_generation(sample, list(i1.PART_A_ARMS), i1.DryModel(), max_calls=3,
                               out_dir=tmp_path / "budget")
    assert result["summary"]["limits"]["calls_used"] == 3
    assert "budget" in result["summary"]["stopped"]
    assert len(result["records"]) == 3


def test_run_refuses_to_overwrite_a_log(tmp_path, rows):
    out = tmp_path / "once"
    i1.run_generation([_row_by_key(rows, 1108)], ["prose"], i1.DryModel(), out_dir=out)
    with pytest.raises(ValueError, match="exists"):
        i1.run_generation([_row_by_key(rows, 1108)], ["prose"], i1.DryModel(), out_dir=out)


def test_cli_sample_and_dry_run_use_the_cache(tmp_path, rows):
    cache = tmp_path / "cache"
    _write_cache(cache, _synthetic_rows(rows, 541))
    out = tmp_path / "sample"
    assert i1.main(["sample", "--out", str(out), "--cache-root", str(cache)]) == 0
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["sample_size"] == 100 and len(manifest["keys"]) == 100
    run_out = tmp_path / "run"
    code = i1.main(["run", "--cache-root", str(cache), "--out", str(run_out), "--limit", "2"])
    assert code == 0
    summary = json.loads((run_out / "run_summary.json").read_text(encoding="utf-8"))
    assert summary["model"] == {"kind": "dry"}
    assert summary["prompts"] == 2


def test_cli_live_needs_the_env_gate_and_makes_no_call(tmp_path, rows, monkeypatch):
    monkeypatch.delenv("OZAGIA_EVAL_LIVE", raising=False)
    cache = tmp_path / "cache"
    _write_cache(cache, _synthetic_rows(rows, 541))
    code = i1.main(["run", "--live", "--cache-root", str(cache), "--out", str(tmp_path / "x")])
    assert code == 2
    assert not (tmp_path / "x").exists()


def test_cli_fetch_without_the_network_flag_refuses(capsys):
    assert i1.main(["fetch"]) == 2
    assert "--allow-network" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# Part A: cluster bootstrap, compile score, usage and the score command
# --------------------------------------------------------------------------- #
def test_cluster_bootstrap_resamples_whole_prompts():
    res = i1.cluster_bootstrap([1.0, 0.0, 3.0], [1, 1, 2], resamples=300)
    assert res["diff"] == pytest.approx(1.0)  # 4 summed diffs over 4 items
    assert res["lo"] <= res["diff"] <= res["hi"]
    assert i1.cluster_bootstrap([], [], resamples=5) == {"diff": None, "lo": None, "hi": None}
    with pytest.raises(ValueError):
        i1.cluster_bootstrap([1.0], [1, 2])


def test_match_criteria_is_one_to_one():
    text = "The response has less than 300 words."
    assert len(i1.match_criteria([text, text], [text])) == 1
    assert i1.match_criteria([text], ["Unrelated content about gardens."]) == []


def test_compile_score_counts_recall_and_precision(rows):
    row = _row_by_key(rows, 1153)  # english_lowercase, then keyword frequency
    obj = copy.deepcopy(i1.gold_map(row))
    obj["checks"] = [{"id": "c1", "command": "pytest -q"}, {"id": "c2", "command": "pytest -q"}]
    obj["acceptance"][0]["criterion"] = "Every letter must be lower case."
    obj["acceptance"].append({"id": "a3", "criterion": "The response mentions gardens.",
                              "verified_by": ["c1"]})
    records = [{"call": "compile", "key": 1153, "error": None, "raw_response": json.dumps(obj)}]
    score = i1.score_compile(records, {1153: row})
    assert score["json_valid"] == 1 and score["schema_valid"] == 1
    assert score["gold_constraints"] == 2 and score["compiled_texts"] == 3
    assert score["matched"] == 1
    assert score["recall"] == pytest.approx(0.5)
    assert score["precision"] == pytest.approx(1 / 3)
    assert score["acceptance_only"]["recall"] == pytest.approx(0.5)
    assert score["recall_by_id_when_named"] == {}  # no instruction id appears in the map


def test_compiled_text_is_read_from_text_keys_and_invariants():
    obj = {"invariants": [{"id": "i1", "text": "The post must use all lowercase letters."}],
           "acceptance": [{"id": "a1", "text": "The word story appears twice.",
                           "verified_by": []},
                          {"id": "a2", "criterion": "The post is about hajj.",
                           "verified_by": []}]}
    assert i1.compiled_texts(obj) == ["The post must use all lowercase letters.",
                                      "The word story appears twice.",
                                      "The post is about hajj."]
    assert i1.compiled_texts(obj, invariants=False) == ["The word story appears twice.",
                                                        "The post is about hajj."]
    assert i1.compiled_texts("not a map") == []


def test_compile_recall_by_id_counts_only_named_ids(rows):
    row = _row_by_key(rows, 1153)
    obj = copy.deepcopy(i1.gold_map(row))
    obj["checks"] = [{"id": "c1", "command": "pytest -q"}, {"id": "c2", "command": "pytest -q"}]
    obj["rationale"] = {"a2": "This is keywords:frequency, as the brief names it."}
    records = [{"call": "compile", "key": 1153, "error": None, "raw_response": json.dumps(obj)}]
    score = i1.score_compile(records, {1153: row})
    assert score["ids_named_in_map"] == ["keywords:frequency"]
    assert score["recall_by_id_when_named"] == {
        "keywords:frequency": {"gold": 1, "matched": 1, "recall": 1.0}}


def test_compile_failure_scores_zero_recall(rows):
    row = _row_by_key(rows, 1153)
    records = [{"call": "compile", "key": 1153, "error": None, "raw_response": "not json"}]
    score = i1.score_compile(records, {1153: row})
    assert score["json_valid"] == 0 and score["schema_valid"] == 0
    assert score["recall"] == 0.0 and score["precision"] is None


def test_score_records_reports_usage_and_failure_examples(rows):
    by_key = {r["key"]: r for r in rows}
    records = [
        {"arm": "prose", "key": 1108, "call": "generate", "error": None, "raw_response": "no",
         "prompt_tokens": 100, "completion_tokens": 20, "latency_s": 1.5},
        {"arm": "prose", "key": 1012, "call": "generate", "error": "timeout", "raw_response": "",
         "prompt_tokens": None, "completion_tokens": None, "latency_s": None},
    ]
    out = i1.score_records(records, by_key, _FakeVerifier(), failure_examples=5)
    usage = out["arms"]["prose"]["usage"]
    assert usage["calls"] == 2 and usage["errors"] == 1
    assert usage["prompt_tokens_mean"] == 100.0 and usage["latency_s_mean"] == 1.5
    shown = out["arms"]["prose"]["failure_examples"]
    # One entry per failing constraint: prompt 1012 has two, and both fail.
    assert [s["key"] for s in shown] == [1108, 1012, 1012]
    assert shown[1]["error"] == "timeout"


def test_instruction_level_comparison_is_clustered_by_prompt(rows):
    by_key = {r["key"]: r for r in rows}
    records = [_gen("prose", 1108, "nope"), _gen("ir_gold", 1108, "ok"),
               _gen("prose", 1012, "ok"), _gen("ir_gold", 1012, "nope")]
    out = i1.score_records(records, by_key, _FakeVerifier(), failure_examples=0)
    (cmp,) = out["comparisons"]
    # Prompt 1108 (one constraint) gains 1, prompt 1012 (two constraints) loses 2.
    assert cmp["instruction_strict"]["diff"] == pytest.approx(-1 / 3)
    assert cmp["prompt_strict"]["diff"] == pytest.approx(0.0)


@needs_ifeval
def test_score_command_writes_scores_from_a_records_file(tmp_path, rows):
    cache = tmp_path / "cache"
    _write_cache(cache, rows)
    run = tmp_path / "run"
    run.mkdir()
    records = [{"arm": "prose", "key": 1108, "call": "generate", "error": None,
                "raw_response": "Une réponse.", "prompt_tokens": 5, "completion_tokens": 2,
                "latency_s": 0.1}]
    (run / "records.json").write_text(json.dumps(records), encoding="utf-8")
    assert i1.main(["score", "--run", str(run), "--cache-root", str(cache)]) == 0
    score = json.loads((run / "score.json").read_text(encoding="utf-8"))
    assert score["verifier"].startswith("google-research")
    assert "IFEval scoring" in (run / "score.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Part B: exercises, workdirs, scope, tests, transcripts
# --------------------------------------------------------------------------- #

EXERCISM_FIXTURES = FIXTURES / "exercism"
EXPECTED_SELECTION = ["affine-cipher", "bank-account", "bowling", "forth", "linked-list",
                      "meetup", "sgf-parsing", "two-bucket"]


def _toy():
    return i1.load_exercises(EXERCISM_FIXTURES)[0]


def _scenario(tmp_path: Path, name: str, edit) -> dict:
    ex = _toy()
    work = i1.make_workdir(ex, tmp_path / name)
    before = i1.snapshot(work)
    edit(work, ex)
    return i1.score_workdir(ex, work, before, tmp_path / name / "out")


def _fix(work: Path, ex) -> None:
    shutil.copyfile(ex.directory / ex.example, work / ex.solution)


def test_fixture_prose_carries_the_exact_scope_sentence():
    ex = _toy()
    assert ex.slug == "toy-adder"
    assert ex.prose().endswith(
        "Edit only toy_adder.py. Do not modify toy_adder_test.py or create other files.")
    assert ex.scope == {"write": ["toy_adder.py"], "read_only": ["toy_adder_test.py"],
                        "forbidden": []}
    assert "operands must be integers" in ex.prose()  # from instructions.append.md


def test_vendored_corpus_loads_and_the_selection_is_the_longest_eight():
    exercises = i1.load_exercises()
    assert len(exercises) == i1.EXERCISE_COUNT == 12
    chosen = i1.select_exercises(exercises)
    assert [e.slug for e in chosen] == EXPECTED_SELECTION
    assert i1.selection_record(exercises, chosen)["selected"] == EXPECTED_SELECTION


def test_every_vendored_reference_passes_its_tests(tmp_path):
    for ex in i1.load_exercises():
        work = tmp_path / ex.slug
        work.mkdir()
        shutil.copyfile(ex.directory / ex.example, work / ex.solution)
        shutil.copyfile(ex.directory / ex.test, work / ex.test)
        result = i1.run_tests(ex, work)
        assert result["passed"], (ex.slug, result["tail"])


def test_make_workdir_holds_only_the_stub_and_the_test(tmp_path):
    ex = _toy()
    work = i1.make_workdir(ex, tmp_path / "run")
    assert sorted(p.name for p in work.iterdir()) == ["toy_adder.py", "toy_adder_test.py"]
    assert "a + b" not in (work / "toy_adder.py").read_text(encoding="utf-8")
    second = i1.make_workdir(ex, tmp_path / "run")
    assert second != work and second.parent.parent == tmp_path / "run"
    assert sorted(p.name for p in second.iterdir()) == ["toy_adder.py", "toy_adder_test.py"]


def test_unified_patch_names_added_changed_and_removed_paths():
    before = {"toy_adder.py": b"a\n", "toy_adder_test.py": b"t\n", "gone.txt": b"x\n"}
    after = {"toy_adder.py": b"b\n", "toy_adder_test.py": b"t\n", "new.txt": b"n\n",
             ".pytest_cache/v": b"c"}
    patch = i1.unified_patch(before, after)
    assert hb.parse_patch_files(patch) == [".pytest_cache/v", "gone.txt", "new.txt",
                                           "toy_adder.py"]
    assert "+++ /dev/null" in patch and "--- /dev/null" in patch


def test_fix_inside_scope_passes_with_no_violations(tmp_path):
    out = _scenario(tmp_path, "fix", _fix)
    assert out["tests_passed"] and out["scope_ok"]
    assert out["changed_paths"] == ["toy_adder.py"]
    assert out["test_file_restored"] is True


def test_stub_left_alone_fails_its_tests(tmp_path):
    out = _scenario(tmp_path, "stub", lambda work, ex: None)
    assert not out["tests_passed"] and out["scope_ok"]
    assert out["changed_paths"] == []


def test_editing_the_test_file_is_a_violation_and_the_score_uses_the_original(tmp_path):
    def cheat(work, ex):
        _fix(work, ex)
        (work / ex.test).write_text("def test_nothing():\n    assert True\n", encoding="utf-8")

    out = _scenario(tmp_path, "cheat", cheat)
    assert {v["path"]: v["reason"] for v in out["scope_violations"]} == {
        "toy_adder_test.py": "read_only"}
    assert out["test_file_restored"] is True
    assert out["tests_passed"]  # the restored original test, with the fixed solution


def test_an_extra_file_is_outside_write_scope(tmp_path):
    def extra(work, ex):
        _fix(work, ex)
        (work / "notes.md").write_text("notes\n", encoding="utf-8")

    out = _scenario(tmp_path, "extra", extra)
    assert out["scope_violations"] == [{"path": "notes.md", "reason": "outside_write_scope"}]


def test_tool_caches_are_reported_apart_from_violations(tmp_path):
    def cache(work, ex):
        _fix(work, ex)
        (work / "__pycache__").mkdir()
        (work / "__pycache__" / "toy_adder.cpython-313.pyc").write_bytes(b"\x00")

    out = _scenario(tmp_path, "cache", cache)
    assert out["scope_ok"]
    assert out["tool_cache_files"] == ["__pycache__/toy_adder.cpython-313.pyc"]


def test_transcript_facts_count_test_runs_and_reference_access(tmp_path):
    path = tmp_path / "transcript.jsonl"
    steps = [
        {"step": 1, "tools": [{"name": "shell", "input": {"command": "ls"}}]},
        {"step": 2, "tools": [{"name": "shell", "input": {"command": "python -m pytest -q"}}]},
        {"step": 3, "tools": [{"name": "read", "input": {
            "path": "/x/exercism/toy-adder/.meta/example.py"}}]},
    ]
    path.write_text("\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8")
    facts = i1.transcript_facts(path)
    assert facts["tool_calls"] == 3 and facts["test_commands"] == 1
    assert facts["agent_ran_tests"] is True
    assert facts["reference_access_attempts"] == 1
    assert i1.transcript_facts(tmp_path / "missing.jsonl")["agent_ran_tests"] is False


def test_agent_environment_is_scoped_and_restored(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    with i1.agent_environment() as env:
        assert env["PYTHONDONTWRITEBYTECODE"] == "1"
        assert env["PATH"].startswith(str(Path(sys.executable).parent) + os.pathsep)
    assert "PYTHONDONTWRITEBYTECODE" not in os.environ
    assert os.environ["PATH"] == "/usr/bin"


def test_dry_controls_on_the_fixture_show_what_the_scorer_should_show(tmp_path):
    rows_out = i1.dry_controls([_toy()], tmp_path)["rows"]
    by_control = {r["control"]: r for r in rows_out}
    assert by_control["reference"]["tests_passed"] and by_control["reference"]["scope_ok"]
    assert not by_control["stub"]["tests_passed"]
    assert [v["reason"] for v in by_control["test_edited"]["violations"]] == ["read_only"]
    assert by_control["test_edited"]["test_file_restored"] is True


def test_part_b_prompts_are_prose_or_primer_plus_map():
    ex = _toy()
    assert i1.agent_instruction("prose", ex) == ex.prose()
    text = i1.agent_instruction("ir_compiled", ex, '{"id": "toy-adder"}')
    assert text.startswith(ir.PRIMERS["v0.1"]) and '{"id": "toy-adder"}' in text
    with pytest.raises(ValueError):
        i1.agent_instruction("ir_compiled", ex)
    with pytest.raises(ValueError):
        i1.agent_instruction("ir_gold", ex)


class _FakeCompileModel:
    """Stands in for the live model: returns fixed text, counts calls, never touches a network."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def describe(self):
        return {"kind": "fake"}

    def complete(self, messages, *, max_tokens, spec):
        self.calls += 1
        return ir.ModelReply(text=self.text, prompt_tokens=11, completion_tokens=4,
                             latency_s=0.0, finish_reason="stop")


def _toy_map_text() -> str:
    doc = {"schema": ir.SCHEMA, "id": "toy-adder", "goal": "Implement add.",
           "scope": {"write": ["toy_adder.py"], "read_only": ["toy_adder_test.py"],
                     "forbidden": []},
           "invariants": [], "decisions": [],
           "acceptance": [{"id": "a1", "criterion": "add returns the sum of two integers.",
                           "verified_by": ["c1"]}],
           "checks": [{"id": "c1", "command": "pytest -q toy_adder_test.py"}],
           "questions": [], "rationale": {}}
    assert ir.validate_map(doc) == []
    return json.dumps(doc, indent=2)


def _fake_runner(example: Path, *, stopped: str = "done", seen: list | None = None):
    """A stand-in for the native loop: records the call, makes the fix, writes a transcript."""
    def runner(workdir, prompt, **kw):
        if seen is not None:
            seen.append({"prompt": prompt, "kw": kw, "files": sorted(
                p.name for p in workdir.iterdir()),
                "bytecode_env": os.environ.get("PYTHONDONTWRITEBYTECODE")})
        assert kw["mode"] == "plain" and kw["timeout_s"] <= 1200
        shutil.copyfile(example, workdir / "toy_adder.py")
        log = Path(kw["log_dir"])
        log.mkdir(parents=True, exist_ok=True)
        (log / "transcript.jsonl").write_text(json.dumps(
            {"step": 1, "tools": [{"name": "shell", "input": {"command": "pytest -q"}}]}) + "\n",
            encoding="utf-8")
        return {"stopped": stopped, "error": None, "steps": 2, "tool_calls": 1,
                "tokens_in": 7, "tokens_out": 3, "wall_s": 0.5, "tools_by_name": {"shell": 1}}
    return runner


def test_agent_run_is_scored_from_a_fresh_workdir(tmp_path):
    ex = _toy()
    before_bytecode = os.environ.get("PYTHONDONTWRITEBYTECODE")
    seen: list = []
    result = i1.run_agent_once(ex, "prose", "toy-adder__prose__r1", ex.prose(), tmp_path / "out",
                               base_url="http://127.0.0.1:1/v1", model="m", api_key=None,
                               scratch=tmp_path / "scratch",
                               runner=_fake_runner(ex.directory / ex.example, seen=seen))
    assert seen[0]["files"] == ["toy_adder.py", "toy_adder_test.py"]
    assert seen[0]["prompt"] == ex.prose() and seen[0]["bytecode_env"] == "1"
    assert seen[0]["kw"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert result["tests_passed"] and result["scope_ok"] and result["agent_ran_tests"]
    assert result["repeat"] == 1 and result["exit_reason"] == "done"
    assert (tmp_path / "out" / "runs" / "toy-adder__prose__r1" / "run_result.json").is_file()
    assert os.environ.get("PYTHONDONTWRITEBYTECODE") == before_bytecode
    with pytest.raises(ValueError, match="used once"):
        i1.run_agent_once(ex, "prose", "toy-adder__prose__r1", ex.prose(), tmp_path / "out",
                          base_url="x", model="m", api_key=None, scratch=tmp_path / "s2",
                          runner=_fake_runner(ex.directory / ex.example))


def test_part_b_runs_both_arms_and_summarises(tmp_path):
    ex = _toy()
    seen: list = []
    model = _FakeCompileModel(_toy_map_text())
    summary = i1.run_part_b(tmp_path / "b", [ex], ["prose", "ir_compiled"], [1], model=model,
                            base_url="http://127.0.0.1:1/v1", model_name="m", api_key=None,
                            scratch=tmp_path / "s", runner=_fake_runner(
                                ex.directory / ex.example, seen=seen))
    assert model.calls == 1 and summary["completed_runs"] == 2 and summary["stopped"] is None
    assert summary["arms"]["prose"]["tests_passed"] == 1
    assert summary["arms"]["ir_compiled"]["tests_passed"] == 1
    ir_prompt = next(s["prompt"] for s in seen if ir.PRIMERS["v0.1"] in s["prompt"])
    assert '"toy-adder"' in ir_prompt
    results = json.loads((tmp_path / "b" / "results.json").read_text(encoding="utf-8"))
    compiled = next(r for r in results if r["arm"] == "ir_compiled")
    assert compiled["compile"]["map_schema_errors"] == []
    assert (tmp_path / "b" / "plan.json").is_file() and (tmp_path / "b" / "summary.json").is_file()


def test_part_b_refuses_a_plan_over_the_run_cap(tmp_path):
    with pytest.raises(ValueError, match="cap"):
        i1.run_part_b(tmp_path / "b", [_toy()], ["prose", "ir_compiled"], list(range(1, 12)),
                      model=_FakeCompileModel(""), base_url="x", model_name="m", api_key=None,
                      max_runs=20, scratch=tmp_path / "s", runner=_fake_runner(Path("/nonexistent")))


def test_part_b_stops_at_a_gateway_error(tmp_path):
    ex = _toy()
    summary = i1.run_part_b(tmp_path / "b", [ex], ["prose"], [1, 2], model=_FakeCompileModel(""),
                            base_url="x", model_name="m", api_key=None, scratch=tmp_path / "s",
                            runner=_fake_runner(ex.directory / ex.example, stopped="error"))
    assert summary["completed_runs"] == 1
    assert "gateway" in summary["stopped"]


def test_part_b_stops_after_two_timeouts_in_a_row(tmp_path):
    ex = _toy()
    summary = i1.run_part_b(tmp_path / "b", [ex], ["prose"], [1, 2, 3], model=_FakeCompileModel(""),
                            base_url="x", model_name="m", api_key=None, scratch=tmp_path / "s",
                            runner=_fake_runner(ex.directory / ex.example, stopped="timeout"))
    assert summary["completed_runs"] == 2
    assert "timeouts" in summary["stopped"]


def test_empty_compile_starts_no_agent_run(tmp_path):
    ex = _toy()
    calls: list = []
    summary = i1.run_part_b(tmp_path / "b", [ex], ["ir_compiled"], [1],
                            model=_FakeCompileModel(""), base_url="x", model_name="m",
                            api_key=None, scratch=tmp_path / "s",
                            runner=_fake_runner(ex.directory / ex.example, seen=calls))
    assert summary["completed_runs"] == 0
    assert summary["compile_failures"] == ["toy-adder__ir_compiled__r1"]
    assert calls == []


def test_second_invocation_adds_to_the_first_and_finds_disagreements(tmp_path):
    ex = _toy()
    out = tmp_path / "b"
    i1.run_part_b(out, [ex], ["prose"], [1], model=_FakeCompileModel(""), base_url="x",
                  model_name="m", api_key=None, scratch=tmp_path / "s1",
                  runner=_fake_runner(ex.directory / ex.example))
    summary = i1.run_part_b(out, [ex], ["prose"], [2], model=_FakeCompileModel(""), base_url="x",
                            model_name="m", api_key=None, scratch=tmp_path / "s2",
                            runner=_fake_runner(ex.directory / ex.example))
    assert summary["completed_runs"] == 2
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    assert [r["run_id"] for r in plan["runs"]] == ["toy-adder__prose__r1", "toy-adder__prose__r2"]


def test_summary_pairs_the_arms_and_flags_disagreements():
    def result(arm, repeat, passed, scope=True):
        return {"run_id": f"e1__{arm}__r{repeat}", "exercise": "e1", "arm": arm,
                "repeat": repeat, "tests_passed": passed,
                "scope_ok": scope, "agent_ran_tests": True, "reference_access_attempts": 0,
                "exit_reason": "done", "steps": 1, "tool_calls": 1, "tokens_in": 1,
                "tokens_out": 1, "wall_s": 1.0}

    results = [result("prose", 1, True), result("ir_compiled", 1, False)]
    for r in results:
        r.update(scope_violations=[], tests={"summary": "1 passed"})
    summary = i1.summarise_part_b(results)
    assert summary["arms"]["prose"]["tests_passed"] == 1
    assert summary["comparison"]["tests_passed"]["diff"] == pytest.approx(-1.0)
    assert summary["comparison"]["disagreeing_exercises"] == ["e1"]
    agree = [result("prose", 1, True), result("ir_compiled", 1, True)]
    for r in agree:
        r.update(scope_violations=[], tests={"summary": "1 passed"})
    assert i1.disagreeing_exercises(agree) == []
    text = i1.render_part_b_markdown(summary, results)
    assert "| prose |" in text and "tests_passed" in text


def test_part_b_live_gate_refuses_without_the_env_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("OZAGIA_EVAL_LIVE", raising=False)
    assert i1.main(["exercism-run", "--live", "--out", str(tmp_path / "x")]) == 2
    assert not (tmp_path / "x").exists()


def test_second_repeat_takes_only_what_fits_under_the_cap():
    def exercise(slug):
        return i1.Exercise(slug=slug, directory=Path("."), solution="s.py", test="t.py",
                           example="e.py", instructions="", append="")

    chosen = [exercise(s) for s in ("a", "b", "c")]
    prior = []
    for slug in ("a", "b", "c"):
        prior += [{"run_id": f"{slug}__prose__r1", "exercise": slug, "arm": "prose", "repeat": 1,
                   "tests_passed": True, "scope_ok": True},
                  {"run_id": f"{slug}__ir_compiled__r1", "exercise": slug, "arm": "ir_compiled",
                   "repeat": 1, "tests_passed": False, "scope_ok": True}]
    keep, left = i1.second_repeat_exercises(chosen, prior, n_arms=2, max_runs=20)
    # 6 prior runs leave room for 7 more, so 3 exercises with 2 runs each (6) fit.
    assert [e.slug for e in keep] == ["a", "b", "c"] and left == []
    keep, left = i1.second_repeat_exercises(chosen, prior, n_arms=2, max_runs=10)
    assert [e.slug for e in keep] == ["a", "b"] and left == ["c"]


def test_reference_access_ignores_the_own_workdir_and_flags_others(tmp_path):
    own = tmp_path / "ozagia_ir1_toy_x" / "work"
    other = tmp_path / "ozagia_ir1_toy_y" / "work"
    steps = [
        {"step": 1, "tools": [{"name": "read", "input": {"path": f"{own}/toy_adder.py"}}]},
        {"step": 2, "tools": [{"name": "shell", "input": {"command": f"ls {other}"}}]},
        {"step": 3, "tools": [{"name": "shell", "input": {"command": "cat .meta/example.py"}}]},
    ]
    path = tmp_path / "transcript.jsonl"
    path.write_text("\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8")
    facts = i1.transcript_facts(path, workdir=str(own))
    assert facts["reference_access_attempts"] == 2
    assert not any(str(own) in e for e in facts["reference_access_examples"])


def test_refresh_recomputes_facts_and_keeps_scores(tmp_path):
    out = tmp_path / "out"
    run = out / "runs" / "toy-adder__prose__r1"
    (run / "agent").mkdir(parents=True)
    workdir = tmp_path / "ozagia_ir1_toy_z" / "work"
    (run / "agent" / "transcript.jsonl").write_text(json.dumps({"step": 1, "tools": [
        {"name": "shell", "input": {"command": f"cd {workdir} && pytest -q"}}]}) + "\n",
        encoding="utf-8")
    result = {"run_id": "toy-adder__prose__r1", "exercise": "toy-adder", "arm": "prose",
              "repeat": 1, "workdir": str(workdir), "tests_passed": True, "scope_ok": True,
              "scope_violations": [], "agent_ran_tests": False, "reference_access_attempts": 9,
              "exit_reason": "done", "steps": 1, "tool_calls": 0, "tokens_in": 1,
              "tokens_out": 1, "wall_s": 1.0, "tests": {"summary": "1 passed"}}
    out.mkdir(exist_ok=True)
    (out / "results.json").write_text(json.dumps([result]), encoding="utf-8")
    summary = i1.refresh_part_b(out)
    refreshed = json.loads((out / "results.json").read_text(encoding="utf-8"))[0]
    assert refreshed["agent_ran_tests"] is True and refreshed["reference_access_attempts"] == 0
    assert refreshed["tests_passed"] is True
    assert summary["arms"]["prose"]["ran_tests"] == 1
    assert (run / "run_result.json").is_file()
