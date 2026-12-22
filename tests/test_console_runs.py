"""The console's Run lens: flag rules, roles over HTTP, CSRF and origin, audit, live output.

The agent service is the real protocol-1 handler on a temporary socket (see
test_agent_bridge.py). Signed-in callers come from an in-memory sign-in
stand-in, so the real CSRF, origin and role checks run without a provider.
"""

from __future__ import annotations

import http.client
import json
import secrets
import threading
import time

import pytest

from ozagia import console
from ozagia.core import access
from ozagia.core import agent_bridge as bridge_module
from ozagia.core.oidc import Session
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from agent_harness import Service, wait_for

ISSUER = "https://idp.example/"
PROJECT = "proj"
PUBLIC = "http://127.0.0.1:9"


class FakeOidc:
    """The two sign-in calls the console makes on requests: look up a session, end one."""

    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}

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


def make_server(service: Service, *, oidc: bool = False, allow_remote_writes: bool = True,
                with_service: bool = True):
    kwargs = dict(port=0, projects=[ProjectRegistration(PROJECT, "Project", service.root)],
                  manage_registry=False)
    if with_service:
        kwargs["agent_service"] = service.socket
    if oidc:
        kwargs.update(oidc=FakeOidc(), public_url=PUBLIC, allow_remote_writes=allow_remote_writes)
    server = console.create_server(service.root, **kwargs)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    return server


@pytest.fixture()
def token_console(service):
    server = make_server(service)
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture()
def signed_in_console(service, monkeypatch):
    server = make_server(service, oidc=True)
    yield server
    server.shutdown()
    server.server_close()


def call_api(server, method, path, *, cookies=None, headers=None, body=None, raw=None, timeout=10):
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=timeout)
    sent = {"Connection": "close", **(headers or {})}
    if cookies:
        sent["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        sent.setdefault("Content-Type", "application/json")
    try:
        connection.request(method, path, body=data, headers=sent)
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def token_path(server, path):
    return f"{path}{'&' if '?' in path else '?'}token={server.state.token}"


def token_post(server, path, body):
    origin = f"http://127.0.0.1:{server.port}"
    return call_api(server, "POST", token_path(server, path), headers={"Origin": origin}, body=body)


def signed_post(server, cookies, csrf, path, body, *, origin=PUBLIC):
    headers = {"Origin": origin}
    if csrf is not None:
        headers[console.CSRF_HEADER] = csrf
    return call_api(server, "POST", path, cookies=cookies, headers=headers, body=body)


def submit_body(text="Fix the scorer", key=None, **extra):
    return {"request": text, "idempotency_key": key or secrets.token_hex(8), **extra}


def start_signed(server, cookies, csrf, text="Fix the scorer", key=None, **extra):
    """What the site does for a named principal: preview the start, then send it echoing the digest."""
    body = submit_body(text, key=key, **extra)
    status, _, raw = signed_post(server, cookies, csrf, "/api/runs/preview", body)
    assert status == 200, raw
    preview = json_of(raw)
    assert preview["available"] is True, preview
    if preview["requires"] == "starter":
        body.update(binding_digest=preview["binding_digest"], assurance_policy_version=preview["policy_version"])
    return signed_post(server, cookies, csrf, "/api/runs/submit", body)


def json_of(raw):
    return json.loads(raw.decode("utf-8"))


def sse_events(raw: bytes) -> list[tuple[str, dict]]:
    events = []
    for block in raw.decode("utf-8").split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: "):]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: "):])
        if name is not None:
            events.append((name, data))
    return events


# --------------------------------------------------------------------------- #
# the flag
# --------------------------------------------------------------------------- #
def test_the_flag_is_refused_on_a_public_read_only_console(service):
    with pytest.raises(console.ConsoleError, match="public-read-only"):
        console.create_server(service.root, host="0.0.0.0", allow_remote=True, public_read_only=True,
                              agent_service=service.socket,
                              projects=[ProjectRegistration(PROJECT, "Project", service.root)],
                              manage_registry=False)


def test_an_empty_socket_path_is_refused(service):
    with pytest.raises(console.ConsoleError, match="socket"):
        console.create_server(service.root, port=0, agent_service="  ")


def test_the_cli_takes_the_socket_path_and_it_is_off_by_default():
    parser = console.build_parser()
    assert parser.parse_args([]).agent_service is None
    assert parser.parse_args(["--agent-service", "/tmp/x.sock"]).agent_service == "/tmp/x.sock"


