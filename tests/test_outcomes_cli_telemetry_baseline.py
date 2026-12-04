from __future__ import annotations

from pathlib import Path
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.measurements import SCHEMA as SOURCE_SCHEMA
from ozagia.core.outcomes.telemetry_baseline import (
    serialize_aggregate_baseline, sign_aggregate_baseline,
)
from ozagia.core.outcomes.telemetry_membership import (
    MIN_MEMBERS, sign_member_attestation, sign_roster,
)
from ozagia.core.outcomes.telemetry_queue import prepare_batch
from ozagia.core.outcomes.gates import gate_status
from ozagia.integrations.outcomes.telemetry_baseline_config import CONFIG_SCHEMA
from ozagia.outcomes_cli import _read_strict_json, main


def test_strict_telemetry_json_rejects_duplicate_keys_and_symlinks(
        tmp_path: Path) -> None:
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text('{"observations": [], "observations": []}',
                         encoding="utf-8")
    with pytest.raises(OutcomeValidationError, match="unique-key"):
        _read_strict_json(str(duplicate), 1024, "fixture")

    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(OutcomeValidationError, match="cannot read"):
        _read_strict_json(str(link), 1024, "fixture")

    fifo = tmp_path / "fifo.json"
    import os
    os.mkfifo(fifo)
    with pytest.raises(OutcomeValidationError):
        _read_strict_json(str(fifo), 1024, "fixture")

    nested = tmp_path / "nested.json"
    nested.write_text("[" * 65 + "0" + "]" * 65, encoding="utf-8")
    with pytest.raises(OutcomeValidationError, match="nesting"):
        _read_strict_json(str(nested), 1024, "fixture")


def test_review_commands_are_registered_and_require_explicit_inputs(
        capsys) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["telemetry-baseline-review"])
    assert raised.value.code == 2
    assert "--membership-bundle-file" in capsys.readouterr().err

    with pytest.raises(SystemExit) as raised:
        main(["telemetry-estimator-inputs"])
    assert raised.value.code == 2
    assert "--membership-event-ref" in capsys.readouterr().err


def _key_pair():
    key = Ed25519PrivateKey.generate()
    return (
        key.private_bytes(serialization.Encoding.PEM,
                          serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()),
        key.public_key().public_bytes(serialization.Encoding.PEM,
                                      serialization.PublicFormat.SubjectPublicKeyInfo),
    )


def _observations():
    return [{
        "intent_id": "local-intent", "run_id": f"run-{i}",
        "workflow_category": "coding",
        "status": "verified" if i % 2 == 0 else "failed",
        "elapsed_ms": 120_000 + i * 1000, "active_ms": 90_000 + i * 1000,
        "input_tokens": 1200 + i, "output_tokens": 800 + i,
        "retries": i % 3, "provider_family": "openai",
        "model_family": "gpt", "model_version": "4.1",
    } for i in range(MIN_MEMBERS)]


