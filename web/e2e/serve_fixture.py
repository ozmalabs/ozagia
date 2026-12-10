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
from ozagia.core.project_registry import active_registrations, add_project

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
    # Attention: a linked goal whose current work failed, and one running.
    failing = store.submit_intent("Fix the flaky build", intent_id="intent-e2e-failing",
                                  idempotency_key="e2e-failing")["intent_id"]
    store.link_project(failing, "fixture", primary=True, idempotency_key="e2e-failing-link")
    store.add_work(failing, "Stabilise the test run", work_id="work-e2e-fail",
                   idempotency_key="e2e-fail-work")
    store.start_attempt(failing, "work-e2e-fail", attempt_id="attempt-e2e-fail",
                        idempotency_key="e2e-fail-start")
    store.finish_attempt(failing, "attempt-e2e-fail", "failed", detail="timeout",
                         idempotency_key="e2e-fail-finish")
    running = store.submit_intent("Index the documentation", intent_id="intent-e2e-running",
                                  idempotency_key="e2e-running")["intent_id"]
    store.link_project(running, "fixture", primary=True, idempotency_key="e2e-running-link")
    store.add_work(running, "Crawl the docs", work_id="work-e2e-run", idempotency_key="e2e-run-work")
    store.start_attempt(running, "work-e2e-run", attempt_id="attempt-e2e-run",
                        worker_ref="fixture-worker", idempotency_key="e2e-run-start")
    store.submit_intent("Sketch a loose idea", intent_id="intent-e2e-loose",
                        idempotency_key="e2e-loose")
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
        # A real owner registry in the disposable repository, so project
        # administration is exercised too.
        add_project(root, "fixture", "Fixture project", root)
        (root / "extra-repo").mkdir()  # for the add-a-project browser test
        server = console.create_server(
            root, port=args.port, token=TOKEN, ui="next",
            projects=active_registrations(root), manage_registry=True)
        # The browser suite navigates far faster than a person; keep the
        # limiter but give this disposable server room for it.
        server.state.limiter.limit = 5_000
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
