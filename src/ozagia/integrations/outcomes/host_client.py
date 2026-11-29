"""Concrete HTTP client for the host-owned outcomes effect boundary.

The task process sends an opaque, one-shot grant capability and one proposed
file edit. It never receives or sends Dev Manager credentials or grant scope.
"""

from __future__ import annotations

from collections.abc import Mapping
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .dev_manager import (
    EFFECT_REQUEST_SCHEMA,
    HOST_EFFECT_MAX_BYTES,
    AdapterConfigurationError,
    BindingError,
    DevManagerOutcomesAdapter,
    HostEffectRefusedError,
)

_MAX_REQUEST_BYTES = 6_500_000
_MAX_RESPONSE_BYTES = 1_100_000


class _NoRedirect(HTTPRedirectHandler):
    """Do not forward an opaque grant capability to another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HostEffectHttpClient:
    """Call the host capability endpoint using stdlib TLS-verified HTTP."""

    def __init__(self, base_url: str, *, timeout: float = 10.0,
                 opener=None):
        if not isinstance(base_url, str) or not base_url.strip():
            raise AdapterConfigurationError("host outcomes URL is required")
        try:
            parsed = urlsplit(base_url.strip())
            host = parsed.hostname
            port = parsed.port
        except ValueError:
            raise AdapterConfigurationError("host outcomes URL is invalid") from None
        loopback = host in {"localhost", "127.0.0.1", "::1"}
        path_parts = [part for part in parsed.path.split("/") if part]
        if (parsed.scheme not in {"https", "http"} or not host
                or (parsed.scheme != "https" and not loopback)
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or "%" in parsed.path
                or any(part in {".", ".."} for part in path_parts)
                or not isinstance(timeout, (int, float))
                or isinstance(timeout, bool) or not 0 < timeout <= 60):
            raise AdapterConfigurationError("host outcomes URL or timeout is invalid")
        path = parsed.path.rstrip("/")
        self.base_url = urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
        self.timeout = float(timeout)
        # urllib's default HTTPS handler performs certificate verification.
        self._opener = opener or build_opener(_NoRedirect())

    def apply_effect(self, grant_id: str, request: Mapping[str, object]) -> Mapping[str, object]:
        if (not isinstance(grant_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", grant_id)
                or not isinstance(request, Mapping)
                or set(request) != {"schema", "intent_id", "attempt_id", "target",
                                    "expected_base", "new_text", "action_digest",
                                    "grant_epoch"}
                or request.get("schema") != EFFECT_REQUEST_SCHEMA):
            raise BindingError("host effect request is invalid")
        new_text = request.get("new_text")
        if not isinstance(new_text, str):
            raise BindingError("host effect text is invalid")
        try:
            new_text_size = len(new_text.encode("utf-8"))
        except UnicodeEncodeError:
            raise BindingError("host effect text is invalid") from None
        if new_text_size > HOST_EFFECT_MAX_BYTES:
            raise BindingError("host effect text exceeds the 1 MiB limit")
        try:
            body = json.dumps(dict(request), sort_keys=True, separators=(",", ":"),
                              ensure_ascii=True).encode("utf-8")
        except (TypeError, ValueError):
            raise BindingError("host effect request is invalid") from None
        if len(body) > _MAX_REQUEST_BYTES:
            raise BindingError("host effect request is too large")
        url = (self.base_url + "/api/outcomes-host/capabilities/"
               + quote(grant_id, safe="") + "/apply")
        http_request = Request(url, data=body, method="POST", headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        try:
            response = self._opener.open(http_request, timeout=self.timeout)
            with response:
                status = response.status
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            try:
                raw = exc.read(_MAX_RESPONSE_BYTES + 1)
            except Exception:
                raw = b""
            refusal = self._parse_refusal(exc.code, raw)
            if refusal:
                raise HostEffectRefusedError("host refused the effect grant") from None
            raise RuntimeError("host effect response is uncertain") from None
        except (URLError, TimeoutError, OSError):
            raise RuntimeError("host effect response is uncertain") from None
        if status != 200 or len(raw) > _MAX_RESPONSE_BYTES:
            raise RuntimeError("host effect response is uncertain")
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RuntimeError("host effect response is uncertain") from None
        if not isinstance(value, dict):
            raise RuntimeError("host effect response is uncertain")
        return value

    @staticmethod
    def _parse_refusal(status: int, raw: bytes) -> bool:
        """Only a typed pre-effect refusal is definitive; other errors are uncertain."""
        if status not in {400, 403, 404, 409, 422} or len(raw) > _MAX_RESPONSE_BYTES:
            return False
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return False
        # The current host route maps HostAuthorityError (definitive refusal)
        # to HTTP 409 with FastAPI's {"detail": ...} response. Uncertain
        # outcomes use 503 and must never be reclassified as a refusal. Keep
        # the versioned response form for future host implementations too.
        current_host_refusal = (status == 409 and isinstance(value, dict)
                                and set(value) == {"detail"}
                                and isinstance(value.get("detail"), str)
                                and bool(value["detail"]))
        # FastAPI request-model failures happen before the capability route
        # executes. Accept only its standard structured validation body, not
        # an arbitrary 422 response that might have been produced downstream.
        fastapi_validation_refusal = (
            status == 422 and isinstance(value, dict) and set(value) == {"detail"}
            and isinstance(value.get("detail"), list) and bool(value["detail"])
            and all(isinstance(item, dict) and isinstance(item.get("loc"), list)
                    and item["loc"] and item["loc"][0] == "body"
                    and isinstance(item.get("type"), str)
                    for item in value["detail"]))
        versioned_refusal = (isinstance(value, dict)
                             and value.get("schema") == "ozagia.outcomes.host_error.v1"
                             and value.get("state") == "refused"
                             and isinstance(value.get("code"), str)
                             and bool(value["code"]))
        return current_host_refusal or fastapi_validation_refusal or versioned_refusal


def compose_host_backed_adapter(store, *, base_url: str | None = None,
                                timeout: float = 10.0) -> DevManagerOutcomesAdapter:
    """Build an effect-only adapter from trusted process configuration.

    No credentials, signing keys, pins or resolver callbacks are accepted.
    The caller supplies the opaque capability explicitly to ``apply``.
    """
    configured_url = base_url or os.environ.get("OZAGIA_OUTCOMES_HOST_URL")
    if not configured_url:
        raise AdapterConfigurationError("OZAGIA_OUTCOMES_HOST_URL is required")
    return DevManagerOutcomesAdapter(
        store, effect_authority=HostEffectHttpClient(configured_url, timeout=timeout))
