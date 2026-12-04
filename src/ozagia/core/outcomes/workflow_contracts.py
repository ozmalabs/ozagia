"""Versioned workflow-node and edge validation for outcomes work graphs.

This module is pure: it validates replayable JSON-shaped descriptors and does
not read or write the outcomes journal. Store/service code must call
``validate_workflow_graph`` with the full set of work rows for one intent
before appending a workflow change or applying replayed state.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from . import records as R
from .errors import OutcomeValidationError

NODE_SCHEMA = "ozagia.outcomes.workflow_node.v1"
EDGE_SCHEMA = "ozagia.outcomes.workflow_edge.v1"
NODE_TYPES = frozenset({"task", "branch", "join", "consultation", "verification"})
EDGE_TYPES = frozenset({"depends_on", "branch_outcome"})
MAX_WORKFLOW_NODES = 64
MAX_WORKFLOW_EDGES = 128
CONSULTATION_POLICY_SCHEMA = "ozagia.outcomes.consultation_policy.v1"

_NODE_FIELDS = frozenset({
    "schema", "node_type", "branch_group", "branch_outcomes",
    "children_by_outcome", "join_policy", "consultation_policy_ref",
    "consultation_approvers",
    "verification_profile_ref",
})
_EDGE_FIELDS = frozenset({
    "schema", "parent_id", "child_id", "edge_type", "branch_outcome",
})


def validate_workflow_node(value: Any) -> dict[str, Any]:
    """Return a normalized ``workflow_node.v1`` descriptor or raise.

    Unknown fields are rejected so a newer policy-bearing payload cannot be
    silently reinterpreted by an older replay implementation. Optional fields
    are copied only when valid and meaningful for the selected node type.
    """
    row = _mapping(value, "workflow_node")
    _strict_fields(row, _NODE_FIELDS, "workflow_node")
    if row.get("schema") != NODE_SCHEMA:
        raise OutcomeValidationError("workflow_node.schema is unsupported")
    node_type = row.get("node_type")
    if not isinstance(node_type, str) or node_type not in NODE_TYPES:
        raise OutcomeValidationError("workflow_node.node_type is unsupported")

    result: dict[str, Any] = {"schema": NODE_SCHEMA, "node_type": node_type}
    if node_type == "branch":
        result["branch_group"] = R.identifier(
            row.get("branch_group"), "workflow_node.branch_group")
        outcomes = _identifier_list(row.get("branch_outcomes"),
                                    "workflow_node.branch_outcomes")
        mapping = _children_mapping(row.get("children_by_outcome"), outcomes)
        result["branch_outcomes"] = outcomes
        result["children_by_outcome"] = mapping
    elif any(key in row for key in
             ("branch_group", "branch_outcomes", "children_by_outcome")):
        raise OutcomeValidationError(
            "branch fields are only valid for a branch workflow node")

    if node_type == "join":
        policy = row.get("join_policy")
        if policy not in ("all", "any"):
            raise OutcomeValidationError(
                "workflow_node.join_policy must be 'all' or 'any'")
        result["join_policy"] = policy
    elif "join_policy" in row:
        raise OutcomeValidationError(
            "workflow_node.join_policy is only valid for a join node")

    if node_type == "consultation":
        result["consultation_policy_ref"] = R.identifier(
            row.get("consultation_policy_ref"),
            "workflow_node.consultation_policy_ref")
        if "consultation_approvers" in row:
            result["consultation_approvers"] = _local_tty_respondents(
                row["consultation_approvers"],
                "workflow_node.consultation_approvers")
    elif "consultation_policy_ref" in row:
        raise OutcomeValidationError(
            "workflow_node.consultation_policy_ref is only valid for a consultation node")
    elif "consultation_approvers" in row:
        raise OutcomeValidationError(
            "workflow_node.consultation_approvers is only valid for a consultation node")

    if node_type == "verification":
        result["verification_profile_ref"] = R.identifier(
            row.get("verification_profile_ref"),
            "workflow_node.verification_profile_ref")
    elif "verification_profile_ref" in row:
        raise OutcomeValidationError(
            "workflow_node.verification_profile_ref is only valid for a verification node")

    return result


def validate_workflow_edge(value: Any) -> dict[str, Any]:
    """Return a normalized typed workflow edge or raise."""
    row = _mapping(value, "workflow_edge")
    _strict_fields(row, _EDGE_FIELDS, "workflow_edge")
    if row.get("schema") != EDGE_SCHEMA:
        raise OutcomeValidationError("workflow_edge.schema is unsupported")
    edge_type = row.get("edge_type")
    if not isinstance(edge_type, str) or edge_type not in EDGE_TYPES:
        raise OutcomeValidationError("workflow_edge.edge_type is unsupported")
    result: dict[str, Any] = {
        "schema": EDGE_SCHEMA,
        "parent_id": R.identifier(row.get("parent_id"), "workflow_edge.parent_id"),
        "child_id": R.identifier(row.get("child_id"), "workflow_edge.child_id"),
        "edge_type": edge_type,
    }
    if result["parent_id"] == result["child_id"]:
        raise OutcomeValidationError("workflow_edge cannot point to itself")
    if edge_type == "branch_outcome":
        result["branch_outcome"] = R.identifier(
            row.get("branch_outcome"), "workflow_edge.branch_outcome")
    elif "branch_outcome" in row:
        raise OutcomeValidationError(
            "workflow_edge.branch_outcome is only valid on branch_outcome edges")
    return result


def validate_workflow_graph(
    work_items: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    *,
    intent_id: str | None = None,
) -> dict[str, Any]:
    """Validate typed workflow records against one intent's work membership.

    Each work item has ``work_id`` and ``intent_id``. Its optional
    ``workflow_node`` is a ``workflow_node.v1`` descriptor. Legacy work rows
    without a descriptor are treated as ordinary task nodes, retaining their
    pre-v2 meaning. Edges must reference work IDs in this same collection.
    Branch outcome edges must exactly match their source descriptor's
    ``children_by_outcome`` mapping. The complete directed graph must be
    acyclic. Returns normalized nodes and edges for deterministic replay.
    """
    if not isinstance(work_items, Sequence) or isinstance(work_items, (str, bytes)):
        raise OutcomeValidationError("workflow work_items must be a sequence")
    if not isinstance(edges, Sequence) or isinstance(edges, (str, bytes)):
        raise OutcomeValidationError("workflow edges must be a sequence")
    if not work_items:
        raise OutcomeValidationError("workflow must contain at least one work item")
    if len(work_items) > MAX_WORKFLOW_NODES:
        raise OutcomeValidationError("workflow exceeds the supported node limit")
    if len(edges) > MAX_WORKFLOW_EDGES:
        raise OutcomeValidationError("workflow exceeds the supported edge limit")

    expected_intent = R.identifier(intent_id, "intent_id") if intent_id is not None else None
    normalized_nodes: dict[str, dict[str, Any]] = {}
    for index, raw_item in enumerate(work_items):
        item = _mapping(raw_item, f"work_items[{index}]")
        work_id = R.identifier(item.get("work_id"), f"work_items[{index}].work_id")
        row_intent = R.identifier(item.get("intent_id"), f"work_items[{index}].intent_id")
        if expected_intent is None:
            expected_intent = row_intent
        if row_intent != expected_intent:
            raise OutcomeValidationError("workflow nodes must belong to one intent")
        if work_id in normalized_nodes:
            raise OutcomeValidationError(f"duplicate workflow work_id {work_id!r}")
        descriptor = item.get("workflow_node")
        if descriptor is None:
            node = {"schema": NODE_SCHEMA, "node_type": "task"}
        else:
            node = validate_workflow_node(descriptor)
        normalized_nodes[work_id] = {"work_id": work_id, "intent_id": row_intent,
                                     "workflow_node": node}

    normalized_edges: list[dict[str, Any]] = []
    edge_keys: set[tuple[str, str, str, str | None]] = set()
    outgoing: dict[str, list[dict[str, Any]]] = {work_id: [] for work_id in normalized_nodes}
    incoming_dependencies: dict[str, set[str]] = {
        work_id: set() for work_id in normalized_nodes}
    adjacency: dict[str, list[str]] = {work_id: [] for work_id in normalized_nodes}
    for index, raw_edge in enumerate(edges):
        edge = validate_workflow_edge(raw_edge)
        parent_id, child_id = edge["parent_id"], edge["child_id"]
        if parent_id not in normalized_nodes or child_id not in normalized_nodes:
            raise OutcomeValidationError(
                f"workflow edge {index} references work outside this intent")
        key = (parent_id, child_id, edge["edge_type"], edge.get("branch_outcome"))
        if key in edge_keys:
            raise OutcomeValidationError("duplicate workflow edge")
        edge_keys.add(key)
        outgoing[parent_id].append(edge)
        if edge["edge_type"] == "depends_on":
            incoming_dependencies[child_id].add(parent_id)
        adjacency[parent_id].append(child_id)
        normalized_edges.append(edge)

    for work_id, item in normalized_nodes.items():
        if (item["workflow_node"]["node_type"] == "join"
                and len(incoming_dependencies[work_id]) < 2):
            raise OutcomeValidationError(
                f"join node {work_id!r} requires at least two incoming "
                "depends_on edges")

    _check_branch_edges(normalized_nodes, outgoing)
    _check_acyclic(adjacency)
    normalized_edges.sort(key=lambda edge: (
        edge["parent_id"], edge["child_id"], edge["edge_type"],
        edge.get("branch_outcome", "")))
    return {
        "schema": "ozagia.outcomes.workflow_graph.v1",
        "intent_id": expected_intent,
        "nodes": normalized_nodes,
        "edges": normalized_edges,
    }


def selected_branch_children(node: Mapping[str, Any], outcome: str) -> list[str]:
    """Return the declared children for a branch outcome, never caller IDs."""
    validated = validate_workflow_node(node)
    if validated["node_type"] != "branch":
        raise OutcomeValidationError("branch selection requires a branch node")
    outcome_id = R.identifier(outcome, "branch_outcome")
    try:
        return list(validated["children_by_outcome"][outcome_id])
    except KeyError as exc:
        raise OutcomeValidationError("branch outcome is not declared") from exc


def skipped_branch_children(node: Mapping[str, Any], outcome: str) -> list[str]:
    """Return all branch children that become skipped for the selected outcome."""
    validated = validate_workflow_node(node)
    if validated["node_type"] != "branch":
        raise OutcomeValidationError("branch selection requires a branch node")
    selected = set(selected_branch_children(validated, outcome))
    all_children = {
        child_id
        for child_ids in validated["children_by_outcome"].values()
        for child_id in child_ids
    }
    return sorted(all_children - selected)


def validate_consultation_policy(value: Any) -> dict[str, Any]:
    """Validate a conservative, data-only consultation policy.

    This contract describes how many distinct response labels are needed and
    which outcomes may be recorded. It does not authenticate respondents,
    contact a model/person, or authorize workflow mutations. Until a trusted
    response channel and journal event exist, callers must treat the result as
    a proposal only.
    """
    row = _mapping(value, "consultation_policy")
    allowed = {"schema", "policy_ref", "required_responses", "outcomes",
               "allowed_respondents"}
    _strict_fields(row, allowed, "consultation_policy")
    if row.get("schema") != CONSULTATION_POLICY_SCHEMA:
        raise OutcomeValidationError("consultation_policy.schema is unsupported")
    policy_ref = R.identifier(row.get("policy_ref"), "consultation_policy.policy_ref")
    count = row.get("required_responses")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 64:
        raise OutcomeValidationError(
            "consultation_policy.required_responses must be an integer from 1 to 64")
    outcomes = _identifier_list(row.get("outcomes"), "consultation_policy.outcomes")
    if len(outcomes) < 2:
        raise OutcomeValidationError("consultation_policy requires at least two outcomes")
    result = {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": policy_ref,
        "required_responses": count,
        "outcomes": outcomes,
    }
    if "allowed_respondents" in row:
        result["allowed_respondents"] = _local_tty_respondents(
            row.get("allowed_respondents"),
            "consultation_policy.allowed_respondents")
    return result


def _local_tty_respondents(value: Any, name: str) -> list[str]:
    respondents = _identifier_list(value, name)
    if len(respondents) > 64:
        raise OutcomeValidationError(f"{name} exceeds 64 entries")
    for respondent in respondents:
        prefix, separator, uid = respondent.partition(":")
        if (prefix != "local-tty-uid" or not separator or not uid.isdigit()):
            raise OutcomeValidationError(
                f"{name} entries must be local-tty-uid:<numeric uid>")
    return respondents


def evaluate_consultation(
    policy: Mapping[str, Any], responses: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Summarize explicit response labels without choosing through conflict.

    Duplicate respondent refs are rejected. A result is ``pending`` until the
    threshold is reached; it is ``proposed`` only when every response agrees.
    Disagreement is ``needs_resolution``. These are advisory calculations,
    never durable decisions or approval records.
    """
    validated = validate_consultation_policy(policy)
    if not isinstance(responses, Sequence) or isinstance(responses, (str, bytes)):
        raise OutcomeValidationError("consultation responses must be a sequence")
    seen: set[str] = set()
    normalized: list[dict[str, str]] = []
    for index, response in enumerate(responses):
        row = _mapping(response, f"consultation responses[{index}]")
        _strict_fields(row, {"respondent_ref", "outcome"}, "consultation response")
        respondent = R.identifier(row.get("respondent_ref"), "respondent_ref")
        outcome = R.identifier(row.get("outcome"), "outcome")
        if respondent in seen:
            raise OutcomeValidationError("consultation respondent refs must be unique")
        if ("allowed_respondents" in validated
                and respondent not in validated["allowed_respondents"]):
            raise OutcomeValidationError(
                "consultation respondent is not an allowed approver")
        if outcome not in validated["outcomes"]:
            raise OutcomeValidationError("consultation response outcome is not allowed")
        seen.add(respondent)
        normalized.append({"respondent_ref": respondent, "outcome": outcome})
    if len(normalized) < validated["required_responses"]:
        status, proposed = "pending", None
    else:
        distinct = {item["outcome"] for item in normalized}
        status, proposed = (("proposed", next(iter(distinct)))
                            if len(distinct) == 1 else ("needs_resolution", None))
    return {
        "schema": "ozagia.outcomes.consultation_evaluation.v1",
        "policy_ref": validated["policy_ref"],
        "status": status,
        "proposed_outcome": proposed,
        "responses": normalized,
    }


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise OutcomeValidationError(f"{name} must be an object")
    if any(not isinstance(key, str) for key in value):
        raise OutcomeValidationError(f"{name} keys must be strings")
    return value


