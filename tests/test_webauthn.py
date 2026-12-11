"""WebAuthn for Physical gate assurance: CBOR bounds, verification and the store."""
from __future__ import annotations

import hashlib
import json
import os
import sys

import pytest

from ozagia.core import cbor
from ozagia.core import webauthn
from ozagia.core.webauthn import WebAuthnError, WebAuthnStoreError, WebAuthnUnavailable

from webauthn_authenticator import UP, UV, AT, SoftAuthenticator, b64e, cbor as encode

ORIGIN = "https://ozagia.example"
RP_ID = "ozagia.example"
RP = webauthn.RelyingParty(id=RP_ID, origin=ORIGIN)
USER_ID = hashlib.sha256(b"https://idp.example\nuser-1").digest()


def _options(challenge: bytes = b"c" * 32) -> dict:
    return webauthn.registration_options(rp=RP, user_id=USER_ID, user_name="u", display_name="U",
                                         exclude=[], challenge=challenge)


def _register(auth: SoftAuthenticator, **overrides) -> dict:
    """A registration from the software key; ``overrides`` break one check at a time."""
    return auth.register(_options(), origin=overrides.pop("origin", ORIGIN),
                         rp_id=overrides.pop("rp_id", RP_ID), **overrides)


def _verify_registration(payload, challenge: bytes = b"c" * 32) -> dict:
    return webauthn.verify_registration(payload, rp=RP, challenge=challenge)


# --------------------------------------------------------------------------- #
# CBOR: the decoder accepts the subset and refuses everything else
# --------------------------------------------------------------------------- #
def test_cbor_round_trips_the_subset_webauthn_uses():
    value = {1: 2, -1: b"\x01\x02", "text": [True, False, None, -65536, 2**32]}
    assert cbor.decode(encode(value)) == value


@pytest.mark.parametrize("raw,why", [
    (b"\x5f\x41\x00\xff", "indefinite-length byte string"),
    (b"\x9f\x01\xff", "indefinite-length array"),
    (b"\xc0\x01", "a tag"),
    (b"\xf9\x3c\x00", "a half float"),
    (b"\x1c", "reserved additional information"),
    (b"\xa2\x01\x00\x01\x01", "a duplicate map key"),
    (b"\xa2\x01\x00", "a map missing its second pair"),
    (b"\x41", "a byte string longer than the input"),
    (b"\x62\xff\xfe", "a text string that is not UTF-8"),
    (b"\x81\x81\x81\x81\x81\x81\x81\x81\x81\x00", "nesting deeper than the bound"),
    (b"\x01\x02", "trailing bytes after one value"),
    (b"\xa1\xf6\x00", "a null map key"),
])
def test_cbor_refuses_what_webauthn_never_sends(raw, why):
    with pytest.raises(cbor.CBORError):
        cbor.decode(raw)


def test_cbor_bounds_the_item_count_and_the_input_size():
    many = bytes([0x80 | 0x19]) + (cbor.MAX_ITEMS + 1).to_bytes(2, "big") + b"\x00" * (cbor.MAX_ITEMS + 1)
    with pytest.raises(cbor.CBORError):
        cbor.decode(many)
    with pytest.raises(cbor.CBORError):
        cbor.decode(b"\x00" * (cbor.MAX_BYTES + 1))
    with pytest.raises(cbor.CBORError):
        cbor.decode("not bytes")  # type: ignore[arg-type]


def test_cbor_decode_prefix_reports_how_much_it_used():
    value, used = cbor.decode_prefix(encode({1: 2}) + b"tail")
    assert value == {1: 2} and used == len(encode({1: 2}))


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("alg", ["ES256", "EdDSA", "RS256"])
def test_registration_succeeds_for_each_algorithm(alg):
    auth = SoftAuthenticator(alg)
    record = _verify_registration(_register(auth, transports=["usb", "nfc"]))
    assert record["credential_id"] == auth.credential_b64
    assert record["alg"] == alg and record["sign_count"] == 0
    assert record["transports"] == ["nfc", "usb"]


