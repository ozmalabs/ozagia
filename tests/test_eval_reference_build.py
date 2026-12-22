import json
import subprocess

import pytest

from ozagia.eval import reference_build
from ozagia.eval import workboard_checks


def test_verify_reports_subtest_failures_under_the_parent_group(tmp_path, monkeypatch):
    stderr = (
        'test_valid (__main__.Acceptance.test_valid) ... ok\n'
        'test_invalid (__main__.Acceptance.test_invalid) ... \n'
        "  test_invalid (__main__.Acceptance.test_invalid) (rank='+1') ... FAIL\n"
        "  test_invalid (__main__.Acceptance.test_invalid) (rank='unicode') ... ERROR\n"
        "  test_invalid (__main__.Acceptance.test_invalid) (rank='-1') ... FAIL\n"
    )
    monkeypatch.setattr(reference_build, 'sandbox_check', lambda *args: {
        'stdout': '', 'stderr': stderr, 'returncode': 1, 'seconds': 0.1,
    })
    result = reference_build.verify(tmp_path, tmp_path / 'verify.py', tmp_path / 'verify.log')
    assert not result['verified']
    assert result['checks'] == {'test_valid': 'ok', 'test_invalid': 'ERROR'}


def test_completion_refreshes_stale_contract_passes_and_rechecks_after_one_repair(tmp_path, monkeypatch):
    root = tmp_path / 'checkout'
    reference_build.prepare(root, b'# Workboard')
    source = root / 'implementation.py'
    source.write_text('VALUE = 1\n')
    current = reference_build.workspace_pin(root)
    rows = [('legacy_forward_dependency', 'old', 0), ('snapshot_order', current, 0),
            ('legacy_dependencies', 'old', 1), ('developer_tests', 'old', 0)]
    (tmp_path / 'project-checks.jsonl').write_text(''.join(json.dumps({
        'check': name, 'workspace': pin, 'returncode': code, 'timed_out': False,
    }) + '\n' for name, pin, code in rows))
    calls = []
    repairs = []

    def check(root, smoke, timeout, name):
        calls.append(name)
        return {'returncode': int(not repairs), 'timed_out': False, 'stdout': '',
                'stderr': 'dependency was lost', 'seconds': 0.1}

    def repair(feedback):
        repairs.append(feedback)
        source.write_text('VALUE = 2\n')

    monkeypatch.setattr(reference_build, 'sandbox_check', check)
    smoke = reference_build.CASE / 'smoke.py'
    receipt = reference_build.completion_recheck(root, smoke, tmp_path, lambda: 60, repair)
    assert calls == ['legacy_forward_dependency', 'legacy_forward_dependency', 'snapshot_order']
    assert repairs == ['legacy_forward_dependency:\ndependency was lost']
    assert receipt['status'] == 'passed'
    assert receipt['rounds'][0]['workspace'] != receipt['rounds'][1]['workspace']

    calls.clear()
    receipt = reference_build.completion_recheck(root, smoke, tmp_path, lambda: 0, repair)
    assert receipt['status'] == 'budget_exhausted'
    assert not calls and len(repairs) == 1


def test_summary_tracks_check_sequences_without_inventing_missing_evidence(tmp_path):
    run = {'artifacts': str(tmp_path)}
    assert reference_build.summarize_project_checks([run]) is None
    rows = [
        ('before', 1, False), ('after', 0, False), ('after', 0, False),
        (None, 1, False), ('later', 0, False), ('later', -9, True),
    ]
    (tmp_path / 'project-checks.jsonl').write_text(''.join(json.dumps({
        'check': 'legacy_forward_dependency', 'workspace': workspace,
        'returncode': code, 'timed_out': timed_out,
    }) + '\n' for workspace, code, timed_out in rows) + '{partial')
    summary = reference_build.summarize_project_checks([run, {'artifacts': str(tmp_path / 'missing')}])
    assert summary['runs_logged'] == summary['runs_without_logs'] == summary['invalid_records'] == 1
    assert summary['by_check']['legacy_forward_dependency'] == {
        'calls': 6, 'failed': 2, 'passed': 3, 'timed_out': 1,
        'failed_then_passed_after_workspace_change': 1, 'same_workspace_reruns': 2,
        'same_workspace_reruns_after_pass': 2, 'unverified_workspace': 1,
    }


