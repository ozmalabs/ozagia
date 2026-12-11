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
from ozagia.core import gate_policy
from ozagia.core import oidc as oidc_module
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


# --------------------------------------------------------------------------- #
# gate assurance (R4b-1): levels, fences, re-authentication and policy changes
# --------------------------------------------------------------------------- #
ORIGIN = "http://127.0.0.1:9"


def _csrf(server, cookies):
    return json.loads(request(server, "GET", "/api/session", cookies=cookies)[2])["csrf"]


def _post_json(server, path, cookies, body, *, csrf=None, origin=ORIGIN):
    token = csrf if csrf is not None else _csrf(server, cookies)
    return request(server, "POST", path, cookies=cookies, body=body,
                   headers={"Origin": origin, console.CSRF_HEADER: token})


def _json(response):
    return json.loads(response[2])


def _gate(server, gate_id="gate-review"):
    store = OutcomeStore(server.state.root, actor="tester")
    intent = store.materialize().intent("goal")
    if gate_id not in store.materialize().gates:
        store.record_gate("goal", gate_id, required=False, revision_hash=intent.revision_hash,
                          target="console-review", policy_version="console-test.v1",
                          detail="gate under test")
    return gate_id


def _set_policy(server, *, assurance="confirm", **changes):
    """Change the project policy as the owner's terminal would."""
    current = gate_policy.effective(server.state.root, "proj")
    policy = current.policy.to_dict()
    policy.update(changes)
    return gate_policy.change(server.state.root, "proj", policy, changed_by="owner-tty",
                              assurance=assurance, expected_policy_version=current.policy_version)


def _assurance(server, cookies, gate_id, decision="rejected"):
    return _json(request(server, "GET", f"/api/gate/assurance?project_id=proj&intent_id=goal"
                         f"&gate_id={gate_id}&decision={decision}", cookies=cookies))


def _decision_body(server, cookies, gate_id, *, decision="rejected", key="dec-1", digest=None,
                   detail="reviewed"):
    """The request the site sends after reviewing the gate, built from the preview."""
    view = _assurance(server, cookies, gate_id, decision)
    return {"project_id": "proj", "intent_id": "goal", "gate_id": gate_id,
            "revision_hash": OutcomeStore(server.state.root).materialize().intent("goal").revision_hash,
            "decision": decision, "detail": detail, "idempotency_key": key,
            "assurance_policy_version": view["assurance_policy_version"],
            "binding_digest": digest or view["binding_digest"]}


def _signed(site, idp, role="approver", subject="user-1"):
    cookies, _, _ = sign_in(site, idp, subject=subject)
    access.grant(site.state.root, idp.issuer, subject, "proj", role)
    return cookies


def _reauthenticate(server, idp, cookies, digest, *, subject="user-1", return_to="/p/proj",
                    auth_delay=1):
    """Run the re-authentication flow against the fake provider; return the new session's cookies."""
    start = request(server, "POST", "/api/assurance/reauth", cookies=cookies,
                    body={"binding_digest": digest, "return": return_to},
                    headers={"Origin": ORIGIN, console.CSRF_HEADER: _csrf(server, cookies)})
    assert start[0] == 201, start[2]
    reply = json.loads(start[2])
    browser = cookie_value(start[3], console.LOGIN_COOKIE)
    assert browser, "the sign-in binding cookie is set on the reply"
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(reply["login_url"]).query)
    assert query["max_age"] == ["0"] and query["prompt"] == ["login"]
    now = int(time.time())
    idp.codes["code-r"] = {"iss": idp.issuer, "aud": CLIENT_ID, "sub": subject, "exp": now + 300,
                           "iat": now, "nonce": query["nonce"][0], "auth_time": now + auth_delay}
    status, headers, body, set_cookies = request(
        server, "GET", f"/auth/callback?state={query['state'][0]}&code=code-r",
        cookies={console.LOGIN_COOKIE: browser})
    if status != 302:
        return None, body
    assert headers["Location"] == return_to
    return {console.SESSION_COOKIE: cookie_value(set_cookies, console.SESSION_COOKIE)}, body


