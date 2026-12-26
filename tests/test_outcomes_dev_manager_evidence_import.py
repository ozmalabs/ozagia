"""Authenticated Dev Manager context stays descriptive and pin-bound."""

from __future__ import annotations

import copy
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import OutcomeNotFoundError, OutcomeStaleError
from ozagia.core.outcomes.gates import _validation_records
from ozagia.integrations.outcomes.dev_manager import (
    BindingError,
    resolve_and_pin_host_work,
)
from ozagia.integrations.outcomes.evidence_import import import_dev_manager_context
from ozagia.integrations.outcomes.host_client import (
    DevManagerEvidenceHttpClient,
    HostBindingHttpResolver,
)


def _setup(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw)
    store = OutcomeStore(tmp_path, host_binding_verification_key=public_key)
    intent_id = "external-context-intent"
    intent = store.submit_intent("Review external attempt context",
        criteria=["External reports remain descriptive"], intent_id=intent_id)
    work = store.add_work(intent_id, "Host-reviewed work", work_id="work-1")
    attempt_id = "attempt-1"
    revision = intent["revision_hash"]
    pin_values = {
        "intent_id": intent_id,
        "revision_hash": revision,
        "task_id": "332",
        "work_id": work["work_id"],
        "attempt_id": attempt_id,
        "project_id": "ozagia",
        "repository_id": "ozagia",
        "workspace_id": "workspace-1",
        "component_id": "integrations",
        "repository_revision": "a" * 40,
    }
    binding = {
        "schema": "ozagia.outcomes.dev_manager_binding.v1",
        "intent": {"intent_id": intent_id, "revision_hash": revision},
        "work_item": {"work_id": pin_values["work_id"], "task_id": "332",
            "intent_id": intent_id, "revision_hash": revision,
            "attempt_id": pin_values["attempt_id"]},
        "project": {"project_id": "ozagia", "registered": True},
        "workspace": {"workspace_id": "workspace-1", "repository_id": "ozagia",
            "component_id": "integrations", "project_id": "ozagia",
            "registered": True, "repository_revision": "a" * 40},
        "authority": {"principal": "operator", "decision_id": "decision-1",
            "intent_id": intent_id, "operation": "outcomes.apply",
            "visible": True, "authorized": True, "revoked": False,
            "intent_revision_hash": revision, "project_id": "ozagia",
            "workspace_id": "workspace-1"},
    }
    resolver, _private, _public = _signed_resolver(
        intent_id, attempt_id, "332", binding, private_key=private_key)
    pin = resolve_and_pin_host_work(
        store, resolver, intent_id, task_id="332", attempt_id=attempt_id,
        component_id="integrations", repository_revision="a" * 40)
    store.start_attempt(
        intent_id, work["work_id"], attempt_id=attempt_id,
        baseline_ref=pin.pin_ref)
    diff = hashlib.sha256(b"frozen diff").hexdigest()
    head = hashlib.sha256(b"frozen head").hexdigest()
    attempt_response = {
        "id": pin.attempt_id, "task_id": 332, "status": "ready_for_review",
        "result": {"workspace_id": pin.workspace_id,
            "repository": pin.repository_id, "commit": pin.repository_revision,
            "review_evidence": {"diff_sha256": diff, "head_sha256": head,
                "base_commit": pin.repository_revision},
            "finalization": {"state": "passed", "finalized_at_ms": 1234}},
    }
    validation = {"state": "passed", "started_at": "2026-11-30T00:00:00Z",
        "finished_at": "2026-11-30T00:01:00Z", "diff_sha256": diff,
        "head_sha256": head, "results": [{"id": "lint", "status": "passed"}]}
    review = {"attempt_status": "ready_for_review",
        "binding": {"diff_sha256": diff, "head_sha256": head,
            "base_commit": pin.repository_revision, "finalized_at_ms": 1234},
        "mechanical": {"can_pass": True, "finalization_state": "passed"},
        "decision": {"id": "accepted-1", "decision": "accept", "stale": False},
        "latest_verdict": None,
    }

    class Reader:
        def __init__(self):
            self.calls = []
            self.items = {"attempt": attempt_response,
                          "validation": validation, "review": review}

        def _get(self, name, requested):
            self.calls.append((name, requested))
            return copy.deepcopy(self.items[name])

        def get_attempt(self, requested):
            return self._get("attempt", requested)

        def get_validation(self, requested):
            return self._get("validation", requested)

        def get_review(self, requested):
            return self._get("review", requested)

    return store, pin, binding, Reader(), resolver, private_key


