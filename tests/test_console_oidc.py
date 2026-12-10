"""Named sign-in: OpenID Connect code flow, default-deny roles, CSRF and audit."""
from __future__ import annotations

import base64
import http.client
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ozagia import console
from ozagia.core import access
from ozagia.core.oidc import OidcClient, OidcConfig, OidcError
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.project_workspace import ProjectRegistration

CLIENT_ID = "ozagia-site"
SECRET = "s3cret value"


class FakeIdp:
    """A loopback OpenID provider whose token endpoint returns chosen claims."""

    def __init__(self) -> None:
        self.codes: dict[str, dict] = {}
        self.token_requests: list[dict] = []
        idp = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, status, body):
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):  # noqa: N802
                if self.path == "/.well-known/openid-configuration":
                    self._json(200, {"issuer": idp.issuer, "authorization_endpoint": idp.issuer + "authorize",
                                     "token_endpoint": idp.issuer + "token",
                                     "end_session_endpoint": idp.issuer + "logout",
                                     "code_challenge_methods_supported": ["S256"]})
                else:
                    self._json(404, {})

            def do_POST(self):  # noqa: N802
                form = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                idp.token_requests.append({"form": form, "auth": self.headers.get("Authorization")})
                claims = idp.codes.pop(form.get("code", [""])[0], None)
                if claims is None:
                    self._json(400, {"error": "invalid_grant"})
                    return
                self._json(200, {"id_token": token(claims), "access_token": "x", "token_type": "Bearer"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = f"http://127.0.0.1:{self.server.server_port}/"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def token(claims: dict) -> str:
    part = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{part({'alg': 'RS256'})}.{part(claims)}.c2ln"


@pytest.fixture()
def idp():
    value = FakeIdp()
    yield value
    value.close()


def _site(tmp_path, idp, monkeypatch, *, allow_remote_writes=True):
    monkeypatch.setattr(store_module, "_read_cache", {})
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Ship it", intent_id="goal", idempotency_key="s")
    store.link_project("goal", "proj", primary=True, idempotency_key="l")
    config = OidcConfig(issuer=idp.issuer, client_id=CLIENT_ID, client_secret=SECRET,
                        redirect_uri="http://127.0.0.1:9/auth/callback", allow_loopback_http=True)
    config.discover()
    server = console.create_server(
        root, port=0, ui="next", oidc=OidcClient(config), public_url="http://127.0.0.1:9",
        projects=[ProjectRegistration("proj", "Project", root)], manage_registry=False,
        allow_remote_writes=allow_remote_writes)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    return server, thread


@pytest.fixture()
def site(tmp_path, idp, monkeypatch):
    server, thread = _site(tmp_path, idp, monkeypatch)
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


@pytest.fixture()
def readonly_site(tmp_path, idp, monkeypatch):
    server, thread = _site(tmp_path, idp, monkeypatch, allow_remote_writes=False)
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def request(server, method, path, *, cookies=None, body=None, headers=None):
    connection = http.client.HTTPConnection(*server.server_address[:2], timeout=5)
    sent = {"Connection": "close", **(headers or {})}
    if cookies:
        sent["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    raw = None
    if body is not None:
        raw = json.dumps(body).encode()
        sent["Content-Type"] = "application/json"
    try:
        connection.request(method, path, body=raw, headers=sent)
        response = connection.getresponse()
        data = response.read()
        set_cookies = response.headers.get_all("Set-Cookie") or []
        return response.status, response.headers, data, set_cookies
    finally:
        connection.close()


def cookie_value(set_cookies, name):
    for line in set_cookies:
        key, _, rest = line.partition("=")
        if key == name:
            return rest.split(";", 1)[0]
    return None


def sign_in(server, idp, subject="user-1", **extra):
    status, headers, _, set_cookies = request(server, "GET", "/auth/login?return=/p/proj")
    assert status == 302
    browser = cookie_value(set_cookies, console.LOGIN_COOKIE)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["Location"]).query)
    assert query["code_challenge_method"] == ["S256"] and query["client_id"] == [CLIENT_ID]
    now = int(time.time())
    idp.codes["code-1"] = {"iss": idp.issuer, "aud": CLIENT_ID, "sub": subject, "exp": now + 300,
                           "iat": now, "nonce": query["nonce"][0], "name": "Test User", **extra}
    status, headers, body, set_cookies = request(
        server, "GET", f"/auth/callback?state={query['state'][0]}&code=code-1",
        cookies={console.LOGIN_COOKIE: browser})
    assert status == 302, body
    assert headers["Location"] == "/p/proj"
    session = cookie_value(set_cookies, console.SESSION_COOKIE)
    assert session
    return {console.SESSION_COOKIE: session}, query, browser


def test_pages_and_api_need_sign_in(site):
    status, headers, _, _ = request(site, "GET", "/p/proj")
    assert status == 302 and headers["Location"] == "/auth/login?return=%2Fp%2Fproj"
    status, _, body, _ = request(site, "GET", "/api/site/summary")
    assert status == 401 and json.loads(body)["error"]["code"] == "signin_required"


def test_code_flow_uses_pkce_and_client_secret(site, idp):
    cookies, query, _ = sign_in(site, idp)
    form = idp.token_requests[-1]["form"]
    assert form["grant_type"] == ["authorization_code"] and len(form["code_verifier"][0]) >= 43
    assert base64.b64decode(idp.token_requests[-1]["auth"].split()[1]).decode() == f"{CLIENT_ID}:s3cret%20value"
    status, _, body, _ = request(site, "GET", "/api/session", cookies=cookies)
    session = json.loads(body)
    assert status == 200 and session["mode"] == "oidc" and session["principal"]["subject"] == "user-1"
    assert session["roles"] == {} and session["system"] is False and session["csrf"]


def test_access_is_default_deny_then_follows_grants(site, idp):
    cookies, _, _ = sign_in(site, idp)
    summary = json.loads(request(site, "GET", "/api/site/summary", cookies=cookies)[2])
    assert summary["projects"] == []
    assert request(site, "GET", "/api/goal?project_id=proj&intent_id=goal", cookies=cookies)[0] == 403
    assert request(site, "GET", "/api/status", cookies=cookies)[0] == 403
    assert request(site, "GET", "/classic", cookies=cookies)[0] == 403

    access.grant(site.state.root, idp.issuer, "user-1", "proj", "viewer")
    summary = json.loads(request(site, "GET", "/api/site/summary", cookies=cookies)[2])
    assert [p["id"] for p in summary["projects"]] == ["proj"] and summary["projects"][0]["role"] == "viewer"
    goal = json.loads(request(site, "GET", "/api/goal?project_id=proj&intent_id=goal", cookies=cookies)[2])
    assert goal["writes"] is False and goal["role"] == "viewer"


def _write(site, cookies, csrf, *, origin="http://127.0.0.1:9", body=None):
    headers = {"Origin": origin}
    if csrf is not None:
        headers[console.CSRF_HEADER] = csrf
    return request(site, "POST", "/api/work/add", cookies=cookies, headers=headers, body=body or {
        "project_id": "proj", "intent_id": "goal", "project_link_id": "x", "title": "T",
        "kind": "task", "revision_hash": "0" * 64, "depends_on": [], "idempotency_key": "k1"})


def test_writes_need_role_csrf_and_the_public_origin(site, idp):
    cookies, _, _ = sign_in(site, idp)
    csrf = json.loads(request(site, "GET", "/api/session", cookies=cookies)[2])["csrf"]
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "viewer")
    assert json.loads(_write(site, cookies, csrf)[2])["error"]["code"] == "forbidden"

    access.grant(site.state.root, idp.issuer, "user-1", "proj", "contributor")
    assert json.loads(_write(site, cookies, None)[2])["error"]["code"] == "csrf_failed"
    assert json.loads(_write(site, cookies, "wrong")[2])["error"]["code"] == "csrf_failed"
    status, _, body, _ = _write(site, cookies, csrf, origin="http://evil.example")
    assert status == 403 and json.loads(body)["error"]["code"] == "cross_origin_write"
    # With role, CSRF and origin right, the route's own validation runs.
    status, _, body, _ = _write(site, cookies, csrf)
    assert status not in (401, 403), body

    audit = (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()
    entries = [json.loads(line) for line in audit]
    assert 403 in {entry["status"] for entry in entries} and status in {entry["status"] for entry in entries}
    assert all(entry["subject"] == "user-1" and entry["route"] == "/api/work/add" for entry in entries)


def test_decisions_need_the_approver_role(site, idp):
    cookies, _, _ = sign_in(site, idp)
    csrf = json.loads(request(site, "GET", "/api/session", cookies=cookies)[2])["csrf"]
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "contributor")
    status, _, body, _ = request(site, "POST", "/api/decision/record", cookies=cookies,
                                 headers={"Origin": "http://127.0.0.1:9", console.CSRF_HEADER: csrf},
                                 body={"project_id": "proj"})
    assert status == 403 and json.loads(body)["error"]["code"] == "forbidden"


