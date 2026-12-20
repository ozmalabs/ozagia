import graphlib

import pytest

from ozagia.core import plan_delivery as m


def test_reconstruct_keeps_branch_and_permission_text():
    header = "| ID | Status | Work and deliverable | Acceptance evidence | Blocking dependencies | Execution authorised |\n| --- | --- | --- | --- | --- | --- |\n"
    ids = ["D" + str(n) for n in range(54)] + sorted(m.RESTORED)

    def table(repaired, expanded):
        out = header
        for n, key in enumerate(ids):
            needs = "—"
            if 2 <= n <= 42:
                needs = "D0, D1"
            if 43 <= n <= 52:
                needs = "D0, D1, D2, D3" if expanded else "D0–D3"
            evidence = "evidence | " if repaired or n < 54 else ""
            out += f"| **{key}** | Open | Work | {evidence}{needs} | No |\n"
        return out

    pre = table(False, False)
    base = table(True, False)
    candidate = table(True, True)
    parent = pre + "\nNewer branch note.\n"
    text, added = m.reconstruct(parent, pre, base, candidate)
    assert text == candidate + "\nNewer branch note.\n" and len(added) == 40
    for changed in [
        candidate.replace("No |", "Yes |", 1),
        candidate.replace("D0, D1, D2, D3 | No", "D0, D1, D2, D3 | Yes", 1),
        candidate.replace("D0, D1, D2, D3", "D0, D1, D2", 1),
    ]:
        with pytest.raises(ValueError):
            m.reconstruct(parent, pre, base, changed)
    with pytest.raises(ValueError):
        m.reconstruct(parent.replace("D0–D3", "D0–D2", 1), pre, base, candidate)


def test_delivery_rejects_cycles_and_duplicate_targets():
    def task(name, needs):
        return dict(id=m.PLAN + ":" + name, needs=needs)

    with pytest.raises(graphlib.CycleError):
        m.edges([task("A", ["B"]), task("B", ["A"])])
    with pytest.raises(ValueError):
        m.edges([task("A", ["B", "B"]), task("B", [])])


def test_plan_delivery_parent_binding():
    stages = dict(
        plan_delivery=dict(record="result"), combined_ranges="a", proposal_reconciliation="b"
    )

    def read(key, kind):
        return dict(scope=dict(parents={}), digest=key)

    with pytest.raises(ValueError):
        m.audit(dict(snapshot_digest=m.V76), stages, stages, read)
    with pytest.raises(ValueError):
        m.audit(dict(snapshot_digest="other"), stages, stages, read)