def test_without_the_flag_the_run_lens_says_no_service_is_connected(service):
    server = make_server(service, with_service=False)
    try:
        status, _, body = call_api(server, "GET", token_path(server, "/api/runs"))
        assert status == 200
        payload = json_of(body)
        assert payload["available"] is False and payload["reason"] == "not_configured"
        assert payload["message"] == "No agent service is connected to this console"
        for path in ("/api/runs/session?id=" + "a" * 32, "/api/runs/events?id=" + "a" * 32):
            status, _, body = call_api(server, "GET", token_path(server, path))
            assert status == 404 and json_of(body)["error"]["code"] == "agent_service_not_connected"
        status, _, body = token_post(server, "/api/runs/submit", submit_body())
        assert status == 404 and json_of(body)["error"]["code"] == "agent_service_not_connected"
        status, _, body = token_post(server, "/api/runs/cancel", {"session": "a" * 32})
        assert status == 404
    finally:
        server.shutdown()
        server.server_close()


def test_the_run_routes_are_refused_without_a_token(token_console):
    status, _, body = call_api(token_console, "GET", "/api/runs")
    assert status == 401 and json_of(body)["error"]["code"] == "unauthorized"


# --------------------------------------------------------------------------- #
# the local operator (token mode)
# --------------------------------------------------------------------------- #
def test_the_local_operator_starts_watches_and_cancels_a_run(token_console, service):
    status, _, body = call_api(token_console, "GET", token_path(token_console, "/api/runs"))
    overview = json_of(body)
    assert status == 200 and overview["available"] is True and overview["role"] == "owner"
    assert overview["can_start"] is True and overview["runs"] == []

    status, _, body = token_post(token_console, "/api/runs/submit", submit_body("Fix the scorer"))
    started = json_of(body)
    assert status == 201 and started["state"] == "running" and started["replayed"] is False
    session = started["session"]
    wait_for(lambda: service.turns.count(session) == 1)

    status, _, body = call_api(token_console, "GET", token_path(token_console, f"/api/runs/session?id={session}"))
    view = json_of(body)
    assert status == 200 and view["state"] == "running" and view["busy"] is True
    assert view["controls"] == {"continue": False, "cancel": True}

    status, _, body = token_post(token_console, "/api/runs/cancel", {"session": session})
    assert status == 201 and json_of(body)["cancelled"] is True
    wait_for(lambda: json_of(call_api(token_console, "GET", token_path(
        token_console, f"/api/runs/session?id={session}"))[2])["state"] == "interrupted")


def test_run_lookup_requires_matching_accepted_turn(token_console, service):
    key = secrets.token_hex(8)
    body = submit_body("lookup acceptance", key=key)
    status, _, raw = token_post(token_console, "/api/runs/submit", body)
    assert status == 201
    started = json_of(raw)
    wait_for(lambda: service.turns.count(started["session"]) == 1)
    status, _, raw = token_post(token_console, "/api/runs/lookup", body)
    found = json_of(raw)
    assert status == 200 and found["schema"] == "ozagia.console.run_lookup.v1"
    assert found["accepted"] is True and found["session"] == started["session"]
    assert isinstance(found["acceptedAtMs"], int)
    status, _, raw = token_post(token_console, "/api/runs/lookup", submit_body("different", key=key))
    assert status == 200 and json_of(raw) == {"schema": "ozagia.console.run_lookup.v1", "accepted": False}
    status, _, raw = token_post(token_console, "/api/runs/lookup", submit_body("lookup acceptance"))
    assert status == 200 and json_of(raw) == {"schema": "ozagia.console.run_lookup.v1", "accepted": False}


def test_run_writes_check_json_origin_and_the_flag_order(token_console):
    status, _, body = call_api(token_console, "POST", token_path(token_console, "/api/runs/submit"),
                               headers={"Origin": f"http://127.0.0.1:{token_console.port}",
                                        "Content-Type": "text/plain"}, raw=b"{}")
    assert status == 415 and json_of(body)["error"]["code"] == "invalid_content_type"
    status, _, body = call_api(token_console, "POST", token_path(token_console, "/api/runs/submit"),
                               headers={"Origin": f"http://127.0.0.1:{token_console.port}",
                                        "Content-Type": "application/json"}, raw=b"{nope")
    assert status == 400 and json_of(body)["error"]["code"] == "invalid_json"
    status, _, body = token_post(token_console, "/api/runs/submit", {"request": "x"})
    assert status == 400 and json_of(body)["error"]["code"] == "invalid_run_request"
    status, _, body = call_api(token_console, "POST", token_path(token_console, "/api/runs/submit"),
                               headers={"Origin": "http://evil.example"}, body=submit_body())
    assert status == 403 and json_of(body)["error"]["code"] == "cross_origin_write"
    status, _, body = call_api(token_console, "POST", token_path(token_console, "/api/runs/submit?x=1"),
                               headers={"Origin": f"http://127.0.0.1:{token_console.port}"}, body=submit_body())
    assert status == 400 and json_of(body)["error"]["code"] == "unsupported_parameter"