def test_local_review_approval_and_estimator_flow(
        tmp_path: Path, monkeypatch, capsys) -> None:
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Review aggregate", intent_id="review-intent")["intent_id"]
    publisher_private, publisher_public = _key_pair()
    org_private, org_public = _key_pair()
    members = [_key_pair() for _ in range(MIN_MEMBERS)]
    obs = _observations()
    prepared = prepare_batch(obs, source_schema=SOURCE_SCHEMA)["payload"]
    envelope = sign_aggregate_baseline(
        prepared, publisher_private, created_at_ms=1_000, expires_at_ms=100_000)
    artifact = tmp_path / "aggregate.json"
    artifact.write_bytes(serialize_aggregate_baseline(envelope))
    observation_file = tmp_path / "observations.json"
    observation_file.write_text(json.dumps({"source_schema": SOURCE_SCHEMA,
                                            "observations": obs}), encoding="utf-8")
    config = tmp_path / "config.json"
    (tmp_path / "publisher.pem").write_bytes(publisher_public)
    (tmp_path / "organization.pem").write_bytes(org_public)
    config.write_text(json.dumps({
        "schema": CONFIG_SCHEMA, "enabled": True, "organization_allowed": True,
        "trusted_public_keys": ["publisher.pem"],
        "trusted_membership_public_keys": ["organization.pem"],
        "allowed_workflow_categories": ["coding"],
    }), encoding="utf-8")
    roster = sign_roster("b" * 32, 1, [{
        "principal_id": f"{i + 1:032x}", "public_key_pem": member_public,
        "not_before_ms": 0, "expires_at_ms": 90_000, "revoked_at_ms": None,
    } for i, (_member_private, member_public) in enumerate(members)],
        org_private, created_at_ms=1_000, expires_at_ms=80_000)
    roster_sha = roster["signature"]["roster_sha256"]
    attestations = [sign_member_attestation(
        organization_id="b" * 32, roster_version=1, roster_sha256=roster_sha,
        principal_id=f"{i + 1:032x}", member_private_key_pem=private,
        source_schema=prepared["source_schema"],
        workflow_category=prepared["workflow_category"],
        provider_family=prepared["provider_family"], model_family=prepared["model_family"],
        model_version=prepared["model_version"], period="2026-12",
        nonce=f"{i + 1:032x}", aggregate_sha256=envelope["signature"]["artifact_sha256"],
        issued_at_ms=2_000)
        for i, (private, _public) in enumerate(members)]
    bundle = tmp_path / "membership.json"
    bundle.write_text(json.dumps({"roster": roster, "attestations": attestations}),
                      encoding="utf-8")
    common = ["--root", str(root), "--intent", intent, "--config-file", str(config),
              "--aggregate-file", str(artifact), "--observations-file", str(observation_file),
              "--period", "2026-12", "--now-ms", "3000", "--json"]

    # A cohort mismatch is rejected before the project state directory is made.
    changed = json.loads(observation_file.read_text(encoding="utf-8"))
    for row in changed["observations"]:
        row["model_family"] = "other"
    observation_file.write_text(json.dumps(changed), encoding="utf-8")
    before = len(store.materialize().records)
    assert main(["telemetry-baseline-review", *common, "--gate-id", "review-gate",
                 "--membership-bundle-file", str(bundle)]) == 2
    assert len(store.materialize().records) == before
    changed["observations"] = obs
    observation_file.write_text(json.dumps(changed), encoding="utf-8")

    assert main(["telemetry-baseline-review", *common, "--gate-id", "review-gate",
                 "--membership-bundle-file", str(bundle)]) == 0
    review_output = capsys.readouterr().out
    review = json.loads(review_output)
    assert review["status"] == "pending"
    assert review["baseline_use_allowed"] is False
    assert all(f"{i + 1:032x}" not in review_output for i in range(MIN_MEMBERS))
    assert gate_status(store, intent, "review-gate", now_ms=3000).status == "pending"

    monkeypatch.setattr("ozagia.outcomes_cli._confirm_local_decision",
                        lambda *_args: "test-local-tty")
    assert main(["decision-record", "--root", str(root), "--intent", intent,
                 "--gate-id", "review-gate", "--decision", "approved", "--json"]) == 0
    capsys.readouterr()
    status = gate_status(store, intent, "review-gate")
    assert status.status == "approved", status
    release_ref = review["membership_event_ref"]
    estimator_args = ["telemetry-estimator-inputs", *common,
                      "--gate-id", "review-gate", "--membership-event-ref", release_ref]
    assert main(estimator_args) == 0
    estimator = json.loads(capsys.readouterr().out)
    assert estimator["estimator_use_allowed"] is True
    assert "routing" not in estimator

    for row in changed["observations"]:
        row["elapsed_ms"] += 600_000
    observation_file.write_text(json.dumps(changed), encoding="utf-8")
    assert main(estimator_args) == 2
    capsys.readouterr()

    # A changed policy cannot use the same approved review.
    changed["observations"] = obs
    observation_file.write_text(json.dumps(changed), encoding="utf-8")
    modified_config = json.loads(config.read_text(encoding="utf-8"))
    modified_config["enabled"] = False
    config.write_text(json.dumps(modified_config), encoding="utf-8")
    assert main(estimator_args) == 2
    capsys.readouterr()

    config.write_text(json.dumps({**modified_config, "enabled": True}),
                      encoding="utf-8")
    artifact.write_bytes(b"tampered")
    assert main(estimator_args) == 2
    capsys.readouterr()
