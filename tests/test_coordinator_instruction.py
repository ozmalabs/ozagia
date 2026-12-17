"""Coordinator worker briefs under a goal's confirmed instruction map (I3c).

Covers: a brief built from the map, the write grant narrowed to the map, the scope and block refusals,
the proposal-only note, the unchanged brief without a map (checked against the prompt the committed
coordinator built, byte for byte), and the digest recorded on the worker record. The worker is a fake:
``run_turn`` is replaced, so no model or agent service is called.
"""
from __future__ import annotations

import hashlib
import json

import pytest

from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes import OutcomeStore
from ozagia.harness import coordinator as coordinator_module
from ozagia.harness.coordinator import Assignment, Coordinator, WorkerCancellation
from ozagia.harness.agent_workflow import AgentWorkflow
from ozagia.harness.coordinator_admission import Admission
from ozagia.harness.terminal_workspace import Workspace

GOAL = "goal-i3c"
OUTCOME = "Make the retry loop give up after five attempts."
TASK = "Edit src/retry.py so the loop gives up after five attempts."
# SHA-256 prefix of the worker prompt that the committed coordinator (6275cae) builds for an
# investigation assignment with no goal, no admission and no context. Changing one byte of the
# no-map brief fails the test.
BASE_INVESTIGATION_PROMPT_SHA256 = "b56c464ac41cf048"


def _map(outcome=OUTCOME, **changes):
    doc = {
        "schema": imap.SCHEMA, "id": "retry-fix", "goal": outcome,
        "scope": {"write": ["src/retry.py"], "read_only": ["tests/test_retry.py"],
                  "forbidden": ["src/ozagia/core/**"]},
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
    value.submit_intent(OUTCOME, intent_id=GOAL, idempotency_key="goal-1")
    return value


def _revision(store):
    return store.read_snapshot().intent(GOAL).revision_hash


def _confirm(store, doc=None, key="set-1"):
    return istore.set_map(store, GOAL, doc or _map(), mode=istore.CONFIRMED,
                          expected_revision_hash=_revision(store), idempotency_key=key, actor="owner")


def _revise(store, outcome, key="rev-1"):
    store.revise_intent(GOAL, outcome, criteria=[], reason="steered", idempotency_key=key, actor="tester")


def _fake_worker(monkeypatch, prompts, configs):
    def turn(state, exe, options, prompt, emit, *, env, **_kwargs):
        prompts.append(prompt)
        configs.append(json.loads(env["OPENCODE_CONFIG_CONTENT"]))
        emit("Ozagia", "Done.")
        return 0

    monkeypatch.setattr(coordinator_module, "run_turn", turn)


def _coordinator(tmp_path):
    return Coordinator("stub", [], lambda *_: None, WorkerCancellation(), tmp_path / "workers")


def _edit_grants(config, agent):
    permissions = config["agents"][agent]["permissions"]
    return [rule["resource"] for rule in permissions if rule["action"] == "edit" and rule["effect"] == "allow"]


def test_implementation_needs_review_when_declared_evidence_is_missing(tmp_path, monkeypatch):
    from ozagia.integrations.mcp import project_tests

    def turn(state, exe, options, prompt, emit, **kwargs):
        emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'cli.py'})
        emit('Ozagia', 'Done.')
        return 0

    monkeypatch.setenv('OZAGIA_WORKER_TEST_PYTHON', '/configured/python')
    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    reason = 'Missing current passing test evidence for: tests/test_validation.py'
    monkeypatch.setattr(project_tests, 'completion_evidence_gap', lambda root: reason)

    _, status, report, _ = _coordinator(tmp_path).run(Assignment('Edit CLI', TASK, 4), '', 'implementation', None)

    assert status == 'Needs review'
    assert report == reason + '\n\nDone.'


@pytest.mark.parametrize(('resolved', 'final_report'), [(True, True), (False, True), (True, False)])
def test_implementation_rechecks_evidence_once_in_the_same_session(tmp_path, monkeypatch, resolved, final_report):
    from ozagia.integrations.mcp import project_tests

    reason = project_tests.MISSING_EVIDENCE + 'tests/test_validation.py'
    gaps = iter([reason, None if resolved else reason])
    calls = []

    def turn(state, exe, options, prompt, emit, *, env, **kwargs):
        config = json.loads(env['OPENCODE_CONFIG_CONTENT'])
        calls.append((state.session, prompt, config['agents'][options[-1]], kwargs.get('fork')))
        if len(calls) == 1:
            state.session = 'ses_worker'
            emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'cli.py'})
            emit('Ozagia', 'Initial report.')
        elif final_report:
            emit('Ozagia', 'Verification report.')
        return 0

    monkeypatch.setenv('OZAGIA_WORKER_TEST_PYTHON', '/configured/python')
    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    monkeypatch.setattr(project_tests, 'completion_evidence_gap', lambda root: next(gaps))

    _, status, report, _ = _coordinator(tmp_path).run(Assignment('Edit CLI', TASK, 4), '', 'implementation', None)

    initial, followup = calls
    assert initial[0] is None and followup[0] == 'ses_worker'
    assert reason in followup[1]
    assert followup[2]['permissions'] == initial[2]['permissions']
    assert followup[2]['steps'] == coordinator_module.MAX_WORKER_STEPS
    assert not followup[3]
    assert status == ('Reported' if resolved and final_report else 'Needs review')
    if final_report:
        assert report == ('Verification report.' if resolved else reason + '\n\nVerification report.')
    else:
        assert report == 'The agent made edits but did not provide a final report.'