def test_registration_accepts_other_attestation_formats_without_checking_the_statement():
    auth = SoftAuthenticator("ES256")
    record = _verify_registration(_register(auth, fmt="packed", att_stmt={"alg": -7, "sig": b"x"}))
    assert record["alg"] == "ES256"


@pytest.mark.parametrize("overrides,code", [
    ({"type_": "webauthn.get"}, "webauthn_type"),
    ({"challenge": b64e(b"x" * 32)}, "webauthn_challenge"),
    ({"origin": "https://evil.example"}, "webauthn_origin"),
    ({"rp_id": "evil.example"}, "webauthn_rp_id"),
    ({"flags": UP | AT}, "webauthn_user_verification"),
    ({"flags": UV | AT}, "webauthn_user_presence"),
    ({"flags": UP | UV}, "webauthn_attestation"),
    ({"fmt": "none", "att_stmt": {"x": 1}}, "webauthn_attestation"),
])
def test_registration_refuses_each_broken_check(overrides, code):
    auth = SoftAuthenticator("ES256")
    with pytest.raises(WebAuthnError) as caught:
        _verify_registration(_register(auth, **overrides))
    assert caught.value.code == code


def test_registration_refuses_a_credential_id_that_differs_from_the_attested_one():
    auth = SoftAuthenticator("ES256")
    payload = _register(auth)
    payload["rawId"] = b64e(b"other-credential-id")
    payload["id"] = payload["rawId"]
    with pytest.raises(WebAuthnError) as caught:
        _verify_registration(payload)
    assert caught.value.code == "webauthn_attestation"


def test_registration_refuses_an_unsupported_algorithm():
    auth = SoftAuthenticator("ES256")
    bad_key = {1: 2, 3: -35, -1: 1, -2: b"\x00" * 32, -3: b"\x00" * 32}
    data = auth._authenticator_data(RP_ID, UP | UV | AT, 0, attested=False)
    data = data[:37] + bytes(16) + len(auth.credential_id).to_bytes(2, "big") + auth.credential_id + encode(bad_key)
    with pytest.raises(WebAuthnError) as caught:
        _verify_registration(_register(auth, auth_data=data))
    assert caught.value.code == "webauthn_algorithm"


def test_registration_refuses_a_point_that_is_not_on_the_curve():
    auth = SoftAuthenticator("ES256")
    off_curve = {1: 2, 3: -7, -1: 1, -2: b"\x01" * 32, -3: b"\x02" * 32}
    data = auth._authenticator_data(RP_ID, UP | UV | AT, 0, attested=False)
    data = data[:37] + bytes(16) + len(auth.credential_id).to_bytes(2, "big") + auth.credential_id + encode(off_curve)
    with pytest.raises(WebAuthnError) as caught:
        _verify_registration(_register(auth, auth_data=data))
    assert caught.value.code == "webauthn_malformed"


def test_registration_refuses_trailing_bytes_in_authenticator_data():
    auth = SoftAuthenticator("ES256")
    data = auth._authenticator_data(RP_ID, UP | UV | AT, 0, attested=True) + b"\x00"
    with pytest.raises(WebAuthnError) as caught:
        _verify_registration(_register(auth, auth_data=data))
    assert caught.value.code == "webauthn_malformed"


def test_registration_refuses_non_json_client_data_and_extra_fields():
    auth = SoftAuthenticator("ES256")
    payload = _register(auth)
    payload["response"]["clientDataJSON"] = b64e(b"not json")
    with pytest.raises(WebAuthnError) as caught:
        _verify_registration(payload)
    assert caught.value.code == "webauthn_client_data"
    payload = _register(auth)
    payload["type"] = "public-key"
    with pytest.raises(WebAuthnError) as caught:
        _verify_registration(payload)
    assert caught.value.code == "webauthn_malformed"