def test_default_policy_asks_for_confirmation_and_names_the_binding(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    view = _assurance(site, cookies, gate_id)
    assert view["schema"] == "ozagia.console.gate_assurance.v1"
    assert view["level"] == "confirm" and view["available"] is True and view["reason"] is None
    assert view["assurance_policy_version"] == "default.v0"
    assert len(view["binding_digest"]) == 64
    assert view["binding"]["gate_id"] == gate_id and view["binding"]["decision"] == "rejected"
    assert view["binding"]["target"] == "console-review" and view["gate_status"] == "pending"
    assert gate_policy.digest(view["binding"]) == view["binding_digest"]


def test_confirm_records_the_decision_as_the_principal_and_audits_the_assurance(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    status, _, body, _ = _post_json(site, "/api/decision/record", cookies,
                                    _decision_body(site, cookies, gate_id))
    assert status == 201, body
    result = json.loads(body)
    assert result["decision"] == "rejected" and result["assurance_level"] == "confirm"
    store = OutcomeStore(site.state.root)
    decision = next(iter(store.materialize().decisions.values()))
    assert decision.actor == f"oidc:user-1@{idp.issuer}"
    audit = [json.loads(line) for line in
             (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()]
    entry = next(row for row in audit if row["route"] == "/api/decision/record")
    assert entry["status"] == 201 and entry["assurance_level"] == "confirm"
    assert entry["assurance_policy_version"] == "default.v0" and len(entry["binding_digest"]) == 64
    assert entry["duplicate"] is False and entry["reauth_grant_used"] is False


def test_a_decision_without_the_assurance_fields_is_refused(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    body = _decision_body(site, cookies, gate_id)
    del body["binding_digest"]
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, body)
    assert status == 400 and json.loads(raw)["error"]["code"] == "invalid_project_decision"


def test_a_stale_binding_is_refused_with_409(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    body = _decision_body(site, cookies, gate_id)
    # A decision the person did not review: the digest covers the decision.
    other = _assurance(site, cookies, gate_id, "approved")["binding_digest"]
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, {**body, "binding_digest": other})
    assert status == 409 and json.loads(raw)["error"]["code"] == "stale_assurance"
    assert not OutcomeStore(site.state.root).materialize().decisions


def test_a_policy_change_between_view_and_submit_is_refused_with_409(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    body = _decision_body(site, cookies, gate_id)
    _set_policy(site, assurance="confirm", gates={gate_id: "confirm"})
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, body)
    assert status == 409 and json.loads(raw)["error"]["code"] == "stale_assurance"
    assert not OutcomeStore(site.state.root).materialize().decisions


def test_retrying_the_same_request_is_idempotent(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    body = _decision_body(site, cookies, gate_id)
    assert _post_json(site, "/api/decision/record", cookies, body)[0] == 201
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, body)
    assert status == 201 and json.loads(raw)["duplicate"] is True
    assert len(OutcomeStore(site.state.root).materialize().decisions) == 1


@pytest.mark.parametrize("policy,level,code", [
    ({"gates": {"gate-review": "terminal"}}, "terminal", "terminal_confirmation_unavailable"),
    ({"decision": "physical"}, "physical", "no_security_key"),
])
def test_levels_a_signed_in_console_cannot_record_are_refused(site, idp, policy, level, code):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", **policy)
    view = _assurance(site, cookies, gate_id)
    assert view["level"] == level and view["available"] is False and view["reason"] == code
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, _decision_body(site, cookies, gate_id))
    assert status == 403 and json.loads(raw)["error"]["code"] == code
    assert not OutcomeStore(site.state.root).materialize().decisions


def test_evidence_at_a_refused_level_is_refused_before_anything_is_written(site, idp):
    cookies = _signed(site, idp, role="contributor")
    _set_policy(site, assurance="terminal", evidence="terminal")
    body = _evidence_body(site)
    status, _, raw, _ = _post_json(site, "/api/evidence/record", cookies, {**body, "assurance_policy_version": "x",
                                                                          "binding_digest": "0" * 64})
    assert status == 403 and json.loads(raw)["error"]["code"] == "terminal_confirmation_unavailable"
    assert not OutcomeStore(site.state.root).materialize().evidence


def _evidence_body(site, *, key="ev-1", detail="ran the suite"):
    revision = OutcomeStore(site.state.root).materialize().intent("goal").revision_hash
    return {"project_id": "proj", "intent_id": "goal", "revision_hash": revision, "evidence_id": None,
            "source": "console-test", "method": "pytest", "freshness": "current", "refs": ["ref-one"],
            "artifact_digest": None, "coverage": None, "detail": detail, "idempotency_key": key}


def test_evidence_confirm_previews_then_records_with_the_digest(site, idp):
    cookies = _signed(site, idp, role="contributor")
    body = _evidence_body(site)
    status, _, raw, _ = _post_json(site, "/api/evidence/assurance", cookies, body)
    assert status == 200, raw
    preview = json.loads(raw)
    assert preview["level"] == "confirm" and preview["available"] is True
    assert preview["assurance_policy_version"] == "default.v0"
    assert preview["binding"]["evidence_claim_digest"]
    status, _, raw, _ = _post_json(site, "/api/evidence/record", cookies, {
        **body, "assurance_policy_version": preview["assurance_policy_version"],
        "binding_digest": preview["binding_digest"]})
    assert status == 201, raw
    evidence = next(iter(OutcomeStore(site.state.root).materialize().evidence.values()))
    assert evidence.actor == f"oidc:user-1@{idp.issuer}"


def test_evidence_with_a_changed_claim_is_stale(site, idp):
    cookies = _signed(site, idp, role="contributor")
    body = _evidence_body(site)
    preview = _json(_post_json(site, "/api/evidence/assurance", cookies, body))
    status, _, raw, _ = _post_json(site, "/api/evidence/record", cookies, {
        **body, "detail": "something else", "assurance_policy_version": preview["assurance_policy_version"],
        "binding_digest": preview["binding_digest"]})
    assert status == 409 and json.loads(raw)["error"]["code"] == "stale_assurance"


def test_reauthenticate_needs_a_fresh_sign_in_and_a_single_use_grant(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="reauthenticate", decision="reauthenticate")
    view = _assurance(site, cookies, gate_id)
    assert view["level"] == "reauthenticate" and view["available"] is True and view["reauth_ready"] is False
    body = _decision_body(site, cookies, gate_id)
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, body)
    assert status == 403 and json.loads(raw)["error"]["code"] == "reauthentication_required"

    fresh = _reauthenticate(site, idp, cookies, view["binding_digest"])
    assert fresh[0] is not None, fresh[1]
    assert _assurance(site, fresh[0], gate_id)["reauth_ready"] is True
    assert request(site, "GET", "/api/session", cookies=cookies)[0] == 401   # the old session ended

    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh[0], body)
    assert status == 201, raw
    assert json.loads(raw)["assurance_level"] == "reauthenticate"
    decision = next(iter(OutcomeStore(site.state.root).materialize().decisions.values()))
    assert decision.actor == f"oidc:user-1@{idp.issuer}"
    # The grant was spent by that decision.
    assert site.state.oidc.has_reauth(fresh[0][console.SESSION_COOKIE], view["binding_digest"]) is False

    # A retry with the same key records nothing new and needs no second grant.
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh[0], body)
    assert status == 201 and json.loads(raw)["duplicate"] is True
    audit = [json.loads(line) for line in
             (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()]
    recorded = [row for row in audit if row["route"] == "/api/decision/record" and row["status"] == 201]
    assert [(row["duplicate"], row["reauth_grant_used"]) for row in recorded] == [(False, True), (True, False)]


def test_a_reauthentication_grant_expires(site, idp, monkeypatch):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="reauthenticate", decision="reauthenticate")
    digest = _assurance(site, cookies, gate_id)["binding_digest"]
    fresh = _reauthenticate(site, idp, cookies, digest)[0]
    body = _decision_body(site, fresh, gate_id)
    monkeypatch.setattr(oidc_module, "REAUTH_TTL_S", -1)
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, body)
    assert status == 403 and json.loads(raw)["error"]["code"] == "reauthentication_required"


