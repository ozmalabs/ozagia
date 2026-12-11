"""The run policy inside the gate policy: fields, presets, loosening rules, journals and the CLI."""
from __future__ import annotations

import json

import pytest

from ozagia import access_cli
from ozagia.core import gate_policy as gp


@pytest.fixture(autouse=True)
def _fresh_cache():
    gp._CACHE.clear()
    yield
    gp._CACHE.clear()


def _policy(runs=None, **changes):
    base = {"decision": "confirm", "evidence": "confirm", "gates": {}}
    if runs is not None:
        base["runs"] = runs
    base.update(changes)
    return base


def _pol(runs=None):
    return gp.normalize_policy(_policy(runs))


# --------------------------------------------------------------------------- #
# defaults, presets and validation
# --------------------------------------------------------------------------- #
def test_the_run_defaults_are_single_user_and_absent_from_the_canonical_form():
    default = gp.RunPolicy()
    assert default.to_dict() == {"start": "owner", "approval": "none", "level": "confirm",
                                 "quota_required": False}
    assert default.is_default
    # Default runs are not written, so every existing journal line keeps its hash.
    assert "runs" not in gp.Policy().to_dict()
    assert gp.normalize_policy(_policy({"start": "owner"})).to_dict() == _policy()


def test_presets_are_the_three_intents_and_write_the_same_fields():
    assert gp.RUN_PRESETS["single-user"] == gp.RunPolicy()
    assert gp.RUN_PRESETS["team"] == gp.RunPolicy("contributor", "approver", "confirm", False)
    assert gp.RUN_PRESETS["open"] == gp.RunPolicy("contributor", "none", "confirm", False)
    assert set(gp.RUN_PRESET_TEXT) == set(gp.RUN_PRESETS)


def test_fields_combine_freely_beyond_the_presets():
    combo = gp.RunPolicy(start="contributor", approval="none", level="physical", quota_required=True)
    policy = gp.normalize_policy(_policy(combo.to_dict()))
    assert policy.runs == combo
    assert gp.normalize_policy(policy.to_dict()) == policy


@pytest.mark.parametrize("runs,message", [
    ("nope", "runs must be an object"),
    ({"start": "viewer"}, "runs.start must be one of"),
    ({"start": "system"}, "runs.start must be one of"),
    ({"approval": "always"}, "runs.approval must be one of"),
    ({"level": "terminal"}, "runs.level must be one of"),
    ({"level": "automatic"}, "runs.level must be one of"),
    ({"quota_required": "yes"}, "runs.quota_required must be true or false"),
    ({"quota_required": 1}, "runs.quota_required must be true or false"),
    ({"preset": "team"}, "runs has unknown fields"),
])
def test_invalid_run_fields_are_refused(runs, message):
    with pytest.raises(gp.GatePolicyError, match=message):
        gp.normalize_policy(_policy(runs))


def test_a_default_policy_line_has_no_runs_key_and_still_verifies(tmp_path):
    first = gp.change(tmp_path, "proj", _policy(decision="reauthenticate"), changed_by="tester",
                      assurance="terminal", now_ms=1000)
    # Lines written before the runs key existed look like this one; the chain must still verify.
    rows = [json.loads(line) for line in gp.journal_path(tmp_path).read_text().splitlines()]
    assert rows[0]["policy"] == {"decision": "reauthenticate", "evidence": "confirm", "gates": {}}
    assert first["policy_version"] == "proj.v1"
    assert gp.effective(tmp_path, "proj").runs == gp.RunPolicy()


def test_a_journal_line_with_a_default_runs_object_is_not_canonical(tmp_path):
    gp.change(tmp_path, "proj", _policy(decision="reauthenticate"), changed_by="tester",
              assurance="terminal", now_ms=1000)
    rows = [json.loads(line) for line in gp.journal_path(tmp_path).read_text().splitlines()]
    rows[0]["policy"]["runs"] = gp.RunPolicy().to_dict()
    rows[0]["hash"] = gp.line_hash(rows[0])
    gp.journal_path(tmp_path).write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    gp._CACHE.clear()
    with pytest.raises(gp.GatePolicyIntegrityError, match="canonical"):
        gp.effective(tmp_path, "proj")


