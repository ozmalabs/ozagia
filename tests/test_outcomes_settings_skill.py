from __future__ import annotations

import base64
import io
import json
import stat
from pathlib import Path

import pytest

import ozagia.outcomes_cli as outcomes_cli

from ozagia.core.outcomes.errors import (
    OutcomeNotFoundError, OutcomeStaleError, OutcomeValidationError,
)
from ozagia.core.outcomes.errors import OutcomeConflictError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.outcomes.settings_skill import (
    TRUSTED_SETTINGS_POLICY_REF,
    apply_settings,
    cleanup_settings_artifact,
    create_settings_gate,
    EVENT_ARTIFACT_CLEANUP_STARTED,
    RETENTION_SCHEMA,
    preview_settings,
    rollback_settings,
)


def _store(root: Path) -> tuple[OutcomeStore, str, str]:
    store = OutcomeStore(root, clock=lambda: 1000)
    submitted = store.submit_intent(
        "Set the selected model default", intent_id="intent-settings",
        principal="operator", idempotency_key="intent-settings")
    return store, submitted["intent_id"], submitted["revision_hash"]


def _decision(store: OutcomeStore, intent: str, tx: str, operation: str,
              gate_id: str) -> str:
    gate = create_settings_gate(
        store, intent, tx, gate_id, operation=operation)
    result = store.record_decision(
        intent, gate_id, "approved", action_digest=gate["action_digest"],
        target=f"settings:{tx}:{operation}",
        expected_base=gate["expected_base"], policy_version=gate["policy_ref"],
        revision_hash=store.materialize().intent(intent).revision_hash)
    return result["decision_ref"]


