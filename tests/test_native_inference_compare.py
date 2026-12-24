from contextlib import ExitStack

import pytest

from ozagia import native_host, native_inference as ui


@pytest.fixture
def demo():
    with ExitStack() as stack:
        yield ui.demo_controller(stack)


def board(view):
    assert view['layout'] == 'board' and view['show_details']
    rows = native_host._rows(view)
    assert len(rows) <= native_host._page_size(rows, True)
    assert {r['group'] for r in view['rows']} == {'Scenario A', 'Scenario B'}
    return {r['id']: r for r in view['rows']}


def test_compare_independent_controls_and_back(demo, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('comparison attempted an assignment or service operation')

    monkeypatch.setattr(ui.LocalAssignmentOwner, 'assign', forbidden)
    monkeypatch.setattr(ui.AgentService, 'handle', forbidden)
    initial = demo.view()['rows']
    assert [r['id'] for r in initial[:2]] == ['route', 'task']
    rows = board(demo.open('compare'))
    assert rows['A:route']['label'] == 'inference_candidate'
    assert 'Max cost 0.6 · edge/code' in rows['A:route']['detail']
    assert 'If edge/code fails: blocked' in rows['A:fallback']['detail']
    assert 'cloud/fast: mandatory pin cannot satisfy host-only' in rows['A:excluded']['detail']
    assert 'availability is not verified' in rows['A:excluded']['detail']
    assert 'host-only' in rows['B:route']['detail']
    assert 'exact pin required' in rows['B:fallback']['detail']
    assert board(demo.open('reserve')) == rows
    assert board(demo.open('B:pin'))['B:route']['label'] == 'blocked'
    changed = demo.open('B:pin')
    assert changed['focus'] == 'B:pin'
    assert 'Price unknown' in board(changed)['B:route']['detail']
    assert board(changed)['A:route'] == rows['A:route']
    assert board(demo.open('B:pin'))['B:route'] == dict(rows['A:route'], id='B:route', group='Scenario B')
    assert board(demo.open('B:evidence'))['B:route']['label'] == 'reuse_evidence'
    assert board(demo.open('A:task'))['A:route']['label'] == 'local_inference_candidate'
    review = board(demo.open('A:task'))
    assert 'lacks required capability' in review['A:excluded']['detail']
    assert review['B:route']['label'] == 'reuse_evidence'
    parent = demo.back()
    assert parent['focus'] == 'compare' and parent['rows'] == initial
    assert not list(demo._owner().recover())


def test_compare_shared_hold_and_stale_revision(demo):
    demo.open('budget')
    demo.open('reserve')
    demo.back()
    before = list(demo._owner().recover())
    demo.open('catalog')
    demo.open('deployment:edge/code')
    demo.back()
    rows = board(demo.open('compare'))
    for side in 'AB':
        assert 'Shared budget' in rows[side + ':route']['detail']
    assert list(demo._owner().recover()) == before
    demo.back()
    demo.open('revision')
    demo.open('compare')
    stale = board(demo.open('B:evidence'))
    for side in 'AB':
        assert 'Stale catalog' in stale[side + ':route']['detail']
        assert side + ':excluded' not in stale
        assert side + ':fallback' not in stale
