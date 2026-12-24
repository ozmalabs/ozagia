import json

import pytest

from ozagia import native_host_sensors as host, native_ozmaspan as ui
from ozagia.core.ozmaspan_journal import Journal
from ozagia.core.ozmaspan_resource import resource


@pytest.fixture
def readings(tmp_path, monkeypatch):
    (tmp_path / 'stat').write_text('cpu 1 1 1 1 1 1 1 1 100 200\n')
    (tmp_path / 'meminfo').write_text('MemAvailable: 10 kB\n')
    monkeypatch.setattr(host.time, 'sleep', lambda _: (tmp_path / 'stat').write_text('cpu 2 2 2 2 2 2 2 2 300 500\n'))
    return host.capture('machine', dict(owner='local', id='hardware', revision='r1'), 'observe', 1000, root=tmp_path)


def test_replay(readings, tmp_path, monkeypatch):
    assert [r['value'] for r in readings] == ['62.500000', '10240']
    path = tmp_path / 'samples.db'
    journal = Journal.create(path, {'lab': 'owner'})
    for r in readings:
        journal.append('lab', 'owner', r)
    occurrence = readings[0]['observation']['occurrence']
    assert Journal(path).records('lab', 'owner', occurrence) == readings
    with pytest.raises(ValueError, match='Conflicting'):
        journal.append('lab', 'owner', dict(readings[0], value='10'))
    journal.revoke('lab', 'owner')
    with pytest.raises(PermissionError):
        journal.records('lab', 'owner', occurrence)
    capture = tmp_path / 'test.json'
    capture.write_text(json.dumps(readings))
    views = []
    monkeypatch.setattr(ui, 'run_terminal', lambda ws: views.append(str(ws.current)))
    ui.main([str(capture), '--terminal'])
    assert '62.500000 %' in views[0] and '10240 By' in views[0]


@pytest.mark.parametrize('change', [dict(unit='W'), dict(value='100.01'), dict(value='NaN'),
                                    dict(metric='load'), dict(window_ns='0'), dict(value='-1')])
def test_invalid(readings, change):
    with pytest.raises(ValueError):
        resource(readings[0] | change)