# --------------------------------------------------------------------------- #
# Assertions
# --------------------------------------------------------------------------- #
def _stored(auth: SoftAuthenticator, *, count: int = 0) -> dict:
    record = _verify_registration(_register(auth))
    record["sign_count"] = count
    return record


def _assert(auth, **overrides) -> dict:
    """An assertion for the server challenge b"a" * 32; ``overrides`` break one check at a time."""
    options = {"challenge": b64e(b"a" * 32), "rpId": RP_ID}
    return auth.assert_(options, origin=overrides.pop("origin", ORIGIN), **overrides)


def test_assertion_succeeds_and_returns_the_new_count():
    auth = SoftAuthenticator("ES256")
    record = _stored(auth, count=4)
    payload = _assert(auth, count=5)
    assert webauthn.verify_assertion(payload, rp=RP, challenge=b"a" * 32, record=record,
                                     user_handle=USER_ID) == 5


@pytest.mark.parametrize("alg", ["ES256", "EdDSA", "RS256"])
def test_assertion_verifies_each_algorithm(alg):
    auth = SoftAuthenticator(alg)
    record = _stored(auth)
    assert webauthn.verify_assertion(_assert(auth, count=1), rp=RP, challenge=b"a" * 32,
                                     record=record, user_handle=USER_ID) == 1


@pytest.mark.parametrize("overrides,code", [
    ({"type_": "webauthn.create"}, "webauthn_type"),
    ({"challenge": b64e(b"z" * 32)}, "webauthn_challenge"),
    ({"origin": "https://evil.example"}, "webauthn_origin"),
    ({"rp_id": "evil.example"}, "webauthn_rp_id"),
    ({"flags": UP}, "webauthn_user_verification"),
    ({"flags": UV}, "webauthn_user_presence"),
])
def test_assertion_refuses_each_broken_check(overrides, code):
    auth = SoftAuthenticator("ES256")
    record = _stored(auth)
    payload = _assert(auth, count=1, **overrides)
    with pytest.raises(WebAuthnError) as caught:
        webauthn.verify_assertion(payload, rp=RP, challenge=b"a" * 32, record=record, user_handle=USER_ID)
    assert caught.value.code == code


def test_assertion_refuses_a_signature_over_other_data():
    auth = SoftAuthenticator("ES256")
    record = _stored(auth)
    impostor = SoftAuthenticator("ES256")
    payload = _assert(auth, count=1, sign_with=impostor)
    with pytest.raises(WebAuthnError) as caught:
        webauthn.verify_assertion(payload, rp=RP, challenge=b"a" * 32, record=record, user_handle=USER_ID)
    assert caught.value.code == "webauthn_signature"


def test_assertion_refuses_a_credential_that_is_not_the_stored_one():
    auth = SoftAuthenticator("ES256")
    record = _stored(auth)
    other = SoftAuthenticator("ES256")
    payload = _assert(other, count=1)
    with pytest.raises(WebAuthnError) as caught:
        webauthn.verify_assertion(payload, rp=RP, challenge=b"a" * 32, record=record, user_handle=USER_ID)
    assert caught.value.code == "webauthn_credential"


def test_a_counter_that_does_not_advance_is_refused_but_zero_counters_are_not():
    auth = SoftAuthenticator("ES256")
    record = _stored(auth, count=7)
    with pytest.raises(WebAuthnError) as caught:
        webauthn.verify_assertion(_assert(auth, count=7), rp=RP, challenge=b"a" * 32,
                                  record=record, user_handle=USER_ID)
    assert caught.value.code == "webauthn_sign_count"
    with pytest.raises(WebAuthnError):
        webauthn.verify_assertion(_assert(auth, count=3), rp=RP, challenge=b"a" * 32,
                                  record=record, user_handle=USER_ID)
    zero = _stored(auth, count=0)
    assert webauthn.verify_assertion(_assert(auth, count=0), rp=RP, challenge=b"a" * 32,
                                     record=zero, user_handle=USER_ID) == 0


