import json
from pathlib import Path

import pytest

from ozagia.core import portfolio


def _write_plan(root: Path, rows: str) -> None:
    (root / "plan.md").write_text(rows, encoding="utf-8")


def test_duplicate_manifest_keys_fail_closed_before_member_reads(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        '{"version":1,"members":[],"members":[{"id":"private",'
        '"root":"must-not-read","plans":[]}]}', encoding="utf-8")

    original_read = portfolio._read

    def guarded_read(root, path, limit):
        assert Path(path) == manifest.resolve(), "duplicate-key manifest must fail before member reads"
        return original_read(root, path, limit)

    monkeypatch.setattr(portfolio, "_read", guarded_read)
    graph = portfolio.load(manifest)

    assert graph["ok"] is False
    assert "duplicate JSON object key: members" in graph["error"]
    assert graph["members"] == []
    assert graph["tasks"] == []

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


def test_recognized_dag_table_preserves_rejected_rows_without_content(tmp_path):
    content = """# Plan
| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| A0 | — | SDK | valid task |
| bad id | — | PRIVATE-CONTENT | must not leak |
| A1 | A0 | SDK |
"""
    _write_plan(tmp_path, content)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]
    }]}))

    first = portfolio.load(manifest)
    second = portfolio.load(manifest)
    assert first == second
    assert [task["local_id"] for task in first["tasks"]] == ["A0"]
    rejected = first["rejected_rows"]
    assert [row["line"] for row in rejected] == [5, 6]
    assert [row["reason"] for row in rejected] == ["invalid_task_id", "column_count_mismatch"]
    assert all(len(row["row_digest"]) == 64 for row in rejected)
    assert first["counts"]["rejected_rows"] == 2
    encoded = json.dumps(first)
    assert "PRIVATE-CONTENT" not in encoded
    assert "must not leak" not in encoded


def test_duplicate_normalized_task_headers_are_rejected_without_row_content(tmp_path):
    _write_plan(tmp_path, """# Plan
| ID | Needs | Depends | Owner | Deliverable |
|---|---|---|---|---|
| A0 | — | PRIVATE-DEPENDENCY | SDK | hidden duplicate-header row |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]
    }]}))

    graph = portfolio.load(manifest)

    assert graph["tasks"] == []
    assert graph["counts"]["rejected_rows"] == 1
    assert graph["rejected_rows"][0]["reason"] == "ambiguous_table_header"
    assert len(graph["rejected_rows"][0]["row_digest"]) == 64
    assert "PRIVATE-DEPENDENCY" not in json.dumps(graph)
    assert "hidden duplicate-header row" not in json.dumps(graph)


def test_duplicate_status_aliases_reject_the_table_without_content(tmp_path):
    _write_plan(tmp_path, """# Plan
| ID | Status | State | Needs | Owner | Deliverable |
|---|---|---|---|---|---|
| A0 | Done | Open | — | SDK | hidden conflicting status |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]
    }]}))

    graph = portfolio.load(manifest)

    assert graph["tasks"] == []
    assert graph["counts"]["rejected_rows"] == 1
    assert graph["rejected_rows"][0]["reason"] == "ambiguous_table_header"
    encoded = json.dumps(graph)
    assert "Done" not in encoded and "Open" not in encoded
    assert "hidden conflicting status" not in encoded

def test_recognized_dag_table_with_invalid_separator_reports_rows(tmp_path):
    content = """# Plan
| ID | Needs | Owner | Deliverable |
|---|oops|---|---|
| A0 | — | PRIVATE-CONTENT | hidden row |
| A1 | A0 | SDK | another row |
"""
    _write_plan(tmp_path, content)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]
    }]}))

    graph = portfolio.load(manifest)
    assert graph["tasks"] == []
    assert graph["counts"]["rejected_rows"] == 2
    assert [row["line"] for row in graph["rejected_rows"]] == [4, 5]
    assert {row["reason"] for row in graph["rejected_rows"]} == {"invalid_table_separator"}
    encoded = json.dumps(graph)
    assert "PRIVATE-CONTENT" not in encoded
    assert "hidden row" not in encoded


def test_os_work_package_headings_keep_composite_ids_and_no_inferred_edges(tmp_path):
    _write_plan(tmp_path, """# OS plan

## Work packages
### D0 — Freeze the baseline
Paragraph says this depends on a prose gate.
### D1–D2 — Import the SDK contract preview
### D3 — Admission and relationship runtime

## Qualification matrix
### Q01 — Not a work package
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "os", "root": ".", "plans": [{"id": "delivery", "path": "plan.md"}]
    }]}))

    graph = portfolio.load(manifest)
    assert [(row["local_id"], row["summary"], row["status"], row["owner"], row["needs"])
            for row in graph["tasks"]] == [
        ("D0", "Freeze the baseline", "unknown", "unknown", []),
        ("D1–D2", "Import the SDK contract preview", "unknown", "unknown", []),
        ("D3", "Admission and relationship runtime", "unknown", "unknown", []),
    ]
    assert graph["edges"] == []
    assert graph == portfolio.load(manifest)

def test_agent_work_package_headings_import_only_in_declared_section(tmp_path):
    _write_plan(tmp_path, """# Controller plan

## Release milestones
### C0 — Not a task here

## Agent work packages
### C0 — Baseline and fixture selection
Text with | bars is not a table and does not change the task.

### C1 — Identity, plan and feedback contracts

## Handoff and merge rules
### C9 — Not imported outside the section
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "controller", "root": ".", "plans": [{"id": "core", "path": "plan.md"}]
    }]}))

    first = portfolio.load(manifest)
    assert first == portfolio.load(manifest)
    assert [(task["id"], task["summary"], task["declaration"])
            for task in first["tasks"]] == [
        ("controller:core:C0", "Baseline and fixture selection", "work_package_heading"),
        ("controller:core:C1", "Identity, plan and feedback contracts", "work_package_heading"),
    ]
    assert all(task["status"] == "unknown" and task["owner"] == "unknown"
               and task["needs"] == [] for task in first["tasks"])
    assert first["counts"]["rejected_rows"] == 0

