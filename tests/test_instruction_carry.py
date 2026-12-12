"""Carry-forward of a goal's confirmed map to a revision, and the checks that refuse a blocked map.

Covers: the proposal recorded on revision, the lazy offer for a revision made elsewhere, the one-step
confirm, the text and bindings while unconfirmed, the changes the panel shows, and refusals before
anything is journaled.
"""
from __future__ import annotations

import pytest

from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import records as R

GOAL = "goal-carry"
BASE_OUTCOME = "Make the retry loop give up after five attempts."


def _map(goal=BASE_OUTCOME, **changes):
    doc = {
        "schema": imap.SCHEMA, "id": "retry-fix", "goal": goal,
        "scope": {"write": ["src/retry.py"], "read_only": [], "forbidden": ["src/ozagia/core/**"]},
        "invariants": [{"id": "i1", "text": "Fail closed on unknown errors"}],
        "decisions": [{"id": "d1", "text": "Keep the five-attempt limit", "by": "matt", "applies_to": ["a1"]}],
        "acceptance": [{"id": "a1", "criterion": "retry gives up after five attempts", "verified_by": ["c1"]}],
        "checks": [{"id": "c1", "command": "python -m pytest -q tests/test_retry.py"}],
        "questions": [], "rationale": {},
    }
    doc.update(changes)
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


def _revise(store, outcome, *, criteria=None, key="rev-1"):
    store.revise_intent(GOAL, outcome, criteria=criteria or [], reason="steered",
                        idempotency_key=key, actor="tester")
    return _revision(store)


def _confirm_map(store, doc=None, key="set-1"):
    result = istore.set_map(store, GOAL, doc or _map(), mode=istore.CONFIRMED,
                            expected_revision_hash=_revision(store), idempotency_key=key, actor="owner")
    return result["digest"]


def _instruction_events(store):
    return [r for r in store.read_snapshot().records
            if r.event == R.EVENT_APPENDED and (r.payload or {}).get("kind", "").startswith("instruction.")]


# --------------------------------------------------------------------------- #
# carry on revision (recorded), and the lazy offer (not recorded)
# --------------------------------------------------------------------------- #
def test_a_revision_with_an_earlier_confirmed_map_records_a_carried_proposal(store):
    digest = _confirm_map(store)
    _revise(store, "Make the retry loop give up after five attempts, and log it.")
    assert istore.record_carry_forward(store, GOAL, actor="tester") == "recorded"
    last = _instruction_events(store)[-1]
    assert last.payload["kind"] == "instruction.map_set"
    assert last.payload["data"]["mode"] == "proposal"
    source = store.read_snapshot().intent(GOAL).revisions[0].revision_hash
    assert last.payload["data"]["derived_from"] == {"revision_hash": source, "digest": digest}
    current = istore.status(store, GOAL)
    assert current.pending.digest == digest and current.pending.derived_from is not None
    assert current.carry.recorded is True and current.confirmed is None
    assert istore.effective_digest(store, GOAL) is None


def test_recording_the_carry_twice_changes_nothing(store):
    _confirm_map(store)
    _revise(store, "Revised outcome.")
    istore.record_carry_forward(store, GOAL, actor="tester")
    count = len(_instruction_events(store))
    assert istore.record_carry_forward(store, GOAL, actor="tester") == "present"
    assert len(_instruction_events(store)) == count


def test_a_revision_with_no_earlier_confirmed_map_carries_nothing(store):
    _revise(store, "Revised outcome.")
    assert istore.record_carry_forward(store, GOAL, actor="tester") == "none"
    assert istore.status(store, GOAL).carry is None
    assert _instruction_events(store) == []


def test_an_earlier_proposal_that_was_never_confirmed_is_not_carried(store):
    revision = _revision(store)
    istore.set_map(store, GOAL, _map(), mode=istore.PROPOSAL, expected_revision_hash=revision,
                   idempotency_key="p-1", actor="compiler")
    _revise(store, "Revised outcome.")
    assert istore.status(store, GOAL).carry is None


def test_a_revision_made_elsewhere_is_offered_lazily_and_nothing_is_journaled_by_reading(store):
    _confirm_map(store)
    _revise(store, "Revised outcome.")  # no record_carry_forward: a revision made elsewhere
    count = len(_instruction_events(store))
    current = istore.status(store, GOAL)
    assert current.carry is not None and current.carry.recorded is False
    assert current.pending is None and current.confirmed is None
    assert len(_instruction_events(store)) == count


