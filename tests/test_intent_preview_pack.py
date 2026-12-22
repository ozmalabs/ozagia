import json
from pathlib import Path

import pytest

from ozagia.intent_preview import main, preview


def test_cli_applies_standing_instruction_and_overrides(capsys):
    fixture = Path(__file__).parent / "fixtures/intent_a0.json"
    assert main([str(fixture)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["actual_model_calls"] == 0 and not report["dispatch"]
    routes = {row["id"]: row for row in report["scenarios"]}
    assert routes["bounded-change"]["deployment"] == "local/change"
    assert routes["manual-pin"]["route"] == "pinned"
    assert routes["fresh-evidence-question"]["route"] == "reuse_evidence"
    for name in ("reviewer-unavailable", "empty-catalog", "conflicting-instruction"):
        assert routes[name]["route"] == "blocked"
    assert routes["conflicting-instruction"]["policy_blocked"]


def test_unrecognized_policy_formats_are_not_silently_ignored():
    with pytest.raises(ValueError, match="schema"):
        preview({"standing_instruction": {}})
    with pytest.raises(ValueError, match="strength"):
        preview({"rules": [{"kind": "other"}]})


@pytest.mark.parametrize("pin", [None, "local"])
def test_preview_requires_cost_bound_under_cap(pin):
    row = {"id": "local", "available": True, "capabilities": ["answer"]}
    doc = {"catalog": {"revision": "r", "deployments": [row]}, "pin": pin,
           "rules": [{"key": "budget_cap", "kind": "mandatory", "value": 3}]}
    for cost in (None, -1, True, 4):
        row["max_cost"] = cost
        assert preview(doc)["route"] == "blocked"
    row["max_cost"] = 3
    assert preview(doc)["deployment"] == "local"