def test_a_grant_is_bound_to_its_decision(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="reauthenticate", decision="reauthenticate")
    digest = _assurance(site, cookies, gate_id, "rejected")["binding_digest"]
    fresh = _reauthenticate(site, idp, cookies, digest)[0]
    # The grant covers rejecting this gate; approving it needs its own sign-in.
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh,
                                   _decision_body(site, fresh, gate_id, decision="approved"))
    assert status == 403 and json.loads(raw)["error"]["code"] == "reauthentication_required"

def test_the_re_authentication_must_be_the_same_principal(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="reauthenticate", decision="reauthenticate")
    digest = _assurance(site, cookies, gate_id)["binding_digest"]
    fresh, body = _reauthenticate(site, idp, cookies, digest, subject="someone-else")
    assert fresh is None and b"different account" in body
    assert request(site, "GET", "/api/session", cookies=cookies)[0] == 200
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, _decision_body(site, cookies, gate_id))
    assert status == 403 and json.loads(raw)["error"]["code"] == "reauthentication_required"


def test_re_authentication_needs_a_named_sign_in_and_writes(readonly_site, idp):
    status, _, raw, _ = request(readonly_site, "POST", "/api/assurance/reauth",
                                body={"binding_digest": "0" * 64}, headers={"Origin": ORIGIN})
    assert status == 401
    cookies = _signed(readonly_site, idp)
    status, _, raw, _ = _post_json(readonly_site, "/api/assurance/reauth", cookies,
                                   {"binding_digest": "0" * 64})
    assert status == 403 and json.loads(raw)["error"]["code"] == "remote_write_disabled"

def test_a_re_authentication_that_reports_the_earlier_sign_in_is_refused(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="reauthenticate", decision="reauthenticate")
    digest = _assurance(site, cookies, gate_id)["binding_digest"]
    fresh, body = _reauthenticate(site, idp, cookies, digest, auth_delay=-5)
    assert fresh is None and b"did not ask you to sign in again" in body


def test_re_authentication_needs_a_role_somewhere(site, idp):
    cookies, _, _ = sign_in(site, idp, subject="nobody")
    status, _, raw, _ = _post_json(site, "/api/assurance/reauth", cookies, {"binding_digest": "0" * 64})
    assert status == 403 and json.loads(raw)["error"]["code"] == "forbidden"


def test_a_grant_can_be_taken_only_once(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="reauthenticate", decision="reauthenticate")
    digest = _assurance(site, cookies, gate_id)["binding_digest"]
    fresh = _reauthenticate(site, idp, cookies, digest)[0]
    assert site.state.oidc.consume_reauth(fresh[console.SESSION_COOKIE], digest) is True
    # Taken once, the grant cannot be taken again by a second request.
    assert site.state.oidc.consume_reauth(fresh[console.SESSION_COOKIE], digest) is False


def test_re_authentication_rejects_malformed_requests(site, idp):
    cookies = _signed(site, idp)
    for body in ({}, {"binding_digest": "xyz"}, {"binding_digest": "0" * 64, "extra": 1}):
        status, _, raw, _ = _post_json(site, "/api/assurance/reauth", cookies, body)
        assert status == 400 and json.loads(raw)["error"]["code"] == "invalid_reauth_request"


def test_a_broken_policy_journal_pauses_decisions_with_503(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="confirm", gates={gate_id: "confirm"})
    body = _decision_body(site, cookies, gate_id)
    gate_policy.reference_path(site.state.root).write_text("{}")
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, body)
    assert status == 503 and json.loads(raw)["error"]["code"] == "gate_policy_unavailable"
    status, _, raw, _ = request(site, "GET", f"/api/gate/assurance?project_id=proj&intent_id=goal"
                                f"&gate_id={gate_id}&decision=rejected", cookies=cookies)
    assert status == 503 and json.loads(raw)["error"]["code"] == "gate_policy_unavailable"
    assert not OutcomeStore(site.state.root).materialize().decisions


