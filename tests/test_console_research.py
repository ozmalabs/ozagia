"""The site's research routes: investigation listing, views, node detail and goal links."""
from __future__ import annotations

import http.client
import json
import os
import threading

import pytest

from ozagia import console
from ozagia.core import access as core_access
from ozagia.core import research_index
from ozagia.core import research_links
from ozagia.core import research_ui
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.research.contradiction import record_contradiction
from ozagia.research.graph import ResearchGraph

ZERO = "0" * 64


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})


def _graph_claims(root, investigation_id="inv-x"):
    graph = ResearchGraph.create("Does X cause Y?", root=root, investigation_id=investigation_id,
                                 mode="empirical")
    claim = graph.record("Claim", wording="X raises Y", status="supported_within_scope", scope="adults")
    rival = graph.record("Claim", wording="X does not raise Y", status="open", scope="adults")
    source = graph.record("Source", title="Trial paper", locator={"path": "trial.pdf", "start_line": 2})
    reference = graph.record("Reference", title="Trial paper", citation_key="trial2020")
    evidence = graph.record("Evidence", summary="effect 0.4 in the trial")
    graph.link(evidence["id"], "supports", claim["id"], rationale="reported effect")
    graph.link(evidence["id"], "cites", source["id"])
    graph.link(source["id"], "manifestation_of", reference["id"])
    contradiction = record_contradiction(graph, claim_a_id=claim["id"], claim_b_id=rival["id"],
                                         kind="other", rationale="opposite findings", reviewer="matt")
    return graph, {"claim": claim["id"], "rival": rival["id"], "source": source["id"],
                   "reference": reference["id"], "evidence": evidence["id"],
                   "contradiction": contradiction["contradiction"]["id"]}


@pytest.fixture()
def site(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Ship it", intent_id="goal", idempotency_key="s")
    store.link_project("goal", "proj", primary=True, idempotency_key="l")
    store.submit_intent("Loose idea", intent_id="loose", idempotency_key="s2")
    other = tmp_path / "other"
    other.mkdir()
    OutcomeStore(other, actor="tester").submit_intent("Elsewhere", intent_id="elsewhere", idempotency_key="s3")
    OutcomeStore(other, actor="tester").link_project("elsewhere", "other", primary=True,
                                                     idempotency_key="l3")
    graph, ids = _graph_claims(root)
    ResearchGraph.create("A standalone scope", root=root, investigation_id="inv-solo", mode="exploratory")
    server = console.create_server(root, port=0, projects=[
        ProjectRegistration("proj", "Project", root),
        ProjectRegistration("other", "Other", other)], manage_registry=False)
    server.ids = ids
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def _local():
    return console._Caller("token", core_access.LOCAL_OPERATOR)


def _viewer(project="proj", role="viewer"):
    return console._Caller("oidc", core_access.Grants(roles={project: role}), key="oidc-test")


def _http(server, method, path, body=None):
    host = f"{server.server_address[0]}:{server.server_port}"
    headers = {"Connection": "close", "Cookie": f"{console.COOKIE_NAME}={server.state.token}"}
    raw = None
    if body is not None:
        raw = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        headers["Origin"] = f"http://{host}"
    connection = http.client.HTTPConnection(*server.server_address[:2], timeout=5)
    try:
        connection.request(method, path, body=raw, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b"null")
    finally:
        connection.close()


def _revision(server, intent="goal", project_root=None):
    root = project_root or server.state.root
    return OutcomeStore(root).materialize().intent(intent).revision_hash


def _link(server, investigation, *, key, intent="goal", project="proj", expected=None):
    root = server.state.projects[0].root if project == "proj" else server.state.projects[1].root
    return _http(server, "POST", "/api/research/link", {
        "project_id": project, "intent_id": intent, "investigation_id": investigation,
        "expected_revision_hash": expected or _revision(server, intent, root), "idempotency_key": key})


def _unlink(server, investigation, *, key, intent="goal", project="proj", expected=None):
    root = server.state.projects[0].root if project == "proj" else server.state.projects[1].root
    return _http(server, "POST", "/api/research/unlink", {
        "project_id": project, "intent_id": intent, "investigation_id": investigation,
        "expected_revision_hash": expected or _revision(server, intent, root), "idempotency_key": key})


def _events(server, kind_prefix="investigation."):
    records = OutcomeStore(server.state.projects[0].root).materialize().records
    out = []
    for record in records:
        kind = record.payload.get("kind") if record.event == "event.appended" else None
        if isinstance(kind, str) and kind.startswith(kind_prefix):
            out.append((kind, record.payload.get("data"), record.actor))
    return out


# --------------------------------------------------------------------------- #
# listing
# --------------------------------------------------------------------------- #
def test_http_listing_returns_investigations_per_project(site):
    status, body = _http(site, "GET", "/api/research/investigations?project_id=proj")
    assert status == 200 and body["read_only"] is True
    (project,) = body["projects"]
    assert project["project_id"] == "proj" and project["can_link"] is True
    ids = {item["investigation_id"]: item for item in project["investigations"]}
    assert set(ids) == {"inv-x", "inv-solo"}
    assert ids["inv-x"]["question"] == "Does X cause Y?"
    assert ids["inv-x"]["counts"]["open_contradictions"] == 1
    assert ids["inv-x"]["linked_goals"] == []


def test_listing_shows_the_goals_an_investigation_is_linked_to(site):
    assert _link(site, "inv-x", key="link-1")[0] == 201
    _, body = _http(site, "GET", "/api/research/investigations?project_id=proj")
    item = next(i for i in body["projects"][0]["investigations"] if i["investigation_id"] == "inv-x")
    assert item["linked_goals"] == [{"intent_id": "goal", "title": "Ship it"}]


def test_listing_without_a_project_covers_only_visible_projects(site):
    rows = console._research_investigations_payload(site.state, {}, _viewer("proj"))["projects"]
    assert [row["project_id"] for row in rows] == ["proj"]
    assert rows[0]["can_link"] is False and rows[0]["role"] == "viewer"


def test_a_project_the_caller_cannot_see_is_forbidden(site):
    with pytest.raises(console.RequestError) as caught:
        console._research_investigations_payload(site.state, {"project_id": "other"}, _viewer("proj"))
    assert caught.value.status == 403


# --------------------------------------------------------------------------- #
# views and node detail
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("view", research_ui.VIEWS)
def test_every_view_keeps_the_envelope_and_says_nothing_about_truth(site, view):
    model = console._research_view_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "view": view}, _local())
    assert model["view"] == view and model["truth_assessed"] is False
    assert model["project_id"] == "proj" and model["not_assessed"]
    assert model["schema_name"] == research_ui.SCHEMA_NAME


