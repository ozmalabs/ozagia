from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.core.outcomes.errors import OutcomeConflictError, OutcomeValidationError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.telemetry_membership import (
    ATTESTATION_EVENT,
    MIN_MEMBERS,
    RELEASE_EVENT,
    ROSTER_EVENT,
    sign_member_attestation,
    sign_roster,
    verify_and_record_membership,
)

NOW = 3_000
ORG = "a" * 32
AGGREGATE = hashlib.sha256(b"exact aggregate artifact").hexdigest()
COHORT = {
    "source_schema": "ozagia.outcomes.operator_measurement.v1",
    "workflow_category": "coding",
    "provider_family": "local",
    "model_family": "local",
    "model_version": "1.x",
}


def _pem_private(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _pem_public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _fixture(*, revoked_at_ms: int | None = None,
             roster_expires_at_ms: int = 80_000,
             member_count: int = MIN_MEMBERS):
    organization_key = Ed25519PrivateKey.generate()
    member_keys = [Ed25519PrivateKey.generate() for _ in range(member_count)]
    members = [{
        "principal_id": f"{index + 1:032x}",
        "public_key_pem": _pem_public(key),
        "not_before_ms": 0,
        "expires_at_ms": 90_000,
        "revoked_at_ms": revoked_at_ms,
    } for index, key in enumerate(member_keys)]
    roster = sign_roster(
        ORG, 1, members, _pem_private(organization_key),
        created_at_ms=1_000, expires_at_ms=roster_expires_at_ms)
    roster_digest = roster["signature"]["roster_sha256"]
    receipts = [sign_member_attestation(
        organization_id=ORG,
        roster_version=1,
        roster_sha256=roster_digest,
        principal_id=f"{index + 1:032x}",
        member_private_key_pem=_pem_private(key),
        source_schema=COHORT["source_schema"],
        workflow_category=COHORT["workflow_category"],
        provider_family=COHORT["provider_family"],
        model_family=COHORT["model_family"],
        model_version=COHORT["model_version"],
        period="2026-12",
        nonce=f"{index + 1:032x}",
        aggregate_sha256=AGGREGATE,
        issued_at_ms=2_000,
    ) for index, key in enumerate(member_keys)]
    return (_pem_public(organization_key), roster, receipts, member_keys,
            organization_key, members)


def _verify(store, pinned, roster, receipts, *, aggregate=AGGREGATE,
            period="2026-12", now=NOW, cohort=COHORT):
    return verify_and_record_membership(
        store, "telemetry-control",
        roster_envelope=roster,
        pinned_organization_public_key_pem=pinned,
        attestations=receipts,
        cohort=cohort,
        period=period,
        aggregate_sha256=aggregate,
        now_ms=now,
    )


def _store(tmp_path) -> OutcomeStore:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    store.submit_intent(
        "Authorize local telemetry controls", intent_id="telemetry-control",
        now_ms=1_000)
    return store


def test_signed_roster_and_distinct_member_receipts_replay_from_outcomes(
        tmp_path):
    pinned, roster, receipts, _, _, _ = _fixture()
    store = _store(tmp_path)

    result = _verify(store, pinned, roster, receipts)

    assert result.member_count == MIN_MEMBERS
    assert result.threshold == MIN_MEMBERS
    assert result.aggregate_sha256 == AGGREGATE
    assert len(result.membership_sha256) == 64
    assert not hasattr(result, "principal_ids")
    records = store.materialize().records
    assert sum(record.payload.get("kind") == ROSTER_EVENT for record in records) == 1
    assert sum(record.payload.get("kind") == ATTESTATION_EVENT for record in records) == MIN_MEMBERS
    assert sum(record.payload.get("kind") == RELEASE_EVENT for record in records) == 1

    reopened = OutcomeStore(tmp_path / "repo")
    assert reopened.materialize().cursor == store.materialize().cursor
    with pytest.raises(OutcomeConflictError, match="already released"):
        _verify(reopened, pinned, roster, receipts)


def test_overlapping_members_cannot_be_released_under_another_scope(tmp_path):
    pinned, roster, receipts, member_keys, _, _ = _fixture()
    store = _store(tmp_path)
    _verify(store, pinned, roster, receipts)
    other_cohort = {**COHORT, "workflow_category": "research"}
    second = [sign_member_attestation(
        organization_id=ORG, roster_version=1,
        roster_sha256=roster["signature"]["roster_sha256"],
        principal_id=f"{index + 1:032x}",
        member_private_key_pem=_pem_private(key),
        source_schema=other_cohort["source_schema"],
        workflow_category=other_cohort["workflow_category"],
        provider_family=other_cohort["provider_family"],
        model_family=other_cohort["model_family"],
        model_version=other_cohort["model_version"], period="2026-12",
        nonce=f"{index + 201:032x}", aggregate_sha256=AGGREGATE,
        issued_at_ms=2_500,
    ) for index, key in enumerate(member_keys)]

    with pytest.raises(OutcomeConflictError, match="already contributed"):
        _verify(store, pinned, roster, second, cohort=other_cohort)
    assert store.materialize().cursor == 1 + 1 + MIN_MEMBERS + 1


def test_replay_rejects_overlapping_release_under_another_scope(tmp_path):
    from ozagia.core.outcomes.telemetry_membership import replay_membership_event

    pinned, roster, receipts, member_keys, _, _ = _fixture()
    first_root = tmp_path / "first"
    first_root.mkdir()
    first_store = _store(first_root)
    _verify(first_store, pinned, roster, receipts)
    other_cohort = {**COHORT, "workflow_category": "research"}
    second_receipts = [sign_member_attestation(
        organization_id=ORG, roster_version=1,
        roster_sha256=roster["signature"]["roster_sha256"],
        principal_id=f"{index + 1:032x}",
        member_private_key_pem=_pem_private(key),
        source_schema=other_cohort["source_schema"],
        workflow_category=other_cohort["workflow_category"],
        provider_family=other_cohort["provider_family"],
        model_family=other_cohort["model_family"],
        model_version=other_cohort["model_version"], period="2026-12",
        nonce=f"{index + 301:032x}", aggregate_sha256=AGGREGATE,
        issued_at_ms=2_500,
    ) for index, key in enumerate(member_keys)]
    second_root = tmp_path / "second"
    second_root.mkdir()
    second_store = _store(second_root)
    _verify(second_store, pinned, roster, second_receipts,
            cohort=other_cohort)

    state = first_store.materialize()
    next_seq = state.cursor + 1
    replay_records = [record for record in second_store.materialize().records
                      if record.payload.get("kind") == ATTESTATION_EVENT]
    replay_records.append(next(
        record for record in second_store.materialize().records
        if record.payload.get("kind") == RELEASE_EVENT))
    release_record = None
    for source_record in replay_records:
        cloned = SimpleNamespace(
            seq=next_seq,
            event=source_record.event,
            payload=source_record.payload,
            intent_id=source_record.intent_id,
            timestamp=source_record.timestamp,
            record_id=source_record.record_id,
        )
        if source_record.payload.get("kind") != RELEASE_EVENT:
            state.records.append(cloned)
        next_seq += 1
        if source_record.payload.get("kind") == RELEASE_EVENT:
            release_record = cloned

    assert release_record is not None
    with pytest.raises(OutcomeConflictError, match="already contributed"):
        replay_membership_event(
            state, release_record, RELEASE_EVENT,
            release_record.payload["data"])


def test_disjoint_member_groups_can_release_separate_scopes_in_one_period(
        tmp_path):
    pinned, roster, receipts, member_keys, _, _ = _fixture(
        member_count=2 * MIN_MEMBERS)
    store = _store(tmp_path)
    first_group = receipts[:MIN_MEMBERS]
    second_cohort = {**COHORT, "workflow_category": "research"}
    second_group = [sign_member_attestation(
        organization_id=ORG, roster_version=1,
        roster_sha256=roster["signature"]["roster_sha256"],
        principal_id=f"{index + MIN_MEMBERS + 1:032x}",
        member_private_key_pem=_pem_private(member_keys[index + MIN_MEMBERS]),
        source_schema=second_cohort["source_schema"],
        workflow_category=second_cohort["workflow_category"],
        provider_family=second_cohort["provider_family"],
        model_family=second_cohort["model_family"],
        model_version=second_cohort["model_version"], period="2026-12",
        nonce=f"{index + MIN_MEMBERS + 501:032x}",
        aggregate_sha256=AGGREGATE, issued_at_ms=2_500,
    ) for index in range(MIN_MEMBERS)]

    _verify(store, pinned, roster, first_group)
    _verify(store, pinned, roster, second_group, cohort=second_cohort)

    releases = [record for record in store.materialize().records
                if record.payload.get("kind") == RELEASE_EVENT]
    assert len(releases) == 2


def test_roster_rotation_cannot_bypass_same_period_overlap_guard(tmp_path):
    pinned, roster_v1, receipts_v1, member_keys, organization_key, members = (
        _fixture())
    store = _store(tmp_path)
    _verify(store, pinned, roster_v1, receipts_v1)
    # Simulate a roster that aliases each continuing member under a fresh
    # principal ID while reusing the same signing key.
    aliased_members = [{
        **member,
        "principal_id": f"{index + 101:032x}",
    } for index, member in enumerate(members)]
    roster_v2 = sign_roster(
        ORG, 2, aliased_members, _pem_private(organization_key),
        created_at_ms=2_500, expires_at_ms=80_000)
    digest_v2 = roster_v2["signature"]["roster_sha256"]
    new_scope = {**COHORT, "workflow_category": "research"}
    receipts_v2 = [sign_member_attestation(
        organization_id=ORG, roster_version=2, roster_sha256=digest_v2,
        principal_id=f"{index + 101:032x}",
        member_private_key_pem=_pem_private(key),
        source_schema=new_scope["source_schema"],
        workflow_category=new_scope["workflow_category"],
        provider_family=new_scope["provider_family"],
        model_family=new_scope["model_family"],
        model_version=new_scope["model_version"], period="2026-12",
        nonce=f"{index + 701:032x}", aggregate_sha256=AGGREGATE,
        issued_at_ms=2_600,
    ) for index, key in enumerate(member_keys)]
    before = store.materialize().cursor

    with pytest.raises(OutcomeConflictError, match="already contributed"):
        _verify(store, pinned, roster_v2, receipts_v2, cohort=new_scope)
    assert store.materialize().cursor == before


def test_replay_rejects_roster_rotation_with_aliased_member_ids(tmp_path):
    from ozagia.core.outcomes.telemetry_membership import replay_membership_event

    pinned, roster_v1, receipts_v1, member_keys, org_key, members = _fixture()
    first_root = tmp_path / "first"
    first_root.mkdir()
    first_store = _store(first_root)
    _verify(first_store, pinned, roster_v1, receipts_v1)

    aliased_members = [{
        **member,
        "principal_id": f"{index + 101:032x}",
    } for index, member in enumerate(members)]
    roster_v2 = sign_roster(
        ORG, 2, aliased_members, _pem_private(org_key),
        created_at_ms=2_500, expires_at_ms=80_000)
    digest_v2 = roster_v2["signature"]["roster_sha256"]
    new_scope = {**COHORT, "workflow_category": "research"}
    receipts_v2 = [sign_member_attestation(
        organization_id=ORG, roster_version=2, roster_sha256=digest_v2,
        principal_id=f"{index + 101:032x}",
        member_private_key_pem=_pem_private(key),
        source_schema=new_scope["source_schema"],
        workflow_category=new_scope["workflow_category"],
        provider_family=new_scope["provider_family"],
        model_family=new_scope["model_family"],
        model_version=new_scope["model_version"], period="2026-12",
        nonce=f"{index + 901:032x}", aggregate_sha256=AGGREGATE,
        issued_at_ms=2_600,
    ) for index, key in enumerate(member_keys)]
    second_root = tmp_path / "second"
    second_root.mkdir()
    second_store = _store(second_root)
    _verify(second_store, pinned, roster_v2, receipts_v2,
            cohort=new_scope)

    state = first_store.materialize()
    source_records = [record for record in second_store.materialize().records
                      if record.payload.get("kind") in {
                          ROSTER_EVENT, ATTESTATION_EVENT, RELEASE_EVENT}]
    next_seq = state.cursor + 1
    for source_record in source_records:
        cloned = SimpleNamespace(
            seq=next_seq,
            event=source_record.event,
            payload=source_record.payload,
            intent_id=source_record.intent_id,
            timestamp=source_record.timestamp,
            record_id=source_record.record_id,
        )
        kind = source_record.payload["kind"]
        if kind == RELEASE_EVENT:
            with pytest.raises(OutcomeConflictError, match="already contributed"):
                replay_membership_event(
                    state, cloned, kind, source_record.payload["data"])
            break
        replay_membership_event(
            state, cloned, kind, source_record.payload["data"])
        state.records.append(cloned)
        state.cursor = next_seq
        next_seq += 1
    else:
        pytest.fail("second membership release was not replayed")


def test_local_pin_signature_and_exact_aggregate_are_required(tmp_path):
    pinned, roster, receipts, _, _, _ = _fixture()
    wrong_pin = _pem_public(Ed25519PrivateKey.generate())
    store = _store(tmp_path)
    with pytest.raises(OutcomeValidationError, match="local trust pin"):
        _verify(store, wrong_pin, roster, receipts)
    with pytest.raises(OutcomeValidationError, match="another roster or aggregate"):
        _verify(store, pinned, roster, receipts,
                aggregate=hashlib.sha256(b"different").hexdigest())
    assert store.materialize().cursor == 1


def test_duplicate_principal_or_nonce_is_refused_before_journaling(tmp_path):
    pinned, roster, receipts, _, _, _ = _fixture()
    store = _store(tmp_path)
    duplicate_principal = [*receipts[:-1], receipts[0]]
    with pytest.raises(OutcomeValidationError, match="distinct"):
        _verify(store, pinned, roster, duplicate_principal)

    duplicate_nonce = [*receipts[:-1], {
        **receipts[-1],
        "attestation": {
            **receipts[-1]["attestation"],
            "nonce": receipts[0]["attestation"]["nonce"],
        },
    }]
    with pytest.raises(OutcomeValidationError):
        _verify(store, pinned, roster, duplicate_nonce)
    assert store.materialize().cursor == 1


def test_member_signature_roster_expiry_and_revocation_fail_closed(tmp_path):
    pinned, roster, receipts, _, _, _ = _fixture(revoked_at_ms=2_500)
    store = _store(tmp_path)
    with pytest.raises(OutcomeValidationError, match="expired or revoked"):
        _verify(store, pinned, roster, receipts)

    pinned, roster, receipts, _, _, _ = _fixture()
    tampered = [dict(receipt) for receipt in receipts]
    tampered[0] = {
        **tampered[0],
        "attestation": {
            **tampered[0]["attestation"],
            "aggregate_sha256": hashlib.sha256(b"tampered").hexdigest(),
        },
    }
    with pytest.raises(OutcomeValidationError, match="another roster or aggregate"):
        _verify(store, pinned, roster, tampered)
    with pytest.raises(OutcomeValidationError, match="not currently valid"):
        _verify(store, pinned, roster, receipts, now=100_000)
    assert store.materialize().cursor == 1


def test_replay_checks_roster_validity_at_the_journal_record_time(tmp_path):
    from ozagia.core.outcomes.telemetry_membership import (
        ROSTER_EVENT,
        replay_membership_event,
    )

    pinned, roster, receipts, _, _, _ = _fixture(roster_expires_at_ms=2_500)
    store = _store(tmp_path)
    _verify(store, pinned, roster, receipts, now=2_000)
    state = store.materialize()
    roster_record = next(
        item for item in state.records
        if item.payload.get("kind") == ROSTER_EVENT)
    expired_record = SimpleNamespace(
        intent_id=roster_record.intent_id,
        timestamp=3_000,
    )
    with pytest.raises(OutcomeValidationError, match="not currently valid"):
        replay_membership_event(
            state, expired_record, ROSTER_EVENT,
            roster_record.payload["data"])


def test_replay_rejects_member_receipt_after_roster_expiry(tmp_path):
    from ozagia.core.outcomes.telemetry_membership import (
        ATTESTATION_EVENT,
        replay_membership_event,
    )

    pinned, roster, receipts, _, _, _ = _fixture(roster_expires_at_ms=2_500)
    store = _store(tmp_path)
    _verify(store, pinned, roster, receipts, now=2_000)
    state = store.materialize()
    receipt_record = next(
        item for item in state.records
        if item.payload.get("kind") == ATTESTATION_EVENT)
    expired_record = SimpleNamespace(
        intent_id=receipt_record.intent_id,
        timestamp=3_000,
        seq=state.cursor + 1,
    )
    with pytest.raises(OutcomeValidationError, match="roster is not currently valid"):
        replay_membership_event(
            state, expired_record, ATTESTATION_EVENT,
            receipt_record.payload["data"])


def test_release_replay_rejects_roster_superseded_before_release(tmp_path):
    from ozagia.core.outcomes.telemetry_membership import replay_membership_event

    pinned, roster, receipts, _, _, _ = _fixture()
    store = _store(tmp_path)
    _verify(store, pinned, roster, receipts)
    state = store.materialize()
    release_record = next(
        item for item in state.records
        if item.payload.get("kind") == RELEASE_EVENT)
    release_data = release_record.payload["data"]
    # Model a journal whose later roster event supersedes the roster used by
    # these otherwise valid receipts, before the release is replayed.
    newer_roster = SimpleNamespace(
        seq=release_record.seq,
        event=release_record.event,
        payload={
            "kind": ROSTER_EVENT,
            "data": {
                "organization_id": ORG,
                "roster_version": release_data["roster_version"] + 1,
                "roster_sha256": "c" * 64,
                "organization_key_id": release_data["organization_key_id"],
            },
        },
    )
    state.records.append(newer_roster)
    replay_record = SimpleNamespace(
        seq=release_record.seq + 1,
        event=release_record.event,
        intent_id=release_record.intent_id,
        timestamp=release_record.timestamp,
    )

    with pytest.raises(OutcomeValidationError, match="stale roster version"):
        replay_membership_event(
            state, replay_record, RELEASE_EVENT, release_data)


def test_replayed_nonce_is_rejected_across_cohort_periods_in_same_journal(
        tmp_path):
    pinned, roster, receipts, member_keys, _, _ = _fixture()
    store = _store(tmp_path)
    _verify(store, pinned, roster, receipts)
    next_period = [sign_member_attestation(
        organization_id=ORG,
        roster_version=1,
        roster_sha256=roster["signature"]["roster_sha256"],
        principal_id=f"{index + 1:032x}",
        member_private_key_pem=_pem_private(key),
        source_schema=COHORT["source_schema"],
        workflow_category=COHORT["workflow_category"],
        provider_family=COHORT["provider_family"],
        model_family=COHORT["model_family"],
        model_version=COHORT["model_version"],
        period="2027-01",
        nonce=(f"{index + 1:032x}" if index == 0 else f"{index + 101:032x}"),
        aggregate_sha256=AGGREGATE,
        issued_at_ms=2_500,
    ) for index, key in enumerate(member_keys)]
    with pytest.raises(OutcomeConflictError, match="nonce was replayed"):
        _verify(store, pinned, roster, next_period, period="2027-01")