def test_policy_is_visible_to_viewers_and_editable_only_by_owners(site, idp):
    cookies = _signed(site, idp, role="viewer")
    view = _json(request(site, "GET", "/api/gate/policy?project_id=proj", cookies=cookies))
    assert view["policy_version"] == "default.v0" and view["editable"] is False
    assert view["policy"] == {"decision": "confirm", "evidence": "confirm", "gates": {}}
    assert "changed_by" not in view
    status, _, raw, _ = _post_json(site, "/api/gate/policy/preview", cookies,
                                   {"project_id": "proj", "policy": {"decision": "confirm"},
                                    "expected_policy_version": "default.v0"})
    assert status == 403 and json.loads(raw)["error"]["code"] == "forbidden"
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "owner")
    assert _json(request(site, "GET", "/api/gate/policy?project_id=proj", cookies=cookies))["editable"] is True


def test_policy_changes_follow_the_strictest_level_they_touch(site, idp):
    cookies = _signed(site, idp, role="owner")
    gate_id = _gate(site)
    preview_body = {"project_id": "proj", "expected_policy_version": "default.v0",
                    "policy": {"decision": "confirm", "evidence": "confirm", "gates": {gate_id: "confirm"}}}
    preview = _json(_post_json(site, "/api/gate/policy/preview", cookies, preview_body))
    assert preview["required_level"] == "confirm" and preview["available"] is True
    status, _, raw, _ = _post_json(site, "/api/gate/policy", cookies,
                                   {**preview_body, "binding_digest": preview["binding_digest"]})
    assert status == 201, raw
    assert json.loads(raw)["policy_version"] == "proj.v1"
    assert gate_policy.effective(site.state.root, "proj").policy_version == "proj.v1"
    entry = next(row for row in (json.loads(line) for line in
                 (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines())
                 if row["route"] == "/api/gate/policy")
    assert entry["policy_version"] == "proj.v1" and entry["assurance_level"] == "confirm"

    stale = _post_json(site, "/api/gate/policy", cookies, {**preview_body, "expected_policy_version": "default.v0"})
    assert stale[0] == 409 and json.loads(stale[2])["error"]["code"] == "stale_policy_version"


def test_raising_the_decision_level_needs_a_fresh_sign_in(site, idp):
    cookies = _signed(site, idp, role="owner")
    body = {"project_id": "proj", "expected_policy_version": "default.v0",
            "policy": {"decision": "reauthenticate", "evidence": "confirm", "gates": {}}}
    preview = _json(_post_json(site, "/api/gate/policy/preview", cookies, body))
    assert preview["required_level"] == "reauthenticate" and preview["reauth_ready"] is False
    status, _, raw, _ = _post_json(site, "/api/gate/policy", cookies,
                                   {**body, "binding_digest": preview["binding_digest"]})
    assert status == 403 and json.loads(raw)["error"]["code"] == "reauthentication_required"

    fresh = _reauthenticate(site, idp, cookies, preview["binding_digest"])[0]
    status, _, raw, _ = _post_json(site, "/api/gate/policy", fresh,
                                   {**body, "binding_digest": preview["binding_digest"]})
    assert status == 201, raw
    assert gate_policy.effective(site.state.root, "proj").policy.decision == "reauthenticate"


def test_a_policy_change_to_a_stored_level_is_refused_on_the_site(site, idp):
    cookies = _signed(site, idp, role="owner")
    _set_policy(site, assurance="terminal", decision="terminal")
    body = {"project_id": "proj", "expected_policy_version": "proj.v1",
            "policy": {"decision": "confirm", "evidence": "confirm", "gates": {}}}
    preview = _json(_post_json(site, "/api/gate/policy/preview", cookies, body))
    assert preview["required_level"] == "terminal" and preview["available"] is False
    assert preview["reason"] == "terminal_confirmation_unavailable"
    status, _, raw, _ = _post_json(site, "/api/gate/policy", cookies, body)
    assert status == 403 and json.loads(raw)["error"]["code"] == "terminal_confirmation_unavailable"
    assert gate_policy.effective(site.state.root, "proj").policy.decision == "terminal"


def test_a_local_token_console_keeps_its_terminal_and_refuses_site_policy_changes(tmp_path, monkeypatch):
    root = tmp_path / "local"
    root.mkdir()
    server = console.create_server(root, port=0, token="local-token-value")
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        cookies = {console.COOKIE_NAME: "local-token-value"}
        status, _, raw, _ = request(server, "GET", "/api/gate/policy?project_id=local", cookies=cookies)
        assert status == 200 and _json((status, None, raw, None))["editable"] is False
        status, _, raw, _ = _post_json(server, "/api/gate/policy", cookies,
                                       {"project_id": "local", "expected_policy_version": "default.v0",
                                        "policy": {"decision": "confirm"}}, csrf="unused",
                                       origin=f"http://127.0.0.1:{server.server_port}")
        assert status == 403 and json.loads(raw)["error"]["code"] == "policy_change_requires_cli"
        assert not gate_policy.journal_path(root).exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_evidence_at_reauthenticate_uses_a_grant_and_retries_without_one(site, idp):
    cookies = _signed(site, idp, role="contributor")
    _set_policy(site, assurance="reauthenticate", evidence="reauthenticate")
    body = _evidence_body(site)
    preview = _json(_post_json(site, "/api/evidence/assurance", cookies, body))
    assert preview["level"] == "reauthenticate" and preview["reauth_ready"] is False
    record = {**body, "assurance_policy_version": preview["assurance_policy_version"],
              "binding_digest": preview["binding_digest"]}
    status, _, raw, _ = _post_json(site, "/api/evidence/record", cookies, record)
    assert status == 403 and json.loads(raw)["error"]["code"] == "reauthentication_required"

    fresh = _reauthenticate(site, idp, cookies, preview["binding_digest"])[0]
    assert _json(_post_json(site, "/api/evidence/assurance", fresh, body))["reauth_ready"] is True
    status, _, raw, _ = _post_json(site, "/api/evidence/record", fresh, record)
    assert status == 201, raw
    assert json.loads(raw)["assurance_level"] == "reauthenticate"
    status, _, raw, _ = _post_json(site, "/api/evidence/record", fresh, record)
    assert status == 201 and json.loads(raw)["duplicate"] is True
    assert len(OutcomeStore(site.state.root).materialize().evidence) == 1


def test_the_assurance_view_needs_the_approver_role_and_levels_come_from_policy_only(site, idp):
    cookies = _signed(site, idp, role="viewer")
    gate_id = _gate(site)
    status, _, raw, _ = request(site, "GET", f"/api/gate/assurance?project_id=proj&intent_id=goal"
                                f"&gate_id={gate_id}&decision=rejected", cookies=cookies)
    assert status == 403 and json.loads(raw)["error"]["code"] == "forbidden"
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "approver")
    cookies = _signed(site, idp, role="approver")
    body = _decision_body(site, cookies, gate_id)
    # A level named by the client is not part of the request and is refused, never honoured.
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, {**body, "assurance_level": "confirm"})
    assert status == 400 and json.loads(raw)["error"]["code"] == "invalid_project_decision"