def test_media_delivery_phases_import_only_inside_delivery_section(tmp_path):
    _write_plan(tmp_path, """# Media plan

## 8. Delivery phases
### Phase 0 — Format, quality, and transform inventory
### Phase 1 — Executable transform graph

## 9. SDK contract alignment
### Phase 2 — Not imported outside delivery section
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "media", "root": ".", "plans": [{"id": "fulfilment", "path": "plan.md"}]
    }]}))

    graph = portfolio.load(manifest)
    assert [(row["id"], row["declaration"], row["status"], row["owner"])
            for row in graph["tasks"]] == [
        ("media:fulfilment:Phase0", "delivery_phase_heading", "unknown", "unknown"),
        ("media:fulfilment:Phase1", "delivery_phase_heading", "unknown", "unknown"),
    ]
    assert graph == portfolio.load(manifest)

def test_compact_delivery_table_imports_declared_dependencies_without_owner_inference(tmp_path):
    _write_plan(tmp_path, """# Bootstrap

| ID | Needs | Owner and proof required |
|---|---|---|
| B0 | — | Bootstrap: inventory commands and writers. |
| B1 | B0 | Bootstrap: read-only graph and shared brief. |

## Unrelated register
| ID | Owner |
|---|---|
| R0 | Build |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "bootstrap", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]
    }]}))

    first = portfolio.load(manifest)
    assert first == portfolio.load(manifest)
    assert [(row["id"], row["needs"], row["owner"], row["status"], row["summary"])
            for row in first["tasks"]] == [
        ("bootstrap:plan:B0", [], "unknown", "unknown",
         "Bootstrap: inventory commands and writers."),
        ("bootstrap:plan:B1", ["B0"], "unknown", "unknown",
         "Bootstrap: read-only graph and shared brief."),
    ]
    assert first["edges"] == [{"from": "bootstrap:plan:B1", "to": "bootstrap:plan:B0",
                               "kind": "depends_on"}]

def test_graph_ignores_qualification_tables_with_id_like_rows(tmp_path):
    _write_plan(tmp_path, """# Plan

| ID | Test or fault | Required observation | Gate |
|---|---|---|---|
| Q01 | Changed identity | Reject stale admission | D3 |
| Q02 | Hidden target | Do not disclose detail | D3, D10 |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]
    }]}))

    graph = portfolio.load(manifest)
    assert graph["tasks"] == []
    assert graph["rejected_rows"] == []

def test_graph_ignores_non_task_tables_with_identifier_like_first_column(tmp_path):
    _write_plan(tmp_path, """# Plan
| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| A0 | — | Team | real task |

## Pilot register
| Pilot | Worktree | Output path | Verification |
|---|---|---|---|
| A0 | /tmp/pilot/A0 | target/a0 | passed |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "repo", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]}
    ]}))

    graph = portfolio.load(manifest)
    assert [task["id"] for task in graph["tasks"]] == ["repo:plan:A0"]
    assert graph["counts"]["ambiguous_task_ids"] == 0
    assert graph["tasks"][0]["summary"] == "real task"


def test_dependency_from_unpinned_source_remains_blocking(tmp_path):
    import subprocess
    from datetime import datetime, timezone

    root = tmp_path / "checkout"
    root.mkdir()
    _write_plan(root, """| ID | Status | Needs | Owner | Deliverable |
|---|---|---|---|---|
| D0 | Done | — | SDK | prerequisite |
| D1 | Open | D0 | Consumer | follow-on work |
""")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "plan.md"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "plan"], check=True)
    revision = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True).stdout.strip()
    manifest = tmp_path / "manifest.json"
    observed_at = datetime.now(timezone.utc).isoformat()
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": "checkout", "plans": [{"id": "plan", "path": "plan.md"}]
    }], "ci": [
        {"task": f"repo:plan:{task_id}", "state": "passed", "revision": revision,
         "observed_revision": revision, "observed_at": observed_at, "max_age_seconds": 3600}
        for task_id in ("D0", "D1")
    ]}), encoding="utf-8")

    tasks = {task["local_id"]: task for task in portfolio.load(manifest)["tasks"]}
    assert tasks["D0"]["ci"]["state"] == "passed"
    assert tasks["D0"]["source_revision_state"] == "unpinned"
    assert tasks["D1"]["blockers"] == ["repo:plan:D0"]
    assert tasks["D1"]["readiness"] == "blocked"

