"""Serve the site in token mode with a fake agent service connected.

Used by the Run lens browser tests (see playwright.config.ts). The agent
service is the real protocol-1 handler on a temporary socket, with a scripted
workflow (fake_agent_service.py). Everything lives in a temporary directory
that is removed on exit.
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

from fake_agent_service import ScriptedWorkflow
from ozagia import console
from ozagia.core import agent_bridge
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.harness import agent_service as service

TOKEN = "e2e-run-token"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    workdir = Path(tempfile.mkdtemp(prefix="ozagia-e2e-run-"))
    try:
        root = workdir / "repo"
        root.mkdir()
        os.environ["OZAGIA_STATE_DIR"] = str(workdir / "state")
        service.AgentWorkflow = ScriptedWorkflow
        # The suite shares one token principal across cases; rate limits have their own tests.
        agent_bridge.SUBMIT_LIMIT = 100
        agent = service.AgentService(root, "fake-opencode", [])
        socket_path = service.service_path(root)
        service.private_directory(socket_path)
        service_server = socketserver.ThreadingUnixStreamServer(str(socket_path), service._Handler)
        service_server.daemon_threads = True
        service_server.service = agent
        threading.Thread(target=service_server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        server = console.create_server(
            root, port=args.port, token=TOKEN, ui="next",
            projects=[ProjectRegistration("fixture", "Fixture project", root)], manage_registry=False,
            agent_service=socket_path)
        server.state.limiter.limit = 5_000
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        print(f"fixture console with a fake agent service on {server.url}", flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        finally:
            server.server_close()
            service_server.shutdown()
            service_server.server_close()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
