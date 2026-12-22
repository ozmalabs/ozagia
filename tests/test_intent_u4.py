"""U4 fail-closed qualification checks on disposable local artifacts."""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from ozagia.core.intent_bridge import Binding, IntentBridge


ROOT = Path(__file__).parents[1]


def test_upstream_evidence_does_not_authorize_release():
    """Pilot reports are evidence inputs, not implicit release approval."""
    u3 = (ROOT / "docs/results/intent-u3.md").read_text()
    p2 = (ROOT / "docs/results/intent-p2.md").read_text()
    a4 = (ROOT / "docs/results/intent-a4.md").read_text()
    assert "no production integration" in u3.lower()
    assert "no production activation" in a4.lower()
    assert "no sandboxed code edit" in a4.lower()
    assert "do not enable a UI writer" in p2.lower() or "do not enable" in p2.lower()


def test_packaged_entrypoints_import_without_checkout_side_effects():
    # Exercise the import surface a wheel's console scripts rely on. Imports
    # must not create app state or bind listeners in the test process.
    modules = ("ozagia.console", "ozagia.core.intent_bridge",
               "ozagia.core.interface_intent", "ozagia.intent_views")
    for name in modules:
        assert importlib.import_module(name)


def _bridge(commit):
    spec = {"schema": "ozagia.interface_intent.project_decision.v1",
            "application": "app", "target": "target", "revision": "1",
            "task": "project.decision.record",
            "guards": ["pending_current_gate", "active_project_link"],
            "context": [{"role": role, "required": True} for role in
                        ("scope", "target", "decision", "consequences")]}
    binding = Binding("app", "target", "1", "scope", 7, "op")
    return IntentBridge(spec, {"stable_identity": True, "accessible_context": True,
                               "controls_visible": True, "keyboard_path": True},
                        binding, commit)


@pytest.mark.parametrize("bad", [
    {"kind": "confirm", "generation": 6, "operation_id": "op", "target": "target", "revision": "1"},
    {"kind": "confirm", "generation": 7, "operation_id": "other", "target": "target", "revision": "1"},
    {"kind": "confirm", "generation": 7, "operation_id": "op", "target": "wrong", "revision": "1"},
    {"kind": "confirm", "generation": 7, "operation_id": "op", "target": "target", "revision": "0"},
    {"kind": "submit", "generation": 7, "operation_id": "op", "target": "target", "revision": "1"},
])
def test_stale_or_nonconfirmation_input_is_inert(bad):
    calls = []
    bridge = _bridge(lambda op: calls.append(op) or {"operation_id": op})
    assert bridge.capture(bad) is None
    bridge.revoke()  # rollback/revocation disarms the old writer
    assert bridge.capture({"kind": "confirm", "generation": 7, "operation_id": "op",
                           "target": "target", "revision": "1"}) is None
    assert calls == []


def test_mismatched_owner_receipt_fails_closed():
    bridge = _bridge(lambda _: {"operation_id": "other", "record_id": "r"})
    with pytest.raises(ValueError, match="receipt"):
        bridge.capture({"kind": "confirm", "generation": 7, "operation_id": "op",
                        "target": "target", "revision": "1"})
