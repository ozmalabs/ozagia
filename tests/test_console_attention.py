"""The console's attention routes: GET the inbox, POST personal snoozes."""
from __future__ import annotations

import http.client
import json
import threading
from dataclasses import replace

import pytest

from ozagia import console
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.project_workspace import ProjectRegistration


@pytest.fixture()
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Ship it", intent_id="goal", idempotency_key="s")
    store.link_project("goal", "proj", primary=True, idempotency_key="l")
    store.add_work("goal", "Build", work_id="w1", idempotency_key="w")
    store.start_attempt("goal", "w1", attempt_id="a1", idempotency_key="go")
    store.finish_attempt("goal", "a1", "failed", idempotency_key="fail")
    value = console.create_server(root, port=0, projects=[
        ProjectRegistration("proj", "Project", root)], manage_registry=False)
    thread = threading.Thread(target=value.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield value
    value.shutdown()
    value.server_close()
    thread.join(timeout=3)


def _request(server, method, path, body=None, *, token=True, origin=True):
    host = f"{server.server_address[0]}:{server.server_port}"
    headers = {"Connection": "close"}
    if token:
        headers["Cookie"] = f"{console.COOKIE_NAME}={server.state.token}"
    raw = None
    if body is not None:
        raw = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = f"http://{host}"
    connection = http.client.HTTPConnection(*server.server_address[:2], timeout=5)
    try:
        connection.request(method, path, body=raw, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b"null")
    finally:
        connection.close()


def test_inbox_lists_failed_work_and_needs_the_token(server):
    assert _request(server, "GET", "/api/attention", token=False)[0] == 401
    status, payload = _request(server, "GET", "/api/attention")
    assert status == 200
    assert payload["schema"] == "ozagia.attention.v1" and payload["personal"] is True
    [item] = payload["items"]
    assert item["kind"] == "failed" and item["project_name"] == "Project"
    assert payload["count"] == 1
    assert not (server.state.root / ".ozagia" / "attention").exists(), "GET must not write"


def test_snooze_defers_and_unsnooze_restores(server):
    _, payload = _request(server, "GET", "/api/attention")
    occurrence = payload["items"][0]["members"][0]["occurrence"]
    until = payload["generated_at"] + 3_600_000
    status, result = _request(server, "POST", "/api/attention/snooze",
                              {"occurrences": [occurrence], "until": until})
    assert status == 201 and result["until"] == until
    _, payload = _request(server, "GET", "/api/attention")
    assert payload["count"] == 0 and payload["snoozed"][0]["members"][0]["occurrence"] == occurrence
    _request(server, "POST", "/api/attention/snooze", {"occurrences": [occurrence], "until": None})
    assert _request(server, "GET", "/api/attention")[1]["count"] == 1


def test_presented_records_a_presentation_id(server):
    _, payload = _request(server, "GET", "/api/attention")
    occurrence = payload["items"][0]["members"][0]["occurrence"]
    status, result = _request(server, "POST", "/api/attention/presented",
                              {"occurrence": occurrence, "surface": "notification"})
    assert status == 201 and result["presentation"].startswith("p-")
    _, payload = _request(server, "GET", "/api/attention")
    assert payload["items"][0]["members"][0]["presented"][0]["presentation"] == result["presentation"]


@pytest.mark.parametrize("body,status", [
    ({"occurrences": ["bad id"], "until": None}, 400),
    ({"occurrences": ["failed:goal:w1:a1"]}, 400),
    ({"occurrences": ["failed:goal:w1:a1"], "until": 1}, 400),
])
def test_invalid_snoozes_are_refused(server, body, status):
    assert _request(server, "POST", "/api/attention/snooze", body)[0] == status


def test_writes_need_the_token_and_the_same_origin(server):
    body = {"occurrences": ["failed:goal:w1:a1"], "until": None}
    assert _request(server, "POST", "/api/attention/snooze", body, token=False)[0] == 401
    assert _request(server, "POST", "/api/attention/snooze", body, origin=False)[0] == 403


def test_remote_or_read_only_consoles_have_no_personal_state(server):
    assert console._attention_log(replace(server.state, remote=True)) is None
    assert console._attention_log(replace(server.state, public_read_only=True)) is None
    payload = console._attention_payload(replace(server.state, public_read_only=True))
    assert payload["personal"] is False and payload["count"] == 1
