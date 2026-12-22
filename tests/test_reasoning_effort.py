import json

import pytest

from ozagia.harness import coordinator, reasoning
from ozagia.integrations.mcp import project_tests


@pytest.fixture(autouse=True)
def automatic(monkeypatch):
    monkeypatch.delenv('OZAGIA_REASONING_EFFORT', raising=False)


def effort(env):
    config = json.loads(env['OPENCODE_CONFIG_CONTENT'])
    return config['providers']['muse-glimmer']['models']['glimmer']['body']['reasoning_effort']


@pytest.mark.parametrize('kind,signals,expected', [
    ('implementation', {'task': 'Build the project described in SPEC.md'}, 'low'),
    ('investigation', {}, 'low'),
    ('plan', {}, 'medium'),
    ('implementation', {'dependencies': ('ui', 'api')}, 'medium'),
    ('implementation', {'task': 'Diagnose a race condition'}, 'high'),
    ('implementation', {'handovers': 1}, 'medium'),
    ('implementation', {'handovers': 2}, 'high'),
    ('implementation', {'handovers': 1, 'retry': True}, 'high'),
])
def test_effort_selection(kind, signals, expected):
    assert reasoning.select(reasoning.GLIMMER, kind, **signals)[0] == expected


def test_model_and_explicit_policy(tmp_path, monkeypatch):
    c = coordinator.Coordinator('stub', {'planner': 'other/model', 'worker': reasoning.GLIMMER},
                                lambda *_: None, coordinator.WorkerCancellation(), tmp_path)
    assert 'providers' not in json.loads(c.environment(c.planner, 3, kind='plan')['OPENCODE_CONFIG_CONTENT'])
    assert reasoning.select(reasoning.GLIMMER + '#low', 'plan') is None
    for setting in reasoning.LEVELS:
        monkeypatch.setenv('OZAGIA_REASONING_EFFORT', setting)
        assert effort(c.environment('worker', 3, kind='implementation', retry=True)) == setting
    monkeypatch.setenv('OZAGIA_REASONING_EFFORT', 'default')
    assert 'providers' not in json.loads(c.environment('worker', 3, kind='plan')['OPENCODE_CONFIG_CONTENT'])
    monkeypatch.setenv('OZAGIA_REASONING_EFFORT', 'invalid')
    with pytest.raises(ValueError, match='OZAGIA_REASONING_EFFORT'):
        c.environment('worker', 3, kind='plan')


def test_retry_adapts_without_extra_turns_or_permission_changes(tmp_path, monkeypatch):
    calls = []
    gaps = iter([project_tests.MISSING_EVIDENCE + 'tests/test_example.py', None])

    def turn(state, exe, options, prompt, emit, *, env, **kwargs):
        config = json.loads(env['OPENCODE_CONFIG_CONTENT'])
        calls.append((effort(env), config['agents'][options[-1]]['permissions'], state.session))
        state.session = 'ses_worker'
        if len(calls) == 1:
            emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'example.py'})
        emit('Ozagia', 'Done.')
        return 0

    monkeypatch.setenv('OZAGIA_WORKER_TEST_PYTHON', '/configured/python')
    monkeypatch.setattr(coordinator, 'run_turn', turn)
    monkeypatch.setattr(project_tests, 'completion_evidence_gap', lambda root: next(gaps))
    c = coordinator.Coordinator('stub', ['--model', reasoning.GLIMMER], lambda *_: None,
                                coordinator.WorkerCancellation(), tmp_path)
    _, status, _, worker = c.run(coordinator.Assignment('Example', 'Add a CLI flag'), '', 'implementation', None)
    assert status == 'Reported'
    assert [(level, session) for level, _, session in calls] == [('low', None), ('medium', 'ses_worker')]
    assert calls[0][1] == calls[1][1]
    record = json.loads((tmp_path / (worker + '.json')).read_text())
    assert [d['effort'] for d in record['reasoning_decisions']] == ['low', 'medium']


def test_fresh_verification_retry_uses_trusted_signal(tmp_path, monkeypatch):
    levels = []

    def turn(state, exe, options, prompt, emit, *, env, **kwargs):
        levels.append(effort(env))
        emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'example.py'})
        emit('Ozagia', 'Done.')
        return 0

    monkeypatch.setattr(coordinator, 'run_turn', turn)
    c = coordinator.Coordinator('stub', ['--model', reasoning.GLIMMER], lambda *_: None,
                                coordinator.WorkerCancellation(), tmp_path)
    for retry in (False, True):
        c.run(coordinator.Assignment('Example', 'Add a CLI flag'), 'diagnostic: deadlock',
              'implementation', None, bounded=True, verification_retry=retry)
    assert levels == ['low', 'medium']


@pytest.mark.parametrize('request_text,enabled,interactive,model', [
    ('Design a distributed scheduler', '1', True, reasoning.ASTRA),
    ('Escalate: diagnose the failed build', '1', True, reasoning.ASTRA),
    ('Change a design token', '1', True, reasoning.GLIMMER),
    ('Design a distributed scheduler', '0', True, reasoning.GLIMMER),
    ('Design a distributed scheduler', '1', False, reasoning.GLIMMER),
])
def test_interactive_astra_route(tmp_path, monkeypatch, request_text, enabled, interactive, model):
    from ozagia.harness.agent_workflow import AgentWorkflow
    from ozagia.harness.terminal_workspace import Workspace
    monkeypatch.setenv('OZAGIA_ASTRA_ROUTING', enabled)
    def plan(self, request, **kwargs):
        assert self.model == model
        assert self.model_options(self.planner)[1] == model
        raise ValueError('routing observed')
    monkeypatch.setattr(coordinator.Coordinator, 'plan', plan)
    flow = AgentWorkflow(Workspace(tmp_path), 'stub', ['--model', reasoning.GLIMMER],
                         lambda *_: None, interactive_routing=interactive)
    with pytest.raises(ValueError, match='routing observed'):
        flow.submit('/coordinate ' + request_text)


def test_rejected_plan_escalates_without_changing_worker(tmp_path, monkeypatch):
    calls = []
    def turn(state, exe, options, prompt, emit, *, env, **kwargs):
        calls.append((options[1], 'providers' in json.loads(env['OPENCODE_CONFIG_CONTENT'])))
        state.session = 'ses_test'
        emit('Step', {'tokens': {'input': 42, 'output': 20}})
        emit('Ozagia', 'invalid' if len(calls) == 1 else json.dumps(dict(
            goal='Inspect code', kind='investigation', workers=[dict(title='Inspect', task='Inspect code', steps=2)],
            follow_up=None, boundary=None)))
        return 0
    monkeypatch.setattr(coordinator, 'run_turn', turn)
    c = coordinator.Coordinator('stub', ['--model', reasoning.GLIMMER], lambda *_: None,
                                coordinator.WorkerCancellation(), tmp_path)
    c.enable_routes({'escalation': reasoning.ASTRA})
    assert c.plan('Inspect code').model == reasoning.GLIMMER
    assert calls == [(reasoning.GLIMMER, True), (reasoning.ASTRA, False)]
    assert c.planning_checkpoint is None and c.model_options(c.planner)[1] == reasoning.GLIMMER
