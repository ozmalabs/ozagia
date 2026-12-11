"""Listing and bounded reads of recorded investigations, and the contradiction rule."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from ozagia.core import research_index as I
from ozagia.research.contradiction import record_contradiction
from ozagia.research.graph import LEGACY_GRAPH_DIR, ResearchGraph


def _graph(root: Path, investigation_id: str, question: str = "Does X cause Y?") -> ResearchGraph:
    return ResearchGraph.create(question, root=root, investigation_id=investigation_id, mode="empirical")


def _loc(root: Path, owner: Path | None = None) -> I.Location:
    return I.location(root, owner_root=owner)


@pytest.fixture(autouse=True)
def fresh_cache():
    I.clear_cache()
    yield
    I.clear_cache()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    graph = _graph(root, "inv-main")
    graph.record("Reference", title="A paper", citation_key="a2020")
    claim_a = graph.record("Claim", wording="X raises Y", status="supported_within_scope", scope="adults")
    claim_b = graph.record("Claim", wording="X does not raise Y", status="open", scope="adults")
    graph.record("Source", locator={"path": "paper.pdf", "start_line": 3}, title="Paper PDF")
    graph.record("Evidence", summary="trial result")
    record_contradiction(graph, claim_a_id=claim_a["id"], claim_b_id=claim_b["id"],
                         kind="other", rationale="opposite findings", reviewer="matt")
    return root


def test_listing_reports_counts_question_and_times(repo):
    listing = I.list_project(_loc(repo))
    assert listing["schema"] == I.SCHEMA and listing["truncated"] is False
    (item,) = listing["investigations"]
    assert item["investigation_id"] == "inv-main"
    assert item["question"] == "Does X cause Y?"
    assert item["mode"] == "empirical" and item["created_at"]
    assert item["counts"]["references"] == 1
    assert item["counts"]["claims"] == 2
    assert item["counts"]["contradictions"] == 1
    assert item["counts"]["open_contradictions"] == 1
    assert item["counts"]["contradicted_claims"] == 0
    assert item["last_event_at"] and item["file_modified_ms"] > 0


def test_missing_research_folder_lists_nothing(tmp_path):
    listing = I.list_project(_loc(tmp_path))
    assert listing["investigations"] == [] and listing["skipped"] == []


def test_invalid_names_and_ids_are_not_listed(repo):
    folder = _loc(repo).research
    (folder / "bad id.json").write_text("{}")
    (folder / "notes.txt").write_text("not an investigation")
    (folder / "-leading.json").write_text("{}")
    ids = [item["investigation_id"] for item in I.list_project(_loc(repo))["investigations"]]
    assert ids == ["inv-main"]


def test_a_file_whose_id_disagrees_with_its_name_is_skipped_and_reported(repo):
    folder = _loc(repo).research
    data = json.loads((folder / "inv-main.json").read_text())
    data["investigation_id"] = "someone-else"
    (folder / "inv-moved.json").write_text(json.dumps(data))
    listing = I.list_project(_loc(repo))
    assert [item["investigation_id"] for item in listing["investigations"]] == ["inv-main"]
    assert listing["skipped"] == [{"investigation_id": "inv-moved", "reason": "invalid_graph"}]


def test_symlinked_investigation_files_are_skipped(repo, tmp_path):
    folder = _loc(repo).research
    target = tmp_path / "outside.json"
    target.write_text((folder / "inv-main.json").read_text())
    os.symlink(target, folder / "inv-link.json")
    listing = I.list_project(_loc(repo))
    assert [item["investigation_id"] for item in listing["investigations"]] == ["inv-main"]
    assert {"investigation_id": "inv-link", "reason": "not_regular"} in listing["skipped"]
    with pytest.raises(I.InvestigationError) as caught:
        I.load(_loc(repo), "inv-link")
    assert caught.value.code == "not_regular"


def test_a_symlinked_research_folder_is_not_read(repo, tmp_path):
    folder = _loc(repo).research
    moved = tmp_path / "elsewhere"
    folder.rename(moved)
    os.symlink(moved, folder)
    assert I.list_project(_loc(repo))["investigations"] == []
    with pytest.raises(I.InvestigationError) as caught:
        I.load(_loc(repo), "inv-main")
    assert caught.value.code == "not_found"


def test_a_symlinked_research_folder_falls_back_to_the_legacy_copy_only(tmp_path):
    """Probe 1: a symlinked state folder is never read, not even when a legacy copy exists."""
    root = tmp_path / "repo"
    root.mkdir()
    elsewhere = tmp_path / "elsewhere"
    ResearchGraph.create("SECRET question elsewhere", root=elsewhere, investigation_id="inv-a")
    (root / ".ozagia").mkdir()
    os.symlink(elsewhere / ".ozagia" / "research", root / ".ozagia" / "research")
    legacy = root / LEGACY_GRAPH_DIR
    legacy.mkdir(parents=True)
    ResearchGraph.create("benign legacy", root=tmp_path / "tmp2", investigation_id="inv-a")
    (legacy / "inv-a.json").write_text((tmp_path / "tmp2" / ".ozagia" / "research" / "inv-a.json").read_text())
    loaded = I.load(_loc(root), "inv-a")
    assert loaded.relative == "var/ocelot_research/inv-a.json"
    assert loaded.state["nodes"][0]["wording"] == "benign legacy"


def test_a_symlinked_parent_of_the_legacy_folder_is_not_read(tmp_path):
    """Probe 2: `var` is a symlink to another checkout's `var`."""
    base = tmp_path
    repo_one = base / "repo"
    repo_one.mkdir()
    ResearchGraph.create("only in repo one", root=repo_one, investigation_id="inv-one")
    legacy = repo_one / LEGACY_GRAPH_DIR
    legacy.mkdir(parents=True)
    (legacy / "inv-one.json").write_text((I.location(repo_one).research / "inv-one.json").read_text())
    repo_two = base / "repo2"
    repo_two.mkdir()
    os.symlink(repo_one / "var", repo_two / "var")
    assert I.list_project(_loc(repo_two))["investigations"] == []
    with pytest.raises(I.InvestigationError) as caught:
        I.load(_loc(repo_two), "inv-one")
    assert caught.value.code == "not_found"