def test_view_needs_a_role_and_a_known_investigation(site):
    with pytest.raises(console.RequestError) as forbidden:
        console._research_view_payload(site.state, {"project_id": "other", "investigation": "inv-x"},
                                       _viewer("proj"))
    assert forbidden.value.status == 403
    with pytest.raises(console.RequestError) as missing:
        console._research_view_payload(site.state, {"project_id": "proj", "investigation": "inv-missing"},
                                       _local())
    assert missing.value.status == 404 and missing.value.code == "missing_investigation"
    with pytest.raises(console.RequestError) as bad_view:
        console._research_view_payload(site.state, {"project_id": "proj", "investigation": "inv-x",
                                                    "view": "nope"}, _local())
    assert bad_view.value.status == 400


def test_node_detail_lists_typed_neighbours_in_both_directions(site):
    ids = site.ids
    detail = console._research_node_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "node": ids["claim"]}, _local())
    assert detail["node"]["type"] == "Claim" and detail["node"]["label"] == "X raises Y"
    neighbours = {(n["edge_type"], n["direction"], n["node"]["id"]) for n in detail["neighbours"]}
    assert ("supports", "in", ids["evidence"]) in neighbours
    assert ("contradicts", "in", ids["contradiction"]) in neighbours
    evidence = console._research_node_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "node": ids["evidence"]}, _local())
    assert {n["node"]["id"] for n in evidence["neighbours"]} >= {ids["claim"], ids["source"]}
    assert detail["truth_assessed"] is False


def test_contradiction_node_reaches_both_claims(site):
    detail = console._research_node_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "node": site.ids["contradiction"]},
        _local())
    targets = {n["node"]["id"] for n in detail["neighbours"] if n["edge_type"] == "contradicts"}
    assert targets == {site.ids["claim"], site.ids["rival"]}


