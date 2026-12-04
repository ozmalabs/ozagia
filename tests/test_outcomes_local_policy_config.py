from __future__ import annotations

import json
import io
import os
import sys

import pytest

from ozagia import outcomes_cli
from ozagia.core.outcomes import OutcomeStore
from ozagia.integrations.outcomes.local_policy import (
    load_local_outcomes_policy,
)


class _TTYInput(io.StringIO):
    def isatty(self):
        return True


class _TTYOutput(io.StringIO):
    def __init__(self, wrapped=None):
        super().__init__()
        self.wrapped = wrapped if wrapped is not None else sys.stderr

    def isatty(self):
        return True

    def write(self, value):
        self.wrapped.write(value)
        return len(value)

    def flush(self):
        self.wrapped.flush()


def test_local_outcomes_policy_defaults_and_independent_limits(tmp_path):
    root = tmp_path / "policy"
    root.mkdir()
    defaults = load_local_outcomes_policy(str(root))
    assert defaults.allowed_local_respondents is None
    assert defaults.calendar_max_bytes == 1_048_576
    assert defaults.calendar_max_events == 500
    assert defaults.notification_max_title_bytes == 256
    assert defaults.notification_max_message_bytes == 4096

    (root / ".ozagia.toml").write_text(
        "[outcomes]\ncalendar_max_bytes = 512\n", encoding="utf-8")
    bytes_only = load_local_outcomes_policy(str(root))
    assert bytes_only.calendar_max_bytes == 512
    assert bytes_only.calendar_max_events == defaults.calendar_max_events
    assert (bytes_only.notification_max_message_bytes
            == defaults.notification_max_message_bytes)

    (root / ".ozagia.toml").write_text(
        "[outcomes]\nnotification_max_message_bytes = 1024\n",
        encoding="utf-8")
    message_only = load_local_outcomes_policy(str(root))
    assert message_only.notification_max_message_bytes == 1024
    assert message_only.calendar_max_bytes == defaults.calendar_max_bytes
    assert message_only.calendar_max_events == defaults.calendar_max_events


@pytest.mark.parametrize("body", [
    "[outcomes]\nunknown = true\n",
    "[outcomes]\ncalendar_max_bytes = 1048577\n",
    "[outcomes]\ncalendar_max_events = true\n",
    "[outcomes]\nallowed_local_respondents = ['not-a-uid']\n",
    "[outcomes\n",
])
def test_invalid_policy_refuses_before_state_initialization(
        tmp_path, capsys, body):
    root = tmp_path / "invalid-policy"
    root.mkdir()
    (root / ".ozagia.toml").write_text(body, encoding="utf-8")
    exit_code = outcomes_cli.main([
        "calendar-import", "--intent", "missing", "--ics-file", "missing.ics",
        "--source-id", "calendar", "--root", str(root), "--json",
    ])
    assert exit_code == 2
    assert "outcomes" in capsys.readouterr().err
    assert not (root / ".ozagia").exists()


def test_calendar_event_limit_refuses_before_journal_append(
        tmp_path, capsys):
    root = tmp_path / "calendar-events"
    root.mkdir()
    (root / ".ozagia.toml").write_text(
        "[outcomes]\ncalendar_max_events = 1\n", encoding="utf-8")
    store = OutcomeStore(root)
    store.submit_intent("Import bounded calendar", intent_id="calendar-limit")
    calendar = tmp_path / "two-events.ics"
    calendar.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nUID:a\r\nDTSTART:20270101T000000Z\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:b\r\nDTSTART:20270102T000000Z\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n", encoding="utf-8")
    before = store.journal.read_bytes()
    assert outcomes_cli.main([
        "calendar-import", "--intent", "calendar-limit",
        "--ics-file", str(calendar), "--source-id", "calendar",
        "--root", str(root), "--json",
    ]) == 2
    assert "exceeds configured 1 VEVENT limit" in capsys.readouterr().err
    assert store.journal.read_bytes() == before


