"""Deterministic checkpoints for verified inference rollout history."""

from copy import deepcopy

from ._delta.inference_routing import _digest

SCHEMA = "ozagia.inference.checkpoint.v1"


def _history(records):
    if type(records) is not list:
        raise ValueError("Inference checkpoint history must be a list.")
    result = deepcopy(records)
    last_generation = 0
    points = set()
    for record in result:
        if (
            type(record) is not dict
            or type(record.get("generation")) is not int
            or record["generation"] <= last_generation
            or not isinstance(record.get("point"), str)
            or not record["point"]
        ):
            raise ValueError("Invalid or unordered inference history record.")
        if record["point"] in points:
            raise ValueError("Duplicate inference history point.")
        points.add(record["point"])
        last_generation = record["generation"]
    return result


def _validate_previous(previous):
    if type(previous) is not dict or set(previous) != {
        "schema",
        "mesh",
        "generation",
        "revision",
        "count",
        "digest",
    }:
        raise ValueError("Invalid previous inference checkpoint.")
    if (
        previous["schema"] != SCHEMA
        or not isinstance(previous["mesh"], str)
        or type(previous["generation"]) is not int
        or previous["generation"] < 0
        or not isinstance(previous["revision"], str)
        or type(previous["count"]) is not int
        or previous["count"] < 0
        or not isinstance(previous["digest"], str)
    ):
        raise ValueError("Invalid previous inference checkpoint.")


def checkpoint(mesh, generation, revision, records, *, previous=None):
    """Return a detached checkpoint bound to the complete ordered record history.

    Records are JSON-decoded dictionaries. When ``previous`` is provided, its
    history digest must match the corresponding prefix of ``records``.
    """
    if not isinstance(mesh, str) or not mesh or type(generation) is not int or generation < 0:
        raise ValueError("Invalid inference checkpoint mesh or generation.")
    if not isinstance(revision, str) or not revision:
        raise ValueError("Invalid inference checkpoint revision.")
    history = _history(records)
    if history and history[-1]["generation"] > generation:
        raise ValueError("History is newer than the checkpoint generation.")
    if previous is not None:
        _validate_previous(previous)
        if previous["mesh"] != mesh:
            raise ValueError("Previous checkpoint belongs to another mesh.")
        if generation < previous["generation"] or len(history) < previous["count"]:
            raise ValueError("Inference checkpoint rollback or truncation.")
        prefix = history[: previous["count"]]
        if len(prefix) != previous["count"] or _digest(prefix) != previous["digest"]:
            raise ValueError("Inference checkpoint history prefix changed.")
        if prefix and prefix[-1]["generation"] > previous["generation"]:
            raise ValueError("Previous checkpoint generation does not match its history.")
        if (
            prefix
            and prefix[-1]["generation"] == previous["generation"]
            and prefix[-1].get("target", previous["revision"]) != previous["revision"]
        ):
            raise ValueError("Previous revision does not match its history.")
        if len(history) > len(prefix):
            first = history[len(prefix)]
            if (
                first["generation"] == previous["generation"] + 1
                and first.get("prior", {}).get("revision", previous["revision"])
                != previous["revision"]
            ):
                raise ValueError("Next rollout does not extend the previous revision.")
        if previous["generation"] == generation and (
            revision != previous["revision"] or len(history) != previous["count"]
        ):
            raise ValueError("Inference checkpoint changed without a generation advance.")
        if any(r["generation"] <= previous["generation"] for r in history[previous["count"] :]):
            raise ValueError("New history records must advance beyond the previous generation.")
    return {
        "schema": SCHEMA,
        "mesh": mesh,
        "generation": generation,
        "revision": revision,
        "count": len(history),
        "digest": _digest(history),
    }