def _strict_fields(row: Mapping[str, Any], allowed: frozenset[str], name: str) -> None:
    unknown = sorted(set(row) - allowed)
    if unknown:
        raise OutcomeValidationError(
            f"{name} has unsupported field(s): {', '.join(unknown)}")


def _identifier_list(value: Any, name: str) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise OutcomeValidationError(f"{name} must be a list")
    if not 1 <= len(value) <= R.MAX_LIST:
        raise OutcomeValidationError(f"{name} must contain 1..{R.MAX_LIST} items")
    result = [R.identifier(item, name) for item in value]
    if len(set(result)) != len(result):
        raise OutcomeValidationError(f"{name} contains duplicates")
    return result


def _children_mapping(value: Any, outcomes: list[str]) -> dict[str, list[str]]:
    mapping = _mapping(value, "workflow_node.children_by_outcome")
    if set(mapping) != set(outcomes):
        raise OutcomeValidationError(
            "workflow_node.children_by_outcome keys must match branch_outcomes")
    result: dict[str, list[str]] = {}
    ownership: dict[str, str] = {}
    for outcome in outcomes:
        children = _identifier_list(mapping[outcome],
                                    f"children_by_outcome.{outcome}")
        for child_id in children:
            prior = ownership.get(child_id)
            if prior is not None:
                raise OutcomeValidationError(
                    f"branch child {child_id!r} is assigned to multiple outcomes")
            ownership[child_id] = outcome
        result[outcome] = children
    return result


