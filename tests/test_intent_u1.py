"""U1 contract and reusable host-admission checks."""
from __future__ import annotations

import json
from pathlib import Path

from ozagia.core.interface_intent import SCHEMA, admit_host, validate_intent


def fixture():
    return json.loads((Path(__file__).parent / "fixtures" / "intent_u1.json").read_text())


def test_fixture_validates_and_host_is_admitted_for_presentation():
    data = fixture()
    assert data["schema"] == SCHEMA
    assert validate_intent(data) == ()
    admission = admit_host(data, data["cases"]["admitted_for_presentation"])
    assert admission.admitted and not admission.writable


def test_unknown_operation_is_read_only():
    data = fixture()
    result = admit_host(data, data["cases"]["unresolved_read_only"])
    assert not result.admitted
    assert "unresolved_operation_read_only" in result.reasons
    assert not result.writable


def test_dangling_identity_stale_revision_and_missing_guard_refused():
    data = fixture()
    data["target"] = ""
    data["revision"] = "old"
    data["guards"].remove("pending_current_gate")
    errors = validate_intent(data)
    assert {"missing_target", "invalid_revision", "insufficient_control_guards"} <= set(errors)


def test_host_without_stable_identity_or_accessible_context_refused():
    data = fixture()
    result = admit_host(data, {"stable_identity": False, "accessible_context": False,
                               "controls_visible": True, "keyboard_path": True})
    assert not result.admitted
    assert "host_lacks_stable_identity" in result.reasons
    assert "host_cannot_present_required_context" in result.reasons


def test_control_guard_and_context_are_required():
    data = fixture()
    data["context"] = [{"role": "target", "required": True}]
    errors = validate_intent(data)
    assert "incomplete_accessible_context" in errors
    host = admit_host(fixture(), {"stable_identity": True, "accessible_context": True,
                                  "controls_visible": False, "keyboard_path": True})
    assert "control_guards_not_demonstrated" in host.reasons
