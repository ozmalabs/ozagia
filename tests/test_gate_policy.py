"""Gate assurance policy: defaults, the hash-chained journal, fail-closed reads, repair and the CLI."""
from __future__ import annotations

import io
import json
import os
import stat
import sys

import pytest

from ozagia import access_cli
from ozagia.core import gate_policy as gp


@pytest.fixture(autouse=True)
def _fresh_cache():
    gp._CACHE.clear()
    yield
    gp._CACHE.clear()


def _policy(**changes):
    base = {"decision": "confirm", "evidence": "confirm", "gates": {}}
    base.update(changes)
    return base


def _change(root, project, policy, assurance="confirm", **extra):
    return gp.change(root, project, policy, changed_by="tester", assurance=assurance, **extra)


def _journal(root):
    return gp.journal_path(root).read_text().splitlines()


def _write_journal(root, lines):
    gp.journal_path(root).write_text("\n".join(lines) + "\n")


# --------------------------------------------------------------------------- #
# defaults and validation
# --------------------------------------------------------------------------- #
def test_projects_without_a_policy_use_the_defaults_and_nothing_is_created(tmp_path):
    result = gp.effective(tmp_path, "proj")
    assert result.policy_version == "default.v0"
    assert result.policy == gp.Policy("confirm", "confirm", {})
    assert result.level_for_gate("gate-x") == "confirm"
    assert result.seq is None
    assert not (tmp_path / ".ozagia").exists()
    assert gp.listing(tmp_path) == []


@pytest.mark.parametrize("value,message", [
    ("nope", "policy must be an object"),
    ({"decision": "admin"}, "decision must be one of"),
    ({"evidence": 3}, "evidence must be one of"),
    ({"extra": 1}, "unknown fields"),
    ({"gates": []}, "gates must be an object"),
    ({"decision": "reauthenticate", "gates": {"gate-a": "confirm"}}, "may not be looser"),
    ({"gates": {"bad gate": "confirm"}}, "a gate ID is invalid"),
    ({"gates": {"gate-a": "maybe"}}, "gate gate-a must be one of"),
    ({"gates": {f"gate-{i}": "confirm" for i in range(257)}}, "at most 256 gate overrides"),
])
def test_invalid_policies_are_refused(value, message):
    with pytest.raises(gp.GatePolicyError, match=message):
        gp.normalize_policy(value)


def test_defaults_fill_missing_fields_and_overrides_are_canonical():
    policy = gp.normalize_policy({"gates": {"b": "terminal", "a": "reauthenticate"}, "decision": "reauthenticate"})
    assert policy.to_dict() == {"decision": "reauthenticate", "evidence": "confirm",
                                "gates": {"a": "reauthenticate", "b": "terminal"}}
    assert policy.level_for_gate("a") == "reauthenticate"
    assert policy.level_for_gate("unlisted") == "reauthenticate"


def test_a_gate_override_may_equal_but_not_loosen_the_decision_level():
    assert gp.normalize_policy({"decision": "confirm", "gates": {"g": "confirm"}}).level_for_gate("g") == "confirm"
    with pytest.raises(gp.GatePolicyError, match="may not be looser"):
        gp.normalize_policy({"decision": "physical", "gates": {"g": "reauthenticate"}})


