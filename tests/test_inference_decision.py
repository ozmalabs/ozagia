import hashlib

import pytest

from ozagia.integrations.ozma._delta import delta_events
from ozagia.integrations.ozma._delta.delta_ledger import _json
from ozagia.integrations.ozma.inference_decision import KIND, verify_decision


def signed(*, issued=1000, expires=2000, action="promote", parents=None):
    mesh = "mesh-a"
    ref = dict(
        action=action,
        expected="a" * 64,
        target="b" * 64,
        review_digest="c" * 64,
        generation=3,
        issued_ms=issued,
        expires_ms=expires,
    )
    parents = [] if parents is None else parents
    scope = "inference:" + mesh
    point = hashlib.sha256(_json([scope, KIND, ref, parents]).encode()).hexdigest()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    public = private.public_key()
    event = delta_events.envelope(
        dict(point=point, scope=scope, kind=KIND, ref=ref, parents=parents),
        signer="operator",
        private_key=private,
    )
    return event, public


def check(event, key):
    return verify_decision(
        event,
        signer="operator",
        key=key,
        mesh="mesh-a",
        action="promote",
        expected="a" * 64,
        target="b" * 64,
        review_digest="c" * 64,
        generation=3,
        now_ms=1500,
    )


def test_verifies_pinned_signed_rollout_event():
    event, key = signed()
    assert check(event, key) == event["record"]["point"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"issued": 0, "expires": 300001},
        {"issued": 2000, "expires": 1000},
        {"action": "approve"},
        {"parents": ["d" * 64]},
    ],
)
def test_rejects_invalid_decisions(kwargs):
    event, key = signed(**kwargs)
    with pytest.raises(ValueError):
        check(event, key)