def test_tasks_from_partial_member_are_not_readiness_eligible(tmp_path):
    _write_plan(tmp_path, """| ID | Status | Needs | Owner | Deliverable |
|---|---|---|---|---|
| A0 | Open | — | SDK | parsed plan |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [
            {"id": "available", "path": "plan.md"},
            {"id": "missing", "path": "missing.md"}
        ]
    }]}), encoding="utf-8")

    graph = portfolio.load(manifest)
    assert graph["members"][0]["state"] == "partial"
    assert [task["id"] for task in graph["tasks"]] == ["repo:available:A0"]
    assert graph["tasks"][0]["source_revision_state"] == "partial"
    assert graph["tasks"][0]["readiness"] == "unknown"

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
    assert graph["members"][0]["omissions"] == []
    assert graph["members"][1]["omissions"][0]["state"] == "missing_or_unreadable"


def test_explicit_readable_plan_with_no_recognized_tasks_is_counted(tmp_path):
    (tmp_path / "tasks.md").write_text(
        """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| A0 | — | Team | task |
""",
        encoding="utf-8",
    )
    (tmp_path / "narrative.md").write_text(
        "# Assessment\\n\\nNarrative only; no structured task table.\\n",
        encoding="utf-8",
    )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [
            {"id": "tasks", "path": "tasks.md"},
            {"id": "narrative", "path": "narrative.md"},
        ]
    }]}), encoding="utf-8")

    graph = portfolio.load(manifest)

    assert graph["counts"]["plans"] == 2
    assert graph["counts"]["plans_without_tasks"] == 1
    plans = graph["members"][0]["plans"]
    assert [(plan["id"], plan["task_count"], plan["coverage_state"]) for plan in plans] == [
        ("tasks", 1, "tasks_imported"),
        ("narrative", 0, "no_tasks_recognized"),
    ]


def test_brief_refuses_ambiguous_consumer_identities(tmp_path):
    import pytest

    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| A0 | — | SDK | selected task |
| B0 | A0 | Team | first duplicate |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [{"id": "plan", "path": "plan.md"}]
    }]}))
    graph = portfolio.load(manifest)
    graph["tasks"].append(dict(graph["tasks"][1]))

    with pytest.raises(ValueError, match="brief consumers contain ambiguous task ID"):
        portfolio.brief(graph, "repo:plan:A0")

    impact_graph = dict(graph)
    impact_graph["tasks"] = [dict(task, needs=[]) for task in graph["tasks"]]
    impact_graph["edges"] = [
        {"from": "repo:plan:A0", "to": "repo:plan:B0", "kind": "impacts", "state": "declared"}
    ]
    impact_graph["tasks"].append(dict(impact_graph["tasks"][1]))
    impact_graph["tasks"].append(dict(impact_graph["tasks"][1]))
    with pytest.raises(ValueError, match="impact traversal reaches ambiguous task ID"):
        portfolio.brief(impact_graph, "repo:plan:A0")



def test_critical_path_is_partial_for_dangling_dependency_edges(tmp_path):
    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| T0 | — | SDK | root contract |
| T1 | T0 | SDK | downstream use |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "sdk", "root": ".", "plans": [{"id": "api", "path": "plan.md"}]
    }]}))
    graph = portfolio.load(manifest)
    assert graph["critical_path"]["state"] == "complete"

    dangling = dict(graph)
    dangling["edges"] = graph["edges"] + [{
        "from": "sdk:api:T1", "to": "missing:api:T0",
        "kind": "depends_on", "state": "declared"
    }]
    partial = portfolio._critical_path(dangling["tasks"], dangling["edges"], [])
    assert partial == {
        "state": "partial",
        "tasks": ["sdk:api:T0", "sdk:api:T1"],
        "length": 2,
        "unresolved_dependencies": True,
    }

    dangling_source = dict(graph)
    dangling_source["edges"] = graph["edges"] + [{
        "from": "missing:api:T9", "to": "sdk:api:T1",
        "kind": "depends_on", "state": "declared"
    }]
    partial_source = portfolio._critical_path(dangling_source["tasks"], dangling_source["edges"], [])
    assert partial_source["state"] == "partial"
    assert partial_source["tasks"] == ["sdk:api:T0", "sdk:api:T1"]
    assert partial_source["unresolved_dependencies"] is True

    unresolved = dict(graph)
    unresolved["edges"] = graph["edges"] + [{
        "from": "sdk:api:T1", "to": "missing:api:T9",
        "kind": "depends_on", "state": "unresolved"
    }]
    partial_unresolved = portfolio._critical_path(
        unresolved["tasks"], unresolved["edges"], []
    )
    assert partial_unresolved["state"] == "partial"
    assert partial_unresolved["tasks"] == ["sdk:api:T0", "sdk:api:T1"]
    assert partial_unresolved["unresolved_dependencies"] is True


def test_cycle_detection_handles_deep_dependency_graphs():
    size = 1800
    tasks = [{"id": f"repo:plan:T{index}"} for index in range(size)]
    edges = [
        {"from": f"repo:plan:T{index}", "to": f"repo:plan:T{index + 1}",
         "kind": "depends_on"}
        for index in range(size - 1)
    ]
    assert portfolio._cycles(tasks, edges) == []

    edges.append({
        "from": f"repo:plan:T{size - 1}", "to": "repo:plan:T0",
        "kind": "depends_on"
    })
    assert portfolio._cycles(tasks, edges) == [
        sorted(task["id"] for task in tasks)
    ]

def test_impact_relation_cycle_does_not_make_dependency_cycle(tmp_path):
    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| A | — | Team | task A |
| B | — | Team | task B |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": ".", "plans": [{"id": "dag", "path": "plan.md"}]
    }], "links": [
        {"kind": "impacts", "from": "repo:dag:A", "to": "repo:dag:B"},
        {"kind": "impacts", "from": "repo:dag:B", "to": "repo:dag:A"}
    ]}))

    graph = portfolio.load(manifest)
    assert graph["cycles"] == []
    assert graph["critical_path"]["state"] == "complete"
    assert len(graph["critical_path"]["tasks"]) == 1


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
    exact_impact = portfolio.impact(graph, "sdk:sdk-dag:I0")
    assert [task["id"] for task in exact_impact["matched"]] == ["sdk:sdk-dag:I0"]
    assert exact_impact["consumers"] == impact["consumers"]
    assert exact_impact["snapshot"] == impact["snapshot"]
    import pytest
    unresolved_graph = dict(graph)
    unresolved_graph["tasks"] = [dict(task, needs=[]) for task in graph["tasks"]]
    unresolved_graph["edges"] = [
        {"from": "sdk:sdk-dag:I0", "to": "sdk:sdk-dag:I3", "kind": "impacts", "state": "unresolved"}
    ]
    assert portfolio.impact(unresolved_graph, "SDK interface contract")["consumers"] == []
    with pytest.raises(ValueError, match="at least one searchable term"):
        portfolio.impact(graph, "   ... --- ")


def test_python_views_refuse_unsupported_dependency_edge_state(tmp_path):
    import pytest

    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| T0 | — | SDK | root contract |
| T1 | T0 | SDK | downstream use |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "sdk", "root": ".", "plans": [{"id": "api", "path": "plan.md"}]}
    ]}))
    graph = portfolio.load(manifest)
    graph["edges"][0]["state"] = "unverified"

    with pytest.raises(ValueError, match="unsupported dependency edge state"):
        portfolio.impact(graph, "sdk:api:T0")
    with pytest.raises(ValueError, match="unsupported dependency edge state"):
        portfolio.brief(graph, "sdk:api:T0")

    graph["edges"][0]["state"] = "declared"
    graph["edges"].append(dict(graph["edges"][0]))
    with pytest.raises(ValueError, match="duplicate dependency edge"):
        portfolio.impact(graph, "sdk:api:T0")
    with pytest.raises(ValueError, match="duplicate dependency edge"):
        portfolio.brief(graph, "sdk:api:T0")




def test_impact_search_uses_unicode_lowercase_consistently_with_rust(tmp_path):
    import subprocess

    root = tmp_path / "sdk"
    root.mkdir()
    _write_plan(root, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| T0 | — | SDK | Straße contract ΟΣ contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "sdk", "root": "sdk", "plans": [{"id": "api", "path": "plan.md"}]}
    ]}))
    graph = portfolio.load(manifest)
    graph_bytes = json.dumps(graph, ensure_ascii=False, sort_keys=True).encode()
    rust = subprocess.run(
        ["cargo", "run", "--quiet", "--offline", "--locked", "--manifest-path",
         "rust/noncore/portfolio-client/Cargo.toml", "--", "impact", "STRASSE"],
        input=graph_bytes, capture_output=True, check=True,
    ).stdout

    python_result = portfolio.impact(graph, "STRASSE")
    rust_result = json.loads(rust)
    assert python_result == rust_result
    assert python_result["matched"] == []

    rust_folded = subprocess.run(
        ["cargo", "run", "--quiet", "--offline", "--locked", "--manifest-path",
         "rust/noncore/portfolio-client/Cargo.toml", "--", "impact", "STRAẞE"],
        input=graph_bytes, capture_output=True, check=True,
    ).stdout
    assert portfolio.impact(graph, "STRAẞE") == json.loads(rust_folded)
    assert portfolio.impact(graph, "STRAẞE")["matched"][0]["id"] == "sdk:api:T0"

    rust_sigma = subprocess.run(
        ["cargo", "run", "--quiet", "--offline", "--locked", "--manifest-path",
         "rust/noncore/portfolio-client/Cargo.toml", "--", "impact", "οσ"],
        input=graph_bytes, capture_output=True, check=True,
    ).stdout
    assert portfolio.impact(graph, "οσ") == json.loads(rust_sigma)
    assert portfolio.impact(graph, "οσ")["matched"][0]["id"] == "sdk:api:T0"


def test_rust_python_parity_for_snapshot_brief_impact_and_critical_path(tmp_path):
    import subprocess

    sdk = tmp_path / "sdk"
    consumer = tmp_path / "consumer"
    sdk.mkdir()
    consumer.mkdir()
    _write_plan(sdk, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| T0 | — | SDK | stable contract |
| T1 | T0 | SDK | dependent release |
""")
    _write_plan(consumer, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| C0 | Z9 | UI | consume contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "sdk", "root": "sdk", "plans": [{"id": "api", "path": "plan.md"}]},
        {"id": "consumer", "root": "consumer", "plans": [{"id": "ui", "path": "plan.md"}]},
    ], "links": [{"kind": "impacts", "from": "sdk:api:T0", "to": "consumer:ui:C0"}]}))
    graph = portfolio.load(manifest)
    graph_bytes = json.dumps(graph, ensure_ascii=False, sort_keys=True).encode()

    def rust(*args):
        return json.loads(subprocess.run(
            ["cargo", "run", "--quiet", "--offline", "--locked", "--manifest-path",
             "rust/noncore/portfolio-client/Cargo.toml", "--", *args],
            input=graph_bytes, capture_output=True, check=True,
        ).stdout)

    task_id = "sdk:api:T0"
    py_brief = portfolio.brief(graph, task_id)
    rs_brief = rust("brief", task_id)
    py_impact = portfolio.impact(graph, task_id)
    rs_impact = rust("impact", task_id)
    rs_path = rust("critical-path")

    assert py_brief["snapshot"] == rs_brief["snapshot"] == graph["snapshot_digest"]
    assert py_brief["task"]["id"] == rs_brief["task"]["id"] == task_id
    assert py_brief["task"]["owner"] == rs_brief["task"]["owner"] == "SDK"
    assert py_brief["task"] == rs_brief["task"]
    assert py_brief == rs_brief
    assert py_brief["blockers"] == rs_brief["blockers"]
    assert py_brief["consumers"] == rs_brief["consumers"] == ["sdk:api:T1"]
    assert py_brief["impact_consumers"] == rs_brief["impact_consumers"]
    assert set(py_brief["impact_consumers"]) == {"sdk:api:T1", "consumer:ui:C0"}
    assert {row["id"] for row in py_impact["consumers"]} == {
        row["id"] for row in rs_impact["consumers"]
    } == {"sdk:api:T1", "consumer:ui:C0"}
    assert py_impact == rs_impact
    assert py_impact["consumers"][1]["unknown_dependencies"] == ["Z9"]
    assert rs_path["snapshot"] == graph["snapshot_digest"]
    assert rs_path["critical_path"] == graph["critical_path"]
    assert not any(edge["kind"] == "depends_on" and edge["from"] == task_id
                   and edge["to"] == "consumer:ui:C0" for edge in graph["edges"])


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
    assert first["task"]["owner"] == "SDK"
    assert first["task"]["id"] == "sdk:sdk-dag:I0"
    manifest_data = json.loads(manifest.read_text())
    manifest_data["links"].append({"kind": "impacts", "from": "sdk:sdk-dag:I0", "to": "missing:plan:X"})
    manifest.write_text(json.dumps(manifest_data))
    unresolved = portfolio.load(manifest)
    assert unresolved["counts"]["unresolved_links"] == 1
    assert {edge.get("state") for edge in unresolved["edges"] if edge["kind"] == "impacts"} == {"declared", "unresolved"}
    from ozagia.portfolio_cli import main
    assert main(["impact", "...", "--manifest", str(manifest), "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "at least one searchable term" in captured.err


def test_rust_satisfied_projection_requires_real_current_evidence_and_approval(tmp_path):
    import subprocess

    from ozagia.core.outcomes.store import OutcomeStore

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / "state")
    intent_id = store.submit_intent(
        "offline satisfaction projection", intent_id="intent-satisfied"
    )["intent_id"]
    store.transition_intent(intent_id, "running")
    store.record_gate(intent_id, "gate-1", required=True)
    decision = store.record_decision(intent_id, "gate-1", "approved", detail="offline approval")
    outcome = store.record_outcome(
        intent_id,
        status="satisfied",
        evidence_refs=["evidence:offline-check"],
        decision_ref=decision["decision_ref"],
        summary="verified",
    )
    store.transition_intent(intent_id, "satisfied", outcome_ref=outcome["outcome_ref"])
    command = [
        "cargo", "run", "--quiet", "--offline", "--locked", "--manifest-path",
        "rust/noncore/portfolio-client/Cargo.toml", "--", "work", intent_id,
    ]

    projected = subprocess.run(
        command, input=store.journal.read_bytes(), capture_output=True, check=True
    )
    result = json.loads(projected.stdout)
    assert result["intent_state"] == "satisfied"
    assert result["cursor"] == 6
    assert result["authority"] == "read_only_projection"

    from ozagia.core.outcomes.records import make_record

    original = [json.loads(line) for line in store.journal.read_text().splitlines()]

    def rechain(*, empty_evidence=False, blank_evidence=False, long_evidence=False, reject_decision=False):
        previous = None
        id_map = {}
        rebuilt = []
        for raw in original:
            payload = dict(raw["payload"])
            if raw["event"] == "decision.recorded" and reject_decision:
                payload["decision"] = "rejected"
            elif raw["event"] == "outcome.recorded":
                payload["decision_ref"] = id_map[payload["decision_ref"]]
                if empty_evidence:
                    payload["evidence_refs"] = []
                elif blank_evidence:
                    payload["evidence_refs"] = ["   "]
                elif long_evidence:
                    payload["evidence_refs"] = ["e" * 513]
            elif raw["event"] == "intent.transitioned" and payload["to_state"] == "satisfied":
                payload["decision_ref"] = id_map[payload["decision_ref"]]
                payload["outcome_ref"] = id_map[payload["outcome_ref"]]
            record = make_record(
                seq=raw["seq"], event=raw["event"], intent_id=raw["intent_id"],
                actor=raw["actor"], timestamp=raw["timestamp"], payload=payload,
                idempotency_key=raw["idempotency_key"], prev_hash=previous,
                correlation_id=raw["correlation_id"], causation_id=raw["causation_id"],
            )
            id_map[raw["record_id"]] = record.record_id
            rebuilt.append(record.to_dict())
            previous = record.record_hash
        return ("\n".join(json.dumps(record) for record in rebuilt) + "\n").encode()

    for invalid_journal in (
        rechain(empty_evidence=True),
        rechain(blank_evidence=True),
        rechain(long_evidence=True),
        rechain(reject_decision=True),
    ):
        refused = subprocess.run(command, input=invalid_journal, capture_output=True)
        assert refused.returncode != 0
        assert refused.stdout == b""


def test_deliverable_and_exit_check_table_resolves_declared_impact(tmp_path):
    sdk, os_root = tmp_path / "sdk", tmp_path / "os"
    sdk.mkdir()
    os_root.mkdir()
    _write_plan(sdk, """| ID | Needs | Lead | Deliverable and exit check |
|---|---|---|---|
| I2 | I1 | SDK + controller | Portable Rust resolver and verifier. |
""")
    _write_plan(os_root, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| D3 | — | OS + SDK | Admission runtime. |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "sdk", "root": "sdk", "plans": [{"id": "intent", "path": "plan.md"}]},
        {"id": "os", "root": "os", "plans": [{"id": "delivery", "path": "plan.md"}]},
    ], "links": [{"kind": "impacts", "from": "sdk:intent:I2", "to": "os:delivery:D3"}]}))

    graph = portfolio.load(manifest)
    assert [row["id"] for row in graph["tasks"]] == ["sdk:intent:I2", "os:delivery:D3"]
    impact_edges = [edge for edge in graph["edges"] if edge["kind"] == "impacts"]
    assert impact_edges == [{"from": "sdk:intent:I2", "to": "os:delivery:D3",
                             "kind": "impacts", "state": "declared"}]
    assert graph["counts"]["unresolved_links"] == 0

