from __future__ import annotations

import pytest

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.workflow_contracts import (
    CONSULTATION_POLICY_SCHEMA,
    EDGE_SCHEMA,
    NODE_SCHEMA,
    evaluate_consultation,
    selected_branch_children,
    skipped_branch_children,
    validate_workflow_edge,
    validate_workflow_graph,
    validate_workflow_node,
    validate_consultation_policy,
)


def _node(node_type: str = "task", **fields):
    return {"schema": NODE_SCHEMA, "node_type": node_type, **fields}


def _edge(parent: str, child: str, edge_type: str = "depends_on", **fields):
    return {"schema": EDGE_SCHEMA, "parent_id": parent, "child_id": child,
            "edge_type": edge_type, **fields}


def _item(work_id: str, workflow_node=None, *, intent_id: str = "intent-1"):
    row = {"work_id": work_id, "intent_id": intent_id}
    if workflow_node is not None:
        row["workflow_node"] = workflow_node
    return row


def test_task_and_join_descriptors_are_normalized():
    assert validate_workflow_node(_node()) == _node()
    assert validate_workflow_node(_node("join", join_policy="all")) == _node(
        "join", join_policy="all")


@pytest.mark.parametrize(
    "descriptor",
    [
        {"schema": "wrong", "node_type": "task"},
        _node("unknown"),
        {**_node(), "policy": "model decides"},
        _node("join"),
        _node("join", join_policy=[]),
        _node("consultation"),
        _node("verification"),
        _node("task", branch_group="g"),
    ],
)
def test_invalid_or_unsupported_node_descriptors_fail_closed(descriptor):
    with pytest.raises(OutcomeValidationError):
        validate_workflow_node(descriptor)


def test_branch_descriptor_requires_complete_outcome_child_map():
    valid = _node(
        "branch",
        branch_group="review-route",
        branch_outcomes=["needs-review", "no-review"],
        children_by_outcome={"needs-review": ["review"], "no-review": ["ship"]},
    )
    assert validate_workflow_node(valid) == valid
    with pytest.raises(OutcomeValidationError, match="keys must match"):
        validate_workflow_node({**valid, "children_by_outcome": {"needs-review": ["review"]}})
    with pytest.raises(OutcomeValidationError, match="multiple outcomes"):
        validate_workflow_node({
            **valid,
            "children_by_outcome": {"needs-review": ["same"], "no-review": ["same"]},
        })
    with pytest.raises(OutcomeValidationError, match="duplicates"):
        validate_workflow_node({**valid, "branch_outcomes": ["same", "same"]})


def _consultation_policy(**fields):
    return {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "review-policy",
        "required_responses": 2,
        "outcomes": ["accept", "revise"],
        **fields,
    }


def test_consultation_policy_is_bounded_and_requires_multiple_outcomes():
    policy = _consultation_policy()
    assert validate_consultation_policy(policy) == policy
    for count in (True, 0, 65, "2"):
        with pytest.raises(OutcomeValidationError):
            validate_consultation_policy(_consultation_policy(required_responses=count))
    with pytest.raises(OutcomeValidationError, match="at least two"):
        validate_consultation_policy(_consultation_policy(outcomes=["accept"]))


def test_consultation_evaluation_never_resolves_disagreement():
    policy = _consultation_policy()
    pending = evaluate_consultation(policy, [{"respondent_ref": "a", "outcome": "accept"}])
    assert pending["status"] == "pending"
    assert pending["proposed_outcome"] is None
    agreed = evaluate_consultation(policy, [
        {"respondent_ref": "a", "outcome": "accept"},
        {"respondent_ref": "b", "outcome": "accept"},
    ])
    assert agreed["status"] == "proposed"
    assert agreed["proposed_outcome"] == "accept"
    conflict = evaluate_consultation(policy, [
        {"respondent_ref": "a", "outcome": "accept"},
        {"respondent_ref": "b", "outcome": "revise"},
    ])
    assert conflict["status"] == "needs_resolution"
    assert conflict["proposed_outcome"] is None


def test_consultation_evaluation_rejects_duplicates_and_unknown_outcomes():
    policy = _consultation_policy()
    with pytest.raises(OutcomeValidationError, match="unique"):
        evaluate_consultation(policy, [
            {"respondent_ref": "a", "outcome": "accept"},
            {"respondent_ref": "a", "outcome": "accept"},
        ])
    with pytest.raises(OutcomeValidationError, match="not allowed"):
        evaluate_consultation(policy, [{"respondent_ref": "a", "outcome": "skip"}])


