"""Loopback-only ntfy sender for explicitly selected local notifications.

This adapter has no dispatch loop or journal access. Callers decide whether an
advisory notification is allowed, and the adapter refuses every non-loopback
origin so a local test cannot silently reach ntfy.sh or another host.
"""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import hashlib
import json
import math
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


_TOPIC_RE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_SEQUENCE_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_MAX_TITLE_CHARS = 256
_MAX_MESSAGE_CHARS = 4096
_MAX_RESPONSE_BYTES = 16 * 1024


class LocalNtfyError(RuntimeError):
    """A loopback ntfy request was refused or not acknowledged."""


@dataclass(frozen=True)
class NtfyReceipt:
    topic: str
    message_id: str
    published_at: int


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        return None


class LocalNtfyNotifier:
    """Send one notification to an explicit loopback-only ntfy topic.

    The service origin must use a literal loopback IP and an explicit port.
    Proxy environment variables are ignored and redirects are rejected.
    """

    def __init__(self, base_url: str, topic: str, *, timeout_s: float = 3.0,
                 cache_mode: str = "disabled"):
        if not isinstance(base_url, str):
            raise LocalNtfyError("base_url must be a loopback HTTP origin")
        try:
            parsed = urlsplit(base_url)
            address = ipaddress.ip_address(parsed.hostname or "")
            port = parsed.port
        except (ValueError, TypeError):
            raise LocalNtfyError(
                "base_url must contain a literal loopback IP and explicit port") from None
        if (parsed.scheme != "http" or not address.is_loopback or port is None
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment):
            raise LocalNtfyError(
                "base_url must be a plain loopback HTTP origin with an explicit port")
        if not isinstance(topic, str) or not _TOPIC_RE.fullmatch(topic):
            raise LocalNtfyError("topic must contain 1–64 letters, digits, '_' or '-'")
        if (isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float))
                or not math.isfinite(timeout_s) or not 0 < timeout_s <= 30):
            raise LocalNtfyError("timeout_s must be in (0, 30]")
        if cache_mode not in {"disabled", "server-default"}:
            raise LocalNtfyError(
                "cache_mode must be 'disabled' or 'server-default'")
        self._origin = urlunsplit(("http", parsed.netloc, "", "", ""))
        self.topic = topic
        self.timeout_s = float(timeout_s)
        self.cache_mode = cache_mode
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def send(self, title: str, message: str, *,
             sequence_id: str | None = None) -> NtfyReceipt:
        """Publish a single bounded message and return the local server receipt."""
        clean_title = _text(title, "title", _MAX_TITLE_CHARS, allow_newlines=False)
        clean_message = _text(message, "message", _MAX_MESSAGE_CHARS,
                              allow_newlines=True)
        if sequence_id is not None and (
                not isinstance(sequence_id, str)
                or not _SEQUENCE_ID_RE.fullmatch(sequence_id)):
            raise LocalNtfyError(
                "sequence_id must contain 1–64 letters, digits, '_' or '-'")
        query = urlencode({"title": clean_title})
        headers = {"Content-Type": "text/plain; charset=utf-8"}
        if sequence_id is not None:
            headers["X-Sequence-ID"] = sequence_id
        if self.cache_mode == "disabled":
            headers["Cache"] = "no"
        request = Request(
            f"{self._origin}/{self.topic}?{query}",
            data=clean_message.encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with self._opener.open(request, timeout=self.timeout_s) as response:
                if response.status < 200 or response.status >= 300:
                    raise LocalNtfyError(
                        f"local ntfy returned HTTP {response.status}")
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            raise LocalNtfyError(
                f"local ntfy returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError) as exc:
            raise LocalNtfyError(
                f"local ntfy request failed ({type(exc).__name__})") from None
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise LocalNtfyError("local ntfy receipt exceeded the response limit")
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise LocalNtfyError("local ntfy returned an invalid receipt") from None
        if (not isinstance(payload, dict)
                or payload.get("event") != "message"
                or payload.get("topic") != self.topic
                or not isinstance(payload.get("id"), str)
                or not payload["id"]
                or isinstance(payload.get("time"), bool)
                or not isinstance(payload.get("time"), int)):
            raise LocalNtfyError("local ntfy receipt does not match the request")
        return NtfyReceipt(self.topic, payload["id"], payload["time"])

    def lookup_cached_message(self, message_id: str, *,
                              expected_sequence_id: str,
                              expected_content_sha256: str) -> NtfyReceipt:
        """Verify an exact cached message on this loopback ntfy service.

        This is read-only and is used only to reconcile an already journaled
        uncertain publish. The supplied sequence ID binds the cache row to
        exactly one journal intent. Missing cache, disabled caching, or any
        ambiguous response raises; callers must leave the notification
        uncertain.
        The message text is inspected in memory and is not returned or stored.
        """
        message_id = _text(message_id, "message_id", 256,
                           allow_newlines=False)
        if (not isinstance(expected_sequence_id, str)
                or not _SEQUENCE_ID_RE.fullmatch(expected_sequence_id)):
            raise LocalNtfyError("expected_sequence_id is invalid")
        if (not isinstance(expected_content_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", expected_content_sha256)):
            raise LocalNtfyError("expected_content_sha256 must be a SHA-256 digest")
        query = urlencode({"poll": "1", "id": message_id})
        request = Request(
            f"{self._origin}/{self.topic}/json?{query}",
            headers={"Accept": "application/json"}, method="GET")
        try:
            with self._opener.open(request, timeout=self.timeout_s) as response:
                if response.status < 200 or response.status >= 300:
                    raise LocalNtfyError(
                        f"local ntfy returned HTTP {response.status}")
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            raise LocalNtfyError(
                f"local ntfy returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError) as exc:
            raise LocalNtfyError(
                f"local ntfy lookup failed ({type(exc).__name__})") from None
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise LocalNtfyError("local ntfy lookup exceeded the response limit")
        try:
            rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise LocalNtfyError("local ntfy returned invalid lookup data") from None
        if len(rows) != 1:
            raise LocalNtfyError("exact notification is not available in local ntfy cache")
        payload = rows[0]
        if (not isinstance(payload, dict)
                or payload.get("event") != "message"
                or payload.get("topic") != self.topic
                or payload.get("id") != message_id
                or payload.get("sequence_id") != expected_sequence_id
                or isinstance(payload.get("time"), bool)
                or not isinstance(payload.get("time"), int)):
            raise LocalNtfyError("local ntfy lookup did not match the exact message")
        title = payload.get("title", "")
        message = payload.get("message")
        if (not isinstance(title, str) or not isinstance(message, str)
                or len(title) > _MAX_TITLE_CHARS
                or len(message) > _MAX_MESSAGE_CHARS):
            raise LocalNtfyError("local ntfy lookup message fields are invalid")
        digest = hashlib.sha256(
            (title + "\0" + message).encode("utf-8")).hexdigest()
        if digest != expected_content_sha256:
            raise LocalNtfyError(
                "local ntfy message content does not match the journaled digest")
        return NtfyReceipt(self.topic, message_id, payload["time"])


def _text(value: str, label: str, maximum: int, *,
          allow_newlines: bool) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise LocalNtfyError(f"{label} must be nonempty and at most {maximum} characters")
    if any(ord(char) < 32 and not (
            allow_newlines and char in {"\n", "\r", "\t"})
            for char in value):
        raise LocalNtfyError(f"{label} contains unsupported control characters")
    return value


__all__ = ["LocalNtfyError", "LocalNtfyNotifier", "NtfyReceipt"]
