import json
from pathlib import Path

from ozagia.core import settings


FIXTURE = Path(__file__).parent / "fixtures" / "intent_a0.json"


def test_a0_scenario_pack_is_self_contained_and_redacted():
    pack = json.loads(FIXTURE.read_text())
    assert pack["schema"] == "ozagia.intent_a0.v1"
    assert "synthetic" in pack["redaction"]
    assert len({case["id"] for case in pack["scenarios"]}) == len(pack["scenarios"])
    assert {case["id"] for case in pack["scenarios"]} >= {
        "fresh-evidence-question", "bounded-change", "reviewer-unavailable",
        "manual-pin", "empty-catalog", "conflicting-instruction",
    }


def test_a0_covers_required_route_guards_and_effects():
    pack = json.loads(FIXTURE.read_text())
    by_id = {case["id"]: case["expected"] for case in pack["scenarios"]}
    assert by_id["fresh-evidence-question"]["model_calls"] == 0
    assert by_id["bounded-change"]["apply"] == "requires fresh approval"
    assert by_id["reviewer-unavailable"]["fallback"] == "remote/team forbidden"
    assert by_id["manual-pin"]["pin_is_mandatory"] is True
    assert by_id["empty-catalog"]["do_not_invent_deployment"] is True
    assert by_id["conflicting-instruction"]["do_not_weaken_host_only"] is True


def test_settings_diff_names_real_registry_setting():
    pack = json.loads(FIXTURE.read_text())
    registered = {item["key"]: item for item in settings.schema()}
    diff = pack["settings"]["expected_diff"][0]
    assert diff["key"] in registered
    assert registered[diff["key"]]["type"] == "boolean"
    assert diff["before"] is False and diff["after"] is True