def test_node_detail_refuses_unknown_nodes_and_bounds_neighbours(site, monkeypatch):
    with pytest.raises(console.RequestError) as caught:
        console._research_node_payload(site.state, {"project_id": "proj", "investigation": "inv-x",
                                                    "node": "claim-9999"}, _local())
    assert caught.value.status == 404
    monkeypatch.setattr(research_ui, "NODE_EDGE_LIMIT", 1)
    detail = console._research_node_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "node": site.ids["evidence"]}, _local())
    assert len(detail["neighbours"]) == 1
    assert detail["omitted"]["neighbours"] == detail["neighbour_count"] - 1 > 0


def test_node_detail_bounds_long_fields(site):
    graph = ResearchGraph.load("inv-x", root=site.state.root)
    graph.record("Reference", title="x" * 5000, citation_key="long2021")
    ref = [n for n in graph.state()["nodes"] if n.get("citation_key") == "long2021"][0]
    detail = console._research_node_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "node": ref["id"]}, _local())
    assert len(detail["node"]["fields"]["title"]) == research_ui.NODE_FIELD_CHARS
    assert detail["node"]["truncated"] is True


# --------------------------------------------------------------------------- #
# linking
# --------------------------------------------------------------------------- #
def test_linking_is_recorded_in_the_goal_journal_and_shows_on_the_goal(site):
    status, body = _link(site, "inv-x", key="link-1")
    assert status == 201, body
    assert body["linked"] is True and body["changed"] is True and body["duplicate"] is False
    ((kind, data, actor),) = _events(site)
    assert kind == "investigation.linked"
    assert data == {"investigation_id": "inv-x", "project_id": "proj"}
    assert actor == "local-console-operator"
    goal = console._goal_payload(site.state, {"project_id": "proj", "intent_id": "goal"}, _local())
    (linked,) = goal["investigations"]
    assert linked["investigation_id"] == "inv-x" and linked["available"] is True
    assert linked["question"] == "Does X cause Y?" and linked["counts"]["claims"] == 2


def test_relinking_is_idempotent_and_records_nothing_new(site):
    assert _link(site, "inv-x", key="link-1")[0] == 201
    status, body = _link(site, "inv-x", key="link-1")
    assert status == 201 and body["changed"] is False and body["duplicate"] is True
    status, body = _link(site, "inv-x", key="link-2")
    assert status == 201 and body["changed"] is False and body["linked"] is True
    assert len(_events(site)) == 1


def test_a_stale_revision_is_refused_before_anything_is_recorded(site):
    status, body = _link(site, "inv-x", key="link-1", expected=ZERO)
    assert status == 409 and body["error"]["code"] == "stale_revision"
    assert _events(site) == []


def test_a_missing_investigation_is_refused(site):
    status, body = _link(site, "inv-missing", key="link-1")
    assert status == 404 and body["error"]["code"] == "investigation_not_found"
    assert _events(site) == []


def test_unlinking_something_not_linked_is_refused_clearly(site):
    status, body = _unlink(site, "inv-x", key="unlink-1")
    assert status == 409 and body["error"]["code"] == "investigation_not_linked"
    assert _events(site) == []


def test_unlink_is_recorded_and_reversible_by_linking_again(site):
    assert _link(site, "inv-x", key="link-1")[0] == 201
    status, body = _unlink(site, "inv-x", key="unlink-1")
    assert status == 201 and body["linked"] is False and body["changed"] is True
    goal = console._goal_payload(site.state, {"project_id": "proj", "intent_id": "goal"}, _local())
    assert goal["investigations"] == []
    assert _link(site, "inv-x", key="link-2")[0] == 201
    assert [kind for kind, _, _ in _events(site)] == [
        "investigation.linked", "investigation.unlinked", "investigation.linked"]


def test_a_retried_unlink_returns_the_recorded_result(site):
    assert _link(site, "inv-x", key="link-1")[0] == 201
    assert _unlink(site, "inv-x", key="unlink-1")[0] == 201
    status, body = _unlink(site, "inv-x", key="unlink-1")
    assert status == 201 and body["duplicate"] is True and body["linked"] is False


def test_a_goal_not_visible_in_the_project_is_refused(site):
    status, body = _http(site, "POST", "/api/research/link", {
        "project_id": "proj", "intent_id": "elsewhere", "investigation_id": "inv-x",
        "expected_revision_hash": ZERO, "idempotency_key": "link-1"})
    assert status == 404 and body["error"]["code"] == "goal_not_found"


