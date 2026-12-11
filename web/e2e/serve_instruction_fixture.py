"""Serve the site with one goal that has a proposed instruction map, for the goal page's panel tests.

Used by Playwright (see playwright.config.ts). Everything lives in a temporary directory that is
removed on exit. The console runs in token mode on loopback, so the browser can confirm the map as the
local operator (a contributor).
"""
from __future__ import annotations

import argparse
import shutil
import signal
import sys
import tempfile
from pathlib import Path

from ozagia import console
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.project_workspace import ProjectRegistration

TOKEN = "e2e-fixture-token"
GOAL = "intent-i2"


def proposal() -> dict:
    return {
        "schema": imap.SCHEMA,
        "id": "parser-fix",
        "goal": "Reject duplicate keys in the parser.",
        "scope": {"write": ["src/parser.py"], "read_only": ["docs/**"], "forbidden": []},
        "invariants": [{"id": "i1", "text": "Never silently drop a key"}],
        "decisions": [{"id": "d1", "text": "Refuse the file rather than guess", "by": "matt",
                       "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "duplicate keys are rejected", "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_parser.py"}],
        "questions": [{"id": "q1", "text": "Should a warning be logged for each rejection?"}],
        "rationale": {"i1": "Data loss is worse than a refusal."},
    }


def seed(root: Path) -> None:
    store = OutcomeStore(root, actor="e2e-fixture")
    store.submit_intent("Reject duplicate keys", intent_id=GOAL, idempotency_key="i2-goal")
    store.link_project(GOAL, "fixture", primary=True, idempotency_key="i2-goal-link")
    revision = store.read_snapshot().intent(GOAL).revision_hash
    istore.set_map(store, GOAL, proposal(), mode=istore.PROPOSAL, expected_revision_hash=revision,
                   idempotency_key="i2-proposal", actor="compiler")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    workdir = Path(tempfile.mkdtemp(prefix="ozagia-e2e-instruction-"))
    try:
        root = workdir / "repo"
        root.mkdir()
        seed(root)
        server = console.create_server(
            root, port=args.port, token=TOKEN, ui="next",
            projects=[ProjectRegistration("fixture", "Fixture project", root)], manage_registry=False)
        server.state.limiter.limit = 5_000
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        print(f"instruction fixture console on {server.url}", flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        finally:
            server.server_close()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
