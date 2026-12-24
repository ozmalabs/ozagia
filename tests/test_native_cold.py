import json
import os
from types import SimpleNamespace

import pytest

from scripts import native_cold as cold


def test_nearest_rank_and_raw_order():
    rows = [dict(elapsed_ns=i * 1_000_000, peak_rss_kib=101 - i) for i in range(100, 0, -1)]
    report = cold.summarize(rows)
    assert report['p95_ms'] == 95
    assert report['p95_peak_rss_kib'] == 95
    assert report['max_peak_rss_kib'] == 100
    assert report['samples'][0]['elapsed_ns'] == 100_000_000
    assert cold.summarize(rows[:1])['p95_ms'] == 100


def test_invocation_boundary_and_sanitization(tmp_path, monkeypatch):
    events = []

    def start():
        events.append('start')
        return 123

    def run(command, **kwargs):
        events.append('launch')
        assert command[:2] == [cold.sys.executable, '-c']
        assert command[-2:] == ['--root', '.']
        assert kwargs['cwd'] == tmp_path
        assert kwargs['env']['QT_QPA_PLATFORM'] == 'xcb'
        assert 'OZAGIA_NATIVE_TEST_PNG' not in kwargs['env']
        return SimpleNamespace(stdout='registry 3123 456\n', stderr='private', returncode=0)

    monkeypatch.setenv('OZAGIA_NATIVE_TEST_PNG', 'private.png')
    monkeypatch.setattr(cold, 'perf_counter_ns', start)
    monkeypatch.setattr(cold.subprocess, 'run', run)
    assert cold.launch(tmp_path, 'registry') == {'elapsed_ns': 3000, 'peak_rss_kib': 456}
    assert events == ['start', 'launch']


@pytest.mark.parametrize('output', ['demo_board 123 456', 'registry 100 456', 'registry 123 0'])
def test_refuse_wrong_frame_or_bad_sample(tmp_path, monkeypatch, output):
    monkeypatch.setattr(cold, 'perf_counter_ns', lambda: 100)
    monkeypatch.setattr(cold.subprocess, 'run', lambda *a, **kw: SimpleNamespace(returncode=0, stdout=output))
    with pytest.raises(RuntimeError, match='invalid startup'):
        cold.launch(tmp_path, 'registry')


def test_refuse_external_state_before_seed(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path))
    with pytest.raises(ValueError, match='overrides'):
        cold.measure(1)
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires built Qt host under Xvfb')
def test_fresh_qt_frames():
    report = cold.measure(1)
    assert set(report['cases']) == {'registry', 'local_board', 'demo_board'}
    for case in report['cases'].values():
        sample, = case['samples']
        assert sample['elapsed_ns'] > 0 and sample['peak_rss_kib'] > 0
    assert 'Atlas' not in json.dumps(report)