# --------------------------------------------------------------------------- #
# required assurance for changes to the run policy
# --------------------------------------------------------------------------- #
DEFAULT = gp.normalize_policy(_policy())


@pytest.mark.parametrize("target", [
    gp.RUN_PRESETS["open"],
    gp.RUN_PRESETS["team"],
    gp.RunPolicy(start="approver"),
    gp.RunPolicy(level="confirm", quota_required=False, approval="none", start="approver"),
])
def test_loosening_the_run_policy_needs_reauthentication(target):
    assert gp.required_level(DEFAULT, _pol(target.to_dict())) == "reauthenticate"


def test_loosening_takes_the_stricter_run_level_when_it_is_higher():
    physical_strict = gp.RunPolicy(start="owner", approval="none", level="physical", quota_required=False)
    loosened = gp.RunPolicy(start="owner", approval="none", level="confirm", quota_required=False)
    assert gp.required_level(_pol(physical_strict.to_dict()), _pol(loosened.to_dict())) == "physical"
    # The same loosening when the old level is only reauthenticate needs reauthenticate.
    assert gp.required_level(_pol(gp.RunPolicy(level="reauthenticate").to_dict()),
                             _pol(loosened.to_dict())) == "reauthenticate"


def test_dropping_the_quota_requirement_counts_as_loosening():
    with_quota = gp.RunPolicy(quota_required=True)
    assert gp.required_level(_pol(with_quota.to_dict()), DEFAULT) == "reauthenticate"


@pytest.mark.parametrize("target", [
    gp.RunPolicy(start="owner"),
    gp.RunPolicy(start="approver"),
    gp.RunPolicy(approval="approver"),
    gp.RunPolicy(level="reauthenticate"),
    gp.RunPolicy(level="physical"),
    gp.RunPolicy(quota_required=True),
])
def test_tightening_the_run_policy_needs_only_confirm(target):
    loose = gp.RunPolicy(start="contributor", approval="none", level="confirm", quota_required=False)
    assert gp.required_level(_pol(loose.to_dict()), _pol(target.to_dict())) == "confirm"


def test_a_run_change_is_recorded_only_at_the_level_it_needs(tmp_path):
    with pytest.raises(gp.AssuranceTooWeak) as weak:
        gp.change(tmp_path, "proj", _policy(gp.RUN_PRESETS["open"].to_dict()),
                  changed_by="tester", assurance="confirm")
    assert weak.value.required == "reauthenticate"
    result = gp.change(tmp_path, "proj", _policy(gp.RUN_PRESETS["open"].to_dict()),
                       changed_by="tester", assurance="reauthenticate")
    assert result["required_level"] == "reauthenticate"
    assert gp.effective(tmp_path, "proj").runs == gp.RUN_PRESETS["open"]


def test_the_policy_digest_changes_with_the_run_fields():
    base = gp.policy_change_digest("proj", "proj.v1", _pol(gp.RUN_PRESETS["team"].to_dict()))
    other = gp.policy_change_digest("proj", "proj.v1", _pol(gp.RUN_PRESETS["open"].to_dict()))
    assert base != other


# --------------------------------------------------------------------------- #
# the CLI
# --------------------------------------------------------------------------- #
def _set(root, *args):
    return access_cli.main(["--root", str(root), "policy", "set", "--project", "proj", *args])


