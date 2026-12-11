"""OpenID Connect sign-in for the hosted console (authorization code + PKCE).

Standard library only. The ID token is received directly from the token
endpoint over a TLS connection whose certificate Python verifies, so per
OpenID Connect Core 1.0 section 3.1.3.7 (step 6) its claims are validated
without checking the JWS signature: issuer, audience, authorized party,
expiry, issue time and nonce are all checked. Only the configured issuer's
discovery, token and end-session endpoints are ever contacted.

Sessions are kept in memory: a restart signs everyone out, which is the safe
direction. Each session has an idle and an absolute lifetime and its own
CSRF token for state-changing requests.
"""
from __future__ import annotations

import base64
import hashlib
import re
import ipaddress
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Mapping

MAX_RESPONSE = 1024 * 1024
LOGIN_TTL_S = 600
MAX_PENDING = 1000
SESSION_IDLE_S = 3600
SESSION_MAX_S = 12 * 3600
MAX_SESSIONS = 10_000
CLOCK_SKEW_S = 120
TIMEOUT_S = 10
# A re-authentication grant lasts this long and works for one binding only.
REAUTH_TTL_S = 300
# A security key challenge (WebAuthn) lasts this long and works once.
WEBAUTHN_TTL_S = 300


# Where a sign-in may return to: a plain site path. No scheme, host,
# backslash, control character or percent-encoded separator can pass.
_RETURN_RE = re.compile(r"^/(?:[A-Za-z0-9_~%-]{1,384}(?:/[A-Za-z0-9_~%-]{1,384}){0,15}/?)?$")


def safe_return(value: Any) -> str:
    if (isinstance(value, str) and _RETURN_RE.fullmatch(value)
            and not re.search(r"%(?:2[fF]|5[cC]|0[0-9a-fA-F]|1[0-9a-fA-F])", value)):
        return value
    return "/"


class OidcError(Exception):
    """Sign-in failed. The message is safe to show; it carries no secrets."""


class OidcUnavailable(OidcError):
    """The identity provider could not be reached, or answered with a server error.

    Unlike other errors this one is expected to pass: the console keeps
    running and retries discovery, and sign-in waits until it succeeds.
    """


def _loopback(url: urllib.parse.SplitResult) -> bool:
    try:
        return ipaddress.ip_address(url.hostname or "").is_loopback
    except ValueError:
        return url.hostname == "localhost"


def _check_url(value: Any, label: str, *, allow_loopback_http: bool) -> str:
    if not isinstance(value, str):
        raise OidcError(f"the identity provider gave no {label}")
    parts = urllib.parse.urlsplit(value)
    if parts.scheme == "https" or (allow_loopback_http and parts.scheme == "http" and _loopback(parts)):
        if parts.hostname and not parts.username and not parts.password and not parts.fragment:
            return value
    raise OidcError(f"the identity provider's {label} must be an https URL")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: it could carry the code or secret elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        raise OidcError("the identity provider answered with a redirect, which is refused")


_OPENER = urllib.request.build_opener(_NoRedirects())


def _read_json(request: urllib.request.Request) -> dict[str, Any]:
    try:
        with _OPENER.open(request, timeout=TIMEOUT_S) as response:  # URL checked by the caller
            body = response.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read(4096)).get("error", "")
        except (ValueError, AttributeError):
            detail = ""
        kind = OidcUnavailable if exc.code >= 500 else OidcError
        raise kind(f"the identity provider refused the request ({exc.code}{' ' + detail if detail else ''})") from None
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise OidcUnavailable(f"the identity provider could not be reached: {exc}") from None
    if len(body) > MAX_RESPONSE:
        raise OidcError("the identity provider's response is too large")
    try:
        data = json.loads(body)
    except ValueError:
        raise OidcError("the identity provider's response is not JSON") from None
    if not isinstance(data, dict):
        raise OidcError("the identity provider's response is not a JSON object")
    return data


