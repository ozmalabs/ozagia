"""Offline schema checks for the read-only Dev Manager pilot contract."""

from __future__ import annotations

import copy

import pytest

from ozagia.integrations.outcomes.dev_manager import (
    CONTRACT_SCHEMA,
    AdapterConfigurationError,
    AuditUnavailableError,
    BindingError,
    DevManagerOutcomesAdapter,
    _safe_reference,
    validate_binding,
)

REVISION = "1" * 64  # offline Ozagia intent revision; not a live host grant
REPOSITORY_REVISION = "4e3d97e01922f4a87d783401620ce703f0e5320b"
ATTEMPT_ID = "bfb94d1f-cdd0-4077-8ac5-284dc3f6e414"


@pytest.fixture
def binding() -> dict[str, object]:
    return {
        "schema": CONTRACT_SCHEMA,
        "intent": {"intent_id": "intent-pilot-task-332", "revision_hash": REVISION},
        "work_item": {
            "work_id": "2346", "task_id": "332",
            "intent_id": "intent-pilot-task-332",
            "revision_hash": REVISION, "attempt_id": ATTEMPT_ID,
        },
        "project": {"project_id": "ozagia", "registered": True},
        "workspace": {
            "workspace_id": "d1aeaa3d448f44d79827340aec4736bd", "repository_id": "ozagia",
            "component_id": "integrations", "project_id": "ozagia", "registered": True,
            "repository_revision": REPOSITORY_REVISION,
        },
        "authority": {
            "principal": "operator-1", "decision_id": "aperture-1",
            "intent_id": "intent-pilot-task-332",
            "operation": "outcomes.read", "visible": True,
            "authorized": True, "revoked": False,
            "intent_revision_hash": REVISION, "project_id": "ozagia",
            "workspace_id": "d1aeaa3d448f44d79827340aec4736bd",
        },
    }


def _validate(binding: dict[str, object]) -> dict[str, object]:
    return validate_binding(
        binding, current_revision_hash=REVISION,
        current_repository_revision=REPOSITORY_REVISION,
        expected_attempt_id=ATTEMPT_ID, expected_task_id="332",
        expected_component_id="integrations")


def test_accepts_one_registered_read_only_mapping(binding) -> None:
    result = _validate(binding)
    assert result["intent_id"] == "intent-pilot-task-332"
    assert result["work_id"] == "2346"
    assert result["task_id"] == "332"
    assert result["attempt_id"] == ATTEMPT_ID
    assert result["project_id"] == "ozagia"
    assert result["repository_id"] == "ozagia"
    assert result["workspace_id"] == "d1aeaa3d448f44d79827340aec4736bd"
    assert result["component_id"] == "integrations"
    assert result["repository_revision"] == REPOSITORY_REVISION
    assert result["authority_decision_id"] == "aperture-1"


@pytest.mark.parametrize(("path", "value", "message"), [
    (("project", "registered"), False, "project is not registered"),
    (("workspace", "registered"), False, "workspace is not registered"),
    (("intent", "revision_hash"), "c" * 64, "intent revision is stale"),
    (("authority", "authorized"), False, "not authorized"),
    (("authority", "revoked"), True, "revoked"),
])
def test_fails_closed_for_unregistered_stale_or_unauthorized(
        binding, path, value, message) -> None:
    changed = copy.deepcopy(binding)
    changed[path[0]][path[1]] = value
    with pytest.raises(BindingError, match=message):
        _validate(changed)


def test_rejects_missing_project_workspace_and_authority(binding) -> None:
    for field in ("project", "workspace", "authority"):
        changed = copy.deepcopy(binding)
        del changed[field]
        with pytest.raises(BindingError):
            _validate(changed)


def test_rejects_missing_or_changed_attempt_identity(binding) -> None:
    changed = copy.deepcopy(binding)
    del changed["work_item"]["attempt_id"]
    with pytest.raises(BindingError, match="attempt_id is required"):
        _validate(changed)

    changed = copy.deepcopy(binding)
    changed["work_item"]["attempt_id"] = "different-attempt"
    with pytest.raises(BindingError, match="does not match the selected attempt"):
        _validate(changed)


@pytest.mark.parametrize(("section", "field", "value", "message"), [
    ("work_item", "task_id", None, "task_id is required"),
    ("work_item", "task_id", "263", "does not match the selected task"),
    ("workspace", "component_id", None, "component_id is required"),
    ("workspace", "component_id", "other", "does not match the selected component"),
    ("authority", "intent_id", "different-intent", "different intent"),
])
def test_rejects_missing_or_mismatched_identity_bindings(
        binding, section, field, value, message) -> None:
    changed = copy.deepcopy(binding)
    if value is None:
        del changed[section][field]
    else:
        changed[section][field] = value
    with pytest.raises(BindingError, match=message):
        _validate(changed)