def test_a_user_handle_for_another_account_is_refused():
    auth = SoftAuthenticator("ES256")
    record = _stored(auth)
    payload = _assert(auth, count=1, user_handle=b64e(b"someone else"))
    with pytest.raises(WebAuthnError) as caught:
        webauthn.verify_assertion(payload, rp=RP, challenge=b"a" * 32, record=record, user_handle=USER_ID)
    assert caught.value.code == "webauthn_user_handle"


def test_assertion_refuses_non_base64_fields_and_unknown_fields():
    auth = SoftAuthenticator("ES256")
    record = _stored(auth)
    payload = _assert(auth, count=1)
    payload["response"]["signature"] = "not base64!"
    with pytest.raises(WebAuthnError) as caught:
        webauthn.verify_assertion(payload, rp=RP, challenge=b"a" * 32, record=record, user_handle=USER_ID)
    assert caught.value.code == "webauthn_malformed"
    payload = _assert(auth, count=1)
    payload["extra"] = 1
    with pytest.raises(WebAuthnError):
        webauthn.verify_assertion(payload, rp=RP, challenge=b"a" * 32, record=record, user_handle=USER_ID)


def test_physical_challenge_binds_the_digest_and_the_nonce():
    digest = "ab" * 32
    nonce = b"n" * 32
    expected = hashlib.sha256(b"ozagia-physical-v1" + bytes.fromhex(digest) + nonce).digest()
    assert webauthn.physical_challenge(digest, nonce) == expected
    assert webauthn.physical_challenge("cd" * 32, nonce) != expected
    assert webauthn.physical_challenge(digest, b"m" * 32) != expected


# --------------------------------------------------------------------------- #
# Relying party and availability
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("origin,rp_id", [
    ("https://ozagia.example", "ozagia.example"),
    ("https://ozagia.example:8443", "ozagia.example"),
    ("http://127.0.0.1:9", "127.0.0.1"),
    ("http://localhost:9", "localhost"),
])
def test_relying_party_is_the_host_of_a_secure_origin(origin, rp_id):
    rp = webauthn.relying_party(origin)
    assert rp.id == rp_id and rp.origin == origin


@pytest.mark.parametrize("origin", [None, "", "http://ozagia.example", "https://ozagia.example/path",
                                    "ftp://ozagia.example"])
def test_relying_party_refuses_insecure_or_unclear_origins(origin):
    with pytest.raises(WebAuthnUnavailable) as caught:
        webauthn.relying_party(origin)
    assert caught.value.code == "physical_origin_unavailable"


def test_missing_cryptography_is_reported_and_never_cached(monkeypatch):
    assert webauthn.crypto_available() is True
    # Hide the package and every submodule already loaded, as an absent library would.
    for name in [name for name in sys.modules if name == "cryptography" or name.startswith("cryptography.")]:
        monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setitem(sys.modules, "cryptography", None)
    assert webauthn.crypto_available() is False
    code, message = webauthn.availability(ORIGIN)
    assert code == "physical_unavailable" and "site" in message
    monkeypatch.undo()
    assert webauthn.availability(ORIGIN) is None


# --------------------------------------------------------------------------- #
# The credential store
# --------------------------------------------------------------------------- #
def _store_record(auth: SoftAuthenticator) -> dict:
    return _verify_registration(_register(auth))


def test_store_adds_lists_updates_and_removes_per_principal(tmp_path):
    auth = SoftAuthenticator("ES256")
    view = webauthn.add_credential(tmp_path, "iss", "alice", _store_record(auth), label="Desk key", now_ms=1)
    assert view["label"] == "Desk key" and view["last_used_at"] is None
    assert webauthn.find_credential(tmp_path, "iss", "bob", auth.credential_b64) is None
    webauthn.record_use(tmp_path, "iss", "alice", auth.credential_b64, sign_count=3, now_ms=9)
    kept = webauthn.credentials_for(tmp_path, "iss", "alice")
    assert kept[0]["sign_count"] == 3 and kept[0]["last_used_at"] == 9
    assert webauthn.remove_credential(tmp_path, "iss", "alice", auth.credential_b64) == 0
    assert webauthn.credentials_for(tmp_path, "iss", "alice") == []
    with pytest.raises(WebAuthnError) as caught:
        webauthn.remove_credential(tmp_path, "iss", "alice", auth.credential_b64)
    assert caught.value.code == "security_key_not_found"


