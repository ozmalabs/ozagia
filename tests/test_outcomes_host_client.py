from __future__ import annotations

import builtins
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
from threading import Thread

import pytest

from ozagia.core.outcomes import EffectRequest, OutcomeStore, revoke_pilot
from ozagia.core.outcomes.view import view
from ozagia.core.outcomes.effects import (
    action_digest_for, EffectUncertainError, effect_records, effect_status,
)
from ozagia.integrations.outcomes.dev_manager import (
    BindingError,
    EFFECT_CAPABILITY_SCHEMA,
    EFFECT_RESULT_SCHEMA,
    HostEffectCapability,
    HostEffectRefusedError,
)
from ozagia.integrations.outcomes.host_client import (
    HostBindingHttpResolver,
    HostEffectHttpClient,
    compose_host_backed_adapter,
)


def _outcome(tmp_path):
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent(
        "Add a one-line note", criteria=["The note is present"],
        context_refs=["fixture"], project_ref="fixture",
        interpretation="one-file edit", intent_id="host-client-intent")
    work = store.add_work(intent["intent_id"], "Add the note")
    attempt = store.start_attempt(intent["intent_id"], work["work_id"])
    return store, intent["intent_id"], attempt["attempt_id"]


def _revision_hash(store, intent_id):
    return store.materialize().intent(intent_id).current_revision.revision_hash


class _Server:
    def __init__(self, handler):
        self.seen = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                owner.seen.append((self.path, dict(self.headers), json.loads(raw)))
                status, body = handler(self.path, dict(self.headers), json.loads(raw))
                encoded = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, *_args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.httpd.shutdown()
        self.thread.join(timeout=2)
        self.httpd.server_close()


def test_composed_host_adapter_posts_only_capability_and_exact_edit(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    new_text = "replacement text\n"
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    action_digest = action_digest_for("docs/note.txt", expected_base, new_text)
    grant_id = "opaque-grant_123"
    epoch = 7

    def response(path, headers, request):
        assert path == f"/api/outcomes-host/capabilities/{grant_id}/apply"
        assert "Authorization" not in headers
        assert set(request) == {
            "schema", "intent_id", "attempt_id", "intent_revision_hash", "target", "expected_base",
            "new_text", "action_digest", "grant_epoch",
        }
        assert request["intent_revision_hash"] == _revision_hash(store, intent_id)
        effect = {
            "intent_id": intent_id, "attempt_id": attempt_id,
            "effect_key": grant_id, "state": "applied",
            "revision_hash": _revision_hash(store, intent_id),
            "target": "docs/note.txt", "expected_base": expected_base,
            "observed_base": expected_base,
            "new_hash": hashlib.sha256(new_text.encode()).hexdigest(),
            "action_digest": action_digest,
            "backup_ref": "/host/private/backups/secret-path",
            "applied": True, "needs_reconciliation": False,
        }
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": grant_id,
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64, "effect": effect,
        }

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        capability = HostEffectCapability(grant_id, epoch)
        result = adapter.apply(EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text=new_text, grant_epoch=epoch),
            capability=capability)

    assert result["effect"]["state"] == "applied"
    assert result["outcome_effect_ref"]
    assert result["outcome_effect_duplicate"] is False
    local_effect = effect_status(store, intent_id, grant_id)
    assert local_effect["state"] == "applied"
    assert local_effect["observed_receipt"]["host_claim_id"] == "claim-1"
    assert local_effect["observed_receipt"]["host_binding_digest"] == "a" * 64
    assert "backup_ref" not in local_effect["observed_receipt"]
    assert "/host/private/backups/secret-path" not in json.dumps(result)
    assert "/host/private/backups/secret-path" not in json.dumps(
        [record.to_dict() for record in store.materialize().records])
    projection = view(intent_id, store)
    assert any(item["effect_key"] == grant_id and item["state"] == "applied"
               for item in projection["effects"])
    assert len(server.seen) == 1
    path, _headers, request = server.seen[0]
    assert path.endswith(f"/{grant_id}/apply")
    assert request["grant_epoch"] == epoch
    assert request["action_digest"] == action_digest
    assert "project_id" not in request and "workspace_id" not in request
    receipt_events = [record for record in store.materialize().records
                      if record.payload.get("kind") == "dev_manager.effect_receipt"]
    assert len(receipt_events) == 1
    canonical_effects = effect_records(store, intent_id, grant_id)
    assert [item["state"] for item in canonical_effects] == ["intended", "applied"]


