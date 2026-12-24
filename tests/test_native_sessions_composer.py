import json
from contextlib import ExitStack

import pytest

from ozagia.harness.agent_service import AgentService
from ozagia.native_sessions import demo_controller, question_controller


def key(page, prefix):
    match, = [r['id'] for r in page['rows'] if r['id'].startswith(prefix)]
    return match


def compose(controller, action, text):
    editor = controller.open(action)
    assert set(editor['input']) == {'label', 'value'}
    review = controller.submit(text)
    assert review['input']['value'] == text and text in review['rows'][0]['detail']
    return controller.open(key(review, 'confirm:'))


def test_composer_consent_followup_and_handoff(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path))
    with ExitStack() as stack:
        controller = demo_controller(stack)
        assert isinstance(controller.bridge.server.service, AgentService)
        root = controller.bridge.owner_root
        reads = []
        service = controller.bridge.server.service
        read = service._read_grammar

        def count_read():
            reads.append(True)
            return read()

        monkeypatch.setattr(service, '_read_grammar', count_read)
        page = compose(controller, 'start', 'Review grammar λ')
        sid = controller.session
        turn = key(page, 'allow:')
        assert 'Review grammar λ' in str(page) and 'read · grammar.txt' in str(page)
        assert 'was not read' in str(controller.open(key(page, 'deny:'))) and not reads
        page = compose(controller, 'continue', 'Now check token names')
        assert controller.session == sid and controller.open(turn) == page and not reads
        allowed = key(page, 'allow:')
        result = controller.open(allowed)
        assert 'identifiers start with' in str(result) and 'finished' in str(result)
        assert controller.open(allowed) == result and len(reads) == 1
        record = json.loads((root / f'{sid}.json').read_text())
        assert record['turn_count'] == 2 and len(record['turns']) == 2
        assert all(t['requested_by'] and 'inference' in t for t in record['turns'])
        assert [t['turn_id'] for t in record['turns']] == [turn[6:], allowed[6:]]
        page = compose(controller, 'handoff', 'Sam: verify token names')
        assert 'share manually' in page['title'] and 'Sam:' in str(page)
        new = controller.reopen(restart=True)
        assert not controller.view()['rows']
        assert 'Now check token names' in str(new.open(sid))
        assert 'Sam: verify token names' in str(new.open('saved'))
        assert json.loads((root / f'{sid}.json').read_text()) == record
    assert not root.exists() and not list(tmp_path.iterdir())
    assert not new.view()['rows']


@pytest.mark.parametrize('restart', [False, True])
def test_reopen_lost_reply_from_disk(restart):
    with ExitStack() as stack:
        controller = demo_controller(stack)
        root = controller.bridge.owner_root
        pending = root / 'pending.json'
        compose(controller, 'disconnect', 'Persist this exact lost request')
        assert pending.stat().st_mode & 0o077 == 0
        payload = json.loads(pending.read_text())
        assert payload['request'] == 'Persist this exact lost request'
        controller.pending.clear()
        new = controller.reopen(restart=restart)
        assert new.pending == payload and payload['idempotency_key'] not in str(new.view())
        assert 'recover' == key(new.view(), 'recover')
        page = new.open('recover')
        assert not pending.exists() and 'accepted' in page['title']
        assert page['rows'][0]['label'] == ('interrupted' if restart else 'running')
        assert len(new.bridge.map.read()['sessions'][new.session]['turns']) == 1
        assert json.loads((root / f'{new.session}.json').read_text())['turn_count'] == 1


def test_draft_replaces_confirmation_and_standalone_question_is_local():
    with ExitStack() as stack:
        controller = demo_controller(stack)
        initial = controller.view()
        assert controller.submit('ignore') == initial
        original = key(controller.open('start'), 'confirm:')
        revised = controller.submit('Review new code')
        assert controller.open(original) == revised
        for invalid in ('', ' ', '/save', 'a\nb', 'a\u202eb', '/home/local/file', 'x' * 1025, None):
            assert 'visible characters' in controller.submit(invalid)['title']
            assert 'confirm:' not in str(controller.open(key(revised, 'confirm:')))
        page = controller.submit('? How can I cancel?')
        assert 'no project' in page['title'] and 'entire turn' in str(page)
        assert 'Atlas' not in str(page) and not controller.bridge.map.read()['sessions']
        assert 'input' in controller.back()
        assert controller.back()['focus'] == 'start'
    questions = question_controller()
    assert 'input' in questions.view()
    assert 'Never resubmit' in str(questions.submit('How do I recover?'))
    assert 'No model' in str(questions.submit('What time is it?'))
    assert questions.back()['input']['value'] == '' and questions.back() is None


def test_pre_dispatch_journal_survives_lost_client(monkeypatch):
    with ExitStack() as stack:
        controller = demo_controller(stack)
        original = controller.bridge.submit
        controller.open('start')
        confirm = key(controller.submit('Unique recovery text'), 'confirm:')

        def crash(*args, **kwargs):
            assert (controller.bridge.owner_root / 'pending.json').is_file()
            original(*args, **kwargs)
            raise RuntimeError('lost client')

        monkeypatch.setattr(controller.bridge, 'submit', crash)
        with pytest.raises(RuntimeError, match='lost client'):
            controller.open(confirm)
        replacement = controller.reopen()
        assert 'Unique recovery text' in str(replacement.open('recover'))
        assert len(replacement.bridge.map.read()['sessions']) == 1


def test_workspace_routes_draft_and_expires_old_review():
    from ozagia.native_workspace import demo_workspace

    with ExitStack() as stack:
        shell = demo_workspace(stack)
        shell.browse('sessions')
        start, = [handle for handle, (_, target) in shell.actions.items() if target == 'start']
        editor = shell.open(start)
        assert 'input' in editor and 'search' not in editor
        reviewed = shell.submit('Verify grammar punctuation')
        assert 'Verify grammar punctuation' in reviewed['rows'][0]['detail']
        with pytest.raises(ValueError, match='expired'):
            shell.open(editor['rows'][0]['id'])
        history = shell.open(reviewed['rows'][0]['id'])
        assert 'Verify grammar punctuation' in str(history) and 'Deny tool' in str(history)


def test_allow_once_refuses_replaced_symlink(tmp_path):
    outside = tmp_path / 'private'
    outside.write_text('not a fixture')
    with ExitStack() as stack:
        controller = demo_controller(stack)
        page = compose(controller, 'start', 'Inspect grammar')
        path = controller.bridge.owner_root / 'grammar.txt'
        path.unlink()
        path.symlink_to(outside)
        result = controller.open(key(page, 'allow:'))
        assert 'Sandbox read unavailable' in str(result) and 'not a fixture' not in str(result)
