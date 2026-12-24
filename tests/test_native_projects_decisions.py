"""Disposable N2 owner probes. Only the existing console accepts commands."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
from threading import Barrier

import pytest

import test_console_oidc as host
from test_console_oidc import idp as idp, site as site
from ozagia.core import access, intent_settings, settings
from ozagia.core.outcomes import OutcomeStore

RECORD = "/api/decision/record"


def test_reviewed_settings_survive_reader_restart_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv("OZAGIA_USER_CONFIG", str(tmp_path / "user.toml"))
    root = tmp_path / "repo"
    root.mkdir()
    path = settings.repo_config_path(root)
    path.parent.mkdir()
    path.write_text("[ui]\ntheme = 'auto'\n")
    proposal = intent_settings.propose(root, {"ui.theme": "dark"})
    reviewed = intent_settings.review(proposal, reviewed_diff=proposal.diff,
                                      base_digest=proposal.base_digest)
    applied = intent_settings.apply(reviewed)

    def fresh_theme():
        code = ("import sys; from pathlib import Path; from ozagia.core import settings; "
                "print(settings.get(Path(sys.argv[1]), 'ui.theme')['value'])")
        return subprocess.check_output([sys.executable, "-c", code, root],
                                       timeout=10, text=True).strip()

    assert fresh_theme() == "dark"
    assert intent_settings.rollback(applied)["restored"]
    assert fresh_theme() == "auto"


@pytest.mark.parametrize("subjects", [
    ("first", "first"),
    ("first", "second"),
])
def test_two_clients_race_one_gate(site, idp, monkeypatch, subjects):
    gate = host._gate(site)
    clients = []
    for subject in subjects:
        cookies = host._signed(site, idp, subject=subject)
        body = host._decision_body(site, cookies, gate, key=subject)
        clients.append((cookies, body, host._csrf(site, cookies)))
    store = OutcomeStore(site.state.root)
    before = store.materialize().cursor
    start = Barrier(2, timeout=5)
    pending = Barrier(2, timeout=5)
    append = OutcomeStore.record_decision

    def simultaneous_append(self, *args, **kwargs):
        pending.wait()  # Both requests have observed the pending gate.
        return append(self, *args, **kwargs)

    monkeypatch.setattr(OutcomeStore, "record_decision", simultaneous_append)

    def submit(client):
        cookies, body, csrf = client
        start.wait()
        return host._post_json(site, RECORD, cookies, body, csrf=csrf)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, clients))
    state = store.materialize()
    assert state.cursor == before + 1 and len(state.decisions) == 1 and not state.attempts
    record = state.records[-1]
    assert next(iter(state.decisions.values())).record_id == record.record_id
    assert record.actor == f"oidc:{record.idempotency_key}@{idp.issuer}"
    statuses = sorted(response[0] for response in responses)
    assert statuses == ([201, 201] if subjects[0] == subjects[1] else [201, 409])
    receipts = [host._json(r) for r in responses if r[0] == 201]
    assert sum(not r["duplicate"] for r in receipts) == 1
    assert {r["record_id"] for r in receipts} == {record.record_id}


def test_discard_receipt_recover_in_new_process_without_retry(site, idp):
    cookies = host._signed(site, idp)
    gate = host._gate(site)
    body = host._decision_body(site, cookies, gate, key="lost-reply")
    host._post_json(site, RECORD, cookies, body)  # discard even the status
    store = OutcomeStore(site.state.root)
    before = store.journal.read_bytes()
    code = """
import json, sys
from ozagia.core.outcomes import OutcomeStore
state = OutcomeStore(sys.argv[1]).materialize()
record = state.idempotency[sys.argv[2]]
assert [d.record_id for d in state.decisions.values()] == [record.record_id] and not state.attempts
print(json.dumps(record.to_dict()))
"""
    result = json.loads(subprocess.check_output(
        [sys.executable, "-c", code, site.state.root, body["idempotency_key"]], timeout=10))
    assert result["actor"] == f"oidc:user-1@{idp.issuer}"
    assert result["intent_id"] == body["intent_id"]
    for key in ("gate_id", "decision", "revision_hash", "detail"):
        assert result["payload"][key] == body[key]
    assert store.journal.read_bytes() == before


@pytest.mark.parametrize("change", ["detail", "idempotency_key", "operator"])
def test_changed_request_is_not_an_exact_retry(site, idp, change):
    cookies = host._signed(site, idp)
    body = host._decision_body(site, cookies, host._gate(site))
    assert host._post_json(site, RECORD, cookies, body)[0] == 201
    store = OutcomeStore(site.state.root)
    before = store.journal.read_bytes()
    if change == "operator":
        cookies = host._signed(site, idp, subject="another")
    else:
        body[change] = "changed"
    response = host._post_json(site, RECORD, cookies, body)
    assert store.journal.read_bytes() == before
    assert response[0] == 409
    assert host._json(response)["error"]["code"] == "project_decision_conflict"


@pytest.mark.parametrize("change", ["revoked", "revision", "decision", "expired"])
def test_refuse_after_review(site, idp, monkeypatch, change):
    cookies = host._signed(site, idp)
    gate = host._gate(site)
    store = OutcomeStore(site.state.root)
    if change == "expired":
        host._set_policy(site, assurance="reauthenticate", decision="reauthenticate")
        digest = host._assurance(site, cookies, gate)["binding_digest"]
        cookies, _ = host._reauthenticate(site, idp, cookies, digest)
    body = host._decision_body(site, cookies, gate)
    csrf = host._csrf(site, cookies)
    if change == "revoked":
        access.revoke(site.state.root, idp.issuer, "user-1", "proj", actor="local-operator")
    elif change == "revision":
        store.revise_intent("goal", "Changed", reason="new scope", expected_revision=1)
    elif change == "decision":
        body["decision"] = "approved"
    else:
        monkeypatch.setattr(host.oidc_module, "REAUTH_TTL_S", -1)
    before = store.journal.read_bytes()
    response = host._post_json(site, RECORD, cookies, body, csrf=csrf)
    assert response[0] in ({403, 404} if change == "revoked" else
                           {403} if change == "expired" else {409})
    assert store.journal.read_bytes() == before
    assert not store.materialize().decisions