def test_host_binding_fails_closed_when_optional_crypto_is_missing(monkeypatch):
    now = datetime.now(timezone.utc)
    binding = {
        "schema": "ozagia.outcomes.dev_manager_binding.v1",
        "signature_algorithm": "Ed25519",
        "intent_id": "intent-1",
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=60)).isoformat(),
        "binding": {"intent": {"intent_id": "intent-1"}},
        "signature": "AA==",
    }

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps(binding).encode()

    class Opener:
        def open(self, *_args, **_kwargs):
            return Response()

    resolver = HostBindingHttpResolver(
        "http://127.0.0.1:1", task_id="task-1", attempt_id="attempt-1",
        operator_token="token", verification_key=b"k" * 32, opener=Opener())
    real_import = builtins.__import__

    def without_crypto(name, *args, **kwargs):
        if name == "cryptography" or name.startswith("cryptography."):
            raise ModuleNotFoundError("cryptography intentionally blocked")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_crypto)
    with pytest.raises(BindingError, match="install ozagia\\[outcomes-host\\]"):
        resolver.resolve_verified("intent-1")


@pytest.mark.parametrize("status", [400, 403, 404, 409, 422])
def test_only_typed_host_refusal_is_definitive(tmp_path, status):
    def response(_path, _headers, _request):
        return status, {"schema": "ozagia.outcomes.host_error.v1",
                        "state": "refused", "code": "grant_not_claimed"}

    with _Server(response) as server:
        client = HostEffectHttpClient(server.url)
        with pytest.raises(HostEffectRefusedError):
            client.apply_effect("grant-1", {
                "schema": "ozagia.outcomes.effect_request.v2",
                "intent_id": "i", "attempt_id": "a",
                "intent_revision_hash": "c" * 64, "target": "x",
                "expected_base": "a" * 64, "new_text": "x",
                "action_digest": "b" * 64, "grant_epoch": 1,
            })


def test_current_host_http_409_refusal_shape_is_definitive():
    def response(_path, _headers, _request):
        return 409, {"schema": "ozagia.outcomes.host_error.v1",
                     "state": "refused", "code": "effect_not_claimed"}

    with _Server(response) as server:
        client = HostEffectHttpClient(server.url)
        with pytest.raises(HostEffectRefusedError, match="host refused"):
            client.apply_effect("grant-1", {
                "schema": "ozagia.outcomes.effect_request.v2",
                "intent_id": "i", "attempt_id": "a",
                "intent_revision_hash": "c" * 64, "target": "x",
                "expected_base": "a" * 64, "new_text": "x",
                "action_digest": "b" * 64, "grant_epoch": 1,
            })


def test_typed_host_refusal_is_durably_journaled_without_host_detail(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()

    def response(_path, _headers, _request):
        return 409, {"schema": "ozagia.outcomes.host_error.v1",
                     "state": "refused", "code": "effect_not_claimed"}

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text="replacement\n", grant_epoch=1)
        with pytest.raises(HostEffectRefusedError, match="host refused"):
            adapter.apply(request, capability=HostEffectCapability("grant-1", 1))

    refused = [record for record in store.materialize().records
               if record.payload.get("kind") == "dev_manager.effect_refused"]
    assert len(refused) == 1
    event = refused[0].payload["data"]
    assert event["schema"] == "ozagia.outcomes.dev_manager_effect_refusal.v1"
    assert event["effect"]["state"] == "refused"
    assert event["effect"]["reason_code"] == "host_refused_before_effect"
    assert "private host detail" not in json.dumps(event)


