from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from threading import Thread
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


_UNIT_DIR = (Path(__file__).resolve().parents[1]
             / "examples" / "systemd" / "user")


def test_calendar_timer_is_inspect_only_and_periodic() -> None:
    service = (_UNIT_DIR / "ozagia-calendar-import@.service").read_text()
    timer = (_UNIT_DIR / "ozagia-calendar-import@.timer").read_text()

    assert "--policy=inspect" in service
    assert "PrivateNetwork=yes" in service
    assert "TimeoutStartSec=30s" in service
    assert "outcomes calendar-import" in service
    assert "outcomes calendar-due" not in service
    assert "OnCalendar=*:0/5" in timer
    assert "Persistent=true" in timer
    assert "ozagia-calendar-import@%i.service" in timer


def test_calendar_units_pass_systemd_analyze_when_available() -> None:
    analyzer = shutil.which("systemd-analyze")
    if analyzer is None:
        return
    result = subprocess.run(
        [analyzer, "verify",
         str(_UNIT_DIR / "ozagia-calendar-import@.service"),
         str(_UNIT_DIR / "ozagia-calendar-import@.timer"),
         str(_UNIT_DIR / "ozagia-advisory-timeout-scan@.service"),
         str(_UNIT_DIR / "ozagia-advisory-timeout-scan@.timer"),
         str(_UNIT_DIR / "ozagia-calendar-notify-supervise@.service"),
         str(_UNIT_DIR / "ozagia-calendar-notify-supervise@.timer")],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_advisory_timeout_timer_is_local_bounded_and_persistent() -> None:
    service = (_UNIT_DIR / "ozagia-advisory-timeout-scan@.service").read_text()
    timer = (_UNIT_DIR / "ozagia-advisory-timeout-scan@.timer").read_text()

    assert "outcomes advisory-timeout-scan" in service
    assert "--limit=100" in service
    assert "PrivateNetwork=yes" in service
    assert "NoNewPrivileges=yes" in service
    assert "Persistent=true" in timer
    assert "OnCalendar=*:0/5" in timer
    assert "ozagia-advisory-timeout-scan@%i.service" in timer


def test_calendar_notify_unit_stages_verifies_runs_and_uninstalls_in_temp_root(
        tmp_path) -> None:
    """Exercise the checked-in unit command without installing on this host."""
    instance = "integration-probe"
    config_root = tmp_path / "user-config"
    unit_root = config_root / "systemd" / "user"
    unit_root.mkdir(parents=True)
    service_name = "ozagia-calendar-notify-supervise@.service"
    timer_name = "ozagia-calendar-notify-supervise@.timer"
    for name in (service_name, timer_name):
        shutil.copy2(_UNIT_DIR / name, unit_root / name)
    service_text = (unit_root / service_name).read_text(encoding="utf-8")
    assert "--base-url=http://127.0.0.1:${OZAGIA_NTFY_PORT}" in service_text
    assert "IPAddressDeny=any" in service_text
    assert "IPAddressAllow=127.0.0.0/8" in service_text
    assert "IPAddressAllow=::1/128" in service_text

    ics_path = tmp_path / "calendar.ics"
    ics_path.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nUID:unit-event\r\nSEQUENCE:1\r\n"
        "DTSTART:19700101T000100Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
        encoding="utf-8")
    source_id = "systemd-unit-test"
    source_hash = hashlib.sha256(source_id.encode()).hexdigest()
    uid_hash = hashlib.sha256(b"unit-event").hexdigest()
    occurrence_id = "ics-" + hashlib.sha256(
        f"{source_hash}:{uid_hash}".encode()).hexdigest()[:48]
    project_root = tmp_path / "project"
    project_root.mkdir()
    from ozagia.core.outcomes.store import OutcomeStore

    store = OutcomeStore(project_root)
    intent_id = store.submit_intent(
        "Run the installed local notification unit",
        intent_id="intent-systemd-notify-test")["intent_id"]
    store.add_work(intent_id, "Review unit service", work_id="review")
    routes_path = tmp_path / "routes.json"
    routes_path.write_text(json.dumps({occurrence_id: {
        "work_id": "review", "topic": "unit_integration_test",
        "title": "Unit test", "message": "Local test notification.",
    }}), encoding="utf-8")
    instance_dir = config_root / "ozagia" / "calendar-notify"
    instance_dir.mkdir(parents=True)
    env_values = {
        "OZAGIA_BIN": str(Path(sys.executable).with_name("ozagia")),
        "OZAGIA_INTENT": intent_id,
        "OZAGIA_ICS_FILE": str(ics_path),
        "OZAGIA_SOURCE_ID": source_id,
        "OZAGIA_ROUTES_FILE": str(routes_path),
        "OZAGIA_DEFAULT_TIMEZONE": "UTC",
        "OZAGIA_LIMIT": "10",
        "OZAGIA_NTFY_PORT": "8123",
        "OZAGIA_ROOT": str(project_root),
        "OZAGIA_STATE_DIR": str(project_root / ".ozagia" / "outcomes"),
    }
    env_file = instance_dir / f"{instance}.env"
    env_file.write_text("".join(
        f"{key}={value}\n" for key, value in env_values.items()),
        encoding="utf-8")
    env_file.chmod(0o600)

    analyzer = shutil.which("systemd-analyze")
    if analyzer is not None:
        checked = subprocess.run(
            [analyzer, "verify", str(unit_root / service_name),
             str(unit_root / timer_name)],
            capture_output=True, text=True, check=False)
        assert checked.returncode == 0, checked.stderr

    # Model the timer enablement inside the disposable config root. Nothing is
    # copied to or enabled in the real user manager.
    wants = unit_root / "timers.target.wants"
    wants.mkdir()
    timer_link = wants / f"ozagia-calendar-notify-supervise@{instance}.timer"
    timer_link.symlink_to(f"../{timer_name}")
    assert timer_link.resolve() == (unit_root / timer_name).resolve()

    requests: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(self.rfile.read(
                int(self.headers.get("Content-Length", "0"))))
            body = json.dumps({
                "event": "message", "topic": "unit_integration_test",
                "id": "unit-receipt", "time": 123,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    # The shipped unit fixes the destination to 127.0.0.1. Use an ephemeral
    # local port and substitute only that port in this staged integration run.
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    env_values["OZAGIA_NTFY_PORT"] = str(server.server_port)
    env_file.write_text("".join(
        f"{key}={value}\n" for key, value in env_values.items()),
        encoding="utf-8")
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        service = (unit_root / service_name).read_text(encoding="utf-8")
        exec_start = next(line.removeprefix("ExecStart=")
                          for line in service.splitlines()
                          if line.startswith("ExecStart="))
        # Replace systemd's ${NAME} expansion with safe placeholders before
        # tokenizing; paths remain a single argument even if they contain spaces.
        placeholders = {}

        def placeholder(match):
            name = match.group(1)
            assert name in env_values
            token = f"__ENV_{name}__"
            placeholders[token] = env_values[name]
            return token

        expanded = re.sub(r"\$\{([A-Z0-9_]+)\}", placeholder, exec_start)
        command = [shlex.split(expanded)[0]]
        for token in shlex.split(expanded)[1:]:
            for marker, value in placeholders.items():
                token = token.replace(marker, value)
            command.append(token)
        command = [server.server_port.__str__() if token == "8123" else token
                   for token in command]
        completed = subprocess.run(
            command, cwd=Path(__file__).resolve().parents[1],
            env=os.environ.copy(), capture_output=True, text=True,
            timeout=30, check=False)
        assert completed.returncode == 0, completed.stderr
        result = json.loads(completed.stdout)
        assert result["scanned"] == 1
        assert result["results"][0]["status"] == "sent"
        assert len(requests) == 1
        state = OutcomeStore(project_root).materialize()
        assert state.attempts == {}
        assert state.effects == {}
        assert state.work["review"].state == "queued"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        timer_link.unlink()
        assert not timer_link.exists()
        (unit_root / service_name).unlink()
        (unit_root / timer_name).unlink()
    assert not (unit_root / service_name).exists()
    assert not (unit_root / timer_name).exists()
