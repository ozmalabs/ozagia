from __future__ import annotations

import base64
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes import telemetry_baseline
from ozagia.core.outcomes.measurements import SCHEMA as MEASUREMENT_SCHEMA
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.telemetry_baseline import (
    AggregateDownloadConfig,
    baseline_for_estimator,
    build_estimator_inputs,
    compare_pooled_to_local,
    import_local_aggregate_baseline,
    request_baseline_review,
    serialize_aggregate_baseline,
    sign_aggregate_baseline,
)
from ozagia.core.outcomes.telemetry_queue import MIN_COHORT_SIZE, prepare_batch
from ozagia.core.outcomes.telemetry_membership import (
    MIN_MEMBERS,
    sign_member_attestation,
    sign_roster,
    verify_and_record_membership,
)


def _observations(*, all_verified: bool = False) -> list[dict[str, object]]:
    return [{
        "intent_id": "local-intent",
        "run_id": f"run-{index}",
        "workflow_category": "coding",
        "status": ("verified" if all_verified or index % 2 == 0 else "failed"),
        "elapsed_ms": 120_000 + index * 1000,
        "active_ms": 90_000 + index * 1000,
        "input_tokens": 1200 + index,
        "output_tokens": 800 + index,
        "retries": index % 3,
        "provider_family": "openai",
        "model_family": "gpt",
        "model_version": "4.1",
    } for index in range(MIN_COHORT_SIZE)]


def _keys() -> tuple[bytes, bytes]:
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private, public


def _baseline_file(path: Path, *, private: bytes, payload: dict,
                   now_ms: int = 1000) -> None:
    envelope = sign_aggregate_baseline(
        payload, private, created_at_ms=now_ms,
        expires_at_ms=now_ms + 60_000)
    path.write_bytes(serialize_aggregate_baseline(envelope))


def _import(path: Path, public: bytes, *, enabled: bool = True,
            organization_allowed: bool = True, now_ms: int = 2000):
    return import_local_aggregate_baseline(
        path,
        AggregateDownloadConfig(
            enabled=enabled,
            organization_allowed=organization_allowed,
            trusted_public_keys=(public,),
        ),
        now_ms=now_ms,
    )


def _approve_gate(store: OutcomeStore, intent_id: str, gate_id: str) -> None:
    record = store.materialize().gates[gate_id]
    store.record_decision(
        intent_id, gate_id, "approved",
        revision_hash=record.payload["revision_hash"],
        action_digest=record.payload["action_digest"],
        target=record.payload["target"],
        expected_base=record.payload["expected_base"],
        policy_version=record.payload["policy_version"],
        evidence_refs=record.payload["evidence_refs"],
        idempotency_key=f"approve-{gate_id}",
    )


def _membership_keys():
    org_private, org_public = _keys()
    members = [_keys() for _ in range(MIN_MEMBERS)]
    return org_private, org_public, members


def _record_membership(store, intent_id, pooled, *, org_private, org_public,
                       members, period="2026-12", now_ms=3000):
    aggregate = pooled.aggregate()
    roster = sign_roster(
        "b" * 32, 1,
        [{
            "principal_id": f"{index + 1:032x}",
            "public_key_pem": member_public,
            "not_before_ms": 0,
            "expires_at_ms": 90_000,
            "revoked_at_ms": None,
        } for index, (_member_private, member_public) in enumerate(members)],
        org_private, created_at_ms=1_000, expires_at_ms=80_000)
    roster_sha256 = roster["signature"]["roster_sha256"]
    receipts = [sign_member_attestation(
        organization_id="b" * 32,
        roster_version=1,
        roster_sha256=roster_sha256,
        principal_id=f"{index + 1:032x}",
        member_private_key_pem=member_private,
        source_schema=aggregate["source_schema"],
        workflow_category=aggregate["workflow_category"],
        provider_family=aggregate["provider_family"],
        model_family=aggregate["model_family"],
        model_version=aggregate["model_version"],
        period=period,
        nonce=f"{index + 1:032x}",
        aggregate_sha256=pooled.artifact_sha256,
        issued_at_ms=2_000,
    ) for index, (member_private, _member_public) in enumerate(members)]
    return verify_and_record_membership(
        store, intent_id,
        roster_envelope=roster,
        pinned_organization_public_key_pem=org_public,
        attestations=receipts,
        cohort={name: aggregate[name] for name in (
            "source_schema", "workflow_category", "provider_family",
            "model_family", "model_version")},
        period=period,
        aggregate_sha256=pooled.artifact_sha256,
        now_ms=now_ms,
    )