def test_an_investigation_from_another_project_cannot_be_linked(site):
    status, body = _link(site, "inv-x", key="link-x", intent="elsewhere", project="other")
    assert status == 404 and body["error"]["code"] == "investigation_not_found"


def test_link_requests_are_validated(site):
    status, body = _http(site, "POST", "/api/research/link", {"project_id": "proj", "intent_id": "goal"})
    assert status == 400 and body["error"]["code"] == "invalid_research_link"
    status, body = _http(site, "POST", "/api/research/link", {
        "project_id": "proj", "intent_id": "goal", "investigation_id": "../x",
        "expected_revision_hash": ZERO, "idempotency_key": "k"})
    assert status == 400


def test_viewers_cannot_link(site):
    goal_revision = _revision(site)
    with pytest.raises(console.RequestError) as caught:
        console._research_link_write(site.state, {
            "project_id": "proj", "intent_id": "goal", "investigation_id": "inv-x",
            "expected_revision_hash": goal_revision, "idempotency_key": "v1"}, _viewer("proj"),
            unlink=False)
    assert caught.value.status == 403 and _events(site) == []


def test_writes_off_refuse_links_without_recording(site, monkeypatch):
    monkeypatch.setattr(console, "_server_writes", lambda state: False)
    status, body = _link(site, "inv-x", key="link-1")
    assert status == 403 and body["error"]["code"] == "remote_write_disabled"
    assert _events(site) == []


def test_the_research_api_stays_read_only(site):
    before = OutcomeStore(site.state.root).journal.read_bytes()
    _http(site, "GET", "/api/research/investigations")
    _http(site, "GET", "/api/research/view?project_id=proj&investigation=inv-x&view=evidence")
    _http(site, "GET", f"/api/research/node?project_id=proj&investigation=inv-x&node={site.ids['claim']}")
    assert OutcomeStore(site.state.root).journal.read_bytes() == before


def test_the_research_file_is_not_changed_by_linking(site):
    path = site.state.root / ".ozagia" / "research" / "inv-x.json"
    before = path.read_bytes()
    assert _link(site, "inv-x", key="link-1")[0] == 201
    assert path.read_bytes() == before


# --------------------------------------------------------------------------- #
# regression tests for the R6 review
# --------------------------------------------------------------------------- #
def _create_without_override(root, question, investigation_id):
    """Write an investigation the way that project's own process would (no OZAGIA_STATE_DIR)."""
    saved = os.environ.pop("OZAGIA_STATE_DIR", None)
    try:
        return ResearchGraph.create(question, root=root, investigation_id=investigation_id,
                                    mode="exploratory")
    finally:
        if saved is not None:
            os.environ["OZAGIA_STATE_DIR"] = saved


@pytest.fixture()
def shared_site(tmp_path, monkeypatch):
    """Finding 1: an absolute OZAGIA_STATE_DIR, the owner's repository and one other project."""
    owner_state = tmp_path / "ownerstate"
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(owner_state))
    root = tmp_path / "repo"
    root.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Ship it", intent_id="goal", idempotency_key="s")
    store.link_project("goal", "proj", primary=True, idempotency_key="l")
    ResearchGraph.create("Owner question", root=root, investigation_id="inv-owner", mode="exploratory")
    other_store = OutcomeStore(other, state_dir=other / ".ozagia" / "outcomes", actor="tester")
    other_store.submit_intent("Elsewhere", intent_id="elsewhere", idempotency_key="s3")
    other_store.link_project("elsewhere", "other", primary=True, idempotency_key="l3")
    _create_without_override(other, "Other question", "inv-other")
    server = console.create_server(root, port=0, projects=[
        ProjectRegistration("proj", "Project", root),
        ProjectRegistration("other", "Other", other)], manage_registry=False)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def test_an_absolute_state_directory_belongs_to_the_owner_only(shared_site):
    status, body = _http(shared_site, "GET", "/api/research/investigations")
    assert status == 200
    by_project = {row["project_id"]: {item["investigation_id"] for item in row["investigations"]}
                  for row in body["projects"]}
    assert by_project == {"proj": {"inv-owner"}, "other": {"inv-other"}}
    status, body = _http(shared_site, "GET", "/api/research/investigations?project_id=other")
    assert [item["investigation_id"] for item in body["projects"][0]["investigations"]] == ["inv-other"]


