import json
from pathlib import Path
import subprocess
import sys

import pytest

from ozagia.integrations.mcp import project_tests
from ozagia.integrations.mcp.server import DevMemoryServer


def test_worker_pytest_is_opt_in_and_records_actual_result(tmp_path, monkeypatch):
    root = tmp_path / 'repo'
    root.mkdir()
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    (root / 'tests').mkdir()
    test = root / 'tests/test_example.py'
    test.write_text('def test_example():\n    assert False\n')
    subprocess.run(['git', 'add', '.'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture'], cwd=root, check=True)

    request = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
        'name': 'dev_run_tests', 'arguments': {'selection': 'files', 'files': ['tests/test_example.py']},
    }}
    default = DevMemoryServer(None, workspace=root)
    assert 'error' in default.handle(request)
    planned = default.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
        'name': 'dev_plan_tests', 'arguments': {'paths': ['tests/test_example.py']},
    }})
    plan = json.loads(planned['result']['content'][0]['text'])
    assert plan['executed'] is False
    assert plan['selected_tests'][0]['file'] == 'tests/test_example.py'
    assert not (tmp_path / 'state' / 'worker-tests').exists()
    enabled = DevMemoryServer(None, workspace=root, test_python=sys.executable, tool_allowlist=['dev_run_tests'])
    response = enabled.handle(request)
    result = json.loads(response['result']['content'][0]['text'])

    assert result['test_status'] == 'test_failed'
    assert result['output']['files'] == ['tests/test_example.py']
    assert 'test_example' in result['output']['text']
    assert result['workspace']['unchanged'] is True
    assert json.loads(Path(result['receipt']).read_text())['test_status'] == 'test_failed'


@pytest.mark.parametrize(('passing', 'unchanged', 'expected'), [
    (True, True, 'included_in_passing_run'),
    (True, False, 'workspace_unconfirmed'),
    (False, True, 'run_did_not_pass'),
])
def test_worker_receipt_distinguishes_declared_tests_and_workspace(tmp_path, monkeypatch, passing, unchanged, expected):
    root = tmp_path / 'repo'
    root.mkdir()
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    (root / 'tests').mkdir()
    (root / 'tests/test_lookup.py').write_text(f'def test_lookup():\n    assert {passing}\n')
    (root / 'tests/test_validate.py').write_text('def test_validate():\n    assert True\n')
    (root / '.ozagia.toml').write_text('''
[[test_coverage.rules]]
paths = ["cli.py"]
tests = ["tests/test_lookup.py"]
complete = true
evidence = "The lookup example returns one student."

[[test_coverage.rules]]
paths = ["cli.py"]
tests = ["tests/test_validate.py"]
complete = true
evidence = "Lookup rejects invalid input elsewhere in the request file."
''')
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    pins = iter(('before', 'before' if unchanged else 'after'))
    subprocess.run(['git', 'add', '.'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture'], cwd=root, check=True)
    monkeypatch.setattr(project_tests, 'workspace_pin', lambda _: next(pins))

    result = project_tests.run_tests(root, {'selection': 'files', 'files': ['tests/test_lookup.py']}, sys.executable)

    assert result['test_status'] == ('passed' if passing else 'test_failed')
    evidence = result['declared_test_evidence']
    assert evidence['status'] == 'valid'
    assert [row['status'] for row in evidence['rules']] == [expected, 'not_fully_selected']
    assert evidence['rules'][1]['missing_test_files'] == ['tests/test_validate.py']
    persisted = json.loads(Path(result['receipt']).read_text())
    assert persisted['declared_test_evidence'] == evidence
    assert persisted['workspace'] == result['workspace']


def test_completion_requires_current_evidence_for_each_matching_rule(tmp_path, monkeypatch):
    root = tmp_path / 'repo'
    root.mkdir()
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    (root / 'tests').mkdir()
    for name in ('lookup', 'validation', 'other'):
        (root / f'tests/test_{name}.py').write_text(f'def test_{name}():\n    assert True\n')
    config = ''.join(f'''
[[test_coverage.rules]]
paths = ["{source}.py"]
tests = ["tests/test_{name}.py"]
complete = true
evidence = "Declared {name} behavior."
''' for name, source in [('lookup', 'cli'), ('validation', 'cli'), ('other', 'other')])
    (root / '.ozagia.toml').write_text(config)
    cli = root / 'cli.py'
    cli.write_text('VALUE = 0\n')
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    subprocess.run(['git', 'add', '.'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture'], cwd=root, check=True)

    cli.write_text('VALUE = 1\n')
    for name in ('lookup', 'validation'):
        project_tests.run_tests(root, {'selection': 'files', 'files': [f'tests/test_{name}.py']}, sys.executable)
        gap = project_tests.completion_evidence_gap(root)
        if name == 'lookup':
            assert gap == 'Missing current passing test evidence for: tests/test_validation.py'
    assert gap is None

    cli.write_text('VALUE = 2\n')
    assert project_tests.completion_evidence_gap(root) == (
        'Missing current passing test evidence for: tests/test_lookup.py, tests/test_validation.py'
    )