def test_unresolved_host_effect_fences_revision_and_terminal_transitions(tmp_path):
    from ozagia.core.outcomes import OutcomeTransitionError

    store, intent_id, attempt_id = _outcome(tmp_path)
    revision = _revision_hash(store, intent_id)
    work_id = next(iter(store.materialize().work))
    store.record_effect(
        intent_id, attempt_id, "grant-pending", state_name="intended",
        target="docs/note.txt", expected_base="a" * 64,
        revision_hash=revision, require_current_revision=True,
        require_running_attempt=True, grant_epoch=1,
        actor="dev_manager_adapter", detail="test reservation")
    with pytest.raises(OutcomeTransitionError, match="effect is in flight"):
        store.revise_intent(intent_id, "revise during host request")
    with pytest.raises(OutcomeTransitionError, match="cannot be terminalized"):
        store.transition_intent(intent_id, "failed", reason="cancel pending effect")
    with pytest.raises(OutcomeTransitionError, match="cannot be terminalized"):
        store.transition_work(intent_id, work_id, "failed", reason="close pending effect")
    with pytest.raises(OutcomeTransitionError, match="effect is in flight"):
        store.finish_attempt(intent_id, attempt_id, "failed")


def test_cancelled_intent_is_refused_before_host_request(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    store.cancel_intent(intent_id, reason="operator cancelled")
    calls = []

    def response(*args):
        calls.append(args)
        return 200, {}

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base="a" * 64, new_text="replacement\n", grant_epoch=1)
        with pytest.raises(Exception, match="effect intent is not active"):
            adapter.apply(request, capability=HostEffectCapability("g", 1))
    assert calls == []


def test_prior_local_revocation_blocks_host_request(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    revoke_pilot(store, intent_id, epoch=1,
                 targets=["docs/note.txt"], reason="revoke before apply")
    calls = []

    def response(*args):
        calls.append(args)
        return 200, {}

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base="a" * 64, new_text="replacement\n", grant_epoch=1)
        with pytest.raises(BindingError, match="revoked"):
            adapter.apply(request, capability=HostEffectCapability("g", 1))
    assert calls == []


def test_adapter_reservation_atomically_fences_local_changes_during_host_call(tmp_path):
    from ozagia.core.outcomes import OutcomeTransitionError

    store, intent_id, attempt_id = _outcome(tmp_path)
    work_id = next(iter(store.materialize().work))
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    new_text = "host edit\n"
    action_digest = action_digest_for("docs/note.txt", expected_base, new_text)
    blocked = []

    def response(_path, _headers, request):
        # Revisions and terminal transitions are attempted after the client
        # has posted, which proves it reserved under the journal lock first.
        operations = [
            lambda: store.revise_intent(intent_id, "racing revision"),
            lambda: store.cancel_intent(intent_id, reason="racing cancel"),
            lambda: store.transition_work(intent_id, work_id, "failed",
                                          reason="racing close"),
            lambda: store.finish_attempt(intent_id, attempt_id, "failed"),
            lambda: revoke_pilot(
                store, intent_id, epoch=1,
                targets=["docs/note.txt"], reason="racing revoke"),
        ]
        for operation in operations:
            with pytest.raises(OutcomeTransitionError):
                operation()
            blocked.append(True)
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": "fenced-grant",
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64,
            "effect": {
                "intent_id": intent_id, "attempt_id": attempt_id,
                "revision_hash": request["intent_revision_hash"],
                "effect_key": "fenced-grant", "state": "applied",
                "target": "docs/note.txt", "expected_base": expected_base,
                "observed_base": expected_base,
                "new_hash": hashlib.sha256(new_text.encode()).hexdigest(),
                "action_digest": action_digest, "applied": True,
                "needs_reconciliation": False,
            },
        }

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text=new_text, grant_epoch=1)
        result = adapter.apply(request, capability=HostEffectCapability("fenced-grant", 1))

    assert len(blocked) == 5
    assert result["effect"]["state"] == "applied"
    # Once the host receipt resolves the reservation, the local revocation can
    # be committed; a later application at this grant epoch will see it.
    revoke_pilot(store, intent_id, epoch=1,
                 targets=["docs/note.txt"], reason="revoke after receipt")
    store.revise_intent(intent_id, "revision after receipt is resolved")


