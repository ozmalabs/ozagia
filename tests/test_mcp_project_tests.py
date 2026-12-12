import json
import subprocess
import sys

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
    from pathlib import Path
    assert json.loads(Path(result['receipt']).read_text())['test_status'] == 'test_failed'