def test_guidance_uses_only_current_workspace_passes(tmp_path, monkeypatch):
    root = tmp_path / 'checkout'
    reference_build.prepare(root, b'# Workboard')
    source = root / 'implementation.py'
    source.write_text('VALUE = 1\n')
    calls = []
    failed = False

    def check(root, script, timeout, name):
        calls.append(name)
        return {'returncode': int(failed), 'timed_out': False, 'stdout': '', 'stderr': ''}

    monkeypatch.setattr(workboard_checks, 'sandbox_check', check)
    server = workboard_checks.CheckServer(root, reference_build.CASE, legacy_check=True, order_check=True,
                                          contract_context=True, recommend=True, remember_passes=True)

    def run(name):
        request = {'id': 1, 'method': 'tools/call', 'params': {'name': 'verify_project', 'arguments': {
            'check': name, 'operations': ['import'],
        }}}
        return server.handle(request)['result']['content'][0]['text']

    run('snapshot_order')
    text = run('smoke')
    assert 'Already passed on this workspace (not rerun): snapshot_order' in text
    assert '- snapshot_order:' not in text
    assert '- legacy_dependencies:' in text
    assert calls == ['snapshot_order', 'smoke']

    source.write_text('VALUE = 2\n')
    assert '- snapshot_order:' in run('smoke')
    run('snapshot_order')
    failed = True
    run('snapshot_order')
    assert '- snapshot_order:' in run('smoke')


def test_inferred_scope_cites_changed_definition_when_scope_omitted(tmp_path, monkeypatch):
    root = tmp_path / 'checkout'
    reference_build.prepare(root, b'# Workboard')
    (root / 'workboard').mkdir()
    (root / 'workboard/store.py').write_text('def import_snapshot(data):\n    return data\n')
    settings = {'legacy_check': True, 'order_check': True, 'contract_context': True, 'recommend': True}
    server = workboard_checks.CheckServer(root, reference_build.CASE, **settings, infer_scope=True)
    monkeypatch.setattr(workboard_checks, 'sandbox_check', lambda *args: {
        'returncode': 0, 'timed_out': False, 'stdout': '', 'stderr': '',
    })
    request = {'id': 1, 'method': 'tools/call', 'params': {'name': 'verify_project', 'arguments': {'check': 'smoke'}}}
    text = server.handle(request)['result']['content'][0]['text']
    assert 'import via workboard/store.py::import_snapshot' in text
    assert 'Recommended checks for the inferred operations' in text
    assert '- legacy_dependencies:' in text and '- snapshot_order:' in text

    request['params']['arguments']['operations'] = ['export']
    text = server.handle(request)['result']['content'][0]['text']
    assert 'Recommended checks for the reported operations' in text
    assert '- snapshot_order:' in text and '- legacy_dependencies:' not in text


def test_contract_guidance_recommends_without_running_extra_checks(monkeypatch):
    calls = []

    def check(root, script, timeout, name):
        calls.append(name)
        return {'returncode': 0, 'timed_out': False, 'stdout': 'checked', 'stderr': ''}

    monkeypatch.setattr(workboard_checks, 'sandbox_check', check)
    case = reference_build.CASE
    settings = {'legacy_check': True, 'order_check': True, 'contract_context': True}
    baseline = workboard_checks.CheckServer(case, case, **settings)
    treatment = workboard_checks.CheckServer(case, case, **settings, recommend=True)
    listing = {'id': 1, 'method': 'tools/list'}
    assert baseline.handle(listing) == treatment.handle(listing)

    request = {'id': 2, 'method': 'tools/call', 'params': {'name': 'verify_project', 'arguments': {
        'check': 'legacy_dependencies', 'operations': ['import', 'export'],
    }}}
    plain = baseline.handle(request)['result']['content'][0]['text']
    guided = treatment.handle(request)['result']['content'][0]['text']
    assert 'snapshot_order' not in plain
    assert guided.startswith(plain)
    assert guided.count('- snapshot_order:') == 1
    assert '- legacy_dependencies:' not in guided
    assert calls == ['legacy_dependencies', 'legacy_dependencies']


