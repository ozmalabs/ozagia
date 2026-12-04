from __future__ import annotations

from email.message import Message
from pathlib import Path

import pytest

from ozagia.core.outcomes.calendar_events import project_occurrences
from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.outcomes import calendar_url_source
from ozagia.integrations.outcomes.calendar_url_source import (
    HTTPSICSCalendarSource,
    _NoRedirect,
)


def _event(uid: str, dtstart: str, sequence: int) -> bytes:
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
        f"UID:{uid}\r\nSEQUENCE:{sequence}\r\n"
        f"DTSTART:{dtstart}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode()


class _Response:
    def __init__(self, body: bytes, *, content_type: str = "text/calendar",
                 url: str = "https://calendar.example/feed.ics") -> None:
        self.body = body
        self.url = url
        self.closed = False
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def geturl(self) -> str:
        return self.url

    def read(self, limit: int) -> bytes:
        return self.body[:limit]

    def close(self) -> None:
        self.closed = True


class _Opener:
    def __init__(self, response: _Response) -> None:
        self.response = response

    def open(self, request, *, timeout: int):
        assert request.method == "GET"
        assert request.get_header("Accept") == "text/calendar"
        assert timeout == 10
        return self.response


def _source() -> HTTPSICSCalendarSource:
    return HTTPSICSCalendarSource(
        "https://calendar.example/feed.ics", source_id="public-feed",
        allowed_hosts=("calendar.example",), default_tzid="UTC")


def test_https_source_imports_snapshot_once_and_reopens_canonical_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Inspect a public calendar feed", intent_id="intent-public-calendar")
    response = _Response(_event("public-uid", "20270101T000000Z", 1))
    monkeypatch.setattr(
        calendar_url_source, "build_opener",
        lambda handler: _Opener(response))
    source = _source()

    first = source.poll(store, intent["intent_id"])
    after_first = store.journal.read_bytes()
    second = source.poll(store, intent["intent_id"])
    reopened = OutcomeStore(root)

    assert first["duplicate"] is False
    assert second["duplicate"] is True
    assert response.closed
    assert len(project_occurrences(reopened, intent["intent_id"])) == 1
    assert reopened.journal.read_bytes() == after_first
    assert b"public-uid" not in reopened.journal.read_bytes()
    assert b"calendar.example" not in reopened.journal.read_bytes()


@pytest.mark.parametrize("url", [
    "http://calendar.example/feed.ics",
    "https://user:pass@calendar.example/feed.ics",
    "https://calendar.example/feed.ics?token=secret",
    "https://calendar.example/feed.ics#fragment",
    "https://other.example/feed.ics",
])
def test_https_source_rejects_unsafe_url_before_network(url: str) -> None:
    with pytest.raises(OutcomeValidationError):
        HTTPSICSCalendarSource(
            url, source_id="public-feed",
            allowed_hosts=("calendar.example",))


def test_https_source_rejects_redirects_and_bad_response_before_append(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Inspect a public calendar feed", intent_id="intent-public-calendar")
    before = store.journal.read_bytes()
    redirected = _Response(
        _event("uid", "20270101T000000Z", 1),
        url="https://127.0.0.1/private.ics")
    monkeypatch.setattr(
        calendar_url_source, "build_opener",
        lambda handler: _Opener(redirected))
    with pytest.raises(OutcomeValidationError, match="origin changed"):
        _source().poll(store, intent["intent_id"])
    assert store.journal.read_bytes() == before

    handler = _NoRedirect()
    request = calendar_url_source.Request(
        "https://calendar.example/feed.ics")
    with pytest.raises(OutcomeValidationError, match="redirects"):
        handler.redirect_request(
            request, None, 302, "Found", {},
            "https://evil.example/feed.ics")

    bad_type = _Response(
        _event("uid", "20270101T000000Z", 1), content_type="text/html")
    monkeypatch.setattr(
        calendar_url_source, "build_opener",
        lambda handler: _Opener(bad_type))
    with pytest.raises(OutcomeValidationError, match="content type"):
        _source().poll(store, intent["intent_id"])
    assert store.journal.read_bytes() == before


def test_https_source_rejects_oversize_before_append(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Inspect a public calendar feed", intent_id="intent-public-calendar")
    before = store.journal.read_bytes()
    response = _Response(b"BEGIN:VCALENDAR" + b"x" * 100 + b"END:VCALENDAR")
    monkeypatch.setattr(
        calendar_url_source, "build_opener",
        lambda handler: _Opener(response))
    source = HTTPSICSCalendarSource(
        "https://calendar.example/feed.ics", source_id="large-feed",
        allowed_hosts=("calendar.example",), max_bytes=64)
    with pytest.raises(OutcomeValidationError, match="byte limit"):
        source.poll(store, intent["intent_id"])
    assert store.journal.read_bytes() == before