def test_a_service_that_is_down_is_a_clear_unavailable(token_console, service):
    service.server.shutdown()
    service.server.server_close()
    service.socket.unlink()
    status, _, body = call_api(token_console, "GET", token_path(token_console, "/api/runs"))
    overview = json_of(body)
    assert status == 200 and overview["available"] is False and overview["reason"] == "socket_missing"
    status, _, body = token_post(token_console, "/api/runs/submit", submit_body())
    assert status == 503 and json_of(body)["error"]["code"] == "agent_service_unavailable"


def test_the_live_stream_sends_snapshots_then_end_with_the_right_headers(token_console, service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.02)
    status, _, body = token_post(token_console, "/api/runs/submit", submit_body("live output"))
    session = json_of(body)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    threading.Timer(0.4, lambda: service.turns.finish(session)).start()
    connection = http.client.HTTPConnection("127.0.0.1", token_console.port, timeout=15)
    try:
        connection.request("GET", token_path(token_console, f"/api/runs/events?id={session}"),
                           headers={"Connection": "close"})
        response = connection.getresponse()
        raw = response.read()
        headers = {key.lower(): value for key, value in response.getheaders()}
    finally:
        connection.close()
    assert response.status == 200
    assert headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache, no-transform"
    assert headers["x-accel-buffering"] == "no"
    events = sse_events(raw)
    assert events[0][0] == "snapshot" and events[-1] == ("end", {"reason": "turn_finished", "state": "finished"})
    assert all(name in {"snapshot", "end", "heartbeat"} for name, _ in events)
    service.wait_idle()


def test_streams_are_capped_per_principal(token_console, service, monkeypatch):
    monkeypatch.setattr(bridge_module, "STREAMS_PER_PRINCIPAL", 1)
    status, _, body = token_post(token_console, "/api/runs/submit", submit_body())
    session = json_of(body)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    first = http.client.HTTPConnection("127.0.0.1", token_console.port, timeout=15)
    first.request("GET", token_path(token_console, f"/api/runs/events?id={session}"))
    response = first.getresponse()
    assert response.status == 200
    try:
        status, headers, body = call_api(token_console, "GET",
                                         token_path(token_console, f"/api/runs/events?id={session}"))
        assert status == 429 and json_of(body)["error"]["code"] == "too_many_streams"
        assert headers["Retry-After"] == "5"
    finally:
        service.turns.finish(session)
        response.read()
        first.close()
        service.wait_idle()


def test_shutdown_ends_live_streams_and_frees_their_slots(token_console, service):
    status, _, body = token_post(token_console, "/api/runs/submit", submit_body())
    session = json_of(body)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    connection = http.client.HTTPConnection("127.0.0.1", token_console.port, timeout=15)
    connection.request("GET", token_path(token_console, f"/api/runs/events?id={session}"))
    response = connection.getresponse()
    assert response.status == 200
    bridge = token_console.state.agent_bridge
    wait_for(lambda: bridge.streams._total == 1)
    started = time.monotonic()
    token_console.shutdown()
    token_console.server_close()
    wait_for(lambda: bridge.streams._total == 0, timeout=5)
    assert time.monotonic() - started < 5
    connection.close()
    service.turns.finish(session)
    service.wait_idle()


# --------------------------------------------------------------------------- #
# signed-in principals (named sign-in)
# --------------------------------------------------------------------------- #
def test_a_signed_in_principal_with_no_grant_is_refused(signed_in_console, service):
    cookies, _ = signed_in_console.state.oidc.sign_in("mallory")
    status, _, body = call_api(signed_in_console, "GET", "/api/runs", cookies=cookies)
    assert status == 403 and json_of(body)["error"]["code"] == "forbidden"