@dataclass
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str
    redirect_uri: str
    scopes: tuple[str, ...] = ("openid", "profile", "email")
    allow_loopback_http: bool = False
    authorization_endpoint: str = ""
    token_endpoint: str = ""
    end_session_endpoint: str | None = None
    # Set once discovery has succeeded; sign-in is refused until then.
    discovered: bool = False

    def discover(self) -> None:
        """Read the issuer's discovery document and pin its endpoints."""
        _check_url(self.issuer, "issuer", allow_loopback_http=self.allow_loopback_http)
        _check_url(self.redirect_uri, "redirect URI", allow_loopback_http=self.allow_loopback_http)
        url = self.issuer.rstrip("/") + "/.well-known/openid-configuration"
        document = _read_json(urllib.request.Request(url, headers={"Accept": "application/json"}))
        if document.get("issuer") != self.issuer:
            raise OidcError("the discovery document names a different issuer")
        host = urllib.parse.urlsplit(self.issuer).netloc.lower()

        def endpoint(value: Any, label: str) -> str:
            url = _check_url(value, label, allow_loopback_http=self.allow_loopback_http)
            # Every endpoint must be on the issuer's own host, so the code,
            # verifier and client secret only ever go to the issuer.
            if urllib.parse.urlsplit(url).netloc.lower() != host:
                raise OidcError(f"the identity provider's {label} is on a different host")
            return url

        self.authorization_endpoint = endpoint(document.get("authorization_endpoint"), "authorization endpoint")
        self.token_endpoint = endpoint(document.get("token_endpoint"), "token endpoint")
        end = document.get("end_session_endpoint")
        self.end_session_endpoint = endpoint(end, "end-session endpoint") if end else None
        methods = document.get("code_challenge_methods_supported")
        if isinstance(methods, list) and "S256" not in methods:
            raise OidcError("the identity provider does not support PKCE S256")
        self.discovered = True


@dataclass
class _Pending:
    browser: str
    nonce: str
    verifier: str
    return_to: str
    created: float
    max_age: int | None
    # For a re-authentication: the session that asked, and the binding digest.
    reauth: dict[str, Any] | None = None


@dataclass
class Session:
    session_id: str
    csrf: str
    issuer: str
    subject: str
    name: str
    email: str
    auth_time: int
    created: float
    seen: float
    # binding digest -> monotonic time the re-authentication completed.
    reauth: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class WebAuthnPending:
    """A challenge issued to one session: a registration, or an assertion for one binding."""

    purpose: str
    digest: str | None
    nonce: bytes
    created: float


