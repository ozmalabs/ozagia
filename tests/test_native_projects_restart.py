import json
import os
import subprocess
import sys
from contextlib import ExitStack

import pytest

from ozagia.core import access
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.native_projects import _demo_acceptance, demo_controller, local_controller


def commit(board, *steps):
    for step in steps:
        board.open(step)
        board.open("approve")


@pytest.fixture
def board():
    with ExitStack() as stack:
        controller = demo_controller(stack)
        controller.open("review")
        commit(controller, "assign:editor", "clear_blocker")
        yield controller


def test_reopen_demo_and_dependency(board):
    owner = board._acceptance
    commit(board, "human:start", "human:verify", "human:review")
    before = owner.store.journal.read_bytes()
    assert "Review recorded" in str(board.open("reopen"))
    assert owner is not board._acceptance
    assert owner.store.journal.read_bytes() == before
    board.back()
    commit(board, "human:complete")
    board.open("reopen")
    board.back()
    board.back()
    board.open("release")
    commit(board, "assign:editor", "human:start")
    local = local_controller(board._root, "launch")
    local.open("release")
    with pytest.raises(ValueError, match="unavailable"):
        local.open("reopen")


CHILD = """
import json, os, sys
from pathlib import Path
from ozagia.native_projects import _demo_acceptance
from ozagia.core.outcomes import store
owner = _demo_acceptance(Path(sys.argv[1]))
preview = json.load(sys.stdin)
args = (owner.reviewer, preview, preview['approval_token'])
append = store._append_locked
def crash(*args):
    if sys.argv[2] == 'after':
        append(*args)
    os._exit(55)
if sys.argv[2] == 'recover':
    record = owner.reconcile(*args)
    if record:
        p = owner.preview(owner.reviewer, 'review', 'complete')
        owner.approve(owner.reviewer, p, p['approval_token'])
    print(json.dumps(record))
else:
    store._append_locked = crash
    owner.approve(*args)
"""


@pytest.mark.parametrize("when", ["before", "after"])
def test_process_death_at_append_and_fresh_process_reconciliation(board, when):
    commit(board, "human:start", "human:verify")
    owner = board._acceptance
    proposal = owner.preview(owner.reviewer, "review", "review")

    def run(mode):
        return subprocess.run(
            [sys.executable, "-c", CHILD, str(board._root), mode],
            input=json.dumps(proposal),
            text=True,
            capture_output=True,
            timeout=30,
        )

    child = run(when)
    assert child.returncode == 55, child.stderr
    recovery = run("recover")
    assert recovery.returncode == 0, recovery.stderr
    record = json.loads(recovery.stdout)
    state = owner.store.materialize()
    if when == "before":
        assert record is None and state.cursor == proposal["journal_cursor"]
        # Even the exact public proposal, actor and old predictable key cannot
        # turn an orphaned private expectation into a receipt.
        owner.store.append_event(
            "publish",
            "project_work.artifact_approved",
            {k: proposal[k] for k in ("work_id", "revision_hash", "artifact_digest", "refs")},
            actor=proposal["actor"],
            expected_revision_hash=owner.revision,
            idempotency_key="human-" + proposal["approval_token"],
        )
        fresh = _demo_acceptance(board._root)
        with pytest.raises(ValueError, match="receipt"):
            fresh.preview(owner.reviewer, "review", "complete")
        with pytest.raises(OutcomeStaleError):
            fresh.reconcile(owner.reviewer, proposal, proposal["approval_token"])
    else:
        assert record == state.records[-2].to_dict()
        assert state.cursor == proposal["journal_cursor"] + 2
        assert state.work["review"].state == "completed" and not state.attempts
        assert owner.reconcile(owner.reviewer, proposal, proposal["approval_token"]) == record


