import pytest

from ozagia.core import write_gate_review as gate


def fixture():
    lines = [""] * 165
    lines[120] = (
        "Migrate Ozagia entirely to Rust in dependency order. Keep legacy Python as a compatibility implementation only until each Rust subsystem passes parity, security, test, packaging and rollback gates."
    )
    graph = dict(snapshot_digest="snap", tasks=[], edges=[])
    for local, needs in gate.EXPECTED.items():
        key = gate.PREFIX + local
        line = gate.LINES[local]
        lines[line - 1] = (
            f"| **{local}** | Done | Summary | Proof | {', '.join(needs) or '—'} | No |"
        )
        graph["tasks"].append(
            dict(
                id=key,
                local_id=local,
                project="ozagia",
                plan="ozagia-ui-001",
                line=line,
                source=gate.SOURCE,
                source_revision_state="current",
                needs=needs.copy(),
                status="Done",
                summary="Summary",
                owner="unknown",
                ci={"state": "unknown"},
                readiness="blocked",
            )
        )
        graph["edges"].extend(
            dict(kind="depends_on", to=gate.PREFIX + x, **{"from": key}) for x in needs
        )
    return graph, lines


def test_done_prose_never_grants_graph_authority():
    graph, lines = fixture()
    graph["edges"].append({"kind": "impacts", "from": gate.PREFIX + "G2", "to": "sdk:G2"})
    record = gate.trace(graph, lines)
    check = gate.verify(graph, lines, record)
    assert len(check["missing_ci"]) == 7 and len(check["direct"]) == 3
    assert (
        check["approval"] is None
        and not check["dispatch_authorized"]
        and not check["live_handover"]
    )
    record["rows"][gate.PREFIX + "D6"]["dependencies"] = []
    with pytest.raises(ValueError):
        gate.verify(graph, lines, record)


def test_missing_edge_and_changed_direction_are_refused():
    graph, lines = fixture()
    record = gate.trace(graph, lines)
    lines[120] = "Rust only"
    with pytest.raises(ValueError):
        gate.verify(graph, lines, record)
    graph["edges"].pop()
    with pytest.raises(ValueError):
        gate.trace(graph, lines)
