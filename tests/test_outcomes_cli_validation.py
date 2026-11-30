from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import subprocess
from threading import Thread

from ozagia import outcomes_cli
from ozagia.core.evidence_store import read_store as read_evidence_store
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.effects import action_digest_for
from ozagia.integrations.outcomes.dev_manager import EFFECT_RESULT_SCHEMA


class _HostServer:
    def __init__(self, target, intent_id, attempt_id, grant_id, base, new_text):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(
                    int(self.headers.get("Content-Length", "0"))))
                assert self.path == f"/api/outcomes-host/capabilities/{grant_id}/apply"
                assert body["intent_id"] == intent_id
                assert body["attempt_id"] == attempt_id
                assert body["target"] == "src/module.py"
                assert body["expected_base"] == base
                assert body["new_text"] == new_text
                target.write_text(new_text, encoding="utf-8")
                effect = {
                    "intent_id": intent_id,
                    "attempt_id": attempt_id,
                    "effect_key": grant_id,
                    "revision_hash": body["intent_revision_hash"],
                    "state": "applied",
                    "target": "src/module.py",
                    "expected_base": base,
                    "observed_base": base,
                    "new_hash": hashlib.sha256(new_text.encode()).hexdigest(),
                    "action_digest": body["action_digest"],
                    "applied": True,
                    "needs_reconciliation": False,
                }
                raw = json.dumps({
                    "schema": EFFECT_RESULT_SCHEMA,
                    "grant_id": grant_id,
                    "state": "claimed",
                    "claim_id": "claim-validation-test",
                    "binding_digest": "a" * 64,
                    "effect": effect,
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.httpd.shutdown()
        self.thread.join(timeout=2)
        self.httpd.server_close()


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


def test_cli_validates_exact_applied_host_receipt(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "src" / "module.py"
    target.parent.mkdir()
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "src/module.py")
    _git(root, "commit", "-qm", "validation base")

    state_dir = tmp_path / "outcomes-state"
    state_dir.mkdir()
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = "validate-host-effect"
    intent = store.submit_intent(
        "Update module", criteria=["value is two"], intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    attempt_id = attempt["attempt_id"]
    old_bytes = target.read_bytes()
    expected = hashlib.sha256(old_bytes).hexdigest()
    new_text = "value = 2\n"
    replacement = tmp_path / "replacement.py"
    replacement.write_text(new_text, encoding="utf-8")
    grant_id, epoch = "host-validation-grant", 3
    monkeypatch.setenv("OZAGIA_OUTCOMES_HOST_GRANT", json.dumps({
        "grant_id": grant_id, "grant_epoch": epoch,
    }))

    with _HostServer(target, intent_id, attempt_id, grant_id,
                     expected, new_text) as server:
        monkeypatch.setenv("OZAGIA_OUTCOMES_HOST_URL", server.url)
        effect_exit = outcomes_cli.main([
            "effect", "--intent", intent_id, "--attempt", attempt_id,
            "--target", "src/module.py", "--expected-base", expected,
            "--new-text-file", str(replacement), "--root", str(root),
            "--state-dir", str(state_dir), "--json",
        ])
        assert effect_exit == 0
        effect_result = json.loads(capsys.readouterr().out)
        assert effect_result["effect"]["state"] == "applied"

    validation_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", grant_id,
        "--root", str(root), "--state-dir", str(state_dir),
        "--idempotency-key", "validation-attempt-1", "--observed-at",
        "1800000000000", "--json",
    ])
    assert validation_exit == 0
    validation = json.loads(capsys.readouterr().out)
    assert validation["schema"] == "ozagia.outcomes.validation_result.v1"
    assert validation["intent_id"] == intent_id
    assert validation["target"] == "src/module.py"
    assert validation["passed"] is True
    assert validation["freshness"] == "current"
    assert validation["artifact_digest"] == hashlib.sha256(
        new_text.encode()).hexdigest()
    assert [check["name"] for check in validation["checks"]] == [
        "git_diff_check", "python_ast_parse"]

    retry_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", grant_id,
        "--root", str(root), "--state-dir", str(state_dir),
        "--idempotency-key", "validation-attempt-1", "--observed-at",
        "1800000000000", "--json",
    ])
    assert retry_exit == 0
    retry = json.loads(capsys.readouterr().out)
    assert retry["duplicate"] is True
    assert retry["evidence_ref"] == validation["evidence_ref"]

    evidence = read_evidence_store(root, kind="validation")
    assert evidence["counts"]["total"] == 1
    assert evidence["records"][0]["validation"]["passed"] is True
    outcome = store.inspect(intent_id)
    assert any(row["record_id"] == validation["evidence_ref"]
               and row["source"] == "ozagia.outcomes.validation"
               for row in outcome["evidence"])


def test_cli_validation_refuses_missing_or_unapplied_receipt(
        tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "validate-no-effect"
    store.submit_intent("Do nothing", intent_id=intent_id)

    exit_code = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "missing",
        "--root", str(root), "--json",
    ])
    assert exit_code == 2
    assert "outcomes.not_found" in capsys.readouterr().err
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 0

    work = store.add_work(intent_id, "Do nothing")
    attempt = store.start_attempt(intent_id, work["work_id"])
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    store.record_effect(
        intent_id, attempt["attempt_id"], "uncertain-effect",
        state_name="uncertain", target="module.py",
        expected_base=hashlib.sha256(b"before\n").hexdigest(),
        observed_receipt={"action_digest": "a" * 64},
        lease_generation=attempt["lease_generation"],
        revision_hash=attempt["revision_hash"],
    )
    exit_code = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "uncertain-effect",
        "--root", str(root), "--json",
    ])
    assert exit_code == 2
    assert "outcomes.invalid_state" in capsys.readouterr().err
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 0