def test_uncertain_http_status_becomes_adapter_uncertain(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    def response(_path, _headers, _request):
        return 503, {"schema": "ozagia.outcomes.host_error.v1",
                     "state": "uncertain", "code": "reconcile"}

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base="a" * 64, new_text="x", grant_epoch=1)
        with pytest.raises(EffectUncertainError, match="reconcile before retry"):
            adapter.apply(request, capability=HostEffectCapability("grant-1", 1))
    uncertain = [record for record in store.materialize().records
                 if record.payload.get("kind") == "dev_manager.effect_uncertain"]
    assert len(uncertain) == 1
    event = uncertain[0].payload["data"]
    assert event["schema"] == "ozagia.outcomes.dev_manager_effect_uncertain.v1"
    assert event["grant_id"] == "grant-1"
    assert event["effect"]["state"] == "uncertain"
    assert event["effect"]["reason_code"] == "transport"
    assert event["effect"]["target"] == "docs/note.txt"
    assert "backup_ref" not in event["effect"]


def test_incomplete_applied_receipt_is_uncertain_and_durably_recorded(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    action_digest = action_digest_for("docs/note.txt", expected_base, "replacement\n")

    def response(_path, _headers, _request):
        # A host may already have applied the write; missing result hashes make
        # this an uncertain receipt, never a successful local audit record.
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": "grant-1",
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64,
            "effect": {
                "intent_id": intent_id, "attempt_id": attempt_id,
                "revision_hash": store.materialize().intent(intent_id).current_revision.revision_hash,
                "effect_key": "grant-1", "state": "applied",
                "target": "docs/note.txt", "expected_base": expected_base,
                "action_digest": action_digest,
            },
        }

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text="replacement\n", grant_epoch=1)
        with pytest.raises(EffectUncertainError, match="valid result digest"):
            adapter.apply(request, capability=HostEffectCapability("grant-1", 1))

    records = store.materialize().records
    assert not any(record.payload.get("kind") == "dev_manager.effect_receipt"
                   for record in records)
    uncertain = [record for record in records
                 if record.payload.get("kind") == "dev_manager.effect_uncertain"]
    assert len(uncertain) == 1
    effect = uncertain[0].payload["data"]["effect"]
    assert effect["reason_code"] == "receipt_result"
    assert effect["claim_id"] == "claim-1"
    assert effect["binding_digest"] == "a" * 64
    assert "backup_ref" not in effect


def test_applied_receipt_with_wrong_new_hash_is_uncertain(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    new_text = "replacement\n"
    action_digest = action_digest_for("docs/note.txt", expected_base, new_text)

    def response(_path, _headers, _request):
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": "grant-1",
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64,
            "effect": {
                "intent_id": intent_id, "attempt_id": attempt_id,
                "revision_hash": store.materialize().intent(intent_id).current_revision.revision_hash,
                "effect_key": "grant-1", "state": "applied",
                "target": "docs/note.txt", "expected_base": expected_base,
                "observed_base": expected_base, "new_hash": "b" * 64,
                "action_digest": action_digest, "applied": True,
                "needs_reconciliation": False,
            },
        }

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text=new_text, grant_epoch=1)
        with pytest.raises(EffectUncertainError, match="valid result digest"):
            adapter.apply(request, capability=HostEffectCapability("grant-1", 1))

    records = store.materialize().records
    assert not any(record.payload.get("kind") == "dev_manager.effect_receipt"
                   for record in records)
    uncertain = [record for record in records
                 if record.payload.get("kind") == "dev_manager.effect_uncertain"]
    assert len(uncertain) == 1
    effect = uncertain[0].payload["data"]["effect"]
    assert effect["reason_code"] == "receipt_result"
    assert effect["new_hash"] == "b" * 64
    canonical = effect_status(store, intent_id, "grant-1")
    assert canonical is not None
    assert canonical["state"] == "uncertain"
    assert canonical["observed_receipt"]["new_hash"] == "b" * 64


