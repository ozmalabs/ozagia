"""Serve the site with fixture investigations for the Research tests.

Used by Playwright (see playwright.config.ts). Everything lives in a temporary
directory that is removed on exit. The console runs in token mode on loopback,
so the browser tests can link and unlink as the local operator.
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
from ozagia.research.contradiction import record_contradiction
from ozagia.research.graph import ResearchGraph

TOKEN = "e2e-fixture-token"
GOAL = "intent-r6"
QUESTION = "Does X raise Y in adults?"


def seed(root: Path) -> None:
    store = OutcomeStore(root, actor="e2e-fixture")
    store.submit_intent("Decide whether X raises Y", intent_id=GOAL, idempotency_key="r6-goal")
    store.link_project(GOAL, "fixture", primary=True, idempotency_key="r6-goal-link")

    graph = ResearchGraph.create(QUESTION, root=root, investigation_id="research-x", mode="empirical")
    claim = graph.record("Claim", wording="X raises Y", status="supported_within_scope", scope="adults")
    rival = graph.record("Claim", wording="X does not raise Y", status="open", scope="adults")
    source = graph.record("Source", title="Trial report 2020", locator={"path": "trial.pdf", "start_line": 2})
    reference = graph.record("Reference", title="Trial report 2020", citation_key="trial2020")
    evidence = graph.record("Evidence", summary="Effect 0.4 in the trial")
    graph.link(evidence["id"], "supports", claim["id"], rationale="reported effect")
    graph.link(evidence["id"], "cites", source["id"])
    graph.link(source["id"], "manifestation_of", reference["id"])
    record_contradiction(graph, claim_a_id=claim["id"], claim_b_id=rival["id"], kind="other",
                         rationale="The rival claim reports no effect.", reviewer="e2e-fixture")

    ResearchGraph.create("A standalone scope", root=root, investigation_id="research-solo",
                         mode="exploratory")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    workdir = Path(tempfile.mkdtemp(prefix="ozagia-e2e-research-"))
    try:
        root = workdir / "repo"
        root.mkdir()
        seed(root)
        server = console.create_server(
            root, port=args.port, token=TOKEN, ui="next",
            projects=[ProjectRegistration("fixture", "Fixture project", root)], manage_registry=False)
        server.state.limiter.limit = 5_000
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        print(f"research fixture console on {server.url}", flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        finally:
            server.server_close()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
