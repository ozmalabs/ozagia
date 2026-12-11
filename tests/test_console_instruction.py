"""The goal page's instruction panel and the confirm route: roles, CSRF, origin, read-only, audit."""
from __future__ import annotations

import http.client
import json
import threading

import pytest

from ozagia import console
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from tests.test_console_oidc import FakeIdp, _post_json, _signed, _site, request


def _doc(goal="Reject duplicate keys in the parser."):
    return {
        "schema": imap.SCHEMA, "id": "parser-fix", "goal": goal,
        "scope": {"write": ["src/parser.py"], "read_only": [], "forbidden": []},
        "invariants": [{"id": "i1", "text": "Never silently drop a key"}],
        "decisions": [], "acceptance": [{"id": "a1", "criterion": "duplicates are rejected",
                                         "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_parser.py"}],
        "questions": [{"id": "q1", "text": "Should warnings be logged?"}],
        "rationale": {"i1": "Data loss is worse than a refusal."},
    }


def _seed(root, *, proposal=True, goal="goal", link="proj"):
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Reject duplicate keys", intent_id=goal, idempotency_key=f"{goal}-create")
    if link:
        store.link_project(goal, link, primary=True, idempotency_key=f"{goal}-link")
    if proposal:
        revision = store.read_snapshot().intent(goal).revision_hash
        istore.set_map(store, goal, _doc(), mode=istore.PROPOSAL, expected_revision_hash=revision,
                       idempotency_key="seed-proposal", actor="compiler")
    return store


def _propose(root, goal="goal"):
    """Add the proposal to a goal that already exists (the sign-in site creates its own goal)."""
    store = OutcomeStore(root, actor="tester")
    revision = store.read_snapshot().intent(goal).revision_hash
    return istore.set_map(store, goal, _doc(), mode=istore.PROPOSAL, expected_revision_hash=revision,
                          idempotency_key="seed-proposal", actor="compiler")


def _revision(root, goal="goal"):
    return OutcomeStore(root).read_snapshot().intent(goal).revision_hash


def _confirm_body(root, digest, *, key="confirm-1", goal="goal", project="proj", revision=None):
    return {"project_id": project, "intent_id": goal, "digest": digest,
            "expected_revision_hash": revision or _revision(root, goal), "idempotency_key": key}


def _recorded(root, kind="instruction.map_confirmed"):
    return [r for r in OutcomeStore(root).read_snapshot().records
            if r.event == "event.appended" and (r.payload or {}).get("kind") == kind]


# --------------------------------------------------------------------------- #
# token mode: the local operator
# --------------------------------------------------------------------------- #
@pytest.fixture()
def token_site(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})
    root = tmp_path / "repo"
    root.mkdir()
    _seed(root)
    other = tmp_path / "other"
    other.mkdir()
    _seed(other, goal="elsewhere", link="other")
    server = console.create_server(root, port=0, projects=[
        ProjectRegistration("proj", "Project", root),
        ProjectRegistration("other", "Other", other)], manage_registry=False)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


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


def test_the_goal_payload_shows_the_proposal_its_status_and_digest(token_site):
    status, body = _http(token_site, "GET", "/api/goal?project_id=proj&intent_id=goal")
    assert status == 200
    panel = body["instruction"]
    digest = imap.digest(_doc())
    assert panel["effective_digest"] is None and panel["pending"]["digest"] == digest
    shown = panel["shown"]
    assert shown["status"] == "proposal" and shown["digest"] == digest
    assert shown["by"] == "compiler" and shown["error"] is None
    assert "Goal\n  Reject duplicate keys in the parser." in shown["prose"]
    assert "Should warnings be logged?" in shown["prose"]
    assert panel["can_confirm"] is True and body["writes"] is True


