"""Serve the site in signed-in mode against a fake identity provider.

The provider approves every sign-in as subject ``e2e-user``. That principal
is a viewer on ``viewing`` and an owner on ``working``, and has no system
access, so the browser tests can check both sides of each role. ``working``
also has a goal with a pending gate for the decision test.
Everything lives in a temporary directory removed on exit.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import subprocess
import secrets
import shutil
import signal
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ozagia import console
from ozagia.core import access
from ozagia.core import gate_policy
from ozagia.core.oidc import OidcClient, OidcConfig
from ozagia.core.outcomes import (
    EffectAdapter,
    EffectRequest,
    OutcomeStore,
    create_gate,
    validate_effect,
)
from ozagia.core.project_registry import active_registrations, add_project

CLIENT_ID = "ozagia-e2e"
SUBJECT = "e2e-user"


def start_idp(site_origin: str) -> tuple[ThreadingHTTPServer, str]:
    codes: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, body):
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):  # noqa: N802
            url = urllib.parse.urlsplit(self.path)
            if url.path == "/.well-known/openid-configuration":
                self._json({"issuer": issuer, "authorization_endpoint": issuer + "authorize",
                            "token_endpoint": issuer + "token", "end_session_endpoint": issuer + "logout",
                            "code_challenge_methods_supported": ["S256"]})
                return
            query = urllib.parse.parse_qs(url.query)
            if url.path == "/bye":
                raw = b"<!doctype html><title>Signed out</title><h1>Signed out</h1>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if url.path == "/authorize":
                code = secrets.token_urlsafe(16)
                codes[code] = query["nonce"][0]
                target = query["redirect_uri"][0] + "?" + urllib.parse.urlencode(
                    {"code": code, "state": query["state"][0]})
            else:  # /logout: stay signed out at the provider
                target = issuer + "bye"
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):  # noqa: N802
            form = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            nonce = codes.pop(form["code"][0])
            now = int(time.time())
            claims = {"iss": issuer, "aud": CLIENT_ID, "sub": SUBJECT, "exp": now + 600, "iat": now,
                      "nonce": nonce, "name": "E2E User", "email": "e2e@example.org", "auth_time": now}
            part = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()  # noqa: E731
            self._json({"id_token": f"{part({'alg': 'none'})}.{part(claims)}.x", "token_type": "Bearer"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    issuer = f"http://127.0.0.1:{server.server_port}/"
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    return server, issuer


def pending_release_gate(repo: Path) -> None:
    """A required gate waiting for a decision: a real edit, validated and gated.

    Only a required gate with current validation counts as pending on the
    site, so the fixture runs the same steps a person's edit would.
    """
    target = "app/base.py"
    (repo / "app").mkdir(exist_ok=True)
    (repo / target).write_text("def base():\n    return 1\n", encoding="utf-8")

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, capture_output=True, check=True)

    git("init", "-q")
    git("config", "user.email", "e2e@example.invalid")
    git("config", "user.name", "E2E Fixture")
    git("add", target)
    git("commit", "-qm", "initial")
    store = OutcomeStore(repo, actor="e2e-fixture")
    store.submit_intent("Decide the release", intent_id="goal-deciding",
                        criteria=["the release tag is decided"], idempotency_key="s-deciding")
    store.link_project("goal-deciding", "working", primary=True, idempotency_key="l-deciding")
    work = store.add_work("goal-deciding", "Tag the release")
    attempt = store.start_attempt("goal-deciding", work["work_id"])
    expected = hashlib.sha256((repo / target).read_bytes()).hexdigest()
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id="goal-deciding", attempt_id=attempt["attempt_id"], target=target,
        expected_base=expected, new_text='"""Base module."""\n\n\ndef base():\n    return 1\n'))
    validation = validate_effect(store, effect)
    create_gate(store, "goal-deciding", "gate-e2e-decide", effect=effect, validation=validation,
                detail="Tag the release")


def pending_physical_gate(repo: Path) -> None:
    """A second pending gate, on its own goal, whose policy override requires a security key."""
    target = "app/physical.py"
    (repo / target).write_text("def physical():\n    return 2\n", encoding="utf-8")
    subprocess.run(["git", "add", target], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-qm", "physical target"], cwd=repo, capture_output=True, check=True)
    store = OutcomeStore(repo, actor="e2e-fixture")
    store.submit_intent("Release with a key", intent_id="goal-physical",
                        criteria=["the release is signed off with a key"], idempotency_key="s-physical")
    store.link_project("goal-physical", "working", primary=True, idempotency_key="l-physical")
    work = store.add_work("goal-physical", "Sign the release")
    attempt = store.start_attempt("goal-physical", work["work_id"])
    expected = hashlib.sha256((repo / target).read_bytes()).hexdigest()
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id="goal-physical", attempt_id=attempt["attempt_id"], target=target,
        expected_base=expected, new_text='def physical():\n    return 3\n'))
    validation = validate_effect(store, effect)
    create_gate(store, "goal-physical", "gate-e2e-physical", effect=effect, validation=validation,
                detail="Sign the release")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    origin = f"http://127.0.0.1:{args.port}"
    workdir = Path(tempfile.mkdtemp(prefix="ozagia-e2e-oidc-"))
    idp, issuer = start_idp(origin)
    try:
        root = workdir / "owner"
        root.mkdir()
        for project, title in (("viewing", "Read the roadmap"), ("working", "Build the release")):
            repo = workdir / project
            repo.mkdir()
            store = OutcomeStore(repo, actor="e2e-fixture")
            store.submit_intent(title, intent_id=f"goal-{project}", idempotency_key=f"s-{project}")
            store.link_project(f"goal-{project}", project, primary=True, idempotency_key=f"l-{project}")
            add_project(root, project, project.title(), repo)
        pending_release_gate(workdir / "working")
        pending_physical_gate(workdir / "working")
        # Only this gate needs a security key; the other decisions keep Confirm.
        gate_policy.change(root, "working", {"decision": "confirm", "evidence": "confirm",
                                             "gates": {"gate-e2e-physical": "physical"}},
                           changed_by="e2e-fixture", assurance="terminal",
                           expected_policy_version="default.v0")
        access.grant(root, issuer, SUBJECT, "viewing", "viewer", label="E2E User")
        access.grant(root, issuer, SUBJECT, "working", "owner")
        config = OidcConfig(issuer=issuer, client_id=CLIENT_ID, client_secret="e2e-secret",
                            redirect_uri=origin + "/auth/callback", allow_loopback_http=True)
        config.discover()
        server = console.create_server(
            root, port=args.port, ui="next", oidc=OidcClient(config), public_url=origin,
            projects=active_registrations(root), manage_registry=True,
            allow_remote_writes=True)
        server.state.limiter.limit = 5_000
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        print(f"signed-in fixture console on {origin}/", flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        finally:
            server.server_close()
    finally:
        idp.shutdown()
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