def test_store_refuses_duplicates_across_principals_and_the_seventeenth_key(tmp_path):
    first = SoftAuthenticator("ES256")
    webauthn.add_credential(tmp_path, "iss", "alice", _store_record(first), label="One", now_ms=1)
    with pytest.raises(WebAuthnError) as caught:
        webauthn.add_credential(tmp_path, "iss", "bob", _store_record(first), label="Two", now_ms=2)
    assert caught.value.code == "security_key_exists"
    for index in range(webauthn.MAX_CREDENTIALS - 1):
        webauthn.add_credential(tmp_path, "iss", "alice", _store_record(SoftAuthenticator("EdDSA")),
                                label=f"Key {index}", now_ms=3)
    assert len(webauthn.credentials_for(tmp_path, "iss", "alice")) == webauthn.MAX_CREDENTIALS
    with pytest.raises(WebAuthnError) as caught:
        webauthn.add_credential(tmp_path, "iss", "alice", _store_record(SoftAuthenticator("RS256")),
                                label="Too many", now_ms=4)
    assert caught.value.code == "too_many_security_keys"


def test_store_refuses_a_bad_label(tmp_path):
    with pytest.raises(WebAuthnError) as caught:
        webauthn.add_credential(tmp_path, "iss", "alice", _store_record(SoftAuthenticator("ES256")),
                                label="bad\x07label", now_ms=1)
    assert caught.value.code == "webauthn_label"


def test_store_files_are_private_and_written_atomically(tmp_path):
    webauthn.add_credential(tmp_path, "iss", "alice", _store_record(SoftAuthenticator("ES256")),
                            label="Key", now_ms=1)
    path = webauthn.store_path(tmp_path)
    assert path.name == "webauthn.json" and path.parent.name == "access"
    assert os.stat(path).st_mode & 0o777 == 0o600
    assert os.stat(path.parent).st_mode & 0o777 == 0o700
    assert not list(path.parent.glob("webauthn.*.tmp"))


def test_an_unreadable_store_fails_closed(tmp_path):
    path = webauthn.store_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    with pytest.raises(WebAuthnStoreError):
        webauthn.credentials_for(tmp_path, "iss", "alice")
    path.write_text(json.dumps({"schema": "other", "principals": []}))
    with pytest.raises(WebAuthnStoreError):
        webauthn.credentials_for(tmp_path, "iss", "alice")


def test_a_symlinked_store_is_refused(tmp_path):
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps({"schema": webauthn.SCHEMA, "principals": []}))
    path = webauthn.store_path(tmp_path)
    path.parent.mkdir(parents=True)
    os.symlink(target, path)
    with pytest.raises(WebAuthnStoreError):
        webauthn.credentials_for(tmp_path, "iss", "alice")


def test_public_view_omits_the_key_and_the_counter(tmp_path):
    view = webauthn.add_credential(tmp_path, "iss", "alice", _store_record(SoftAuthenticator("ES256")),
                                   label="Key", now_ms=1)
    assert set(view) == {"credential_id", "label", "alg", "created_at", "last_used_at", "transports"}


def test_assertion_options_list_only_the_principals_keys():
    auth = SoftAuthenticator("ES256")
    record = {"credential_id": auth.credential_b64, "transports": ["usb"]}
    options = webauthn.assertion_options(rp=RP, allow=[record], challenge=b"x" * 32)
    assert options["rpId"] == RP_ID and options["userVerification"] == "required"
    assert options["allowCredentials"] == [{"type": "public-key", "id": auth.credential_b64, "transports": ["usb"]}]
    reg = webauthn.registration_options(rp=RP, user_id=USER_ID, user_name="u", display_name="U",
                                        exclude=[auth.credential_b64], challenge=b"x" * 32)
    assert [p["alg"] for p in reg["pubKeyCredParams"]] == [-7, -8, -257]
    assert reg["authenticatorSelection"] == {"userVerification": "required", "residentKey": "discouraged"}
    assert reg["attestation"] == "none" and reg["timeout"] == 300000