def test_roles_decide_who_sees_and_controls_a_run(signed_in_console, service):
    root = service.root
    alice_cookies, alice_csrf = signed_in_console.state.oidc.sign_in("alice")
    bob_cookies, bob_csrf = signed_in_console.state.oidc.sign_in("bob")
    olive_cookies, olive_csrf = signed_in_console.state.oidc.sign_in("olive")
    access.grant(root, ISSUER, "alice", PROJECT, "contributor")
    access.grant(root, ISSUER, "bob", PROJECT, "viewer")
    access.grant(root, ISSUER, "olive", PROJECT, "owner")

    status, _, body = call_api(signed_in_console, "GET", "/api/runs", cookies=bob_cookies)
    bob_view = json_of(body)
    assert status == 200 and bob_view["role"] == "viewer" and bob_view["can_start"] is False

    status, _, body = signed_post(signed_in_console, bob_cookies, bob_csrf, "/api/runs/submit",
                                  submit_body())
    assert status == 403 and json_of(body)["error"]["code"] == "forbidden"

    status, _, body = start_signed(signed_in_console, alice_cookies, alice_csrf, "alice's run")
    session = json_of(body)["session"]
    assert status == 201
    wait_for(lambda: service.turns.count(session) == 1)

    status, _, body = call_api(signed_in_console, "GET", f"/api/runs/session?id={session}", cookies=alice_cookies)
    assert status == 200 and json_of(body)["started_by"] == {"label": "Alice", "mine": True}

    status, _, body = call_api(signed_in_console, "GET", f"/api/runs/session?id={session}", cookies=bob_cookies)
    assert status == 403 and json_of(body)["error"]["code"] == "run_not_visible"

    status, _, body = call_api(signed_in_console, "GET", f"/api/runs/session?id={session}", cookies=olive_cookies)
    assert status == 200 and json_of(body)["started_by"]["mine"] is False

    status, _, body = signed_post(signed_in_console, bob_cookies, bob_csrf, "/api/runs/cancel",
                                  {"session": session}, origin=PUBLIC)
    assert status == 403

    status, _, body = signed_post(signed_in_console, olive_cookies, olive_csrf, "/api/runs/cancel",
                                  {"session": session})
    assert status == 201 and json_of(body)["cancelled"] is True
    service.wait_idle()


def test_csrf_and_origin_are_checked_on_run_writes(signed_in_console, service):
    root = service.root
    cookies, csrf = signed_in_console.state.oidc.sign_in("alice")
    access.grant(root, ISSUER, "alice", PROJECT, "contributor")
    status, _, body = signed_post(signed_in_console, cookies, None, "/api/runs/submit", submit_body())
    assert status == 403 and json_of(body)["error"]["code"] == "csrf_failed"
    status, _, body = signed_post(signed_in_console, cookies, "wrong", "/api/runs/submit", submit_body())
    assert status == 403 and json_of(body)["error"]["code"] == "csrf_failed"
    status, _, body = signed_post(signed_in_console, cookies, csrf, "/api/runs/submit", submit_body(),
                                  origin="http://evil.example")
    assert status == 403 and json_of(body)["error"]["code"] == "cross_origin_write"
    assert service.turns.count() == 0


def test_run_writes_need_the_remote_write_flag_on_a_signed_in_console(service):
    server = make_server(service, oidc=True, allow_remote_writes=False)
    try:
        cookies, csrf = server.state.oidc.sign_in("alice")
        access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
        status, _, body = signed_post(server, cookies, csrf, "/api/runs/submit", submit_body())
        assert status == 403 and json_of(body)["error"]["code"] == "remote_write_disabled"
        status, _, body = call_api(server, "GET", "/api/runs", cookies=cookies)
        assert status == 200 and json_of(body)["role"] == "contributor"
    finally:
        server.shutdown()
        server.server_close()


def test_the_audit_line_names_the_run_and_never_the_request_text(signed_in_console, service):
    root = service.root
    cookies, csrf = signed_in_console.state.oidc.sign_in("alice")
    access.grant(root, ISSUER, "alice", PROJECT, "contributor")
    secret_text = "Refactor the billing module to use the vault token ZX-42"
    status, _, body = start_signed(signed_in_console, cookies, csrf, secret_text, key="audit-key")
    session = json_of(body)["session"]
    assert status == 201
    audit = service.root.parent / "state" / "access" / "audit.jsonl"  # OZAGIA_STATE_DIR in the fixture
    lines = [json.loads(line) for line in audit.read_text().splitlines()]
    entry = [line for line in lines if line["route"] == "/api/runs/submit"][-1]
    assert entry["status"] == 201 and entry["subject"] == "alice" and entry["project_id"] == PROJECT
    assert entry["run"] == {"project_id": PROJECT, "session": session, "outcome": "started",
                            "approval": "none", "level": "confirm", "policy_version": "proj.v1",
                            "binding_digest": entry["run"]["binding_digest"],
                            "request_length": len(secret_text),
                            "request_sha256": entry["run"]["request_sha256"],
                            "attributed": True}
    # The level the starter met is on the line too, with the digest they confirmed.
    assert entry["assurance_level"] == "confirm" and entry["binding_digest"] == entry["run"]["binding_digest"]
    assert len(entry["run"]["request_sha256"]) == 64
    assert secret_text not in audit.read_text() and "ZX-42" not in audit.read_text()
    wait_for(lambda: service.turns.count(session) == 1)
    service.turns.finish(session)
    service.wait_idle()


