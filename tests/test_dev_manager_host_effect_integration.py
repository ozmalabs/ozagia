"""Opt-in cross-project protocol test against a staged Dev Manager host route.

Run with ``DEV_MANAGER_APP_SRC=/path/to/dev-manager/app-src`` and
``PYTHONPATH=src pytest -q tests/test_dev_manager_host_effect_integration.py``.
The test mounts the actual FastAPI capability router in-process; it creates a
temporary authority database and workspace and never contacts a live service.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib
import json
import os
from pathlib import Path
import socket
import sys
from threading import Event, Thread
from contextlib import contextmanager

import pytest

from ozagia.core.outcomes import EffectRequest, OutcomeStore
from ozagia.core.outcomes.effects import action_digest_for, effect_records
from ozagia.integrations.outcomes.dev_manager import (
    HostEffectCapability,
    HostEffectRefusedError,
)
from ozagia.integrations.outcomes.host_client import compose_host_backed_adapter


HOST_SRC = Path(os.environ.get("DEV_MANAGER_APP_SRC", ""))
if not (HOST_SRC / "app" / "routers" / "outcomes_host.py").is_file():
    pytest.skip("set DEV_MANAGER_APP_SRC to the staged Dev Manager app source",
                allow_module_level=True)
sys.path.insert(0, str(HOST_SRC))


@contextmanager
def _serve(app):
    uvicorn = importlib.import_module("uvicorn")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    address = sock.getsockname()
    server = uvicorn.Server(uvicorn.Config(
        app, log_level="critical", access_log=False))
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = __import__("time").monotonic() + 5
    while not server.started and thread.is_alive() and __import__("time").monotonic() < deadline:
        __import__("time").sleep(0.01)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=2)
        raise RuntimeError("staged Dev Manager route did not start")
    try:
        yield f"http://127.0.0.1:{address[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_ozagia_client_applies_and_reconciles_through_staged_host_route(tmp_path):
    FastAPI = importlib.import_module("fastapi").FastAPI
    authority_module = importlib.import_module("app.services.host_outcomes_authority")
    router_module = importlib.import_module("app.routers.outcomes_host")

    root = tmp_path / "workspace"
    target = root / "outputs" / "result.txt"
    target.parent.mkdir(parents=True)
    target.write_text("before\n", encoding="utf-8")
    base = hashlib.sha256(b"before\n").hexdigest()
    new_text = "after\n"
    intent_id, attempt_id = "cross-project-intent", "cross-project-attempt"
    state_dir = tmp_path / "ozagia-state"
    state_dir.mkdir()
    store = OutcomeStore(state_dir)
    submitted = store.submit_intent(
        "Apply the staged one-file result", criteria=["host applied exact bytes"],
        context_refs=["integration"], project_ref="staged-host",
        interpretation="one host-authorized replacement", intent_id=intent_id)
    work = store.add_work(intent_id, "Apply result")
    attempt = store.start_attempt(intent_id, work["work_id"])
    attempt_id = attempt["attempt_id"]
    assert submitted["intent_id"] == intent_id
    current = {
        "task_id": "42", "attempt_id": attempt_id, "work_id": "work-42",
        "project_id": "pilot", "repository_id": "repo", "workspace_id": "ws-42",
        "component_id": "core", "repository_revision": "a" * 40,
        "workspace_root": str(root), "dirty_state_digest": "b" * 64,
        "source_binding_digest": "c" * 64, "decision_id": "decision-42",
        "allowed_target_scopes": ["outputs/"],
    }
    HostAuthority = authority_module.HostOutcomesAuthority
    host_db = str(tmp_path / "host.db")
    host_key = b"k" * 32
    derive = lambda _registration: dict(current)
    authority = HostAuthority(host_db, host_key, derive)
    authority.register_intent(
        intent_id=intent_id,
        revision_hash=store.inspect(intent_id)["intent"]["revision_hash"], task_id=42,
        attempt_id=attempt_id, principal="integration-test",
        policy_version="test-v1", allowed_targets=["outputs/result.txt"])
    action = action_digest_for("outputs/result.txt", base, new_text)
    grant = authority.issue_grant(
        intent_id=intent_id, target="outputs/result.txt",
        expected_base=base, action_digest=action)

    def host_app(active_authority):
        app = FastAPI()
        app.state.outcomes_host_authority = active_authority
        app.include_router(router_module.capability_router)
        return app

    capability = HostEffectCapability.from_host_response(grant)
    request = EffectRequest(
        intent_id=intent_id, attempt_id=attempt_id, target="outputs/result.txt",
        expected_base=base, new_text=new_text, grant_epoch=capability.grant_epoch)
    with _serve(host_app(authority)) as host_url:
        adapter = compose_host_backed_adapter(
            store, base_url=host_url)
        first = adapter.apply(request, capability=capability)
        assert first["effect"]["state"] == "applied"
        assert target.read_text(encoding="utf-8") == new_text

    # Simulate both services restarting: re-open each durable database, retain
    # only the same one-shot capability, and let the host produce its recorded
    # duplicate receipt instead of repeating the filesystem write.
    restarted_authority = HostAuthority(host_db, host_key, derive)
    with _serve(host_app(restarted_authority)) as restarted_host_url:
        restarted_store = OutcomeStore(state_dir)
        restarted_adapter = compose_host_backed_adapter(
            restarted_store, base_url=restarted_host_url)
        second = restarted_adapter.apply(request, capability=capability)

    assert second["effect"].get("duplicate") is True
    assert second["event_duplicate"] is True
    assert target.read_text(encoding="utf-8") == new_text
    events = [event for event in store.materialize().records
              if event.payload.get("kind") == "dev_manager.effect_receipt"]
    assert len(events) == 1
    canonical_effects = effect_records(restarted_store, intent_id, capability.grant_id)
    assert [item["state"] for item in canonical_effects] == ["intended", "applied"]
    assert canonical_effects[-1]["state"] == "applied"
    assert canonical_effects[-1]["observed_receipt"]["host_claim_id"]


def test_concurrent_distinct_grants_for_same_target_have_one_winner(tmp_path, monkeypatch):
    """Serialize independent grants through the real host target lock and CAS."""
    FastAPI = importlib.import_module("fastapi").FastAPI
    authority_module = importlib.import_module("app.services.host_outcomes_authority")
    router_module = importlib.import_module("app.routers.outcomes_host")

    root = tmp_path / "workspace"
    target = root / "outputs" / "result.txt"
    target.parent.mkdir(parents=True)
    target.write_text("before\n", encoding="utf-8")
    base = hashlib.sha256(b"before\n").hexdigest()
    state_dir = tmp_path / "ozagia-state"
    state_dir.mkdir()
    store = OutcomeStore(state_dir)

    authority_module_type = authority_module.HostOutcomesAuthority
    host_db = str(tmp_path / "host.db")
    authority = authority_module_type(
        host_db, b"h" * 32,
        lambda registration: {
            "task_id": str(registration["task_id"]),
            "attempt_id": registration["attempt_id"],
            "work_id": "work-" + registration["attempt_id"],
            "project_id": "pilot", "repository_id": "repo",
            "workspace_id": "shared-workspace", "component_id": "core",
            "repository_revision": "a" * 40, "workspace_root": str(root),
            "dirty_state_digest": "b" * 64, "source_binding_digest": "c" * 64,
            "decision_id": "decision-" + registration["attempt_id"],
            "allowed_target_scopes": ["outputs/"],
        })
    writer_entered = Event()
    release_writer = Event()
    original_replace = authority_module_type._replace_target

    def paused_replace(dir_fd, basename, data, mode, expected_base):
        writer_entered.set()
        if not release_writer.wait(timeout=5):
            raise TimeoutError("test writer was not released")
        return original_replace(dir_fd, basename, data, mode, expected_base)

    monkeypatch.setattr(authority_module_type, "_replace_target",
                        staticmethod(paused_replace))

    cases = []
    for index, replacement in enumerate(("first winner\n", "second winner\n"), start=1):
        intent_id = f"concurrent-intent-{index}"
        submitted = store.submit_intent(
            "Apply one host-bound result", criteria=["the target has one exact update"],
            context_refs=["concurrency-test"], project_ref="staged-host",
            interpretation="one competing file replacement", intent_id=intent_id)
        work = store.add_work(intent_id, "Apply result")
        attempt = store.start_attempt(intent_id, work["work_id"])
        attempt_id = attempt["attempt_id"]
        task_id = 41 + index
        assert submitted["intent_id"] == intent_id
        authority.register_intent(
            intent_id=intent_id,
            revision_hash=store.inspect(intent_id)["intent"]["revision_hash"],
            task_id=task_id, attempt_id=attempt_id,
            principal="concurrency-test", policy_version="test-v1",
            allowed_targets=["outputs/result.txt"])
        action = action_digest_for("outputs/result.txt", base, replacement)
        grant = authority.issue_grant(
            intent_id=intent_id, target="outputs/result.txt",
            expected_base=base, action_digest=action)
        capability = HostEffectCapability.from_host_response(grant)
        request = EffectRequest(
            intent_id=intent_id, attempt_id=attempt_id,
            target="outputs/result.txt", expected_base=base,
            new_text=replacement, grant_epoch=capability.grant_epoch)
        cases.append((intent_id, replacement, request, capability))

    app = FastAPI()
    app.state.outcomes_host_authority = authority
    app.include_router(router_module.capability_router)

    def apply_case(case):
        intent_id, replacement, request, capability = case
        adapter = compose_host_backed_adapter(store, base_url=host_url)
        try:
            receipt = adapter.apply(request, capability=capability)
            return intent_id, replacement, "applied", receipt
        except HostEffectRefusedError:
            return intent_id, replacement, "refused", None

    with _serve(app) as host_url, ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(apply_case, cases[0])
        try:
            assert writer_entered.wait(timeout=5), "first effect did not reach the write boundary"
            second_future = pool.submit(apply_case, cases[1])
            # The second grant must be refused while the first writer holds
            # the host's cross-process target lock, before the first is released.
            second_result = second_future.result(timeout=5)
        finally:
            release_writer.set()
        results = [first_future.result(timeout=5), second_result]

    applied = [row for row in results if row[2] == "applied"]
    refused = [row for row in results if row[2] == "refused"]
    assert len(applied) == len(refused) == 1
    assert target.read_text(encoding="utf-8") == applied[0][1]
    assert effect_records(store, applied[0][0], applied[0][3]["grant_id"])[-1]["state"] == "applied"
    refusal_records = [record for record in store.materialize().records
                       if record.payload.get("kind") == "dev_manager.effect_refused"]
    assert len(refusal_records) == 1
    assert refusal_records[0].payload["data"]["effect"]["intent_id"] == refused[0][0]


def test_host_binding_is_derived_from_temporary_dev_manager_stores(tmp_path):
    """Exercise the real host binding resolver without a callback or live DB."""
    import asyncio
    import sqlite3

    execution_module = importlib.import_module("app.execution_store")
    project_module = importlib.import_module("app.project_store")
    project_model = importlib.import_module("app.project_model")
    contract_module = importlib.import_module("app.task_contract_store")
    queue_module = importlib.import_module("app.work_store")
    review_module = importlib.import_module("app.attempt_review_store")
    workspace_module = importlib.import_module("app.services.workspaces")
    evidence_module = importlib.import_module("app.services.workspace_evidence")
    decision_module = importlib.import_module("app.services.review_decision")
    router_module = importlib.import_module("app.routers.outcomes_host")

    repository = tmp_path / "repository"
    repository.mkdir()
    import subprocess

    def git(*args):
        return subprocess.run(["git", *args], cwd=repository, check=True,
                              capture_output=True, text=True).stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Integration Test")
    git("config", "user.email", "integration@example.invalid")
    (repository / "outputs").mkdir()
    (repository / "outputs" / "result.txt").write_text("before\n", encoding="utf-8")
    git("add", "outputs/result.txt")
    git("commit", "-qm", "fixture base")
    base = git("rev-parse", "HEAD")

    workspace_root = tmp_path / "managed"
    workspace = asyncio.run(workspace_module.create_workspace(
        str(repository), base, root=str(workspace_root)))

    review_db = str(tmp_path / "review.db")
    legacy_db = str(tmp_path / "legacy.db")
    with sqlite3.connect(legacy_db) as db:
        db.execute("""CREATE TABLE task_queue (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT,
            status TEXT NOT NULL, priority TEXT NOT NULL)""")
        db.execute("INSERT INTO task_queue VALUES(42, 'Host binding fixture', '', 'done', 'normal')")

    ExecutionStore = execution_module.ExecutionStore
    ProjectStore = project_module.ProjectStore
    TaskContractStore = contract_module.TaskContractStore
    WorkStore = queue_module.WorkStore
    AttemptReviewStore = review_module.AttemptReviewStore
    execution = ExecutionStore(review_db)
    execution.put_profile("Integration profile", {"provider": "test", "model": "test"},
                          profile_id="integration-profile")
    projects = ProjectStore(review_db)
    reviews = AttemptReviewStore(review_db)
    contracts = TaskContractStore(legacy_db)
    work = WorkStore(legacy_db)

    project_id, task_id = "pilot", 42
    state_dir = tmp_path / "ozagia-state"
    state_dir.mkdir()
    outcome_store = OutcomeStore(state_dir)
    intent_id = "real-store-binding-intent"
    outcome_store.submit_intent(
        "Apply one host-bound result", criteria=["host writes the registered result"],
        context_refs=["integration"], project_ref=project_id,
        interpretation="temporary cross-project fixture", intent_id=intent_id)
    outcome_work = outcome_store.add_work(intent_id, "Apply result")
    outcome_attempt = outcome_store.start_attempt(intent_id, outcome_work["work_id"])
    attempt_id = outcome_attempt["attempt_id"]
    config = project_model.ProjectConfig(
        name="Temporary host binding project", privacy="internal",
        repositories=[project_model.Repository(id="repo", path=str(repository))],
        components=[project_model.Component(id="core", repository="repo",
                                            paths=["outputs/"])],
        profiles=["integration-profile"],
    )
    projects.create_project(project_id, config, actor="integration-test")
    projects.assign_task(task_id, project_id, "repo", "core", actor="integration-test")
    work_item, created = work.link_task(task_id, actor="integration-test",
                                        project_id=project_id, component_id="core")
    assert created and work_item["task_id"] == task_id

    contract = {
        "objective": "Bind one effect to the registered host task.",
        "parent_design": "Temporary integration fixture.",
        "base_revision": base,
        "allowed_paths": ["outputs/"],
        "acceptance_criteria": ["Host resolves the exact task and attempt."],
        "validation_commands": ["python -m pytest -q"],
    }
    contracts.save_contract(task_id, contract, expected_revision=0)

    current_evidence = evidence_module.review_with_hashes(
        workspace, root=str(workspace_root), storage=None)
    result = {
        "workspace_id": workspace.id,
        "workspace_path": workspace.path,
        "repository": workspace.repository,
        "commit": workspace.commit,
        "contract_snapshot": {
            "task_id": task_id,
            "contract_revision": 1,
            "base_revision": base,
            "allowed_paths": ["outputs/"],
            "review_policy": {"project_id": project_id},
        },
        "review_evidence": current_evidence,
        "finalization": {"finalized_at_ms": 1_800_000_000_000},
    }
    execution.create_attempt(profile_id="integration-profile", attempt_id=attempt_id)
    execution.update_attempt(attempt_id, status="succeeded", result=result)
    binding = decision_module.binding_of(execution.get_attempt(attempt_id))
    with reviews.transaction(attempt_id) as txn:
        txn.add_decision(decision="accept", note="temporary fixture", binding=binding,
                         verdict_id=None, reviewer="operator")

    derived = router_module._derive_host_binding(
        task_id=task_id, attempt_id=attempt_id, execution=execution, projects=projects,
        contracts=contracts, work=work, review_db=review_db,
        workspace_root=str(workspace_root), storage=None)
    assert derived["task_id"] == str(task_id)
    assert derived["attempt_id"] == attempt_id
    assert derived["project_id"] == project_id
    assert derived["repository_id"] == "repo"
    assert derived["component_id"] == "core"
    assert derived["work_id"] == str(work_item["id"])
    assert derived["workspace_id"] == workspace.id
    assert derived["repository_revision"] == base
    assert derived["allowed_target_scopes"] == ["outputs/"]

    with pytest.raises(router_module.HostAuthorityError, match="attempt task"):
        router_module._derive_host_binding(
            task_id=task_id + 1, attempt_id=attempt_id, execution=execution,
            projects=projects, contracts=contracts, work=work, review_db=review_db,
            workspace_root=str(workspace_root), storage=None)

    authority_module = importlib.import_module("app.services.host_outcomes_authority")
    HostAuthority = authority_module.HostOutcomesAuthority

    def derive(registration):
        return router_module._derive_host_binding(
            task_id=registration["task_id"], attempt_id=registration["attempt_id"],
            execution=execution, projects=projects, contracts=contracts, work=work,
            review_db=review_db, workspace_root=str(workspace_root), storage=None)

    host_authority = HostAuthority(
        str(tmp_path / "host-authority.db"), b"h" * 32, derive,
        fence_database=legacy_db)
    host_authority.register_intent(
        intent_id=intent_id,
        revision_hash=outcome_store.inspect(intent_id)["intent"]["revision_hash"],
        task_id=task_id,
        attempt_id=attempt_id, principal="temporary-integration", policy_version="test-v1",
        allowed_targets=["outputs/result.txt"])
    target = Path(workspace.path) / "outputs" / "result.txt"
    old_text, new_text = "before\n", "host-applied\n"
    expected_base = hashlib.sha256(old_text.encode()).hexdigest()
    action = action_digest_for("outputs/result.txt", expected_base, new_text)
    grant = host_authority.issue_grant(
        intent_id=intent_id, target="outputs/result.txt", expected_base=expected_base,
        action_digest=action)
    capability = HostEffectCapability.from_host_response(grant)
    request = EffectRequest(
        intent_id=intent_id, attempt_id=attempt_id, target="outputs/result.txt",
        expected_base=expected_base, new_text=new_text,
        grant_epoch=capability.grant_epoch)
    FastAPI = importlib.import_module("fastapi").FastAPI
    app = FastAPI()
    app.state.outcomes_host_authority = host_authority
    app.include_router(router_module.capability_router)
    replacement_file = tmp_path / "replacement.txt"
    replacement_file.write_text(new_text, encoding="utf-8")
    cli_env = dict(os.environ)
    cli_env["PYTHONPATH"] = str(Path(__file__).parents[1] / "src")
    cli_env["OZAGIA_OUTCOMES_HOST_GRANT"] = json.dumps(grant)
    with _serve(app) as host_url:
        cli_env["OZAGIA_OUTCOMES_HOST_URL"] = host_url
        command = [sys.executable, "-m", "ozagia.outcomes_cli", "effect",
                   "--intent", intent_id, "--attempt", attempt_id,
                   "--target", "outputs/result.txt", "--expected-base", expected_base,
                   "--new-text-file", str(replacement_file), "--root", str(repository),
                   "--state-dir", str(outcome_store.directory), "--json"]
        completed = __import__("subprocess").run(
            command, env=cli_env, capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr
    receipt = json.loads(completed.stdout)
    assert receipt["effect"]["state"] == "applied"
    assert receipt["effect"]["new_hash"] == hashlib.sha256(new_text.encode()).hexdigest()
    assert target.read_text(encoding="utf-8") == new_text

    # Reopen the actual Dev Manager SQLite stores as a restarted host would,
    # then replay the same capability through the real binding resolver. The
    # host must return its durable receipt without repeating the file write;
    # Ozagia must also retain a single canonical effect event.
    execution = ExecutionStore(review_db)
    projects = ProjectStore(review_db)
    contracts = TaskContractStore(legacy_db)
    work = WorkStore(legacy_db)

    def derive_after_restart(registration):
        return router_module._derive_host_binding(
            task_id=registration["task_id"], attempt_id=registration["attempt_id"],
            execution=execution, projects=projects, contracts=contracts, work=work,
            review_db=review_db, workspace_root=str(workspace_root), storage=None)

    restarted_authority = HostAuthority(
        str(tmp_path / "host-authority.db"), b"h" * 32, derive_after_restart,
        fence_database=legacy_db)
    app = FastAPI()
    app.state.outcomes_host_authority = restarted_authority
    app.include_router(router_module.capability_router)
    restarted_outcome_store = OutcomeStore(state_dir)
    with _serve(app) as host_url:
        cli_env["OZAGIA_OUTCOMES_HOST_URL"] = host_url
        replay_completed = __import__("subprocess").run(
            command, env=cli_env, capture_output=True, text=True, check=False)
    assert replay_completed.returncode == 0, replay_completed.stderr
    replay = json.loads(replay_completed.stdout)

    assert replay["effect"].get("duplicate") is True
    assert replay["event_duplicate"] is True
    assert target.read_text(encoding="utf-8") == new_text
    canonical_effects = effect_records(
        restarted_outcome_store, intent_id, capability.grant_id)
    assert [item["state"] for item in canonical_effects] == ["intended", "applied"]
    assert canonical_effects[-1]["state"] == "applied"