def test_applied_receipt_with_wrong_intent_revision_is_uncertain(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    new_text = "replacement\n"
    action_digest = action_digest_for("docs/note.txt", expected_base, new_text)

    def response(_path, _headers, _request):
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": "grant-1",
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64,
            "effect": {
                "intent_id": intent_id, "attempt_id": attempt_id,
                "revision_hash": "0" * 64,
                "effect_key": "grant-1", "state": "applied",
                "target": "docs/note.txt", "expected_base": expected_base,
                "observed_base": expected_base,
                "new_hash": hashlib.sha256(new_text.encode()).hexdigest(),
                "action_digest": action_digest, "applied": True,
                "needs_reconciliation": False,
            },
        }

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text=new_text, grant_epoch=1)
        with pytest.raises(EffectUncertainError, match="does not match the grant"):
            adapter.apply(request, capability=HostEffectCapability("grant-1", 1))

    assert effect_status(store, intent_id, "grant-1")["state"] == "uncertain"


def test_stale_attempt_revision_is_refused_before_host_request(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    store.revise_intent(intent_id, "new revision after attempt start")
    requests = []

    def response(*args):
        requests.append(args)
        return 409, {"schema": "ozagia.outcomes.host_error.v1",
                     "state": "refused", "code": "unused"}

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base="a" * 64, new_text="replacement\n", grant_epoch=1)
        with pytest.raises(BindingError, match="stale intent revision"):
            adapter.apply(request, capability=HostEffectCapability("grant-1", 1))
    assert requests == []


def test_applied_receipt_accepts_hash_with_preserved_utf8_bom(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"\xef\xbb\xbfold contents\n").hexdigest()
    new_text = "replacement\n"
    action_digest = action_digest_for("docs/note.txt", expected_base, new_text)
    bom_new_hash = hashlib.sha256(b"\xef\xbb\xbf" + new_text.encode("utf-8")).hexdigest()

    def response(_path, _headers, _request):
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": "grant-1",
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64,
            "effect": {
                "intent_id": intent_id, "attempt_id": attempt_id,
                "revision_hash": store.materialize().intent(intent_id).current_revision.revision_hash,
                "effect_key": "grant-1", "state": "applied",
                "target": "docs/note.txt", "expected_base": expected_base,
                "observed_base": expected_base, "new_hash": bom_new_hash,
                "action_digest": action_digest, "applied": True,
                "needs_reconciliation": False,
            },
        }

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text=new_text, grant_epoch=1)
        result = adapter.apply(request, capability=HostEffectCapability("grant-1", 1))

    assert result["effect"]["state"] == "applied"
    assert result["effect"]["new_hash"] == bom_new_hash


def test_unresolved_effect_blocks_new_grant_but_allows_same_grant_reconciliation(tmp_path):
    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    new_text = "replacement\n"
    action_digest = action_digest_for("docs/note.txt", expected_base, new_text)
    seen = []

    def response(_path, _headers, request):
        seen.append(request)
        if len(seen) == 1:
            return 503, {"state": "uncertain"}
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": "grant-1",
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64,
            "effect": {
                "intent_id": intent_id, "attempt_id": attempt_id,
                "revision_hash": store.materialize().intent(intent_id).current_revision.revision_hash,
                "effect_key": "grant-1", "state": "applied",
                "target": "docs/note.txt", "expected_base": expected_base,
                "observed_base": expected_base,
                "new_hash": hashlib.sha256(new_text.encode("utf-8")).hexdigest(),
                "action_digest": action_digest, "applied": True,
                "needs_reconciliation": False,
            },
        }

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text=new_text, grant_epoch=1)
        same = HostEffectCapability("grant-1", 1)
        with pytest.raises(EffectUncertainError, match="outcome is unknown"):
            adapter.apply(request, capability=same)
        with pytest.raises(EffectUncertainError, match="another grant"):
            adapter.apply(request, capability=HostEffectCapability("grant-2", 1))
        result = adapter.apply(request, capability=same)

    assert len(seen) == 2
    assert [item["grant_epoch"] for item in seen] == [1, 1]
    assert result["effect"]["state"] == "applied"
    assert effect_status(store, intent_id, "grant-1")["state"] == "applied"