def _signed_resolver(intent_id, attempt_id, task_id, binding, *,
                     bindings=None, expired=False, private_key=None):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = private_key or Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw)

    class SignedOpener:
        def __init__(self):
            self.calls = 0

        def open(self, _request, timeout):
            selected = binding
            if bindings:
                selected = bindings[min(self.calls, len(bindings) - 1)]
            self.calls += 1
            now = datetime.now(timezone.utc)
            issued = now - timedelta(minutes=3) if expired else now - timedelta(seconds=1)
            value = {
                "schema": "ozagia.outcomes.dev_manager_binding.v1",
                "signature_algorithm": "Ed25519",
                "intent_id": intent_id,
                "issued_at": issued.isoformat(),
                "expires_at": (issued + timedelta(seconds=60)).isoformat(),
                "binding": copy.deepcopy(selected),
            }
            body = json.dumps(value, sort_keys=True, separators=(",", ":"),
                              ensure_ascii=True).encode()
            value["signature"] = base64.urlsafe_b64encode(
                private.sign(body)).decode().rstrip("=")
            return _Response(json.dumps(value).encode())

    return HostBindingHttpResolver(
        "https://review.example", task_id=task_id,
        attempt_id=attempt_id, operator_token="secret-token",
        verification_key=public, opener=SignedOpener()), private, public


def test_import_records_single_descriptive_event_not_gate_evidence(tmp_path):
    store, pin, binding, reader, resolver, _private = _setup(tmp_path)
    # Dev Manager's execution DTO exposes the checkout path, whereas the pin
    # carries the canonical repository ID from ProjectStore.
    reader.items["attempt"]["result"]["repository"] = "/managed/workspace/repo"
    imported = import_dev_manager_context(
        store, pin, resolver=resolver, reader=reader)
    assert imported["gate_eligible"] is False
    assert len(reader.calls) == 6
    assert imported["summary"]["consistency"] == "stable_double_read_non_atomic"
    assert imported["summary"]["recipe_validation"]["state"] == "passed"
    assert imported["summary"]["review_context"]["decision"]["decision"] == "accept"
    assert "operator" not in json.dumps(imported)
    host_binding = imported["summary"]["host_binding_provenance"]
    assert host_binding["verification_key_id"] == resolver.verification_key_id
    assert len(host_binding["before_read_envelope_sha256"]) == 64
    assert len(host_binding["after_read_envelope_sha256"]) == 64

    state = store.materialize()
    assert not state.evidence
    assert any(record.event == "event.appended"
               and record.payload.get("kind") == "dev_manager.evidence_imported"
               for record in state.records)
    intent = state.intent(pin.intent_id)
    with pytest.raises(OutcomeNotFoundError, match="does not exist"):
        _validation_records(store, state, intent, (imported["event_ref"],),
                            revision_hash=pin.revision_hash)


def test_review_binding_allowlists_fields_and_pin_selection_is_work_scoped(tmp_path):
    store, pin, _binding, reader, resolver, _private = _setup(tmp_path)
    reader.items["review"]["binding"].update({
        "private_note": "must not be imported",
        "internal_path": "/not-for-journal",
    })
    other_work_pin = {**pin.as_expected(), "work_id": "other-work",
                      "attempt_id": "other-attempt", "pin_ref": "other-ref"}
    store.append_event(pin.intent_id, "dev_manager.work_pinned", {
        "schema": "ozagia.outcomes.dev_manager_work_pin.v1",
        "pin": other_work_pin,
    }, actor="dev_manager_adapter")

    imported = import_dev_manager_context(
        store, pin, resolver=resolver, reader=reader)
    assert imported["summary"]["review_context"]["binding"] == {
        "diff_sha256": imported["summary"]["attempt"]["diff_sha256"],
        "head_sha256": imported["summary"]["attempt"]["head_sha256"],
        "base_commit": pin.repository_revision,
        "finalized_at_ms": 1234,
    }
    serialized = json.dumps(imported["summary"])
    assert "private_note" not in serialized
    assert "internal_path" not in serialized
    assert "/not-for-journal" not in serialized