def test_calendar_byte_limit_refuses_before_journal_append(tmp_path, capsys):
    root = tmp_path / "calendar-bytes"
    root.mkdir()
    (root / ".ozagia.toml").write_text(
        "[outcomes]\ncalendar_max_bytes = 8\n", encoding="utf-8")
    store = OutcomeStore(root)
    store.submit_intent("Import bounded calendar", intent_id="calendar-bytes")
    calendar = tmp_path / "large-calendar.ics"
    calendar.write_bytes(b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
    before = store.journal.read_bytes()
    assert outcomes_cli.main([
        "calendar-import", "--intent", "calendar-bytes",
        "--ics-file", str(calendar), "--source-id", "calendar",
        "--root", str(root), "--json",
    ]) == 2
    assert "configured 8 byte limit" in capsys.readouterr().err
    assert store.journal.read_bytes() == before


@pytest.mark.parametrize(("setting", "option", "value", "expected"), [
    ("notification_max_title_bytes", "--title", "long title",
     "notification title exceeds"),
    ("notification_max_message_bytes", "--message-file", None,
     "calendar notification message file exceeds"),
])
def test_notification_limits_refuse_before_notifier_or_journal(
        tmp_path, capsys, monkeypatch, setting, option, value, expected):
    root = tmp_path / f"notify-{setting}"
    root.mkdir()
    limit = 1
    (root / ".ozagia.toml").write_text(
        f"[outcomes]\n{setting} = {limit}\n", encoding="utf-8")
    store = OutcomeStore(root)
    store.submit_intent("Bound notification", intent_id="notify-limit")
    message_file = tmp_path / f"{setting}.txt"
    message_file.write_text("message", encoding="utf-8")
    monkeypatch.setattr(
        outcomes_cli, "LocalNtfyNotifier",
        lambda *_args, **_kwargs: pytest.fail("notifier must not be created"))
    command = [
        "calendar-notify-local", "--intent", "notify-limit",
        "--occurrence-id", "occurrence", "--schedule-revision", "1",
        "--base-url", "http://127.0.0.1:8123", "--topic", "local",
        "--title", value if value is not None else "t",
        "--message-file", str(message_file), "--root", str(root), "--json",
    ]
    before = store.journal.read_bytes()
    assert outcomes_cli.main(command) == 2
    assert expected in capsys.readouterr().err
    assert store.journal.read_bytes() == before


def test_project_uid_allowlist_independently_refuses_consultation_response(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "respondent-policy"
    root.mkdir()
    current = f"local-tty-uid:{os.getuid()}"
    other = f"local-tty-uid:{os.getuid() + 1}"
    (root / ".ozagia.toml").write_text(
        f"[outcomes]\nallowed_local_respondents = ['{other}']\n",
        encoding="utf-8")
    store = OutcomeStore(root)
    store.submit_intent("Review", intent_id="identity-check")
    store.add_work("identity-check", "Consult", work_id="consult")
    from ozagia.core.outcomes.workflow_contracts import (
        CONSULTATION_POLICY_SCHEMA, NODE_SCHEMA,
    )
    store.set_workflow_graph("identity-check", {
        "consult": {"schema": NODE_SCHEMA, "node_type": "consultation",
                    "consultation_policy_ref": "review-policy"},
    }, [])
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(json.dumps({
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "review-policy", "required_responses": 1,
        "outcomes": ["accept", "revise"],
    }), encoding="utf-8")
    command = [
        "consultation-respond", "--intent", "identity-check",
        "--work-id", "consult", "--policy-file", str(policy_file),
        "--response-id", "response", "--outcome", "accept",
        "--observed-at-ms", "1", "--root", str(root), "--json",
    ]
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(
        "RESPOND identity-check consult response accept\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr", _TTYOutput())
    before = store.journal.read_bytes()
    assert outcomes_cli.main(command) == 2
    assert "not an allowed consultation approver" in capsys.readouterr().err
    assert store.journal.read_bytes() == before

    (root / ".ozagia.toml").write_text(
        f"[outcomes]\nallowed_local_respondents = ['{current}']\n",
        encoding="utf-8")
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(
        "RESPOND identity-check consult response accept\n"))
    assert outcomes_cli.main(command) == 0
    capsys.readouterr()
    from ozagia.core.outcomes.consultations import project_consultation
    projection = project_consultation(store, "identity-check", "consult")
    assert projection["responses"][0]["respondent_ref"] == current
