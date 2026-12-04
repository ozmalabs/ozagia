from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ozagia.core import contracts as C
from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.errors import (
    OutcomeIntegrityError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.expertise import (
    define_expertise,
    project_expertise,
)
from ozagia.core.outcomes.expertise_eval import (
    project_fetched_package_comparisons,
    record_fetched_package_comparison,
    record_held_out_case_evidence,
)
from ozagia.core.outcomes.expertise_package import (
    export_expertise_package,
    import_expertise_package,
    import_signed_expertise_package,
)
from ozagia.core.outcomes.expertise_package_signing import sign_expertise_package
from ozagia.core.outcomes.state import replay_records
from ozagia.core.outcomes.store import OutcomeStore


def _keys():
    ed25519 = pytest.importorskip(
        "cryptography.hazmat.primitives.asymmetric.ed25519")
    serialization = pytest.importorskip(
        "cryptography.hazmat.primitives.serialization")
    private = ed25519.Ed25519PrivateKey.generate()
    private_pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption())
    public_pem = private.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo)
    return private_pem, public_pem


def _imported_package(root: Path, *, signed: bool = True):
    source_root = root / "source"
    source_root.mkdir(parents=True)
    source = OutcomeStore(source_root)
    source_intent = source.submit_intent(
        "Prepare bounded review expertise", intent_id="source-intent")[
            "intent_id"]
    define_expertise(
        source, source_intent, "review-guide", 1,
        "Check the requested behavior.\n"
        "Run the acceptance checks and report uncertainty.\n",
        scope_ref=source_intent,
        provenance_refs=["source:accepted-review-method"],
        applicability={})
    package = export_expertise_package(
        source, source_intent, "review-guide", 1)

    recipient_root = root / "recipient"
    recipient_root.mkdir()
    recipient = OutcomeStore(recipient_root)
    intent_id = recipient.submit_intent(
        "Evaluate imported review expertise", intent_id="recipient-intent")[
            "intent_id"]
    private_pem, public_pem = _keys()
    signature = sign_expertise_package(package, private_pem)
    if signed:
        imported = import_signed_expertise_package(
            recipient, intent_id, package, signature=signature,
            trusted_public_key_pem=public_pem, scope_ref=intent_id)
    else:
        imported = import_expertise_package(
            recipient, intent_id, package, scope_ref=intent_id)
    return recipient, recipient_root, intent_id, package, imported


def _artifact(label: str) -> str:
    return "sha256:" + hashlib.sha256(label.encode()).hexdigest()


def _source_evidence(store, intent_id, package, imported, case_id):
    expected = record_held_out_case_evidence(
        store, intent_id, case_id=case_id, role="expected",
        expected="verified", artifact_digest=_artifact(f"{case_id}:answer"),
        refs=[f"reference:{case_id}:accepted-answer"],
        idempotency_key=f"expected:{case_id}")
    baseline = record_held_out_case_evidence(
        store, intent_id, case_id=case_id, role="baseline",
        observed="verified", duration_ms=120, cost_microusd=None,
        artifact_digest=_artifact(f"{case_id}:baseline"),
        refs=[f"run:{case_id}:baseline"],
        idempotency_key=f"baseline:{case_id}")
    with_expertise = record_held_out_case_evidence(
        store, intent_id, case_id=case_id, role="with_expertise",
        observed="verified", duration_ms=80, cost_microusd=None,
        package_sha256=package["package_sha256"],
        expertise_id=imported["expertise_id"],
        expertise_version=imported["version"],
        expertise_definition_ref=imported["definition_ref"],
        artifact_digest=_artifact(f"{case_id}:with-expertise"),
        refs=[f"run:{case_id}:with-expertise"],
        idempotency_key=f"expertise:{case_id}")
    return {
        "case_id": case_id,
        "expected_evidence_ref": expected["evidence_ref"],
        "baseline_evidence_ref": baseline["evidence_ref"],
        "with_expertise_evidence_ref": with_expertise["evidence_ref"],
    }