def test_impact_cli_exposes_consumer_and_shared_snapshot(tmp_path, capsys):
    from ozagia.portfolio_cli import run

    sdk, consumer = tmp_path / "sdk", tmp_path / "consumer"
    sdk.mkdir()
    consumer.mkdir()
    _write_plan(sdk, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| I0 | — | SDK | revised contract |
""")
    _write_plan(consumer, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| C1 | — | Consumer | contract adoption |
""")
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


def test_scoped_cli_filters_members_and_links_before_plan_reads(tmp_path, capsys, monkeypatch):
    from ozagia.core import access
    from ozagia.portfolio_cli import run

    visible, hidden = tmp_path / "visible", tmp_path / "hidden"
    visible.mkdir()
    hidden.mkdir()
    _write_plan(visible, """| ID | Needs | Owner | Deliverable |\n|---|---|---|---|\n| I0 | — | SDK | visible contract |\n""")
    hidden.joinpath("plan.md").write_text("SECRET-PATH-CONTENT", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "public", "root": "visible", "plans": [{"id": "p", "path": "plan.md"}]},
        {"id": "revoked-secret", "root": "hidden", "plans": [{"id": "private", "path": "plan.md"}]},
    ], "links": [{"kind": "impacts", "from": "public:p:I0", "to": "revoked-secret:private:X"}]}))
    issuer, subject = "https://issuer.example", "alice"
    access.grant(tmp_path, issuer, subject, "public", "viewer", actor="test")
    access.grant(tmp_path, issuer, subject, "sdk", "viewer", actor="test")
    access.revoke(tmp_path, issuer, subject, "sdk", actor="test")
    original_read = portfolio._read
    def scoped_read(root, path, limit):
        assert "hidden" not in str(path)
        return original_read(root, path, limit)
    monkeypatch.setattr(portfolio, "_read", scoped_read)
    assert run(["graph", "--manifest", str(manifest), "--access-root", str(tmp_path),
                "--issuer", "https://issuer.example", "--subject", "alice", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    encoded = json.dumps(result)
    assert [member["id"] for member in result["members"]] == ["public"]
    assert "revoked-secret" not in encoded
    assert "SECRET-PATH-CONTENT" not in encoded
    assert "hidden" not in encoded
    assert not any(edge.get("state") == "unresolved" for edge in result["edges"] if edge["kind"] == "impacts")

    import subprocess

    graph_bytes = json.dumps(result, ensure_ascii=False, sort_keys=True).encode()

    def rust(*args):
        return json.loads(subprocess.run(
            ["cargo", "run", "--quiet", "--offline", "--locked", "--manifest-path",
             "rust/noncore/portfolio-client/Cargo.toml", "--", *args],
            input=graph_bytes, capture_output=True, check=True,
        ).stdout)

    first_snapshot = result["snapshot_digest"]
    assert run(["brief", "public:p:I0", "--manifest", str(manifest), "--access-root", str(tmp_path),
                "--issuer", issuer, "--subject", subject, "--json"]) == 0
    scoped_brief = json.loads(capsys.readouterr().out)
    assert scoped_brief["ok"] is True
    assert scoped_brief["impact_consumers"] == []
    assert "revoked-secret" not in json.dumps(scoped_brief)
    assert run(["impact", "visible contract", "--manifest", str(manifest), "--access-root", str(tmp_path),
                "--issuer", issuer, "--subject", subject, "--json"]) == 0
    scoped_impact = json.loads(capsys.readouterr().out)
    assert scoped_impact["consumers"] == []
    assert "revoked-secret" not in json.dumps(scoped_impact)
    assert rust("brief", "public:p:I0") == scoped_brief
    assert rust("impact", "visible contract") == scoped_impact
    manifest_data = json.loads(manifest.read_text())
    manifest_data["members"][1]["revision"] = "changed-hidden-revision"
    manifest.write_text(json.dumps(manifest_data))
    assert run(["graph", "--manifest", str(manifest), "--access-root", str(tmp_path),
                "--issuer", "https://issuer.example", "--subject", "alice", "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["snapshot_digest"] == first_snapshot
    assert "revoked-secret" not in json.dumps(second)


def test_malformed_impact_link_endpoints_are_rejected_without_leaking_payload(tmp_path):
    root = tmp_path / "sdk"
    root.mkdir()
    _write_plan(root, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| I0 | — | SDK | public contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "version": 1,
        "members": [{"id": "sdk", "root": "sdk", "plans": [
            {"id": "api", "path": "plan.md"},
        ]}],
        "links": [
            {"kind": "impacts", "from": "sdk:api:I0", "to": ["PRIVATE-ENDPOINT"]},
            {"kind": "impacts", "from": "sdk:api:I0", "to": "missing:api:I1"},
        ],
    }), encoding="utf-8")

    graph = portfolio.load(manifest)

    assert graph["counts"]["rejected_links"] == 1
    assert graph["counts"]["unresolved_links"] == 1
    assert len(graph["rejected_links"]) == 1
    assert graph["rejected_links"][0]["index"] == 0
    assert graph["rejected_links"][0]["reason"] == "impact_endpoints_must_be_strings"
    assert len(graph["rejected_links"][0]["row_digest"]) == 64
    assert "PRIVATE-ENDPOINT" not in json.dumps(graph)
    assert graph["edges"] == [{
        "kind": "impacts", "from": "sdk:api:I0", "to": "missing:api:I1",
        "state": "unresolved",
    }]

    scoped = portfolio.load(manifest, allowed_projects={"sdk"})
    assert scoped["rejected_links"] == []
    assert scoped["edges"] == []
    assert "PRIVATE-ENDPOINT" not in json.dumps(scoped)


def test_non_array_impact_links_are_rejected_and_scoped_diagnostics_stay_private(tmp_path):
    root = tmp_path / "sdk"
    root.mkdir()
    _write_plan(root, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| I0 | — | SDK | public contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "version": 1,
        "members": [{"id": "sdk", "root": "sdk", "plans": [
            {"id": "api", "path": "plan.md"},
        ]}],
        "links": {"secret": "PRIVATE-LINK-PAYLOAD"},
    }), encoding="utf-8")

    graph = portfolio.load(manifest)
    assert graph["counts"]["rejected_links"] == 1
    assert graph["rejected_links"][0]["reason"] == "impact_links_must_be_array"
    assert graph["rejected_links"][0]["index"] is None
    assert len(graph["rejected_links"][0]["row_digest"]) == 64
    assert "PRIVATE-LINK-PAYLOAD" not in json.dumps(graph)

    scoped = portfolio.load(manifest, allowed_projects={"sdk"})
    assert scoped["rejected_links"] == []
    assert "PRIVATE-LINK-PAYLOAD" not in json.dumps(scoped)


