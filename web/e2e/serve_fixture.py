"""Serve the site against a disposable repository and outcomes journal.

Used by Playwright (see playwright.config.ts). Everything lives in a temporary
directory that is removed on exit; no real project or journal is touched.
"""
from __future__ import annotations

import argparse
import shutil
import signal
import sys
import tempfile
from pathlib import Path

from ozagia import console
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.project_workspace import ProjectRegistration

TOKEN = "e2e-fixture-token"


def seed(root: Path) -> None:
    store = OutcomeStore(root, actor="e2e-fixture")
    intent = store.submit_intent(
        "Show the release status on the new site",
        criteria=["the home view loads in both themes"],
        intent_id="intent-e2e", idempotency_key="e2e-submit")
    store.link_project(intent["intent_id"], "fixture", primary=True, idempotency_key="e2e-link")
    store.add_work(intent["intent_id"], "Render the shell", work_id="work-e2e",
                   idempotency_key="e2e-work")
    # An unlinked goal whose ID needs URL encoding (dot and colon).
    store.submit_intent("Draft a standalone idea", intent_id="intent-e2e:standalone.v2",
                        idempotency_key="e2e-standalone")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    workdir = Path(tempfile.mkdtemp(prefix="ozagia-e2e-"))
    try:
        root = workdir / "repo"
        root.mkdir()
        seed(root)
        server = console.create_server(
            root, port=args.port, token=TOKEN, ui="next",
            projects=[ProjectRegistration("fixture", "Fixture project", root)],
            manage_registry=False)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        print(f"fixture console on {server.url}", flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        finally:
            server.server_close()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