def test_revision_change_after_final_host_read_creates_no_partial_import(tmp_path):
    store, pin, _binding, reader, resolver, _private = _setup(tmp_path)
    append_event = store.append_event

    def revise_immediately_before_append(intent_id, event_type, *args, **kwargs):
        if event_type == "dev_manager.evidence_imported":
            store.revise_intent(intent_id,
                                requested_outcome="Changed after host read")
        return append_event(intent_id, event_type, *args, **kwargs)

    store.append_event = revise_immediately_before_append
    with pytest.raises(OutcomeStaleError, match="revision is no longer current"):
        import_dev_manager_context(
            store, pin, resolver=resolver, reader=reader)
    state = store.materialize()
    assert not any(record.event == "dev_manager.evidence_imported"
                   for record in state.records)
    assert not any(record.event == "event.appended"
                   and record.payload.get("kind") == "dev_manager.evidence_imported"
                   for record in state.records)
    assert not state.evidence


@pytest.mark.parametrize(("future_us", "accepted"), [(999, True), (1001, False)])
def test_pinned_envelope_allows_only_millisecond_clock_truncation(
        future_us, accepted):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from ozagia.core.outcomes.errors import OutcomeStaleError
    from ozagia.core.outcomes.store import _verify_pinned_envelope

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw)
    now_ms = 1_800_000_000_000
    now = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
    issued = now + timedelta(microseconds=future_us)
    expires = issued + timedelta(seconds=60)
    envelope = {
        "schema": "ozagia.outcomes.dev_manager_binding.v1",
        "signature_algorithm": "Ed25519",
        "intent_id": "intent-clock-boundary",
        "issued_at": issued.isoformat(),
        "expires_at": expires.isoformat(),
        "binding": {"intent": {"intent_id": "intent-clock-boundary"}},
    }
    canonical = json.dumps(envelope, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True).encode()
    envelope["signature"] = base64.urlsafe_b64encode(
        private.sign(canonical)).decode().rstrip("=")

    if accepted:
        assert _verify_pinned_envelope(
            envelope, "intent-clock-boundary", public, now_ms) == envelope["binding"]
    else:
        with pytest.raises(OutcomeStaleError, match="invalid or expired"):
            _verify_pinned_envelope(
                envelope, "intent-clock-boundary", public, now_ms)


def test_import_rejects_missing_or_stale_durable_pin_before_host_reads(tmp_path):
    store, pin, binding, reader, resolver, _private = _setup(tmp_path)
    store.revise_intent(pin.intent_id, requested_outcome="Updated scope")
    with pytest.raises(BindingError, match="revision changed"):
        import_dev_manager_context(
            store, pin, resolver=resolver, reader=reader)
    assert reader.calls == []


def test_import_requires_latest_exact_pin_ref_and_fresh_signed_binding(tmp_path):
    from dataclasses import replace

    store, pin, binding, reader, resolver, private = _setup(tmp_path)
    forged = replace(pin, pin_ref="or-forged")
    with pytest.raises(BindingError, match="durable journal"):
        import_dev_manager_context(
            store, forged, resolver=resolver, reader=reader)
    assert reader.calls == []

    store, pin, binding, reader, resolver, _private = _setup(tmp_path / "second")
    store.append_event(pin.intent_id, "dev_manager.work_pinned", {
        "schema": "ozagia.outcomes.dev_manager_work_pin.v1",
        "pin": {**pin.as_expected(), "attempt_id": "newer-attempt"},
    }, actor="untrusted-caller")
    with pytest.raises(BindingError, match="does not match the durable journal"):
        import_dev_manager_context(
            store, pin, resolver=resolver, reader=reader)
    assert reader.calls == []

    store, pin, binding, reader, _resolver, private = _setup(tmp_path / "third")
    expired, _private, _public = _signed_resolver(
        pin.intent_id, pin.attempt_id, pin.task_id, binding,
        expired=True, private_key=private)
    with pytest.raises(BindingError, match="signed host binding"):
        import_dev_manager_context(
            store, pin, resolver=expired, reader=reader)
    assert reader.calls == []

    store, pin, binding, reader, _resolver, _private = _setup(tmp_path / "fourth")
    untrusted, _private, _public = _signed_resolver(
        pin.intent_id, pin.attempt_id, pin.task_id, binding)
    with pytest.raises(BindingError, match="trusted verification key"):
        import_dev_manager_context(
            store, pin, resolver=untrusted, reader=reader)
    assert reader.calls == []


