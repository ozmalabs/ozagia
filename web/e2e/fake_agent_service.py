"""A scripted agent workflow for the Run lens browser tests.

The service around it is the real protocol-1 AgentService on a Unix socket.
Only the model is replaced: each turn emits the events a coordinator emits,
then ends after a short, fixed time. A request containing "slow" holds the turn
open until it is cancelled, so the tests can exercise cancel and busy states.
No model runs.
"""
from __future__ import annotations

import secrets
import threading

from ozagia.harness.coordinator import Assignment, Plan


class ScriptedWorkflow:
    def __init__(self, workspace, exe, options, emit, *, session_id=None, cancellation=None,
                 messages=(), **_kwargs):
        self.emit = emit
        self.stop = threading.Event()
        cancellation.bind(self.stop.set)

    def submit(self, request, prompt=None, follow_up=None):
        worker = secrets.token_hex(16)
        self.emit("project_status", {"intent_id": "fixture-goal", "state": "open",
                                     "requested_outcome": "Keep the release notes current",
                                     "interpretation": None})
        self.emit("activity_phase", "Reading the request")
        self.emit("worker", (worker, "Survey release notes", "Running", "reading CHANGELOG", None))
        self.emit("worker_role", (worker, "investigation"))
        self.emit("worker_counts", (worker, 1, 0))
        second = None
        if "two workers" in request.lower():
            second = secrets.token_hex(16)
            self.emit("worker", (second, "Check migration notes", "Running", "reading the migration guide", None))
        self.emit("plan", Plan("Keep the release notes current",
                               (Assignment("Survey release notes", "read the changelog"),), None))
        self.emit("message", ("Coordinator", "Reading the request."))
        self.stop.wait(1.0)
        self.emit("worker_counts", (worker, 4, 1))
        self.emit("edit_report", (worker, "CHANGELOG.md"))
        self.emit("message", ("Coordinator", "Checking the notes."))
        self.stop.wait(60 if "slow" in request.lower() else 2.0)
        self.emit("worker", (worker, "Survey release notes", "Finished", "notes checked", None))
        if second is not None:
            self.emit("worker", (second, "Check migration notes", "Finished", "guide checked", None))
        self.emit("message", ("Coordinator report", "Notes checked. Worker observations are unverified."))