def test_a_symlinked_state_directory_component_is_not_read(repo, tmp_path):
    """A symlink in the `.ozagia` part of the path makes the whole folder unavailable."""
    moved = tmp_path / "moved-state"
    (repo / ".ozagia").rename(moved)
    os.symlink(moved, repo / ".ozagia")
    assert I.list_project(_loc(repo))["investigations"] == []
    with pytest.raises(I.InvestigationError) as caught:
        I.load(_loc(repo), "inv-main")
    assert caught.value.code == "not_found"


def test_legacy_directory_is_listed_and_the_state_copy_wins(repo):
    legacy = repo / LEGACY_GRAPH_DIR
    legacy.mkdir(parents=True)
    source = json.loads((_loc(repo).research / "inv-main.json").read_text())
    (legacy / "inv-legacy.json").write_text(json.dumps({**source, "investigation_id": "inv-legacy"}))
    (legacy / "inv-main.json").write_text(json.dumps({**source, "created_at": "1999-01-01T00:00:00Z"}))
    listing = I.list_project(_loc(repo))
    ids = {item["investigation_id"]: item for item in listing["investigations"]}
    assert set(ids) == {"inv-main", "inv-legacy"}
    assert ids["inv-main"]["created_at"] != "1999-01-01T00:00:00Z"
    assert I.load(_loc(repo), "inv-legacy").relative == f"{LEGACY_GRAPH_DIR.as_posix()}/inv-legacy.json"
    assert I.load(_loc(repo), "inv-main").relative == ".ozagia/research/inv-main.json"


def test_a_state_symlink_is_refused_even_when_a_legacy_copy_exists(repo, tmp_path):
    legacy = repo / LEGACY_GRAPH_DIR
    legacy.mkdir(parents=True)
    target = tmp_path / "target.json"
    target.write_text("{}")
    (legacy / "inv-shadow.json").write_text((_loc(repo).research / "inv-main.json").read_text()
                                            .replace("inv-main", "inv-shadow"))
    os.symlink(target, _loc(repo).research / "inv-shadow.json")
    with pytest.raises(I.InvestigationError) as caught:
        I.load(_loc(repo), "inv-shadow")
    assert caught.value.code == "not_regular"
    listing = I.list_project(_loc(repo))
    assert "inv-shadow" not in {item["investigation_id"] for item in listing["investigations"]}


def test_size_cap_refuses_large_files(repo, monkeypatch):
    monkeypatch.setattr(I, "MAX_INVESTIGATION_BYTES", 64)
    listing = I.list_project(_loc(repo))
    assert listing["investigations"] == []
    assert listing["skipped"] == [{"investigation_id": "inv-main", "reason": "too_large"}]
    with pytest.raises(I.InvestigationError) as caught:
        I.load(_loc(repo), "inv-main")
    assert caught.value.code == "too_large"


def test_listing_is_capped_per_project_and_says_so(repo, monkeypatch):
    for index in range(3):
        _graph(repo, f"inv-extra-{index}")
    monkeypatch.setattr(I, "MAX_INVESTIGATIONS", 2)
    listing = I.list_project(_loc(repo))
    assert listing["truncated"] is True and listing["limit"] == 2
    assert [item["investigation_id"] for item in listing["investigations"]] == ["inv-extra-0", "inv-extra-1"]