def test_a_goal_with_no_map_has_an_empty_panel(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})
    root = tmp_path / "repo"
    root.mkdir()
    _seed(root, proposal=False)
    server = console.create_server(root, port=0, projects=[ProjectRegistration("proj", "Project", root)],
                                   manage_registry=False)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        status, body = _http(server, "GET", "/api/goal?project_id=proj&intent_id=goal")
        assert status == 200
        assert body["instruction"]["shown"] is None and body["instruction"]["can_confirm"] is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_the_local_operator_confirms_and_the_panel_then_shows_it_as_confirmed(token_site):
    digest = imap.digest(_doc())
    status, body = _http(token_site, "POST", "/api/instruction/confirm",
                         _confirm_body(token_site.state.root, digest))
    assert status == 201, body
    assert body["changed"] is True and body["digest"] == digest
    assert len(_recorded(token_site.state.root)) == 1
    status, goal = _http(token_site, "GET", "/api/goal?project_id=proj&intent_id=goal")
    panel = goal["instruction"]
    assert panel["effective_digest"] == digest and panel["shown"]["status"] == "confirmed"
    assert panel["can_confirm"] is False


def test_confirming_again_records_nothing(token_site):
    digest = imap.digest(_doc())
    _http(token_site, "POST", "/api/instruction/confirm", _confirm_body(token_site.state.root, digest))
    status, body = _http(token_site, "POST", "/api/instruction/confirm",
                         _confirm_body(token_site.state.root, digest, key="confirm-2"))
    assert status == 201 and body["changed"] is False
    assert len(_recorded(token_site.state.root)) == 1


def test_a_digest_that_is_not_the_pending_proposal_is_refused(token_site):
    status, body = _http(token_site, "POST", "/api/instruction/confirm",
                         _confirm_body(token_site.state.root, "e" * 64))
    assert status == 409 and body["error"]["code"] == "instruction_not_pending"
    assert _recorded(token_site.state.root) == []


def test_a_stale_revision_is_refused(token_site):
    digest = imap.digest(_doc())
    status, body = _http(token_site, "POST", "/api/instruction/confirm",
                         _confirm_body(token_site.state.root, digest, revision="0" * 64))
    assert status == 409 and body["error"]["code"] == "stale_revision"
    assert _recorded(token_site.state.root) == []


def test_a_malformed_confirmation_is_a_bad_request(token_site):
    body = _confirm_body(token_site.state.root, imap.digest(_doc()))
    body["extra"] = 1
    status, reply = _http(token_site, "POST", "/api/instruction/confirm", body)
    assert status == 400 and reply["error"]["code"] == "invalid_instruction_confirm"
    status, reply = _http(token_site, "POST", "/api/instruction/confirm",
                          _confirm_body(token_site.state.root, "not-a-digest"))
    assert status == 400 and reply["error"]["code"] == "invalid_instruction_confirm"


def test_a_goal_linked_only_to_another_project_is_not_confirmable_here(token_site):
    root = token_site.state.projects[0].root
    status, body = _http(token_site, "POST", "/api/instruction/confirm", {
        "project_id": "proj", "intent_id": "elsewhere", "digest": imap.digest(_doc()),
        "expected_revision_hash": _revision(token_site.state.projects[1].root, "elsewhere"),
        "idempotency_key": "cross-1"})
    assert status == 404 and body["error"]["code"] == "goal_not_found"
    assert _recorded(root) == []


# --------------------------------------------------------------------------- #
# sign-in mode: roles, CSRF, origin, read-only consoles and the audit line
# --------------------------------------------------------------------------- #
@pytest.fixture()
def idp():
    value = FakeIdp()
    yield value
    value.close()


@pytest.fixture()
def site(tmp_path, idp, monkeypatch):
    server, thread = _site(tmp_path, idp, monkeypatch)
    _propose(server.state.root)
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def _digest_body(server, key="sign-1"):
    return _confirm_body(server.state.root, imap.digest(_doc()), key=key)


def test_a_viewer_cannot_confirm_and_nothing_is_recorded(site, idp):
    cookies = _signed(site, idp, role="viewer")
    status, _, body, _ = _post_json(site, "/api/instruction/confirm", cookies, _digest_body(site))
    assert status == 403 and json.loads(body)["error"]["code"] == "forbidden"
    assert _recorded(site.state.root) == []


