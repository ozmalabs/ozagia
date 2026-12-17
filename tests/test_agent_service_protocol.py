"""Protocol 1 additions: status features, the list op, turn IDs and requested_by.

The real service on a temporary socket, with the scripted workflow from agent_harness.py.
Clients that send none of the new fields keep working.
"""

from __future__ import annotations

import time
import uuid

from agent_harness import wait_for
from ozagia.harness import agent_service as service_module
from ozagia.harness.terminal_catalog import save_record

ATTRIBUTION = "oidc:alice@https://idp.example/"


def _run_to_finish(service, reply):
    session = reply["session"]
    wait_for(lambda: service.turns.count(session) >= 1)
    service.turns.finish(session)
    service.wait_idle()
    return session


def test_status_reports_the_protocol_one_additions_and_the_protocol_is_still_one(service):
    reply = service.send("status")
    assert reply["ok"] is True and reply["protocol"] == 1
    assert set(reply["features"]) == {"list", "turn_id", "requested_by", "inference_binding"}


def test_a_submit_from_an_old_client_is_accepted_and_attributed_to_the_terminal(service):
    reply = service.send("submit", request="plain request")
    assert reply["ok"] is True and reply["state"] == "running"
    session = _run_to_finish(service, reply)
    assert service.turns.actors == [(session, "local-terminal-operator")]


def test_submit_returns_a_turn_id_and_records_it_and_the_requester_on_the_turn(service):
    reply = service.send("submit", request="first", requested_by=ATTRIBUTION)
    assert reply["ok"] is True and len(reply["turn_id"]) == 32
    session = _run_to_finish(service, reply)
    record = service.send("session", session=session)
    assert [(turn["turn_id"], turn["requested_by"]) for turn in record["turns"]] == [
        (reply["turn_id"], ATTRIBUTION)]
    assert record["turn_count"] == 1
    assert service.turns.actors == [(session, ATTRIBUTION)]


def test_a_supplied_turn_id_is_used_and_a_repeat_starts_nothing(service):
    turn = uuid.uuid4().hex
    first = service.send("submit", request="first", turn_id=turn)
    assert first["turn_id"] == turn
    session = first["session"]
    wait_for(lambda: service.turns.count(session) >= 1)
    # While the turn runs, the repeat is answered as a duplicate, not refused as busy.
    again = service.send("submit", session=session, request="first", turn_id=turn)
    assert again == {"ok": True, "session": session, "state": "running", "turn_id": turn, "duplicate": True}
    service.turns.finish(session)
    service.wait_idle()
    later = service.send("submit", session=session, request="first", turn_id=turn)
    assert later["ok"] is True and later["duplicate"] is True
    assert service.turns.count(session) == 1


def test_a_turn_id_is_only_a_duplicate_within_its_own_session(service):
    turn = uuid.uuid4().hex
    first = service.send("submit", request="first", turn_id=turn)
    _run_to_finish(service, first)
    other = service.send("submit", request="elsewhere", turn_id=turn)
    assert other["ok"] is True and "duplicate" not in other
    wait_for(lambda: service.turns.count(other["session"]) >= 1)
    service.turns.finish(other["session"])
    service.wait_idle()


def test_bad_turn_ids_and_attribution_are_refused_before_anything_starts(service):
    for extra, message in (({"turn_id": "not-a-turn"}, "Invalid turn ID"),
                           ({"requested_by": ""}, "requested_by must be"),
                           ({"requested_by": "a" * 201}, "requested_by must be")):
        reply = service.send("submit", request="x", **extra)
        assert reply["ok"] is False and message in reply["error"]
    assert service.turns.count() == 0


def test_list_is_newest_first_bounded_and_says_state_updated_time_turns_and_title(service, monkeypatch):
    monkeypatch.setattr(service_module, "LIST_LIMIT", 2)
    sessions = []
    for text in ("one", "two", "three"):
        session = _run_to_finish(service, service.send("submit", request=text))
        sessions.append(session)
        time.sleep(0.01)  # distinct modification times
    listing = service.send("list")
    assert listing["ok"] is True and listing["truncated"] is True
    assert [row["session"] for row in listing["sessions"]] == [sessions[2], sessions[1]]
    newest = listing["sessions"][0]
    assert newest["state"] == "finished" and newest["turns"] == 1 and newest["title"] == "three"
    assert isinstance(newest["updated_at"], int) and newest["updated_at"] > 0


def test_list_reports_a_run_left_running_by_a_dead_turn_as_interrupted_and_skips_other_workspaces(service):
    session = uuid.uuid4().hex
    save_record(service.record_path(session), {"session": session, "root": str(service.root), "state": "running",
                                               "messages": [["You", "orphaned"]]})
    foreign = uuid.uuid4().hex
    save_record(service.record_path(foreign), {"session": foreign, "root": "/elsewhere", "state": "finished",
                                               "messages": []})
    rows = {row["session"]: row for row in service.send("list")["sessions"]}
    assert rows[session]["state"] == "interrupted" and rows[session]["title"] == "orphaned"
    assert foreign not in rows


def test_list_is_empty_before_any_run(service):
    assert service.send("list") == {"ok": True, "sessions": [], "truncated": False}