def _worker_records(tmp_path):
    return [json.loads(path.read_text()) for path in (tmp_path / "workers").glob("*.json")]


def _worker_work(store):
    return [row for row in store.inspect(GOAL)["work"] if row["kind"] == "terminal-worker"]


def test_brief_is_built_from_the_confirmed_map_and_grants_only_its_write_scope(store, tmp_path, monkeypatch):
    doc = _map()
    digest = _confirm(store, doc)["digest"]
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    coordinator = _coordinator(tmp_path)
    admission = Admission(store, GOAL, _revision(store))
    _, status, _, _ = coordinator.run(Assignment("Edit retry", TASK, 4), "", "implementation", admission,
                                      intent_id=GOAL, revision_hash=_revision(store))
    assert status == "Needs review"  # the fake worker reports without an edit
    prompt, = prompts
    brief = TASK + "\n\n" + imap.render_requirements(doc)["text"]
    assert "Assignment:\n" + brief + "\n\nExecution allowance:" in prompt
    assert "You may create or edit only these paths: src/retry.py." in brief
    assert "Goal: Make the retry loop give up after five attempts." in brief
    assert _edit_grants(configs[0], coordinator.options[-1]) == ["src/retry.py"]
    record, = _worker_records(tmp_path)
    assert record["instruction_digest"] == digest


def test_batch_threads_the_goal_and_revision_to_each_worker(store, tmp_path, monkeypatch):
    _confirm(store)
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    admission = Admission(store, GOAL, _revision(store))
    reports = _coordinator(tmp_path).batch((Assignment("Read retry", TASK, 4),), kind="investigation",
                                           admission=admission, intent_id=GOAL, revision_hash=_revision(store))
    assert reports[0][1] == "Reported"
    prompt, = prompts
    assert "Requirements:" in prompt and "Do not edit files." in prompt
    assert "No path is in write scope, so you may not edit any file." in prompt


def test_worker_edit_paths_wider_than_the_map_are_refused_before_any_work_is_admitted(store, tmp_path, monkeypatch):
    _confirm(store)
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    admission = Admission(store, GOAL, _revision(store))
    _, status, message, _ = _coordinator(tmp_path).run(
        Assignment("Edit core", "Edit the core.", 4), "", "implementation", admission,
        intent_id=GOAL, revision_hash=_revision(store), edit_paths=("src/ozagia/core/memory.py",))
    assert status == "Blocked"
    assert message == ("The worker's edit paths src/ozagia/core/memory.py are wider than the instruction map's "
                       "write scope, so no worker started.")
    assert prompts == [] and _worker_work(store) == []


def test_map_with_blocking_findings_refuses_dispatch(store, tmp_path, monkeypatch):
    # confirm() refuses a blocking map. This seeds one the way a map changed outside the normal write
    # path would look: the content and a confirmed set event are journaled directly.
    doc = _map(scope={"write": ["src/retry.py"], "read_only": [], "forbidden": ["src/retry.py"]})
    istore.write_map(istore.content_dir(store), doc)
    store.append_event(GOAL, istore.SET_KIND,
                       {"revision_hash": _revision(store), "digest": imap.digest(doc), "mode": istore.CONFIRMED},
                       actor="owner", expected_revision_hash=_revision(store), idempotency_key="seed-set")
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    admission = Admission(store, GOAL, _revision(store))
    reports = _coordinator(tmp_path).batch((Assignment("Edit retry", TASK, 4),), kind="implementation",
                                           admission=admission, intent_id=GOAL, revision_hash=_revision(store))
    _, status, message, _ = reports[0]
    assert status == "Blocked"
    assert "blocking findings" in message and "scope_conflict" in message
    assert prompts == [] and _worker_work(store) == []


def test_implementation_under_a_map_with_no_write_path_is_refused(store, tmp_path, monkeypatch):
    _confirm(store, _map(scope={"write": [], "read_only": ["src/retry.py"], "forbidden": []}))
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    admission = Admission(store, GOAL, _revision(store))
    _, status, message, _ = _coordinator(tmp_path).run(
        Assignment("Edit retry", TASK, 4), "", "implementation", admission, intent_id=GOAL,
        revision_hash=_revision(store))
    assert status == "Blocked" and "allows no write path" in message
    assert prompts == []


