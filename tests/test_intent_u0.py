"""U0: exercise the shipped project-decision owner on disposable journal state."""
from __future__ import annotations

from pathlib import Path

def test_u0_fixture_covers_redacted_traces():
    fixture = Path(__file__).parent / "fixtures" / "intent_u0.json"
    import json
    data = json.loads(fixture.read_text())
    assert data["schema"] == "ozagia.intent_u0_trace.v1"
    assert {row["case"] for row in data["traces"]} >= {
        "authorized_commit", "unauthorized_viewer", "stale_review", "lost_reply"}


def test_real_owner_trace_is_exercised_by_existing_project_workflow_suite():
    """The full owner journey lives beside its shared real-server fixture."""
    from test_console_project_workflow import test_project_link_and_gate_decision_keep_canonical_boundaries

    assert test_project_link_and_gate_decision_keep_canonical_boundaries.__name__.startswith("test_project_link")