def test_non_array_ci_receipts_are_rejected_without_readiness_upgrade(tmp_path):
    root = tmp_path / "sdk"
    root.mkdir()
    _write_plan(root, """| ID | Status | Needs | Owner | Deliverable |
|---|---|---|---|---|
| D0 | Done | — | SDK | completed contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "version": 1,
        "members": [{"id": "sdk", "root": "sdk", "plans": [
            {"id": "api", "path": "plan.md"},
        ]}],
        "ci": {"secret": "PRIVATE-CI-PAYLOAD"},
    }), encoding="utf-8")

    graph = portfolio.load(manifest)
    assert graph["counts"]["rejected_ci"] == 1
    assert graph["rejected_ci"][0]["reason"] == "ci_receipts_must_be_array"
    assert graph["rejected_ci"][0]["index"] is None
    assert len(graph["rejected_ci"][0]["row_digest"]) == 64
    assert graph["tasks"][0]["ci"]["state"] == "unknown"
    assert graph["tasks"][0]["readiness"] == "unknown"
    assert "PRIVATE-CI-PAYLOAD" not in json.dumps(graph)

    scoped = portfolio.load(manifest, allowed_projects={"sdk"})
    assert scoped["rejected_ci"] == []
    assert scoped["tasks"][0]["ci"]["state"] == "unknown"
    assert "PRIVATE-CI-PAYLOAD" not in json.dumps(scoped)


def test_malformed_ci_rows_are_digest_only_and_filtered_by_project_scope(tmp_path):
    root = tmp_path / "sdk"
    root.mkdir()
    _write_plan(root, """| ID | Status | Needs | Owner | Deliverable |
|---|---|---|---|---|
| D0 | Done | — | SDK | completed contract |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "version": 1,
        "members": [{"id": "sdk", "root": "sdk", "plans": [
            {"id": "api", "path": "plan.md"},
        ]}],
        "ci": [
            "PRIVATE-ROW-CONTENT",
            {"task": "sdk:api:missing", "receipt": "PRIVATE-MISSING-TASK"},
            {"task": "hidden:plan:task", "receipt": "PRIVATE-HIDDEN-ROW"},
        ],
    }), encoding="utf-8")

    graph = portfolio.load(manifest)
    assert graph["counts"]["rejected_ci"] == 3
    assert [row["index"] for row in graph["rejected_ci"]] == [0, 1, 2]
    assert all(row["reason"] == "invalid_ci_receipt_row" for row in graph["rejected_ci"])
    assert all(len(row["row_digest"]) == 64 for row in graph["rejected_ci"])
    encoded = json.dumps(graph)
    for secret in ("PRIVATE-ROW-CONTENT", "PRIVATE-MISSING-TASK", "PRIVATE-HIDDEN-ROW"):
        assert secret not in encoded
    assert graph == portfolio.load(manifest)

    scoped = portfolio.load(manifest, allowed_projects={"sdk"})
    assert scoped["counts"]["rejected_ci"] == 1
    assert [row["index"] for row in scoped["rejected_ci"]] == [1]
    assert "PRIVATE-HIDDEN-ROW" not in json.dumps(scoped)
    assert scoped["tasks"][0]["ci"]["state"] == "unknown"
    assert scoped["tasks"][0]["readiness"] == "unknown"