@pytest.mark.parametrize("operation", ["start", "verify", "review", "complete"])
def test_exact_retry_after_lost_reply_and_stale_head(board, operation):
    owner = board._acceptance
    for step in ["start", "verify", "review", "complete"]:
        if step == operation:
            break
        commit(board, "human:" + step)
    principal = owner.worker if operation in ("start", "verify") else owner.reviewer
    p = owner.preview(principal, "review", operation)
    args = (principal, p, p["approval_token"])
    original = owner.approve(*args)
    before = owner.store.journal.read_bytes()
    fresh = _demo_acceptance(board._root)
    assert fresh.reconcile(*args) == original["record"]
    assert fresh.approve(*args) == dict(original, duplicate=True)
    with pytest.raises(PermissionError):
        fresh.reconcile(principal, dict(p, value="changed"), p["approval_token"])
    assert owner.store.journal.read_bytes() == before
    owner.store.submit_intent("Competing append", intent_id="other")
    with pytest.raises(OutcomeStaleError):
        fresh.approve(*args)


@pytest.mark.parametrize("role", ["worker", "reviewer"])
def test_revocation_and_regrant_after_restart(board, role):
    owner = board._acceptance
    commit(board, "human:start", "human:verify")
    p = owner.preview(owner.reviewer, "review", "review")
    args = (owner.reviewer, p, p["approval_token"])
    owner.approve(*args)
    before = owner.store.journal.read_bytes()
    principal = getattr(owner, role)
    access.revoke(board._root, *principal, "launch", actor="local-operator")
    fresh = _demo_acceptance(board._root)
    with pytest.raises(PermissionError):
        fresh.reconcile(*args)
    with pytest.raises(PermissionError):
        board.open("reopen")
    access.grant(
        board._root,
        *principal,
        "launch",
        "approver" if role == "reviewer" else "contributor",
        actor="local-operator",
    )
    with pytest.raises(OutcomeStaleError):
        owner.approve(*args)
    with pytest.raises(ValueError, match="receipt"):
        _demo_acceptance(board._root).preview(owner.reviewer, "review", "complete")
    assert owner.store.journal.read_bytes() == before


def test_restart_never_repins_changed_file_or_trusts_public_or_missing_receipt(board):
    commit(board, "human:start", "human:verify", "human:review")
    owner = board._acceptance
    before = owner.store.journal.read_bytes()
    path, _ = owner.artifacts["review"]
    data = path.read_bytes()
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="pinned"):
        _demo_acceptance(board._root).preview(owner.reviewer, "review", "complete")
    path.write_bytes(data)
    receipt = owner._receipts._path(owner.store.materialize().cursor)
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert receipt.parent.stat().st_mode & 0o777 == 0o700
    assert not receipt.is_relative_to(owner.store.root)
    os.chmod(receipt, 0o644)
    with pytest.raises(PermissionError):
        owner.reopen().preview(owner.reviewer, "review", "complete")
    receipt.unlink()
    with pytest.raises(ValueError, match="receipt"):
        owner.reopen().preview(owner.reviewer, "review", "complete")
    assert owner.store.journal.read_bytes() == before


def test_stale_revision_after_restart(board):
    owner = board._acceptance
    commit(board, "human:start", "human:verify")
    p = owner.preview(owner.reviewer, "review", "review")
    owner.approve(owner.reviewer, p, p["approval_token"])
    owner.store.revise_intent("publish", "New goal", reason="scope", expected_revision=1)
    before = owner.store.journal.read_bytes()
    with pytest.raises(OutcomeStaleError):
        owner.reopen()
    fresh = _demo_acceptance(board._root)
    with pytest.raises(OutcomeStaleError):
        fresh.reconcile(owner.reviewer, p, p["approval_token"])
    with pytest.raises(OutcomeStaleError):
        fresh.preview(owner.reviewer, "review", "complete")
    assert owner.store.journal.read_bytes() == before


def test_failed_private_write_cannot_commit(board, monkeypatch):
    owner = board._acceptance
    before = owner.store.journal.read_bytes()
    board.open("human:start")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(owner._receipts, "_sync", fail)
    with pytest.raises(OSError, match="disk full"):
        board.open("approve")
    assert owner.store.journal.read_bytes() == before
    board.open("reopen")
    board.back()
    commit(board, "human:start", "human:verify")