def test_login_state_is_single_use_and_bound_to_the_browser(site, idp):
    _, query, browser = sign_in(site, idp)
    status, _, body, _ = request(site, "GET", f"/auth/callback?state={query['state'][0]}&code=code-1",
                                 cookies={console.LOGIN_COOKIE: browser})
    assert status == 400 and b"already used" in body
    status, headers, _, set_cookies = request(site, "GET", "/auth/login")
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["Location"]).query)["state"][0]
    status, _, body, _ = request(site, "GET", f"/auth/callback?state={state}&code=c",
                                 cookies={console.LOGIN_COOKIE: "another-browser"})
    assert status == 400 and b"different browser" in body


def test_logout_ends_the_session(site, idp):
    cookies, _, _ = sign_in(site, idp)
    csrf = json.loads(request(site, "GET", "/api/session", cookies=cookies)[2])["csrf"]
    status, _, body, set_cookies = request(site, "POST", "/auth/logout", cookies=cookies, body={},
                                           headers={"Origin": "http://127.0.0.1:9", console.CSRF_HEADER: csrf})
    assert status == 200 and json.loads(body)["redirect"].startswith(idp.issuer + "logout?")
    assert cookie_value(set_cookies, console.SESSION_COOKIE) == ""
    assert request(site, "GET", "/api/session", cookies=cookies)[0] == 401