def test_rejects_stale_repository_and_cross_project_workspace(binding) -> None:
    changed = copy.deepcopy(binding)
    changed["workspace"]["repository_revision"] = "d" * 40
    with pytest.raises(BindingError, match="repository revision is stale"):
        _validate(changed)

    changed = copy.deepcopy(binding)
    changed["workspace"]["project_id"] = "other-project"
    with pytest.raises(BindingError, match="not mapped"):
        _validate(changed)


class _Store:
    def __init__(self):
        self.events = []

    def append_event(self, *args, **kwargs):
        self.events.append((args, kwargs))
        return {}


def test_adapter_persists_pinned_identity_and_resolves_each_read(binding) -> None:
    store = _Store()
    calls = []
    adapter = DevManagerOutcomesAdapter(
        store, lambda intent: (calls.append(intent) or copy.deepcopy(binding)),
        expected={
            "revision_hash": REVISION,
            "repository_revision": REPOSITORY_REVISION,
            "attempt_id": ATTEMPT_ID,
            "task_id": "332",
            "component_id": "integrations",
            "project_id": "ozagia",
            "repository_id": "ozagia",
            "workspace_id": "d1aeaa3d448f44d79827340aec4736bd",
        })
    assert adapter.read("intent-pilot-task-332")["work_id"] == "2346"
    assert adapter.read("intent-pilot-task-332")["work_id"] == "2346"
    assert len(calls) == 2
    saved = store.events[0][0][2]
    assert saved["work_id"] == "2346"
    assert saved["repository_revision"] == REPOSITORY_REVISION
    assert saved["project_id"] == "ozagia"


@pytest.mark.parametrize("mutation", [
    lambda b: b["project"].update(registered=False),
    lambda b: b["workspace"].update(workspace_id="changed"),
    lambda b: b["workspace"].update(repository_revision="d" * 40),
    lambda b: b["authority"].update(revoked=True),
    lambda b: b["work_item"].update(revision_hash="e" * 64),
])
def test_adapter_records_typed_denial_for_stale_mapping_or_revocation(binding, mutation):
    mutation(binding)
    store = _Store()
    adapter = DevManagerOutcomesAdapter(
        store, lambda _: binding,
        expected={
            "revision_hash": REVISION,
            "repository_revision": REPOSITORY_REVISION,
            "attempt_id": ATTEMPT_ID,
            "task_id": "332",
            "component_id": "integrations",
        })
    with pytest.raises(BindingError):
        adapter.read("intent-pilot-task-332")
    denial = store.events[-1][0][2]
    assert denial["schema"] == "ozagia.outcomes.dev_manager_binding_record.v1"
    assert denial["state"] == "denied"
    assert denial["code"] == "outcomes.binding_denied"


def test_evidence_origin_timestamp_reference_does_not_leak_absolute_path(binding):
    safe = _safe_reference("artifact:report-123")
    unsafe = _safe_reference("/applications/private/repo/report.json")
    assert safe == "artifact:report-123"
    assert unsafe is None
    # The adapter persists provenance timestamp fields, never resolver paths.
    store = _Store()
    adapter = DevManagerOutcomesAdapter(
        store, lambda _: binding,
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations", "project_id": "ozagia",
                  "repository_id": "ozagia",
                  "workspace_id": "d1aeaa3d448f44d79827340aec4736bd"})
    adapter.resolve("intent-pilot-task-332", source_ref=unsafe,
                    source_origin="dev-manager://attempt/2367",
                    source_timestamp="2026-11-27T12:00:00+00:00")
    payload = store.events[-1][0][2]
    assert payload["source"] == "dev_manager"
    assert payload["source_ref"] is None
    assert payload["source_origin"] == "dev-manager://attempt/2367"
    assert payload["source_timestamp"] == "2026-11-27T12:00:00+00:00"
    assert payload["observed_at"]
    assert "/applications" not in repr(payload)


@pytest.mark.parametrize("reference", [
    "~/private/repo/file", "~user/private/repo/file",
    r"~\private\repo\file", r"~user\private\repo\file",
])
def test_home_relative_references_are_rejected(reference):
    assert _safe_reference(reference) is None


@pytest.mark.parametrize("reference", [
    "artifact:/applications/private/repo/report.json",
    "artifact:report-/applications/private/repo/report.json",
    "artifact:C:/private/repo/report.json",
    r"artifact:C:\private\repo\report.json",
    "artifact:~/private/repo/report.json",
    "artifact:~user/private/repo/report.json",
    "artifact:%2Fapplications%2Fprivate%2Frepo%2Freport.json",
    "artifact:%5C%5Cserver%5Cshare%5Creport.json",
    "artifact:%3A%2F%2Fprivate%2Frepo",
    "https://example.invalid/artifact/report-123",
])
def test_path_material_is_rejected_even_inside_prefixed_reference(reference):
    assert _safe_reference(reference) is None