def _check_branch_edges(
    nodes: Mapping[str, Mapping[str, Any]],
    outgoing: Mapping[str, list[dict[str, Any]]],
) -> None:
    for parent_id, item in nodes.items():
        descriptor = item["workflow_node"]
        branch_edges = [edge for edge in outgoing[parent_id]
                        if edge["edge_type"] == "branch_outcome"]
        other_edges = [edge for edge in outgoing[parent_id]
                       if edge["edge_type"] == "depends_on"]
        if descriptor["node_type"] != "branch":
            if branch_edges:
                raise OutcomeValidationError(
                    "branch_outcome edge parent must be a branch node")
            continue
        branch_children = {edge["child_id"] for edge in branch_edges}
        if any(edge["child_id"] not in branch_children
               for edge in other_edges):
            raise OutcomeValidationError(
                "branch dependency edges must use branch_outcome on declared children")
        actual: dict[str, set[str]] = {}
        for edge in branch_edges:
            outcome = edge["branch_outcome"]
            if outcome not in descriptor["branch_outcomes"]:
                raise OutcomeValidationError(
                    f"branch edge uses undeclared outcome {outcome!r}")
            actual.setdefault(outcome, set()).add(edge["child_id"])
        expected = {outcome: set(child_ids) for outcome, child_ids
                    in descriptor["children_by_outcome"].items()}
        if actual != expected:
            raise OutcomeValidationError(
                "branch_outcome edges must exactly match children_by_outcome")


def _check_acyclic(adjacency: Mapping[str, list[str]]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            raise OutcomeValidationError("workflow graph contains a cycle")
        if node_id in visited:
            return
        visiting.add(node_id)
        for child_id in adjacency[node_id]:
            visit(child_id)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in adjacency:
        visit(node_id)


__all__ = [
    "EDGE_SCHEMA", "EDGE_TYPES", "MAX_WORKFLOW_EDGES", "MAX_WORKFLOW_NODES",
    "NODE_SCHEMA", "NODE_TYPES", "selected_branch_children",
    "skipped_branch_children", "validate_workflow_edge", "validate_workflow_graph",
    "validate_workflow_node",
]