def test_the_carry_says_what_the_goal_revision_changed(store):
    _confirm_map(store)  # the map is set on revision 1, the goal as submitted
    _revise(store, BASE_OUTCOME, criteria=["retry gives up after five attempts"])
    carry = istore.status(store, GOAL).carry
    assert carry.source_revision == 1
    text = " ".join(carry.changes)
    assert 'The requested outcome changed from "Ship the retry fix" to "%s".' % BASE_OUTCOME in text
    assert 'Criterion added: "retry gives up after five attempts".' in text


def test_a_revision_that_changes_nothing_the_map_depends_on_says_so(store):
    _confirm_map(store)
    _revise(store, "Ship the retry fix")
    carry = istore.status(store, GOAL).carry
    assert carry.changes == ("The outcome, criteria, project and interpretation are unchanged.",)


def test_a_carry_chains_from_one_revision_to_the_next(store):
    digest = _confirm_map(store)
    _revise(store, "Second outcome.", key="rev-2")
    istore.confirm(store, GOAL, digest=digest, expected_revision_hash=_revision(store),
                   idempotency_key="c-2", actor="owner")
    _revise(store, "Third outcome.", key="rev-3")
    carry = istore.status(store, GOAL).carry
    assert carry.digest == digest and carry.source_revision == 2


# --------------------------------------------------------------------------- #
# confirming a carry, and what runs do until then
# --------------------------------------------------------------------------- #
def test_confirming_an_unrecorded_carry_records_and_confirms_in_one_call(store):
    digest = _confirm_map(store)
    _revise(store, "Revised outcome.")
    result = istore.confirm(store, GOAL, digest=digest, expected_revision_hash=_revision(store),
                            idempotency_key="c-1", actor="reviewer")
    assert result["changed"] is True and result["digest"] == digest
    kinds = [r.payload["kind"] for r in _instruction_events(store)]
    assert kinds[-2:] == ["instruction.map_set", "instruction.map_confirmed"]
    assert istore.effective_digest(store, GOAL) == digest
    assert istore.status(store, GOAL).carry is None


def test_confirming_a_carry_again_is_idempotent(store):
    digest = _confirm_map(store)
    _revise(store, "Revised outcome.")
    istore.confirm(store, GOAL, digest=digest, expected_revision_hash=_revision(store),
                   idempotency_key="c-1", actor="reviewer")
    again = istore.confirm(store, GOAL, digest=digest, expected_revision_hash=_revision(store),
                           idempotency_key="c-2", actor="reviewer")
    assert again["changed"] is False


def test_a_carry_is_not_in_effect_and_the_run_says_so_in_its_note(store):
    digest = _confirm_map(store)
    _revise(store, "Revised outcome.")
    assert istore.requirements_for_run(store, GOAL) is None
    note = istore.carry_note_for_run(store, GOAL)
    assert note == istore.CARRY_NOTE.format(digest=digest[:12])
    assert "no confirmed instruction map for this revision" in note.lower()


def test_a_recorded_carry_gives_the_same_run_note(store):
    digest = _confirm_map(store)
    _revise(store, "Revised outcome.")
    istore.record_carry_forward(store, GOAL, actor="tester")
    assert istore.carry_note_for_run(store, GOAL) == istore.CARRY_NOTE.format(digest=digest[:12])


def test_a_person_proposal_on_the_new_revision_replaces_the_carry(store):
    _confirm_map(store)
    _revise(store, "Revised outcome.")
    istore.record_carry_forward(store, GOAL, actor="tester")
    other = _map(goal="A different map for the new revision.")
    istore.set_map(store, GOAL, other, mode=istore.PROPOSAL, expected_revision_hash=_revision(store),
                   idempotency_key="p-2", actor="compiler")
    current = istore.status(store, GOAL)
    assert current.pending.digest == imap.digest(other) and current.pending.derived_from is None
    assert current.carry is None


def test_a_confirmed_map_on_the_new_revision_ends_the_carry(store):
    _confirm_map(store)
    _revise(store, "Revised outcome.")
    _confirm_map(store, _map(goal="A new map for the new revision."), key="set-2")
    assert istore.status(store, GOAL).carry is None
    assert istore.carry_note_for_run(store, GOAL) is None


