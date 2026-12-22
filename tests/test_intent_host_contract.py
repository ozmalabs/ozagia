"""Cross-runtime parity; point OZAGIA_INTENT_HOST at a locked build of the Rust pilot."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from ozagia.intent_views import project_intent_views


@pytest.mark.skipif(not os.getenv("OZAGIA_INTENT_HOST"), reason="requires Rust intent host binary")
@pytest.mark.parametrize("case", ["current", "unknown", "missing_guard", "missing_context"])
def test_ratatui_decision_projection(tmp_path, case):
    intent = json.loads((Path(__file__).parent / "fixtures/intent_u3_views.json").read_text())
    if case == "unknown":
        intent["cases"]["admitted_for_presentation"]["operation_state"] = "unknown"
        intent["target"] = "Presentation: admitted"
    elif case == "missing_guard":
        intent["guards"] = []
    elif case == "missing_context":
        intent["context"] = []
    path = tmp_path / "decision.json"
    path.write_text(json.dumps(intent))
    rust = json.loads(subprocess.check_output([os.environ["OZAGIA_INTENT_HOST"], str(path)], timeout=10))
    python = project_intent_views(intent, "ratatui")
    for key in ("task", "target", "revision", "phases", "outcomes", "admitted_for_presentation",
                "writable", "layout", "sections"):
        assert rust[key] == python[key]
    assert rust["admitted_for_presentation"] is (case == "current")
    assert f"Target: {intent['target']}" in rust["rendered"]
    assert f"Revision: {intent['revision']}" in rust["rendered"]
    assert all(phase in rust["rendered"] for phase in intent["phases"])
    assert "Read only" in rust["rendered"]
