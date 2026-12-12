"""`ozagia instruction check`, and the carry lines of `show`, through the real command.

Exit codes: 0 when the map has no blocking finding (warnings included), 1 when it is invalid or has a
blocking finding, 2 when the request is refused or the goal has no map.
"""
from __future__ import annotations

import json

import pytest

from ozagia import cli
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes import OutcomeStore

GOAL = "goal-check"


def _doc(**changes):
    doc = {
        "schema": imap.SCHEMA, "id": "parser-fix", "goal": "Make the parser reject duplicate keys.",
        "scope": {"write": ["src/parser.py"], "read_only": ["docs/**"], "forbidden": []},
        "invariants": [{"id": "i1", "text": "Never silently drop a key"}],
        "decisions": [], "acceptance": [{"id": "a1", "criterion": "duplicates are rejected",
                                         "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_parser.py"}],
        "questions": [], "rationale": {},
    }
    doc.update(changes)
    return doc


def _blocked():
    doc = _doc()
    doc["scope"]["write"] = ["src/parser.py", "docs/private/x.md"]
    doc["scope"]["forbidden"] = ["docs/private/*"]
    return doc


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("USER", "tester")
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Reject duplicate keys", intent_id=GOAL, idempotency_key="check-goal")
    store.link_project(GOAL, "proj", primary=True, idempotency_key="check-link")
    return root


def _write(tmp_path, doc, name="map.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


def _run(root, *argv, capsys):
    code = cli.main(["instruction", *argv, "--root", str(root), "--json"])
    return code, json.loads(capsys.readouterr().out or "null")


def _store(root):
    return OutcomeStore(root, actor="tester")


def _revision(root):
    return _store(root).read_snapshot().intent(GOAL).revision_hash


def _propose(root, doc):
    return istore.set_map(_store(root), GOAL, doc, mode=istore.PROPOSAL, expected_revision_hash=_revision(root),
                          idempotency_key=f"p-{imap.digest(doc)[:8]}", actor="compiler")


def test_check_of_a_clean_file_exits_0(tmp_path, repo, capsys):
    code, out = _run(repo, "check", "--file", _write(tmp_path, _doc()), capsys=capsys)
    assert code == 0 and out["ok"] is True and out["findings"] == []
    assert out["digest"] == imap.digest(_doc())


def test_check_of_a_blocked_file_exits_1_and_names_the_finding(tmp_path, repo, capsys):
    code, out = _run(repo, "check", "--file", _write(tmp_path, _blocked()), capsys=capsys)
    assert code == 1 and out["ok"] is False
    assert [item["code"] for item in out["findings"]] == ["scope_conflict"]
    assert out["findings"][0]["severity"] == "block"


def test_check_of_a_file_with_only_warnings_exits_0(tmp_path, repo, capsys):
    doc = _doc(checks=[], acceptance=[{"id": "a1", "criterion": "x", "verified_by": ["tests/test_parser.py"]}])
    code, out = _run(repo, "check", "--file", _write(tmp_path, doc), capsys=capsys)
    assert code == 0 and out["ok"] is True
    assert [item["severity"] for item in out["findings"]] == ["warn"]


def test_check_of_an_invalid_file_exits_1(tmp_path, repo, capsys):
    bad = _doc(schema="wrong")
    code, out = _run(repo, "check", "--file", _write(tmp_path, bad), capsys=capsys)
    assert code == 1 and out["ok"] is False and out["errors"]


def test_check_of_a_goal_checks_the_map_waiting_for_confirmation(repo, capsys):
    _propose(repo, _blocked())
    code, out = _run(repo, "check", "--goal", GOAL, capsys=capsys)
    assert code == 1 and out["status"] == "pending"
    assert out["findings"][0]["code"] == "scope_conflict"


def test_check_of_a_goal_with_a_clean_confirmed_map_exits_0(repo, capsys):
    _propose(repo, _doc())
    digest = imap.digest(_doc())
    istore.confirm(_store(repo), GOAL, digest=digest, expected_revision_hash=_revision(repo),
                   idempotency_key="confirm-clean", actor="owner")
    code, out = _run(repo, "check", "--goal", GOAL, capsys=capsys)
    assert code == 0 and out["status"] == "confirmed" and out["digest"] == digest


def test_check_of_a_goal_without_a_map_is_refused_with_exit_2(repo, capsys):
    code, out = _run(repo, "check", "--goal", GOAL, capsys=capsys)
    assert code == 2 and out["error"] == "no_map"


def test_check_needs_exactly_one_source(repo, tmp_path):
    with pytest.raises(SystemExit) as caught:
        cli.main(["instruction", "check", "--file", "a.json", "--goal", GOAL, "--root", str(repo)])
    assert caught.value.code == 2


def test_confirm_of_a_blocked_proposal_is_refused_with_exit_2(repo, capsys):
    doc = _blocked()
    _propose(repo, doc)
    code, out = _run(repo, "confirm", "--goal", GOAL, "--digest", imap.digest(doc), capsys=capsys)
    assert code == 2 and out["error"] == "dispatch_blocked"


def test_show_reports_a_carried_forward_proposal_and_the_confirm_that_takes_it(repo, capsys):
    digest = imap.digest(_doc())
    istore.set_map(_store(repo), GOAL, _doc(), mode=istore.CONFIRMED, expected_revision_hash=_revision(repo),
                   idempotency_key="cli-set", actor="owner")
    _store(repo).revise_intent(GOAL, "Reject duplicate keys in every format.", criteria=[], reason="steered",
                               idempotency_key="cli-rev", actor="tester")
    code, out = _run(repo, "show", "--goal", GOAL, capsys=capsys)
    assert code == 0
    assert out["carry"]["recorded"] is False and out["carry"]["digest"] == digest
    assert out["shown_prose"] and "Goal" in out["shown_prose"]
    lines = out["carry"]["changes"]
    assert any("requested outcome changed" in line for line in lines)


def test_confirm_takes_a_carried_map_in_one_command(repo, capsys):
    digest = imap.digest(_doc())
    istore.set_map(_store(repo), GOAL, _doc(), mode=istore.CONFIRMED, expected_revision_hash=_revision(repo),
                   idempotency_key="cli-set", actor="owner")
    _store(repo).revise_intent(GOAL, "Reject duplicate keys in every format.", criteria=[], reason="steered",
                               idempotency_key="cli-rev", actor="tester")
    code, out = _run(repo, "confirm", "--goal", GOAL, "--digest", digest, capsys=capsys)
    assert code == 0 and out["changed"] is True
    assert istore.effective_digest(_store(repo), GOAL) == digest


def test_show_lines_for_a_carry_are_printed_in_text_mode(repo, capsys):
    istore.set_map(_store(repo), GOAL, _doc(), mode=istore.CONFIRMED, expected_revision_hash=_revision(repo),
                   idempotency_key="cli-set", actor="owner")
    _store(repo).revise_intent(GOAL, "Reject duplicate keys in every format.", criteria=[], reason="steered",
                               idempotency_key="cli-rev", actor="tester")
    assert cli.main(["instruction", "show", "--goal", GOAL, "--root", str(repo)]) == 0
    text = capsys.readouterr().out
    assert "Carried forward from revision 1" in text
    assert f"ozagia instruction confirm --goal {GOAL} --digest {imap.digest(_doc())}" in text
