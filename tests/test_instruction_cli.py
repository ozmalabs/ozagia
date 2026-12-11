"""`ozagia instruction`: show, set, confirm, render and validate, through the real command."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from ozagia import cli
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes import OutcomeStore

GOAL = "goal-cli"


def _doc(goal="Make the parser reject duplicate keys."):
    return {
        "schema": imap.SCHEMA, "id": "parser-fix", "goal": goal,
        "scope": {"write": ["src/parser.py"], "read_only": ["docs/**"], "forbidden": []},
        "invariants": [{"id": "i1", "text": "Never silently drop a key"}],
        "decisions": [], "acceptance": [{"id": "a1", "criterion": "duplicates are rejected",
                                         "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_parser.py"}],
        "questions": [], "rationale": {"i1": "Data loss is worse than a refusal."},
    }


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("USER", "tester")
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Reject duplicate keys", intent_id=GOAL, idempotency_key="cli-goal")
    return root


def _write(tmp_path, doc, name="map.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


def _run(root, *argv, json_out=True, capsys=None):
    args = ["instruction", *argv, "--root", str(root)]
    if json_out:
        args.append("--json")
    code = cli.main(args)
    out = capsys.readouterr() if capsys else None
    return code, out


def _store(root):
    return OutcomeStore(root, actor="tester")


def test_set_as_a_proposal_then_confirm_by_digest(repo, tmp_path, capsys):
    path = _write(tmp_path, _doc())
    code, out = _run(repo, "set", "--goal", GOAL, "--file", path, "--proposal", capsys=capsys)
    assert code == 0
    recorded = json.loads(out.out)
    assert recorded["changed"] is True and recorded["mode"] == "proposal"
    digest = recorded["digest"]
    assert istore.effective_digest(_store(repo), GOAL) is None

    code, out = _run(repo, "show", "--goal", GOAL, capsys=capsys)
    shown = json.loads(out.out)
    assert shown["pending"]["digest"] == digest and shown["confirmed"] is None
    assert "Goal" in shown["shown_prose"]

    code, out = _run(repo, "confirm", "--goal", GOAL, "--digest", digest, capsys=capsys)
    assert code == 0 and json.loads(out.out)["changed"] is True
    assert istore.effective_digest(_store(repo), GOAL) == digest


def test_set_without_proposal_confirms_at_once(repo, tmp_path, capsys):
    code, out = _run(repo, "set", "--goal", GOAL, "--file", _write(tmp_path, _doc()), capsys=capsys)
    assert code == 0 and json.loads(out.out)["mode"] == "confirmed"
    assert istore.effective_digest(_store(repo), GOAL) == imap.digest(_doc())


def test_confirming_twice_and_setting_twice_are_idempotent(repo, tmp_path, capsys):
    path = _write(tmp_path, _doc())
    _run(repo, "set", "--goal", GOAL, "--file", path, "--proposal", capsys=capsys)
    digest = imap.digest(_doc())
    _run(repo, "confirm", "--goal", GOAL, "--digest", digest, capsys=capsys)
    code, out = _run(repo, "confirm", "--goal", GOAL, "--digest", digest, capsys=capsys)
    assert code == 0 and json.loads(out.out)["changed"] is False
    code, out = _run(repo, "set", "--goal", GOAL, "--file", path, "--proposal", capsys=capsys)
    assert code == 0 and json.loads(out.out)["changed"] is False


def test_render_prints_the_requirements_a_run_receives_and_the_omitted_list(repo, tmp_path, capsys):
    _run(repo, "set", "--goal", GOAL, "--file", _write(tmp_path, _doc()), capsys=capsys)
    code, out = _run(repo, "render", "--goal", GOAL, capsys=capsys)
    rendered = json.loads(out.out)
    assert code == 0 and rendered["omitted"] == ["i1"]
    assert rendered["text"] == imap.render_requirements(_doc())["text"]
    code, out = _run(repo, "render", "--file", _write(tmp_path, _doc(), "other.json"), capsys=capsys)
    assert json.loads(out.out)["digest"] == imap.digest(_doc())


def test_render_of_a_goal_without_a_confirmed_map_is_refused(repo, tmp_path, capsys):
    code, out = _run(repo, "render", "--goal", GOAL, capsys=capsys)
    assert code == 2 and json.loads(out.out)["error"] == "no_confirmed_map"


def test_validate_needs_no_goal_and_reports_each_error(tmp_path, capsys):
    bad = _doc()
    bad["scope"]["write"] = ["/abs.py"]
    path = _write(tmp_path, bad, "bad.json")
    code = cli.main(["instruction", "validate", "--file", path, "--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 1 and report["valid"] is False
    assert "scope.write entry '/abs.py' must be repo-relative" in report["errors"]
    good = _write(tmp_path, _doc(), "good.json")
    assert cli.main(["instruction", "validate", "--file", good, "--json"]) == 0


def test_validate_in_proposal_mode_lists_criteria_without_a_check(tmp_path, capsys):
    doc = _doc()
    doc["acceptance"][0]["verified_by"] = []
    path = _write(tmp_path, doc, "gap.json")
    assert cli.main(["instruction", "validate", "--file", path, "--proposal", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["incomplete_acceptance"] == ["a1"] and report["mode"] == "proposal"
    assert cli.main(["instruction", "validate", "--file", path, "--json"]) == 1


def test_an_unreadable_or_non_json_file_is_refused_with_its_name(repo, tmp_path, capsys):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    code, out = _run(repo, "set", "--goal", GOAL, "--file", str(broken), capsys=capsys)
    assert code == 2 and "is not JSON" in json.loads(out.out)["message"]
    code, out = _run(repo, "set", "--goal", GOAL, "--file", str(tmp_path / "missing.json"), capsys=capsys)
    assert code == 2 and "cannot read" in json.loads(out.out)["message"]


def test_a_file_over_the_size_limit_is_refused_before_it_is_parsed(repo, tmp_path, capsys):
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (imap.MAX_MAP_BYTES + 1))
    code, out = _run(repo, "set", "--goal", GOAL, "--file", str(big), capsys=capsys)
    assert code == 2 and "larger than" in json.loads(out.out)["message"]


def test_an_unknown_goal_is_refused(repo, tmp_path, capsys):
    code, out = _run(repo, "show", "--goal", "no-such-goal", capsys=capsys)
    assert code == 2 and json.loads(out.out)["error"] == "goal_not_found"


def test_the_human_output_names_the_confirm_command(repo, tmp_path, capsys):
    code = cli.main(["instruction", "set", "--goal", GOAL, "--file", _write(tmp_path, _doc()),
                     "--proposal", "--root", str(repo)])
    text = capsys.readouterr().out
    assert code == 0 and "ozagia instruction confirm --goal goal-cli --digest " in text
    code = cli.main(["instruction", "show", "--goal", GOAL, "--root", str(repo)])
    assert code == 0 and "Proposal awaiting confirmation" in capsys.readouterr().out


def test_the_command_is_registered_on_the_ozagia_entry_point():
    parser_help = cli.build_parser().format_help()
    assert "instruction" in parser_help


def test_the_content_store_holds_the_map_with_private_permissions(repo, tmp_path, capsys):
    import stat

    _run(repo, "set", "--goal", GOAL, "--file", _write(tmp_path, _doc()), "--proposal", capsys=capsys)
    directory = istore.content_dir(_store(repo))
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    (path,) = directory.glob("*.json")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_temp_root_is_not_touched_outside_its_state_dir(tmp_path, monkeypatch, capsys):
    root = Path(tempfile.mkdtemp(prefix="ozi2-", dir=str(tmp_path)))
    try:
        monkeypatch.setenv("OZAGIA_STATE_DIR", str(tmp_path / "state"))
        OutcomeStore(root, actor="t").submit_intent("A goal", intent_id=GOAL, idempotency_key="x")
        assert cli.main(["instruction", "show", "--goal", GOAL, "--root", str(root)]) == 0
        assert not any(p.name == "instruction_maps" for p in root.iterdir())
    finally:
        shutil.rmtree(root, ignore_errors=True)
