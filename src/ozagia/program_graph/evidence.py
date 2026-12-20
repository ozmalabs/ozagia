"""Validation planning and revision-bound execution evidence.

This module is pure: callers provide graph/context data and run commands themselves.
"""

import math

from . import planning


def validation_plan(
    doc: dict, context: dict, package: str, changed: list[str], contracts: list[dict]
) -> dict:
    """Build evidence bound to ``doc``'s current head and context fingerprint.

    Contracts have ``requirement``, ``target_node``, ``test`` and ``assumptions``.
    Dependency IDs are package IDs; changed values and contract targets are
    syntax IDs. ``test`` is descriptive command text, never run here.
    """
    from .model import current

    tree = current(doc)
    fingerprint = context["fingerprint"]
    dependencies = context["dependencies"]
    if package not in dependencies:
        raise ValueError("package is absent from context dependencies")
    if not set(changed) <= tree["nodes"].keys():
        raise ValueError("unknown changed node")
    for contract in contracts:
        if not all(
            key in contract for key in ("requirement", "target_node", "test", "assumptions")
        ):
            raise ValueError("contract requires requirement, target_node, test and assumptions")
        if (
            contract["target_node"] not in tree["nodes"]
            and contract["target_node"] not in dependencies
        ):
            raise ValueError("unknown contract target")
    dag = planning.plan(dependencies, [package])
    # Conservative: every contract in the edited file, plus downstream packages.
    affected = set(dag["affected"]) | tree["nodes"].keys()
    impacted = [c for c in contracts if c["target_node"] in affected]
    return {
        "revision": doc["head"],
        "fingerprint": fingerprint,
        "package": package,
        "changed": list(changed),
        "dag": dag,
        "contracts": impacted,
        "results": [],
    }


def attach_result(
    plan: dict,
    *,
    revision: str,
    fingerprint: str,
    command: list[str],
    passed: bool,
    elapsed_ms: float,
) -> dict:
    """Attach caller-produced command evidence, rejecting stale revision/context."""
    if revision != plan["revision"] or fingerprint != plan["fingerprint"]:
        raise ValueError("stale validation evidence")
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(arg, str) for arg in command)
    ):
        raise ValueError("command must be a list of strings")
    if not isinstance(passed, bool) or not math.isfinite(elapsed_ms) or elapsed_ms < 0:
        raise ValueError("elapsed_ms must be non-negative")
    return {
        **plan,
        "results": [
            *plan.get("results", []),
            {
                "revision": revision,
                "fingerprint": fingerprint,
                "command": list(command),
                "passed": bool(passed),
                "elapsed_ms": float(elapsed_ms),
            },
        ],
    }
