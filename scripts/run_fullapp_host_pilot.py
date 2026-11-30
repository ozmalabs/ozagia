"""Run the disposable full-app Dev Manager/Ozagia pilot.

Requires ``DEV_MANAGER_APP_SRC`` pointing at a staged Dev Manager checkout.
The source checkout is never modified; all databases, workspace files and
logs are placed in a fresh evidence directory.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid


def main() -> int:
    source = os.environ.get("DEV_MANAGER_APP_SRC")
    if not source:
        raise SystemExit("DEV_MANAGER_APP_SRC is required")
    source_path = Path(source).expanduser().resolve(strict=True)
    runner = Path(__file__).with_name("_host_fullapp_runner.py")
    if not runner.is_file():
        raise SystemExit("staged Dev Manager pilot runner is unavailable")
    base = Path(os.environ.get(
        "OZAGIA_PILOT_ARTIFACT_ROOT",
        str(Path(tempfile.gettempdir()) / "ozagia-pilot-artifacts")))
    base.mkdir(parents=True, exist_ok=True)
    evidence = base / f"fullapp-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", str(Path(tempfile.gettempdir()))),
        "DEV_MANAGER_APP_SRC": str(source_path),
        "OZAGIA_FULLAPP_PILOT_EVIDENCE": str(evidence.resolve()),
    }
    env["PYTHONPATH"] = os.pathsep.join(
        [str(source_path), str(Path(__file__).resolve().parents[1] / "src")])
    completed = subprocess.run(
        [sys.executable, str(runner)], cwd=source_path.parent,
        env=env, capture_output=True, text=True, check=False)
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "runner.stdout").write_text(completed.stdout, encoding="utf-8")
    (evidence / "runner.stderr").write_text(completed.stderr, encoding="utf-8")
    if completed.returncode:
        raise SystemExit(f"pilot failed with exit {completed.returncode}: {evidence}")
    first = json.loads((evidence / "first.json").read_text(encoding="utf-8"))
    replay = json.loads((evidence / "replay.json").read_text(encoding="utf-8"))
    imported = json.loads(
        (evidence / "imported-context.json").read_text(encoding="utf-8"))
    if (first["effect"]["state"] != "applied" or
            replay["effect"]["duplicate"] is not True or
            replay["event_duplicate"] is not True):
        raise SystemExit("pilot replay receipt did not meet duplicate invariants")
    if (imported.get("gate_eligible") is not False
            or imported.get("summary", {}).get("gate_eligible") is not False
            or imported.get("summary", {}).get("consistency")
            != "stable_double_read_non_atomic"):
        raise SystemExit("host context import was not provenance-only")
    if first["effect"].get("revision_hash") != replay["effect"].get("revision_hash"):
        raise SystemExit("pilot replay revision does not match first receipt")
    workspaces = list((evidence / "workspaces").glob("workspace-*/app/pilot.py"))
    if len(workspaces) != 1:
        raise SystemExit("pilot workspace target is not uniquely identified")
    target = workspaces[0]
    behavior_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": str(target.parent),
    }
    behavior = subprocess.run(
        [sys.executable, "-c", "from pilot import pilot_value; print(pilot_value())"],
        cwd=target.parent, env=behavior_env,
        capture_output=True, text=True, check=True)
    if behavior.stdout.strip() != "after":
        raise SystemExit("pilot behavioral acceptance failed")
    manifest = {
        "simulated_operator_decision": True,
        "runner_pid": os.getpid(),
        "pilot_runner": str(runner),
        "target": str(target),
        "target_behavior": behavior.stdout.strip(),
        "first_receipt": str(evidence / "first.json"),
        "replay_receipt": str(evidence / "replay.json"),
        "imported_context": str(evidence / "imported-context.json"),
        "revision_hash": first["effect"].get("revision_hash"),
        "server_log": str(evidence / "server.log"),
        "server_restart_log": str(evidence / "server-restart.log"),
        "databases": [str(evidence / "live/legacy.sqlite"),
                      str(evidence / "review/review.sqlite")],
        "workspace": str(target.parents[1]),
        "simulated_decision": str(evidence / "simulated-operator-decision.json"),
    }
    (evidence / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