def test_return_path_cannot_leave_the_site(site, idp):
    client = site.state.oidc
    _, url = client.begin("//evil.example/x")
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]
    assert client._pending[state].return_to == "/"


def test_principals_get_their_own_rate_limit_and_attention_log(site, idp):
    cookies, _, _ = sign_in(site, idp)
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "viewer")
    payload = json.loads(request(site, "GET", "/api/attention", cookies=cookies)[2])
    assert payload["personal"] is True
    key = console._principal_key(idp.issuer, "user-1")
    assert key in site.state.limiter._hits


@pytest.mark.parametrize("change,message", [
    ({"iss": "https://other/"}, "different issuer"),
    ({"aud": "someone-else"}, "different client"),
    ({"aud": [CLIENT_ID, "x"]}, "authorized party"),
    ({"exp": 1}, "expired"),
    ({"iat": int(time.time()) + 3600}, "future"),
    ({"nonce": "other"}, "does not match"),
    ({"sub": ""}, "no subject"),
])
def test_id_token_claims_are_checked(idp, change, message):
    config = OidcConfig(issuer=idp.issuer, client_id=CLIENT_ID, client_secret=SECRET,
                        redirect_uri="http://127.0.0.1:9/auth/callback", allow_loopback_http=True)
    now = int(time.time())
    claims = {"iss": idp.issuer, "aud": CLIENT_ID, "sub": "u", "exp": now + 60, "iat": now, "nonce": "n", **change}
    with pytest.raises(OidcError, match=message):
        OidcClient(config).validate_id_token(token(claims), "n")


def test_reauthentication_needs_a_fresh_auth_time(idp):
    config = OidcConfig(issuer=idp.issuer, client_id=CLIENT_ID, client_secret=SECRET,
                        redirect_uri="http://127.0.0.1:9/auth/callback", allow_loopback_http=True)
    now = int(time.time())
    claims = {"iss": idp.issuer, "aud": CLIENT_ID, "sub": "u", "exp": now + 60, "iat": now, "nonce": "n",
              "auth_time": now - 3600}
    with pytest.raises(OidcError, match="sign in again"):
        OidcClient(config).validate_id_token(token(claims), "n", max_age=60)


def test_non_loopback_http_issuers_are_refused():
    config = OidcConfig(issuer="http://idp.example/", client_id="c", client_secret="s",
                        redirect_uri="https://site/auth/callback")
    with pytest.raises(OidcError, match="https"):
        config.discover()


def test_option_combinations_are_checked(tmp_path, idp):
    with pytest.raises(console.ConsoleError, match="requires --oidc-issuer"):
        console.create_server(tmp_path, port=0, allow_remote_writes=True)
    oidc = object()
    with pytest.raises(console.ConsoleError, match="requires --public-url"):
        console.create_server(tmp_path, port=0, oidc=oidc)
    with pytest.raises(console.ConsoleError, match="https"):
        console.create_server(tmp_path, port=0, oidc=oidc, public_url="http://site.example")