def test_signed_import_evaluation_is_pinned_replayed_and_never_activates(
        tmp_path: Path) -> None:
    store, root, intent_id, package, imported = _imported_package(tmp_path)
    assert imported["active"] is False
    rows = [_source_evidence(store, intent_id, package, imported, "case-1"),
            _source_evidence(store, intent_id, package, imported, "case-2")]
    cursor_before = store.materialize().cursor

    result = record_fetched_package_comparison(
        store, intent_id, package_sha256=package["package_sha256"],
        expertise_id=imported["expertise_id"],
        expertise_version=imported["version"], cases=rows,
        expertise_authoring_ms=25, expertise_review_ms=10)

    assert result["active"] is False
    assert result["duplicate"] is False
    assert result["score"]["case_count"] == 2
    assert result["score"]["arms"]["with_expertise"][
        "execution_duration_ms"] == 160
    assert store.materialize().cursor == cursor_before + 1
    assert project_expertise(store, intent_id)[0]["active"] is False

    replayed = OutcomeStore(root)
    projection = project_fetched_package_comparisons(replayed, intent_id)
    assert len(projection) == 1
    assert projection[0]["evidence_ref"] == result["evidence_ref"]
    assert projection[0]["package_sha256"] == package["package_sha256"]
    assert projection[0]["active_at_evaluation"] is False
    assert projection[0]["score"] == result["score"]
    assert project_expertise(replayed, intent_id)[0]["active"] is False

    duplicate = record_fetched_package_comparison(
        replayed, intent_id, package_sha256=package["package_sha256"],
        expertise_id=imported["expertise_id"],
        expertise_version=imported["version"], cases=rows,
        expertise_authoring_ms=25, expertise_review_ms=10)
    assert duplicate["duplicate"] is True
    assert duplicate["evidence_ref"] == result["evidence_ref"]


def test_evaluation_requires_signed_inactive_exact_import(tmp_path: Path) -> None:
    store, _, intent_id, package, imported = _imported_package(
        tmp_path, signed=False)
    rows = [_source_evidence(store, intent_id, package, imported, "case-1")]
    cursor = store.materialize().cursor
    with pytest.raises(OutcomeStaleError, match="exact signed package import"):
        record_fetched_package_comparison(
            store, intent_id, package_sha256=package["package_sha256"],
            expertise_id=imported["expertise_id"],
            expertise_version=imported["version"], cases=rows)
    assert store.materialize().cursor == cursor


def test_evaluation_rejects_active_import_and_unbound_arm(tmp_path: Path) -> None:
    store, _, intent_id, package, imported = _imported_package(tmp_path)
    rows = [_source_evidence(store, intent_id, package, imported, "case-1")]
    # A with-expertise artifact for another package cannot be reused.
    altered = dict(rows[0])
    other = record_held_out_case_evidence(
        store, intent_id, case_id="case-1", role="with_expertise",
        observed="verified", duration_ms=80, cost_microusd=None,
        package_sha256="f" * 64, expertise_id=imported["expertise_id"],
        expertise_version=imported["version"],
        expertise_definition_ref=imported["definition_ref"],
        artifact_digest=_artifact("foreign-expertise"),
        refs=["run:case-1:foreign"], idempotency_key="expertise:foreign")
    altered["with_expertise_evidence_ref"] = other["evidence_ref"]
    with pytest.raises(OutcomeValidationError, match="not bound to the signed import"):
        record_fetched_package_comparison(
            store, intent_id, package_sha256=package["package_sha256"],
            expertise_id=imported["expertise_id"],
            expertise_version=imported["version"], cases=[altered])

    # Core APIs are trusted internal integrations; this explicit activation
    # call models an already-approved activation. The evaluator must refuse it.
    from ozagia.core.outcomes.expertise import activate_expertise
    activate_expertise(store, intent_id, imported["expertise_id"],
                       imported["version"], scope_ref=intent_id)
    cursor = store.materialize().cursor
    with pytest.raises(OutcomeTransitionError, match="does not activate"):
        record_fetched_package_comparison(
            store, intent_id, package_sha256=package["package_sha256"],
            expertise_id=imported["expertise_id"],
            expertise_version=imported["version"], cases=rows)
    assert store.materialize().cursor == cursor


def test_replay_rejects_co_mutated_package_binding(tmp_path: Path) -> None:
    store, _, intent_id, package, imported = _imported_package(tmp_path)
    rows = [_source_evidence(store, intent_id, package, imported, "case-1")]
    result = record_fetched_package_comparison(
        store, intent_id, package_sha256=package["package_sha256"],
        expertise_id=imported["expertise_id"],
        expertise_version=imported["version"], cases=rows)
    original = store.materialize().records
    forged = []
    previous = None
    for record in original:
        payload = dict(record.payload)
        if record.record_id == result["evidence_ref"]:
            detail = json.loads(payload["detail"])
            detail["package_sha256"] = "f" * 64
            payload["detail"] = C.canonical_json(detail)
            payload["artifact_digest"] = _artifact(payload["detail"])
        replacement = R.make_record(
            seq=record.seq, event=record.event, intent_id=record.intent_id,
            actor=record.actor, timestamp=record.timestamp, payload=payload,
            idempotency_key=record.idempotency_key, prev_hash=previous,
            correlation_id=record.correlation_id,
            causation_id=record.causation_id)
        forged.append(replacement)
        previous = replacement.record_hash
    with pytest.raises(OutcomeIntegrityError,
                       match="does not match a signed package import"):
        replay_records(forged)