def test_uncertain_audit_event_fences_new_grant_when_effect_projection_write_fails(
        tmp_path, monkeypatch):
    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    new_text = "replacement after uncertain response\n"
    action_digest = action_digest_for("docs/note.txt", expected_base, new_text)
    requests = []

    def response(_path, _headers, request):
        requests.append(request)
        if len(requests) == 1:
            return 503, {"state": "uncertain"}
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA, "grant_id": "grant-1",
            "state": "claimed", "claim_id": "claim-1",
            "binding_digest": "a" * 64,
            "effect": {
                "intent_id": intent_id, "attempt_id": attempt_id,
                "revision_hash": store.materialize().intent(intent_id).current_revision.revision_hash,
                "effect_key": "grant-1", "state": "applied",
                "target": "docs/note.txt", "expected_base": expected_base,
                "observed_base": expected_base,
                "new_hash": hashlib.sha256(new_text.encode()).hexdigest(),
                "action_digest": action_digest, "applied": True,
                "needs_reconciliation": False,
            },
        }

    original_record_effect = store.record_effect

    def fail_uncertain_projection(*args, **kwargs):
        if kwargs.get("state_name") == "uncertain":
            raise OSError("simulated canonical journal failure")
        return original_record_effect(*args, **kwargs)

    with _Server(response) as server:
        adapter = compose_host_backed_adapter(store, base_url=server.url)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id, target="docs/note.txt",
            expected_base=expected_base, new_text=new_text, grant_epoch=1)
        monkeypatch.setattr(store, "record_effect", fail_uncertain_projection)
        with pytest.raises(EffectUncertainError, match="outcome is unknown"):
            adapter.apply(request, capability=HostEffectCapability("grant-1", 1))
        monkeypatch.setattr(store, "record_effect", original_record_effect)

        uncertain = [record for record in store.materialize().records
                     if record.payload.get("kind") == "dev_manager.effect_uncertain"]
        assert len(uncertain) == 1
        assert effect_status(store, intent_id, "grant-1")["state"] == "intended"

        with pytest.raises(EffectUncertainError, match="another grant"):
            adapter.apply(request, capability=HostEffectCapability("grant-2", 1))
        assert len(requests) == 1

        result = adapter.apply(request, capability=HostEffectCapability("grant-1", 1))

    assert result["effect"]["state"] == "applied"
    assert len(requests) == 2
    assert effect_status(store, intent_id, "grant-1")["state"] == "applied"


def test_capability_parser_accepts_exact_host_issue_grant_shape():
    capability = HostEffectCapability.from_host_response({
        "grant_id": "opaque-grant_123", "grant_epoch": 9,
    })
    assert capability == HostEffectCapability("opaque-grant_123", 9)
    # The versioned wrapper remains available to a compatible broker, but
    # neither form permits authority scope or other extra fields.
    assert HostEffectCapability.from_host_response({
        "schema": EFFECT_CAPABILITY_SCHEMA,
        "grant_id": "opaque-grant_123", "grant_epoch": 9,
    }) == capability
    with pytest.raises(BindingError, match="unsupported"):
        HostEffectCapability.from_host_response({
            "grant_id": "opaque-grant_123", "grant_epoch": 9,
            "project_id": "forged",
        })


def test_fastapi_body_validation_422_is_definitive_pre_route_refusal():
    def response(_path, _headers, _request):
        return 422, {"detail": [{"loc": ["body", "new_text"],
                                  "type": "string_too_long",
                                  "msg": "String should have at most 1048576 characters"}]}

    with _Server(response) as server:
        client = HostEffectHttpClient(server.url)
        with pytest.raises(HostEffectRefusedError):
            client.apply_effect("grant-1", {
                "schema": "ozagia.outcomes.effect_request.v2",
                "intent_id": "i", "attempt_id": "a",
                "intent_revision_hash": "c" * 64, "target": "x",
                "expected_base": "a" * 64, "new_text": "x",
                "action_digest": "b" * 64, "grant_epoch": 1,
            })


def test_host_client_rejects_over_limit_text_before_network():
    def response(_path, _headers, _request):
        pytest.fail("oversized effect must not reach the host")

    with _Server(response) as server:
        client = HostEffectHttpClient(server.url)
        with pytest.raises(BindingError, match="1 MiB limit"):
            client.apply_effect("grant-1", {
                "schema": "ozagia.outcomes.effect_request.v2",
                "intent_id": "i", "attempt_id": "a",
                "intent_revision_hash": "c" * 64, "target": "x",
                "expected_base": "a" * 64, "new_text": "x" * (1_048_577),
                "action_digest": "b" * 64, "grant_epoch": 1,
            })