# --------------------------------------------------------------------------- #
# required level
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("old,new,expected", [
    ({}, {"decision": "reauthenticate"}, "reauthenticate"),
    ({"decision": "terminal"}, {"decision": "confirm"}, "terminal"),
    ({}, {"evidence": "physical"}, "physical"),
    ({}, {"gates": {"g": "terminal"}}, "terminal"),
    ({"gates": {"g": "physical"}}, {}, "physical"),
    ({"gates": {"g": "reauthenticate"}}, {"gates": {"g": "terminal"}}, "terminal"),
    ({"decision": "reauthenticate"}, {"decision": "reauthenticate", "gates": {"g": "reauthenticate"}},
     "confirm"),
    ({}, {}, "confirm"),
    # Making a level automatic needs a fresh sign-in, whatever else the change touches.
    ({}, {"decision": "automatic"}, "reauthenticate"),
    ({"decision": "confirm"}, {"decision": "automatic"}, "reauthenticate"),
    ({}, {"evidence": "automatic"}, "reauthenticate"),
    ({"decision": "automatic"}, {"decision": "automatic", "gates": {"g": "automatic"}}, "confirm"),
    ({"decision": "automatic"}, {"decision": "automatic"}, "confirm"),
    # Leaving automatic needs the stricter of the two values, so confirm.
    ({"decision": "automatic"}, {"decision": "confirm"}, "confirm"),
    ({"decision": "automatic"}, {"decision": "automatic", "gates": {"g": "physical"}}, "physical"),
])
def test_required_level_is_the_strictest_value_the_change_touches(old, new, expected):
    assert gp.required_level(gp.normalize_policy(_policy(**old)), gp.normalize_policy(_policy(**new))) == expected


def test_switching_to_automatic_needs_reauthentication_even_for_a_confirm_owner():
    old = gp.normalize_policy(_policy())
    new = gp.normalize_policy(_policy(decision="automatic"))
    assert gp.required_level(old, new) == "reauthenticate"
    assert gp.required_level(new, old) == "confirm"


def test_lowering_a_decision_level_needs_the_stricter_old_level():
    old = gp.normalize_policy(_policy(decision="physical"))
    new = gp.normalize_policy(_policy(decision="confirm"))
    assert gp.required_level(old, new) == "physical"
    assert gp.required_level(new, old) == "physical"


def test_policy_change_digest_depends_on_project_version_and_policy():
    policy = gp.normalize_policy(_policy(decision="reauthenticate"))
    base = gp.policy_change_digest("proj", "proj.v1", policy)
    assert base == gp.policy_change_digest("proj", "proj.v1", policy)
    assert base != gp.policy_change_digest("proj", "proj.v2", policy)
    assert base != gp.policy_change_digest("other", "proj.v1", policy)
    assert base != gp.policy_change_digest("proj", "proj.v1", gp.Policy())


# --------------------------------------------------------------------------- #
# the journal and reference copy
# --------------------------------------------------------------------------- #
def test_changes_are_chained_versioned_and_mirrored_in_the_reference(tmp_path):
    first = _change(tmp_path, "proj", _policy(decision="reauthenticate"), assurance="reauthenticate")
    assert first["policy_version"] == "proj.v1" and first["seq"] == 1
    second = _change(tmp_path, "proj", _policy(decision="reauthenticate", gates={"g": "terminal"}),
                     assurance="terminal", expected_policy_version="proj.v1")
    other = _change(tmp_path, "other", _policy(evidence="reauthenticate"), assurance="reauthenticate")
    assert second["policy_version"] == "proj.v2" and other["policy_version"] == "other.v1"

    lines = [json.loads(line) for line in _journal(tmp_path)]
    assert [row["seq"] for row in lines] == [1, 2, 3]
    assert lines[0]["prev_hash"] == "0" * 64
    assert lines[1]["prev_hash"] == lines[0]["hash"] and lines[2]["prev_hash"] == lines[1]["hash"]
    assert lines[1]["hash"] == gp.line_hash(lines[1])
    assert lines[1]["schema"] == "ozagia.gate_policy_change.v1"

    reference = json.loads(gp.reference_path(tmp_path).read_text())
    assert reference["schema"] == "ozagia.gate_policy.v1"
    assert reference["projects"]["proj"] == {"policy_version": "proj.v2", "policy": lines[1]["policy"],
                                             "seq": 2, "hash": lines[1]["hash"]}
    assert reference["projects"]["other"]["seq"] == 3
    current = gp.effective(tmp_path, "proj")
    assert current.policy_version == "proj.v2" and current.level_for_gate("g") == "terminal"
    assert current.changed_by == "tester"
    assert [row.project_id for row in gp.listing(tmp_path)] == ["other", "proj"]