def test_access_registry_rejects_bad_grants(tmp_path):
    with pytest.raises(access.AccessError):
        access.grant(tmp_path, "not a url", "s", "p", "viewer")
    with pytest.raises(access.AccessError):
        access.grant(tmp_path, "https://i/", "s", "p", "admin")
    access.grant(tmp_path, "https://i/", "s", "p", "approver")
    grants = access.grants_for(tmp_path, "https://i/", "s")
    assert grants.allows("p", "contributor") and not grants.allows("p", "owner")
    assert not grants.allows("other", "viewer") and not grants.system_allowed
    access.revoke(tmp_path, "https://i/", "s")
    assert access.read_registry(tmp_path)["principals"] == []
    history = access.read_registry(tmp_path)["history"]
    assert [entry["operation"] for entry in history] == ["granted", "revoked"]
    assert oct(Path(access.registry_path(tmp_path)).stat().st_mode & 0o777) == "0o600"


def test_provider_redirects_are_not_followed(tmp_path):
    class Redirect(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        config = OidcConfig(issuer=f"http://127.0.0.1:{server.server_port}/", client_id="c",
                            client_secret="s", redirect_uri="http://127.0.0.1:9/auth/callback",
                            allow_loopback_http=True)
        with pytest.raises(OidcError, match="redirect"):
            config.discover()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("value", [
    "/x%0D%0ASet-Cookie:%20a=b", "/\\evil.example", "/\t/evil.example", "//evil.example",
    "https://evil.example", "/%2F%2Fevil.example", "/%5Cevil.example", "/a/../b", "",
])
def test_unsafe_return_paths_fall_back_to_the_home_page(site, value):
    status, headers, _, _ = request(site, "GET", "/auth/login?" + urllib.parse.urlencode({"return": value}))
    assert status == 302
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["Location"]).query)["state"][0]
    assert site.state.oidc._pending[state].return_to == "/"


def test_injected_header_never_reaches_a_response(site, idp):
    status, headers, _, set_cookies = request(site, "GET", "/auth/login?return=/x%0D%0ASet-Cookie:%20a=b")
    assert not any(cookie.startswith("a=") for cookie in set_cookies)


def test_writes_need_the_flag_even_on_loopback(readonly_site, idp):
    cookies, _, _ = sign_in(readonly_site, idp)
    access.grant(readonly_site.state.root, idp.issuer, "user-1", "proj", "owner")
    session = json.loads(request(readonly_site, "GET", "/api/session", cookies=cookies)[2])
    assert session["writes"] is False
    status, _, body, _ = _write(readonly_site, cookies, session["csrf"])
    assert status == 403 and json.loads(body)["error"]["code"] == "remote_write_disabled"


def test_logout_works_on_a_read_only_console(readonly_site, idp):
    cookies, _, _ = sign_in(readonly_site, idp)
    csrf = json.loads(request(readonly_site, "GET", "/api/session", cookies=cookies)[2])["csrf"]
    status, _, _, _ = request(readonly_site, "POST", "/auth/logout", cookies=cookies, body={},
                              headers={"Origin": "http://127.0.0.1:9", console.CSRF_HEADER: csrf})
    assert status == 200
    assert request(readonly_site, "GET", "/api/session", cookies=cookies)[0] == 401


@pytest.mark.parametrize("route", ["/api/decision/record", "/api/evidence/record"])
def test_terminal_confirmed_writes_are_refused_when_signed_in(site, idp, route):
    cookies, _, _ = sign_in(site, idp)
    csrf = json.loads(request(site, "GET", "/api/session", cookies=cookies)[2])["csrf"]
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "owner")
    status, _, body, _ = request(site, "POST", route, cookies=cookies, body={"project_id": "proj"},
                                 headers={"Origin": "http://127.0.0.1:9", console.CSRF_HEADER: csrf})
    assert status == 403 and json.loads(body)["error"]["code"] == "terminal_confirmation_unavailable"


def test_non_ascii_csrf_and_login_cookies_are_refused_not_errors(site, idp):
    cookies, _, _ = sign_in(site, idp)
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "contributor")
    status, _, body, _ = _write(site, cookies, "caf\u00e9")
    assert status == 403 and json.loads(body)["error"]["code"] == "csrf_failed"
    _, headers, _, _ = request(site, "GET", "/auth/login")
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["Location"]).query)["state"][0]
    client = site.state.oidc
    with pytest.raises(OidcError, match="different browser"):
        client.complete(state, "c", "caf\u00e9")