def test_the_store_reads_the_carry_from_the_journal_not_from_the_previous_revision_text(store):
    # The carry depends on the source revision's confirmed map, so a second goal revision that only
    # changes the wording still carries it; the changes list is what the person checks.
    digest = _confirm_map(store)
    _revise(store, "Wording only.")
    assert istore.status(store, GOAL).carry.digest == digest


# --------------------------------------------------------------------------- #
# dispatch checks at confirmation
# --------------------------------------------------------------------------- #
def _blocked_map():
    doc = _map()
    doc["scope"]["write"] = ["src/retry.py", "src/ozagia/core/retry_policy.py"]
    return doc


def test_a_proposal_with_a_block_is_recorded_but_its_confirmation_is_refused(store):
    doc = _blocked_map()
    istore.set_map(store, GOAL, doc, mode=istore.PROPOSAL, expected_revision_hash=_revision(store),
                   idempotency_key="p-1", actor="compiler")
    digest = imap.digest(doc)
    before = len(_instruction_events(store))
    with pytest.raises(istore.InstructionError) as caught:
        istore.confirm(store, GOAL, digest=digest, expected_revision_hash=_revision(store),
                       idempotency_key="c-1", actor="owner")
    assert caught.value.code == "dispatch_blocked" and caught.value.status == 409
    assert [f["code"] for f in caught.value.details] == ["scope_conflict"]
    assert "src/ozagia/core/retry_policy.py" in str(caught.value)
    assert len(_instruction_events(store)) == before  # nothing was journaled for the refusal
    assert istore.effective_digest(store, GOAL) is None


def test_a_confirmed_set_with_a_block_is_refused_and_nothing_is_recorded(store):
    with pytest.raises(istore.InstructionError) as caught:
        istore.set_map(store, GOAL, _blocked_map(), mode=istore.CONFIRMED, expected_revision_hash=_revision(store),
                       idempotency_key="s-1", actor="owner")
    assert caught.value.code == "dispatch_blocked"
    assert _instruction_events(store) == []


def test_a_decision_that_resolves_the_block_lets_the_map_be_confirmed(store):
    doc = _blocked_map()
    doc["decisions"].append({"id": "d2", "text": "The retry policy file is in scope for this goal.",
                             "by": "owner", "applies_to": [],
                             "conflicts_with": ["src/ozagia/core/retry_policy.py", "src/ozagia/core/**"]})
    assert imap.blocking(imap.dispatch_check(doc)) == []
    result = istore.set_map(store, GOAL, doc, mode=istore.CONFIRMED, expected_revision_hash=_revision(store),
                            idempotency_key="s-2", actor="owner")
    assert result["changed"] is True


def test_a_warning_does_not_refuse_confirmation(store):
    doc = _map(checks=[], acceptance=[{"id": "a1", "criterion": "retry gives up after five attempts",
                                       "verified_by": ["tests/test_retry.py"]}])
    doc["decisions"] = []
    assert imap.blocking(imap.dispatch_check(doc)) == []
    result = istore.set_map(store, GOAL, doc, mode=istore.CONFIRMED, expected_revision_hash=_revision(store),
                            idempotency_key="s-1", actor="owner")
    assert result["changed"] is True


def test_a_map_that_changed_outside_the_normal_path_is_refused_at_run_time(store):
    # A confirmed record written without the checks (for example by another tool) must not run.
    doc = _blocked_map()
    istore.write_map(istore.content_dir(store), doc)
    store.append_event(GOAL, istore.SET_KIND,
                       {"revision_hash": _revision(store), "digest": imap.digest(doc), "mode": istore.CONFIRMED},
                       actor="outside", expected_revision_hash=_revision(store), idempotency_key="oob-1")
    with pytest.raises(istore.InstructionError) as caught:
        istore.requirements_for_run(store, GOAL)
    assert caught.value.code == "instruction_blocked" and caught.value.status == 409
    assert "scope_conflict" in str(caught.value)


def test_the_run_is_sent_for_a_clean_confirmed_map(store):
    digest = _confirm_map(store)
    text, found = istore.requirements_for_run(store, GOAL)
    assert found == digest and "Requirements:" in text


def test_a_stored_map_that_no_longer_matches_its_digest_is_refused(store):
    digest = _confirm_map(store)
    path = istore.content_dir(store) / f"{digest}.json"
    path.write_text(path.read_text().replace("retry", "reject"), encoding="utf-8")
    with pytest.raises(istore.InstructionError) as caught:
        istore.requirements_for_run(store, GOAL)
    assert caught.value.code == "instruction_content_invalid"