def test_another_project_cannot_view_read_or_link_the_owners_investigation(shared_site):
    status, body = _http(shared_site, "GET",
                         "/api/research/view?project_id=other&investigation=inv-owner&view=library")
    assert status == 404 and body["error"]["code"] == "missing_investigation"
    status, body = _http(shared_site, "GET",
                         "/api/research/node?project_id=other&investigation=inv-owner&node=claim-0001")
    assert status == 404
    revision = OutcomeStore(shared_site.state.projects[1].root,
                            state_dir=shared_site.state.projects[1].state_dir
                            ).materialize().intent("elsewhere").revision_hash
    status, body = _http(shared_site, "POST", "/api/research/link", {
        "project_id": "other", "intent_id": "elsewhere", "investigation_id": "inv-owner",
        "expected_revision_hash": revision, "idempotency_key": "cross-1"})
    assert status == 404 and body["error"]["code"] == "investigation_not_found"
    status, body = _http(shared_site, "GET", "/api/research/view?project_id=proj&investigation=inv-owner&view=library")
    assert status == 200 and body["project_id"] == "proj"


def test_a_malformed_linked_graph_answers_200_on_goal_attention_and_the_listing(site):
    """Finding 3: `"nodes": [1]` linked to a goal used to raise AttributeError everywhere."""
    assert _link(site, "inv-x", key="link-1")[0] == 201
    path = site.state.root / ".ozagia" / "research" / "inv-x.json"
    data = json.loads(path.read_text())
    data["nodes"] = [1]
    path.write_text(json.dumps(data))
    status, goal = _http(site, "GET", "/api/goal?project_id=proj&intent_id=goal")
    assert status == 200
    (row,) = goal["investigations"]
    assert row["investigation_id"] == "inv-x" and row["available"] is False
    assert row["reason"] == "invalid_graph"
    status, listing = _http(site, "GET", "/api/research/investigations?project_id=proj")
    assert status == 200
    assert "inv-x" not in {item["investigation_id"] for item in listing["projects"][0]["investigations"]}
    assert {"investigation_id": "inv-x", "reason": "invalid_graph"} in listing["projects"][0]["skipped"]
    status, attention = _http(site, "GET", "/api/attention")
    assert status == 200 and attention["items"] == []
    status, body = _http(site, "GET", "/api/research/view?project_id=proj&investigation=inv-x&view=library")
    assert status == 409 and body["error"]["code"] == "invalid_graph"


def test_a_malformed_investigation_cannot_be_newly_linked(site):
    path = site.state.root / ".ozagia" / "research" / "inv-bad.json"
    path.write_text("{not json")
    status, body = _link(site, "inv-bad", key="link-bad")
    assert status == 409 and body["error"]["code"] == "investigation_unavailable"
    assert _events(site) == []


@pytest.mark.parametrize("damage", ["delete", "garbage"])
def test_a_link_can_be_removed_after_its_file_is_gone_or_damaged(site, damage):
    """Finding 4: unlink never needs the investigation file to exist or be readable."""
    assert _link(site, "inv-x", key="link-1")[0] == 201
    path = site.state.root / ".ozagia" / "research" / "inv-x.json"
    if damage == "delete":
        path.unlink()
    else:
        path.write_text("{not json")
    status, body = _unlink(site, "inv-x", key="unlink-1")
    assert status == 201, body
    assert body["linked"] is False and body["changed"] is True
    goal = console._goal_payload(site.state, {"project_id": "proj", "intent_id": "goal"}, _local())
    assert goal["investigations"] == []


def test_a_key_used_by_another_principal_never_reports_success(site):
    """Finding 8: the second principal's identical key is refused, even with a wrong revision."""
    root = site.state.root
    store = OutcomeStore(root, actor="tester")
    revision = store.materialize().intent("goal").revision_hash
    loc = research_index.location(root)
    first = research_links.set_link(store, loc, project_id="proj", intent_id="goal",
                                    investigation_id="inv-x", expected_revision_hash=revision,
                                    idempotency_key="shared-1", unlink=False, actor="alice")
    assert first["changed"] is True
    with pytest.raises(research_links.ResearchLinkError) as other:
        research_links.set_link(store, loc, project_id="proj", intent_id="goal",
                                investigation_id="inv-x", expected_revision_hash="f" * 64,
                                idempotency_key="shared-1", unlink=False, actor="bob")
    assert other.value.status == 409 and other.value.code == "idempotency_conflict"
    again = research_links.set_link(store, loc, project_id="proj", intent_id="goal",
                                    investigation_id="inv-x", expected_revision_hash=revision,
                                    idempotency_key="shared-1", unlink=False, actor="alice")
    assert again["duplicate"] is True and again["changed"] is False
    assert again["record_id"] == first["record_id"]