def test_cli_accepts_reconciled_applied_and_rejects_stale_revision(
        tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "module.py")
    _git(root, "commit", "-qm", "validation base")

    store = OutcomeStore(root)
    intent_id = "validate-reconciled-effect"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    base = hashlib.sha256(target.read_bytes()).hexdigest()
    new_text = "value = 2\n"
    target.write_text(new_text, encoding="utf-8")
    new_hash = hashlib.sha256(new_text.encode()).hexdigest()
    store.record_effect(
        intent_id, attempt["attempt_id"], "reconciled-grant",
        state_name="reconciled", target="module.py", expected_base=base,
        observed_receipt={
            "action_digest": action_digest_for("module.py", base, new_text),
            "observed_base": base, "new_hash": new_hash,
            "resolution": "applied",
        },
        lease_generation=attempt["lease_generation"],
        revision_hash=attempt["revision_hash"],
    )

    validation_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "reconciled-grant",
        "--root", str(root), "--json",
    ])
    assert validation_exit == 0
    validation = json.loads(capsys.readouterr().out)
    assert validation["passed"] is True
    assert validation["revision_hash"] == attempt["revision_hash"]

    store.revise_intent(intent_id, "A different request")
    stale_exit = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", "reconciled-grant",
        "--root", str(root), "--json",
    ])
    assert stale_exit == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 1


def test_validation_journal_append_rechecks_revision_after_checks(
        tmp_path, monkeypatch, capsys):
    from ozagia.core.outcomes import EffectAdapter, EffectRequest
    from ozagia.core.outcomes import validation as validation_module

    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "module.py")
    _git(root, "commit", "-qm", "validation base")

    store = OutcomeStore(root)
    intent_id = "validate-revision-race"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    expected = hashlib.sha256(target.read_bytes()).hexdigest()
    new_text = "value = 2\n"
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent_id, attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=expected, new_text=new_text))

    args = [
        "validate", "--intent", intent_id, "--effect-key", effect.effect_key,
        "--root", str(root), "--idempotency-key", "validation-race-retry",
        "--observed-at", "1800000000000", "--json",
    ]
    assert outcomes_cli.main(args) == 0
    first_result = json.loads(capsys.readouterr().out)
    assert first_result["passed"] is True
    prior_evidence_ids = [
        row["record_id"] for row in store.inspect(intent_id)["evidence"]]
    assert prior_evidence_ids

    record_validation = validation_module.ES.record_validation

    def record_then_steer(*args, **kwargs):
        evidence = record_validation(*args, **kwargs)
        store.revise_intent(intent_id, "A newer request during validation")
        return evidence

    monkeypatch.setattr(validation_module.ES, "record_validation", record_then_steer)
    exit_code = outcomes_cli.main(args)
    assert exit_code == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert [row["record_id"] for row in store.inspect(intent_id)["evidence"]] == (
        prior_evidence_ids)
    assert store.inspect(intent_id)["intent"]["revision"] == 2
    evidence = read_evidence_store(root, kind="validation")
    assert evidence["counts"]["total"] == 1
    assert evidence["records"][0]["validation"]["artifact_digest"] == (
        hashlib.sha256(new_text.encode()).hexdigest())


def test_strict_validation_replays_prior_fingerprint_record(
        tmp_path, capsys):
    from ozagia.core.outcomes import EffectAdapter, EffectRequest, validate_effect

    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "module.py"
    target.write_text("value = 1\n", encoding="utf-8")
    _git(root, "add", "module.py")
    _git(root, "commit", "-qm", "validation base")

    store = OutcomeStore(root)
    intent_id = "validate-previous-fingerprint"
    store.submit_intent("Update module", intent_id=intent_id)
    work = store.add_work(intent_id, "Update module")
    attempt = store.start_attempt(intent_id, work["work_id"])
    expected = hashlib.sha256(target.read_bytes()).hexdigest()
    new_text = "value = 2\n"
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent_id, attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=expected, new_text=new_text))
    first = validate_effect(
        store, effect, require_current_revision=False,
        idempotency_key="historical-validation-key",
        observed_at=1_800_000_000_000)
    existing_evidence = [
        row["record_id"] for row in store.inspect(intent_id)["evidence"]]

    exit_code = outcomes_cli.main([
        "validate", "--intent", intent_id, "--effect-key", effect.effect_key,
        "--root", str(root), "--idempotency-key", "historical-validation-key",
        "--observed-at", "1800000000000", "--json",
    ])
    assert exit_code == 0
    replay = json.loads(capsys.readouterr().out)
    assert replay["duplicate"] is True
    assert replay["evidence_ref"] == first.evidence_ref
    assert [row["record_id"] for row in store.inspect(intent_id)["evidence"]] == (
        existing_evidence)
    assert read_evidence_store(root, kind="validation")["counts"]["total"] == 1