@pytest.mark.parametrize('goal', [reference_build.GOAL, reference_build.SPEC_GOAL])
@pytest.mark.parametrize('fork_worker', [False, True])
def test_tools_off_planner_gets_spec_and_delegates(tmp_path, monkeypatch, goal, fork_worker):
    root = tmp_path / 'checkout'
    overview = '# Public contract\nBuild a CLI that prints its stored work items.'
    spec = overview + '\n\n## Details\nSort by priority.'
    reference_build.prepare(root, spec.encode())
    monkeypatch.setattr(reference_build.shutil, 'which', lambda _: '/stub/opencode')
    check_output = subprocess.check_output

    def version(command, **kwargs):
        if command == ['/stub/opencode', '--version']:
            return 'stub 1.0\n'
        return check_output(command, **kwargs)

    monkeypatch.setattr(reference_build.subprocess, 'check_output', version)
    calls = []

    def turn(state, exe, options, prompt, emit, **kwargs):
        calls.append(options[1])
        config = json.loads(kwargs['env']['OPENCODE_CONFIG_CONTENT'])
        if options[-1].endswith('-plan'):
            assert 'mcp' not in config
            assert overview in prompt
            assert 'Sort by priority.' not in prompt
            assert 'Keep the task under 300 characters' in prompt
            assert 'assignment task 600' in prompt
            if goal == reference_build.SPEC_GOAL:
                assert 'Workboard CLI' not in prompt
            if len(calls) == 2:
                assert 'Assignment task exceeds 600 characters' in prompt
            task = 'x' * 601 if len(calls) == 1 else 'Implement and document SPEC.md.'
            emit('Ozagia', json.dumps({
                'goal': 'Build Workboard', 'kind': 'implementation', 'workers': [{
                    'title': 'Build Workboard', 'task': task, 'steps': 4,
                }], 'follow_up': None, 'boundary': None,
            }))
            state.session = 'planner-session'
            emit('Step', {'tokens': {'input': 150, 'cache': {}}})
        else:
            assert bool(kwargs.get('fork')) == fork_worker
            assert (state.session == 'planner-session') == fork_worker
            assert (root / 'SPEC.md').read_text() == spec
            assert goal in prompt
            assert 'developer' in config['mcp']['servers']
            assert 'ozagia_checks' in config['mcp']['servers']
            assert 'Use developer_run_tests' in prompt
            assert 'exercises the documented public entry point' in prompt
            assert 'after the last edit' in prompt
            emit('Ozagia', 'Implemented Workboard.')
        return 0

    monkeypatch.setattr(reference_build.coordinator, 'run_turn', turn)
    planner = 'local/worker' if fork_worker else 'local/planner'
    row = {'route': 'ozagia-fork' if fork_worker else 'ozagia-planned', 'model': 'local/worker',
           'planner': planner, 'developer_tests': True, 'context_limit': 180224}
    report = reference_build.opencode_run(row, root, tmp_path, 10, spec, goal=goal)

    assert report['error'] is None
    assert calls == [planner, planner, 'local/worker']


def test_two_candidate_matrix_counterbalances_order(tmp_path, monkeypatch):
    case = tmp_path / 'case'
    case.mkdir()
    (case / 'SPEC.md').write_text('Build a project.')
    (case / 'verify.py').touch()
    rows = [dict(id='direct', route='ozagia-direct', model='local/worker'),
            dict(id='planned', route='ozagia-planned', model='local/worker', parent='direct')]
    monkeypatch.setattr(reference_build, 'prepare', lambda *args: 'revision')
    monkeypatch.setattr(reference_build, 'opencode_run', lambda *args, **kwargs: {'seconds': 1})
    monkeypatch.setattr(reference_build, 'verify', lambda *args: {'verified': True})
    report = reference_build.matrix(rows, case, tmp_path, 2, 4, 240, counterbalance=True)
    assert report['counterbalanced'] is True
    assert [run['candidate'] for run in report['runs']] == ['direct', 'planned', 'planned', 'direct']


@pytest.mark.parametrize(('baseline_verified', 'candidate_verified', 'delta'), [
    (True, True, -6.0),
    (True, False, None),
    (False, True, None),
    (False, False, None),
])
def test_elapsed_delta_requires_two_verified_builds(baseline_verified, candidate_verified, delta):
    rows = [
        {'id': 'direct', 'route': 'ozagia-direct', 'model': 'local/worker'},
        {'id': 'planned', 'parent': 'direct', 'route': 'ozagia-planned', 'model': 'local/worker'},
    ]
    runs = [
        {'candidate': 'direct', 'repeat': 1, 'artifacts': 'direct-1', 'execution': {'seconds': 10},
         'acceptance': {'verified': baseline_verified}},
        {'candidate': 'planned', 'repeat': 1, 'artifacts': 'planned-1', 'execution': {'seconds': 4},
         'acceptance': {'verified': candidate_verified}},
    ]

    [pair] = reference_build.paired_results(rows, runs)

    assert pair['verified_elapsed_delta_seconds'] == delta


