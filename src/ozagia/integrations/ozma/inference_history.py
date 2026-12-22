"""Offline verification of append-only inference rollout history."""

from .inference_decision import verify_decision
from .inference_candidate import _graph

_FIELDS = {
    "mesh",
    "generation",
    "point",
    "action",
    "target",
    "review_digest",
    "prior",
    "decision",
    "at_ms",
}


def verify_history(records, *, mesh, keys):
    """Verify signed rollout rows and their graph-transition continuity."""
    if not isinstance(mesh, str) or not isinstance(keys, dict):
        raise ValueError("invalid history verification context")
    previous_generation = None
    previous_target = None
    points = set()
    last_promotion = None
    for row in records:
        if type(row) is not dict or set(row) != _FIELDS:
            raise ValueError("invalid rollout history row")
        if row["mesh"] != mesh:
            raise ValueError("rollout mesh mismatch")
        generation, point, action, target = (
            row["generation"],
            row["point"],
            row["action"],
            row["target"],
        )
        if (
            type(generation) is not int
            or generation < 1
            or type(row["at_ms"]) is not int
            or row["at_ms"] < 0
        ):
            raise ValueError("invalid rollout generation or time")
        if generation <= (previous_generation or 0):
            raise ValueError("rollout generations must increase")
        if type(point) is not str or point in points:
            raise ValueError("duplicate or invalid rollout point")
        points.add(point)
        prior = _graph(row["prior"], "history prior")
        if (
            prior.get("mesh") != mesh
            or prior["revision"] == target
            or prior["expires_ms"] <= row["at_ms"]
        ):
            raise ValueError("invalid rollout prior")
        if action not in ("promote", "rollback"):
            raise ValueError("invalid rollout action")
        decision = row["decision"]
        try:
            signer = decision["signer"]
            key = keys[signer]
        except (TypeError, KeyError) as exc:
            raise ValueError("unknown rollout signer") from exc
        signed_generation = generation - 1
        verified = verify_decision(
            decision,
            signer=signer,
            key=key,
            mesh=mesh,
            action=action,
            expected=prior["revision"],
            target=target,
            review_digest=row["review_digest"],
            generation=signed_generation,
            now_ms=row["at_ms"],
        )
        if verified != point:
            raise ValueError("rollout point mismatch")
        if previous_generation is not None:
            has_gap = generation > previous_generation + 1
            if not has_gap and prior["revision"] != previous_target:
                raise ValueError("discontinuous rollout predecessor")
            if has_gap and action != "promote":
                raise ValueError("generation gap must end in a promotion")
        if action == "rollback":
            if (
                last_promotion is None
                or prior["revision"] != last_promotion["target"]
                or target != last_promotion["prior"]
                or row["review_digest"] != last_promotion["review_digest"]
            ):
                raise ValueError("rollback does not reverse the immediate promotion")
            last_promotion = None
        else:
            last_promotion = {
                "prior": prior["revision"],
                "target": target,
                "review_digest": row["review_digest"],
            }
        previous_generation, previous_target = generation, target
    return None