# --------------------------------------------------------------------------- #
# Physical gate assurance (R4b-2): security keys, challenges and fences
# --------------------------------------------------------------------------- #
import sys  # noqa: E402

from webauthn_authenticator import SoftAuthenticator  # noqa: E402

PHYSICAL_RP = "127.0.0.1"


def _hide_cryptography(monkeypatch):
    for name in [name for name in sys.modules if name == "cryptography" or name.startswith("cryptography.")]:
        monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setitem(sys.modules, "cryptography", None)


def _error_code(raw):
    return json.loads(raw)["error"]["code"]


def _enrol(site, idp, cookies, *, subject="user-1", flags=None, label="Desk key", auth=None):
    """Add a security key through the re-authentication flow; return (fresh cookies, authenticator)."""
    auth = auth or SoftAuthenticator("ES256")
    digest = _json(request(site, "GET", "/api/webauthn/binding?purpose=register", cookies=cookies))["binding_digest"]
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/begin", cookies, {})
    assert status == 403 and _error_code(raw) == "reauthentication_required", raw
    fresh = _reauthenticate(site, idp, cookies, digest, subject=subject)[0]
    assert fresh, "the fresh sign-in is accepted"
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/begin", fresh, {})
    assert status == 200, raw
    options = json.loads(raw)["publicKey"]
    payload = auth.register(options, origin=ORIGIN, rp_id=PHYSICAL_RP, label=label,
                            **({"flags": flags} if flags is not None else {}))
    return fresh, auth, payload


def _physical_signed(site, idp, *, role="approver", subject="user-1"):
    """A signed-in principal with one security key, enrolled through the re-auth flow."""
    cookies = _signed(site, idp, role=role, subject=subject)
    fresh, auth, payload = _enrol(site, idp, cookies, subject=subject)
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/finish", fresh, payload)
    assert status == 201, raw
    return fresh, auth


def _physical_assertion(site, cookies, auth, digest):
    status, _, raw, _ = _post_json(site, "/api/assurance/physical/begin", cookies, {"binding_digest": digest})
    assert status == 200, raw
    options = json.loads(raw)["publicKey"]
    assert options["rpId"] == PHYSICAL_RP and options["userVerification"] == "required"
    return auth.assert_(options, origin=ORIGIN, rp_id=PHYSICAL_RP)


def _physical_decision(site, cookies, auth, gate_id, *, decision="rejected", key="dec-p", digest=None):
    body = _decision_body(site, cookies, gate_id, decision=decision, key=key, digest=digest)
    return {**body, "webauthn": _physical_assertion(site, cookies, auth, body["binding_digest"])}


def test_a_key_is_enrolled_only_after_a_fresh_sign_in(site, idp):
    cookies = _signed(site, idp)
    fresh, auth, payload = _enrol(site, idp, cookies)
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/finish", fresh, payload)
    assert status == 201, raw
    listed = _json(request(site, "GET", "/api/webauthn/credentials", cookies=fresh))
    assert [row["label"] for row in listed["credentials"]] == ["Desk key"]
    assert listed["physical"] == {"available": True, "reason": None}
    assert "public_key" not in listed["credentials"][0] and "sign_count" not in listed["credentials"][0]
    # The grant was spent by that registration: a second key needs another sign-in.
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/begin", fresh, {})
    assert status == 403 and _error_code(raw) == "reauthentication_required"
    store = (site.state.root / ".ozagia" / "access" / "webauthn.json").read_text()
    assert auth.credential_b64 in store


def test_a_registration_without_user_verification_is_refused_and_stores_nothing(site, idp):
    cookies = _signed(site, idp)
    fresh, _, payload = _enrol(site, idp, cookies, flags=0x41)  # touch only: UP | AT
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/finish", fresh, payload)
    assert status == 403 and _error_code(raw) == "webauthn_user_verification"
    assert _json(request(site, "GET", "/api/webauthn/credentials", cookies=fresh))["credentials"] == []


def test_a_key_is_listed_only_for_its_own_principal(site, idp):
    fresh, _ = _physical_signed(site, idp, subject="user-1")
    other = _signed(site, idp, subject="user-2")
    assert _json(request(site, "GET", "/api/webauthn/credentials", cookies=other))["credentials"] == []
    assert len(_json(request(site, "GET", "/api/webauthn/credentials", cookies=fresh))["credentials"]) == 1


def test_a_physical_decision_is_recorded_with_the_security_key_assertion(site, idp):
    fresh, auth = _physical_signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    view = _assurance(site, fresh, gate_id)
    assert view["level"] == "physical" and view["available"] is True and view["reason"] is None
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh,
                                   _physical_decision(site, fresh, auth, gate_id))
    assert status == 201, raw
    result = json.loads(raw)
    assert result["assurance_level"] == "physical" and result["decision"] == "rejected"
    decision = next(iter(OutcomeStore(site.state.root).materialize().decisions.values()))
    assert decision.actor == f"oidc:user-1@{idp.issuer}"
    audit = [json.loads(line) for line in
             (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()]
    entry = next(row for row in audit if row["route"] == "/api/decision/record" and row["status"] == 201)
    assert entry["assurance_level"] == "physical" and entry["credential_id"] == auth.credential_b64
    stored = _json(request(site, "GET", "/api/webauthn/credentials", cookies=fresh))["credentials"][0]
    assert stored["last_used_at"] is not None


def test_a_security_key_assertion_is_used_once(site, idp):
    fresh, auth = _physical_signed(site, idp)
    _gate(site, "gate-one")
    _gate(site, "gate-two")
    _set_policy(site, assurance="terminal", decision="physical")
    first = _physical_decision(site, fresh, auth, "gate-one")
    assert _post_json(site, "/api/decision/record", fresh, first)[0] == 201
    # The first assertion's challenge was spent, so no challenge is pending for the second request.
    second = _decision_body(site, fresh, "gate-two", key="dec-two")
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**second, "webauthn": first["webauthn"]})
    assert status == 403 and _error_code(raw) == "webauthn_challenge_missing"
    # With a new challenge issued, the old assertion signs the wrong challenge.
    _physical_assertion(site, fresh, auth, second["binding_digest"])
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**second, "webauthn": first["webauthn"]})
    assert status == 403 and _error_code(raw) == "webauthn_challenge"
    # That refusal spent the challenge; a new assertion for the same request is accepted.
    fresh_assertion = _physical_assertion(site, fresh, auth, second["binding_digest"])
    assert _post_json(site, "/api/decision/record", fresh, {**second, "webauthn": fresh_assertion})[0] == 201
    assert len(OutcomeStore(site.state.root).materialize().decisions) == 2


def test_a_challenge_issued_for_another_binding_is_refused(site, idp):
    fresh, auth = _physical_signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    approve = _decision_body(site, fresh, gate_id, decision="approved", key="dec-a")
    assertion = _physical_assertion(site, fresh, auth, approve["binding_digest"])
    reject = _decision_body(site, fresh, gate_id, decision="rejected", key="dec-r")
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**reject, "webauthn": assertion})
    assert status == 403 and _error_code(raw) == "webauthn_challenge_mismatch"
    assert not OutcomeStore(site.state.root).materialize().decisions


def test_an_expired_challenge_is_refused(site, idp, monkeypatch):
    fresh, auth = _physical_signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    body = _decision_body(site, fresh, gate_id)
    assertion = _physical_assertion(site, fresh, auth, body["binding_digest"])
    monkeypatch.setattr(oidc_module, "WEBAUTHN_TTL_S", -1)
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**body, "webauthn": assertion})
    assert status == 403 and _error_code(raw) == "webauthn_challenge_missing"


def test_a_signature_from_another_key_is_refused_and_a_retry_needs_no_assertion(site, idp):
    fresh, auth = _physical_signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    impostor = SoftAuthenticator("ES256")
    body = _decision_body(site, fresh, gate_id)
    bad = _physical_assertion(site, fresh, impostor, body["binding_digest"])
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**body, "webauthn": bad})
    assert status == 403 and _error_code(raw) == "webauthn_credential"
    good = _physical_decision(site, fresh, auth, gate_id, key="dec-ok")
    assert _post_json(site, "/api/decision/record", fresh, good)[0] == 201
    # The same decision retried with its key needs no new touch.
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**body, "idempotency_key": "dec-ok"})
    assert status == 201 and json.loads(raw)["duplicate"] is True


def test_a_physical_decision_without_an_assertion_is_refused(site, idp):
    fresh, _ = _physical_signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, _decision_body(site, fresh, gate_id))
    assert status == 403 and _error_code(raw) == "webauthn_required"
    assert not OutcomeStore(site.state.root).materialize().decisions


def test_a_stale_digest_at_physical_is_refused_before_any_touch(site, idp):
    fresh, auth = _physical_signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    other = _assurance(site, fresh, gate_id, "approved")["binding_digest"]
    body = _decision_body(site, fresh, gate_id, digest=other)
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**body, "webauthn": {"id": "x"}})
    assert status == 409 and _error_code(raw) == "stale_assurance"


def test_a_webauthn_field_is_refused_below_the_physical_level(site, idp):
    fresh, auth = _physical_signed(site, idp)
    gate_id = _gate(site)
    body = _decision_body(site, fresh, gate_id)
    assertion = _physical_assertion(site, fresh, auth, body["binding_digest"])
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, {**body, "webauthn": assertion})
    assert status == 400 and _error_code(raw) == "unexpected_webauthn"