def test_signed_aggregate_worker_interoperability_vector(tmp_path):
    fixture = json.loads((Path(__file__).parent / "fixtures"
                          / "telemetry_signed_aggregate_v1.json").read_bytes())
    envelope = fixture["envelope"]
    fixture_key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    private = fixture_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())
    public = fixture_key.public_key()
    assert public.public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw,
    ) == base64.b64decode(fixture["public_key_raw_base64"])
    public_pem = public.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    observations = [
        {**row, "provider_family": "local", "model_family": "local",
         "model_version": "3.8", "retries": 1, "elapsed_ms": 360_000,
         "active_ms": 90_000}
        for row in _observations()]
    payload = prepare_batch(observations, source_schema=MEASUREMENT_SCHEMA)["payload"]
    created = envelope["artifact"]["created_at_ms"]
    expires = envelope["artifact"]["expires_at_ms"]
    assert sign_aggregate_baseline(
        payload, private, created_at_ms=created, expires_at_ms=expires,
    ) == envelope
    # Worker GET emits this compact JSON in exactly the fixture's key order.
    encoded = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode()
    assert serialize_aggregate_baseline(envelope) == encoded
    artifact = tmp_path / "worker-response.json"
    artifact.write_bytes(encoded)
    pooled = _import(artifact, public_pem, now_ms=created)
    assert pooled.artifact_sha256 == envelope["signature"]["artifact_sha256"]
    assert pooled.publisher_key_id == envelope["signature"]["key_id"]
    assert pooled.aggregate() == envelope["artifact"]["aggregate"]
    with pytest.raises(OutcomeValidationError, match="not currently valid"):
        _import(artifact, public_pem, now_ms=expires)

    duplicate = encoded.replace(b'"model_version":',
                                b'"model_version":"ignored","model_version":')
    artifact.write_bytes(duplicate)
    with pytest.raises(OutcomeValidationError, match="duplicate keys"):
        _import(artifact, public_pem, now_ms=created)

    envelope["artifact"]["aggregate"]["model_version"] = "04.x"
    signed_json = json.dumps(envelope["artifact"], sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(signed_json.encode()).digest()
    envelope["signature"]["artifact_sha256"] = digest.hex()
    envelope["signature"]["signature"] = base64.b64encode(fixture_key.sign(
        b"ozagia.telemetry.aggregate.signature.v1\0" + digest)).decode("ascii")
    artifact.write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(OutcomeValidationError, match="model_version is unsupported"):
        _import(artifact, public_pem, now_ms=created)
    with pytest.raises(OutcomeValidationError, match="expiry is invalid"):
        sign_aggregate_baseline(
            payload, private, created_at_ms=(1 << 53) - 1,
            expires_at_ms=1 << 53)


def test_download_controls_are_independent_and_no_network_is_exposed(tmp_path):
    private, public = _keys()
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    artifact = tmp_path / "aggregate.json"
    _baseline_file(artifact, private=private, payload=payload)

    with pytest.raises(OutcomeValidationError, match="disabled locally"):
        _import(artifact, public, enabled=False)
    with pytest.raises(OutcomeValidationError, match="organization policy"):
        _import(artifact, public, organization_allowed=False)
    with pytest.raises(OutcomeValidationError, match="local regular file"):
        _import(Path("http://example.invalid/baseline.json"), public)


def test_local_import_requires_pinned_signature_validity_and_regular_file(
        tmp_path):
    private, public = _keys()
    _other_private, other_public = _keys()
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    artifact = tmp_path / "aggregate.json"
    _baseline_file(artifact, private=private, payload=payload)

    with pytest.raises(OutcomeValidationError, match="not locally trusted"):
        _import(artifact, other_public)
    with pytest.raises(OutcomeValidationError, match="not currently valid"):
        _import(artifact, public, now_ms=61_000)

    link = tmp_path / "linked.json"
    link.symlink_to(artifact)
    with pytest.raises(OutcomeValidationError, match="local regular file"):
        _import(link, public)

    envelope = json.loads(artifact.read_text(encoding="utf-8"))
    envelope["artifact"]["aggregate"]["verified_rate"] = "90-100%"
    artifact.write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(OutcomeValidationError, match="signature is for another"):
        _import(artifact, public)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO requires POSIX")
def test_local_import_rejects_fifo_without_waiting_for_a_writer(tmp_path, monkeypatch):
    _, public = _keys()
    fifo = tmp_path / "aggregate.fifo"
    os.mkfifo(fifo)
    open_file = os.open

    def checked_open(path, flags, *args, **kwargs):
        if path == fifo:
            assert flags & os.O_NONBLOCK
        return open_file(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", checked_open)
    with pytest.raises(OutcomeValidationError, match="not a regular file"):
        _import(fifo, public)


def test_comparison_requires_same_verified_cohort_and_gate_before_release(
        tmp_path):
    private, public = _keys()
    org_private, org_public, member_keys = _membership_keys()
    pooled_payload = prepare_batch(
        _observations(all_verified=True),
        source_schema=MEASUREMENT_SCHEMA)["payload"]
    local_payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    artifact = tmp_path / "aggregate.json"
    _baseline_file(artifact, private=private, payload=pooled_payload)
    config = AggregateDownloadConfig(
        enabled=True, organization_allowed=True,
        trusted_public_keys=(public,),
        trusted_membership_public_keys=(org_public,),
    )
    pooled = import_local_aggregate_baseline(artifact, config, now_ms=2000)
    comparison = compare_pooled_to_local(pooled, local_payload)
    report = comparison.report()
    assert report["baseline_use_allowed"] is False
    assert report["review_required"] is True
    assert report["metrics"]["verified_rate"] == {
        "pooled": "90-100%", "local": "50-74%",
        "intervals_overlap": False,
    }

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Review one signed pooled baseline", intent_id="baseline-review",
        now_ms=1_000)[
            "intent_id"]
    membership = _record_membership(
        store, intent, pooled, org_private=org_private,
        org_public=org_public, members=member_keys)
    with pytest.raises(OutcomeValidationError, match="until its exact review"):
        baseline_for_estimator(
            store, intent, "baseline-review-gate", pooled, comparison,
            config, membership_event_ref=membership.event_ref,
            membership_period="2026-12", now_ms=3000)

    gate = request_baseline_review(
        store, intent, "baseline-review-gate", pooled, comparison, config,
        membership_event_ref=membership.event_ref,
        membership_period="2026-12")
    assert gate["status"] == "pending"
    assert gate["baseline_use_allowed"] is False
    with pytest.raises(OutcomeValidationError, match="until its exact review"):
        baseline_for_estimator(
            store, intent, "baseline-review-gate", pooled, comparison,
            config, membership_event_ref=membership.event_ref,
            membership_period="2026-12", now_ms=3000)

    record = store.materialize().gates["baseline-review-gate"]
    assert record.payload["required"] is True
    _approve_gate(store, intent, "baseline-review-gate")
    store = OutcomeStore(root)
    released = baseline_for_estimator(
        store, intent, "baseline-review-gate", pooled, comparison,
        config, membership_event_ref=membership.event_ref,
        membership_period="2026-12", now_ms=3000)
    assert released.artifact_sha256 == pooled.artifact_sha256
    assert released.decision_ref
    assert released.aggregate()["verified_rate"] == "90-100%"

    estimator_inputs = build_estimator_inputs(
        store, intent, "baseline-review-gate", pooled, comparison, config,
        local_payload, membership_event_ref=membership.event_ref,
        membership_period="2026-12", now_ms=3000)
    assert estimator_inputs["estimator_use_allowed"] is True
    assert estimator_inputs["routing_decision"] is None
    assert estimator_inputs["local"]["verified_rate"] == "50-74%"
    assert estimator_inputs["pooled"]["verified_rate"] == "90-100%"
    assert estimator_inputs["conservative_bucket_envelope"][
        "verified_rate_percent"] == {"minimum": 50, "maximum": 100}
    reopened_inputs = build_estimator_inputs(
        OutcomeStore(root), intent, "baseline-review-gate", pooled,
        comparison, config, local_payload,
        membership_event_ref=membership.event_ref,
        membership_period="2026-12", now_ms=3000)
    assert reopened_inputs == estimator_inputs
    other_local_payload = prepare_batch(
        _observations(all_verified=True),
        source_schema=MEASUREMENT_SCHEMA)["payload"]
    with pytest.raises(OutcomeValidationError,
                       match="differs from the reviewed comparison"):
        build_estimator_inputs(
            store, intent, "baseline-review-gate", pooled, comparison,
            config, other_local_payload,
            membership_event_ref=membership.event_ref,
            membership_period="2026-12", now_ms=3000)
    with pytest.raises(OutcomeValidationError, match="expired"):
        build_estimator_inputs(
            store, intent, "baseline-review-gate", pooled, comparison,
            config, local_payload,
            membership_event_ref=membership.event_ref,
            membership_period="2026-12", now_ms=61_000)

    store.revise_intent(intent, "A changed intent revision")
    with pytest.raises(OutcomeValidationError, match="until its exact review"):
        baseline_for_estimator(
            store, intent, "baseline-review-gate", pooled, comparison,
            config, membership_event_ref=membership.event_ref,
            membership_period="2026-12", now_ms=3000)


@pytest.mark.parametrize(
    "change", ["tamper", "config", "revision", "membership_ref",
               "membership_period", "roster_key", "pooled_bucket", "pooled_expiry",
               "pooled_creation", "manifest_late_oversized",
               pytest.param("manifest_fifo", marks=pytest.mark.skipif(
                   not hasattr(os, "mkfifo"), reason="FIFO requires POSIX")),
               pytest.param("manifest_late_fifo", marks=pytest.mark.skipif(
                   not hasattr(os, "mkfifo"), reason="FIFO requires POSIX"))])
def test_approved_release_revalidates_manifest_config_and_revision(
        tmp_path, monkeypatch, change):
    private, public = _keys()
    org_private, org_public, member_keys = _membership_keys()
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    artifact = tmp_path / "aggregate.json"
    _baseline_file(artifact, private=private, payload=payload)
    config = AggregateDownloadConfig(
        enabled=True, organization_allowed=True,
        trusted_public_keys=(public,),
        trusted_membership_public_keys=(org_public,),
    )
    pooled = import_local_aggregate_baseline(artifact, config, now_ms=2000)
    comparison = compare_pooled_to_local(pooled, payload)
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Review baseline evidence", intent_id=f"review-{change}",
        now_ms=1_000)["intent_id"]
    membership = _record_membership(
        store, intent, pooled, org_private=org_private,
        org_public=org_public, members=member_keys)
    gate_id = f"gate-{change}"
    request_baseline_review(
        store, intent, gate_id, pooled, comparison, config,
        membership_event_ref=membership.event_ref,
        membership_period="2026-12")
    _approve_gate(store, intent, gate_id)

    changed_config = config
    changed_membership_ref = membership.event_ref
    changed_period = "2026-12"
    now_ms = 3000
    expected_error = None
    target = store.materialize().gates[gate_id].payload["target"]
    evidence_path = Path(store.root) / target
    if change == "tamper":
        evidence_path.write_text("{}", encoding="utf-8")
    elif change.startswith("manifest_"):
        status_for_gate = telemetry_baseline.gate_status
        open_file = os.open

        def checked_open(path, flags, *args, **kwargs):
            if Path(path) == evidence_path and not flags & os.O_WRONLY:
                assert flags & os.O_NONBLOCK
            return open_file(path, flags, *args, **kwargs)

        monkeypatch.setattr(os, "open", checked_open)
        if change == "manifest_fifo":
            evidence_path.unlink()
            os.mkfifo(evidence_path)
            cursor = store.materialize().cursor
            with pytest.raises(OutcomeValidationError, match="not a regular file"):
                request_baseline_review(
                    store, intent, gate_id, pooled, comparison, config,
                    membership_event_ref=membership.event_ref,
                    membership_period="2026-12")
            assert store.materialize().cursor == cursor
            assert status_for_gate(store, intent, gate_id, now_ms=now_ms).status == "stale"
            expected_error = "until its exact review"
        else:
            def swap_after_gate(*args, **kwargs):
                status = status_for_gate(*args, **kwargs)
                assert status.status == "approved"
                if change == "manifest_late_fifo":
                    evidence_path.unlink()
                    os.mkfifo(evidence_path)
                else:
                    os.truncate(evidence_path, telemetry_baseline.MAX_ARTIFACT_BYTES + 1)
                return status

            monkeypatch.setattr(telemetry_baseline, "gate_status", swap_after_gate)
            expected_error = ("not a regular file" if change == "manifest_late_fifo"
                              else "exceeds the byte limit")
    elif change == "config":
        changed_config = AggregateDownloadConfig(
            enabled=False, organization_allowed=True,
            trusted_public_keys=(public,),
            trusted_membership_public_keys=(org_public,),
        )
    elif change == "roster_key":
        _other_private, other_org_public = _keys()
        changed_config = AggregateDownloadConfig(
            enabled=True, organization_allowed=True,
            trusted_public_keys=(public,),
            trusted_membership_public_keys=(other_org_public,),
        )
    elif change == "membership_ref":
        changed_membership_ref = "not-a-release-event"
    elif change == "membership_period":
        changed_period = "2027-01"
    elif change == "pooled_bucket":
        artifact_cache = json.loads(pooled._artifact_json)
        artifact_cache["aggregate"]["verified_rate"] = "90-100%"
        pooled = replace(pooled, _artifact_json=json.dumps(
            artifact_cache, sort_keys=True, separators=(",", ":")))
        expected_error = "verified aggregate artifact binding changed"
        with pytest.raises(OutcomeValidationError, match=expected_error):
            compare_pooled_to_local(pooled, payload)
    elif change == "pooled_expiry":
        pooled = replace(pooled, expires_at_ms=pooled.expires_at_ms + 10_000)
        now_ms = 61_000
        expected_error = "verified aggregate artifact binding changed"
    elif change == "pooled_creation":
        pooled = replace(pooled, created_at_ms=pooled.created_at_ms - 100)
        expected_error = "verified aggregate artifact binding changed"
    else:
        store.revise_intent(intent, "Revision changed after review")

    with pytest.raises(OutcomeValidationError, match=expected_error):
        baseline_for_estimator(
            store, intent, gate_id, pooled, comparison,
            changed_config, membership_event_ref=changed_membership_ref,
            membership_period=changed_period, now_ms=now_ms)