def test_a_ceremony_inside_another_sites_frame_is_refused():
    with pytest.raises(webauthn.WebAuthnError) as caught:
        _verify_registration(_register(SoftAuthenticator(), cross_origin=True))
    assert caught.value.code == "webauthn_origin"


def test_short_rsa_keys_are_refused():
    with pytest.raises(webauthn.WebAuthnError) as caught:
        _verify_registration(_register(SoftAuthenticator("RS256", rsa_bits=1024)))
    assert caught.value.code == "webauthn_algorithm"


def test_the_registry_refuses_to_grow_past_what_it_can_read(tmp_path, monkeypatch):
    monkeypatch.setattr(webauthn, "MAX_STORE_BYTES", 2048)
    added = 0
    with pytest.raises(webauthn.WebAuthnError) as caught:
        for index in range(16):
            record = _verify_registration(_register(SoftAuthenticator("RS256")))
            webauthn.add_credential(tmp_path, "iss", f"user-{index}", record, label="k", now_ms=1)
            added += 1
    assert caught.value.code == "security_key_registry_full" and added >= 1
    # What was stored before still reads, so nobody is locked out.
    assert webauthn.credentials_for(tmp_path, "iss", "user-0")


def test_a_credential_id_longer_than_webauthn_allows_is_refused():
    auth = SoftAuthenticator()
    auth.credential_id = b"x" * 1024
    with pytest.raises(webauthn.WebAuthnError) as caught:
        _verify_registration(_register(auth))
    assert caught.value.code == "webauthn_malformed"


def test_the_counter_is_checked_again_when_it_is_stored(tmp_path):
    auth = SoftAuthenticator()
    record = _verify_registration(_register(auth))
    webauthn.add_credential(tmp_path, "iss", "sub", record, label="k", now_ms=1)
    webauthn.record_use(tmp_path, "iss", "sub", record["credential_id"], sign_count=5, now_ms=2)
    # A second assertion verified against the old count arrives late.
    with pytest.raises(webauthn.WebAuthnError) as caught:
        webauthn.record_use(tmp_path, "iss", "sub", record["credential_id"], sign_count=3, now_ms=3)
    assert caught.value.code == "webauthn_sign_count"


def test_the_owner_removes_a_lost_key_at_the_terminal(tmp_path, monkeypatch, capsys):
    import io
    import sys

    from ozagia import access_cli
    from tests.test_gate_policy import _Terminal

    record = _verify_registration(_register(SoftAuthenticator()))
    webauthn.add_credential(tmp_path, "iss", "sub", record, label="Lost key", now_ms=1)
    credential = record["credential_id"]
    assert access_cli.main(["--root", str(tmp_path), "keys", "list"]) == 0
    assert credential in capsys.readouterr().out
    command = ["--root", str(tmp_path), "keys", "remove", "--issuer", "iss", "--subject", "sub",
               f"--credential={credential}"]
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"REMOVE KEY {credential[:12]}\n"))
    assert access_cli.main(command) == 2   # not a terminal
    monkeypatch.setattr(sys, "stdin", _Terminal("wrong\n"))
    monkeypatch.setattr(sys, "stderr", _Terminal())
    assert access_cli.main(command) == 2
    assert webauthn.credentials_for(tmp_path, "iss", "sub")
    monkeypatch.setattr(sys, "stdin", _Terminal(f"REMOVE KEY {credential[:12]}\n"))
    assert access_cli.main(command) == 0
    assert webauthn.credentials_for(tmp_path, "iss", "sub") == []