def test_top_level_cli_effect_action_uses_configured_host_adapter(tmp_path, monkeypatch, capsys):
    from ozagia import cli

    store, intent_id, attempt_id = _outcome(tmp_path)
    expected_base = hashlib.sha256(b"old contents\n").hexdigest()
    new_text = "replacement from the configured CLI\n"
    text_path = tmp_path / "replacement.txt"
    text_path.write_text(new_text, encoding="utf-8")
    grant_id, epoch = "cli-grant-opaque", 11

    def response(path, _headers, request):
        assert path == f"/api/outcomes-host/capabilities/{grant_id}/apply"
        assert request == {
            "schema": "ozagia.outcomes.effect_request.v2",
            "intent_id": intent_id,
            "attempt_id": attempt_id,
            "intent_revision_hash": store.materialize().intent(intent_id).current_revision.revision_hash,
            "target": "docs/pilot.txt",
            "expected_base": expected_base,
            "new_text": new_text,
            "action_digest": action_digest_for("docs/pilot.txt", expected_base, new_text),
            "grant_epoch": epoch,
        }
        digest = request["action_digest"]
        effect = {
            "intent_id": intent_id,
            "attempt_id": attempt_id,
            "revision_hash": store.materialize().intent(intent_id).current_revision.revision_hash,
            "effect_key": grant_id,
            "state": "applied",
            "target": "docs/pilot.txt",
            "expected_base": expected_base,
            "observed_base": expected_base,
            "new_hash": hashlib.sha256(new_text.encode()).hexdigest(),
            "action_digest": digest,
            "applied": True,
            "needs_reconciliation": False,
        }
        return 200, {
            "schema": EFFECT_RESULT_SCHEMA,
            "grant_id": grant_id,
            "state": "claimed",
            "claim_id": "cli-claim-1",
            "binding_digest": "c" * 64,
            "effect": effect,
        }

    monkeypatch.setenv("OZAGIA_OUTCOMES_HOST_GRANT",
                       json.dumps({"grant_id": grant_id, "grant_epoch": epoch}))
    with _Server(response) as server:
        monkeypatch.setenv("OZAGIA_OUTCOMES_HOST_URL", server.url)
        status = cli.main([
            "outcomes", "effect", "--intent", intent_id, "--attempt", attempt_id,
            "--target", "docs/pilot.txt", "--expected-base", expected_base,
            "--new-text-file", str(text_path), "--root", str(tmp_path), "--json",
        ])
        assert len(server.seen) == 1
    assert status == 0
    output = json.loads(capsys.readouterr().out)
    assert output["effect"]["state"] == "applied"
    assert output["event_ref"]
    assert any(record.payload.get("kind") == "dev_manager.effect_receipt"
               for record in store.materialize().records)


def test_capability_catalogue_declares_host_effect_cli_runtime():
    from ozagia.core.capabilities import catalogue

    rows = {item.id: item for item in catalogue()}
    host_effect = rows["cap:outcomes.host_effect"]
    assert host_effect.side_effect == "write"
    assert "cli:ozagia.outcomes.effect" in host_effect.surfaces
    assert "host-issued OZAGIA_OUTCOMES_HOST_GRANT" in host_effect.prerequisites


def test_outcomes_cli_help_distinguishes_views_from_host_effect(capsys):
    from ozagia import outcomes_cli

    with pytest.raises(SystemExit) as exc_info:
        outcomes_cli.main(["--help"])
    assert exc_info.value.code == 0
    help_text = capsys.readouterr().out
    assert "host-authorized effect" in help_text
    assert "one exact edit through a host-issued capability" in help_text


@pytest.mark.parametrize("url", [
    "http://example.com", "http://user:secret@127.0.0.1:8080",
    "https://host.invalid/path?token=x", "file:///tmp/host",
    "https://host.invalid/a/../b", "https://host.invalid/%2e%2e/escape",
])
def test_host_client_rejects_unsafe_endpoint_configuration(url):
    from ozagia.integrations.outcomes.dev_manager import AdapterConfigurationError
    with pytest.raises(AdapterConfigurationError):
        HostEffectHttpClient(url)
