"""Run the disposable full-app Ozagia host pilot and retain its evidence.

The runner refuses to reuse an existing evidence directory.  It seeds only
temporary Dev Manager stores, starts the full FastAPI app as a subprocess, and
uses the real operator registration/grant routes and Ozagia CLI.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import socket
import sys
import time
from urllib.request import Request, urlopen

from ozagia.core.outcomes import OutcomeStore, dispatch_once
from ozagia.core.outcomes import approve_gate, create_gate, finalize_outcome
from ozagia.core.outcomes import effect_status, EffectAdapter, validate_effect
from ozagia.core.outcomes.effects import action_digest_for
from ozagia.integrations.outcomes import (
    DevManagerEvidenceHttpClient,
    import_dev_manager_context,
    resolve_and_pin_host_work,
)
from ozagia.integrations.outcomes.host_client import HostBindingHttpResolver
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def post(url: str, body: dict, token: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def get(url: str, token: str) -> dict:
    request = Request(url, headers={"Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def main() -> None:
    host_src = Path(os.environ["DEV_MANAGER_APP_SRC"]).expanduser().resolve(strict=True)
    sys.path.insert(0, str(host_src))
    from app.attempt_review_store import AttemptReviewStore
    from app.execution_store import ExecutionStore
    from app.project_model import Component, ProjectConfig, Repository
    from app.project_store import ProjectStore
    from app.services import workspace_evidence, workspaces
    from app.services.review_decision import binding_of
    from app.task_contract_store import TaskContractStore
    from app.work_store import WorkStore

    evidence = Path(
        os.environ.get("OZAGIA_FULLAPP_PILOT_EVIDENCE", "/tmp/ozagia-fullapp-script-evidence")
    )
    if evidence.exists():
        raise SystemExit(f"refusing to reuse evidence directory: {evidence}")
    (evidence / "repo/app").mkdir(parents=True)
    (evidence / "workspaces").mkdir()
    (evidence / "live").mkdir()
    (evidence / "review").mkdir()
    repo = evidence / "repo"
    target = repo / "app/pilot.py"
    target.write_text("def pilot_value():\n    return 'before'\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Pilot"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "pilot@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "add", "app/pilot.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "pilot base"], cwd=repo, check=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    workspace_root = evidence / "workspaces"
    (workspace_root / ".ozagia-local-pilot").write_text("operator-selected\n")
    workspace = asyncio.run(workspaces.create_workspace(str(repo), base, root=str(workspace_root)))
    legacy = evidence / "live/legacy.sqlite"
    review = evidence / "review/review.sqlite"
    with __import__("sqlite3").connect(legacy) as db:
        db.execute(
            "CREATE TABLE task_queue (id INTEGER PRIMARY KEY,title TEXT,description TEXT,status TEXT,priority TEXT)"
        )
        db.execute("INSERT INTO task_queue VALUES(42,'Pilot task','','done','normal')")
    task_id, attempt_id, intent_id = 42, "pilot-attempt", "fullapp-pilot-intent"
    contracts, work = TaskContractStore(str(legacy)), WorkStore(str(legacy))
    contracts.save_contract(
        task_id,
        {
            "objective": "pilot",
            "parent_design": "pilot",
            "base_revision": base,
            "allowed_paths": ["app/"],
            "acceptance_criteria": ["pilot value changes"],
            "validation_commands": ["python -m py_compile app/pilot.py"],
        },
        expected_revision=0,
    )
    projects = ProjectStore(str(review))
    projects.create_project(
        "pilot",
        ProjectConfig(
            name="Pilot",
            privacy="internal",
            repositories=[Repository(id="repo", path=str(repo))],
            components=[Component(id="core", repository="repo", paths=["app/"])],
            profiles=["pilot"],
        ),
        actor="pilot",
    )
    projects.assign_task(task_id, "pilot", "repo", "core", actor="pilot")
    work.link_task(task_id, actor="pilot", project_id="pilot", component_id="core")
    execution = ExecutionStore(str(review))
    execution.put_profile("Pilot", {"provider": "test", "model": "test"}, profile_id="pilot")
    evidence_snapshot = workspace_evidence.review_with_hashes(
        workspace, root=str(workspace_root), storage=None
    )
    execution.create_attempt(profile_id="pilot", attempt_id=attempt_id)
    finalized_at = int(time.time() * 1000)
    execution.update_attempt(
        attempt_id,
        status="succeeded",
        result={
            "workspace_id": workspace.id,
            "workspace_path": workspace.path,
            "repository": workspace.repository,
            "commit": workspace.commit,
            "contract_snapshot": {
                "task_id": task_id,
                "contract_revision": 1,
                "base_revision": base,
                "allowed_paths": ["app/"],
                "review_policy": {"project_id": "pilot"},
            },
            "review_evidence": evidence_snapshot,
            "finalization": {"state": "passed", "finalized_at_ms": finalized_at},
            "validation": {"status": "passed"},
            "recipe_validation": {
                "state": "passed",
                "started_at": "pilot-start",
                "finished_at": "pilot-finish",
                "diff_sha256": evidence_snapshot["diff_sha256"],
                "head_sha256": evidence_snapshot["head_sha256"],
                "results": [{"id": "pilot-check", "status": "passed"}],
            },
        },
    )
    reviews = AttemptReviewStore(str(review))
    binding = binding_of(execution.get_attempt(attempt_id))
    with reviews.transaction(attempt_id) as tx:
        tx.add_decision(
            decision="accept", note="pilot", binding=binding, verdict_id=None, reviewer="operator"
        )
    state_root = evidence / "ozagia-root"
    state_dir = evidence / "ozagia-state"
    state_root.mkdir()
    state_dir.mkdir()
    key = evidence / "host.key"
    key.write_bytes(b"k" * 32)
    key.chmod(0o600)
    store = OutcomeStore(
        workspace.path,
        state_dir=state_dir,
        host_binding_verification_key=Ed25519PrivateKey.from_private_bytes(key.read_bytes())
        .public_key()
        .public_bytes_raw(),
    )
    store.submit_intent("pilot", criteria=["changed"], intent_id=intent_id)
    canonical_revision = store.inspect(intent_id)["intent"]["revision_hash"]
    assert (
        canonical_revision == store.materialize().intents[intent_id].current_revision.revision_hash
    )
    (evidence / "replacement.py").write_text(
        "def pilot_value():\n    return 'after'\n", encoding="utf-8"
    )
    (evidence / "allowlist.json").write_text(
        json.dumps(
            {
                "profiles": {
                    "pilot": {
                        "harness": "opencode",
                        "provider": "test",
                        "model": "test",
                        "approved_repositories": [str(repo)],
                        "allowed_privacy_classifications": ["internal"],
                        "allowed_roles": ["implementer"],
                    }
                }
            }
        )
    )
    token, digest = "pilot-operator", hashlib.sha256(b"pilot-operator").hexdigest()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "DATABASE_PATH": str(legacy),
        "DEV_MANAGER_REVIEW_DB": str(review),
        "DEV_MANAGER_REVIEW_TASK_DB": str(legacy),
        "DEV_MANAGER_REVIEW_DISPATCH": "1",
        "DEV_MANAGER_REVIEW_SAVED_CONTRACTS": "1",
        "DEV_MANAGER_REVIEW_ALLOWLIST": str(evidence / "allowlist.json"),
        "DEV_MANAGER_OPENCODE_URL": "http://127.0.0.1:9",
        "DEV_MANAGER_REVIEW_WORKSPACE_ROOT": str(workspace_root),
        "DEV_MANAGER_OUTCOMES_TASK_UID": str(os.geteuid()),
        "DEV_MANAGER_OUTCOMES_LOCAL_PILOT": "1",
        "DEV_MANAGER_OUTCOMES_LOCAL_PILOT_WORKSPACE": str(workspace_root),
        "DEV_MANAGER_OUTCOMES_HOST_SIGNING_KEY_FILE": str(key),
        "DEV_MANAGER_OPERATOR_TOKEN_SHA256": digest,
        "PYTHONPATH": str(host_src) + os.pathsep + str(Path(__file__).resolve().parents[1] / "src"),
    }
    command = [
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        port,
        "--log-level",
        "warning",
    ]
    server_log = (evidence / "server.log").open("w")
    server = subprocess.Popen(command, env=env, stdout=server_log, stderr=subprocess.STDOUT)
    (evidence / "server.pid").write_text(str(server.pid))
    try:
        for _ in range(60):
            try:
                status = get(f"http://127.0.0.1:{port}/api/outcomes-host/status", token)
                if status.get("available"):
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("full app host authority did not become available")
        registration = post(
            f"http://127.0.0.1:{port}/api/outcomes-host/registrations",
            {
                "intent_id": intent_id,
                "revision_hash": canonical_revision,
                "task_id": task_id,
                "attempt_id": attempt_id,
                "allowed_targets": ["app/pilot.py"],
            },
            token,
        )
        assert registration["registered"] is True
        old = hashlib.sha256(target.read_bytes()).hexdigest()
        new = "def pilot_value():\n    return 'after'\n"
        action = action_digest_for("app/pilot.py", old, new)
        grant = post(
            f"http://127.0.0.1:{port}/api/outcomes-host/grants",
            {
                "intent_id": intent_id,
                "target": "app/pilot.py",
                "expected_base": old,
                "action_digest": action,
            },
            token,
        )
        (evidence / "registration.json").write_text(json.dumps(registration))
        (evidence / "grant.json").write_text(json.dumps(grant))
        private_key = Ed25519PrivateKey.from_private_bytes(key.read_bytes())
        resolver = HostBindingHttpResolver(
            f"http://127.0.0.1:{port}",
            task_id=str(task_id),
            attempt_id=attempt_id,
            operator_token=token,
            verification_key=private_key.public_key().public_bytes_raw(),
        )
        binding = resolver(intent_id)
        pin = resolve_and_pin_host_work(
            store,
            resolver,
            intent_id,
            task_id=str(task_id),
            attempt_id=attempt_id,
            component_id="core",
            repository_revision=binding["workspace"]["repository_revision"],
        )
        (evidence / "work-pin.json").write_text(
            json.dumps(pin.as_expected(), indent=2, sort_keys=True)
        )
        assert pin.revision_hash == canonical_revision
        store.add_work(intent_id, "edit", work_id=pin.work_id)
        started = dispatch_once(
            store, intent_id, worker_ref="worker:host-pilot", binding_pin=pin.as_expected()
        )
        assert started is not None and started["attempt_id"] == attempt_id
        evidence_reader = DevManagerEvidenceHttpClient(
            f"http://127.0.0.1:{port}", operator_token=token
        )
        imported_context = import_dev_manager_context(
            store, pin, resolver=resolver, reader=evidence_reader
        )
        assert imported_context["gate_eligible"] is False
        assert imported_context["summary"]["attempt"]["attempt_id"] == attempt_id
        assert imported_context["summary"]["recipe_validation"]["state"] == "passed"
        assert imported_context["summary"]["review_context"]["decision"]["decision"] == "accept"
        assert not store.materialize().evidence
        (evidence / "imported-context.json").write_text(
            json.dumps(
                {
                    "event_ref": imported_context["event_ref"],
                    "summary": imported_context["summary"],
                    "gate_eligible": imported_context["gate_eligible"],
                },
                indent=2,
                sort_keys=True,
            )
        )
        journal_events = store.inspect(intent_id)["events"]
        pin_seq = next(
            event["seq"]
            for event in journal_events
            if event["event"] == "event.appended"
            and event["payload"].get("kind") == "dev_manager.work_pinned"
        )
        started_seq = next(
            event["seq"]
            for event in journal_events
            if event["event"] == "attempt.started"
            and event["payload"].get("attempt_id") == attempt_id
        )
        assert pin_seq < started_seq
        imported_seq = next(
            event["seq"]
            for event in journal_events
            if event["event"] == "event.appended"
            and event["payload"].get("kind") == "dev_manager.evidence_imported"
        )
        assert started_seq < imported_seq
        cli = [
            "python3",
            "-m",
            "ozagia.outcomes_cli",
            "effect",
            "--intent",
            intent_id,
            "--attempt",
            attempt_id,
            "--target",
            "app/pilot.py",
            "--expected-base",
            old,
            "--new-text-file",
            str(evidence / "replacement.py"),
            "--root",
            str(workspace.path),
            "--state-dir",
            str(state_dir),
            "--json",
        ]
        cli_env = dict(
            env,
            OZAGIA_OUTCOMES_HOST_URL=f"http://127.0.0.1:{port}",
            OZAGIA_OUTCOMES_HOST_GRANT=json.dumps(grant),
        )
        first = subprocess.run(cli, env=cli_env, capture_output=True, text=True, check=False)
        if first.returncode != 0:
            raise RuntimeError(f"pilot effect CLI failed: {first.stderr[-2000:]}")
        (evidence / "first.json").write_text(first.stdout)
        first_payload = json.loads(first.stdout)
        assert first_payload["effect"]["revision_hash"] == canonical_revision
    finally:
        server.terminate()
        server.wait(timeout=10)
        server_log.close()
    restarted_log = (evidence / "server-restart.log").open("w")
    restarted = subprocess.Popen(command, env=env, stdout=restarted_log, stderr=subprocess.STDOUT)
    (evidence / "server-restart.pid").write_text(str(restarted.pid))
    try:
        for _ in range(60):
            try:
                if get(f"http://127.0.0.1:{port}/api/outcomes-host/status", token).get("available"):
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("full app host authority did not restart")
        replay = subprocess.run(cli, env=cli_env, capture_output=True, text=True, check=True)
        (evidence / "replay.json").write_text(replay.stdout)
        replay_payload = json.loads(replay.stdout)
        assert replay_payload["effect"]["revision_hash"] == canonical_revision
    finally:
        restarted.terminate()
        restarted.wait(timeout=10)
        restarted_log.close()
    journal = OutcomeStore(workspace.path, state_dir=state_dir)
    effect_record = effect_status(journal, intent_id, grant["grant_id"])
    effect = EffectAdapter(journal)._result_from_record(effect_record)
    validation = validate_effect(
        journal,
        effect,
        target="app/pilot.py",
        test_argv=[
            sys.executable,
            "-c",
            "import runpy; assert runpy.run_path('app/pilot.py')['pilot_value']() == 'after'",
        ],
    )
    gate = create_gate(
        journal,
        intent_id,
        "pilot-review-gate",
        action_digest=action,
        target="app/pilot.py",
        expected_base=old,
        policy_version="local-pilot-simulated-operator",
        hold=True,
        validation=validation,
    )
    decision = approve_gate(
        journal,
        intent_id,
        "pilot-review-gate",
        actor="simulated-operator",
        detail="simulated disposable-pilot operator decision",
    )
    outcome = finalize_outcome(
        journal,
        intent_id,
        gate_id="pilot-review-gate",
        decision_ref=decision["decision_ref"],
        criteria_satisfied=["pilot value changes"],
        summary="Disposable pilot completed; simulated operator accepted the exact effect",
        actor="simulated-operator",
    )
    (evidence / "final-outcome.json").write_text(
        json.dumps(
            {
                "simulated": True,
                "actor": "simulated-operator",
                "canonical_revision_hash": canonical_revision,
                "outcome": outcome,
            },
            indent=2,
            sort_keys=True,
        )
    )
    (evidence / "simulated-operator-decision.json").write_text(
        json.dumps(
            {"simulated": True, "actor": "simulated-operator", "decision": decision, "gate": gate},
            indent=2,
            sort_keys=True,
        )
    )
    reloaded = OutcomeStore(workspace.path, state_dir=state_dir)
    final_view = reloaded.inspect(intent_id)
    assert final_view["outcome"]["status"] == "satisfied"
    assert final_view["outcome"]["record_id"] == outcome["outcome_ref"]
    assert final_view["outcome"]["actor"] == "simulated-operator"
    print("EVIDENCE_DIR", evidence)
    print("FIRST", first.stdout.strip())
    print("REPLAY", replay.stdout.strip())


if __name__ == "__main__":
    main()
