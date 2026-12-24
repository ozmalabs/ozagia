from contextlib import ExitStack

from ozagia.native_sessions import demo_controller


def test_archive_survives_service_replacement_without_deleting_transcript():
    with ExitStack() as stack:
        owner = demo_controller(stack)
        sid = owner.view()['rows'][0]['id']
        before = owner.open(sid)
        inbox = owner.open('archive')
        assert sid not in [r['id'] for r in inbox['rows']]
        owner = owner.reopen(restart=True)
        assert sid not in [r['id'] for r in owner.view()['rows']]
        assert sid in [r['id'] for r in owner.open('archived')['rows']]
        archived = owner.open(sid)
        assert archived['rows'][:4] == before['rows'][:4]
        assert 'continue' not in [r['id'] for r in archived['rows']]
        assert sid in [r['id'] for r in owner.open('restore')['rows']]
        assert owner.open(sid)['rows'] == before['rows']
