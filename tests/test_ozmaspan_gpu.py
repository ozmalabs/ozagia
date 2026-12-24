import json
import subprocess
from unittest.mock import Mock

import pytest

from ozagia import native_gpu
from ozagia.core.ozmaspan import SCHEMA
from ozagia.core.ozmaspan_resource import resource


@pytest.fixture
def event():
    return dict(schema=SCHEMA, source='nvidia-smi', epoch='test', id='sample', occurrence='o',
                attempt='a', graph=dict(owner='local', id='sensors', revision='r1'), edge='observe',
                actor='device', direction='forward', purpose='observation', phase='completed',
                basis='observed', coverage='partial', time_ns='1', observed_ns='1', predecessors=[])


@pytest.fixture
def query(monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout='0, 7, 9.58, 47\n'))
    monkeypatch.setattr(native_gpu.subprocess, 'run', run)
    return run


def test_one_selected_gpu(query, event, monkeypatch):
    monkeypatch.setattr(native_gpu.time, 'time_ns', lambda: 123 if query.called else 2)
    rows = native_gpu.read(3, event)
    query.assert_called_once_with(
        ['nvidia-smi', '--id=3', '--query-gpu=utilization.gpu,utilization.memory,power.draw,temperature.gpu',
         '--format=csv,noheader,nounits'], check=True, timeout=5, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, encoding='ascii')
    assert event['id'] == 'sample' and event['time_ns'] == '1'
    assert rows == [dict(schema='org.ozma.span.resource/1', device='gpu0', metric=metric, value=value,
                         unit=unit, window_ns=None, observation=dict(event, id='sample.' + metric,
                                                                    time_ns='123', observed_ns='123'))
                    for metric, value, unit in [('gpu.busy', '0', '%'), ('gpu.memory_busy', '7', '%'),
                                                ('power.draw', '9.58', 'W'), ('temperature', '47', 'Cel')]]


def test_unavailable(query, event):
    query.return_value.stdout = 'N/A, [N/A], [Not Supported], 0\n'
    assert [(r['metric'], r['value']) for r in native_gpu.read(0, event)] == [('temperature', '0')]
    query.return_value.stdout = ', , N/A, N/A\n'
    assert native_gpu.read(0, event) == []


@pytest.mark.parametrize('output', ['', '1,2,3', '1,2,3,4\n5,6,7,8', '101,0,0,0', '0,0,nan,0'])
def test_invalid_response(query, event, output):
    query.return_value.stdout = output
    with pytest.raises(ValueError):
        native_gpu.read(0, event)


@pytest.mark.parametrize('index', [False, -1, '0,1', None])
def test_requires_selection(query, event, index):
    with pytest.raises(ValueError):
        native_gpu.read(index, event)
    query.assert_not_called()


@pytest.mark.parametrize('error', [FileNotFoundError(), subprocess.TimeoutExpired('private', 5),
                                   subprocess.CalledProcessError(1, 'private')])
def test_query_failure(query, event, error):
    query.side_effect = error
    with pytest.raises(ValueError, match='^GPU sensor query unavailable$'):
        native_gpu.read(0, event)


def test_private_cli(query, tmp_path, capsys):
    path = tmp_path / 'private.json'
    args = ['--owner', 'local', '--graph', 'sensors', '--revision', 'r1', '--edge', 'observe',
            '--capture', str(path)]
    with pytest.raises(SystemExit):
        native_gpu.main(args)
    query.assert_not_called()
    args += ['--index', '3']
    native_gpu.main(args)
    assert path.stat().st_mode & 0o777 == 0o600
    rows = json.loads(path.read_text())
    assert len(rows) == 4 and [resource(row) for row in rows] == rows
    assert rows[0]['observation']['graph'] == dict(owner='local', id='sensors', revision='r1')
    assert json.loads(capsys.readouterr().out)['power.draw'] == ['9.58', 'W']
    with pytest.raises(SystemExit):
        native_gpu.main(args)
    assert json.loads(path.read_text()) == rows