def test_a_link_racing_an_unlink_reports_the_state_that_is_current(site, monkeypatch):
    """Finding 11: the reply reads the journal after the append and says when it was superseded."""
    root = site.state.root
    store = OutcomeStore(root, actor="tester")
    revision = store.materialize().intent("goal").revision_hash
    real = OutcomeStore.append_event

    def racing(self, intent_id, event_type, payload=None, **kwargs):
        result = real(self, intent_id, event_type, payload, **kwargs)
        if event_type == "investigation.linked":
            real(self, intent_id, "investigation.unlinked", payload, actor="someone-else")
        return result

    monkeypatch.setattr(OutcomeStore, "append_event", racing)
    result = research_links.set_link(store, research_index.location(root), project_id="proj",
                                     intent_id="goal", investigation_id="inv-x",
                                     expected_revision_hash=revision, idempotency_key="race-1",
                                     unlink=False, actor="tester")
    assert result["changed"] is True
    assert result["linked"] is False and result["superseded_by_concurrent"] is True


def test_a_read_only_journal_answers_503_and_names_the_problem(site):
    if os.geteuid() == 0:
        pytest.skip("root ignores directory modes")
    journal = site.state.root / ".ozagia" / "outcomes"
    before = {path: path.stat().st_mode for path in [journal, *journal.iterdir()]}
    try:
        for path in [journal, *journal.iterdir()]:
            os.chmod(path, 0o555 if path.is_dir() else 0o444)
        status, body = _link(site, "inv-x", key="link-ro")
    finally:
        for path, mode in before.items():
            os.chmod(path, mode)
    assert status == 503 and body["error"]["code"] == "journal_read_only"


def test_the_listing_says_when_the_project_list_is_truncated(site, monkeypatch):
    monkeypatch.setattr(console, "MAX_INVESTIGATION_LIST_PROJECTS", 1)
    payload = console._research_investigations_payload(site.state, {}, _local())
    assert payload["projects_truncated"] is True and payload["projects_limit"] == 1
    assert len(payload["projects"]) == 1


def test_provenance_carries_project_relative_paths_only(site):
    model = console._research_view_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "view": "evidence"}, _local())
    assert model["provenance"]["source"] == ".ozagia/research/inv-x.json"
    assert "root" not in model["provenance"]
    assert model["graph"]["snapshot"]["root"] is None
    detail = console._research_node_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "node": site.ids["claim"]}, _local())
    assert detail["provenance"]["source"] == ".ozagia/research/inv-x.json"
    assert str(site.state.root) not in json.dumps([model, detail])


def test_public_mode_sees_the_same_projects_as_its_goals(site):
    """Finding 'public mode': research follows the grants that already decide which goals are public."""
    public = console._Caller("public", core_access.Grants(
        roles={p.project_id: "viewer" for p in site.state.projects}, system=True))
    rows = console._research_investigations_payload(site.state, {}, public)["projects"]
    assert [row["project_id"] for row in rows] == ["proj", "other"]
    goal = console._goal_payload(site.state, {"project_id": "proj", "intent_id": "goal"}, public)
    assert goal["project_id"] == "proj"
    view = console._research_view_payload(
        site.state, {"project_id": "proj", "investigation": "inv-x", "view": "library"}, public)
    assert str(site.state.root) not in json.dumps(view)


@pytest.mark.parametrize("view", research_ui.VIEWS)
def test_a_repeated_view_is_identical_because_the_cached_state_is_not_changed(site, view):
    """The parsed graph is shared between requests, so no view may change it."""
    params = {"project_id": "proj", "investigation": "inv-x", "view": view}
    first = json.dumps(console._research_view_payload(site.state, params, _local()), sort_keys=True)
    second = json.dumps(console._research_view_payload(site.state, params, _local()), sort_keys=True)
    assert first == second