def test_changed_download_policy_and_unprepared_local_payload_fail_closed(
        tmp_path):
    private, public = _keys()
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    artifact = tmp_path / "aggregate.json"
    _baseline_file(artifact, private=private, payload=payload)
    config = AggregateDownloadConfig(
        enabled=True, organization_allowed=True,
        trusted_public_keys=(public,),
    )
    pooled = import_local_aggregate_baseline(artifact, config, now_ms=2000)
    with pytest.raises(OutcomeValidationError, match="unchanged prepare_batch"):
        compare_pooled_to_local(pooled, dict(payload))

    changed = AggregateDownloadConfig(
        enabled=False, organization_allowed=True,
        trusted_public_keys=(public,),
    )
    comparison = compare_pooled_to_local(pooled, payload)
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Review with current download policy", intent_id="policy-change")['intent_id']
    with pytest.raises(OutcomeValidationError, match="disabled locally"):
        request_baseline_review(
            store, intent, "baseline-policy-gate", pooled, comparison, changed,
            membership_event_ref="missing-release",
            membership_period="2026-12")


def test_pooled_artifact_from_an_unpinned_key_never_reaches_gate(tmp_path):
    private, _public = _keys()
    payload = prepare_batch(
        _observations(), source_schema=MEASUREMENT_SCHEMA)["payload"]
    artifact = tmp_path / "aggregate.json"
    _baseline_file(artifact, private=private, payload=payload)
    config = AggregateDownloadConfig(
        enabled=True, organization_allowed=True,
        trusted_public_keys=(),
    )
    with pytest.raises(OutcomeValidationError, match="no aggregate publisher"):
        import_local_aggregate_baseline(artifact, config, now_ms=2000)
