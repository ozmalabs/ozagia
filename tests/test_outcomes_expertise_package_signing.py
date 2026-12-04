from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.expertise import define_expertise, project_expertise
from ozagia.core.outcomes.expertise_package import (
    export_expertise_package,
    import_signed_expertise_package,
    parse_expertise_package,
    serialize_expertise_package,
)
from ozagia.core.outcomes.expertise_package_signing import (
    parse_expertise_package_signature,
    sign_expertise_package,
    verify_expertise_package_signature,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.outcomes_cli import main as outcomes_main


def _crypto_keys():
    crypto = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    serialization = pytest.importorskip("cryptography.hazmat.primitives.serialization")
    private = crypto.Ed25519PrivateKey.generate()
    private_pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


def _source_store(root: Path) -> tuple[OutcomeStore, str, dict]:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Prepare signed review expertise", intent_id="signed-source")
    define_expertise(
        store, intent["intent_id"], "review", 1,
        "Inspect the patch and cite current validation evidence.",
        scope_ref=intent["intent_id"],
        provenance_refs=["evidence:review-source"],
    )
    package = export_expertise_package(
        store, intent["intent_id"], "review", 1)
    return store, intent["intent_id"], package


def test_detached_signature_verifies_only_for_pinned_key_and_package(
        tmp_path: Path) -> None:
    _, _, package = _source_store(tmp_path / "source")
    private_pem, public_pem = _crypto_keys()
    signature = sign_expertise_package(package, private_pem)
    assert verify_expertise_package_signature(
        package, signature, public_pem)["package_sha256"] == package["package_sha256"]
    assert parse_expertise_package_signature(
        json.dumps(signature).encode()) == signature

    other_private, other_public = _crypto_keys()
    with pytest.raises(OutcomeValidationError, match="pinned public key"):
        verify_expertise_package_signature(package, signature, other_public)

    tampered = dict(signature)
    raw = bytearray(base64.b64decode(tampered["signature"]))
    raw[0] ^= 1
    tampered["signature"] = base64.b64encode(raw).decode("ascii")
    with pytest.raises(OutcomeValidationError, match="signature is invalid"):
        verify_expertise_package_signature(package, tampered, public_pem)
    assert other_private != private_pem


def test_signed_import_records_publisher_fingerprint_but_not_signature_or_key(
        tmp_path: Path) -> None:
    _, _, package = _source_store(tmp_path / "source")
    private_pem, public_pem = _crypto_keys()
    signature = sign_expertise_package(package, private_pem)
    root = tmp_path / "recipient"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Import signed review expertise", intent_id="signed-recipient")

    imported = import_signed_expertise_package(
        store, intent["intent_id"], package, signature=signature,
        trusted_public_key_pem=public_pem, scope_ref=intent["intent_id"])
    assert imported["active"] is False
    assert f"expertise-publisher-ed25519-sha256:{signature['key_id']}" in (
        imported["provenance_refs"])
    journal = json.dumps([record.to_dict() for record in store.materialize().records])
    assert signature["signature"] not in journal
    assert private_pem.decode("ascii") not in journal
    assert project_expertise(store, intent["intent_id"])[0]["active"] is False

    cursor = store.materialize().cursor
    _, wrong_public = _crypto_keys()
    with pytest.raises(OutcomeValidationError, match="pinned public key"):
        import_signed_expertise_package(
            store, intent["intent_id"], package, signature=signature,
            trusted_public_key_pem=wrong_public,
            scope_ref=intent["intent_id"], expertise_id="other")
    assert store.materialize().cursor == cursor


def test_signature_parser_rejects_duplicate_keys_and_unsigned_v1_still_parses(
        tmp_path: Path) -> None:
    _, _, package = _source_store(tmp_path / "source")
    encoded = serialize_expertise_package(package)
    assert parse_expertise_package(encoded) == package
    with pytest.raises(OutcomeValidationError, match="duplicate JSON keys"):
        parse_expertise_package_signature(
            b'{"schema":"a","schema":"b","algorithm":"Ed25519",'
            b'"key_id":"' + b"0" * 64 + b'","package_sha256":"'
            + b"1" * 64 + b'","signature":"' + b"a" * 80 + b'"}')


def test_cli_detached_sign_and_required_signed_import(tmp_path: Path,
                                                      capsys) -> None:
    _, _, package = _source_store(tmp_path / "source")
    private_pem, public_pem = _crypto_keys()
    package_path = tmp_path / "package.json"
    private_path = tmp_path / "signing-key.pem"
    public_path = tmp_path / "trusted-key.pem"
    signature_path = tmp_path / "package.sig.json"
    package_path.write_bytes(serialize_expertise_package(package))
    private_path.write_bytes(private_pem)
    public_path.write_bytes(public_pem)

    if os.name == "posix":
        private_path.chmod(0o644)
        assert outcomes_main([
            "expertise-signature", "--input", str(package_path),
            "--private-key", str(private_path), "--output", str(signature_path),
            "--root", str(tmp_path), "--state-dir", str(tmp_path / ".ozagia"),
            "--json",
        ]) == 2
        assert "no group/other permissions" in capsys.readouterr().err
        assert not signature_path.exists()
        private_path.chmod(0o600)

    assert outcomes_main([
        "expertise-signature", "--input", str(package_path),
        "--private-key", str(private_path), "--output", str(signature_path),
        "--root", str(tmp_path), "--state-dir", str(tmp_path / ".ozagia"),
        "--json",
    ]) == 0
    capsys.readouterr()
    signature = parse_expertise_package_signature(signature_path.read_bytes())

    root = tmp_path / "recipient-root"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent(
        "Import signed package from CLI", intent_id="cli-recipient")
    assert outcomes_main([
        "expertise-import", "--intent", intent["intent_id"],
        "--scope-ref", intent["intent_id"], "--input", str(package_path),
        "--signature-file", str(signature_path),
        "--trusted-public-key", str(public_path), "--require-signature",
        "--root", str(root), "--state-dir", str(root / ".ozagia"), "--json",
    ]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["active"] is False
    assert signature["key_id"] in " ".join(output["provenance_refs"])

    cursor = store.materialize().cursor
    _, wrong_public = _crypto_keys()
    wrong_public_path = tmp_path / "wrong-trusted-key.pem"
    wrong_public_path.write_bytes(wrong_public)
    assert outcomes_main([
        "expertise-import", "--intent", intent["intent_id"],
        "--scope-ref", intent["intent_id"], "--input", str(package_path),
        "--signature-file", str(signature_path),
        "--trusted-public-key", str(wrong_public_path), "--require-signature",
        "--root", str(root), "--state-dir", str(root / ".ozagia"), "--json",
    ]) == 2
    assert "pinned public key" in capsys.readouterr().err
    assert store.materialize().cursor == cursor

    assert outcomes_main([
        "expertise-import", "--intent", intent["intent_id"],
        "--scope-ref", intent["intent_id"], "--input", str(package_path),
        "--require-signature", "--root", str(root),
        "--state-dir", str(root / ".ozagia"), "--json",
    ]) == 2
    capsys.readouterr()
    assert store.materialize().cursor == cursor
