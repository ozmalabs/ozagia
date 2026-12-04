from __future__ import annotations

import json
from email.message import Message
from pathlib import Path

import pytest

from ozagia import outcomes_cli
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.outcomes import calendar_url_source


def _event(uid: str) -> bytes:
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
        f"UID:{uid}\r\nSEQUENCE:1\r\nDTSTART:20270101T000000Z\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode()


class _Response:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.closed = False
        self.headers = Message()
        self.headers["Content-Type"] = "text/calendar"

    def geturl(self) -> str:
        return "https://calendar.example/feed.ics"

    def read(self, limit: int) -> bytes:
        return self.body[:limit]

    def close(self) -> None:
        self.closed = True


class _Opener:
    def __init__(self, response: _Response) -> None:
        self.response = response

    def open(self, request, *, timeout: int):
        assert request.method == "GET"
        assert timeout == 10
        return self.response


def _setup(tmp_path: Path) -> tuple[Path, str, Path]:
    root = tmp_path / "calendar-url-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Inspect a public calendar feed", intent_id="calendar-url-cli-intent")
    routes = tmp_path / "routes.json"
    routes.write_text("{}", encoding="utf-8")
    return root, intent["intent_id"], routes


def _common(root: Path, intent_id: str, routes: Path) -> list[str]:
    return [
        "calendar-notify-supervise-local", "--intent", intent_id,
        "--source-id", "public-calendar", "--routes-file", str(routes),
        "--base-url", "http://127.0.0.1:1", "--root", str(root), "--json",
    ]


def test_cli_accepts_allowlisted_https_feed_without_leaking_url(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, intent_id, routes = _setup(tmp_path)
    response = _Response(_event("public-event-uid"))
    monkeypatch.setattr(
        calendar_url_source, "build_opener",
        lambda handler: _Opener(response))
    argv = _common(root, intent_id, routes) + [
        "--ics-url", "https://calendar.example/feed.ics",
        "--allowed-calendar-host", "calendar.example",
    ]

    assert outcomes_cli.main(argv) == 0
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert payload["import"]["duplicate"] is False
    assert payload["import"]["event_count"] == 1
    assert "https://calendar.example" not in output
    assert "calendar.example" not in output
    assert response.closed

    reopened = OutcomeStore(root)
    journal = reopened.journal.read_bytes()
    assert b"calendar.example" not in journal
    assert b"public-event-uid" not in journal
    assert len(reopened.inspect(intent_id)["attempts"]) == 0
    assert len(reopened.inspect(intent_id)["effects"]) == 0


def test_cli_requires_exact_host_allowlist_and_refuses_secret_url(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, intent_id, routes = _setup(tmp_path)
    opened = False

    def build_opener(handler):
        nonlocal opened
        opened = True
        return _Opener(_Response(_event("public-event-uid")))

    monkeypatch.setattr(calendar_url_source, "build_opener", build_opener)
    missing_allowlist = _common(root, intent_id, routes) + [
        "--ics-url", "https://calendar.example/feed.ics",
    ]
    assert outcomes_cli.main(missing_allowlist) == 2
    error = capsys.readouterr().err
    assert "--allowed-calendar-host is required" in error
    assert not opened

    wrong_allowlist = _common(root, intent_id, routes) + [
        "--ics-url", "https://calendar.example/feed.ics",
        "--allowed-calendar-host", "elsewhere.example",
    ]
    assert outcomes_cli.main(wrong_allowlist) == 2
    error = capsys.readouterr().err
    assert "calendar URL host is not allowlisted" in error
    assert "calendar.example" not in error
    assert not opened

    secret_url = _common(root, intent_id, routes) + [
        "--ics-url", "https://calendar.example/feed.ics?token=private-value",
        "--allowed-calendar-host", "calendar.example",
    ]
    assert outcomes_cli.main(secret_url) == 2
    error = capsys.readouterr().err
    assert "HTTPS without credentials, query, or fragment" in error
    assert "private-value" not in error
    assert not opened


def test_cli_file_source_remains_supported(tmp_path: Path, capsys) -> None:
    root, intent_id, routes = _setup(tmp_path)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_event("local-event-uid"))
    argv = _common(root, intent_id, routes) + ["--ics-file", str(source)]

    assert outcomes_cli.main(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["import"]["event_count"] == 1
    assert payload["import"]["duplicate"] is False


def test_cli_rejects_allowlist_with_file_source(tmp_path: Path, capsys) -> None:
    root, intent_id, routes = _setup(tmp_path)
    source = tmp_path / "calendar.ics"
    source.write_bytes(_event("local-event-uid"))
    argv = _common(root, intent_id, routes) + [
        "--ics-file", str(source), "--allowed-calendar-host", "calendar.example",
    ]

    assert outcomes_cli.main(argv) == 2
    assert "--allowed-calendar-host requires --ics-url" in capsys.readouterr().err