def test_stale_ci_cannot_make_completed_task_verified(tmp_path):
    import subprocess

    root = tmp_path / "checkout"
    root.mkdir()
    _write_plan(root, """| ID | Status | Needs | Owner | Deliverable |\n|---|---|---|---|---|\n| D0 | Done | — | SDK | completed contract |\n| D1 | Open | D0 | OS | consumer verification |\n""")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "plan.md"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "plan"], check=True)
    revision = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True).stdout.strip()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{"id": "sdk", "root": "checkout", "revision": revision, "plans": [{"id": "plan", "path": "plan.md"}]}], "ci": [
        {"task": "sdk:plan:D0", "state": "passed", "revision": "old", "observed_revision": revision, "observed_at": "2020-01-01T00:00:00Z", "max_age_seconds": 3600},
        {"task": "sdk:plan:D1", "state": "passed", "revision": revision, "observed_revision": revision, "observed_at": "2020-01-01T00:00:00Z", "max_age_seconds": 3600},
    ]}))
    graph = portfolio.load(manifest)
    tasks = {task["local_id"]: task for task in graph["tasks"]}
    assert tasks["D0"]["ci"]["state"] == "stale"
    assert tasks["D0"]["readiness"] == "unknown"
    assert tasks["D1"]["ci"]["state"] == "stale"
    assert tasks["D1"]["readiness"] == "blocked"
    assert tasks["D1"]["blockers"] == ["sdk:plan:D0"]
    manifest_data = json.loads(manifest.read_text())
    now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
    manifest_data["ci"] = [
        {"task": f"sdk:plan:{task_id}", "state": "passed", "revision": revision,
         "observed_revision": revision, "observed_at": now, "max_age_seconds": 3600}
        for task_id in ("D0", "D1")]
    manifest.write_text(json.dumps(manifest_data))
    fresh = {task["local_id"]: task for task in portfolio.load(manifest)["tasks"]}
    assert fresh["D0"]["readiness"] == "verified_done"
    assert fresh["D1"]["readiness"] == "unblocked_unknown"

    older_revision_receipt = dict(manifest_data["ci"][0], revision="old", observed_revision="old")
    older_revision_receipt["observed_at"] = now
    manifest_data["ci"] = [older_revision_receipt, manifest_data["ci"][1]]
    manifest.write_text(json.dumps(manifest_data))
    stale_checkout = {task["local_id"]: task for task in portfolio.load(manifest)["tasks"]}
    assert stale_checkout["D0"]["ci"]["state"] == "stale"
    assert stale_checkout["D0"]["readiness"] == "unknown"

    manifest_data["ci"][0]["revision"] = revision
    manifest_data["ci"][0]["observed_revision"] = revision
    manifest_data["ci"][0]["state"] = "failed"
    manifest.write_text(json.dumps(manifest_data))
    failed = {task["local_id"]: task for task in portfolio.load(manifest)["tasks"]}
    assert failed["D0"]["ci"]["state"] == "failed"
    assert failed["D0"]["readiness"] == "unknown"
    assert failed["D1"]["readiness"] == "blocked"
    assert failed["D1"]["blockers"] == ["sdk:plan:D0"]
    duplicate = dict(manifest_data["ci"][0], state="passed")
    manifest_data["ci"] = [manifest_data["ci"][0], duplicate]
    manifest.write_text(json.dumps(manifest_data))
    duplicate_first = {task["local_id"]: task for task in portfolio.load(manifest)["tasks"]}
    manifest_data["ci"].reverse()
    manifest.write_text(json.dumps(manifest_data))
    duplicate_reversed = {task["local_id"]: task for task in portfolio.load(manifest)["tasks"]}
    assert duplicate_first["D0"]["ci"]["state"] == "unknown"
    assert duplicate_first["D0"]["readiness"] == "unknown"
    assert duplicate_reversed["D0"]["ci"]["state"] == "unknown"
    assert duplicate_reversed["D0"]["readiness"] == "unknown"
    failed_brief = portfolio.brief(portfolio.load(manifest), "sdk:plan:D1")
    assert failed_brief["blockers"] == ["sdk:plan:D0"]
    assert failed_brief["blockers"] == failed_brief["task"]["blockers"]


