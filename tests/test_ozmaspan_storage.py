import json
from types import SimpleNamespace

import pytest

from ozagia import native_storage as storage
from ozagia.core.ozmaspan_hardware import measure


GRAPH = dict(owner='local', id='storage', revision='r1')
ARGS = dict(graph=GRAPH, edge='disk', device='host', pool='local', interval_ms=1000)
CLI = '--block disk0 --device host --pool local --owner local --graph storage --revision r1 --edge disk'.split()


@pytest.fixture
def disk(tmp_path, monkeypatch):
    port = tmp_path / 'disk0'
    port.mkdir()
    (port / 'dev').write_text('259:0\n')
    (port / 'diskseq').write_text('9\n')
    first = [10, 2, 100, 80, 12, 1, 200, 150, 5, 80, 500, 1, 0, 10, 1, 3, 4]
    last = [14, 3, 108, 90, 14, 4, 216, 160, 1, 90, 750, 3, 0, 90, 2, 6, 7]

    def write(fields):
        (port / 'stat').write_text(' '.join(map(str, fields)))

    write(first)
    ticks = iter((100, 104, 1000000100, 1000000104))
    clock = SimpleNamespace(monotonic_ns=lambda: next(ticks), time_ns=lambda: 1700000000000000000,
                            sleep=lambda seconds: write(last))
    monkeypatch.setattr(storage, 'time', clock)
    monkeypatch.setattr(storage, 'SYSFS', tmp_path)
    return port, last


@pytest.mark.parametrize('flow,direction,sectors,iops,latency', [
    ('read', 'receive', 8, 4, 2.5), ('write', 'transmit', 16, 2, 5)])
def test_cli_replay(disk, tmp_path, capsys, flow, direction, sectors, iops, latency):
    path = tmp_path / 'private.json'
    storage.main(CLI + ['--flow', flow, '--capture', str(path), '--diagnostics'])
    assert path.stat().st_mode & 0o777 == 0o600
    rows = json.loads(path.read_text())
    assert rows[0]['flow'] == direction and rows[0]['observation']['graph'] == GRAPH
    assert rows[1]['uncertainty_ns'] == '2'
    reading = json.loads(capsys.readouterr().out)
    replay = measure(*rows, max_interval_ns=2000000000)
    assert replay['bytes'] == reading['bytes'] == sectors * 512
    assert replay['bps'] == sectors * 4096 and replay['utilization'] is None
    assert reading['diagnostics'] == dict(iops=iops, await_ms=latency, device_avg_queue_depth=0.25,
                                          device_in_flight=1)


def test_exclusive(disk, tmp_path):
    path = tmp_path / 'existing'
    path.write_text('keep')
    with pytest.raises(SystemExit):
        storage.main(CLI + ['--flow', 'read', '--capture', str(path)])
    assert path.read_text() == 'keep'


@pytest.mark.parametrize('change', ['dev', 'diskseq', 'operations', 'sectors'])
def test_discontinuity(disk, change, monkeypatch, capsys):
    port, last = disk
    if change in ('dev', 'diskseq'):
        value = '259:1' if change == 'dev' else '10'
        monkeypatch.setattr(storage.time, 'sleep', lambda seconds: (port / change).write_text(value))
    else:
        last[0 if change == 'operations' else 2] = 0
    storage.main(CLI + ['--flow', 'read', '--diagnostics'])
    assert json.loads(capsys.readouterr().out) == dict(status='unknown', reason=(
        'reset-or-wrap' if change == 'sectors' else 'discontinuity'))


def test_swap_during_read(disk, monkeypatch):
    generations = iter(('259:0:9:1', '259:0:10:1'))
    monkeypatch.setattr(storage, '_generation', lambda port: next(generations))
    with pytest.raises(ValueError, match='changed during read'):
        storage.capture('disk0', flow='read', **ARGS)


@pytest.mark.parametrize('field,value', [('diskseq', None), ('diskseq', '0'), ('stat', '1 2 3'),
                                         ('stat', '0 0 36028797018963968 ' + '0 ' * 8), ('stat', '-1 ' * 11)])
def test_invalid_sysfs(disk, field, value):
    path = disk[0] / field
    if value is None:
        path.unlink()
    else:
        path.write_text(value)
    with pytest.raises((ValueError, FileNotFoundError)):
        storage.capture('disk0', flow='read', **ARGS)


@pytest.mark.parametrize('block,flow,interval', [('../disk0', 'read', 10), ('disk0', 'both', 10),
                                                ('disk0', 'write', 9), ('disk0', 'read', 60001)])
def test_invalid_request(block, flow, interval):
    with pytest.raises(ValueError):
        storage.capture(block, flow=flow, **dict(ARGS, interval_ms=interval))


@pytest.mark.parametrize('ops,ms,sectors', [(10, 80, 100), (14, 1, 108)])
def test_timing_reset_or_idle(disk, capsys, ops, ms, sectors):
    _, last = disk
    last[0], last[3], last[2], last[10] = ops, ms, sectors, 1
    storage.main(CLI + ['--flow', 'read', '--diagnostics'])
    reading = json.loads(capsys.readouterr().out)
    assert reading['bytes'] == (sectors - 100) * 512
    assert reading['diagnostics']['await_ms'] is None
    assert reading['diagnostics']['device_avg_queue_depth'] is None