def test_files_are_private(tmp_path):
    _change(tmp_path, "proj", _policy(decision="reauthenticate"), assurance="reauthenticate")
    assert stat.S_IMODE(gp.journal_path(tmp_path).stat().st_mode) == 0o600
    assert stat.S_IMODE(gp.reference_path(tmp_path).stat().st_mode) == 0o600
    assert stat.S_IMODE(gp.journal_path(tmp_path).parent.stat().st_mode) == 0o700


def test_a_change_needs_assurance_at_least_the_required_level(tmp_path):
    _change(tmp_path, "proj", _policy(decision="physical"), assurance="terminal")
    with pytest.raises(gp.AssuranceTooWeak) as refused:
        _change(tmp_path, "proj", _policy(decision="confirm"), assurance="reauthenticate",
                expected_policy_version="proj.v1")
    assert refused.value.required == "physical"
    assert gp.effective(tmp_path, "proj").policy_version == "proj.v1"
    assert len(_journal(tmp_path)) == 1


def test_stale_expected_versions_and_unchanged_policies_are_refused(tmp_path):
    _change(tmp_path, "proj", _policy(decision="reauthenticate"), assurance="reauthenticate")
    with pytest.raises(gp.GatePolicyConflict, match="proj.v1"):
        _change(tmp_path, "proj", _policy(decision="confirm"), expected_policy_version="proj.v0")
    with pytest.raises(gp.GatePolicyError, match="unchanged"):
        _change(tmp_path, "proj", _policy(decision="reauthenticate"), assurance="reauthenticate")
    with pytest.raises(gp.GatePolicyError, match="changed_by"):
        gp.change(tmp_path, "proj", _policy(), changed_by="", assurance="confirm")
    with pytest.raises(gp.GatePolicyError, match="assurance"):
        _change(tmp_path, "proj", _policy(), assurance="admin")


def test_a_second_process_sees_changes_without_a_restart(tmp_path):
    assert gp.effective(tmp_path, "proj").policy_version == "default.v0"
    _change(tmp_path, "proj", _policy(decision="reauthenticate"), assurance="reauthenticate")
    assert gp.effective(tmp_path, "proj").policy_version == "proj.v1"


# --------------------------------------------------------------------------- #
# fail closed on tampering
# --------------------------------------------------------------------------- #
@pytest.fixture()
def two_changes(tmp_path):
    _change(tmp_path, "proj", _policy(decision="reauthenticate"), assurance="reauthenticate")
    _change(tmp_path, "proj", _policy(decision="terminal"), assurance="terminal",
            expected_policy_version="proj.v1")
    return tmp_path


def _edit_line(root, index, **fields):
    lines = _journal(root)
    row = json.loads(lines[index])
    row.update(fields)
    lines[index] = json.dumps(row, sort_keys=True, separators=(",", ":"))
    _write_journal(root, lines)


def test_an_edited_journal_line_is_detected(two_changes):
    _edit_line(two_changes, 0, policy={"decision": "confirm", "evidence": "confirm", "gates": {}})
    with pytest.raises(gp.GatePolicyIntegrityError, match="line 1"):
        gp.effective(two_changes, "proj")


def test_a_removed_line_breaks_the_chain(two_changes):
    _write_journal(two_changes, _journal(two_changes)[1:])
    with pytest.raises(gp.GatePolicyIntegrityError):
        gp.effective(two_changes, "proj")


def test_a_partial_last_line_is_refused(two_changes):
    raw = gp.journal_path(two_changes).read_bytes()
    gp.journal_path(two_changes).write_bytes(raw[:-20])
    with pytest.raises(gp.GatePolicyIntegrityError, match="partial line"):
        gp.effective(two_changes, "proj")


def test_a_reference_that_disagrees_with_the_journal_is_refused(two_changes):
    reference = json.loads(gp.reference_path(two_changes).read_text())
    reference["projects"]["proj"]["policy"]["decision"] = "confirm"
    gp.reference_path(two_changes).write_text(json.dumps(reference))
    with pytest.raises(gp.GatePolicyIntegrityError, match="does not match the journal"):
        gp.effective(two_changes, "proj")


def test_a_missing_reference_is_refused_while_the_journal_has_entries(two_changes):
    gp.reference_path(two_changes).unlink()
    with pytest.raises(gp.GatePolicyIntegrityError, match="reference file is missing"):
        gp.effective(two_changes, "proj")


