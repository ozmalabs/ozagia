"""Instruction maps in a goal's journal: set, confirm, idempotency, the revision fence, the content
store, and how bindings follow the confirmed map."""
from __future__ import annotations

import json
import os
import stat

import pytest

from ozagia.core import agent_bridge, gate_policy
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import records as R

GOAL = "goal"


def _map(goal="Make the retry loop give up after five attempts.", **extra):
    doc = {
        "schema": imap.SCHEMA, "id": "retry-fix", "goal": goal,
        "scope": {"write": ["src/retry.py"], "read_only": [], "forbidden": ["src/ozagia/core/**"]},
        "invariants": [{"id": "i1", "text": "Fail closed on unknown errors"}],
        "decisions": [{"id": "d1", "text": "Keep the five-attempt limit", "by": "matt",
                       "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "retry gives up after five attempts",
                        "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_retry.py"}],
        "questions": [], "rationale": {},
    }
    doc.update(extra)
    return doc


@pytest.fixture()
def store(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    value = OutcomeStore(root, actor="tester")
    value.submit_intent("Ship the retry fix", intent_id=GOAL, idempotency_key="goal-1")
    return value


def _revision(store):
    return store.read_snapshot().intent(GOAL).revision_hash


def _events(store):
    return [r for r in store.read_snapshot().records
            if r.event == R.EVENT_APPENDED and (r.payload or {}).get("kind", "").startswith("instruction.")]


def _propose(store, doc=None, key="p-1", actor="compiler"):
    return istore.set_map(store, GOAL, doc or _map(), mode=istore.PROPOSAL,
                          expected_revision_hash=_revision(store), idempotency_key=key, actor=actor)


def _confirm(store, digest, key="c-1", actor="owner", revision=None):
    return istore.confirm(store, GOAL, digest=digest,
                          expected_revision_hash=revision or _revision(store),
                          idempotency_key=key, actor=actor)


# --------------------------------------------------------------------------- #
# set, then confirm
# --------------------------------------------------------------------------- #
def test_a_proposal_is_journaled_and_is_not_in_effect_until_confirmed(store):
    result = _propose(store)
    assert result["changed"] is True and result["digest"] == imap.digest(_map())
    (event,) = _events(store)
    assert event.payload["kind"] == "instruction.map_set"
    assert event.payload["data"] == {"revision_hash": _revision(store), "digest": result["digest"],
                                     "mode": "proposal"}
    current = istore.status(store, GOAL)
    assert current.pending.digest == result["digest"] and current.confirmed is None
    assert istore.effective_digest(store, GOAL) is None
    assert istore.requirements_for_run(store, GOAL) is None


def test_confirming_records_the_digest_and_the_actor_and_makes_the_map_effective(store):
    digest = _propose(store)["digest"]
    result = _confirm(store, digest, actor="owner-1")
    assert result["changed"] is True and result["actor"] == "owner-1"
    (_, confirmed) = _events(store)
    assert confirmed.payload["kind"] == "instruction.map_confirmed"
    assert confirmed.payload["data"] == {"revision_hash": _revision(store), "digest": digest}
    assert confirmed.actor == "owner-1"
    status = istore.status(store, GOAL)
    assert status.effective_digest == digest and status.pending is None
    assert status.confirmed.actor == "owner-1"
    text, run_digest = istore.requirements_for_run(store, GOAL)
    assert run_digest == digest and text.startswith("Goal: Make the retry loop")


def test_confirming_again_is_idempotent_with_the_same_or_a_new_key(store):
    digest = _propose(store)["digest"]
    first = _confirm(store, digest, key="c-1")
    again = _confirm(store, digest, key="c-1")
    other_key = _confirm(store, digest, key="c-2", actor="someone-else")
    assert first["changed"] is True
    assert again["changed"] is False and again["duplicate"] is True
    assert other_key["changed"] is False
    assert len(_events(store)) == 2  # one set, one confirmation


def test_setting_the_same_proposal_twice_records_nothing_new(store):
    _propose(store, key="p-1")
    assert _propose(store, key="p-2")["changed"] is False
    assert len(_events(store)) == 1


def test_a_different_request_under_a_used_key_is_refused(store):
    _propose(store, key="same-key")
    with pytest.raises(istore.InstructionError) as info:
        _propose(store, doc=_map(goal="A different goal."), key="same-key")
    assert info.value.code == "idempotency_conflict" and info.value.status == 409


def test_only_the_pending_proposal_can_be_confirmed(store):
    _propose(store, doc=_map(goal="Old proposal."), key="p-old")
    newer = _propose(store, doc=_map(goal="New proposal."), key="p-new")["digest"]
    stale = imap.digest(_map(goal="Old proposal."))
    with pytest.raises(istore.InstructionError) as info:
        _confirm(store, stale)
    assert info.value.code == "instruction_not_pending"
    assert _confirm(store, newer)["changed"] is True


def test_a_newer_proposal_does_not_replace_the_confirmed_map_for_runs(store):
    confirmed = _propose(store, doc=_map(goal="Confirmed one."), key="p-1")["digest"]
    _confirm(store, confirmed)
    proposal = _propose(store, doc=_map(goal="Newer proposal."), key="p-2")["digest"]
    status = istore.status(store, GOAL)
    assert status.effective_digest == confirmed and status.pending.digest == proposal
    assert "Confirmed one." in istore.requirements_for_run(store, GOAL)[0]


def test_a_confirmed_set_takes_effect_at_once(store):
    doc = _map()
    result = istore.set_map(store, GOAL, doc, mode=istore.CONFIRMED, expected_revision_hash=_revision(store),
                            idempotency_key="owner-set", actor="owner")
    assert istore.effective_digest(store, GOAL) == result["digest"]
    assert istore.status(store, GOAL).confirmed.mode == "confirmed"


def test_a_proposal_with_an_unnamed_check_can_be_recorded_but_not_confirmed(store):
    doc = _map(acceptance=[{"id": "a1", "criterion": "it works", "verified_by": []}],
               decisions=[])
    digest = _propose(store, doc=doc)["digest"]
    with pytest.raises(istore.InstructionError) as info:
        _confirm(store, digest)
    assert info.value.code == "incomplete_instruction_map" and "a1" in str(info.value)
    with pytest.raises(istore.InstructionError) as strict:
        istore.set_map(store, GOAL, doc, mode=istore.CONFIRMED, expected_revision_hash=_revision(store),
                       idempotency_key="owner", actor="owner")
    assert strict.value.code == "invalid_instruction_map"


def test_an_invalid_map_is_refused_before_anything_is_written(store):
    with pytest.raises(istore.InstructionError) as info:
        _propose(store, doc={"schema": "nope"})
    assert info.value.code == "invalid_instruction_map"
    assert _events(store) == [] and not istore.content_dir(store).exists()


def test_an_unknown_mode_and_an_unknown_goal_are_refused(store):
    with pytest.raises(istore.InstructionError, match="mode must be one of"):
        istore.set_map(store, GOAL, _map(), mode="draft", expected_revision_hash=_revision(store),
                       idempotency_key="k", actor="a")
    with pytest.raises(istore.InstructionError) as info:
        istore.set_map(store, "missing", _map(), mode=istore.PROPOSAL, expected_revision_hash="0" * 64,
                       idempotency_key="k", actor="a")
    assert info.value.code == "goal_not_found" and info.value.status == 404


def test_a_malformed_digest_is_refused_before_any_read(store):
    with pytest.raises(istore.InstructionError) as info:
        _confirm(store, "../../etc/passwd")
    assert info.value.code == "invalid_digest" and info.value.status == 400


# --------------------------------------------------------------------------- #
# revision fence and revision scope
# --------------------------------------------------------------------------- #
def test_a_stale_revision_is_refused_for_set_and_confirm(store):
    digest = _propose(store)["digest"]
    old = _revision(store)
    store.revise_intent(GOAL, "Ship the retry fix, with jitter", expected_revision=1,
                        idempotency_key="rev-1")
    with pytest.raises(istore.InstructionError) as info:
        _confirm(store, digest, revision=old)
    assert info.value.code == "stale_revision" and info.value.status == 409
    with pytest.raises(istore.InstructionError) as info:
        istore.set_map(store, GOAL, _map(), mode=istore.PROPOSAL, expected_revision_hash=old,
                       idempotency_key="p-stale", actor="a")
    assert info.value.code == "stale_revision"


def test_a_revised_goal_has_no_map_until_one_is_set_for_the_new_revision(store):
    digest = _propose(store)["digest"]
    _confirm(store, digest)
    assert istore.effective_digest(store, GOAL) == digest
    store.revise_intent(GOAL, "Ship the retry fix, with jitter", expected_revision=1, idempotency_key="rev-2")
    status = istore.status(store, GOAL)
    assert status.effective_digest is None and status.confirmed is None and status.pending is None
    assert istore.requirements_for_run(store, GOAL) is None


def test_an_event_for_another_revision_is_ignored_on_replay(store):
    digest = _propose(store)["digest"]
    old = _revision(store)
    store.revise_intent(GOAL, "Ship it again", expected_revision=1, idempotency_key="rev-3")
    new = _revision(store)
    records = store.read_snapshot().records
    confirmed, pending = istore.replay(records, new)
    assert confirmed is None and pending is None
    confirmed, pending = istore.replay(records, old)
    assert pending.digest == digest


def test_a_confirmation_naming_no_pending_proposal_changes_nothing_on_replay(store):
    digest = _propose(store)["digest"]
    revision = _revision(store)
    raw = store.append_event(GOAL, istore.CONFIRMED_KIND, {"revision_hash": revision, "digest": "f" * 64},
                             actor="rogue", idempotency_key="rogue-1")
    assert raw["seq"] > 0
    confirmed, pending = istore.replay(store.read_snapshot().records, revision)
    assert confirmed is None and pending.digest == digest


def test_status_of_a_goal_that_does_not_exist_is_a_not_found(store):
    from ozagia.core.outcomes.errors import OutcomeNotFoundError

    with pytest.raises(OutcomeNotFoundError):
        istore.status(store, "missing")


# --------------------------------------------------------------------------- #
# content store
# --------------------------------------------------------------------------- #
def test_the_content_store_is_private_and_atomic(store):
    digest = _propose(store)["digest"]
    directory = istore.content_dir(store)
    assert directory == store.directory / "instruction_maps"
    assert stat.S_IMODE(os.stat(directory).st_mode) == 0o700
    path = directory / f"{digest}.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert json.loads(path.read_text()) == _map()
    assert not [p for p in directory.iterdir() if p.name.startswith(".tmp-")]


def test_writing_the_same_map_again_keeps_the_stored_file(store):
    digest = _propose(store)["digest"]
    path = istore.content_dir(store) / f"{digest}.json"
    before = path.stat().st_mtime_ns
    assert istore.write_map(istore.content_dir(store), _map()) == digest
    assert path.stat().st_mtime_ns == before


def test_the_content_store_refuses_an_oversized_file(store):
    digest = _propose(store)["digest"]
    path = istore.content_dir(store) / f"{digest}.json"
    path.write_bytes(b"[" + b" " * imap.MAX_MAP_BYTES + b"]")
    with pytest.raises(istore.InstructionError) as info:
        istore.read_map(store, digest)
    assert info.value.code == "instruction_content_invalid" and info.value.status == 503


def test_the_content_store_refuses_a_file_that_no_longer_matches_its_digest(store):
    digest = _propose(store)["digest"]
    path = istore.content_dir(store) / f"{digest}.json"
    tampered = _map(goal="Something else entirely.")
    path.write_text(json.dumps(tampered))
    with pytest.raises(istore.InstructionError, match="does not match its digest"):
        istore.read_map(store, digest)
    with pytest.raises(istore.InstructionError):
        _confirm(store, digest)


def test_a_symlink_in_the_content_store_is_refused(store):
    digest = _propose(store)["digest"]
    directory = istore.content_dir(store)
    real = directory / "elsewhere.json"
    real.write_text(json.dumps(_map()))
    path = directory / f"{digest}.json"
    path.unlink()
    path.symlink_to(real)
    with pytest.raises(istore.InstructionError) as info:
        istore.read_map(store, digest)
    assert info.value.code == "instruction_content_invalid"


def test_a_missing_content_file_is_reported_not_guessed(store):
    digest = _propose(store)["digest"]
    (istore.content_dir(store) / f"{digest}.json").unlink()
    with pytest.raises(istore.InstructionError) as info:
        istore.read_map(store, digest)
    assert info.value.code == "instruction_content_missing"


def _sized(n: int) -> dict:
    """A proposal whose canonical form is exactly ``n`` bytes."""
    doc = _map(questions=[{"id": "q1", "text": "x"}])
    base = len(imap.canonical(doc).encode("utf-8"))
    doc["questions"][0]["text"] = "x" * (1 + n - base)
    assert len(imap.canonical(doc).encode("utf-8")) == n
    return doc


def test_a_map_at_the_size_limit_is_accepted_and_one_byte_more_is_not(store):
    assert imap.validate(_sized(imap.MAX_MAP_BYTES), "proposal") == []
    assert any("limit is" in e for e in imap.validate(_sized(imap.MAX_MAP_BYTES + 1), "proposal"))
    digest = _propose(store, doc=_sized(imap.MAX_MAP_BYTES))["digest"]
    assert (istore.content_dir(store) / f"{digest}.json").stat().st_size == imap.MAX_MAP_BYTES


# --------------------------------------------------------------------------- #
# bindings follow the confirmed map
# --------------------------------------------------------------------------- #
def test_a_gate_binding_without_a_map_is_unchanged():
    payload = {"action_digest": "a" * 64, "target": "file:x", "expected_base": "b", "policy_version": "p1"}
    binding = gate_policy.decision_binding("r" * 64, payload, "proj", GOAL, "g1", "approved", "v9")
    assert "instruction_digest" not in binding
    assert binding == {"project_id": "proj", "intent_id": GOAL, "gate_id": "g1", "revision_hash": "r" * 64,
                       "action_digest": "a" * 64, "target": "file:x", "expected_base": "b",
                       "gate_policy_version": "p1", "decision": "approved", "assurance_policy_version": "v9"}


def test_a_gate_binding_changes_when_the_confirmed_map_changes(store):
    payload = {"action_digest": "a" * 64, "target": "file:x", "expected_base": "b", "policy_version": "p1"}
    rev = _revision(store)
    none = gate_policy.digest(gate_policy.decision_binding(rev, payload, "proj", GOAL, "g1", "approved", "v9"))
    first = _confirm(store, _propose(store, key="p-a")["digest"], key="c-a")
    d1 = istore.effective_digest(store, GOAL)
    with_one = gate_policy.digest(gate_policy.decision_binding(
        rev, payload, "proj", GOAL, "g1", "approved", "v9", instruction_digest=d1))
    d2_text = _map(goal="A second map for the same goal.")
    _propose(store, doc=d2_text, key="p-b")
    _confirm(store, imap.digest(d2_text), key="c-b")
    d2 = istore.effective_digest(store, GOAL)
    with_two = gate_policy.digest(gate_policy.decision_binding(
        rev, payload, "proj", GOAL, "g1", "approved", "v9", instruction_digest=d2))
    assert first["changed"] and d1 != d2
    assert len({none, with_one, with_two}) == 3


def test_a_run_binding_without_a_map_is_unchanged_and_with_a_map_is_not():
    old = agent_bridge.run_binding("proj", None, "t" * 64, 1800, "p1")
    assert old == {"kind": "run_start", "purpose": "start", "project_id": "proj", "session": "new",
                   "request_sha256": "t" * 64, "timeout_seconds": 1800, "runs_policy_version": "p1"}
    with_map = agent_bridge.run_binding("proj", None, "t" * 64, 1800, "p1", instruction_digest="d" * 64)
    assert with_map["instruction_digest"] == "d" * 64
    assert gate_policy.digest(old) != gate_policy.digest(with_map)


def test_the_confirmed_map_digest_is_the_digest_a_run_is_bound_to(store):
    digest = _propose(store)["digest"]
    _confirm(store, digest)
    assert istore.effective_digest(store, GOAL) == digest
    assert istore.status(store, GOAL).public()["effective_digest"] == digest
