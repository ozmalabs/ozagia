import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ozagia import native_workload_span as span
from ozagia.core.ozmaspan import Traversal


PIN = dict(owner='local', id='fixture', revision='v1')
ARGS = ['--owner', 'local', '--graph', 'fixture', '--revision', 'v1', '--edge', 'overwrite']


@pytest.mark.parametrize('args', [ARGS, ['--run-synthetic', *ARGS, '--command', 'true'],
                                  ['--run-synthetic', *ARGS[:-2]], ['--run-synthetic', *ARGS, '--graph', '../a']])
def test_explicit_opt_in_and_metadata_only(monkeypatch, args):
    monkeypatch.setattr(span, 'capture', lambda **kw: pytest.fail('unexpected capture'))
    with pytest.raises(SystemExit) as error:
        span.main(args)
    assert error.value.code == 2


@pytest.mark.skipif(not hasattr(os, 'memfd_create') or not Path('/proc/self/io').exists(), reason='Linux fixture')
def test_live_fixture():
    report = json.loads(subprocess.check_output(
        [sys.executable, '-m', 'ozagia.native_workload_span', '--run-synthetic', *ARGS], timeout=20))
    a, b = report['hardware']
    reading = span.measure(a, b, max_interval_ns=5_000_000_000)
    assert reading['bytes'] == int(report['wchar_delta']) == 64 * 1024**2
    assert reading['utilization'] is None
    cpu, elapsed = int(report['cpu_ns']), int(report['elapsed_ns'])
    assert cpu > 0 and elapsed > 0
    rows = [a, b]
    if cpu <= elapsed:
        gauge = span.resource(report['gauge'])
        assert gauge['window_ns'] == str(elapsed)
        assert float(gauge['value']) == pytest.approx(100 * cpu / elapsed)
        rows.append(gauge)
    else:
        assert report['gauge'] is None
    events = [row['observation'] for row in rows]
    Traversal(events, finalized=True)
    assert all(e['graph'] == PIN and e['edge'] == 'overwrite' for e in events)
    assert len({row['device'] for row in rows}) == 1


@pytest.mark.parametrize('after', ['0', '67108875'])
def test_reject_reset_or_extra_writes(monkeypatch, after):
    values = iter(['10', after])
    monkeypatch.setattr(span, '_wchar', lambda: next(values))
    monkeypatch.setattr(os, 'listdir', lambda path: ['self'])
    monkeypatch.setattr(os, 'memfd_create', lambda name: 123, raising=False)
    monkeypatch.setattr(os, 'close', lambda fd: None)
    monkeypatch.setattr(span, '_work', lambda fd: 67108864)
    with pytest.raises(ValueError, match='Unverified'):
        span.capture(graph=PIN, edge='overwrite')