@dataclass
class OidcClient:
    config: OidcConfig
    _pending: dict[str, _Pending] = field(default_factory=dict)
    _sessions: dict[str, Session] = field(default_factory=dict)
    _webauthn: dict[str, WebAuthnPending] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- sign-in ----------------------------------------------------------- #
    def begin(self, return_to: str, *, max_age: int | None = None,
              reauth: Mapping[str, Any] | None = None) -> tuple[str, str]:
        """Return (browser binding, authorization URL). Bind the first in a cookie.

        With ``reauth`` (``session_id``, ``issuer``, ``subject`` and ``digest``)
        the sign-in only counts if it returns the same principal; on success
        the new session holds a single-use grant for ``digest``.
        """
        if not self.config.discovered:
            raise OidcUnavailable("sign-in is unavailable: the identity provider has not been reached yet. "
                                  "The console keeps trying; try again in a minute.")
        return_to = safe_return(return_to)
        if reauth is not None and set(reauth) != {"session_id", "issuer", "subject", "digest"}:
            raise OidcError("the re-authentication request is malformed")
        state, browser, nonce = (secrets.token_urlsafe(32) for _ in range(3))
        verifier = secrets.token_urlsafe(64)
        now = time.monotonic()
        with self._lock:
            for key in [k for k, v in self._pending.items() if now - v.created > LOGIN_TTL_S]:
                del self._pending[key]
            if len(self._pending) >= MAX_PENDING:
                raise OidcError("too many sign-ins are in progress; try again shortly")
            self._pending[state] = _Pending(browser, nonce, verifier, return_to, now, max_age,
                                            dict(reauth) if reauth is not None else None)
        query = {
            "response_type": "code", "client_id": self.config.client_id,
            "redirect_uri": self.config.redirect_uri, "scope": " ".join(self.config.scopes),
            "state": state, "nonce": nonce, "code_challenge_method": "S256",
            "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
        }
        if max_age is not None:
            query["max_age"] = str(max_age)
            query["prompt"] = "login"
        return browser, self.config.authorization_endpoint + "?" + urllib.parse.urlencode(query)

    def complete(self, state: str, code: str, browser: str | None) -> tuple[Session, str]:
        """Exchange the code, validate the ID token, and open a session."""
        with self._lock:
            pending = self._pending.pop(state, None) if isinstance(state, str) else None
        if pending is None or time.monotonic() - pending.created > LOGIN_TTL_S:
            raise OidcError("this sign-in has expired or was already used; start again")
        previous: Session | None = None
        if pending.reauth is not None:
            with self._lock:
                previous = self._sessions.get(pending.reauth["session_id"])
            if (previous is None or previous.issuer != pending.reauth["issuer"]
                    or previous.subject != pending.reauth["subject"]):
                raise OidcError("your signed-in session ended before you signed in again; start again")
        if (not isinstance(browser, str) or not browser.isascii()
                or not secrets.compare_digest(browser, pending.browser)):
            raise OidcError("this sign-in was started in a different browser; start again")
        if not isinstance(code, str) or not 1 <= len(code) <= 2048:
            raise OidcError("the identity provider returned no authorization code")
        form = urllib.parse.urlencode({
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": self.config.redirect_uri, "code_verifier": pending.verifier,
        }).encode()
        basic = base64.b64encode(
            f"{urllib.parse.quote(self.config.client_id, safe='')}:"
            f"{urllib.parse.quote(self.config.client_secret, safe='')}".encode()).decode()
        tokens = _read_json(urllib.request.Request(
            self.config.token_endpoint, data=form, method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "Accept": "application/json", "Authorization": f"Basic {basic}"}))
        claims = self.validate_id_token(tokens.get("id_token"), pending.nonce, pending.max_age)
        now = time.monotonic()
        session = Session(
            session_id=secrets.token_urlsafe(32), csrf=secrets.token_urlsafe(32),
            issuer=claims["iss"], subject=claims["sub"],
            name=str(claims.get("name") or claims.get("preferred_username") or "")[:200],
            email=str(claims.get("email") or "")[:200],
            auth_time=int(claims.get("auth_time") or time.time()), created=now, seen=now)
        with self._lock:
            if previous is not None:
                if (claims["iss"], claims["sub"]) != (previous.issuer, previous.subject):
                    raise OidcError("the sign-in was for a different account, so nothing was approved")
                if session.auth_time <= previous.auth_time:
                    # A provider that ignored prompt=login reports the earlier
                    # sign-in; that is not a fresh authentication.
                    raise OidcError("the identity provider did not ask you to sign in again, "
                                    "so nothing was approved")
                # The fresh sign-in replaces the session that asked for it.
                self._sessions.pop(previous.session_id, None)
                session.reauth[pending.reauth["digest"]] = now
            self._expire(now)
            if len(self._sessions) >= MAX_SESSIONS:
                raise OidcError("too many sessions are open; try again shortly")
            self._sessions[session.session_id] = session
        return session, pending.return_to

    # -- re-authentication grants ------------------------------------------ #
    def has_reauth(self, session_id: str | None, digest: str) -> bool:
        """Whether the session holds an unexpired, unused grant for ``digest``."""
        with self._lock:
            return self._fresh_grant(session_id, digest, time.monotonic(), consume=False)

    def consume_reauth(self, session_id: str | None, digest: str) -> bool:
        """Spend the grant for ``digest``. A grant works for one decision only."""
        with self._lock:
            return self._fresh_grant(session_id, digest, time.monotonic(), consume=True)

    def _fresh_grant(self, session_id: str | None, digest: str, now: float, *, consume: bool) -> bool:
        session = self._sessions.get(session_id or "")
        if session is None:
            return False
        issued = session.reauth.get(digest)
        if issued is None:
            return False
        if now - issued > REAUTH_TTL_S:
            del session.reauth[digest]
            return False
        if consume:
            del session.reauth[digest]
        return True

    def validate_id_token(self, token: Any, nonce: str, max_age: int | None = None) -> dict[str, Any]:
        if not isinstance(token, str) or token.count(".") != 2:
            raise OidcError("the identity provider returned no ID token")
        try:
            payload = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        except (ValueError, TypeError):
            raise OidcError("the ID token could not be read") from None
        if not isinstance(claims, dict):
            raise OidcError("the ID token could not be read")
        now = time.time()
        audience = claims.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if claims.get("iss") != self.config.issuer:
            raise OidcError("the ID token is from a different issuer")
        if self.config.client_id not in audiences:
            raise OidcError("the ID token is for a different client")
        if ((len(audiences) > 1 or "azp" in claims)
                and claims.get("azp") != self.config.client_id):
            raise OidcError("the ID token's authorized party is not this client")
        if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now - CLOCK_SKEW_S:
            raise OidcError("the ID token has expired")
        if not isinstance(claims.get("iat"), (int, float)) or claims["iat"] > now + CLOCK_SKEW_S:
            raise OidcError("the ID token was issued in the future")
        if not isinstance(nonce, str) or claims.get("nonce") != nonce:
            raise OidcError("the ID token does not match this sign-in")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
            raise OidcError("the ID token has no subject")
        if max_age is not None:
            auth_time = claims.get("auth_time")
            if not isinstance(auth_time, (int, float)) or auth_time < now - max_age - CLOCK_SKEW_S:
                raise OidcError("the identity provider did not ask you to sign in again")
        return claims

    # -- security key challenges ------------------------------------------- #
    def begin_webauthn(self, session_id: str | None, purpose: str, digest: str | None, nonce: bytes) -> None:
        """Issue the session's one pending challenge. A newer one replaces an older one."""
        with self._lock:
            self._webauthn[session_id or ""] = WebAuthnPending(purpose, digest, nonce, time.monotonic())

    def take_webauthn(self, session_id: str | None) -> WebAuthnPending | None:
        """Spend the session's pending challenge. Single use, whatever the check that follows says."""
        with self._lock:
            pending = self._webauthn.pop(session_id or "", None)
        if pending is None or time.monotonic() - pending.created > WEBAUTHN_TTL_S:
            return None
        return pending

    # -- sessions ---------------------------------------------------------- #
    def _expire(self, now: float) -> None:
        for key in [k for k, s in self._sessions.items()
                    if now - s.seen > SESSION_IDLE_S or now - s.created > SESSION_MAX_S]:
            del self._sessions[key]
            self._webauthn.pop(key, None)

    def session(self, session_id: str | None) -> Session | None:
        if not session_id:
            return None
        now = time.monotonic()
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if now - session.seen > SESSION_IDLE_S or now - session.created > SESSION_MAX_S:
                del self._sessions[session_id]
                return None
            session.seen = now
            return session

    def end(self, session_id: str | None) -> None:
        with self._lock:
            self._sessions.pop(session_id or "", None)
            self._webauthn.pop(session_id or "", None)

    def logout_url(self, post_logout: str) -> str | None:
        if not self.config.end_session_endpoint:
            return None
        return self.config.end_session_endpoint + "?" + urllib.parse.urlencode({
            "client_id": self.config.client_id, "post_logout_redirect_uri": post_logout})


__all__ = ["OidcClient", "OidcConfig", "OidcError", "Session"]


def keep_discovering(config: OidcConfig, *, stop: threading.Event, log: Any = None,
                     first_delay: float = 5.0, max_delay: float = 300.0) -> threading.Thread:
    """Retry discovery in a daemon thread until it succeeds or ``stop`` is set.

    Only an unreachable provider is retried. A configuration problem
    (another issuer, endpoints on another host, no PKCE) stops the retries
    and is logged, and sign-in stays unavailable: nothing falls back to a
    weaker mode.
    """

    def run() -> None:
        delay = first_delay
        while not stop.wait(delay):
            try:
                config.discover()
            except OidcUnavailable as exc:
                if log is not None:
                    log.warning("OpenID Connect discovery failed, retrying in %.0f s: %s", delay, exc)
                delay = min(max_delay, delay * 2)
                continue
            except OidcError as exc:
                if log is not None:
                    log.error("OpenID Connect discovery failed; sign-in stays unavailable: %s", exc)
                return
            if log is not None:
                log.warning("OpenID Connect discovery succeeded; sign-in is available")
            return

    thread = threading.Thread(target=run, name="ozagia-oidc-discovery", daemon=True)
    thread.start()
    return thread
