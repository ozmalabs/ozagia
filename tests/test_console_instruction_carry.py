"""The goal page's carry-forward and checks through the console: the revise route records the carry,
the panel offers a carry it did not record, a confirmation takes it in one call, and a blocked map is
refused with its findings shown."""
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

GOAL = "goal"
OUTCOME = "Reject duplicate keys in the parser."


def _doc(goal=OUTCOME):
    return {
        "schema": imap.SCHEMA, "id": "parser-fix", "goal": goal,
        "scope": {"write": ["src/parser.py"], "read_only": [], "forbidden": []},
        "invariants": [{"id": "i1", "text": "Never silently drop a key"}],
        "decisions": [], "acceptance": [{"id": "a1", "criterion": "duplicates are rejected",
                                         "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_parser.py"}],
        "questions": [], "rationale": {},
    }


def _seed(root):
    store = OutcomeStore(root, actor="tester")
    store.submit_intent(OUTCOME, intent_id=GOAL, idempotency_key="goal-create")
    store.link_project(GOAL, "proj", primary=True, idempotency_key="goal-link")
    revision = store.read_snapshot().intent(GOAL).revision_hash
    istore.set_map(store, GOAL, _doc(), mode=istore.CONFIRMED, expected_revision_hash=revision,
                   idempotency_key="seed-confirmed", actor="owner")
    return store


@pytest.fixture()
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})
    root = tmp_path / "repo"
    root.mkdir()
    _seed(root)
    server = console.create_server(root, port=0, projects=[ProjectRegistration("proj", "Project", root)],
                                   manage_registry=False)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server, root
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


def _panel(server):
    status, body = _http(server, "GET", "/api/goal?project_id=proj&intent_id=goal")
    assert status == 200
    return body["instruction"]


def _revise(server, root, outcome, key="revise-1"):
    revision = OutcomeStore(root).read_snapshot().intent(GOAL).revision
    return _http(server, "POST", "/api/intent/revise", {
        "project_id": "proj", "intent_id": GOAL, "expected_revision": revision,
        "requested_outcome": outcome, "criteria": [], "reason": "steered", "idempotency_key": key})


def _instruction_events(root):
    return [r for r in OutcomeStore(root).read_snapshot().records
            if r.event == "event.appended" and (r.payload or {}).get("kind", "").startswith("instruction.")]


def test_a_revision_made_on_the_site_records_the_carried_proposal(site):
    server, root = site
    status, _ = _revise(server, root, "Reject duplicate keys, and say which ones.")
    assert status == 201
    panel = _panel(server)
    assert panel["carry"]["recorded"] is True
    assert panel["shown"]["status"] == "proposal" and panel["effective_digest"] is None
    assert panel["shown"]["digest"] == imap.digest(_doc())
    assert panel["shown"]["by"] == "local-console-operator"  # the site records its operator as the actor
    assert any("requested outcome changed" in change for change in panel["carry"]["changes"])
    assert panel["can_confirm"] is True


def test_the_panel_offers_a_revision_made_elsewhere_without_recording_it(site):
    server, root = site
    store = OutcomeStore(root, actor="elsewhere")
    store.revise_intent(GOAL, "Reject duplicate keys in every format.", criteria=[], reason="steered",
                        idempotency_key="elsewhere-1", actor="elsewhere")
    before = len(_instruction_events(root))
    panel = _panel(server)
    assert panel["shown"]["status"] == "carried" and panel["shown"]["by"] is None
    assert panel["carry"]["recorded"] is False and panel["can_confirm"] is True
    assert panel["carry"]["source_revision"] == 1
    assert len(_instruction_events(root)) == before  # reading the panel journals nothing


def test_one_confirm_takes_a_carried_map_from_the_earlier_revision_to_confirmed(site):
    server, root = site
    OutcomeStore(root, actor="elsewhere").revise_intent(
        GOAL, "Reject duplicate keys in every format.", criteria=[], reason="steered",
        idempotency_key="elsewhere-1", actor="elsewhere")
    panel = _panel(server)
    status, body = _http(server, "POST", "/api/instruction/confirm", {
        "project_id": "proj", "intent_id": GOAL, "digest": panel["shown"]["digest"],
        "expected_revision_hash": panel["revision_hash"], "idempotency_key": "confirm-carry-1"})
    assert status == 201 and body["changed"] is True
    after = _panel(server)
    assert after["effective_digest"] == imap.digest(_doc()) and after["carry"] is None
    assert after["shown"]["status"] == "confirmed"


def test_a_map_with_a_block_cannot_be_confirmed_and_the_panel_shows_why(site):
    server, root = site
    store = OutcomeStore(root, actor="tester")
    doc = _doc()
    doc["scope"]["write"] = ["src/parser.py", "docs/private/x.md"]
    doc["scope"]["forbidden"] = ["docs/private/*"]
    revision = store.read_snapshot().intent(GOAL).revision_hash
    istore.set_map(store, GOAL, doc, mode=istore.PROPOSAL, expected_revision_hash=revision,
                   idempotency_key="blocked-proposal", actor="compiler")
    panel = _panel(server)
    findings = panel["shown"]["findings"]
    assert [item["code"] for item in findings] == ["scope_conflict"]
    assert findings[0]["severity"] == "block" and panel["can_confirm"] is False
    status, body = _http(server, "POST", "/api/instruction/confirm", {
        "project_id": "proj", "intent_id": GOAL, "digest": imap.digest(doc),
        "expected_revision_hash": revision, "idempotency_key": "confirm-blocked-1"})
    assert status == 409 and body["error"]["code"] == "dispatch_blocked"
    assert "docs/private/x.md" in body["error"]["message"]
    assert istore.effective_digest(OutcomeStore(root), GOAL) == imap.digest(_doc())  # unchanged


def test_a_warning_is_shown_and_does_not_stop_the_confirmation(site):
    server, root = site
    store = OutcomeStore(root, actor="tester")
    doc = _doc()
    doc["checks"] = []
    doc["acceptance"][0]["verified_by"] = ["tests/test_parser.py"]
    revision = store.read_snapshot().intent(GOAL).revision_hash
    istore.set_map(store, GOAL, doc, mode=istore.PROPOSAL, expected_revision_hash=revision,
                   idempotency_key="warn-proposal", actor="compiler")
    panel = _panel(server)
    assert [(item["code"], item["severity"]) for item in panel["shown"]["findings"]] == [("no_checks", "warn")]
    assert panel["can_confirm"] is True


def test_the_gate_state_names_the_carried_map_without_binding_to_it():
    from ozagia.console import _gate_instruction

    class Status:
        confirmed = None
        effective_digest = None
        carry = type("Carry", (), {"digest": "a" * 64})()

    assert _gate_instruction(Status) == {"state": "carried", "digest": None, "carried_digest": "a" * 64}
    Status.carry = None
    assert _gate_instruction(Status) == {"state": "none", "digest": None, "carried_digest": None}
