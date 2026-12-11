"""The run policy over HTTP: previews, the assurance each level needs, approval routes, roles and audit.

The sign-in is an in-memory stand-in that also keeps reauthentication grants
and Physical challenges, so the console's real checks run. Physical approval
signs with the software security key in tests/webauthn_authenticator.py.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import secrets
import threading
import time

import pytest

from agent_harness import wait_for, set_runs_preset
from webauthn_authenticator import SoftAuthenticator
from ozagia import console
from ozagia.core import access
from ozagia.core import gate_policy
from ozagia.core import webauthn
from ozagia.core.oidc import Session, WebAuthnPending
from ozagia.core.outcomes.project_workspace import ProjectRegistration

ISSUER = "https://idp.example/"
PROJECT = "proj"
PUBLIC = "http://127.0.0.1:9"


class PolicyOidc:
    """Sign-in stand-in: sessions, one-use reauthentication grants and Physical challenges."""

    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}
        self.grants: dict[tuple[str, str], bool] = {}
        self.pending: dict[str, WebAuthnPending] = {}

    def sign_in(self, subject: str, name: str = "") -> tuple[dict[str, str], str]:
        sid = secrets.token_urlsafe(16)
        csrf = secrets.token_urlsafe(16)
        now = time.monotonic()
        self.sessions[sid] = Session(session_id=sid, csrf=csrf, issuer=ISSUER, subject=subject,
                                     name=name or subject.title(), email="", auth_time=int(time.time()),
                                     created=now, seen=now)
        return {console.SESSION_COOKIE: sid}, csrf

    def session(self, session_id):
        return self.sessions.get(session_id or "")

    def end(self, session_id):
        self.sessions.pop(session_id or "", None)

    def logout_url(self, post_logout):
        return None

    # reauthentication grants (one use, for one digest)
    def grant_reauth(self, session_id: str, digest: str) -> None:
        self.grants[(session_id, digest)] = True

    def has_reauth(self, session_id, digest) -> bool:
        return self.grants.get((session_id or "", digest), False)

    def consume_reauth(self, session_id, digest) -> bool:
        return self.grants.pop((session_id or "", digest), False)

    # Physical challenges (single use)
    def begin_webauthn(self, session_id, purpose, digest, nonce) -> None:
        self.pending[session_id or ""] = WebAuthnPending(purpose, digest, nonce, time.monotonic())

    def take_webauthn(self, session_id):
        return self.pending.pop(session_id or "", None)


@pytest.fixture()
def oidc_console(service, monkeypatch, request):
    server = console.create_server(
        service.root, port=0, projects=[ProjectRegistration(PROJECT, "Project", service.root)],
        manage_registry=False, agent_service=service.socket, oidc=PolicyOidc(), public_url=PUBLIC,
        allow_remote_writes=getattr(request, "param", True))
    server.state.limiter.limit = 5_000
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def call(server, method, path, *, cookies=None, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    sent = {"Connection": "close", **(headers or {})}
    if cookies:
        sent["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        sent.setdefault("Content-Type", "application/json")
    try:
        connection.request(method, path, body=data, headers=sent)
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def post(server, cookies, csrf, path, body, *, origin=PUBLIC):
    headers = {"Origin": origin}
    if csrf is not None:
        headers[console.CSRF_HEADER] = csrf
    return call(server, "POST", path, cookies=cookies, headers=headers, body=body)


def get(server, cookies, path):
    return call(server, "GET", path, cookies=cookies)


def as_json(raw):
    return json.loads(raw.decode("utf-8"))


def key(text="Fix the scorer"):
    return {"request": text, "idempotency_key": secrets.token_hex(8)}


def owner_session(server, subject="olive"):
    access.grant(server.state.root, ISSUER, subject, PROJECT, "owner")
    return server.state.oidc.sign_in(subject)


def set_policy(server, runs: gate_policy.RunPolicy, *, assurance: str = "terminal") -> None:
    gate_policy.change(server.state.root, PROJECT,
                       {"decision": "confirm", "evidence": "confirm", "gates": {}, "runs": runs.to_dict()},
                       changed_by="test-owner", assurance=assurance)


def preview(server, cookies, csrf, body=None):
    status, _, raw = post(server, cookies, csrf, "/api/runs/preview", body or key())
    return status, as_json(raw)


def submit_with(server, cookies, csrf, body, preview_body):
    """What the site sends after a preview: the digest it showed, echoed back."""
    body = {**body, "binding_digest": preview_body["binding_digest"],
            "assurance_policy_version": preview_body["policy_version"]}
    return post(server, cookies, csrf, "/api/runs/submit", body)


# --------------------------------------------------------------------------- #
# previews and roles
# --------------------------------------------------------------------------- #
@pytest.mark.runs_default
def test_the_owner_preview_names_the_level_the_digest_and_the_policy_version(oidc_console, service):
    cookies, csrf = owner_session(oidc_console)
    status, shown = preview(oidc_console, cookies, csrf)
    assert status == 200 and shown["schema"] == "ozagia.console.run_preview.v1"
    assert shown["available"] is True and shown["level"] == "confirm" and shown["requires"] == "starter"
    assert len(shown["binding_digest"]) == 64 and shown["policy_version"] == "default.v0"
    assert shown["reauth_ready"] is False


@pytest.mark.runs_default
def test_a_contributor_previews_a_refusal_by_default_and_a_viewer_too(oidc_console, service):
    cookies, csrf = oidc_console.state.oidc.sign_in("bob")
    access.grant(service.root, ISSUER, "bob", PROJECT, "contributor")
    status, shown = preview(oidc_console, cookies, csrf)
    assert status == 200 and shown["available"] is False and shown["reason"] == "forbidden"
    viewer_cookies, viewer_csrf = oidc_console.state.oidc.sign_in("vic")
    access.grant(service.root, ISSUER, "vic", PROJECT, "viewer")
    _, viewer = preview(oidc_console, viewer_cookies, viewer_csrf)
    assert viewer["available"] is False and viewer["reason"] == "forbidden"


def test_a_direct_start_needs_the_digest_the_preview_showed(oidc_console, service):
    cookies, csrf = owner_session(oidc_console)
    body = key("Fix the scorer")
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/submit", body)
    assert status == 403 and as_json(raw)["error"]["code"] == "assurance_required"
    _, shown = preview(oidc_console, cookies, csrf, body)
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/submit",
                          {**body, "binding_digest": "0" * 64, "assurance_policy_version": shown["policy_version"]})
    assert status == 409 and as_json(raw)["error"]["code"] == "stale_assurance"
    status, _, raw = submit_with(oidc_console, cookies, csrf, body, shown)
    assert status == 201, raw
    session = as_json(raw)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    service.turns.finish(session)
    service.wait_idle()


def test_a_digest_for_a_different_request_is_stale(oidc_console, service):
    cookies, csrf = owner_session(oidc_console)
    _, shown = preview(oidc_console, cookies, csrf, key("first text"))
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/submit",
                          {**key("second text"), "binding_digest": shown["binding_digest"],
                           "assurance_policy_version": shown["policy_version"]})
    assert status == 409 and as_json(raw)["error"]["code"] == "stale_assurance"


def test_reauthenticate_needs_a_fresh_single_use_grant_for_this_digest(oidc_console, service):
    set_policy(oidc_console, gate_policy.RunPolicy(level="reauthenticate"))
    cookies, csrf = owner_session(oidc_console)
    body = key("reauth me")
    _, shown = preview(oidc_console, cookies, csrf, body)
    assert shown["level"] == "reauthenticate" and shown["reauth_ready"] is False
    status, _, raw = submit_with(oidc_console, cookies, csrf, body, shown)
    assert status == 403 and as_json(raw)["error"]["code"] == "reauthentication_required"
    session_id = cookies[console.SESSION_COOKIE]
    oidc_console.state.oidc.grant_reauth(session_id, shown["binding_digest"])
    _, shown = preview(oidc_console, cookies, csrf, body)
    assert shown["reauth_ready"] is True
    status, _, raw = submit_with(oidc_console, cookies, csrf, body, shown)
    assert status == 201, raw
    wait_for(lambda: service.turns.count(as_json(raw)["session"]) == 1)
    service.turns.finish(as_json(raw)["session"])
    service.wait_idle()
    # The grant worked once: the same request again needs a new sign-in.
    retry = {**body, "idempotency_key": secrets.token_hex(8)}
    _, shown = preview(oidc_console, cookies, csrf, retry)
    status, _, raw = submit_with(oidc_console, cookies, csrf, retry, shown)
    assert status == 403 and as_json(raw)["error"]["code"] == "reauthentication_required"


def test_physical_needs_a_security_key_and_refuses_without_one(oidc_console, service):
    set_policy(oidc_console, gate_policy.RunPolicy(level="physical"))
    cookies, csrf = owner_session(oidc_console)
    _, shown = preview(oidc_console, cookies, csrf)
    assert shown["available"] is False and shown["reason"] == "no_security_key"
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/submit", key())
    assert status == 403 and as_json(raw)["error"]["code"] == "no_security_key"


def test_physical_is_signed_by_the_registered_key_over_this_digest(oidc_console, service):
    rp = webauthn.relying_party(PUBLIC)
    auth = SoftAuthenticator("ES256")
    user_id = hashlib.sha256(f"{ISSUER}\nolive".encode()).digest()
    options = webauthn.registration_options(rp=rp, user_id=user_id, user_name="olive", display_name="Olive",
                                            exclude=[], challenge=b"r" * 32)
    record = webauthn.verify_registration(auth.register(options, origin=rp.origin, rp_id=rp.id),
                                          rp=rp, challenge=b"r" * 32)
    webauthn.add_credential(service.root, ISSUER, "olive", record, label="Desk key", now_ms=1)
    set_policy(oidc_console, gate_policy.RunPolicy(level="physical"))
    cookies, csrf = owner_session(oidc_console)
    body = key("sign me")
    _, shown = preview(oidc_console, cookies, csrf, body)
    assert shown["available"] is True and shown["level"] == "physical"
    # The site asks for the challenge, the key signs it, and the start is sent with the assertion.
    status, _, raw = post(oidc_console, cookies, csrf, "/api/assurance/physical/begin",
                          {"binding_digest": shown["binding_digest"]})
    assert status == 200, raw
    challenge = as_json(raw)["publicKey"]["challenge"]
    assertion = auth.assert_({"challenge": challenge, "rpId": rp.id}, origin=rp.origin)
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/submit",
                          {**body, "binding_digest": shown["binding_digest"],
                           "assurance_policy_version": shown["policy_version"], "webauthn": assertion})
    assert status == 201, raw
    session = as_json(raw)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    service.turns.finish(session)
    service.wait_idle()
    # The challenge was single use: the same assertion cannot start a second run.
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/submit",
                          {**body, "idempotency_key": secrets.token_hex(8),
                           "binding_digest": shown["binding_digest"],
                           "assurance_policy_version": shown["policy_version"], "webauthn": assertion})
    assert status == 403 and as_json(raw)["error"]["code"] == "webauthn_challenge_missing"


def test_webauthn_is_only_accepted_at_the_physical_level(oidc_console, service):
    cookies, csrf = owner_session(oidc_console)
    body = key()
    _, shown = preview(oidc_console, cookies, csrf, body)
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/submit",
                          {**body, "binding_digest": shown["binding_digest"], "webauthn": {"id": "x"}})
    assert status == 400 and as_json(raw)["error"]["code"] == "unexpected_webauthn"


# --------------------------------------------------------------------------- #
# approval over HTTP
# --------------------------------------------------------------------------- #
def test_team_mode_over_http_a_request_is_decided_by_an_approver(oidc_console, service):
    set_runs_preset(service.root, "team")
    alice_cookies, alice_csrf = oidc_console.state.oidc.sign_in("alice")
    bob_cookies, bob_csrf = oidc_console.state.oidc.sign_in("bob")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
    access.grant(service.root, ISSUER, "bob", PROJECT, "approver")
    body = key("Fix the scorer")
    _, shown = preview(oidc_console, alice_cookies, alice_csrf, body)
    assert shown["requires"] == "approver" and shown["available"] is True
    status, _, raw = post(oidc_console, alice_cookies, alice_csrf, "/api/runs/submit", body)
    assert status == 201 and as_json(raw)["schema"] == "ozagia.console.run_request_created.v1", raw
    request_id = as_json(raw)["request"]["id"]
    assert service.turns.count() == 0

    status, _, raw = get(oidc_console, bob_cookies, "/api/runs/requests")
    listed = as_json(raw)
    assert status == 200 and listed["can_approve"] is True
    [row] = listed["requests"]
    assert row["text"] == "Fix the scorer" and row["level"] == "confirm" and row["can_decide"] is True
    digest = row["digests"]["approve"]

    status, _, raw = post(oidc_console, bob_cookies, bob_csrf, "/api/runs/requests/decide",
                          {"id": request_id, "decision": "approve"})
    assert status == 403 and as_json(raw)["error"]["code"] == "assurance_required"
    status, _, raw = post(oidc_console, bob_cookies, bob_csrf, "/api/runs/requests/decide",
                          {"id": request_id, "decision": "approve", "binding_digest": digest})
    assert status == 201, raw
    decided = as_json(raw)
    assert decided["status"] == "approved" and decided["recorded"] is True
    wait_for(lambda: service.turns.count(decided["run_session"]) == 1)
    status, _, raw = get(oidc_console, alice_cookies, f"/api/runs/session?id={decided['run_session']}")
    assert status == 200 and as_json(raw)["started_by"] == {"label": "Alice", "mine": True}
    service.turns.finish(decided["run_session"])
    service.wait_idle()


def test_self_approval_and_contributor_decisions_are_refused_over_http(oidc_console, service):
    set_runs_preset(service.root, "team")
    alice_cookies, alice_csrf = oidc_console.state.oidc.sign_in("alice")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
    status, _, raw = post(oidc_console, alice_cookies, alice_csrf, "/api/runs/submit", key("mine"))
    assert status == 201, raw
    request_id = as_json(raw)["request"]["id"]
    # Alice is promoted after asking. She may now decide, but not her own request.
    access.grant(service.root, ISSUER, "alice", PROJECT, "approver")
    _, _, raw = get(oidc_console, alice_cookies, "/api/runs/requests")
    assert as_json(raw)["requests"][0]["can_decide"] is False
    status, _, raw = post(oidc_console, alice_cookies, alice_csrf, "/api/runs/requests/decide",
                          {"id": request_id, "decision": "approve", "binding_digest": "a" * 64})
    assert status == 403 and as_json(raw)["error"]["code"] == "self_approval_refused"

    carol_cookies, carol_csrf = oidc_console.state.oidc.sign_in("carol")
    access.grant(service.root, ISSUER, "carol", PROJECT, "contributor")
    status, _, raw = post(oidc_console, carol_cookies, carol_csrf, "/api/runs/requests/decide",
                          {"id": request_id, "decision": "approve", "binding_digest": "a" * 64})
    assert status == 403 and as_json(raw)["error"]["code"] == "forbidden"


def test_the_requester_cancels_their_pending_request_and_others_cannot(oidc_console, service):
    set_runs_preset(service.root, "team")
    alice_cookies, alice_csrf = oidc_console.state.oidc.sign_in("alice")
    bob_cookies, bob_csrf = oidc_console.state.oidc.sign_in("bob")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
    access.grant(service.root, ISSUER, "bob", PROJECT, "approver")
    _, _, raw = post(oidc_console, alice_cookies, alice_csrf, "/api/runs/submit", key("cancel me"))
    request_id = as_json(raw)["request"]["id"]
    status, _, raw = post(oidc_console, bob_cookies, bob_csrf, "/api/runs/requests/cancel", {"id": request_id})
    assert status == 403 and as_json(raw)["error"]["code"] == "run_request_not_yours"
    status, _, raw = post(oidc_console, alice_cookies, alice_csrf, "/api/runs/requests/cancel", {"id": request_id})
    assert status == 201 and as_json(raw)["status"] == "cancelled"


def test_attention_lists_pending_requests_for_approvers_only(oidc_console, service):
    set_runs_preset(service.root, "team")
    alice_cookies, alice_csrf = oidc_console.state.oidc.sign_in("alice")
    bob_cookies, _ = oidc_console.state.oidc.sign_in("bob")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
    access.grant(service.root, ISSUER, "bob", PROJECT, "approver")
    _, _, raw = post(oidc_console, alice_cookies, alice_csrf, "/api/runs/submit", key("for the inbox"))
    request_id = as_json(raw)["request"]["id"]
    _, _, raw = get(oidc_console, bob_cookies, "/api/attention")
    items = [item for item in as_json(raw)["items"] if item["kind"] == "run_request"]
    assert len(items) == 1 and items[0]["intent_id"] == request_id and items[0]["rank"] == 1
    assert items[0]["urgent"] is True and items[0]["title"] == "Run request"
    _, _, raw = get(oidc_console, alice_cookies, "/api/attention")
    assert [item for item in as_json(raw)["items"] if item["kind"] == "run_request"] == []


# --------------------------------------------------------------------------- #
# roles, CSRF, origin, writes off, body limit, audit
# --------------------------------------------------------------------------- #
def test_csrf_and_origin_are_checked_on_the_preview_and_the_decision(oidc_console, service):
    cookies, csrf = owner_session(oidc_console)
    status, _, raw = post(oidc_console, cookies, None, "/api/runs/preview", key())
    assert status == 403 and as_json(raw)["error"]["code"] == "csrf_failed"
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/preview", key(), origin="http://evil.example")
    assert status == 403 and as_json(raw)["error"]["code"] == "cross_origin_write"
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/requests/decide",
                          {"id": "a" * 32, "decision": "approve", "binding_digest": "a" * 64}, origin="http://evil.example")
    assert status == 403


@pytest.mark.parametrize("oidc_console", [False], indirect=True)
def test_run_writes_are_off_when_remote_writes_are_not_allowed(oidc_console, service):
    cookies, csrf = owner_session(oidc_console)
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/preview", key())
    assert status == 403 and as_json(raw)["error"]["code"] == "remote_write_disabled"


def test_a_signed_in_principal_with_no_grant_learns_nothing_about_runs(oidc_console, service):
    cookies, csrf = oidc_console.state.oidc.sign_in("eve")
    status, _, raw = get(oidc_console, cookies, "/api/runs/requests")
    assert status == 403 and as_json(raw)["error"]["code"] == "forbidden"
    status, _, raw = post(oidc_console, cookies, csrf, "/api/runs/preview", key())
    assert status == 200 and as_json(raw)["available"] is False and as_json(raw)["reason"] == "forbidden"
    assert b"socket" not in raw and b"reason\":\"socket" not in raw


def test_a_long_multibyte_request_is_admitted_over_http(service):
    from test_console_runs import make_server, token_post

    server = make_server(service)
    try:
        text = "\U0001F600" * 8_000  # 8,000 characters, 32,000 bytes in UTF-8
        status, _, raw = token_post(server, "/api/runs/submit", {"request": text, "idempotency_key": "long-one"})
        assert status == 201, raw
        session = as_json(raw)["session"]
        wait_for(lambda: service.turns.count(session) == 1)
        service.turns.finish(session)
        service.wait_idle()
    finally:
        server.shutdown()
        server.server_close()


def test_the_audit_line_for_a_request_names_ids_and_hashes_and_never_the_text(oidc_console, service):
    set_runs_preset(service.root, "team")
    alice_cookies, alice_csrf = oidc_console.state.oidc.sign_in("alice")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
    secret = "Rotate the billing vault token ZX-99 tonight"
    status, _, raw = post(oidc_console, alice_cookies, alice_csrf, "/api/runs/submit", key(secret))
    assert status == 201
    request_id = as_json(raw)["request"]["id"]
    audit = service.root.parent / "state" / "access" / "audit.jsonl"
    lines = [json.loads(line) for line in audit.read_text().splitlines()]
    entry = [line for line in lines if line["route"] == "/api/runs/submit"][-1]
    assert entry["run"]["outcome"] == "requested" and entry["run"]["request_id"] == request_id
    assert entry["run"]["approval"] == "approver" and entry["run"]["level"] == "confirm"
    assert entry["run"]["policy_version"] == "proj.v2" and len(entry["run"]["request_sha256"]) == 64
    assert "ZX-99" not in audit.read_text()


def test_a_decision_refused_for_a_contributor_writes_an_audit_line_without_a_run(oidc_console, service):
    cookies, csrf = oidc_console.state.oidc.sign_in("carol")
    access.grant(service.root, ISSUER, "carol", PROJECT, "contributor")
    status, _, _ = post(oidc_console, cookies, csrf, "/api/runs/requests/decide",
                        {"id": "b" * 32, "decision": "approve", "binding_digest": "b" * 64})
    assert status == 403
    audit = service.root.parent / "state" / "access" / "audit.jsonl"
    lines = [json.loads(line) for line in audit.read_text().splitlines()]
    assert lines[-1]["route"] == "/api/runs/requests/decide" and lines[-1]["status"] == 403



def test_the_local_operator_approves_a_request_from_a_named_contributor(service):
    from agent_harness import actor, submit
    from test_console_runs import call_api, make_server, token_path, token_post
    from ozagia.core.agent_bridge import RunBridge

    set_runs_preset(service.root, "team")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")  # the requester's grant is re-checked
    bridge = RunBridge(service.root, service.socket)
    request = submit(bridge, actor("alice", "contributor"), service, "approve me")["request"]
    server = make_server(service)
    try:
        status, _, raw = call_api(server, "GET", token_path(server, "/api/runs/requests"))
        [row] = as_json(raw)["requests"]
        assert status == 200 and row["id"] == request["id"] and row["can_decide"] is True
        status, _, raw = token_post(server, "/api/runs/requests/decide",
                                    {"id": request["id"], "decision": "approve",
                                     "binding_digest": row["digests"]["approve"]})
        assert status == 201, raw
        session = as_json(raw)["run_session"]
        wait_for(lambda: service.turns.count(session) == 1)
        service.turns.finish(session)
        service.wait_idle()
    finally:
        server.shutdown()
        server.server_close()


def test_the_local_operator_decision_is_checked_against_the_digest_the_browser_sent(service):
    from agent_harness import actor, submit
    from test_console_runs import call_api, make_server, token_path, token_post
    from ozagia.core.agent_bridge import RunBridge

    set_runs_preset(service.root, "team")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
    bridge = RunBridge(service.root, service.socket)
    request = submit(bridge, actor("alice", "contributor"), service, "check the digest")["request"]
    server = make_server(service)
    try:
        status, _, raw = call_api(server, "GET", token_path(server, "/api/runs/requests"))
        [row] = as_json(raw)["requests"]
        approve, reject = row["digests"]["approve"], row["digests"]["reject"]
        status, _, raw = token_post(server, "/api/runs/requests/decide", {"id": request["id"], "decision": "approve"})
        assert status == 403 and as_json(raw)["error"]["code"] == "assurance_required", raw
        status, _, raw = token_post(server, "/api/runs/requests/decide",
                                    {"id": request["id"], "decision": "approve", "binding_digest": "0" * 64})
        assert status == 409 and as_json(raw)["error"]["code"] == "stale_assurance", raw
        # The approve digest is not a reject, and a reject digest does not approve.
        status, _, raw = token_post(server, "/api/runs/requests/decide",
                                    {"id": request["id"], "decision": "approve", "binding_digest": reject})
        assert status == 409 and as_json(raw)["error"]["code"] == "stale_assurance", raw
        assert approve != reject
        assert service.turns.count() == 0
        status, _, raw = token_post(server, "/api/runs/requests/decide",
                                    {"id": request["id"], "decision": "reject", "binding_digest": reject})
        assert status == 201 and as_json(raw)["status"] == "rejected", raw
    finally:
        server.shutdown()
        server.server_close()