def test_dirty_or_stale_source_revision_cannot_prove_task_readiness(tmp_path):
    import subprocess

    root = tmp_path / "repo"
    root.mkdir()
    _write_plan(root, """| ID | Status | Needs | Owner | Deliverable |
|---|---|---|---|---|
| D0 | Done | — | SDK | completed contract |
| D1 | Open | — | OS | consumer work |
""")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "plan.md"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "plan"], check=True)
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "repo", "root": "repo", "revision": head,
        "plans": [{"id": "plan", "path": "plan.md"}]
    }]}), encoding="utf-8")
    clean = portfolio.load(manifest)
    assert {task["source_revision_state"] for task in clean["tasks"]} == {"current"}

    (root / "plan.md").write_text((root / "plan.md").read_text() + "\nlocal edit\n", encoding="utf-8")
    dirty = portfolio.load(manifest)
    assert {task["source_revision_state"] for task in dirty["tasks"]} == {"dirty"}
    assert all(task["readiness"] == "unknown" for task in dirty["tasks"])
    assert not any(task["readiness"] == "verified_done" for task in dirty["tasks"])

    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    manifest_data["members"][0]["revision"] = "0" * 40
    manifest.write_text(json.dumps(manifest_data), encoding="utf-8")
    stale = portfolio.load(manifest)
    assert {task["source_revision_state"] for task in stale["tasks"]} == {"stale"}
    assert all(task["readiness"] == "unknown" for task in stale["tasks"])