def test_the_cli_sets_a_preset_and_refuses_without_a_terminal(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    assert _set(tmp_path, "--runs-preset", "team") == 2
    assert "need an interactive terminal" in capsys.readouterr().err


def test_field_flags_override_the_preset_and_the_show_line_names_them(tmp_path, capsys):
    gp.change(tmp_path, "proj", _policy(gp.RUN_PRESETS["team"].to_dict()), changed_by="tester",
              assurance="terminal")
    row = gp.effective(tmp_path, "proj")
    assert row.runs == gp.RUN_PRESETS["team"]
    code = access_cli.main(["--root", str(tmp_path), "policy", "show", "--project", "proj"])
    assert code == 0
    assert "runs: start=contributor approval=approver level=confirm quota_required=no" in capsys.readouterr().out


def test_a_set_with_no_change_names_the_run_options(tmp_path, capsys):
    assert _set(tmp_path, "--runs-preset", "single-user") == 2
    assert "a --runs option" in capsys.readouterr().err


def _grant(root, subject, *extra):
    return access_cli.main(["--root", str(root), "grant", "--issuer", "https://idp.example/",
                            "--subject", subject, "--project", "proj", "--role", "contributor", *extra])


def test_granting_a_second_person_offers_team_runs_and_switches_on_yes(tmp_path, monkeypatch):
    import sys

    from tests.test_gate_policy import _Terminal

    assert _grant(tmp_path, "alice") == 0          # one person: nothing to offer
    stderr = _Terminal()
    monkeypatch.setattr(sys, "stdin", _Terminal("y\n"))
    monkeypatch.setattr(sys, "stderr", stderr)
    assert _grant(tmp_path, "bob") == 0
    assert "Switch to team" in stderr.written
    assert gp.effective(tmp_path, "proj").runs == gp.RUN_PRESETS["team"]


def test_declining_the_offer_keeps_single_user(tmp_path, monkeypatch):
    import sys

    from tests.test_gate_policy import _Terminal

    _grant(tmp_path, "alice")
    monkeypatch.setattr(sys, "stdin", _Terminal("\n"))
    monkeypatch.setattr(sys, "stderr", _Terminal())
    assert _grant(tmp_path, "bob") == 0
    assert gp.effective(tmp_path, "proj").runs == gp.RunPolicy()


def test_without_a_terminal_the_grant_says_how_to_switch_in_one_step(tmp_path, capsys):
    _grant(tmp_path, "alice")
    assert _grant(tmp_path, "bob") == 0
    assert "--runs-preset team" in capsys.readouterr().out
    assert gp.effective(tmp_path, "proj").runs == gp.RunPolicy()


def test_a_grant_can_set_the_runs_preset_in_the_same_step(tmp_path, capsys):
    assert _grant(tmp_path, "alice", "--runs-preset", "team") == 0
    assert gp.effective(tmp_path, "proj").runs == gp.RUN_PRESETS["team"]
    assert "team preset" in capsys.readouterr().out


def test_a_failed_policy_write_after_the_offer_never_turns_the_grant_into_an_error(tmp_path, monkeypatch, capsys):
    import sys

    from ozagia import access_cli
    from tests.test_gate_policy import _Terminal

    _grant(tmp_path, "alice")

    def broken(*_args, **_kwargs):
        raise gp.GatePolicyError("the gate policy journal failed its integrity check")

    stderr = _Terminal()
    monkeypatch.setattr(access_cli, "_apply_runs_preset", broken)
    monkeypatch.setattr(sys, "stdin", _Terminal("y\n"))
    monkeypatch.setattr(sys, "stderr", stderr)
    assert _grant(tmp_path, "bob") == 0
    assert "the grant was recorded" in stderr.written
    assert gp.effective(tmp_path, "proj").runs == gp.RunPolicy()


def test_a_grant_whose_requested_preset_fails_keeps_the_grant_and_exits_non_zero(
        tmp_path, monkeypatch, capsys):
    from ozagia import access_cli

    def broken(*_args, **_kwargs):
        raise gp.GatePolicyError("the gate policy journal failed its integrity check")

    monkeypatch.setattr(access_cli, "_apply_runs_preset", broken)
    assert _grant(tmp_path, "alice", "--runs-preset", "team") == 1
    from ozagia.core import access
    assert access.grants_for(tmp_path, "https://idp.example/", "alice").allows("proj", "contributor")
    err = capsys.readouterr().err
    assert "the grant was recorded" in err and "--runs-preset team" in err
    assert gp.effective(tmp_path, "proj").runs == gp.RunPolicy()
