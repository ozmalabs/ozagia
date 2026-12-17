import json
from pathlib import Path

from ozagia.core import portfolio


def _write_plan(root: Path, rows: str) -> None:
    (root / "plan.md").write_text(rows, encoding="utf-8")


def test_graph_preserves_ids_unknown_dependencies_and_repeatability(tmp_path):
    _write_plan(tmp_path, """# Plan
| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| B0 | — | Bootstrap | Inventory |
| B1 | B0, Z9 | Bootstrap | Graph |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{"id": "repo", "root": ".", "plans": [{"id": "plan-1", "path": "plan.md"}]}]}))
    first = portfolio.load(manifest)
    second = portfolio.load(manifest)
    assert first == second
    assert [task["local_id"] for task in first["tasks"]] == ["B0", "B1"]
    assert first["tasks"][1]["unknown_dependencies"] == ["Z9"]
    assert first["edges"] == [{"from": "repo:plan-1:B1", "to": "repo:plan-1:B0", "kind": "depends_on"}]


def test_graph_detects_cycles_and_does_not_infer_missing_members(tmp_path):
    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| A | B | Team | a |
| B | A | Team | b |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "one", "root": ".", "plans": [{"id": "dag", "path": "plan.md"}]},
        {"id": "missing", "root": "absent", "plans": [{"id": "other", "path": "missing.md"}]},
    ]}))
    graph = portfolio.load(manifest)
    assert graph["cycles"] == [["one:dag:A", "one:dag:B"]]
    assert len(graph["members"]) == 2
    assert graph["members"][1]["state"] == "partial"
    assert graph["counts"]["omissions"] == 1


def test_brief_and_impact_share_stable_snapshot(tmp_path):
    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| I0 | — | SDK | SDK interface contract |
| I3 | I0 | Controller | consume interface contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{"id": "sdk", "root": ".", "plans": [{"id": "sdk-dag", "path": "plan.md"}]}]}))
    graph = portfolio.load(manifest)
    brief = portfolio.brief(graph, "sdk:sdk-dag:I0")
    impact = portfolio.impact(graph, "interface contract")
    assert brief["snapshot"] == impact["snapshot"]
    assert brief["consumers"] == ["sdk:sdk-dag:I3"]
    assert impact["consumers"][0]["local_id"] == "I3"


def test_cross_project_impact_links_and_cli_clients_agree(tmp_path, capsys):
    from ozagia.portfolio_cli import run

    sdk, osrepo = tmp_path / "sdk", tmp_path / "os"
    sdk.mkdir()
    osrepo.mkdir()
    _write_plan(sdk, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| I0 | — | SDK | changed predicate contract |
""")
    _write_plan(osrepo, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| I4 | — | OS | consume predicate contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "sdk", "root": "sdk", "plans": [{"id": "sdk-dag", "path": "plan.md"}]},
        {"id": "ozmaos", "root": "os", "plans": [{"id": "os-dag", "path": "plan.md"}]},
    ], "links": [{"kind": "impacts", "from": "sdk:sdk-dag:I0", "to": "ozmaos:os-dag:I4"}]}))
    graph = portfolio.load(manifest)
    impact = portfolio.impact(graph, "changed predicate")
    assert [task["id"] for task in impact["consumers"]] == ["ozmaos:os-dag:I4"]
    assert run(["brief", "sdk:sdk-dag:I0", "--manifest", str(manifest), "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert run(["brief", "sdk:sdk-dag:I0", "--manifest", str(manifest)]) == 0
    second = json.loads(capsys.readouterr().out)
    assert first == second
    assert first["snapshot"] == impact["snapshot"]
    assert "Astra" not in json.dumps(first)
    assert first["task"]["owner"] == "SDK"
    assert first["task"]["id"] == "sdk:sdk-dag:I0"


def test_impact_cli_exposes_consumer_and_shared_snapshot(tmp_path, capsys):
    from ozagia.portfolio_cli import run

    sdk, consumer = tmp_path / "sdk", tmp_path / "consumer"
    sdk.mkdir()
    consumer.mkdir()
    _write_plan(sdk, """| ID | Needs | Owner | Deliverable |\n|---|---|---|---|\n| I0 | — | SDK | revised contract |\n""")
    _write_plan(consumer, """| ID | Needs | Owner | Deliverable |\n|---|---|---|---|\n| C1 | — | Consumer | contract adoption |\n""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "sdk", "root": "sdk", "plans": [{"id": "sdk-dag", "path": "plan.md"}]},
        {"id": "consumer", "root": "consumer", "plans": [{"id": "consumer-dag", "path": "plan.md"}]},
    ], "links": [{"kind": "impacts", "from": "sdk:sdk-dag:I0", "to": "consumer:consumer-dag:C1"}]}))
    graph = portfolio.load(manifest)
    assert run(["impact", "revised contract", "--manifest", str(manifest), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert [task["id"] for task in result["consumers"]] == ["consumer:consumer-dag:C1"]
    assert result["snapshot"] == graph["snapshot_digest"]