def test_import_does_not_skip_newer_unsupported_pin_schema(tmp_path):
    store, pin, _, reader, resolver, _ = _setup(tmp_path)
    store.append_event(pin.intent_id, "dev_manager.work_pinned", {
        "schema": "unsupported",
        "pin": {"intent_id": pin.intent_id, "work_id": pin.work_id},
    })
    before = store.journal.read_bytes()
    with pytest.raises(BindingError, match="latest durable work pin schema is unsupported"):
        import_dev_manager_context(store, pin, resolver=resolver, reader=reader)
    assert reader.calls == []
    assert store.journal.read_bytes() == before


@pytest.mark.parametrize(("change", "message"), [
    ("attempt_only", "review status does not match the attempt"),
    ("attempt_and_review", "host evidence changed during the read"),
    ("unprojected_field", "host evidence changed during the read"),
])
def test_import_rejects_second_attempt_drift_without_appending(tmp_path, change, message):
    store, pin, _, reader, resolver, _ = _setup(tmp_path)
    get_attempt = reader.get_attempt

    def read_attempt(attempt_id):
        attempt = get_attempt(attempt_id)
        if reader.calls.count(("attempt", attempt_id)) == 2:
            if change == "unprojected_field":
                # Only the raw response changes; its projected fields are stable.
                attempt["display_note"] = "updated"
            else:
                attempt["status"] = "failed"
                if change == "attempt_and_review":
                    reader.items["review"]["attempt_status"] = "failed"
        return attempt

    reader.get_attempt = read_attempt
    before = store.journal.read_bytes()
    with pytest.raises(BindingError, match=message):
        import_dev_manager_context(store, pin, resolver=resolver, reader=reader)
    assert reader.calls == [(name, pin.attempt_id)
                            for name in ("attempt", "validation", "review")] * 2
    assert store.journal.read_bytes() == before


def test_import_rejects_mixed_attempt_binding_and_host_change(tmp_path):
    store, pin, binding, reader, resolver, _private = _setup(tmp_path)
    reader.items["review"]["binding"]["diff_sha256"] = "f" * 64
    with pytest.raises(BindingError, match="another attempt state"):
        import_dev_manager_context(
            store, pin, resolver=resolver, reader=reader)
    assert not any(record.event == "event.appended"
                   and record.payload.get("kind") == "dev_manager.evidence_imported"
                   for record in store.materialize().records)

    second_root = tmp_path / "second"
    second_root.mkdir()
    store, pin, binding, reader, resolver, _private = _setup(second_root)
    get_validation = reader.get_validation

    def changed_second_validation(attempt_id):
        if sum(name == "validation" for name, _ in reader.calls) == 1:
            reader.items["validation"]["state"] = "failed"
        return get_validation(attempt_id)

    reader.get_validation = changed_second_validation
    with pytest.raises(BindingError, match="changed during the read"):
        import_dev_manager_context(
            store, pin, resolver=resolver, reader=reader)
    assert not any(record.event == "event.appended"
                   and record.payload.get("kind") == "dev_manager.evidence_imported"
                   for record in store.materialize().records)


class _Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload
        self.status = 200

    def read(self, _size):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


class _Opener:
    def __init__(self):
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        return _Response(b'{"id":"attempt-1"}')


def test_evidence_http_client_uses_bearer_gets_without_redirecting(tmp_path):
    opener = _Opener()
    client = DevManagerEvidenceHttpClient(
        "https://review.example", operator_token="secret-token", opener=opener)
    assert client.get_attempt("attempt-1")["id"] == "attempt-1"
    assert client.get_validation("attempt-1")["id"] == "attempt-1"
    assert client.get_review("attempt-1")["id"] == "attempt-1"
    assert [request.get_method() for request, _ in opener.requests] == ["GET"] * 3
    assert all(request.get_header("Authorization") == "Bearer secret-token"
               for request, _ in opener.requests)
    assert all("secret-token" not in request.full_url for request, _ in opener.requests)
    assert all("/api/execution/attempts/attempt-1" in request.full_url
               for request, _ in opener.requests)