def test_opaque_provenance_ids_remain_supported():
    assert _safe_reference("artifact:report-123") == "artifact:report-123"
    assert _safe_reference("dev_manager:attempt_2367.v2") == "dev_manager:attempt_2367.v2"


@pytest.mark.parametrize("origin", [
    "file:///applications/private/repo", "vscode://file/applications/private",
    "ssh://user@host/private", "https://user:secret@example.invalid",
    "https://example.invalid/private/path", "https://example.invalid/?q=secret",
    "https://example.invalid/#fragment", "https://example.invalid/%2fprivate",
    "dev-manager://attempt/../../private", r"dev-manager:\\attempt\\private",
])
def test_rejects_path_bearing_or_unapproved_origins(origin):
    from ozagia.integrations.outcomes.dev_manager import _safe_origin

    assert _safe_origin(origin) is None


@pytest.mark.parametrize("origin", [
    "dev_manager", "dev-manager://attempt/bfb94d1f-cdd0-4077-8ac5-284dc3f6e414",
    "https://example.invalid", "http://localhost:8080",
])
def test_accepts_bounded_origins(origin):
    from ozagia.integrations.outcomes.dev_manager import _safe_origin

    assert _safe_origin(origin) == origin


@pytest.mark.parametrize("decision_id", [
    "/applications/private/repo/decision", "artifact:~/private",
    "artifact:%2Fapplications%2Fprivate", "file:///private/decision",
])
def test_untrusted_authority_decision_reference_is_not_persisted(binding, decision_id):
    binding["authority"]["decision_id"] = decision_id
    store = _Store()
    adapter = DevManagerOutcomesAdapter(
        store, lambda _: binding,
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations", "project_id": "ozagia",
                  "repository_id": "ozagia",
                  "workspace_id": "d1aeaa3d448f44d79827340aec4736bd"})
    with pytest.raises(BindingError):
        adapter.resolve("intent-pilot-task-332")
    assert decision_id not in repr(store.events)
    assert "/applications" not in repr(store.events)



def test_default_origin_is_preserved(binding):
    store = _Store()
    adapter = DevManagerOutcomesAdapter(
        store, lambda _: binding,
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations", "project_id": "ozagia",
                  "repository_id": "ozagia",
                  "workspace_id": "d1aeaa3d448f44d79827340aec4736bd"})
    adapter.resolve("intent-pilot-task-332")
    assert store.events[-1][0][2]["source_origin"] == "dev_manager"


@pytest.mark.parametrize("resolver", [
    lambda _: None,
    lambda _: (_ for _ in ()).throw(RuntimeError("/private/workspace unavailable")),
])
def test_resolver_failure_records_typed_denial_without_leaking_exception(resolver):
    store = _Store()
    adapter = DevManagerOutcomesAdapter(
        store, resolver,
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations", "project_id": "ozagia",
                  "repository_id": "ozagia",
                  "workspace_id": "d1aeaa3d448f44d79827340aec4736bd"})
    with pytest.raises(BindingError):
        adapter.read("intent-pilot-task-332")
    denial = store.events[-1][0][2]
    assert denial["code"] == "outcomes.binding_denied"
    assert "/private" not in repr(denial)


def test_untrusted_binding_error_is_safely_typed_and_not_leaked():
    store = _Store()

    def resolver(_):
        raise BindingError("private /secret/customer/repo detail")

    adapter = DevManagerOutcomesAdapter(
        store, resolver,
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations", "project_id": "ozagia",
                  "repository_id": "ozagia",
                  "workspace_id": "d1aeaa3d448f44d79827340aec4736bd"})
    with pytest.raises(BindingError) as exc:
        adapter.resolve("intent-pilot-task-332")
    denial = store.events[-1][0][2]
    assert str(exc.value) == "binding validation failed"
    assert "/secret" not in str(exc.value)
    assert "/secret" not in repr(denial)


def test_adapter_supplies_trusted_pin_and_denies_intent_mismatch(binding):
    store = _Store()
    expected = {"revision_hash": REVISION,
                "repository_revision": REPOSITORY_REVISION,
                "attempt_id": ATTEMPT_ID, "task_id": "332",
                "component_id": "integrations"}
    adapter = DevManagerOutcomesAdapter(store, lambda _: binding, expected=expected)
    assert adapter.resolve("intent-pilot-task-332")["project_id"] == "ozagia"

    expected.update(project_id="ozagia", repository_id="ozagia",
                    workspace_id="d1aeaa3d448f44d79827340aec4736bd")
    changed = copy.deepcopy(binding)
    changed["intent"]["intent_id"] = "other-intent"
    adapter = DevManagerOutcomesAdapter(_Store(), lambda _: changed, expected=expected)
    with pytest.raises(BindingError):
        adapter.resolve("intent-pilot-task-332")


