"""U3 host projection and trace parity checks (read-only)."""
import json
from pathlib import Path

import pytest

from ozagia.intent_views import compare_intent_trace, project_intent_views


@pytest.fixture
def intent():
    return json.loads((Path(__file__).parent / "fixtures/intent_u3_views.json").read_text())


def test_independent_hosts_project_same_contract(intent):
    hosts = [project_intent_views(intent, name) for name in
             ("ozma-widget-ir", "ratatui", "leptos", "cli")]
    for view in hosts:
        assert view["task"] == "project.decision.record"
        assert view["target"] == "gate:fixture-17"
        assert view["revision"] == "4"
        assert view["phases"] == hosts[0]["phases"]
        assert view["outcomes"] == hosts[0]["outcomes"]
        assert view["writable"] is False
    assert hosts[0]["native_contract"] is False
    assert hosts[-1]["interactive_confirmation"] is False


def test_unknown_and_assurance_gap_stays_read_only(intent):
    intent["cases"]["admitted_for_presentation"]["operation_state"] = "unknown"
    view = project_intent_views(intent, "cli")
    assert not view["admitted_for_presentation"]
    assert not view["writable"]


def test_shared_trace_parity_and_no_effects():
    events = [{"phase": "inspect", "target": "gate:a", "revision": "4", "effect_count": 0},
              {"phase": "unknown", "target": "gate:a", "revision": "4", "outcome": "unknown", "effect_count": 0}]
    assert compare_intent_trace(events) == compare_intent_trace(events)
    assert compare_intent_trace(events)["effect_count"] == 0
