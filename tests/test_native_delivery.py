from contextlib import ExitStack

import pytest

from ozagia.native_workspace import demo_workspace


def click(shell, label):
    item, = [r for r in shell.current['rows'] if r['label'] == label]
    page = shell.open(item['id'])
    assert 'unavailable' not in page['title']
    return page


@pytest.mark.parametrize('concurrent', [False, True])
def test_linked_delivery(concurrent):
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        delivery = click(shell, 'Linked delivery')
        assert 'Issue 42' in delivery['title']
        for label, expected in [('42 · Accept identifiers like a1', 'identifier-rule'),
                                ('Inspect linked session', 'Investigate identifier rules for issue 42'),
                                ('Simulate a question', 'inference_candidate'),
                                ('Explore parser impact', 'test_parser.py::test_name'),
                                ('Review source diff', '+    return bool')]:
            assert expected in str(click(shell, label))
            if label == 'Review source diff':
                original = shell.current['rows'][0]['detail']
                graph = click(shell, 'Trace identifier to its test')
                assert 'test_parser.py::test_name' in str(graph)
                click(shell, 'Edge evidence')
                shell.back()
                restored = shell.back()
                assert restored['rows'][0]['detail'] == original
                assert restored['focus'] == restored['rows'][-1]['id']
            back = shell.back()
            assert back['focus'] == next(r['id'] for r in back['rows'] if r['label'] == label)
        for actor in ['Bea', 'Cy']:
            click(shell, 'Review as ' + actor)
            click(shell, 'Approve')
            click(shell, 'Confirm · Approve')
            shell.back()
        click(shell, 'Inspect integration')
        click(shell, 'Create new local Pack')
        assert 'Verified local Pack' in str(click(shell, 'Confirm · Create new local Pack'))
        shell.back()
        receipt = click(shell, 'Verify integration receipt')
        owner = shell.controllers['delivery']
        assert owner.head in str(receipt)
        click(shell, 'Record on issue 42')
        shell.back()
        assert 'Recorded on issue 42' not in str(shell.current)
        click(shell, 'Record on issue 42')
        if concurrent:
            owner.store.append_event('parser', 'note.added', {'text': 'new evidence'})
            row, = [r for r in shell.current['rows'] if r['label'] == 'Confirm recording']
            assert 'unavailable' in shell.open(row['id'])['title']
            assert not any(r.payload.get('kind') == 'delivery.integrated' for r in owner.store.materialize().records)
            return
        assert 'Recorded on issue 42' in str(click(shell, 'Confirm recording'))
        shell.back()
        assert 'Record on issue 42' not in str(click(shell, 'Verify integration receipt'))
        state = owner.store.materialize()
        assert sum(r.payload.get('kind') == 'delivery.integrated' for r in state.records) == 1
        assert state.work['identifier-rule'].state == 'queued' and not state.attempts
        assert len(list(owner.directory.glob('integrated-*.ozma'))) == 1
        shell.back()
        if owner.expected:
            click(shell, 'Inspect Git publication')
            click(shell, 'Publish to disposable main')
            assert owner.publication.result is None
            published = click(shell, 'Confirm · Publish to disposable main')
            commit = owner.publication.result['commit']
            assert commit in str(published)
            click(shell, 'Verify publication again')
            assert commit in str(click(shell, 'Confirm · Verify publication again'))
            shell.back()
            click(shell, 'Local releases')
            assert 'Cannot preview' in shell.submit('main')['title']
            shell.submit('v1.2.3')
            click(shell, 'Create local tag v1.2.3')
            click(shell, 'Cancel')
            click(shell, 'Create local tag v1.2.3')
            result = click(shell, 'Confirm · Create local tag v1.2.3')
            assert 'Verified release' in result['title'] and commit in str(result)
            shell.back()
            assert 'Verified release' in click(shell, 'v1.2.3')['title']


def test_expired_delivery_clears_context():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        view = shell.browse('delivery')
        owner = shell.controllers['delivery']
        owner.store.revise_intent('parser', 'changed', reason='new scope', expected_revision=1)
        result = shell.open(view['rows'][0]['id'])
        assert 'unavailable' in result['title'] and owner.head not in str(result)
        with pytest.raises(ValueError):
            shell.open(view['rows'][1]['id'])