def test_adapter_refuses_alternate_requested_intent_before_resolver(binding):
    calls = []
    store = _Store()
    adapter = DevManagerOutcomesAdapter(
        store, lambda intent: (calls.append(intent) or binding),
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations"})
    with pytest.raises(BindingError, match="configured pilot"):
        adapter.resolve("intent-other")
    assert calls == []
    # The denial is recorded against the trusted configured intent, never the
    # untrusted requested identifier, with a fixed safe reason.
    assert len(store.events) == 1
    event_intent_id, event_type, denial = store.events[0][0][:3]
    assert event_intent_id == "intent-pilot-task-332"
    assert event_type == "dev_manager.binding_denied"
    assert denial["schema"] == "ozagia.outcomes.dev_manager_binding_record.v1"
    assert denial["state"] == "denied"
    assert denial["code"] == "outcomes.binding_denied"
    assert denial["reason"] == "requested intent mismatch"
    assert "intent-other" not in repr(store.events)
    assert store.events[0][1]["actor"] == "dev_manager_adapter"


def test_alternate_intent_denial_append_failure_is_safe_and_never_reads(binding):
    class BrokenStore:
        def __init__(self):
            self.events = []

        def append_event(self, *args, **kwargs):
            self.events.append((args, kwargs))
            raise RuntimeError("/private/journal-secret")

    calls = []
    store = BrokenStore()
    adapter = DevManagerOutcomesAdapter(
        store, lambda intent: (calls.append(intent) or binding),
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations"})
    with pytest.raises(AuditUnavailableError) as exc:
        adapter.read("intent-other")
    assert calls == []
    assert "private" not in str(exc.value)
    assert exc.value.__cause__ is None


def test_composition_rejects_mismatched_synthetic_intent_revision():
    with pytest.raises(AdapterConfigurationError) as exc:
        DevManagerOutcomesAdapter(
            _Store(), lambda _: None,
            expected={"revision_hash": "2" * 64})
    assert str(exc.value) == "invalid Dev Manager adapter configuration"


def test_composition_rejects_caller_supplied_alternate_project_mapping():
    with pytest.raises(AdapterConfigurationError, match="invalid Dev Manager adapter configuration"):
        DevManagerOutcomesAdapter(
            _Store(), lambda _: None,
            expected={
                "project_id": "another-project",
                "repository_id": "another-repository",
                "task_id": "332",
                "work_id": "2346",
                "component_id": "integrations",
                "attempt_id": ATTEMPT_ID,
                "workspace_id": "d1aeaa3d448f44d79827340aec4736bd",
                "repository_revision": REPOSITORY_REVISION,
            },
        )


@pytest.mark.parametrize("expected", [
    {},
    {"revision_hash": ""},
    {"revision_hash": "/private/path"},
])
def test_composition_rejects_missing_or_invalid_revision_pin(expected):
    with pytest.raises(AdapterConfigurationError) as exc:
        DevManagerOutcomesAdapter(_Store(), lambda _: None, expected=expected)
    assert str(exc.value) == "invalid Dev Manager adapter configuration"


@pytest.mark.parametrize("binding_is_valid", [True, False])
def test_audit_append_failure_is_typed_safe_and_never_reads(binding, binding_is_valid):
    class BrokenStore:
        def append_event(self, *args, **kwargs):
            raise RuntimeError("/private/journal-secret")

    if not binding_is_valid:
        binding["authority"]["revoked"] = True
    adapter = DevManagerOutcomesAdapter(
        BrokenStore(), lambda _: binding,
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations", "project_id": "ozagia",
                  "repository_id": "ozagia",
                  "workspace_id": "d1aeaa3d448f44d79827340aec4736bd"})
    with pytest.raises(AuditUnavailableError) as exc:
        adapter.read("intent-pilot-task-332")
    assert "private" not in str(exc.value)
    assert exc.value.__cause__ is None


def test_read_rejects_arbitrary_callback(binding):
    adapter = DevManagerOutcomesAdapter(
        _Store(), lambda _: binding,
        expected={"revision_hash": REVISION,
                  "repository_revision": REPOSITORY_REVISION,
                  "attempt_id": ATTEMPT_ID, "task_id": "332",
                  "component_id": "integrations", "project_id": "ozagia",
                  "repository_id": "ozagia",
                  "workspace_id": "d1aeaa3d448f44d79827340aec4736bd"})
    with pytest.raises(TypeError):
        adapter.read("intent-pilot-task-332", lambda: pytest.fail("callback executed"))
