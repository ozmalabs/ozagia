from hashlib import sha256
import pytest
from ozagia.core import intent_review as m


@pytest.mark.parametrize(
    "fault", ["valid", "missing", "reader", "owner", "source", "cycle", "grant", "wrong_column"]
)
def test_intent_range(monkeypatch, fault):
    text = (
        "\n" * 29
        + "| ID | Needs | Lead | Deliverable and exit check |\n| --- | --- | --- | --- |\n"
    )
    names = ["I0", "I1", "I2", "I3", "I4", "I5", "T0", "T1", "T2", "T3", "T4"]
    text += "".join(f"| {name} | - | lead | check |\n" for name in names)
    text += "| IQ | I3–I5, T3, Q1/Q2 readers | SDK + consumers | check |\n"
    raw = text.encode()
    monkeypatch.setattr(m, "original", lambda *args: raw)
    monkeypatch.setattr(m, "SOURCE", sha256(raw).hexdigest())
    monkeypatch.setattr(
        m, "PRODUCT", sha256(text.replace("I3–I5", "I3, I4, I5").encode()).hexdigest()
    )
    tasks, bad = m._parse_plan(m.PROJECT, dict(id=m.PLAN, path=m.DOC), text)
    assert not bad and len(tasks) == 12
    tasks[-1]["unknown_dependencies"] = ["I3–I5", "Q1/Q2 readers"]
    member = dict(root=".", revision=m.BASE)
    graph = dict(tasks=tasks, edges=[{"from": m.TASK, "to": m.PREFIX + "T3", "kind": "depends_on"}])
    checked = dict(
        task=m.TASK,
        line=43,
        source=m.DOC,
        revision=m.BASE,
        prerequisites={
            "I3–I5": dict(status="proposed", depends_on=[m.PREFIX + n for n in names[3:6]])
        },
    )
    p = m.propose(member, checked)
    if fault == "valid":
        assert m.verify(member, graph, p)["retained"] == ["T3", "Q1/Q2 readers"]
        return
    if fault == "missing":
        p["changes"]["I3–I5"].remove("I4")
    if fault == "reader":
        p["replacement"] = p["replacement"].replace("Q1/Q2 readers", "Q1")
    if fault == "owner":
        tasks[-1]["owner"] = "other"
    if fault == "source":
        raw += b"changed"
    if fault == "cycle":
        graph["edges"].append({"from": m.PREFIX + "I4", "to": m.TASK, "kind": "depends_on"})
    if fault == "grant":
        p["approval"] = True
    with pytest.raises(ValueError):
        if fault == "wrong_column":
            m.implementation.propose_ranges(checked, member, m.original)
        else:
            m.verify(member, graph, p)
