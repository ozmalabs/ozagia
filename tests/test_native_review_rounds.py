from contextlib import ExitStack

from ozagia.native_workspace import demo_workspace


def test_dropped_rpc_vote_reply_reopens_original_ledger(monkeypatch):
    from ozagia.native_forge_transport import _ReviewClient
    review = _ReviewClient.review

    def lost(self, *args, **kwargs):
        review(self, *args, **kwargs)
        raise ConnectionError('reply dropped')

    monkeypatch.setattr(_ReviewClient, 'review', lost)
    with ExitStack() as stack:
        ws = demo_workspace(stack)

        def click(label):
            return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))

        for label in ('Changes', 'Shared review rehearsal', 'Bea · Reviewer',
                      'Add harvest instructions · open', 'Approve', 'Confirm · Approve'):
            click(label)
        assert 'Connection lost' in ws.current['title']
        click('Bea · Reviewer')
        page = click('Add harvest instructions · open')
        assert '1/2 votes: bea' in str(page)
        assert not any(r['label'] == 'Approve' for r in page['rows'])


def test_review_disagreement_and_new_round():
    with ExitStack() as stack:
        ws = demo_workspace(stack)

        def click(label):
            row, = [r for r in ws.current['rows'] if r['label'] == label]
            page = ws.open(row['id'])
            assert 'unavailable' not in page['title']
            return page

        click('Changes')
        click('Shared review rehearsal')
        for actor, decision in [('Bea', 'Approve'), ('Cy', 'Request changes')]:
            click(actor + ' · Reviewer')
            click('Add harvest instructions · open')
            click(decision)
            click('Confirm · ' + decision)
            if actor == 'Cy':
                page = click('Review status')
                assert 'Changes requested by cy' in str(page)
                assert 'Approved' in str(page)
                ws.back()
            ws.back()
            ws.back()
        click('Revise as Ada')
        assert 'Propose revised' not in str(ws.submit(' '))
        ws.submit('Pick only ripe apples.')
        assert 'Pick only ripe apples.' in str(click('Propose revised instructions'))
        click('Cancel')
        click('Propose revised instructions')
        click('Confirm · Propose revised instructions')
        click('Bea · Reviewer')
        review = click('Revise harvest instructions · open')
        assert '0/2 votes' in str(review) and 'Approve' not in str(review)
        assert '+Pick only ripe apples.' in str(click('Review changes'))
        ws.back()
        ws.back()
        ws.back()
        click('Run fixture check')
        click('Confirm · Run fixture check')
        click('Bea · Reviewer')
        assert 'Approve' in str(click('Revise harvest instructions · open'))


def test_competing_replacement_invalidates_confirmation():
    with ExitStack() as stack:
        ws = demo_workspace(stack)
        ws.browse('changes')
        owner = ws.controllers['changes']

        def click(label):
            return ws.open(next(row['id'] for row in ws.current['rows'] if row['label'] == label))

        click('Shared review rehearsal')
        author = owner._client('ada')
        state = author.view()
        rejected = owner._client('cy').review(state['items'][0]['point'], approve=False)
        ws.browse('changes')
        click('Revise as Ada')
        ws.submit('Stale revision')
        click('Propose revised instructions')
        point = author.propose({'file:README.md': b'Harvest\nOther instructions'},
                               base=state['base'], title='Competing edit', issue='issue:7',
                               session='session:3', replaces=rejected)
        assert 'unavailable' in click('Confirm · Propose revised instructions')['title']
        items = author.view()['items']
        assert len(items) == 2 and items[-1]['point'] == point