def test_a_viewer_on_a_writable_console_is_told_the_role_is_missing(site, monkeypatch):
    """Finding 14: `console_writes` lets the page say the contributor role is missing, not that the console is read-only."""
    scope = {"project_id": "proj", "intent_id": "goal"}
    goal = console._goal_payload(site.state, scope, _viewer("proj"))
    assert goal["writes"] is False and goal["console_writes"] is True
    goal = console._goal_payload(site.state, scope, _viewer("proj", role="contributor"))
    assert goal["writes"] is True and goal["console_writes"] is True
    monkeypatch.setattr(console, "_server_writes", lambda state: False)
    goal = console._goal_payload(site.state, scope, _viewer("proj", role="contributor"))
    assert goal["writes"] is False and goal["console_writes"] is False


# --------------------------------------------------------------------------- #
# follow-ups: racing links, the header endpoint
# --------------------------------------------------------------------------- #
def test_two_racing_links_report_one_change_and_the_second_as_a_duplicate(site):
    root = site.state.projects[0].root
    store = OutcomeStore(root, actor="racer")
    location = research_index.location(root, owner_root=site.state.root)
    revision = store.materialize().intent("goal").revision_hash
    # Both requests check the journal before either appends, so both see "not linked".
    barrier = threading.Barrier(2)
    real_append = store.append_event

    def gated_append(*args, **kwargs):
        barrier.wait(timeout=10)
        return real_append(*args, **kwargs)

    store.append_event = gated_append
    results: dict[str, dict] = {}

    def link(name):
        results[name] = research_links.set_link(
            store, location, project_id="proj", intent_id="goal", investigation_id="inv-x",
            expected_revision_hash=revision, idempotency_key=f"race-{name}", unlink=False, actor=name)

    threads = [threading.Thread(target=link, args=(name,)) for name in ("ann", "ben")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    assert sorted(result["changed"] for result in results.values()) == [False, True]
    (second,) = [result for result in results.values() if not result["changed"]]
    (first,) = [result for result in results.values() if result["changed"]]
    assert second["duplicate"] is True and second["linked"] is True
    assert first["duplicate"] is False and first["linked"] is True
    assert first["record_id"] != second["record_id"]
    assert [item["investigation_id"] for item in
            research_links.replay(store.read_snapshot().records, "goal", "proj")] == ["inv-x"]


def test_an_unlink_that_changes_the_link_reports_the_change(site):
    root = site.state.projects[0].root
    assert _link(site, "inv-x", key="before-unlink")[0] == 201
    store = OutcomeStore(root, actor="racer")
    location = research_index.location(root, owner_root=site.state.root)
    revision = store.materialize().intent("goal").revision_hash
    first = research_links.set_link(store, location, project_id="proj", intent_id="goal",
                                    investigation_id="inv-x", expected_revision_hash=revision,
                                    idempotency_key="unlink-once", unlink=True, actor="racer")
    assert first["changed"] is True and first["linked"] is False
    assert first["duplicate"] is False


def test_the_investigation_header_reads_one_investigation_and_not_the_project_listing(site, monkeypatch):
    calls: list[str] = []
    real_list = research_index.list_project
    monkeypatch.setattr(research_index, "list_project",
                        lambda *args, **kwargs: calls.append("listing") or real_list(*args, **kwargs))
    assert _link(site, "inv-x", key="header-link")[0] == 201
    status, body = _http(site, "GET", "/api/research/investigation?project_id=proj&investigation=inv-x")
    assert status == 200 and body["schema"] == console.RESEARCH_ITEM_SCHEMA
    item = body["investigation"]
    assert item["investigation_id"] == "inv-x" and item["project_id"] == "proj"
    assert [goal["intent_id"] for goal in item["linked_goals"]] == ["goal"]
    assert item["counts"]["contradictions"] >= 1 and "conditions" not in item
    assert "investigations" not in body and calls == []
    status, missing = _http(site, "GET", "/api/research/investigation?project_id=proj&investigation=inv-nope")
    assert status == 404 and missing["error"]["code"] == "missing_investigation"


def test_the_investigation_header_needs_a_role_on_its_project(site):
    with pytest.raises(console.RequestError) as forbidden:
        console._research_investigation_payload(site.state, {"project_id": "other", "investigation": "inv-x"},
                                                _viewer("proj"))
    assert forbidden.value.status == 403