def _prepare(root: Path, *, initial: str = "[ui]\ntheme = \"auto\"\n"):
    config = root / "ozagia" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    if initial is not None:
        config.write_text(initial, encoding="utf-8")
    store, intent, revision = _store(root)
    preview = preview_settings(
        store, intent, "transaction-one", {
            "models.default": "secret-model-id",
            "resources.sample_s": 3.5,
        },
        policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    return store, intent, revision, config, preview


def test_preview_keeps_raw_values_in_owner_only_artifact_not_journal(tmp_path: Path):
    store, intent, _revision, _config, preview = _prepare(tmp_path)
    journal = store.journal.read_bytes()
    assert b"secret-model-id" not in journal
    assert preview["preimage_sha256"] in journal.decode()
    assert preview["artifact_ref"] == "settings/transaction-one.json"
    artifact = store.directory / preview["artifact_ref"]
    assert artifact.read_text(encoding="utf-8").find("secret-model-id") >= 0
    assert stat.S_IMODE(artifact.stat().st_mode) == 0o600
    assert stat.S_IMODE(artifact.parent.stat().st_mode) == 0o700


def test_approved_apply_and_exact_rollback_survive_store_restart(tmp_path: Path):
    store, intent, _revision, config, preview = _prepare(tmp_path)
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    result = apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert result["state"] == "applied"
    assert result["after_sha256"] == preview["proposal_sha256"]
    assert "secret-model-id" in config.read_text(encoding="utf-8")

    reopened = OutcomeStore(tmp_path, clock=lambda: 1000)
    assert apply_settings(
        reopened, intent, "transaction-one", apply_ref,
        policy_ref=TRUSTED_SETTINGS_POLICY_REF)["duplicate"] is True
    rollback_ref = _decision(
        reopened, intent, "transaction-one", "rollback", "gate-rollback")
    rolled = rollback_settings(
        reopened, intent, "transaction-one", rollback_ref,
        policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert rolled["state"] == "rolled_back"
    assert config.read_bytes() == b"[ui]\ntheme = \"auto\"\n"
    assert rollback_settings(
        OutcomeStore(tmp_path), intent, "transaction-one", rollback_ref,
        policy_ref=TRUSTED_SETTINGS_POLICY_REF)["duplicate"] is True


def test_rejected_decision_cannot_apply_and_stale_preimage_is_preserved(tmp_path: Path):
    store, intent, revision, config, _preview = _prepare(tmp_path)
    gate = create_settings_gate(
        store, intent, "transaction-one", "gate-apply", operation="apply")
    rejected = store.record_decision(
        intent, "gate-apply", "rejected", action_digest=gate["action_digest"],
        target="settings:transaction-one:apply", expected_base=gate["expected_base"],
        policy_version=gate["policy_ref"], revision_hash=revision)
    with pytest.raises(OutcomeStaleError, match="approved"):
        apply_settings(store, intent, "transaction-one", rejected["decision_ref"],
                        policy_ref=TRUSTED_SETTINGS_POLICY_REF)

    approved = store.record_decision(
        intent, "gate-apply", "approved", action_digest=gate["action_digest"],
        target="settings:transaction-one:apply", expected_base=gate["expected_base"],
        policy_version=gate["policy_ref"], revision_hash=revision)
    with pytest.raises(OutcomeValidationError, match="trusted operator-approval"):
        apply_settings(store, intent, "transaction-one", approved["decision_ref"],
                       policy_ref="untrusted-policy-after-change-v2")
    assert "secret-model-id" not in config.read_text(encoding="utf-8")
    config.write_text('[ui]\ntheme = "light"\n', encoding="utf-8")
    current = config.read_bytes()
    with pytest.raises(OutcomeStaleError, match="changed after preview"):
        apply_settings(store, intent, "transaction-one", approved["decision_ref"],
                        policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert config.read_bytes() == current


def test_settings_bundle_cannot_choose_or_remove_its_own_approval_policy(
        tmp_path: Path):
    from ozagia.integrations.outcomes.settings_skill import (
        create_settings_gate, preview_settings,
    )

    store, intent, _revision = _store(tmp_path)
    # The proposed project values cannot nominate a weaker policy authority.
    with pytest.raises(OutcomeValidationError, match="trusted operator-approval"):
        preview_settings(
            store, intent, "self-authorizing", {"models.local_only": True},
            policy_ref="no-approval-required")

    preview_settings(
        store, intent, "bounded-settings", {"models.local_only": True},
        policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    gate = create_settings_gate(
        store, intent, "bounded-settings", "mandatory-settings-gate",
        operation="apply")
    assert gate["record"]["payload"]["required"] is True
    assert gate["policy_ref"] == TRUSTED_SETTINGS_POLICY_REF
    with pytest.raises(OutcomeNotFoundError, match="decision does not exist"):
        apply_settings(
            store, intent, "bounded-settings", "unapproved-decision",
            policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert not (tmp_path / "ozagia" / "config.toml").exists()


def test_later_rejection_supersedes_an_earlier_approval(tmp_path: Path):
    store, intent, revision, _config, _preview = _prepare(tmp_path)
    gate = create_settings_gate(
        store, intent, "transaction-one", "gate-apply", operation="apply")
    kwargs = {
        "action_digest": gate["action_digest"],
        "target": "settings:transaction-one:apply",
        "expected_base": gate["expected_base"],
        "policy_version": gate["policy_ref"],
        "revision_hash": revision,
    }
    approved = store.record_decision(intent, "gate-apply", "approved", **kwargs)
    rejected = store.record_decision(intent, "gate-apply", "rejected", **kwargs)
    with pytest.raises(OutcomeStaleError, match="superseded"):
        apply_settings(store, intent, "transaction-one", approved["decision_ref"],
                        policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    with pytest.raises(OutcomeStaleError, match="approved"):
        apply_settings(store, intent, "transaction-one", rejected["decision_ref"],
                        policy_ref=TRUSTED_SETTINGS_POLICY_REF)


def test_journaled_start_without_exact_approved_gate_fails_replay_projection(
        tmp_path: Path):
    from ozagia.integrations.outcomes import settings_skill as Skill

    store, intent, revision, _config, preview = _prepare(tmp_path)
    store.append_event(intent, Skill.EVENT_APPLY_STARTED, {
        "schema": Skill.SCHEMA,
        "transaction_id": "transaction-one",
        "operation": "apply",
        "revision_hash": revision,
        "preimage_sha256": preview["preimage_sha256"],
        "proposal_sha256": preview["proposal_sha256"],
        "artifact_ref": preview["artifact_ref"],
        "decision_ref": "decision-forged",
    }, expected_revision_hash=revision, idempotency_key="forged-settings-start")

    with pytest.raises(OutcomeValidationError, match="prior approved decision"):
        create_settings_gate(
            store, intent, "transaction-one", "gate-apply", operation="apply")


def test_started_write_can_be_reconciled_after_intent_revision_changes(
        tmp_path: Path):
    from ozagia.core import settings as Settings
    from ozagia.integrations.outcomes import settings_skill as Skill

    store, intent, _revision, config, preview = _prepare(tmp_path)
    decision_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    approval = Skill._approved_decision(
        store, intent, "transaction-one", decision_ref, "apply")
    Skill._append_operation_event(
        store, intent, "transaction-one", Skill.EVENT_APPLY_STARTED, approval)
    store.record_decision(
        intent, "gate-apply", "rejected",
        action_digest=approval["action_digests"]["apply"],
        target="settings:transaction-one:apply",
        expected_base=approval["preimage_sha256"],
        policy_version=approval["policy_ref"],
        revision_hash=approval["revision_hash"])
    artifact = json.loads((store.directory / preview["artifact_ref"]).read_text())
    Settings.set_values_if_digest(
        store.root, artifact["values"], preview["preimage_sha256"],
        expected_proposal_sha256=preview["proposal_sha256"])
    store.revise_intent(intent, "Keep the selected model default", reason="steer")

    recovered = apply_settings(store, intent, "transaction-one", decision_ref,
                              policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert recovered["state"] == "applied"
    assert recovered["duplicate"] is True
    assert "secret-model-id" in config.read_text(encoding="utf-8")



def test_started_rollback_reconciles_after_revision_and_decision_change(
        tmp_path: Path):
    from ozagia.core import settings as Settings
    from ozagia.integrations.outcomes import settings_skill as Skill

    store, intent, _revision, config, preview = _prepare(tmp_path)
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    rollback_ref = _decision(
        store, intent, "transaction-one", "rollback", "gate-rollback")
    approval = Skill._approved_decision(
        store, intent, "transaction-one", rollback_ref, "rollback")
    Skill._append_operation_event(
        store, intent, "transaction-one", Skill.EVENT_ROLLBACK_STARTED, approval)
    artifact = json.loads((store.directory / preview["artifact_ref"]).read_text())
    preimage = base64.b64decode(artifact["preimage_b64"])
    Settings.restore_repo_bytes_if_digest(
        store.root, preimage, preview["proposal_sha256"],
        expected_restored_sha256=preview["preimage_sha256"],
        restore_exists=artifact["preimage_exists"])
    store.record_decision(
        intent, "gate-rollback", "rejected",
        action_digest=approval["action_digests"]["rollback"],
        target="settings:transaction-one:rollback",
        expected_base=approval["proposal_sha256"],
        policy_version=approval["policy_ref"],
        revision_hash=approval["revision_hash"])
    store.revise_intent(intent, "Keep the selected model default", reason="steer")

    recovered = rollback_settings(store, intent, "transaction-one", rollback_ref,
                      policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert recovered["state"] == "rolled_back"
    assert recovered["duplicate"] is True
    assert config.read_text(encoding="utf-8").find("secret-model-id") == -1


def test_settings_artifact_is_retained_until_resolved_window_expires(
        tmp_path: Path):
    store, intent, _revision, _config, preview = _prepare(tmp_path)
    early = cleanup_settings_artifact(
        store, intent, "transaction-one", now_ms=10_000,
        retention_ms=100)
    assert early["state"] == "retained"
    assert early["reason"] == "transaction is unresolved"
    assert (store.directory / preview["artifact_ref"]).is_file()

    decision = _decision(
        store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", decision,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    before_expiry = cleanup_settings_artifact(
        store, intent, "transaction-one", now_ms=1099,
        retention_ms=100)
    assert before_expiry["state"] == "retained"
    assert before_expiry["eligible_at_ms"] == 1100
    assert (store.directory / preview["artifact_ref"]).is_file()


@pytest.mark.parametrize("already_unlinked", [False, True])
def test_settings_artifact_cleanup_retries_after_restart_and_is_idempotent(
        tmp_path: Path, already_unlinked: bool):
    store, intent, _revision, _config, preview = _prepare(tmp_path)
    decision = _decision(
        store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", decision,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)

    # Simulate a crash after the durable start marker and before unlink.
    start_data = {
        "schema": RETENTION_SCHEMA,
        "transaction_id": "transaction-one",
        "intent_id": intent,
        "artifact_ref": preview["artifact_ref"],
        "resolution_ref": next(
            record.record_id for record in reversed(store.materialize().records)
            if record.event == "event.appended"
            and record.payload.get("kind") == "settings.applied"),
        "retention_ms": 100,
        "eligible_at_ms": 1100,
    }
    store.append_event(
        intent, EVENT_ARTIFACT_CLEANUP_STARTED, start_data,
        idempotency_key="settings:transaction-one:artifact-cleanup-started",
        now_ms=1100)
    if already_unlinked:
        # Simulate a process crash after unlink/fsync but before the completion
        # receipt could be appended.
        (store.directory / preview["artifact_ref"]).unlink()
    reopened = OutcomeStore(tmp_path, clock=lambda: 1000)
    first = cleanup_settings_artifact(
        reopened, intent, "transaction-one", now_ms=1101,
        retention_ms=100)
    assert first["state"] == "cleaned"
    assert first["duplicate"] is False
    assert not (reopened.directory / preview["artifact_ref"]).exists()

    retry = cleanup_settings_artifact(
        OutcomeStore(tmp_path, clock=lambda: 1000), intent,
        "transaction-one", now_ms=1200, retention_ms=100)
    assert retry["state"] == "cleaned"
    assert retry["duplicate"] is True
    assert not retry["artifact_present"]
    with pytest.raises(OutcomeConflictError, match="cleanup has started"):
        create_settings_gate(
            reopened, intent, "transaction-one", "late-rollback",
            operation="rollback")


def test_settings_artifact_cleanup_preserves_rollback_started_transaction(
        tmp_path: Path):
    from ozagia.integrations.outcomes import settings_skill as Skill

    store, intent, _revision, _config, preview = _prepare(tmp_path)
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    rollback_ref = _decision(
        store, intent, "transaction-one", "rollback", "gate-rollback")
    approval = Skill._approved_decision(
        store, intent, "transaction-one", rollback_ref, "rollback")
    Skill._append_operation_event(
        store, intent, "transaction-one", Skill.EVENT_ROLLBACK_STARTED, approval)

    result = cleanup_settings_artifact(
        store, intent, "transaction-one", now_ms=10_000,
        retention_ms=1)
    assert result["state"] == "retained"
    assert result["reason"] == "transaction is unresolved"
    assert (store.directory / preview["artifact_ref"]).is_file()


def test_settings_artifact_cleanup_keeps_open_or_approved_rollback_gate(
        tmp_path: Path):
    store, intent, _revision, _config, preview = _prepare(tmp_path)
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    gate = create_settings_gate(
        store, intent, "transaction-one", "gate-rollback", operation="rollback")
    fields = {
        "revision_hash": preview["revision_hash"],
        "action_digest": gate["action_digest"],
        "target": "settings:transaction-one:rollback",
        "expected_base": preview["proposal_sha256"],
        "policy_version": gate["policy_ref"],
    }
    approved = store.record_decision(
        intent, "gate-rollback", "approved", **fields)
    retained = cleanup_settings_artifact(
        store, intent, "transaction-one", now_ms=2000, retention_ms=1)
    assert retained["state"] == "retained"
    assert retained["reason"] == "a rollback gate remains open"
    assert (store.directory / preview["artifact_ref"]).is_file()

    store.record_decision(intent, "gate-rollback", "rejected", **fields)
    cleaned = cleanup_settings_artifact(
        store, intent, "transaction-one", now_ms=2001, retention_ms=1)
    assert cleaned["state"] == "cleaned"
    assert approved["decision_ref"]


def test_settings_artifact_cleanup_never_follows_or_deletes_symlinks(
        tmp_path: Path):
    store, intent, _revision, _config, preview = _prepare(tmp_path)
    decision = _decision(
        store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", decision,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    artifact = store.directory / preview["artifact_ref"]
    victim = tmp_path / "keep-me.json"
    victim.write_text("do not delete", encoding="utf-8")
    artifact.unlink()
    artifact.symlink_to(victim)

    with pytest.raises(OutcomeValidationError, match="symlink|escapes"):
        cleanup_settings_artifact(
            store, intent, "transaction-one", now_ms=2000, retention_ms=1)
    assert victim.read_text(encoding="utf-8") == "do not delete"
    assert artifact.is_symlink()

def test_rollback_of_transaction_created_file_restores_absence(tmp_path: Path):
    store, intent, _revision, config, _preview = _prepare(tmp_path, initial=None)
    assert not config.exists()
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    rollback_ref = _decision(
        store, intent, "transaction-one", "rollback", "gate-rollback")
    rollback_settings(store, intent, "transaction-one", rollback_ref,
                      policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert not config.exists()


def test_rollback_recovery_distinguishes_empty_file_from_absence(tmp_path: Path):
    from ozagia.integrations.outcomes import settings_skill as Skill

    store, intent, _revision, config, preview = _prepare(tmp_path, initial="")
    assert config.exists() and config.read_bytes() == b""
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    rollback_ref = _decision(
        store, intent, "transaction-one", "rollback", "gate-rollback")
    approval = Skill._approved_decision(
        store, intent, "transaction-one", rollback_ref, "rollback")
    Skill._append_operation_event(
        store, intent, "transaction-one", Skill.EVENT_ROLLBACK_STARTED, approval)

    # Missing and empty config files have the same byte digest. Recovery must
    # check existence as well as the digest before certifying a rollback.
    config.unlink()
    with pytest.raises(OutcomeStaleError, match="changed after apply"):
        rollback_settings(store, intent, "transaction-one", rollback_ref,
                          policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    events = Skill._transaction_events(store, intent, "transaction-one")
    assert not any(item["kind"] == Skill.EVENT_ROLLED_BACK for item in events)
    assert not config.exists()


def test_terminal_receipt_binds_file_existence(tmp_path: Path):
    from ozagia.integrations.outcomes import settings_skill as Skill

    store, intent, _revision, _config, _preview = _prepare(tmp_path)
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    applied = next(item for item in Skill._transaction_events(
        store, intent, "transaction-one") if item["kind"] == Skill.EVENT_APPLIED)
    assert applied["data"]["after_exists"] is True


def test_duplicate_preview_is_idempotent_after_apply(tmp_path: Path):
    store, intent, _revision, _config, first = _prepare(tmp_path)
    apply_ref = _decision(store, intent, "transaction-one", "apply", "gate-apply")
    apply_settings(store, intent, "transaction-one", apply_ref,
                   policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    duplicate = preview_settings(
        OutcomeStore(tmp_path), intent, "transaction-one",
        {"models.default": "secret-model-id", "resources.sample_s": 3.5},
        policy_ref=TRUSTED_SETTINGS_POLICY_REF)
    assert duplicate["duplicate"] is True
    assert duplicate["proposal_sha256"] == first["proposal_sha256"]


def test_cli_settings_flow_uses_explicit_gate_and_decision(tmp_path: Path,
                                                          capsys,
                                                          monkeypatch) -> None:
    from ozagia.outcomes_cli import main

    root = tmp_path
    store, intent, _revision = _store(root)
    values_file = root / "proposal.json"
    values_file.write_text(
        json.dumps({"models.default": "secret-model-id"}), encoding="utf-8")
    common = ["--root", str(root), "--json"]

    assert main(["settings-preview", *common, "--intent", intent,
                 "--transaction", "transaction-cli", "--values-file",
                 str(values_file), "--policy-ref", TRUSTED_SETTINGS_POLICY_REF]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert "secret-model-id" in preview["diff"]

    assert main(["settings-gate", *common, "--intent", intent,
                 "--transaction", "transaction-cli", "--gate-id", "gate-cli-apply",
                 "--operation", "apply"]) == 0
    json.loads(capsys.readouterr().out)
    class TTYInput(io.StringIO):
        def isatty(self) -> bool:
            return True

    class TTYOutput:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def isatty(self) -> bool:
            return True

        def write(self, value):
            return self.wrapped.write(value)

        def flush(self):
            return self.wrapped.flush()

    monkeypatch.setattr(outcomes_cli.sys, "stdin", TTYInput(
        "APPROVE gate-cli-apply\nAPPROVE gate-cli-rollback\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        TTYOutput(outcomes_cli.sys.stderr))
    assert main(["decision-record", *common, "--intent", intent,
                 "--gate-id", "gate-cli-apply", "--decision", "approved"]) == 0
    decision = json.loads(capsys.readouterr().out)["decision_ref"]
    assert main(["settings-apply", *common, "--intent", intent,
                 "--transaction", "transaction-cli", "--decision-ref", decision,
                 "--policy-ref", TRUSTED_SETTINGS_POLICY_REF]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "applied"

    assert main(["settings-gate", *common, "--intent", intent,
                 "--transaction", "transaction-cli", "--gate-id", "gate-cli-rollback",
                 "--operation", "rollback"]) == 0
    capsys.readouterr()
    assert main(["decision-record", *common, "--intent", intent,
                 "--gate-id", "gate-cli-rollback", "--decision", "approved"]) == 0
    rollback_decision = json.loads(capsys.readouterr().out)["decision_ref"]
    assert main(["settings-rollback", *common, "--intent", intent,
                 "--transaction", "transaction-cli",
                 "--decision-ref", rollback_decision,
                 "--policy-ref", TRUSTED_SETTINGS_POLICY_REF]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "rolled_back"
    raw_journal = store.journal.read_bytes()
    assert b"secret-model-id" not in raw_journal
