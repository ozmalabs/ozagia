"""Offline schema checks for the read-only Dev Manager pilot contract."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import shutil
import subprocess

import pytest

from ozagia.integrations.outcomes.dev_manager import (
    CONTRACT_SCHEMA,
    AdapterConfigurationError,
    AuditUnavailableError,
    BindingError,
    DevManagerOutcomesAdapter,
    DevManagerWorkPin,
    HostEffectCapability,
    HostEffectRefusedError,
    SignedHostBindingResolver,
    _safe_reference,
    EFFECT_CAPABILITY_SCHEMA,
    EFFECT_REQUEST_SCHEMA,
    EFFECT_RESULT_SCHEMA,
    validate_binding,
    resolve_and_pin_host_work,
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
            "dirty_state_digest": "2" * 64,
            "source_binding_digest": "3" * 64,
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


def test_resolve_and_pin_host_work_records_canonical_revision(binding) -> None:
    binding = copy.deepcopy(binding)
    binding["authority"]["operation"] = "outcomes.apply"
    class Store:
        def __init__(self):
            self.events = []

        def inspect(self, _intent_id):
            return {"intent": {"revision_hash": REVISION}}

        def append_event(self, *args, **kwargs):
            self.events.append((args, kwargs))
            return {"record_id": "or-pin-test"}

    store = Store()
    class Resolver:
        def resolve_verified(self, _intent):
            return binding, {"schema": "signed-envelope"}

    pin = resolve_and_pin_host_work(
        store, Resolver(), "intent-pilot-task-332",
        task_id="332", attempt_id=ATTEMPT_ID,
        component_id="integrations", repository_revision=REPOSITORY_REVISION)
    assert isinstance(pin, DevManagerWorkPin)
    assert pin.revision_hash == REVISION
    pin_event = next(item for item in store.events
                     if item[0][1] == "dev_manager.work_pinned")
    assert pin_event[0][2]["pin"]["attempt_id"] == ATTEMPT_ID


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


def _live_effect_fixture(tmp_path, binding_template):
    from ozagia.core.outcomes import EffectRequest, OutcomeStore, action_digest_for

    root = tmp_path / "registered-workspace"
    (root / "app").mkdir(parents=True)
    target = root / "app" / "base.py"
    old_text = "def base():\n    return 1\n"
    target.write_text(old_text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "pilot@example.invalid"],
                   cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Pilot Test"],
                   cwd=root, check=True)
    subprocess.run(["git", "add", "app/base.py"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=root, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()
    store = OutcomeStore(root)
    intent = store.submit_intent("Add a bounded pilot docstring",
        criteria=["base() remains unchanged"], intent_id="pilot-effect")
    work = store.add_work(intent["intent_id"], "Apply approved docstring")
    attempt = store.start_attempt(intent["intent_id"], work["work_id"])
    revision = store.inspect(intent["intent_id"])["intent"]["revision_hash"]
    current = copy.deepcopy(binding_template)
    current["intent"].update(intent_id=intent["intent_id"], revision_hash=revision)
    current["work_item"].update(work_id=work["work_id"], task_id="pilot-task",
        intent_id=intent["intent_id"], revision_hash=revision,
        attempt_id=attempt["attempt_id"])
    current["project"].update(project_id="ozagia", registered=True)
    current["workspace"].update(workspace_id="pilot-workspace",
        repository_id="ozagia", component_id="integrations",
        project_id="ozagia", registered=True, root=str(root),
        repository_revision=head,
        dirty_state_digest=hashlib.sha256(b"clean-before-effect").hexdigest())
    current["workspace"]["source_binding_digest"] = hashlib.sha256(
        b"host-contract-and-attempt-binding").hexdigest()
    expiry = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    current["authority"].update(principal="pilot-host", decision_id="pilot-decision",
        intent_id=intent["intent_id"], operation="outcomes.apply", visible=True,
        authorized=True, revoked=False, intent_revision_hash=revision,
        project_id="ozagia", workspace_id="pilot-workspace",
        checked_at=datetime.now(timezone.utc).isoformat(), expires_at=expiry,
        policy_version="pilot-policy-v1", allowed_targets=["app/base.py"])
    edited = '"""Bounded pilot fixture."""\n\ndef base():\n    return 1\n'
    request = EffectRequest(intent_id=intent["intent_id"],
        attempt_id=attempt["attempt_id"], target="app/base.py",
        expected_base=hashlib.sha256(target.read_bytes()).hexdigest(),
        new_text=edited)
    grant = HostEffectCapability.from_host_response({
        "schema": EFFECT_CAPABILITY_SCHEMA,
        "grant_id": "pilot-grant-1", "grant_epoch": 1})
    authority = _HostEffectAuthority(current)
    # Model the host's durable journal separately from the task-side OutcomeStore.
    # In production these are different services; sharing the journal hides
    # whether the client records the returned host receipt locally.
    host_store = OutcomeStore(root, state_dir=tmp_path / "host-outcomes")
    host_intent = host_store.submit_intent(
        "Add a bounded pilot docstring", criteria=["base() remains unchanged"],
        intent_id=intent["intent_id"])
    host_work = host_store.add_work(
        host_intent["intent_id"], "Apply approved docstring", work_id=work["work_id"])
    host_store.start_attempt(
        host_intent["intent_id"], host_work["work_id"], attempt_id=attempt["attempt_id"])
    authority.store = host_store
    authority.root = root
    authority.grants[grant.grant_id] = {
        "intent_id": intent["intent_id"], "task_id": "pilot-task",
        "work_id": work["work_id"], "attempt_id": attempt["attempt_id"],
        "project_id": "ozagia", "repository_id": "ozagia",
        "workspace_id": "pilot-workspace", "component_id": "integrations",
        "revision_hash": revision, "repository_revision": head,
        "dirty_state_digest": current["workspace"]["dirty_state_digest"],
        "source_binding_digest": current["workspace"]["source_binding_digest"],
        "target": request.target, "expected_base": request.expected_base,
        "action_digest": action_digest_for(request.target, request.expected_base,
                                            request.new_text),
        "decision_id": "pilot-decision", "policy_version": "pilot-policy-v1",
        "expires_at": expiry, "grant_epoch": grant.grant_epoch,
        "grant_id": grant.grant_id,
    }
    adapter = DevManagerOutcomesAdapter(store, effect_authority=authority)
    return root, store, adapter, request, grant, authority, current


class _HostEffectAuthority:
    """Test double for the host-side source + atomic grant store."""

    def __init__(self, binding):
        self.binding = binding
        self.claims = []
        self.grants = {}
        self.revoke_before_claim = False

    def apply_effect(self, grant_id, request):
        scope = self.grants.get(grant_id)
        if scope is None:
            raise HostEffectRefusedError("grant is unavailable")
        if request.get("schema") != EFFECT_REQUEST_SCHEMA:
            raise HostEffectRefusedError("effect request schema is unsupported")
        if self.revoke_before_claim:
            raise HostEffectRefusedError("revoked")
        auth = self.binding["authority"]
        if (auth["revoked"] is not False or auth["authorized"] is not True
                or auth["operation"] != "outcomes.apply"):
            raise HostEffectRefusedError("revoked")
        intent = self.binding["intent"]
        work = self.binding["work_item"]
        project = self.binding["project"]
        workspace = self.binding["workspace"]
        expected = {
            "intent_id": intent["intent_id"],
            "task_id": work["task_id"], "work_id": work["work_id"],
            "attempt_id": work["attempt_id"], "project_id": project["project_id"],
            "repository_id": workspace["repository_id"],
            "workspace_id": workspace["workspace_id"],
            "component_id": workspace["component_id"],
            "revision_hash": intent["revision_hash"],
            "repository_revision": workspace["repository_revision"],
            "dirty_state_digest": workspace["dirty_state_digest"],
            "source_binding_digest": workspace["source_binding_digest"],
            "decision_id": auth["decision_id"],
            "policy_version": auth["policy_version"],
        }
        if any(scope.get(field) != value for field, value in expected.items()):
            raise HostEffectRefusedError("scope mismatch")
        if scope["target"] not in auth["allowed_targets"]:
            raise HostEffectRefusedError("target mismatch")
        if datetime.fromisoformat(scope["expires_at"]) <= datetime.now(timezone.utc):
            raise HostEffectRefusedError("expired")
        from ozagia.core.outcomes import action_digest_for

        if (scope["grant_id"] != grant_id
                or request["intent_id"] != scope["intent_id"]
                or request["attempt_id"] != scope["attempt_id"]
                or request["intent_revision_hash"] != scope["revision_hash"]
                or request["target"] != scope["target"]
                or scope["expected_base"] != request["expected_base"]
                or scope["action_digest"] != action_digest_for(
                    request["target"], request["expected_base"], request["new_text"])
                or scope["action_digest"] != request["action_digest"]
                or scope["grant_epoch"] != request["grant_epoch"]):
            raise HostEffectRefusedError("scope mismatch")
        prior = next((row for row in self.claims if row[0] == grant_id), None)
        if prior is None:
            receipt = {"claim_id": f"claim-{len(self.claims) + 1}",
                "claimed_at": datetime.now(timezone.utc).isoformat(),
                "state": "claimed", "binding_digest": "a" * 64,
                "grant_epoch": scope["grant_epoch"]}
            self.claims.append((grant_id, dict(scope), receipt))
        else:
            receipt = prior[2]
        from ozagia.core.outcomes import EffectAdapter
        from ozagia.core.outcomes import EffectRequest

        # The v2 host DTO explicitly binds the current Ozagia intent revision.
        # Validate it above, then remove it before creating the lower-level
        # EffectRequest consumed by the host journal.
        effect_request = {key: value for key, value in request.items()
                          if key not in {"schema", "intent_revision_hash"}}
        result = EffectAdapter(self.store).apply(
            EffectRequest(**effect_request, effect_key=grant_id))
        fields = (
            "intent_id", "attempt_id", "effect_key", "state", "target",
            "expected_base", "observed_base", "new_hash", "action_digest",
            "diff_digest", "revision_hash", "effect_ref", "duplicate",
            "current", "resolution", "applied", "needs_reconciliation",
        )
        return {"schema": EFFECT_RESULT_SCHEMA,
                "grant_id": grant_id, "state": "claimed",
                "claim_id": receipt["claim_id"],
                "binding_digest": receipt["binding_digest"],
                "workspace_root": "/host/private/workspace",
                "effect": {key: result.to_dict()[key]
                           for key in fields if key in result.to_dict()} |
                          {"backup_ref": "/host/private/backups/effect"}}


def test_effect_requires_atomic_host_claim_and_records_receipt(tmp_path, binding):
    root, store, adapter, request, grant, authority, _ = _live_effect_fixture(tmp_path, binding)
    result = adapter.apply(request, capability=grant)
    assert result["effect"]["state"] == "applied"
    assert (root / request.target).read_text(encoding="utf-8") == request.new_text
    assert store.inspect(request.intent_id)["effects"][-1]["state"] == "applied"
    local_events = [record for record in store.materialize().records
                    if record.event == "event.appended"
                    and record.payload.get("kind") == "dev_manager.effect_receipt"]
    assert len(local_events) == 1
    replay = adapter.apply(request, capability=grant)
    assert replay["effect"]["duplicate"] is True
    assert replay["event_duplicate"] is True
    assert replay["event_ref"] == result["event_ref"]
    assert len([record for record in store.materialize().records
                if record.event == "event.appended"
                and record.payload.get("kind") == "dev_manager.effect_receipt"]) == 1
    assert len(authority.claims) == 1
    assert (root / request.target).read_text(encoding="utf-8") == request.new_text


@pytest.mark.parametrize("response", [
    {"schema": "wrong", "grant_id": "grant-1", "grant_epoch": 1},
    {"schema": EFFECT_CAPABILITY_SCHEMA, "grant_id": "grant-1",
     "grant_epoch": True},
    {"schema": EFFECT_CAPABILITY_SCHEMA, "grant_id": "grant-1",
     "grant_epoch": 1, "workspace_root": "/private"},
    {"schema": EFFECT_CAPABILITY_SCHEMA, "grant_id": "../grant", "grant_epoch": 1},
])
def test_host_capability_parser_rejects_wrong_or_expanded_scope(response):
    with pytest.raises(BindingError):
        HostEffectCapability.from_host_response(response)


def test_host_capability_parser_accepts_only_opaque_id_and_epoch():
    capability = HostEffectCapability.from_host_response({
        "schema": EFFECT_CAPABILITY_SCHEMA,
        "grant_id": "random-token_0123", "grant_epoch": 2})
    assert capability == HostEffectCapability("random-token_0123", 2)


def test_effect_rejects_forged_grant_and_altered_action(tmp_path, binding):
    from dataclasses import replace

    _, _, adapter, request, grant, _, _ = _live_effect_fixture(tmp_path, binding)
    with pytest.raises(HostEffectRefusedError, match="scope mismatch"):
        adapter.apply(replace(request, target="app/other.py"), capability=grant)
    with pytest.raises(HostEffectRefusedError, match="scope mismatch"):
        adapter.apply(replace(request, new_text="different\n"), capability=grant)


@pytest.mark.parametrize("request_epoch", [2, 0, True])
def test_effect_request_epoch_must_match_host_capability(
        tmp_path, binding, request_epoch):
    root, _, adapter, request, grant, authority, _ = _live_effect_fixture(
        tmp_path, binding)

    with pytest.raises(BindingError, match="epoch does not match"):
        adapter.apply(replace(request, grant_epoch=request_epoch), capability=grant)

    assert authority.claims == []
    assert (root / request.target).read_text(encoding="utf-8") == (
        "def base():\n    return 1\n")


def test_host_capability_epoch_must_match_effect_request_epoch(tmp_path, binding):
    root, _, adapter, request, grant, authority, _ = _live_effect_fixture(
        tmp_path, binding)
    newer_capability = HostEffectCapability(grant.grant_id, grant.grant_epoch + 1)

    with pytest.raises(BindingError, match="epoch does not match"):
        adapter.apply(request, capability=newer_capability)

    assert authority.claims == []
    assert (root / request.target).read_text(encoding="utf-8") == (
        "def base():\n    return 1\n")


def test_effect_rechecks_authority_and_workspace_binding(tmp_path, binding):
    root, _, adapter, request, grant, authority, current = _live_effect_fixture(
        tmp_path, binding)
    current["authority"]["revoked"] = True
    with pytest.raises(HostEffectRefusedError, match="revoked"):
        adapter.apply(request, capability=grant)
    current["authority"]["revoked"] = False
    current["workspace"]["workspace_id"] = "replacement"
    with pytest.raises(HostEffectRefusedError, match="scope mismatch"):
        adapter.apply(request, capability=grant)
    current["workspace"]["workspace_id"] = "pilot-workspace"
    authority.revoke_before_claim = True
    with pytest.raises(HostEffectRefusedError, match="revoked"):
        adapter.apply(request, capability=grant)
    assert (root / request.target).read_text(encoding="utf-8") == (
        "def base():\n    return 1\n")


def test_effect_refuses_without_host_owned_authority_client(tmp_path, binding):
    root, store, adapter, request, grant, _, _ = _live_effect_fixture(
        tmp_path, binding)
    unconfigured = DevManagerOutcomesAdapter(
        store,
        lambda _: pytest.fail("the effect path must not use a caller resolver"),
        expected={"revision_hash": REVISION,
            "repository_revision": REPOSITORY_REVISION,
            "attempt_id": ATTEMPT_ID, "task_id": "332",
            "component_id": "integrations"})
    with pytest.raises(BindingError, match="not configured"):
        unconfigured.apply(request, capability=grant)
    assert (root / request.target).read_text(encoding="utf-8") == (
        "def base():\n    return 1\n")


def test_host_effect_requires_local_outcome_journal_before_dispatch(tmp_path, binding):
    from ozagia.core.outcomes import EffectUncertainError

    root, _, adapter, request, capability, authority, _ = _live_effect_fixture(
        tmp_path, binding)
    no_journal = DevManagerOutcomesAdapter(None, effect_authority=authority)
    with pytest.raises(BindingError, match="outcome journal is required"):
        no_journal.apply(request, capability=capability)
    assert authority.claims == []
    assert (root / request.target).read_text(encoding="utf-8") == (
        "def base():\n    return 1\n")


def test_host_response_loss_is_uncertain_and_never_retried(tmp_path, binding):
    from ozagia.core.outcomes.effects import EffectUncertainError

    root, store, adapter, request, grant, authority, _ = _live_effect_fixture(
        tmp_path, binding)
    apply_on_host = authority.apply_effect

    def lost_response(*args, **kwargs):
        # The host may have claimed/applied before the connection failed.
        apply_on_host(*args, **kwargs)
        raise RuntimeError("private host path")

    authority.apply_effect = lost_response
    with pytest.raises(EffectUncertainError, match="reconcile before retry") as exc:
        adapter.apply(request, capability=grant)
    assert "private" not in str(exc.value)
    assert (root / request.target).read_text(encoding="utf-8") == request.new_text
    assert not any(record.event == "event.appended"
                   and record.payload.get("kind") == "dev_manager.effect_receipt"
                   for record in store.materialize().records)
    authority.apply_effect = apply_on_host
    recovered = adapter.apply(request, capability=grant)
    assert recovered["effect"]["duplicate"] is True
    assert recovered["event_duplicate"] is False
    replay = adapter.apply(request, capability=grant)
    assert replay["event_duplicate"] is True
    assert len([record for record in store.materialize().records
                if record.event == "event.appended"
                and record.payload.get("kind") == "dev_manager.effect_receipt"]) == 1


def test_host_result_schema_mismatch_is_uncertain_after_effect(tmp_path, binding):
    from ozagia.core.outcomes.effects import EffectUncertainError

    root, store, adapter, request, capability, authority, _ = _live_effect_fixture(
        tmp_path, binding)
    apply_on_host = authority.apply_effect

    def unsupported_result(*args, **kwargs):
        result = apply_on_host(*args, **kwargs)
        return {**result, "schema": "ozagia.outcomes.future_result.v9"}

    authority.apply_effect = unsupported_result
    with pytest.raises(EffectUncertainError, match="receipt is invalid"):
        adapter.apply(request, capability=capability)
    assert (root / request.target).read_text(encoding="utf-8") == request.new_text
    assert not any(record.event == "event.appended"
                   and record.payload.get("kind") == "dev_manager.effect_receipt"
                   for record in store.materialize().records)


def test_host_effect_boundary_from_readonly_bwrap_task(tmp_path, binding):
    """A sandboxed task can propose an edit but only the host broker writes it."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        pytest.skip("bubblewrap is unavailable")
    root, _, adapter, request, grant, authority, _ = _live_effect_fixture(
        tmp_path, binding)
    secret = tmp_path / "host-only" / "operator-token"
    secret.parent.mkdir()
    secret.write_text("host credential must not be mounted", encoding="utf-8")
    proposal_text = request.new_text
    child = r'''import hashlib, json, pathlib, sys
target = pathlib.Path("/workspace/app/base.py")
old = target.read_bytes()
new_text = NEW_TEXT
try:
    target.write_text("task-side direct write", encoding="utf-8")
    direct_write = "allowed"
except OSError:
    direct_write = "blocked"
request = {
    "schema": "ozagia.outcomes.effect_request.v2",
    "intent_id": "pilot-effect",
    "attempt_id": ATTEMPT_ID,
    "intent_revision_hash": INTENT_REVISION,
    "target": "app/base.py",
    "expected_base": hashlib.sha256(old).hexdigest(),
    "new_text": new_text,
}
if pathlib.Path(SECRET_PATH).exists():
    raise SystemExit("host credential unexpectedly visible")
print(json.dumps({"request": request, "direct_write": direct_write}), flush=True)
receipt = sys.stdin.readline()
print(json.dumps({"receipt": json.loads(receipt)}), flush=True)
'''.replace("ATTEMPT_ID", json.dumps(authority.grants[grant.grant_id]["attempt_id"])).replace(
        "INTENT_REVISION", json.dumps(authority.grants[grant.grant_id]["revision_hash"])).replace(
        "NEW_TEXT", json.dumps(proposal_text)).replace(
        "SECRET_PATH", json.dumps(str(secret)))
    command = [bwrap, "--die-with-parent", "--unshare-user", "--uid", "65534",
        "--gid", "65534", "--clearenv", "--setenv", "PATH", "/usr/bin:/bin",
        "--ro-bind", "/usr", "/usr", "--ro-bind", "/lib", "/lib",
        "--ro-bind", "/lib64", "/lib64", "--ro-bind", "/etc", "/etc",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--ro-bind", str(root), "/workspace", "--chdir", "/workspace",
        "/usr/bin/python3", "-c", child]
    proc = subprocess.Popen(command, text=True, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    first = proc.stdout.readline()
    if not first and proc.poll() is not None:
        stderr = proc.stderr.read()
        # Some CI/container kernels disable unprivileged user namespaces.
        if "namespace" in stderr.lower() or "operation not permitted" in stderr.lower():
            pytest.skip("bubblewrap user namespaces are disabled")
        pytest.fail(f"sandbox failed to start: {stderr[:300]}")
    proposal = json.loads(first)
    assert proposal["direct_write"] == "blocked"
    assert "new_text" in proposal["request"]
    assert (root / request.target).read_text(encoding="utf-8") == (
        "def base():\n    return 1\n")

    from ozagia.core.outcomes import EffectRequest
    task_payload = proposal["request"]
    assert task_payload.pop("schema") == EFFECT_REQUEST_SCHEMA
    assert task_payload.pop("intent_revision_hash") == authority.grants[
        grant.grant_id]["revision_hash"]
    task_request = EffectRequest(**task_payload)
    receipt = adapter.apply(task_request, capability=grant)
    proc.stdin.write(json.dumps(receipt) + "\n")
    proc.stdin.flush()
    echoed = json.loads(proc.stdout.readline())["receipt"]
    assert echoed["effect"]["state"] == "applied"
    assert "backup_ref" not in echoed["effect"]
    assert "workspace_root" not in echoed
    assert "source_binding_digest" not in echoed
    assert "private" not in json.dumps(echoed)
    assert proc.wait(timeout=10) == 0
    assert (root / request.target).read_text(encoding="utf-8") == proposal_text


def _signed_snapshot(binding, key, *, intent_id="intent-pilot-task-332",
                     issued=None, expires=None):
    issued_at = issued or datetime.now(timezone.utc).isoformat()
    expires_at = expires or (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat()
    envelope = {
        "schema": SignedHostBindingResolver.SNAPSHOT_SCHEMA,
        "intent_id": intent_id,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "binding": copy.deepcopy(binding),
    }
    body = json.dumps(envelope, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")
    envelope["signature"] = hmac.new(key, body, hashlib.sha256).hexdigest()
    return envelope


def test_signed_host_resolver_authenticates_fresh_snapshot(binding):
    key = b"host-snapshot-key-material-0123456789"
    envelope = _signed_snapshot(binding, key)
    resolver = SignedHostBindingResolver(lambda _: envelope, verification_key=key)
    assert resolver("intent-pilot-task-332") == binding

    tampered = copy.deepcopy(envelope)
    tampered["binding"]["workspace"]["workspace_id"] = "attacker-workspace"
    with pytest.raises(BindingError, match="signature"):
        SignedHostBindingResolver(lambda _: tampered,
                                  verification_key=key)("intent-pilot-task-332")


def test_signed_host_resolver_rejects_expired_or_wrong_intent(binding):
    key = b"host-snapshot-key-material-0123456789"
    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    old_expiry = (datetime.now(timezone.utc) - timedelta(minutes=4)).isoformat()
    expired = _signed_snapshot(binding, key, issued=old, expires=old_expiry)
    with pytest.raises(BindingError, match="stale or expired"):
        SignedHostBindingResolver(lambda _: expired,
                                  verification_key=key)("intent-pilot-task-332")
    other = _signed_snapshot(binding, key, intent_id="other")
    with pytest.raises(BindingError, match="different intent"):
        SignedHostBindingResolver(lambda _: other,
                                  verification_key=key)("intent-pilot-task-332")


def test_signed_host_resolver_sanitizes_transport_exception():
    key = b"host-snapshot-key-material-0123456789"

    def fail(_):
        raise BindingError("private /host/path and token")

    resolver = SignedHostBindingResolver(fail, verification_key=key)
    with pytest.raises(BindingError) as exc:
        resolver("intent-pilot-task-332")
    assert str(exc.value) == "host snapshot source is unavailable"