def test_branch_selection_derives_children_and_skipped_children():
    branch = _node(
        "branch",
        branch_group="route",
        branch_outcomes=["accept", "revise"],
        children_by_outcome={"accept": ["deliver"], "revise": ["edit"]},
    )
    assert selected_branch_children(branch, "accept") == ["deliver"]
    assert skipped_branch_children(branch, "accept") == ["edit"]
    with pytest.raises(OutcomeValidationError, match="not declared"):
        selected_branch_children(branch, "bypass")


def test_workflow_graph_checks_membership_branch_edges_and_stable_sort():
    branch = _node(
        "branch",
        branch_group="route",
        branch_outcomes=["accept", "revise"],
        children_by_outcome={"accept": ["deliver"], "revise": ["edit"]},
    )
    rows = [
        _item("branch", branch),
        _item("deliver"),
        _item("edit"),
    ]
    graph = validate_workflow_graph(
        rows,
        [
            _edge("branch", "edit", "branch_outcome", branch_outcome="revise"),
            _edge("branch", "deliver", "branch_outcome", branch_outcome="accept"),
        ],
        intent_id="intent-1",
    )
    assert graph["intent_id"] == "intent-1"
    assert [edge["child_id"] for edge in graph["edges"]] == ["deliver", "edit"]
    with pytest.raises(OutcomeValidationError, match="exactly match"):
        validate_workflow_graph(
            rows,
            [_edge("branch", "deliver", "branch_outcome", branch_outcome="accept")],
            intent_id="intent-1",
        )
    with pytest.raises(OutcomeValidationError, match="outside this intent"):
        validate_workflow_graph(
            rows, [_edge("branch", "foreign")], intent_id="intent-1")


def test_join_requires_two_explicit_same_intent_prerequisites():
    join = _node("join", join_policy="all")
    rows = [_item("left"), _item("right"), _item("join", join)]
    edges = [_edge("left", "join"), _edge("right", "join")]
    graph = validate_workflow_graph(rows, edges, intent_id="intent-1")
    assert graph["nodes"]["join"]["workflow_node"]["join_policy"] == "all"

    with pytest.raises(OutcomeValidationError, match="at least two incoming"):
        validate_workflow_graph(
            rows, [_edge("left", "join")], intent_id="intent-1")

    with pytest.raises(OutcomeValidationError, match="outside this intent"):
        validate_workflow_graph(
            rows, [_edge("left", "join"), _edge("foreign", "join")],
            intent_id="intent-1")


def test_workflow_graph_rejects_mixed_intents_duplicate_edges_and_cycles():
    with pytest.raises(OutcomeValidationError, match="at least one work item"):
        validate_workflow_graph([], [])
    with pytest.raises(OutcomeValidationError, match="one intent"):
        validate_workflow_graph([_item("a"), _item("b", intent_id="other")], [])
    with pytest.raises(OutcomeValidationError, match="duplicate workflow edge"):
        validate_workflow_graph(
            [_item("a"), _item("b")],
            [_edge("a", "b"), _edge("a", "b")],
        )
    with pytest.raises(OutcomeValidationError, match="contains a cycle"):
        validate_workflow_graph(
            [_item("a"), _item("b")],
            [_edge("a", "b"), _edge("b", "a")],
        )


def test_non_branch_cannot_own_branch_edge_or_branch_node_dependency():
    with pytest.raises(OutcomeValidationError, match="parent must be a branch"):
        validate_workflow_graph(
            [_item("a"), _item("b")],
            [_edge("a", "b", "branch_outcome", branch_outcome="x")],
        )
    branch = _node(
        "branch", branch_group="route", branch_outcomes=["x"],
        children_by_outcome={"x": ["b"]},
    )
    with pytest.raises(OutcomeValidationError, match="must use branch_outcome"):
        validate_workflow_graph(
            [_item("a", branch), _item("b")], [_edge("a", "b")])


def test_edges_reject_unknown_fields_and_self_reference():
    with pytest.raises(OutcomeValidationError, match="unsupported field"):
        validate_workflow_edge({**_edge("a", "b"), "policy": "x"})
    with pytest.raises(OutcomeValidationError, match="point to itself"):
        validate_workflow_edge(_edge("a", "a"))
