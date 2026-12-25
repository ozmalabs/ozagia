import json
import os

import pytest

from ozagia import native_why as why
from ozagia.core.performance_inquiry import inquire, summarize


def test_explanation():
    request = why.demo()
    answer = inquire(request)
    assert answer['status'] == 'regressed' and answer['target_status'] == 'missed'
    assert answer['delta_ns'] == 400000000 and answer['baseline_occurrence'] == 'open2'
    assert answer['estimate']['predicted_ns'] == 280000000
    assert answer['changes'][0]['refs'] == ['example-change']
    assert 'unverified' in summarize(answer)
    request['changes'][0]['after'] = 'other'
    request['tolerance_pct'] = 400
    result = inquire(request)
    assert result['changes'][0]['refs'] == []
    assert result['status'] == 'within-tolerance' and result['target_status'] == 'missed'
    assert not result['candidates']


@pytest.mark.parametrize('change', [dict(environment='other'), dict(workload='different'), dict(at_ns=4000000000),
                                   dict(finalized=False)])
def test_comparability(change):
    request = why.demo()
    request['history'][1].update(change)
    result = inquire(request)
    assert result['excluded'] == 1 and result['status'] == 'unknown' and not result['candidates']


def test_no_false_attribution():
    request = why.demo()
    request['current']['intervals'][0]['end_ns'] -= 100000000
    assert not inquire(request)['candidates']
    request['current']['events'].pop(0)
    assert inquire(request)['status'] == 'unknown'
    request = why.demo()
    request['history'][1] = request['history'][0]
    with pytest.raises(ValueError, match='Reused'):
        inquire(request)


def test_branches():
    request = why.demo()
    current = request['current']
    current['events'][1]['predecessors'] = []
    current['events'][2]['predecessors'].append('fixture/run4/acquire')
    current['intervals'][1].update(start_ns=0, end_ns=400000000)
    current['intervals'][2].update(start_ns=440000000, end_ns=460000000)
    assert inquire(request)['estimate']['predicted_ns'] == 420000000
    current['intervals'][1]['end_ns'] = 440000000
    answer = inquire(request)
    assert answer['current']['ambiguous'] and not answer['candidates']


def test_measured_baseline():
    request = why.demo()
    intervals = request['history'][1]['intervals']
    intervals[1]['end_ns'] = intervals[2]['start_ns'] = 75000000
    assert inquire(request)['baseline_by_kind'] == dict(lock=40000000, io=35000000, presentation=25000000)


@pytest.mark.parametrize('leave', ['back', 'return'])
def test_inspector(leave):
    view = why.demo_controller()
    main = view.view()
    finding = 'Waiting for a lock took 400 ms longer on the critical path.'
    uncertainty = 'The cause is unverified.'
    inquiry = why.presentation(view)
    assert inquiry == dict(kind='investigation', title='Opening a document', current_ns=500000000,
                           baseline_ns=100000000, target_ns=200000000,
                           phases=[dict(kind='lock', current_ns=440000000, baseline_ns=40000000),
                                   dict(kind='io', current_ns=40000000, baseline_ns=40000000),
                                   dict(kind='presentation', current_ns=20000000, baseline_ns=20000000)],
                           finding=finding, uncertainty=uncertainty, estimate_ns=280000000,
                           change='editor r1 → r2', inspect='path:lock', trace='walk')
    detail = view.open(inquiry['inspect'])
    assert 'identity' in {row['id'] for row in detail['rows']}
    assert why.presentation(view) == dict(kind='observation', title='Acquire lock', current_ns=440000000,
                                          baseline_ns=40000000, finding=finding, uncertainty=uncertainty)
    returned = view.back() if leave == 'back' else view.open('return')
    assert returned == dict(main, focus='path:lock')
    assert why.presentation(view) == inquiry
    with pytest.raises(ValueError):
        view.open('path:gpu')
    trace = view.open(inquiry['trace'])
    assert why.presentation(view) is None
    assert view.open('visit:0') == detail
    assert why.presentation(view) is None
    returned = view.back() if leave == 'back' else view.open('return')
    assert returned == dict(trace, focus='visit:0')
    assert view.back() == dict(main, focus='walk')
    assert view.back() is None