def test_a_missing_journal_is_refused_while_the_reference_exists(two_changes):
    gp.journal_path(two_changes).unlink()
    with pytest.raises(gp.GatePolicyIntegrityError):
        gp.effective(two_changes, "proj")


def test_a_symlinked_journal_is_refused(tmp_path, two_changes):
    real = tmp_path / "elsewhere.jsonl"
    real.write_bytes(gp.journal_path(two_changes).read_bytes())
    gp.journal_path(two_changes).unlink()
    os.symlink(real, gp.journal_path(two_changes))
    with pytest.raises(gp.GatePolicyIntegrityError):
        gp.effective(two_changes, "proj")


def test_changes_are_refused_while_the_chain_is_broken(two_changes):
    _edit_line(two_changes, 0, changed_by="someone-else")
    with pytest.raises(gp.GatePolicyIntegrityError):
        _change(two_changes, "proj", _policy(), assurance="confirm", expected_policy_version="proj.v2")


def test_a_change_to_the_reference_is_seen_even_when_it_was_cached(two_changes):
    assert gp.effective(two_changes, "proj").policy_version == "proj.v2"
    reference = json.loads(gp.reference_path(two_changes).read_text())
    reference["projects"]["proj"]["seq"] = 99
    gp.reference_path(two_changes).write_text(json.dumps(reference))
    with pytest.raises(gp.GatePolicyIntegrityError):
        gp.effective(two_changes, "proj")


def test_repair_rebuilds_a_reference_from_a_valid_chain(two_changes):
    gp.reference_path(two_changes).write_text("{}")
    with pytest.raises(gp.GatePolicyIntegrityError):
        gp.effective(two_changes, "proj")
    result = gp.repair(two_changes)
    assert (result["status"], result["projects"]) == ("repaired", 1)
    assert result["changes"] == [{"project_id": "proj", "before": None, "after": "proj.v2"}]
    assert gp.effective(two_changes, "proj").policy_version == "proj.v2"
    assert gp.repair(two_changes)["status"] == "unchanged"


def test_repair_refuses_a_journal_that_lost_its_last_change(two_changes):
    path = gp.journal_path(two_changes)
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join(lines[:-1]))   # still a valid chain, one change short
    before = gp.reference_path(two_changes).read_bytes()
    with pytest.raises(gp.GatePolicyIntegrityError, match="does not hold"):
        gp.repair(two_changes)
    assert gp.reference_path(two_changes).read_bytes() == before


def test_repair_refuses_a_broken_chain_and_changes_nothing(two_changes):
    _edit_line(two_changes, 0, changed_by="someone-else")
    before = gp.reference_path(two_changes).read_bytes()
    with pytest.raises(gp.GatePolicyIntegrityError):
        gp.repair(two_changes)
    assert gp.reference_path(two_changes).read_bytes() == before


def test_repair_refuses_a_reference_without_a_journal(two_changes):
    gp.journal_path(two_changes).unlink()
    with pytest.raises(gp.GatePolicyIntegrityError, match="nothing was changed"):
        gp.repair(two_changes)


def test_repair_with_nothing_recorded_is_a_no_op(tmp_path):
    assert gp.repair(tmp_path)["status"] == "no_policy"
    assert not gp.reference_path(tmp_path).exists()


