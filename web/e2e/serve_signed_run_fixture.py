"""Serve the Run lens in signed-in mode, with a fake agent service and a run policy.

The fake identity provider (serve_oidc_fixture.start_idp) approves every
sign-in as ``e2e-user``, the owner of the one project, ``fixture``. The owner
root is the project root, as the agent bridge needs. ``--runs-preset`` records
a run policy before the server starts (the owner's terminal assurance):
``single-user`` records nothing, so the default applies. ``--seed-run`` starts one
run as the owner, under the default policy, and waits for it to finish, so a
follow-up can be sent to it. ``--role`` then gives the signed-in person that role
(the owner by default). Everything lives in a temporary directory removed on exit.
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
import time
from pathlib import Path

from fake_agent_service import ScriptedWorkflow
from serve_oidc_fixture import CLIENT_ID, SUBJECT, start_idp
from ozagia import console
from ozagia.core import access
from ozagia.core import gate_policy
from ozagia.core.agent_bridge import Actor, RunBridge
from ozagia.core.oidc import OidcClient, OidcConfig
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.harness import agent_service as service
from ozagia.harness.agent_service import call


def seed_run(root: Path, socket_path: Path, issuer: str) -> str:
    """Start one run as the signed-in owner under the default policy, and wait until the service is idle."""
    projects = (ProjectRegistration("fixture", "Fixture project", root),)
    who = Actor(issuer, SUBJECT, "E2E User", access.grants_for(root, issuer, SUBJECT))
    payload = {"request": "Summarise the release notes", "idempotency_key": "e2e-seed-run"}
    digest = RunBridge(root, socket_path).plan_start(who, projects, payload).digest
    session = RunBridge(root, socket_path).submit(who, projects, payload, {}, assured_digest=digest)["session"]
    deadline = time.monotonic() + 30
    while call(socket_path, "status", timeout=5)["active_session"] is not None:
        if time.monotonic() > deadline:
            raise SystemExit("the seeded run did not finish")
        time.sleep(0.1)
    return session


def seed_request(root: Path, socket_path: Path, issuer: str) -> None:
    """Ask for one run as a second contributor, so the signed-in approver has a request to decide.

    Under the team policy a contributor's request waits for an approver other than the requester.
    """
    requester = "e2e-requester"
    access.grant(root, issuer, requester, "fixture", "contributor", label="Sam Requester")
    projects = (ProjectRegistration("fixture", "Fixture project", root),)
    who = Actor(issuer, requester, "Sam Requester", access.grants_for(root, issuer, requester))
    payload = {"request": "Refresh the changelog summary", "idempotency_key": "e2e-seed-request"}
    digest = RunBridge(root, socket_path).plan_start(who, projects, payload).digest
    RunBridge(root, socket_path).submit(who, projects, payload, {}, assured_digest=digest)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--runs-preset", choices=sorted(gate_policy.RUN_PRESETS), default=None)
    parser.add_argument("--role", choices=("owner", "contributor", "approver"), default="owner")
    parser.add_argument("--seed-run", action="store_true")
    parser.add_argument("--inference-profiles", action="store_true")
    parser.add_argument("--opencode-models", action="store_true")
    parser.add_argument("--seed-request", action="store_true",
                        help="leave one pending request from another contributor for an approver to decide")
    args = parser.parse_args()
    origin = f"http://127.0.0.1:{args.port}"
    workdir = Path(tempfile.mkdtemp(prefix="ozagia-e2e-signed-run-"))
    idp, issuer = start_idp(origin)
    try:
        root = workdir / "repo"
        root.mkdir()
        os.environ["OZAGIA_STATE_DIR"] = str(workdir / "state")
        service.AgentWorkflow = ScriptedWorkflow
        if args.opencode_models:
            service.inventory = lambda *_: {"default_model": "fixture/default",
                                            "configured_compaction_model": "fixture/compact",
                                            "models": [{"id": "fixture/review", "name": "Review"}]}
        profiles = {"standard": {"id": "standard", "label": "Standard", "model": None, "revision": "a" * 64},
                    "review": {"id": "review", "label": "Code review", "model": "fixture/review", "revision": "b" * 64}}
        agent = service.AgentService(root, "fake-opencode", [],
                                     profiles=profiles if args.inference_profiles else None,
                                     profile=profiles["standard"] if args.inference_profiles else None,
                                     model_path=workdir / "model.json" if args.opencode_models else None)
        socket_path = service.service_path(root)
        service.private_directory(socket_path)
        service_server = socketserver.ThreadingUnixStreamServer(str(socket_path), service._Handler)
        service_server.daemon_threads = True
        service_server.service = agent
        threading.Thread(target=service_server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        access.grant(root, issuer, SUBJECT, "fixture", "owner", label="E2E User")
        if args.inference_profiles or args.opencode_models:
            access.set_system(root, issuer, SUBJECT, True)
        if args.seed_run:
            seed_run(root, socket_path, issuer)
        if args.role != "owner":
            access.grant(root, issuer, SUBJECT, "fixture", args.role)
        if args.runs_preset:
            gate_policy.change(root, "fixture", {"decision": "confirm", "evidence": "confirm", "gates": {},
                                                 "runs": gate_policy.RUN_PRESETS[args.runs_preset].to_dict()},
                               changed_by="e2e-fixture", assurance="terminal")
        if args.seed_request:
            seed_request(root, socket_path, issuer)
        config = OidcConfig(issuer=issuer, client_id=CLIENT_ID, client_secret="e2e-secret",
                            redirect_uri=origin + "/auth/callback", allow_loopback_http=True)
        config.discover()
        server = console.create_server(
            root, port=args.port, ui="next", oidc=OidcClient(config), public_url=origin,
            projects=[ProjectRegistration("fixture", "Fixture project", root)], manage_registry=False,
            allow_remote_writes=True, agent_service=socket_path)
        server.state.limiter.limit = 5_000
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        print(f"signed-in run fixture on {origin}/ ({args.runs_preset or 'single-user default'}, {args.role})",
              flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        finally:
            server.server_close()
            service_server.shutdown()
            service_server.server_close()
    finally:
        idp.shutdown()
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