@pytest.mark.parametrize("bad_id", ["bad:plan", "has space", "x" * 129])
def test_unsafe_plan_ids_are_reported_without_emitting_unqualified_tasks(tmp_path, bad_id):
    import subprocess

    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |
|---|---|---|---|
| T0 | — | SDK | valid task |
""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "sdk", "root": ".", "plans": [
            {"id": bad_id, "path": "plan.md"},
            {"id": "safe-plan", "path": "plan.md"},
        ]
    }]}))

    graph = portfolio.load(manifest)

    assert [task["id"] for task in graph["tasks"]] == ["sdk:safe-plan:T0"]
    assert graph["members"][0]["state"] == "partial"
    assert graph["members"][0]["omissions"] == [{
        "id": bad_id, "state": "invalid",
        "reason": "plan id is not a safe qualified namespace component",
    }]
    rust = subprocess.run(
        ["cargo", "run", "--quiet", "--offline", "--locked", "--manifest-path",
         "rust/noncore/portfolio-client/Cargo.toml", "--", "critical-path"],
        input=json.dumps(graph, ensure_ascii=False, sort_keys=True).encode(),
        capture_output=True, check=True,
    )
    assert json.loads(rust.stdout)["critical_path"]["state"] == "complete"


def test_duplicate_plan_ids_are_quarantined_before_plan_reads(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{
        "id": "sdk", "root": ".", "plans": [
            {"id": "same", "path": "first.md"},
            {"id": "same", "path": "second.md"},
        ]
    }]}))
    original_read = portfolio._read

    def guarded_read(root, path, limit):
        if path == manifest.resolve():
            return original_read(root, path, limit)
        raise AssertionError("duplicate plan identities must be rejected before plan reads")

    monkeypatch.setattr(portfolio, "_read", guarded_read)
    graph = portfolio.load(manifest)

    assert graph["tasks"] == []
    assert graph["members"][0]["state"] == "partial"
    assert [row["reason"] for row in graph["members"][0]["omissions"]] == [
        "duplicate plan id", "duplicate plan id",
    ]


def test_duplicate_member_ids_are_quarantined_before_checkout_reads(tmp_path, monkeypatch):
    from ozagia.core import portfolio as module

    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [
        {"id": "sdk", "root": str(first), "plans": [{"id": "p", "path": "plan.md"}]},
        {"id": "sdk", "root": str(second), "plans": [{"id": "p", "path": "plan.md"}]}
    ]}))
    original_read = module._read
    def guarded_read(root, path, limit):
        if path == manifest.resolve():
            return original_read(root, path, limit)
        raise AssertionError("duplicate member checkout must not be read")
    def forbidden_git(*args, **kwargs):
        raise AssertionError("duplicate member checkout must not be inspected")
    monkeypatch.setattr(module, "_git_state", forbidden_git)
    monkeypatch.setattr(module, "_read", guarded_read)
    graph = portfolio.load(manifest)
    assert graph["tasks"] == []
    assert [member["state"] for member in graph["members"]] == ["invalid", "invalid"]
    assert all(member["reason"] == "duplicate member id" and member["root"] is None
               for member in graph["members"])
    assert graph["counts"]["members"] == 2


def test_duplicate_qualified_task_ids_are_preserved_and_non_actionable(tmp_path):
    _write_plan(tmp_path, """| ID | Needs | Owner | Deliverable |\n|---|---|---|---|\n| A | — | SDK | first row |\n| A | — | SDK | duplicate source row |\n| B | A | SDK | depends on ambiguous A |\n""")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "members": [{"id": "sdk", "root": ".", "plans": [
        {"id": "plan", "path": "plan.md"}
    ]}]}))
    graph = portfolio.load(manifest)
    duplicate_rows = [task for task in graph["tasks"] if task["id"] == "sdk:plan:A"]
    assert len(duplicate_rows) == 2
    assert all(task["identity_state"] == "ambiguous" and task["readiness"] == "unknown" for task in duplicate_rows)
    assert graph["counts"]["ambiguous_task_ids"] == 1
    assert graph["critical_path"] == {"state": "unknown", "reason": "duplicate qualified task IDs prevent unambiguous ordering"}
    assert not any(edge.get("kind") == "depends_on" and edge["to"] == "sdk:plan:A" for edge in graph["edges"])
    assert portfolio.brief(graph, "sdk:plan:A")["ok"] is False
    import pytest
    with pytest.raises(ValueError, match="ambiguous task ID"):
        portfolio.impact(graph, "first row")


def test_dirty_digest_changes_when_untracked_content_changes(tmp_path):
    import subprocess

    from ozagia.core.portfolio import _git_state

    repo = tmp_path / "git"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "--allow-empty", "-qm", "base"], check=True)
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    (repo / "scratch.txt").write_text("first")
    first = _git_state(repo, head)
    (repo / "scratch.txt").write_text("other")
    second = _git_state(repo, head)
    assert first["state"] == second["state"] == "dirty"
    assert first["dirty_digest"] != second["dirty_digest"]
