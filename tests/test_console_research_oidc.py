"""Research routes in sign-in mode: roles, CSRF, origin, read-only consoles, audit and actor."""
from __future__ import annotations

import json

import pytest

from ozagia.core import access
from ozagia.core.outcomes import OutcomeStore
from ozagia.research.contradiction import record_contradiction
from ozagia.research.graph import ResearchGraph
from tests.test_console_oidc import FakeIdp, _post_json, _signed, _site, request, sign_in


@pytest.fixture()
def idp():
    value = FakeIdp()
    yield value
    value.close()


def _close(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


@pytest.fixture()
def site(tmp_path, idp, monkeypatch):
    server, thread = _site(tmp_path, idp, monkeypatch)
    yield server
    _close(server, thread)


@pytest.fixture()
def readonly_site(tmp_path, idp, monkeypatch):
    server, thread = _site(tmp_path, idp, monkeypatch, allow_remote_writes=False)
    yield server
    _close(server, thread)


def _investigation(server):
    graph = ResearchGraph.create("Does X cause Y?", root=server.state.root, investigation_id="inv-x",
                                 mode="empirical")
    left = graph.record("Claim", wording="X raises Y", status="supported_within_scope")
    right = graph.record("Claim", wording="X does not raise Y", status="open")

    record_contradiction(graph, claim_a_id=left["id"], claim_b_id=right["id"], kind="other",
                         rationale="conflict", reviewer="r")


def _revision(server):
    return OutcomeStore(server.state.root).materialize().intent("goal").revision_hash


def _link_body(server, key="link-1", investigation="inv-x"):
    return {"project_id": "proj", "intent_id": "goal", "investigation_id": investigation,
            "expected_revision_hash": _revision(server), "idempotency_key": key}


def _get(server, path, cookies=None):
    status, _, body, _ = request(server, "GET", path, cookies=cookies)
    return status, body


def test_api_research_keeps_its_system_check_in_sign_in_mode(site, idp):
    _investigation(site)
    cookies = _signed(site, idp, role="viewer")
    status, body = _get(site, "/api/research?investigation=inv-x&view=library", cookies)
    assert status == 403 and json.loads(body)["error"]["code"] == "forbidden"
    access.set_system(site.state.root, idp.issuer, "user-1", True)
    status, body = _get(site, "/api/research?investigation=inv-x&view=library", cookies)
    assert status == 200 and json.loads(body)["truth_assessed"] is False


def test_the_investigation_routes_need_a_viewer_grant(site, idp):
    _investigation(site)
    cookies, _, _ = sign_in(site, idp)
    status, body = _get(site, "/api/research/view?project_id=proj&investigation=inv-x&view=library", cookies)
    assert status == 403 and json.loads(body)["error"]["code"] == "forbidden"
    status, body = _get(site, "/api/research/investigations?project_id=proj", cookies)
    assert status == 403
    access.grant(site.state.root, idp.issuer, "user-1", "proj", "viewer")
    status, body = _get(site, "/api/research/investigations?project_id=proj", cookies)
    assert status == 200
    listing = json.loads(body)
    assert listing["projects"][0]["can_link"] is False
    assert listing["projects"][0]["investigations"][0]["question"] == "Does X cause Y?"
    status, body = _get(site, "/api/research/node?project_id=proj&investigation=inv-x&node=claim-0001", cookies)
    assert status == 200 and json.loads(body)["node"]["label"] == "X raises Y"


def test_a_contributor_links_as_the_principal_and_the_audit_records_it(site, idp):
    _investigation(site)
    cookies = _signed(site, idp, role="contributor")
    status, _, body, _ = _post_json(site, "/api/research/link", cookies, _link_body(site))
    assert status == 201, body
    assert json.loads(body)["linked"] is True
    state = OutcomeStore(site.state.root).materialize()
    actors = {record.actor for record in state.records
              if record.event == "event.appended" and record.payload.get("kind") == "investigation.linked"}
    assert actors == {f"oidc:user-1@{idp.issuer}"}
    audit = [json.loads(line) for line in
             (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()]
    entry = next(row for row in audit if row["route"] == "/api/research/link")
    assert entry["status"] == 201 and entry["investigation_id"] == "inv-x" and entry["project_id"] == "proj"
    goal = _get(site, "/api/goal?project_id=proj&intent_id=goal", cookies)
    assert json.loads(goal[1])["investigations"][0]["linked_by"] == f"oidc:user-1@{idp.issuer}"


def test_a_viewer_cannot_link_and_nothing_is_recorded(site, idp):
    _investigation(site)
    cookies = _signed(site, idp, role="viewer")
    status, _, body, _ = _post_json(site, "/api/research/link", cookies, _link_body(site))
    assert status == 403 and json.loads(body)["error"]["code"] == "forbidden"
    state = OutcomeStore(site.state.root).materialize()
    assert not [r for r in state.records if r.payload.get("kind", "").startswith("investigation.")]


def test_links_need_the_session_csrf_token_and_the_public_origin(site, idp):
    _investigation(site)
    cookies = _signed(site, idp, role="contributor")
    status, _, body, _ = _post_json(site, "/api/research/link", cookies, _link_body(site), csrf="")
    assert status == 403 and json.loads(body)["error"]["code"] == "csrf_failed"
    status, _, body, _ = _post_json(site, "/api/research/link", cookies, _link_body(site),
                                    origin="http://evil.example")
    assert status == 403 and json.loads(body)["error"]["code"] == "cross_origin_write"


def test_a_read_only_console_refuses_links_even_when_signed_in(readonly_site, idp):
    _investigation(readonly_site)
    cookies = _signed(readonly_site, idp, role="contributor")
    status, _, body, _ = _post_json(readonly_site, "/api/research/link", cookies, _link_body(readonly_site))
    assert status == 403 and json.loads(body)["error"]["code"] == "remote_write_disabled"
    state = OutcomeStore(readonly_site.state.root).materialize()
    assert not [r for r in state.records if r.payload.get("kind", "").startswith("investigation.")]


def test_unlink_is_a_contributor_write_too(site, idp):
    _investigation(site)
    cookies = _signed(site, idp, role="contributor")
    assert _post_json(site, "/api/research/link", cookies, _link_body(site, key="l1"))[0] == 201
    status, _, body, _ = _post_json(site, "/api/research/unlink", cookies, _link_body(site, key="u1"))
    assert status == 201 and json.loads(body)["linked"] is False


def _audit_rows(server):
    path = server.state.root / ".ozagia" / "access" / "audit.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()
            if json.loads(line)["route"].startswith("/api/research/")]


def test_a_repeated_request_is_audited_as_a_duplicate(site, idp):
    """Finding 8: the audit line says when nothing changed, and names the intent and investigation."""
    _investigation(site)
    cookies = _signed(site, idp, role="contributor")
    body = _link_body(site, key="repeat-1")
    assert _post_json(site, "/api/research/link", cookies, body)[0] == 201
    status, _, reply, _ = _post_json(site, "/api/research/link", cookies, body)
    assert status == 201 and json.loads(reply)["duplicate"] is True
    first, second = _audit_rows(site)
    assert first["outcome"] == "recorded" and first["changed"] is True
    assert second["outcome"] == "duplicate" and second["changed"] is False
    for row in (first, second):
        assert row["intent_id"] == "goal" and row["investigation_id"] == "inv-x"


def test_a_refused_link_is_audited_with_its_intent_and_investigation(site, idp):
    _investigation(site)
    cookies = _signed(site, idp, role="viewer")
    status, _, _, _ = _post_json(site, "/api/research/link", cookies, _link_body(site, key="viewer-1"))
    assert status == 403
    (row,) = _audit_rows(site)
    assert row["status"] == 403 and row["outcome"] == "refused"
    assert row["intent_id"] == "goal" and row["investigation_id"] == "inv-x"


def test_an_idempotency_key_reused_by_another_signed_in_principal_is_refused(site, idp):
    _investigation(site)
    cookies = _signed(site, idp, role="contributor")
    assert _post_json(site, "/api/research/link", cookies, _link_body(site, key="shared-2"))[0] == 201
    other = _signed(site, idp, role="contributor", subject="user-2")
    status, _, body, _ = _post_json(site, "/api/research/link", other, _link_body(site, key="shared-2"))
    assert status == 409 and json.loads(body)["error"]["code"] == "idempotency_conflict"
    state = OutcomeStore(site.state.root).materialize()
    linked = [r for r in state.records if r.payload.get("kind") == "investigation.linked"]
    assert len(linked) == 1


def test_a_read_only_journal_is_audited_as_a_refusal(site, idp):
    import os

    if os.geteuid() == 0:
        import pytest as _pytest
        _pytest.skip("root ignores directory modes")
    _investigation(site)
    cookies = _signed(site, idp, role="contributor")
    journal = site.state.root / ".ozagia" / "outcomes"
    before = {path: path.stat().st_mode for path in [journal, *journal.iterdir()]}
    try:
        for path in [journal, *journal.iterdir()]:
            os.chmod(path, 0o555 if path.is_dir() else 0o444)
        status, _, body, _ = _post_json(site, "/api/research/link", cookies, _link_body(site, key="ro-1"))
    finally:
        for path, mode in before.items():
            os.chmod(path, mode)
    assert status == 503 and json.loads(body)["error"]["code"] == "journal_read_only"
    (row,) = _audit_rows(site)
    assert row["status"] == 503 and row["outcome"] == "refused"
    assert row["intent_id"] == "goal" and row["investigation_id"] == "inv-x"
