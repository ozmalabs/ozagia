from hashlib import sha256
import pytest
from ozagia.integrations.ozma import consumer_owner as owner, local_authority as a


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "signature",
        "stale",
        "expiry",
        "future",
        "rollback",
        "revoked",
        "rotation",
        "stop",
        "artifact",
        "changed",
        "consumer",
        "snapshot",
        "owner",
        "target",
        "skipped",
        "studio",
    ],
)
def test_one_owner(tmp_path, fault):
    pytest.importorskip("cryptography", minversion="43")
    key, pub = a.identity()
    raw = b"private test result"
    snapshot = "a" * 64
    name = "studio" if fault == "studio" else "ozagia"
    binding = dict(
        consumer=name,
        owner="producer",
        owner_revision="b" * 40,
        sdk_revision="c" * 40,
        consumer_revision="d" * 40,
        operation="read",
        direction="in",
        scope="test",
        target="sample",
        artifact_digest=sha256(raw).hexdigest(),
        expires_at_ms=200,
        max_age_ms=50,
    )
    policy = dict(
        snapshot=snapshot,
        consumer=name,
        binding=a.digest(binding),
        principal="other" if fault == "owner" else "producer",
        key=pub,
        valid_from_ms=1,
        expires_at_ms=150 if fault == "expiry" else 300,
        revoked=fault == "revoked",
    )
    pin = a.digest(policy)
    row = dict(binding, observed_at_ms=100, status="skipped" if fault == "skipped" else "observed")
    if fault == "target":
        row["target"] = "another"
    ledger = a.Ledger(tmp_path / "ledger")
    ledger.append(
        owner.intake.TASK,
        owner.KIND,
        dict(snapshot="e" * 64 if fault == "snapshot" else snapshot, policy=pin, observation=row),
    )
    event = a.delta_events.envelope(
        ledger.feed()[0],
        signer="producer",
        private_key=a.identity()[0] if fault == "signature" else key,
    )
    now = 150
    stop = False
    calls = 0

    def artifact():
        nonlocal pin, now, stop, calls
        calls += 1
        if fault == "rotation":
            pin = "f" * 64
        if fault == "stop":
            stop = True
        if fault == "rollback":
            now = 149
        if fault == "stale":
            now = 151
        if fault == "artifact" or (fault == "changed" and calls > 1):
            return b"different"
        return raw

    def run():
        return owner.inspect_owner(
            event,
            consumer="controller" if fault == "consumer" else name,
            expected=binding,
            snapshot=snapshot,
            policy=lambda: policy,
            checkpoint=lambda: pin,
            artifact=artifact,
            stopped=lambda: stop,
            clock=lambda: 99 if fault == "future" else now,
        )

    if fault != "none":
        with pytest.raises(PermissionError):
            run()
    else:
        report = run()
        assert (
            report["signature_verified"]
            and report["acceptance"] is None
            and not report["dispatch_authorized"]
        )