def test_a_revoked_grant_ends_a_live_stream_over_http(signed_in_console, service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.02)
    monkeypatch.setattr(bridge_module, "AUTH_RECHECK_S", 0.1)
    root = service.root
    cookies, csrf = signed_in_console.state.oidc.sign_in("alice")
    access.grant(root, ISSUER, "alice", PROJECT, "contributor")
    status, _, body = start_signed(signed_in_console, cookies, csrf)
    session = json_of(body)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    threading.Timer(0.8, lambda: access.revoke(root, ISSUER, "alice", PROJECT)).start()
    threading.Timer(1.2, lambda: service.turns.finish(session)).start()
    connection = http.client.HTTPConnection("127.0.0.1", signed_in_console.port, timeout=15)
    try:
        connection.request("GET", f"/api/runs/events?id={session}", headers={"Cookie": f"ozagia_session={cookies['ozagia_session']}"})
        response = connection.getresponse()
        events = sse_events(response.read())
    finally:
        connection.close()
    assert events[-1][0] == "end" and events[-1][1]["reason"] == "access_ended"
    service.wait_idle()


def test_a_run_the_viewer_may_not_see_is_refused_before_any_stream_starts(signed_in_console, service):
    root = service.root
    alice_cookies, alice_csrf = signed_in_console.state.oidc.sign_in("alice")
    bob_cookies, _ = signed_in_console.state.oidc.sign_in("bob")
    access.grant(root, ISSUER, "alice", PROJECT, "contributor")
    access.grant(root, ISSUER, "bob", PROJECT, "viewer")
    status, _, body = start_signed(signed_in_console, alice_cookies, alice_csrf)
    session = json_of(body)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    status, headers, body = call_api(signed_in_console, "GET", f"/api/runs/events?id={session}",
                                     cookies=bob_cookies)
    assert status == 403 and headers["Content-Type"].startswith("application/json")
    service.turns.finish(session)
    service.wait_idle()


def test_a_sign_out_ends_the_stream_at_the_next_check(signed_in_console, service, monkeypatch):
    monkeypatch.setattr(bridge_module, "POLL_S", 0.02)
    monkeypatch.setattr(bridge_module, "AUTH_RECHECK_S", 0.05)
    root = service.root
    cookies, csrf = signed_in_console.state.oidc.sign_in("alice")
    access.grant(root, ISSUER, "alice", PROJECT, "contributor")
    status, _, body = start_signed(signed_in_console, cookies, csrf)
    session = json_of(body)["session"]
    wait_for(lambda: service.turns.count(session) == 1)
    threading.Timer(0.5, lambda: signed_in_console.state.oidc.end(cookies["ozagia_session"])).start()
    threading.Timer(1.0, lambda: service.turns.finish(session)).start()
    connection = http.client.HTTPConnection("127.0.0.1", signed_in_console.port, timeout=15)
    try:
        connection.request("GET", f"/api/runs/events?id={session}",
                           headers={"Cookie": f"ozagia_session={cookies['ozagia_session']}"})
        events = sse_events(connection.getresponse().read())
    finally:
        connection.close()
    assert events[-1][0] == "end" and events[-1][1]["reason"] == "access_ended"
    service.wait_idle()


def test_the_inbox_carries_the_run_outcomes_of_the_creator_over_http(signed_in_console, service):
    cookies, csrf = signed_in_console.state.oidc.sign_in("alice")
    access.grant(service.root, ISSUER, "alice", PROJECT, "contributor")
    status, _, body = start_signed(signed_in_console, cookies, csrf, "inbox check", key="inbox-key")
    assert status == 201
    session = json_of(body)["session"]
    wait_for(lambda: service.turns.count(session) >= 1)
    service.turns.finish(session)
    service.wait_idle()
    status, _, raw = call_api(signed_in_console, "GET", "/api/attention", cookies=cookies)
    assert status == 200
    payload = json_of(raw)
    labels = [member["label"] for item in payload["items"] if item["kind"] == "run_update"
              for member in item["members"]]
    assert labels == ["The run finished"]
    assert payload["count"] == 0 and payload["aware_count"] == 1
