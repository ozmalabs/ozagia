import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.integrations.ozma._delta import delta_events
from ozagia.integrations.ozma._delta.delta_ledger import Ledger
from ozagia.integrations.ozma.inference_decision import KIND
from ozagia.integrations.ozma.inference_history import verify_history


def test_signed_history_and_tamper_detection(tmp_path):
    private = Ed25519PrivateKey.generate()
    ledger = Ledger(tmp_path / "ledger.db")
    digest = "a" * 64
    from ozagia.harness.turn_mesh import local_graph

    prior = local_graph("lab")
    before, after = prior["revision"], "c" * 64
    ref = dict(
        action="promote",
        expected=before,
        target=after,
        review_digest=digest,
        generation=0,
        issued_ms=10,
        expires_ms=100,
    )
    point = ledger.append("inference:lab", KIND, ref)
    event = delta_events.envelope(
        dict(scope="inference:lab", kind=KIND, point=point, ref=ref, parents=[]),
        signer="operator",
        private_key=private,
    )
    row = dict(
        mesh="lab",
        generation=1,
        point=point,
        action="promote",
        target=after,
        review_digest=digest,
        prior=prior,
        decision=event,
        at_ms=20,
    )
    assert verify_history([row], mesh="lab", keys={"operator": private.public_key()}) is None
    with pytest.raises(ValueError, match="signer"):
        verify_history([row], mesh="lab", keys={})
    row["review_digest"] = "d" * 64
    with pytest.raises(ValueError):
        verify_history([row], mesh="lab", keys={"operator": private.public_key()})


def test_rejects_shape_and_unknown_signer():
    with pytest.raises(ValueError):
        verify_history([{}], mesh="lab", keys={})