def test_physical_is_refused_not_downgraded_without_the_library(site, idp, monkeypatch):
    fresh, auth = _physical_signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    _hide_cryptography(monkeypatch)
    view = _assurance(site, fresh, gate_id)
    assert view["level"] == "physical" and view["available"] is False and view["reason"] == "physical_unavailable"
    status, _, raw, _ = _post_json(site, "/api/decision/record", fresh, _decision_body(site, fresh, gate_id))
    assert status == 403 and _error_code(raw) == "physical_unavailable"
    assert b"site" in raw
    status, _, raw, _ = _post_json(site, "/api/assurance/physical/begin", fresh,
                                   {"binding_digest": view["binding_digest"]})
    assert status == 403 and _error_code(raw) == "physical_unavailable"
    assert not OutcomeStore(site.state.root).materialize().decisions


def test_physical_without_a_registered_key_is_refused_with_a_pointer_to_the_account_page(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    view = _assurance(site, cookies, gate_id)
    assert view["reason"] == "no_security_key" and view["available"] is False
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, _decision_body(site, cookies, gate_id))
    assert status == 403 and _error_code(raw) == "no_security_key"
    assert _json(request(site, "GET", "/api/webauthn/credentials", cookies=cookies))["credentials"] == []


def test_removing_a_key_needs_a_fresh_sign_in_and_is_audited(site, idp):
    fresh, auth = _physical_signed(site, idp)
    credential = auth.credential_b64
    status, _, raw, _ = _post_json(site, "/api/webauthn/credentials/remove", fresh, {"credential_id": credential})
    assert status == 403 and _error_code(raw) == "reauthentication_required"
    digest = _json(request(site, "GET", f"/api/webauthn/binding?purpose=remove&credential_id={credential}",
                           cookies=fresh))["binding_digest"]
    # A later sign-in: the provider must report a newer auth_time than the session it replaces.
    renewed = _reauthenticate(site, idp, fresh, digest, auth_delay=5)[0]
    assert renewed
    # A fresh sign-in alone is not enough: a registered key must approve the removal.
    status, _, raw, _ = _post_json(site, "/api/webauthn/credentials/remove", renewed, {"credential_id": credential})
    assert status == 403 and _error_code(raw) == "webauthn_required"
    assertion = _physical_assertion(site, renewed, auth, digest)
    status, _, raw, _ = _post_json(site, "/api/webauthn/credentials/remove", renewed,
                                   {"credential_id": credential, "webauthn": assertion})
    assert status == 201 and json.loads(raw)["remaining"] == 0
    audit = [json.loads(line) for line in
             (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()]
    removed = [row for row in audit if row["route"] == "/api/webauthn/credentials/remove"]
    assert removed[-1]["status"] == 201 and removed[-1]["credential_id"] == credential
    gate_id = _gate(site)
    _set_policy(site, assurance="terminal", decision="physical")
    assert _assurance(site, renewed, gate_id)["reason"] == "no_security_key"


def test_a_policy_change_to_physical_needs_a_security_key_assertion(site, idp):
    fresh, auth = _physical_signed(site, idp, role="owner")
    body = {"project_id": "proj", "expected_policy_version": "default.v0",
            "policy": {"decision": "physical", "evidence": "confirm", "gates": {}}}
    preview = _json(_post_json(site, "/api/gate/policy/preview", fresh, body))
    assert preview["required_level"] == "physical" and preview["available"] is True
    status, _, raw, _ = _post_json(site, "/api/gate/policy", fresh, {**body, "binding_digest": preview["binding_digest"]})
    assert status == 403 and _error_code(raw) == "webauthn_required"
    assertion = _physical_assertion(site, fresh, auth, preview["binding_digest"])
    status, _, raw, _ = _post_json(site, "/api/gate/policy", fresh,
                                   {**body, "binding_digest": preview["binding_digest"], "webauthn": assertion})
    assert status == 201, raw
    assert gate_policy.effective(site.state.root, "proj").policy.decision == "physical"
    # Lowering it again is itself a physical change: the old level is still in force.
    lower = {"project_id": "proj", "expected_policy_version": "proj.v1",
             "policy": {"decision": "confirm", "evidence": "confirm", "gates": {}}}
    preview = _json(_post_json(site, "/api/gate/policy/preview", fresh, lower))
    assert preview["required_level"] == "physical"
    assertion = _physical_assertion(site, fresh, auth, preview["binding_digest"])
    status, _, raw, _ = _post_json(site, "/api/gate/policy", fresh,
                                   {**lower, "binding_digest": preview["binding_digest"], "webauthn": assertion})
    assert status == 201, raw


def test_physical_begin_needs_a_role_and_a_named_sign_in(site, idp):
    cookies, _, _ = sign_in(site, idp, subject="nobody")
    status, _, raw, _ = _post_json(site, "/api/assurance/physical/begin", cookies, {"binding_digest": "0" * 64})
    assert status == 403 and _error_code(raw) == "forbidden"
    status, _, raw, _ = _post_json(site, "/api/assurance/physical/begin", _signed(site, idp),
                                   {"binding_digest": "xyz"})
    assert status == 400 and _error_code(raw) == "invalid_physical_request"
    status, _, raw, _ = request(site, "POST", "/api/assurance/physical/begin",
                                body={"binding_digest": "0" * 64}, headers={"Origin": ORIGIN})
    assert status == 401


def test_a_second_key_needs_a_signature_from_the_first(site, idp):
    fresh, first = _physical_signed(site, idp)
    second = SoftAuthenticator("EdDSA")
    digest = _json(request(site, "GET", "/api/webauthn/binding?purpose=register", cookies=fresh))["binding_digest"]
    renewed = _reauthenticate(site, idp, fresh, digest, auth_delay=5)[0]
    # A fresh identity-provider sign-in alone cannot enrol another key.
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/begin", renewed, {})
    assert status == 403 and _error_code(raw) == "webauthn_required"
    # A key that is not registered cannot approve it either.
    stranger = _physical_assertion(site, renewed, second, digest)
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/begin", renewed, {"webauthn": stranger})
    assert status == 403 and _error_code(raw) == "webauthn_credential"
    approval = _physical_assertion(site, renewed, first, digest)
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/begin", renewed, {"webauthn": approval})
    assert status == 200, raw
    payload = second.register(json.loads(raw)["publicKey"], origin=ORIGIN, rp_id=PHYSICAL_RP, label="Spare")
    status, _, raw, _ = _post_json(site, "/api/webauthn/register/finish", renewed, payload)
    assert status == 201, raw
    keys = _json(request(site, "GET", "/api/webauthn/credentials", cookies=renewed))["credentials"]
    assert len(keys) == 2


def test_a_person_can_still_decide_an_automatic_gate_at_confirm(site, idp):
    cookies = _signed(site, idp)
    gate_id = _gate(site)
    _set_policy(site, assurance="reauthenticate", decision="automatic")
    view = _assurance(site, cookies, gate_id)
    assert view["level"] == "automatic" and view["available"] is True and view["reason"] is None
    assert view["reauth_ready"] is False
    status, _, raw, _ = _post_json(site, "/api/decision/record", cookies, _decision_body(site, cookies, gate_id))
    assert status == 201, raw
    # The person confirmed it; the response and the audit say so.
    assert json.loads(raw)["assurance_level"] == "confirm"
    decision = next(iter(OutcomeStore(site.state.root).materialize().decisions.values()))
    assert decision.actor == f"oidc:user-1@{idp.issuer}"


def test_switching_a_project_to_automatic_needs_a_fresh_sign_in(site, idp):
    cookies = _signed(site, idp, role="owner")
    body = {"project_id": "proj", "expected_policy_version": "default.v0",
            "policy": {"decision": "automatic", "evidence": "confirm", "gates": {}}}
    preview = _json(_post_json(site, "/api/gate/policy/preview", cookies, body))
    assert preview["required_level"] == "reauthenticate" and preview["available"] is True
    assert preview["reauth_ready"] is False
    status, _, raw, _ = _post_json(site, "/api/gate/policy", cookies,
                                   {**body, "binding_digest": preview["binding_digest"]})
    assert status == 403 and json.loads(raw)["error"]["code"] == "reauthentication_required"
    assert gate_policy.effective(site.state.root, "proj").policy_version == "default.v0"

    fresh = _reauthenticate(site, idp, cookies, preview["binding_digest"])[0]
    status, _, raw, _ = _post_json(site, "/api/gate/policy", fresh,
                                   {**body, "binding_digest": preview["binding_digest"]})
    assert status == 201, raw
    assert gate_policy.effective(site.state.root, "proj").policy.decision == "automatic"
    entry = next(row for row in (json.loads(line) for line in
                 (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines())
                 if row["route"] == "/api/gate/policy" and row["status"] == 201)
    assert entry["assurance_level"] == "reauthenticate"


def test_evidence_at_automatic_is_recorded_by_a_person_at_confirm(site, idp):
    cookies = _signed(site, idp, role="contributor")
    _set_policy(site, assurance="reauthenticate", evidence="automatic")
    body = _evidence_body(site)
    preview = _json(_post_json(site, "/api/evidence/assurance", cookies, body))
    assert preview["level"] == "automatic" and preview["available"] is True
    status, _, raw, _ = _post_json(site, "/api/evidence/record", cookies, {
        **body, "assurance_policy_version": preview["assurance_policy_version"],
        "binding_digest": preview["binding_digest"]})
    assert status == 201, raw
    assert len(OutcomeStore(site.state.root).materialize().evidence) == 1


def test_a_gate_override_applies_to_the_same_action_under_another_gate_id(site, idp):
    cookies = _signed(site, idp)
    store = OutcomeStore(site.state.root, actor="tester")
    revision = store.materialize().intent("goal").revision_hash
    action = "sha256:" + "2" * 64
    for gate_id in ("gate-original", "gate-twin"):
        store.record_gate("goal", gate_id, required=False, revision_hash=revision, target="console-review",
                          action_digest=action, policy_version="console-test.v1", detail="twin")
    _set_policy(site, assurance="terminal", gates={"gate-original": "terminal"})
    assert _assurance(site, cookies, "gate-twin")["level"] == "terminal"


def test_validation_source_evidence_is_refused_from_the_console(site, idp):
    cookies = _signed(site, idp, role="contributor")
    body = {**_evidence_body(site), "source": "ozagia.outcomes.validation"}
    status, _, raw, _ = _post_json(site, "/api/evidence/assurance", cookies,
                                   {k: v for k, v in body.items() if k not in ("assurance_policy_version", "binding_digest")})
    assert status == 400 and b"recorded by the validator" in raw


def test_owners_see_how_many_people_have_access_so_the_site_can_offer_team_runs(site, idp):
    cookies = _signed(site, idp, role="owner")
    view = _json(request(site, "GET", "/api/gate/policy?project_id=proj", cookies=cookies))
    assert view["people"] == 1
    access.grant(site.state.root, idp.issuer, "user-2", "proj", "contributor")
    view = _json(request(site, "GET", "/api/gate/policy?project_id=proj", cookies=cookies))
    assert view["people"] == 2
    viewer = _signed(site, idp, role="viewer", subject="user-3")
    assert _json(request(site, "GET", "/api/gate/policy?project_id=proj", cookies=viewer))["people"] is None