def test_a_viewer_still_reads_the_panel_but_has_no_confirm_button(site, idp):
    cookies = _signed(site, idp, role="viewer")
    status, _, body, _ = request(site, "GET", "/api/goal?project_id=proj&intent_id=goal", cookies=cookies)
    assert status == 200
    panel = json.loads(body)["instruction"]
    assert panel["shown"]["digest"] == imap.digest(_doc()) and panel["can_confirm"] is False


def test_a_contributor_confirms_as_the_principal_and_the_audit_line_names_the_map(site, idp):
    cookies = _signed(site, idp, role="contributor")
    digest = imap.digest(_doc())
    status, _, body, _ = _post_json(site, "/api/instruction/confirm", cookies, _digest_body(site))
    assert status == 201, body
    assert json.loads(body)["changed"] is True
    (record,) = _recorded(site.state.root)
    assert record.actor == f"oidc:user-1@{idp.issuer}"
    audit = [json.loads(line) for line in
             (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()]
    entry = next(row for row in audit if row["route"] == "/api/instruction/confirm")
    assert entry["status"] == 201 and entry["project_id"] == "proj"
    assert entry["intent_id"] == "goal" and entry["instruction_digest"] == digest
    assert entry["outcome"] == "recorded"


def test_a_repeat_confirmation_is_audited_as_a_duplicate(site, idp):
    cookies = _signed(site, idp, role="contributor")
    _post_json(site, "/api/instruction/confirm", cookies, _digest_body(site, key="sign-1"))
    status, _, body, _ = _post_json(site, "/api/instruction/confirm", cookies, _digest_body(site, key="sign-2"))
    assert status == 201 and json.loads(body)["changed"] is False
    audit = [json.loads(line) for line in
             (site.state.root / ".ozagia" / "access" / "audit.jsonl").read_text().splitlines()]
    outcomes = [row["outcome"] for row in audit if row["route"] == "/api/instruction/confirm"]
    assert outcomes == ["recorded", "duplicate"]


def test_confirmation_needs_the_session_csrf_token(site, idp):
    cookies = _signed(site, idp, role="contributor")
    status, _, body, _ = _post_json(site, "/api/instruction/confirm", cookies, _digest_body(site), csrf="")
    assert status == 403 and json.loads(body)["error"]["code"] == "csrf_failed"
    assert _recorded(site.state.root) == []


def test_confirmation_needs_the_public_origin(site, idp):
    cookies = _signed(site, idp, role="contributor")
    status, _, body, _ = _post_json(site, "/api/instruction/confirm", cookies, _digest_body(site),
                                    origin="http://evil.example")
    assert status == 403 and json.loads(body)["error"]["code"] == "cross_origin_write"
    assert _recorded(site.state.root) == []


def test_a_signed_out_request_is_refused(site):
    status, _, body, _ = request(site, "POST", "/api/instruction/confirm", body=_digest_body(site),
                                 headers={"Origin": "http://127.0.0.1:9"})
    assert status == 401 and json.loads(body)["error"]["code"] == "signin_required"


def test_a_read_only_console_refuses_confirmation_even_when_signed_in(tmp_path, idp, monkeypatch):
    server, thread = _site(tmp_path, idp, monkeypatch, allow_remote_writes=False)
    root = server.state.root
    _propose(root)
    try:
        cookies = _signed(server, idp, role="contributor")
        status, _, body, _ = _post_json(server, "/api/instruction/confirm", cookies, _digest_body(server))
        assert status == 403 and json.loads(body)["error"]["code"] == "remote_write_disabled"
        assert _recorded(root) == []
        status, _, body, _ = request(server, "GET", "/api/goal?project_id=proj&intent_id=goal", cookies=cookies)
        assert json.loads(body)["instruction"]["can_confirm"] is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_the_contributor_panel_offers_confirmation(site, idp):
    cookies = _signed(site, idp, role="contributor")
    status, _, body, _ = request(site, "GET", "/api/goal?project_id=proj&intent_id=goal", cookies=cookies)
    panel = json.loads(body)["instruction"]
    assert status == 200 and panel["can_confirm"] is True and panel["shown"]["status"] == "proposal"