def test_a_goal_revised_after_planning_refuses_the_worker(store, tmp_path, monkeypatch):
    _confirm(store)
    planned = _revision(store)
    _revise(store, "Make the retry loop give up after three attempts.")
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    admission = Admission(store, GOAL, _revision(store))
    _, status, message, _ = _coordinator(tmp_path).run(
        Assignment("Edit retry", TASK, 4), "", "investigation", admission, intent_id=GOAL, revision_hash=planned)
    assert status == "Blocked" and "The goal changed after this work was planned" in message
    assert prompts == []


def test_a_goal_revised_after_admission_check_but_before_attempt_refuses_dispatch(
        store, tmp_path, monkeypatch):
    _confirm(store)
    revision = _revision(store)
    original_start_attempt = store.start_attempt
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)

    def revise_then_start(*args, **kwargs):
        _revise(store, "Make the retry loop give up after three attempts.", key="race-revision")
        return original_start_attempt(*args, **kwargs)

    monkeypatch.setattr(store, "start_attempt", revise_then_start)
    admission = Admission(store, GOAL, revision)
    reports = _coordinator(tmp_path).batch(
        (Assignment("Read retry", TASK, 4),), kind="investigation", admission=admission,
        intent_id=GOAL, revision_hash=revision)

    assert reports[0][1] == "Blocked"
    assert "stale" in reports[0][2].lower()
    assert prompts == []
    work = _worker_work(store)
    assert len(work) == 1 and work[0]["state"] == "stale"
    assert store.inspect(GOAL)["attempts"] == []


def test_without_a_confirmed_map_the_brief_is_byte_for_byte_the_committed_one(store, tmp_path, monkeypatch):
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    assignment = Assignment("Investigate", "Edit scorer.py and report.", 4)
    coordinator = _coordinator(tmp_path)
    coordinator.run(assignment, "", "investigation", None)
    admission = Admission(store, GOAL, _revision(store))
    coordinator.run(assignment, "", "investigation", admission, intent_id=GOAL, revision_hash=_revision(store))
    without_goal, with_goal_without_map = prompts
    assert hashlib.sha256(without_goal.encode()).hexdigest()[:16] == BASE_INVESTIGATION_PROMPT_SHA256
    assert ("\n\nAssignment:\nEdit scorer.py and report.\n\nExecution allowance: "
            "at most 4 OpenCode model steps for this attempt.") in without_goal
    assert with_goal_without_map == without_goal
    assert all("instruction_digest" not in record for record in _worker_records(tmp_path))


def test_a_proposal_only_adds_one_note_and_is_never_applied(store, tmp_path, monkeypatch):
    _confirm(store)
    _revise(store, "Make the retry loop give up after three attempts.")
    assert istore.status(store, GOAL).carry is not None  # carried from the earlier revision, not confirmed
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    admission = Admission(store, GOAL, _revision(store))
    coordinator = _coordinator(tmp_path)
    coordinator.run(Assignment("Edit retry", TASK, 4), "", "implementation", admission,
                    intent_id=GOAL, revision_hash=_revision(store))
    prompt, = prompts
    assert prompt.count("no confirmed instruction map for this revision") == 1
    assert "Requirements:" not in prompt and "Goal: " not in prompt
    assert _edit_grants(configs[0], coordinator.options[-1]) == ["*"]
    record, = _worker_records(tmp_path)
    assert "instruction_digest" not in record and record["state"] == "Needs review"


def test_the_digest_is_recorded_on_the_worker_record(store, tmp_path, monkeypatch):
    digest = _confirm(store)["digest"]
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    admission = Admission(store, GOAL, _revision(store))
    _coordinator(tmp_path).run(Assignment("Read retry", TASK, 4), "", "investigation", admission,
                               intent_id=GOAL, revision_hash=_revision(store))
    record, = _worker_records(tmp_path)
    assert record["instruction_digest"] == digest
    assert record["state"] == "Reported"
    assert istore.status(store, GOAL).effective_digest == digest


def test_the_agent_workflow_dispatches_its_worker_under_the_goals_confirmed_map(tmp_path, monkeypatch):
    workspace = Workspace(tmp_path)
    workspace.store.submit_intent(OUTCOME, intent_id=GOAL, idempotency_key="goal-1")
    workspace.intent = GOAL
    doc = _map()
    digest = istore.set_map(workspace.store, GOAL, doc, mode=istore.CONFIRMED,
                            expected_revision_hash=_revision(workspace.store), idempotency_key="set-1",
                            actor="owner")["digest"]
    prompts, configs = [], []
    _fake_worker(monkeypatch, prompts, configs)
    AgentWorkflow(workspace, "stub", [], lambda *_: None).submit("/implement " + TASK)
    prompt, = prompts
    assert "Assignment:\n" + TASK + "\n\nGoal: " in prompt
    assert "You may create or edit only these paths: src/retry.py." in prompt
    assert _edit_grants(configs[0], next(iter(configs[0]["agents"]))) == ["src/retry.py"]
    records = list((workspace.store.directory / "coordinator-workers").glob("*.json"))
    assert [json.loads(path.read_text())["instruction_digest"] for path in records] == [digest]
