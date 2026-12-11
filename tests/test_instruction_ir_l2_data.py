"""Instruction-IR L2 dataset builder: IFEval-to-map, held-out exclusion, splits, validity, seed.

Offline. The rows are the seven fixture rows in tests/fixtures/instruction_ir_i1/ (copied from
google/IFEval). The briefs are the in-repo I0 briefs. No model, no network, no training.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1
from ozagia.eval import instruction_ir_l2_data as l2

FIXTURE_ROWS = Path(__file__).parent / "fixtures" / "instruction_ir_i1" / "ifeval_rows.json"
EVAL_COMPILE = (Path(__file__).resolve().parents[1] / "evaluation" / "instruction_ir" / "l2"
                / "eval_compile.py")


def _eval_module():
    """The compile eval script, loaded by path (it is not part of the package)."""
    spec = importlib.util.spec_from_file_location("eval_compile_l2", EVAL_COMPILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def rows() -> list[dict]:
    return json.loads(FIXTURE_ROWS.read_text(encoding="utf-8"))


@pytest.fixture
def briefs():
    return l2.load_briefs()


def _build(rows, briefs, *, test_keys=None, synth_count=30, synth_seed=l2.SYNTHETIC_SEED,
           val_size=2, neg_count=6):
    test_keys = test_keys if test_keys is not None else [rows[0]["key"], rows[1]["key"]]
    return l2.build_records(rows, test_keys=test_keys, briefs=briefs, val_size=val_size,
                            synth_count=synth_count, synth_seed=synth_seed,
                            neg_count=neg_count)


def test_ifeval_row_maps_to_a_strict_gold_map(rows):
    for row in rows:
        doc = i1.gold_map(row)
        assert ir.validate_map(doc, "strict") == []
        assert doc["goal"] == row["prompt"]
        assert len(doc["acceptance"]) == len(row["instruction_id_list"])
        for n, (iid, kw) in enumerate(zip(row["instruction_id_list"], row["kwargs"]), start=1):
            node = doc["acceptance"][n - 1]
            assert node["criterion"] == i1.constraint_text(iid, kw)
            assert node["verified_by"] == [f"c{n}"]
            assert doc["checks"][n - 1] == {"id": f"c{n}", "command": f"ifeval:{iid}"}


def test_synthetic_rows_use_the_same_mapping(rows, briefs):
    pool = l2.pool_from_rows(rows)
    synth = l2.synthetic_rows(pool, 15, seed=7)
    assert len(synth) == 15
    for row in synth:
        doc = i1.gold_map(row)
        doc["id"] = row["key"]
        assert ir.validate_map(doc, "strict") == []
        assert row["prompt"] == doc["goal"]
        assert len(row["instruction_id_list"]) == len(row["kwargs"]) >= 1


def test_canonical_form_orders_keys_and_is_idempotent(rows):
    doc = i1.gold_map(rows[1])
    shuffled = {k: doc[k] for k in reversed(list(doc))}
    shuffled["scope"] = {k: doc["scope"][k] for k in reversed(list(doc["scope"]))}
    text = l2.map_text(shuffled)
    assert text == l2.map_text(doc)
    parsed = json.loads(text)
    assert list(parsed) == list(ir.TOP_KEYS)
    assert list(parsed["scope"]) == list(ir.SCOPE_CATEGORIES)
    for section, fields in ir.NODE_FIELDS.items():
        for item in parsed[section]:
            assert list(item) == list(fields)
    assert l2.map_text(parsed) == text


def test_plan_is_verified_against_its_map(rows):
    doc = i1.gold_map(rows[0])
    plan = l2.plan_for(doc)
    assert l2.plan_errors(plan, doc) == []
    assert [e["acceptance"] for e in plan["plan"]] == [a["id"] for a in doc["acceptance"]]
    broken = copy.deepcopy(plan)
    broken["plan"].pop()
    assert l2.plan_errors(broken, doc) != []


def test_test_split_is_held_out_and_never_trained_on(rows, briefs):
    records = _build(rows, briefs)
    test_prompts = {r["prompt_sha256"] for r in records["test"]}
    assert test_prompts == {l2.prompt_sha(rows[0]["prompt"]), l2.prompt_sha(rows[1]["prompt"])}
    for split in ("train", "validation"):
        assert not test_prompts & {r["prompt_sha256"] for r in records[split]}


def test_synthetic_prompts_are_never_test_prompts(rows, briefs):
    records = _build(rows, briefs)
    test_prompts = {r["prompt_sha256"] for r in records["test"]}
    assert not test_prompts & {r["prompt_sha256"] for r in records["train"] if r["synthetic"]}


def test_a_prompt_shared_by_two_rows_stays_in_one_split(rows, briefs):
    dup = copy.deepcopy(rows[3])
    dup["key"] = 99999
    records = _build(rows + [dup], briefs, test_keys=[rows[0]["key"]])
    labels = {}
    for split, recs in records.items():
        for rec in recs:
            labels.setdefault(rec["prompt_sha256"], set()).add(split)
    assert all(len(s) == 1 for s in labels.values())


def test_splits_are_disjoint_by_prompt(rows, briefs):
    records = _build(rows, briefs)
    l2.check_split_disjoint(records)
    with pytest.raises(ValueError, match="appears in"):
        l2.check_split_disjoint({
            "train": [{"prompt_sha256": "x", "source": "ifeval"}],
            "test": [{"prompt_sha256": "x", "source": "ifeval"}],
        })


def test_every_target_validates_strictly(rows, briefs):
    records = _build(rows, briefs)
    compiles = [r for split in records.values() for r in split if r["task"] == "compile"]
    executes = [r for split in records.values() for r in split if r["task"] == "execute"]
    assert compiles and executes
    for rec in compiles:
        target = json.loads(rec["messages"][-1]["content"])
        assert l2.map_text(target) == rec["messages"][-1]["content"], rec["id"]
        if rec["negative"]:
            continue
        assert ir.validate_map(target, "strict") == [], rec["id"]
        assert l2.invented_commands(target) == [], rec["id"]
    for rec in executes:
        plan = json.loads(rec["messages"][-1]["content"])
        source = json.loads(rec["messages"][1]["content"].split("\n\n", 1)[1])
        assert l2.plan_errors(plan, source) == [], rec["id"]


def test_build_is_byte_deterministic(rows, briefs):
    first = l2.dump_jsonl(l2.build_records(rows, test_keys=[rows[0]["key"]], briefs=briefs,
                                           val_size=2, synth_count=25)["train"])
    again = l2.dump_jsonl(l2.build_records(rows, test_keys=[rows[0]["key"]], briefs=briefs,
                                           val_size=2, synth_count=25)["train"])
    assert first == again
    other = l2.dump_jsonl(l2.build_records(rows, test_keys=[rows[0]["key"]], briefs=briefs,
                                           val_size=2, synth_count=25,
                                           synth_seed=l2.SYNTHETIC_SEED + 1)["train"])
    assert first != other


def _write_and_manifest(rows, briefs, out_dir):
    by_split = _build(rows, briefs, synth_count=25, neg_count=8)
    hashes = l2.write_dataset(by_split, out_dir / "data")
    doc = l2.manifest(by_split, file_hashes=hashes, test_keys=[rows[0]["key"]],
                      cache_rows_sha256="fixture")
    manifest_bytes = (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (out_dir / "manifest.json").write_bytes(manifest_bytes)
    return out_dir


def test_full_rebuild_gives_identical_bytes_for_every_split_and_the_manifest(rows, briefs,
                                                                            tmp_path):
    """Two builds from the same inputs write the same bytes: each split file and the manifest."""
    first = _write_and_manifest(rows, briefs, tmp_path / "a")
    again = _write_and_manifest(rows, briefs, tmp_path / "b")
    names = sorted(p.relative_to(first).as_posix() for p in first.rglob("*") if p.is_file())
    assert names == ["data/test.jsonl", "data/train.jsonl", "data/validation.jsonl",
                     "manifest.json"]
    for rel in names:
        assert (first / rel).read_bytes() == (again / rel).read_bytes(), rel
    doc = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    for split in l2.SPLITS:
        data = (first / "data" / f"{split}.jsonl").read_bytes()
        assert hashlib.sha256(data).hexdigest() == doc["splits"][split]["sha256"], split
def test_vocabulary_matches_the_ifeval_ids_and_the_brief_commands(briefs):
    assert len(l2.IFEVAL_IDS) == 25
    assert set(l2.IFEVAL_IDS) == set(i1.CONSTRAINT_TEXT)
    used = {c["command"] for _, _, gold in briefs for c in gold["checks"]}
    assert used == set(l2.OWN_BRIEF_COMMANDS)
    assert len(l2.ALLOWED_COMMANDS) == len(l2.IFEVAL_IDS) + len(l2.OWN_BRIEF_COMMANDS)


def test_vocabulary_accepts_allowed_commands(rows, briefs):
    doc = i1.gold_map(rows[1])
    assert l2.invented_commands(doc) == []
    assert l2.invented_commands(json.loads(json.dumps(doc))) == []
    for _, _, gold in briefs:
        assert l2.invented_commands(gold) == []
    assert l2.invented_commands({"checks": [{"id": "c1", "command": "ifeval:keywords:existence"},
                                            {"id": "c2", "command": l2.OWN_BRIEF_COMMANDS[0]}]}) == []


@pytest.mark.parametrize("command", [
    "ifeval:detectable_content:joke",          # an id IFEval does not have (pilot, 2026-12-11)
    "ifeval:change_case:capital_first",        # pilot
    "ifeval:punctuation:double_quotes",        # pilot
    "keywords:existence",                      # right id, missing the ifeval: prefix
    "ifeval:keywords:existence ",              # trailing space: exact match only
    "pytest -q tests/test_anything.py",        # not one of our brief commands
    ".venv/bin/python -m pytest -q",           # close to a brief command, not equal to one
    None, 42,                                  # not strings
])
def test_vocabulary_rejects_invented_commands(command):
    doc = {"checks": [{"id": "c1", "command": "ifeval:keywords:existence"},
                      {"id": "c2", "command": command}]}
    assert l2.invented_commands(doc) == [command if isinstance(command, str) else repr(command)]


def test_target_with_an_invented_verifier_fails_the_build(rows, briefs):
    bad = copy.deepcopy(briefs)
    bad[0][2]["checks"][0]["command"] = "ifeval:detectable_content:joke"
    with pytest.raises(ValueError, match="outside the vocabulary"):
        _build(rows, bad)


def test_score_rejects_a_map_with_an_invented_verifier(rows):
    row = rows[1]
    gold = i1.gold_map(row)
    gold["checks"][0]["command"] = "ifeval:change_case:capital_first"
    scored = l2.score_compile_output(row, json.dumps(gold))
    assert scored["json_valid"] and scored["strict_valid"]
    assert scored["accepted"] is False
    assert scored["invented_commands"] == ["ifeval:change_case:capital_first"]
    clean = l2.score_compile_output(row, json.dumps(i1.gold_map(row)))
    assert clean["accepted"] is True and clean["invented_commands"] == []
    assert clean["unverified_nodes"] == 0 and clean["check_commands"] == len(row["kwargs"])


def test_summary_counts_invented_verifiers_per_map_and_per_command():
    ec = _eval_module()

    results = [
        {"json_valid": True, "strict_valid": True, "proposal_valid": True, "accepted": False,
         "invented_commands": ["a", "b"], "check_commands": 3, "unverified_nodes": 0,
         "gold_constraints": 2, "matched": 1, "recall": 0.5, "completion_tokens": 10},
        {"json_valid": True, "strict_valid": True, "proposal_valid": True, "accepted": True,
         "invented_commands": [], "check_commands": 2, "unverified_nodes": 1,
         "gold_constraints": 2, "matched": 2, "recall": 1.0, "completion_tokens": 20},
    ]
    summary = ec.summarise(results, base="m")
    assert summary["invented_verifier_maps"] == 1
    assert summary["invented_verifier_commands"] == 2
    assert summary["accepted"] == 1 and summary["strict_valid"] == 2
    assert summary["check_commands"] == 5 and summary["unverified_nodes"] == 1


def test_negative_records_validate_in_proposal_mode_and_fail_strict(rows, briefs):
    records = _build(rows, briefs, neg_count=10)
    negatives = [r for split in records.values() for r in split if r["negative"]]
    assert len(negatives) == 10
    for rec in negatives:
        assert rec["task"] == "compile" and rec["split"] == "train"
        assert rec["source"] == "synthetic_negative" and rec["synthetic"] is True
        target = json.loads(rec["messages"][-1]["content"])
        assert ir.validate_map(target, "proposal") == [], rec["id"]
        strict_errs = ir.validate_map(target, "strict")
        assert any("needs at least one verifier" in e for e in strict_errs), rec["id"]
        last = target["acceptance"][-1]
        assert last["verified_by"] == []
        assert ir.incomplete_acceptance(target) == [last["id"]]
        assert last["criterion"] == rec["unverified_criterion"]
        assert last["criterion"] in l2.NO_VERIFIER_SENTENCES
        assert l2.invented_commands(target) == []
        assert rec["messages"][1]["content"].endswith(last["criterion"])


def test_negatives_are_labelled_and_only_in_train(rows, briefs):
    records = _build(rows, briefs, neg_count=10)
    assert all(r["negative"] is False for split in ("validation", "test")
               for r in records[split])
    assert sum(r["negative"] for r in records["train"]) == 10
    assert all(r["negative"] is False for r in records["train"]
               if r["source"] != "synthetic_negative")


def test_negative_count_and_positives_are_separate(rows, briefs):
    base = _build(rows, briefs, neg_count=0)
    more = _build(rows, briefs, neg_count=10)
    assert not any(r["negative"] for split in base.values() for r in split)
    base_ids = [r["id"] for r in base["train"]]
    assert [r["id"] for r in more["train"] if not r["negative"]] == base_ids
    l2.check_split_disjoint(more)


def test_a_negative_prompt_is_never_a_test_prompt(rows, briefs):
    records = _build(rows, briefs, neg_count=10)
    test_prompts = {r["prompt_sha256"] for r in records["test"]}
    assert not test_prompts & {r["prompt_sha256"] for r in records["train"] if r["negative"]}


def test_manifest_records_negatives_and_vocabulary(rows, briefs):
    records = _build(rows, briefs, neg_count=10)
    doc = l2.manifest(records, file_hashes={s: "0" for s in l2.SPLITS},
                      test_keys=[rows[0]["key"]], cache_rows_sha256=None)
    assert doc["negatives"]["records"]["train"] == 10
    assert doc["negatives"]["records"]["validation"] == 0
    assert doc["sizes"]["negative_prompts"] == l2.NEGATIVE_COUNT
    assert doc["seeds"]["negative"] == l2.NEGATIVE_SEED
    assert set(doc["vocabulary"]["ifeval_commands"]) == {f"ifeval:{i}" for i in l2.IFEVAL_IDS}
    assert set(doc["vocabulary"]["own_brief_commands"]) == set(l2.OWN_BRIEF_COMMANDS)


def test_synthetic_records_are_labelled_and_unique(rows, briefs):
    records = _build(rows, briefs, synth_count=40)
    synth = [r for r in records["train"] if r["source"] == "synthetic"]
    assert len(synth) == 40
    assert all(r["synthetic"] and r["split"] == "train" and r["task"] == "compile"
               for r in synth)
    assert len({r["prompt_sha256"] for r in synth}) == 40


def test_own_briefs_are_validation_only_and_marked(briefs, rows):
    assert {name for name, _, _ in briefs} >= {"automatic_gates", "webauthn_physical"}
    records = _build(rows, briefs)
    own = [r for split in records.values() for r in split if r["source"] == "own_brief"]
    assert own and {r["split"] for r in own} == {"validation"}
    assert all(not r["synthetic"] for r in own)


def test_score_compile_output_on_gold_and_on_garbage(rows):
    row = rows[1]
    gold = i1.gold_map(row)
    scored = l2.score_compile_output(row, json.dumps(gold))
    assert scored["json_valid"] and scored["strict_valid"]
    assert scored["recall"] == 1.0
    garbage = l2.score_compile_output(row, "not json at all")
    assert garbage["json_valid"] is False and garbage["strict_valid"] is False
    assert garbage["recall"] == 0.0


def test_manifest_counts_match_files(rows, briefs):
    records = _build(rows, briefs)
    doc = l2.manifest(records, file_hashes={s: "0" for s in l2.SPLITS},
                      test_keys=[rows[0]["key"]], cache_rows_sha256=None)
    for split in l2.SPLITS:
        assert doc["splits"][split]["records"] == len(records[split])
    assert doc["schema"] == l2.MANIFEST_SCHEMA
    assert doc["sources"]["ifeval"]["license"] == "apache-2.0"


def test_fixture_split_sizes_are_consistent(rows, briefs):
    records = _build(rows, briefs)
    ifeval_prompts = {r["prompt_sha256"] for split in records.values() for r in split
                      if r["source"] == "ifeval"}
    assert len(ifeval_prompts) == len(rows)


def test_real_test_sample_matches_the_i1_manifest_when_cache_exists():
    """Needs the IFEval cache from the I1 fetch. Skipped on a checkout without it."""
    try:
        loaded = i1.load_ifeval()
    except i1.DatasetError:
        pytest.skip("no cached google/IFEval rows at the pinned revision")
    keys = [r["key"] for r in i1.sample_rows(loaded["rows"])]
    recorded = json.loads(l2.I1_MANIFEST.read_text(encoding="utf-8"))["keys"]
    assert sorted(keys) == sorted(recorded)