def test_summary_separates_verified_timing_from_failed_delivery():
    report = {
        'schema': 'ozagia.reference_build.v1', 'case': 'workboard-v1',
        'candidates': [{'id': 'fork'}, {'id': 'not-started'}],
        'runs': [
            {'candidate': 'fork', 'execution': {'seconds': 10, 'turns': [
                {'role': 'planning'}, {'role': 'worker', 'fork': True},
            ]}, 'acceptance': {'verified': True, 'checks': {'test_workflow': 'ok'}}},
            {'candidate': 'fork', 'execution': {'seconds': 2, 'timed_out': True},
             'acceptance': {'verified': False, 'checks': {'test_workflow': 'FAIL'}}},
            {'candidate': 'fork', 'error': 'Verifier unavailable'},
        ],
    }

    fork, pending = reference_build.summarize(report)['candidates']

    assert fork['verified'] == 1 and fork['runs'] == 3
    assert fork['checks'] == {'test_workflow': {'ok': 1, 'FAIL': 1}}
    assert fork['missing_acceptance'] == fork['timeouts'] == fork['fork_requests'] == 1
    assert fork['turns_by_role'] == {'planning': 1, 'worker': 1}
    assert fork['median_verified_execution_seconds'] == 10
    assert pending['runs'] == 0 and pending['fork_requests'] is None
    assert pending['median_verified_execution_seconds'] is None


def test_smoke_failure_can_repair_after_shell_denial_limit(tmp_path, monkeypatch):
    root = tmp_path / 'checkout'
    reference_build.prepare(root, b'# Public contract')
    monkeypatch.setattr(reference_build.shutil, 'which', lambda _: '/stub/opencode')
    monkeypatch.setattr(reference_build.subprocess, 'check_output', lambda *args, **kwargs: 'stub 1.0')
    calls = []

    def turn(state, exe, options, prompt, emit, *, cancellation, env):
        calls.append(env['OPENCODE_CONFIG_CONTENT'])
        if len(calls) == 1:
            state.session = 'ses_build'
            for index in range(8):
                emit('Tool', {'name': 'shell', 'status': 'error', 'error': 'Permission denied: shell',
                              'input_digest': str(index)})
            assert cancellation.requested
            return 143
        assert state.session == 'ses_build'
        assert 'project-add failed' in prompt
        assert not cancellation.requested
        return 0

    monkeypatch.setattr(reference_build.coordinator, 'run_turn', turn)
    monkeypatch.setattr(reference_build, 'sandbox_check', lambda *args: {
        'stdout': '', 'stderr': 'project-add failed', 'returncode': 1, 'timed_out': False, 'seconds': 0.1,
    })
    row = {'route': 'opencode', 'model': 'local/worker', 'smoke_repair': True}
    report = reference_build.opencode_run(row, root, tmp_path, 10, '# Public contract', tmp_path / 'smoke.py')

    assert len(calls) == 2 and calls[0] == calls[1]
    assert [turn['role'] for turn in report['turns']] == ['worker', 'repair']
    assert not report['timed_out']
    assert (tmp_path / 'smoke.log').read_text() == 'project-add failed'


def test_glimmer_effort_is_recorded_for_build_and_repair(tmp_path, monkeypatch):
    root = tmp_path / 'checkout'
    reference_build.prepare(root, b'# Public contract')
    monkeypatch.delenv('OZAGIA_REASONING_EFFORT', raising=False)
    monkeypatch.setattr(reference_build.shutil, 'which', lambda _: '/stub/opencode')
    monkeypatch.setattr(reference_build.subprocess, 'check_output', lambda *args, **kwargs: 'stub 1.0')
    levels = []

    def turn(state, exe, options, prompt, emit, *, cancellation, env):
        config = json.loads(env['OPENCODE_CONFIG_CONTENT'])
        levels.append(config['providers']['muse-glimmer']['models']['glimmer']['body']['reasoning_effort'])
        state.session = 'ses_example'
        return 0

    monkeypatch.setattr(reference_build.coordinator, 'run_turn', turn)
    monkeypatch.setattr(reference_build, 'sandbox_check', lambda *args: {
        'stdout': '', 'stderr': 'failed', 'returncode': 1, 'timed_out': False, 'seconds': 0.1,
    })
    row = {'route': 'opencode', 'model': 'muse-glimmer/glimmer', 'smoke_repair': True}
    report = reference_build.opencode_run(row, root, tmp_path, 10, '# Public contract', tmp_path / 'smoke.py')
    assert levels == ['low', 'medium']
    assert [turn['reasoning_effort'] for turn in report['turns']] == levels