def test_a_present_azp_must_be_this_client(idp):
    config = OidcConfig(issuer=idp.issuer, client_id=CLIENT_ID, client_secret=SECRET,
                        redirect_uri="http://127.0.0.1:9/auth/callback", allow_loopback_http=True)
    now = int(time.time())
    claims = {"iss": idp.issuer, "aud": CLIENT_ID, "azp": "other", "sub": "u",
              "exp": now + 60, "iat": now, "nonce": "n"}
    with pytest.raises(OidcError, match="authorized party"):
        OidcClient(config).validate_id_token(token(claims), "n")


def test_token_endpoint_redirects_are_not_followed(site, idp):
    class Redirect(BaseHTTPRequestHandler):
        hits = []

        def log_message(self, *args):
            pass

        def do_POST(self):  # noqa: N802
            Redirect.hits.append(self.headers.get("Authorization"))
            self.send_response(307)
            self.send_header("Location", idp.issuer + "token")
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        client = site.state.oidc
        client.config.token_endpoint = f"http://127.0.0.1:{server.server_port}/token"
        _, url = client.begin("/")
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]
        with pytest.raises(OidcError, match="redirect"):
            client.complete(state, "code", client._pending[state].browser)
        assert len(Redirect.hits) == 1 and not idp.token_requests
    finally:
        server.shutdown()
        server.server_close()


def test_discovery_endpoints_must_be_on_the_issuer_host(idp, monkeypatch):
    import ozagia.core.oidc as oidc_module
    monkeypatch.setattr(oidc_module, "_read_json", lambda request: {
        "issuer": idp.issuer, "authorization_endpoint": idp.issuer + "authorize",
        "token_endpoint": "http://127.0.0.2:1/token"})
    config = OidcConfig(issuer=idp.issuer, client_id="c", client_secret="s",
                        redirect_uri="http://127.0.0.1:9/auth/callback", allow_loopback_http=True)
    with pytest.raises(OidcError, match="different host"):
        config.discover()


def test_https_sites_use_a_host_prefixed_secure_session_cookie(tmp_path, idp, monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})
    root = tmp_path / "repo2"
    root.mkdir()
    config = OidcConfig(issuer=idp.issuer, client_id=CLIENT_ID, client_secret=SECRET,
                        redirect_uri="https://site.example/auth/callback", allow_loopback_http=True)
    config.discover()
    server = console.create_server(root, port=0, oidc=OidcClient(config), public_url="https://site.example",
                                   projects=[], manage_registry=False)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        status, headers, _, set_cookies = request(server, "GET", "/auth/login")
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["Location"]).query)
        browser = cookie_value(set_cookies, "__Host-" + console.LOGIN_COOKIE)
        assert any(c.startswith("__Host-ozagia_login=") and "Path=/;" in c and "Secure" in c
                   for c in set_cookies)
        now = int(time.time())
        idp.codes["c2"] = {"iss": idp.issuer, "aud": CLIENT_ID, "sub": "u", "exp": now + 60,
                           "iat": now, "nonce": query["nonce"][0]}
        _, _, _, set_cookies = request(server, "GET", f"/auth/callback?state={query['state'][0]}&code=c2",
                                       cookies={"__Host-" + console.LOGIN_COOKIE: browser})
        session = next(c for c in set_cookies if c.startswith("__Host-ozagia_session="))
        assert "Secure" in session and "Path=/" in session and "Domain" not in session
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_signed_in_changes_record_the_principal_in_the_journal(site, idp):
    cookies, _, _ = sign_in(site, idp)
    csrf = json.loads(request(site, "GET", "/api/session", cookies=cookies)[2])["csrf"]
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "contributor")
    status, _, body, _ = request(site, "POST", "/api/intent/create", cookies=cookies,
                                 headers={"Origin": "http://127.0.0.1:9", console.CSRF_HEADER: csrf},
                                 body={"project_id": "proj", "intent_id": "new-goal",
                                       "requested_outcome": "Do it", "criteria": [],
                                       "submit_key": "sk1", "link_key": "lk1"})
    assert status == 201, body
    state = OutcomeStore(site.state.root).materialize()
    actors = {record.actor for record in state.records if record.intent_id == "new-goal"}
    assert actors == {f"oidc:user-1@{idp.issuer}"}


def test_refusals_from_principals_without_grants_are_not_audited(site, idp):
    cookies, _, _ = sign_in(site, idp, subject="stranger")
    csrf = json.loads(request(site, "GET", "/api/session", cookies=cookies)[2])["csrf"]
    for _ in range(5):
        assert _write(site, cookies, csrf)[0] == 403
    audit = site.state.root / ".ozagia" / "access" / "audit.jsonl"
    assert not audit.exists() or "stranger" not in audit.read_text()