def test_direct_candidate_predecessor():
    request = why.demo()
    intervals = request['current']['intervals']
    intervals[0]['end_ns'] = intervals[1]['start_ns'] = 40000000
    view = why.InquiryView(dict(inquire(request), origin='local capture'), request)
    main = view.view()
    assert why.presentation(view) is None
    detail = view.open('path:io')
    view.open('visit:0')
    assert view.back() == dict(detail, focus='visit:0')
    assert view.back() == dict(main, focus='path:io')


def test_delta_history(tmp_path):
    from ozagia.integrations.ozma._delta.delta_changes import Changes, Ledger
    changes = Changes(Ledger(tmp_path / 'history.db'), 'lab',
                      authorize=lambda actor, *_: actor in ('maker', 'reviewer'), admit=lambda *_: True)
    changes.create('maker', 'policy', 'policy', dict(reviewers=['reviewer'], quorum=1))
    first = changes.create('maker', 'editor', 'setting', dict(rate=1), policy='policy')
    proposal = changes.propose('maker', 'update', 'editor', first, 'increase', dict(rate=2))
    changes.review('reviewer', 'update', proposal, True)
    last = changes.read('maker', 'editor')['point']
    request = why.demo()
    for prior in request['history']:
        prior['pins']['editor'] = first
    request['current']['pins']['editor'] = last
    change, = why.with_delta(request, changes, 'maker')['changes']
    assert change['versions'] == [1, 2] and change['refs'] == [first, last]
    with pytest.raises(PermissionError):
        why.with_delta(request, changes, 'other')


def test_local_measurements(tmp_path, capsys):
    text = tmp_path / 'private.txt'
    text.write_text('private document contents\n' * 100)
    for i in range(4):
        output = tmp_path / f'capture{i}'
        args = ['--measure-text', str(text), '--environment', 'workstation', '--json', '--save', str(output)]
        if i:
            args.extend(['--previous', str(tmp_path / f'capture{i-1}')])
        why.main(args)
        report = json.loads(capsys.readouterr().out)
        assert report['history_count'] == i
        assert 'private' not in output.read_text()
        if os.name == 'posix':
            assert output.stat().st_mode & 0o077 == 0
    assert report['status'] in ('within-tolerance', 'regressed')
    with pytest.raises(SystemExit):
        why.main(args)
    text.write_text('different contents')
    why.main(['--measure-text', str(text), '--environment', 'workstation', '--previous', str(output), '--json'])
    assert json.loads(capsys.readouterr().out)['status'] == 'unknown'


def test_host(monkeypatch, capsys):
    from ozagia import native_pressure
    monkeypatch.setattr(native_pressure, 'capture', lambda: [dict(resource='io', kind='some', stall_us=5, elapsed_us=10)])
    why.main(['--host', '--json'])
    data = json.loads(capsys.readouterr().out)
    assert data['status'] == 'unknown' and data['pressure_ppm'] == {'io.some': 500000}
    with pytest.raises(SystemExit):
        why.main(['delete project', '--demo'])


def test_private_studio(tmp_path, capsys):
    out = tmp_path / 'view'
    why.main(['--demo', '--studio', str(out), '--json'])
    assert json.loads(capsys.readouterr().out)['status'] == 'regressed'
    overlay = (out / 'overlay.json').read_text()
    assert 'fixture' not in overlay and len(json.loads(overlay)['visits']) == 3
    with pytest.raises(SystemExit):
        why.main(['--demo', '--studio', str(out)])


@pytest.mark.skipif(os.environ.get('OZAGIA_NATIVE_TEST') != '1', reason='Qt host')
def test_native(monkeypatch):
    native = why.run_native
    monkeypatch.setattr(why, 'run_native', lambda ws: native(ws, keys=iter(['render'])))
    why.main(['--demo'])