# --------------------------------------------------------------------------- #
# the terminal CLI
# --------------------------------------------------------------------------- #
class _Terminal(io.StringIO):
    def __init__(self, answer: str = "") -> None:
        super().__init__(answer)
        self.written = ""

    def isatty(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self.written += text
        return len(text)

    def flush(self) -> None:
        pass


def test_policy_show_lists_defaults_and_recorded_policies(tmp_path, capsys):
    assert access_cli.main(["--root", str(tmp_path), "policy", "show"]) == 0
    assert "defaults" in capsys.readouterr().out
    _change(tmp_path, "proj", _policy(decision="reauthenticate", gates={"g": "terminal"}),
            assurance="terminal")
    assert access_cli.main(["--root", str(tmp_path), "policy", "show", "--project", "proj"]) == 0
    out = capsys.readouterr().out
    assert "proj.v1" in out and "decision=reauthenticate" in out and "g=terminal" in out


def test_policy_set_needs_a_terminal(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("CHANGE POLICY proj\n"))
    assert access_cli.main(["--root", str(tmp_path), "policy", "set", "--project", "proj",
                            "--decision", "reauthenticate"]) == 2
    assert "interactive terminal" in capsys.readouterr().err
    assert not gp.journal_path(tmp_path).exists()


def test_policy_set_records_terminal_assurance_after_the_typed_phrase(tmp_path, monkeypatch):
    stdin, stderr = _Terminal("CHANGE POLICY proj\n"), _Terminal()
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stderr", stderr)
    assert access_cli.main(["--root", str(tmp_path), "policy", "set", "--project", "proj",
                            "--decision", "reauthenticate", "--gate", "gate-release=terminal"]) == 0
    assert "CHANGE POLICY proj" in stderr.written
    row = json.loads(_journal(tmp_path)[0])
    assert row["policy_version"] == "proj.v1" and row["assurance"] == "terminal"
    assert row["changed_by"] == f"local-tty-uid:{os.getuid()}"
    assert row["policy"] == {"decision": "reauthenticate", "evidence": "confirm",
                             "gates": {"gate-release": "terminal"}}


def test_policy_set_refuses_a_wrong_phrase(tmp_path, monkeypatch):
    stderr = _Terminal()
    monkeypatch.setattr(sys, "stdin", _Terminal("CHANGE POLICY other\n"))
    monkeypatch.setattr(sys, "stderr", stderr)
    assert access_cli.main(["--root", str(tmp_path), "policy", "set", "--project", "proj",
                            "--decision", "reauthenticate"]) == 2
    assert "did not match" in stderr.written
    assert not gp.journal_path(tmp_path).exists()


def test_policy_set_rejects_a_loosened_gate_and_empty_changes(tmp_path, monkeypatch):
    stderr = _Terminal()
    monkeypatch.setattr(sys, "stdin", _Terminal())
    monkeypatch.setattr(sys, "stderr", stderr)
    assert access_cli.main(["--root", str(tmp_path), "policy", "set", "--project", "proj",
                            "--decision", "physical", "--gate", "g=confirm"]) == 2
    assert "may not be looser" in stderr.written
    assert access_cli.main(["--root", str(tmp_path), "policy", "set", "--project", "proj"]) == 2
    assert "nothing to change" in stderr.written


def test_policy_set_can_remove_an_override(tmp_path, monkeypatch):
    _change(tmp_path, "proj", _policy(gates={"g": "terminal"}), assurance="terminal")
    monkeypatch.setattr(sys, "stdin", _Terminal("CHANGE POLICY proj\n"))
    monkeypatch.setattr(sys, "stderr", _Terminal())
    assert access_cli.main(["--root", str(tmp_path), "policy", "set", "--project", "proj",
                            "--clear-gate", "g"]) == 0
    assert gp.effective(tmp_path, "proj").policy.gates == {}
    assert gp.effective(tmp_path, "proj").policy_version == "proj.v2"


def test_policy_repair_reports_its_status(tmp_path, capsys):
    _change(tmp_path, "proj", _policy(decision="reauthenticate"), assurance="reauthenticate")
    gp.reference_path(tmp_path).write_text("{}")
    assert access_cli.main(["--root", str(tmp_path), "policy", "repair"]) == 0
    assert "repaired" in capsys.readouterr().out
    assert access_cli.main(["--root", str(tmp_path), "policy", "repair"]) == 0
    assert "unchanged" in capsys.readouterr().out


def test_policy_show_reports_integrity_failures_as_errors(two_changes, monkeypatch):
    stderr = _Terminal()
    monkeypatch.setattr(sys, "stderr", stderr)
    _edit_line(two_changes, 0, changed_by="x")
    assert access_cli.main(["--root", str(two_changes), "policy", "show"]) == 2
    assert "error:" in stderr.written
