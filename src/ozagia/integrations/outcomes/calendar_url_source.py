"""Bounded, read-only HTTPS iCalendar feed source.

This adapter fetches one public calendar snapshot and imports it through the
canonical outcomes journal. It deliberately has no credentials, redirects,
write operations or persistent side cache.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from typing import Any

from ...core.outcomes.calendar_events import POLICIES
from ...core.outcomes.errors import OutcomeValidationError
from ...core.outcomes.store import OutcomeStore
from .calendar_ics import (
    MAX_ICS_BYTES, MAX_ICS_EVENTS, import_ics_calendar_bytes,
)

_DEFAULT_TIMEOUT_SECONDS = 10


def _validate_public_url(url: str, allowed_hosts: tuple[str, ...]) -> str:
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise OutcomeValidationError("calendar URL must be bounded text")
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise OutcomeValidationError("calendar URL is invalid") from None
    if (parsed.scheme.lower() != "https" or hostname is None
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or port not in {None, 443}):
        raise OutcomeValidationError(
            "calendar URL must be HTTPS without credentials, query, or fragment")
    host = hostname.lower().rstrip(".")
    if host not in allowed_hosts:
        raise OutcomeValidationError("calendar URL host is not allowlisted")
    return host


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Request, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        raise OutcomeValidationError("calendar URL redirects are not allowed")


@dataclass(frozen=True)
class HTTPSICSCalendarSource:
    """Read one allowlisted HTTPS ICS snapshot into ``OutcomeStore``."""

    url: str
    source_id: str
    allowed_hosts: tuple[str, ...]
    policy: str = "inspect"
    default_tzid: str = "UTC"
    actor: str = "calendar_https_source"
    timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS
    max_bytes: int = MAX_ICS_BYTES
    max_events: int = MAX_ICS_EVENTS

    def __init__(self, url: str, *, source_id: str,
                 allowed_hosts: tuple[str, ...], policy: str = "inspect",
                 default_tzid: str = "UTC",
                 actor: str = "calendar_https_source",
                 timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS,
                 max_bytes: int = MAX_ICS_BYTES,
                 max_events: int = MAX_ICS_EVENTS) -> None:
        if (not isinstance(allowed_hosts, tuple) or not allowed_hosts
                or len(allowed_hosts) > 16):
            raise OutcomeValidationError(
                "allowed_hosts must be a non-empty tuple of exact host names")
        normalized_hosts: list[str] = []
        for host in allowed_hosts:
            if (not isinstance(host, str) or not host
                    or host != host.strip() or "/" in host or ":" in host):
                raise OutcomeValidationError("allowed_hosts contains an invalid host")
            normalized = host.lower().rstrip(".")
            if normalized in normalized_hosts:
                raise OutcomeValidationError("allowed_hosts contains a duplicate host")
            normalized_hosts.append(normalized)
        url_value = str(url)
        _validate_public_url(url_value, tuple(normalized_hosts))
        if policy not in POLICIES:
            raise OutcomeValidationError("policy must be inspect, notify or proceed")
        if (isinstance(timeout_seconds, bool)
                or not isinstance(timeout_seconds, int)
                or not 1 <= timeout_seconds <= 30):
            raise OutcomeValidationError("timeout_seconds must be from 1 to 30")
        if (isinstance(max_bytes, bool) or not isinstance(max_bytes, int)
                or not 1 <= max_bytes <= MAX_ICS_BYTES):
            raise OutcomeValidationError(
                f"max_bytes must be an integer from 1 to {MAX_ICS_BYTES}")
        if (isinstance(max_events, bool) or not isinstance(max_events, int)
                or not 1 <= max_events <= MAX_ICS_EVENTS):
            raise OutcomeValidationError(
                f"max_events must be an integer from 1 to {MAX_ICS_EVENTS}")
        object.__setattr__(self, "url", url_value)
        object.__setattr__(self, "source_id", source_id)
        object.__setattr__(self, "allowed_hosts", tuple(normalized_hosts))
        object.__setattr__(self, "policy", policy)
        object.__setattr__(self, "default_tzid", default_tzid)
        object.__setattr__(self, "actor", actor)
        object.__setattr__(self, "timeout_seconds", timeout_seconds)
        object.__setattr__(self, "max_bytes", max_bytes)
        object.__setattr__(self, "max_events", max_events)

    def _fetch(self) -> bytes:
        expected_host = _validate_public_url(self.url, self.allowed_hosts)
        request = Request(
            self.url,
            headers={"Accept": "text/calendar", "User-Agent": "ozagia-calendar/1.0"},
            method="GET",
        )
        try:
            response = build_opener(_NoRedirect()).open(
                request, timeout=self.timeout_seconds)
        except OutcomeValidationError:
            raise
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise OutcomeValidationError(
                f"calendar HTTPS fetch failed: {type(exc).__name__}") from None
        try:
            final = urlsplit(response.geturl())
            if (final.scheme.lower() != "https"
                    or final.hostname is None
                    or final.hostname.lower().rstrip(".") != expected_host):
                raise OutcomeValidationError(
                    "calendar response origin changed")
            content_type = response.headers.get_content_type().lower()
            if content_type not in {"text/calendar", "application/octet-stream"}:
                raise OutcomeValidationError(
                    "calendar response has an unsupported content type")
            raw = response.read(self.max_bytes + 1)
        finally:
            response.close()
        if len(raw) > self.max_bytes:
            raise OutcomeValidationError(
                f"calendar response exceeds configured {self.max_bytes} byte limit")
        if (not raw.startswith(b"BEGIN:VCALENDAR")
                or not raw.rstrip().endswith(b"END:VCALENDAR")):
            raise OutcomeValidationError(
                "calendar response is not one complete VCALENDAR")
        return raw

    def poll(self, store: OutcomeStore, intent_id: str) -> dict[str, Any]:
        """Fetch one snapshot and journal its import idempotently."""
        raw = self._fetch()
        return import_ics_calendar_bytes(
            store, intent_id, raw, source_id=self.source_id,
            policy=self.policy, default_tzid=self.default_tzid,
            actor=self.actor, max_bytes=self.max_bytes,
            max_events=self.max_events)


__all__ = ["HTTPSICSCalendarSource"]