def test_summaries_are_cached_by_file_signature(repo):
    loc = _loc(repo)
    first = I.summarise(loc, "inv-main")
    assert I.summarise(loc, "inv-main") is first
    graph = ResearchGraph.load("inv-main", root=repo)
    graph.record("Reference", title="Second paper", citation_key="b2021")
    refreshed = I.summarise(loc, "inv-main")
    assert refreshed is not first
    assert refreshed["counts"]["references"] == 2


def test_parsed_graphs_are_reused_until_the_file_changes(repo, monkeypatch):
    loc = _loc(repo)
    parses = []
    real = I.ResearchGraph

    class Counting(real):
        def __init__(self, data, path):
            parses.append(path)
            super().__init__(data, path)

    monkeypatch.setattr(I, "ResearchGraph", Counting)
    I.load(loc, "inv-main")
    I.load(loc, "inv-main")
    assert len(parses) == 1
    graph = ResearchGraph.load("inv-main", root=repo)
    graph.record("Reference", title="Changed", citation_key="c2022")
    assert I.load(loc, "inv-main").state["nodes"] != []
    assert len(parses) == 2


def test_the_graph_cache_is_bounded(repo, monkeypatch):
    loc = _loc(repo)
    for index in range(I.MAX_GRAPHS):
        _graph(repo, f"inv-cache-{index}")
    for index in range(I.MAX_GRAPHS):
        I.load(loc, f"inv-cache-{index}")
    assert len(I._graphs._items) == I.MAX_GRAPHS
    _graph(repo, "inv-cache-extra")
    I.load(loc, "inv-cache-extra")
    assert len(I._graphs._items) == I.MAX_GRAPHS
    assert str(loc.research / "inv-cache-0.json") not in I._graphs._items


def test_resolve_rejects_bad_and_unknown_ids(repo):
    with pytest.raises(I.InvestigationError) as bad:
        I.load(_loc(repo), "../escape")
    assert bad.value.code == "invalid_id"
    with pytest.raises(I.InvestigationError) as unknown:
        I.load(_loc(repo), "inv-missing")
    assert unknown.value.code == "not_found"


def test_a_malformed_graph_fails_closed_for_that_investigation_only(repo):
    """Finding 3: `nodes` of integers raises AttributeError in validation."""
    folder = _loc(repo).research
    data = json.loads((folder / "inv-main.json").read_text())
    data["nodes"] = [1]
    (folder / "inv-bad.json").write_text(json.dumps({**data, "investigation_id": "inv-bad"}))
    with pytest.raises(I.InvestigationError) as caught:
        I.describe(_loc(repo), "inv-bad")
    assert caught.value.code == "invalid_graph"
    listing = I.list_project(_loc(repo))
    assert [item["investigation_id"] for item in listing["investigations"]] == ["inv-main"]
    assert {"investigation_id": "inv-bad", "reason": "invalid_graph"} in listing["skipped"]


@pytest.mark.parametrize("content", ["{not json", "[]", '{"schema_version": 7, "investigation_id": "inv-bad"}',
                                     '{"schema_version": 7, "investigation_id": "inv-bad", "events": [],'
                                     ' "nodes": [{"id": "a"}, {"id": "a"}], "edges": []}'])
def test_unparseable_or_invalid_files_are_invalid_graph(repo, content):
    (_loc(repo).research / "inv-bad.json").write_text(content)
    with pytest.raises(I.InvestigationError) as caught:
        I.describe(_loc(repo), "inv-bad")
    assert caught.value.code == "invalid_graph"


# --------------------------------------------------------------------------- #
# per-project folders
# --------------------------------------------------------------------------- #
def test_only_the_owner_takes_the_state_directory_override(tmp_path, monkeypatch):
    """Finding 1: an absolute OZAGIA_STATE_DIR is the owner's; other projects keep their own folder."""
    owner_state = tmp_path / "ownerstate"
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(owner_state))
    owner = tmp_path / "owner"
    other = tmp_path / "otherproj"
    owner.mkdir()
    other.mkdir()
    ResearchGraph.create("owner-only question", root=owner, investigation_id="inv-owner")
    assert I.location(owner, owner_root=owner).research == owner_state / "research"
    assert I.location(other, owner_root=owner).research == other.resolve() / ".ozagia" / "research"
    assert I.list_project(I.location(other, owner_root=owner))["investigations"] == []
    with pytest.raises(I.InvestigationError) as caught:
        I.load(I.location(other, owner_root=owner), "inv-owner")
    assert caught.value.code == "not_found"
    owner_ids = [item["investigation_id"] for item in
                 I.list_project(I.location(owner, owner_root=owner))["investigations"]]
    assert owner_ids == ["inv-owner"]


def test_no_owner_means_no_override_for_any_project(tmp_path, monkeypatch):
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(tmp_path / "ownerstate"))
    root = tmp_path / "project"
    root.mkdir()
    assert I.location(root).research == root.resolve() / ".ozagia" / "research"


