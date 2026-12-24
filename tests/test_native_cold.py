import json
import os
import sqlite3
from contextlib import ExitStack, closing
from types import SimpleNamespace

import pytest

from scripts import native_cold as cold


def test_demo_only_skips_local_seed(monkeypatch):
    monkeypatch.setattr(cold, 'seed', lambda root: pytest.fail('unexpected local fixture'))
    monkeypatch.setattr(cold, 'launch', lambda root, case: dict(elapsed_ns=1, peak_rss_kib=1))
    report = cold.measure(2, case='demo_board')
    assert list(report['cases']) == ['demo_board']
    assert len(report['cases']['demo_board']['samples']) == 2


def test_demo_ledger_reopens_complete_and_private():
    from ozagia.core.outcomes import OutcomeStore
    from ozagia.native_projects import demo_controller

    with ExitStack() as stack:
        first = demo_controller(stack)
        second = demo_controller(stack)
        assert first._root != second._root
        for board in (first, second):
            store = OutcomeStore(board._root / 'project')
            records = store.materialize().records
            assert [r.payload['kind'] if r.event == 'event.appended' else r.event for r in records] == [
                'intent.submitted', 'project.linked', 'work.added', 'work.added',
                'project_work.person_assigned', 'project_work.priority_set',
                'project_work.blocker_recorded', 'project_work.evidence_attached',
                'project_work.journey_defined',
            ]
            ledger = store.directory / 'ozmadelta.sqlite3'
            assert ledger.is_relative_to(board._root)
            assert ledger.stat().st_mode & 0o077 == 0
            # Read before delta_head(), which can repair missing projection rows.
            with closing(sqlite3.connect(ledger)) as db:
                rows = db.execute('SELECT seq, hash FROM ozagia_events ORDER BY seq').fetchall()
            assert rows == [(r.seq, r.record_hash) for r in records]
    assert not first._root.exists() and not second._root.exists()


def test_demo_ledger_lifetime_and_owner_error(tmp_path):
    from ozagia.core.outcomes import OutcomeStore
    from ozagia.native_demo_ledger import keep_ledger_open

    store = OutcomeStore(tmp_path)
    store.submit_intent('Example', intent_id='demo')
    wal = store.directory / 'ozmadelta.sqlite3-wal'
    with pytest.raises(ValueError, match='seed failed'), keep_ledger_open(store.directory):
        store.link_project('demo', 'launch')
        assert wal.stat().st_size > 0
        raise ValueError('seed failed')
    assert not wal.exists()
    assert store.materialize().cursor == 2


def test_demo_ledger_is_optional(tmp_path):
    from ozagia.native_demo_ledger import keep_ledger_open

    path = tmp_path / 'ozmadelta.sqlite3'
    with keep_ledger_open(tmp_path):
        assert not path.exists()
    path.write_bytes(b'broken projection')
    with keep_ledger_open(tmp_path):
        assert path.read_bytes() == b'broken projection'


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
