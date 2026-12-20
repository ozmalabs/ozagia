"""Pure integration of bounded plans with typed program-graph edits."""

from . import model, planning


def apply_plan(doc: dict, expected: str, plans: list[dict]) -> dict:
    """Merge same-base plans into one candidate revision; never perform I/O.

    Each plan declares ``reads``, ``writes``, ``scope``, ``expected_revision``
    and a bounded list of model edit operations in ``operations``.
    """
    if not isinstance(plans, list) or not 1 <= len(plans) <= 3:
        raise ValueError("expected one to three plans")
    tree = model.current(doc, expected)
    candidates = []
    for plan in plans:
        if plan.get("expected_revision") != expected:
            raise ValueError("stale plan revision")
        reads, writes = plan.get("reads"), plan.get("writes")
        scope, operations = plan.get("scope"), plan.get("operations")
        if not all(isinstance(value, list) for value in (reads, writes, scope, operations)):
            raise ValueError("plans require explicit reads, writes, scope and operations")
        if not operations or len(operations) > 64:
            raise ValueError("plan operation bound exceeded")
        if (
            max(len(scope), len(reads), len(writes)) > 256
            or not set(scope) <= tree["nodes"].keys()
            or not (set(writes) | set(reads)) <= set(scope)
        ):
            raise ValueError("invalid plan scope")
        if any(tree["nodes"][key]["children"] for key in reads + writes):
            raise ValueError("declare individual leaf reads and writes")
        for other in candidates:
            if planning.conflicts(plan, other):
                raise ValueError("conflicting plan reads or writes")
        for op in operations:
            if not isinstance(op, dict) or op.get("id") not in writes:
                raise ValueError("operation is outside declared writes")
            if op["id"] not in tree["nodes"]:
                raise ValueError("operation target is absent")
        candidates.append(plan)

    return model.edit(doc, expected, [op for plan in candidates for op in plan["operations"]])
