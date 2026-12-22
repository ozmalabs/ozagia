from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment, resolve_shadow


def rule(key, value, source):
    return IntentRule(key, value, "mandatory", Provenance("explicit", source))


def test_budget_cap_is_minimum_with_all_provenance():
    policy = resolve_policy([rule("budget_cap", 9, "project"), rule("budget_cap", 4, "task")])
    cap = policy.get("budget_cap")
    assert cap.value == 4
    assert {p.source for p in cap.provenance} == {"project", "task"}


def test_destinations_intersect_and_route_obeys_intersection():
    policy = resolve_policy([rule("allowed_destinations", ["a", "b"], "project"),
                             rule("allowed_destinations", ["b", "c"], "task")])
    assert policy.get("allowed_destinations").value == ("b",)
    catalog = CatalogSnapshot("r", (Deployment("a", True, True, ("answer",)),
                                     Deployment("b", True, True, ("answer",))))
    assert resolve_shadow(task="question", policy=policy, catalog=catalog).deployment == "b"


def test_unknown_mandatory_locality_and_unsupported_route_constraint_block():
    catalog = CatalogSnapshot("r", (Deployment("a", True, True, ("answer",)),))
    for k, v in (("locality", "maybe"), ("routing_constraint", {"mode": "mesh"})):
        policy = resolve_policy([rule(k, v, "owner")])
        # Unknown locality is explicitly rejected. Structured routing
        # constraints are rejected rather than silently interpreted.
        result = resolve_shadow(task="question", policy=policy, catalog=catalog)
        assert result.route == "blocked"
