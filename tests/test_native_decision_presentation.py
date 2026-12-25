from contextlib import ExitStack

import pytest

from ozagia.native_decision_presentation import presentation
from ozagia.native_workspace import demo_workspace


@pytest.fixture
def workspace():
    with ExitStack() as stack:
        workspace = demo_workspace(stack)
        assert presentation(workspace) is None
        workspace.browse('decisions')
        yield workspace


def _page(workspace, kind):
    page = presentation(workspace)
    assert page['kind'] == kind
    assert {a['target'] for a in page['actions']} <= {row['id'] for row in workspace.current['rows']}
    assert all(a['style'] in ('primary', 'secondary', 'danger') for a in page['actions'])
    return page


def _activate(workspace, page, label):
    target, = [a['target'] for a in page['actions'] if a['label'] == label]
    workspace.open(target)


def _facts(page):
    return {f['label']: f['value'] for f in page['facts']}


def test_decision_journey(workspace):
    for label, intent, gate in [('Check tests', 'release', 'check-tests'), ('Review source', 'index', 'review-source')]:
        queue = _page(workspace, 'queue')
        _activate(workspace, queue, f'{label} · {intent}')
        detail = _page(workspace, 'decision')
        facts = _facts(detail)
        assert (facts['Project'], facts['Intent'], facts['Gate'], facts['Revision']) == ('Atlas', intent, gate, '1')
        assert facts['Requirement'] == 'Optional'
        assert 'No evidence references' in facts['Evidence']
        assert all(a['style'] != 'danger' for a in detail['actions'])
        _activate(workspace, detail, 'Review rejection')
        for row in workspace.current['rows']:
            row.update(label='Unrelated', detail='Unrelated')
        review = _page(workspace, 'review')
        assert _facts(review) == facts
        assert 'temporary demo journal' in review['consequence']
        assert 'No work will run' in review['consequence']
        assert [a['style'] for a in review['actions']] == ['secondary', 'danger']
        _activate(workspace, review, 'Record demo rejection')
        receipt = _page(workspace, 'receipt')
        assert _facts(receipt) == dict(facts, Status='Rejected', Receipt=workspace.controllers['decisions'].receipt)
        assert 'No work started' in receipt['consequence']
        _activate(workspace, receipt, 'Return to decisions')
    empty = _page(workspace, 'queue')
    assert empty['summary'] == 'No pending decisions.'
    _activate(workspace, empty, 'Return to examples')
    assert presentation(workspace) is None


def test_current_filter_and_clear(workspace):
    workspace.search('release')
    queue = _page(workspace, 'queue')
    assert [a['label'] for a in queue['actions']] == ['Check tests · release']
    assert _facts(queue)['Filter'] == 'release'
    _activate(workspace, queue, 'Check tests · release')
    detail = _page(workspace, 'decision')
    assert _facts(detail)['Intent'] == 'release'
    workspace.back()
    restored = _page(workspace, 'queue')
    assert _facts(restored)['Filter'] == 'release'
    assert len(restored['actions']) == 1
    assert restored['actions'][0]['target'] != queue['actions'][0]['target']
    _activate(workspace, restored, 'Check tests · release')
    _activate(workspace, _page(workspace, 'decision'), 'Review rejection')
    _activate(workspace, _page(workspace, 'review'), 'Record demo rejection')
    _activate(workspace, _page(workspace, 'receipt'), 'Return to decisions')
    empty = _page(workspace, 'queue')
    assert _facts(empty)['Filter'] == 'release'
    assert 'match' in empty['summary']
    _activate(workspace, empty, 'Clear filter')
    assert [a['label'] for a in _page(workspace, 'queue')['actions']] == ['Review source · index']


def test_expired_review_only_offers_cancel(workspace):
    _activate(workspace, _page(workspace, 'queue'), 'Review source · index')
    _activate(workspace, _page(workspace, 'decision'), 'Review rejection')
    controller = workspace.controllers['decisions']
    controller.store.submit_intent('Unrelated change', intent_id='other')
    page = _page(workspace, 'decision')
    assert [a['label'] for a in page['actions']] == ['Cancel']
    _activate(workspace, page, 'Cancel')
    assert controller.receipt is None
