"""Concrete HTTP client for the host-owned outcomes effect boundary.

The task process sends an opaque, one-shot grant capability and one proposed
file edit. It never receives or sends Dev Manager credentials or grant scope.
"""

from __future__ import annotations

from collections.abc import Mapping
import json
import os
import re
import base64
import hashlib
from datetime import datetime, timezone
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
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


class HostBindingHttpResolver:
    """Fetch a host-owned binding for one selected task and attempt."""

    def __init__(self, base_url: str, *, task_id: str, attempt_id: str,
                 operator_token: str, verification_key: bytes,
                 timeout: float = 10.0, opener=None):
        if (not isinstance(task_id, str) or not task_id
                or not isinstance(attempt_id, str) or not attempt_id):
            raise AdapterConfigurationError("host binding selection is invalid")
        if not isinstance(operator_token, str) or not operator_token.strip():
            raise AdapterConfigurationError("host operator token is required")
        if not isinstance(verification_key, bytes) or len(verification_key) != 32:
            raise AdapterConfigurationError("host binding verification key is invalid")
        try:
            parsed = urlsplit(base_url.strip())
            host = parsed.hostname
            _ = parsed.port
        except (AttributeError, ValueError):
            raise AdapterConfigurationError("host outcomes URL is invalid") from None
        if (parsed.scheme not in {"http", "https"} or not host
                or (parsed.scheme != "https"
                    and host not in {"localhost", "127.0.0.1", "::1"})
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment
                or not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
                or not 0 < timeout <= 60):
            raise AdapterConfigurationError("host outcomes URL or timeout is invalid")
        self.base_url = urlunsplit((parsed.scheme, parsed.netloc,
                                    parsed.path.rstrip("/"), "", ""))
        self.task_id = task_id
        self.attempt_id = attempt_id
        self.operator_token = operator_token.strip()
        self.verification_key = verification_key
        self.verification_key_id = hashlib.sha256(verification_key).hexdigest()
        self.timeout = float(timeout)
        self._opener = opener or build_opener(_NoRedirect())

    def resolve_verified(self, intent_id: str) -> tuple[Mapping[str, object], Mapping[str, object]]:
        query = urlencode({"intent_id": intent_id, "task_id": self.task_id,
                           "attempt_id": self.attempt_id})
        request = Request(
            self.base_url + "/api/outcomes-host/resolve-binding?" + query,
            headers={"Accept": "application/json",
                     "Authorization": f"Bearer {self.operator_token}"})
        try:
            response = self._opener.open(request, timeout=self.timeout)
            with response:
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except Exception:
            raise BindingError("host binding response is unavailable") from None
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise BindingError("host binding response is unavailable")
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BindingError("host binding response is invalid") from None
        if not isinstance(value, Mapping):
            raise BindingError("host binding response is invalid")
        if (value.get("signature_algorithm") != "Ed25519"
                or not isinstance(value.get("signature"), str)
                or not isinstance(value.get("binding"), Mapping)
                or value.get("schema") != "ozagia.outcomes.dev_manager_binding.v1"
                or not isinstance(value.get("intent_id"), str)
                or not isinstance(value.get("issued_at"), str)
                or not isinstance(value.get("expires_at"), str)):
            raise BindingError("host binding response is unauthenticated")
        if value.get("intent_id") != intent_id:
            raise BindingError("host binding response is for another intent")
        signed = dict(value)
        encoded = signed.pop("signature")
        try:
            if (not re.fullmatch(r"[A-Za-z0-9_-]+", encoded)
                    or len(encoded) % 4 == 1):
                raise ValueError
            signature = base64.urlsafe_b64decode(
                encoded + "=" * (-len(encoded) % 4))
            if base64.urlsafe_b64encode(signature).decode().rstrip("=") != encoded:
                raise ValueError
            Ed25519PublicKey.from_public_bytes(self.verification_key).verify(
                signature, json.dumps(signed, sort_keys=True,
                                     separators=(",", ":"), ensure_ascii=True).encode())
        except (InvalidSignature, ValueError, TypeError):
            raise BindingError("host binding response signature is invalid") from None
        try:
            issued = datetime.fromisoformat(value["issued_at"])
            expires = datetime.fromisoformat(value["expires_at"])
            now = datetime.now(timezone.utc)
            if (issued.tzinfo is None or expires.tzinfo is None
                    or issued > now or expires <= now
                    or (now - issued).total_seconds() > 120
                    or (expires - now).total_seconds() > 120
                    or value["binding"].get("intent", {}).get("intent_id")
                    != value["intent_id"]):
                raise ValueError
        except (TypeError, ValueError, KeyError):
            raise BindingError("host binding response timestamps are invalid") from None
        return value["binding"], dict(value)

    def __call__(self, intent_id: str) -> Mapping[str, object]:
        binding, _envelope = self.resolve_verified(intent_id)
        return binding


class HostEffectHttpClient:
    """Call the host capability endpoint using stdlib TLS-verified HTTP."""

    def __init__(self, base_url: str, *, timeout: float = 10.0,
                 opener=None):
        if not isinstance(base_url, str) or not base_url.strip():
            raise AdapterConfigurationError("host outcomes URL is required")
        try:
            parsed = urlsplit(base_url.strip())
            host = parsed.hostname
            parsed.port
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
                                    "intent_revision_hash", "expected_base",
                                    "new_text", "action_digest", "grant_epoch"}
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
        # Host effect refusals use a dedicated typed body. Generic 409 detail
        # responses can arise after a claim/write and are therefore uncertain.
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
        return fastapi_validation_refusal or versioned_refusal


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