def test_a_relative_state_directory_is_not_taken_from_another_project(tmp_path, monkeypatch):
    monkeypatch.setenv("OZAGIA_STATE_DIR", "state")
    owner = tmp_path / "owner"
    other = tmp_path / "other"
    owner.mkdir()
    other.mkdir()
    assert I.location(other, owner_root=owner).research == other.resolve() / ".ozagia" / "research"
    assert I.location(owner, owner_root=owner).research == owner.resolve() / "state" / "research"


# --------------------------------------------------------------------------- #
# the contradiction rule
# --------------------------------------------------------------------------- #
def _with_claims(tmp_path: Path):
    root = tmp_path / "rule"
    root.mkdir()
    graph = _graph(root, "inv-rule")
    left = graph.record("Claim", wording="left", status="supported_within_scope")
    right = graph.record("Claim", wording="right", status="open")
    return root, graph, left, right


def test_a_candidate_contradiction_is_open_until_a_reviewer_decides(tmp_path):
    root, graph, left, right = _with_claims(tmp_path)
    recorded = record_contradiction(graph, claim_a_id=left["id"], claim_b_id=right["id"],
                                    kind="other", rationale="conflict", reviewer="r")
    conditions = I.open_conditions(graph.state())
    assert [c["kind"] for c in conditions] == ["contradiction"]
    assert conditions[0]["node_id"] == recorded["contradiction"]["id"]
    graph.amend(recorded["contradiction"]["id"], status="dismissed")
    assert I.open_conditions(graph.state()) == []


def test_a_contradicted_claim_is_open_until_its_status_changes(tmp_path):
    root, graph, left, right = _with_claims(tmp_path)
    graph.amend(right["id"], status="contradicted")
    (condition,) = I.open_conditions(graph.state())
    assert condition["kind"] == "claim" and condition["node_id"] == right["id"]
    assert condition["label"] == "Contradicted claim: right"
    graph.amend(right["id"], status="superseded")
    assert I.open_conditions(graph.state()) == []


def test_a_recurring_claim_condition_gets_a_new_marker(tmp_path):
    root, graph, left, right = _with_claims(tmp_path)
    graph.amend(right["id"], status="contradicted")
    first = I.open_conditions(graph.state())[0]["marker"]
    graph.amend(right["id"], status="superseded")
    graph.amend(right["id"], status="contradicted")
    second = I.open_conditions(graph.state())[0]["marker"]
    assert first != second and first.startswith("event-") and second.startswith("event-")


def test_unrelated_amendments_keep_the_same_marker(tmp_path):
    root, graph, left, right = _with_claims(tmp_path)
    graph.amend(right["id"], status="contradicted")
    first = I.open_conditions(graph.state())[0]["marker"]
    graph.amend(right["id"], identifiers={"doi": "10.1/x"})
    assert I.open_conditions(graph.state())[0]["marker"] == first


def test_an_amendment_that_repeats_the_status_keeps_the_marker(tmp_path):
    """Finding 12: the marker follows the status value, not the presence of an amendment."""
    root, graph, left, right = _with_claims(tmp_path)
    graph.amend(right["id"], status="contradicted")
    first = I.open_conditions(graph.state())[0]["marker"]
    graph.amend(right["id"], status="contradicted", rationale="still contradicted")
    assert I.open_conditions(graph.state())[0]["marker"] == first


def test_automatic_candidates_are_not_conditions(tmp_path):
    root, graph, left, right = _with_claims(tmp_path)
    graph.link(left["id"], "opposes", right["id"])
    assert I.open_conditions(graph.state()) == []


def test_conditions_are_capped_per_kind_so_contradictions_survive(tmp_path, monkeypatch):
    """Finding 13: a long run of contradicted claims never hides the candidate contradictions."""
    root = tmp_path / "cap"
    root.mkdir()
    graph = _graph(root, "inv-cap")
    left = graph.record("Claim", wording="left", status="supported_within_scope")
    right = graph.record("Claim", wording="right", status="open")
    record_contradiction(graph, claim_a_id=left["id"], claim_b_id=right["id"], kind="other",
                         rationale="conflict", reviewer="r")
    for index in range(4):
        claim = graph.record("Claim", wording=f"claim {index}", status="open")
        graph.amend(claim["id"], status="contradicted")
    monkeypatch.setattr(I, "MAX_CONDITIONS", 2)
    summary = I.summarise(_loc(root), "inv-cap")
    kinds = [item["kind"] for item in summary["conditions"]]
    assert kinds.count("contradiction") == 1
    assert kinds.count("claim") == 2
    assert summary["conditions_truncated"] is True
    assert summary["counts"]["contradicted_claims"] == 4
