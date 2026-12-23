"""Read-only owner and artifact checks for a host-selected G07 binding."""

from copy import deepcopy
from hashlib import sha256
import re
import time

from ozagia.core import consumer_intake as intake
from .local_authority import digest, require, verify

KIND = "org.ozagia.consumer-observation/1"


def inspect_owner(
    event,
    *,
    consumer,
    expected,
    snapshot,
    policy,
    checkpoint,
    artifact,
    stopped,
    clock=lambda: time.time_ns() // 1_000_000,
):
    """Host supplies current pins and artifact bytes independently of the envelope."""
    require(consumer in intake.CONSUMERS and consumer != "studio")
    require(type(snapshot) is str and re.fullmatch("[a-f0-9]{64}", snapshot))
    submitted = deepcopy(event)
    binding = deepcopy(expected)
    intake.validate_binding(binding, observation=False)
    require(binding["consumer"] == consumer)
    pin = checkpoint()

    def current():
        require(stopped() is False and checkpoint() == pin)
        authority = deepcopy(policy())
        require(
            type(authority) is dict
            and digest(authority) == pin
            and set(authority)
            == {
                "snapshot",
                "consumer",
                "binding",
                "principal",
                "key",
                "valid_from_ms",
                "expires_at_ms",
                "revoked",
            }
        )
        require(
            authority["snapshot"] == snapshot
            and authority["consumer"] == consumer
            and authority["binding"] == digest(binding)
            and authority["principal"] == binding["owner"]
            and authority["revoked"] is False
        )
        record = verify(submitted, authority["principal"], authority["key"])
        require(
            record["kind"] == KIND and record["scope"] == intake.TASK and record["parents"] == []
        )
        ref = record["ref"]
        require(
            type(ref) is dict
            and set(ref) == {"snapshot", "policy", "observation"}
            and ref["snapshot"] == snapshot
            and ref["policy"] == pin
        )
        row = ref["observation"]
        intake.validate_binding(row, observation=True)
        require(
            row["status"] == "observed" and digest({k: row[k] for k in binding}) == digest(binding)
        )
        now = clock()
        start = authority["valid_from_ms"]
        end = authority["expires_at_ms"]
        require(
            all(type(v) is int for v in (start, end, now))
            and 0 <= start <= row["observed_at_ms"] <= now < end
            and now < row["expires_at_ms"]
            and now - row["observed_at_ms"] <= row["max_age_ms"]
        )
        require(checkpoint() == pin and stopped() is False)
        return record["point"], now

    point, start = current()
    raw = artifact()
    require(
        type(raw) is bytes
        and 0 < len(raw) <= 16 * 1024 * 1024
        and sha256(raw).hexdigest() == binding["artifact_digest"]
    )
    require(
        artifact() == raw
        and digest(event) == digest(submitted)
        and digest(expected) == digest(binding)
    )
    again, end = current()
    require(point == again and start <= end)
    return dict(
        snapshot=snapshot,
        consumer=consumer,
        policy=pin,
        point=point,
        binding=digest(binding),
        artifact=binding["artifact_digest"],
        checked_at_ms=end,
        signature_verified=True,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )
