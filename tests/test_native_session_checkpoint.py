import json
from contextlib import ExitStack

import pytest

from ozagia import native_sessions_fixture as fixture
from ozagia.core import gate_policy
from ozagia.native_sessions import demo_controller


def key(page, prefix):
    match, = [r['id'] for r in page['rows'] if r['id'].startswith(prefix)]
    return match


def confirm(controller, action):
    return controller.open(key(controller.open(action), 'confirm:'))


def checkpoint(controller):
    page = confirm(controller, 'start')
    assert 'Allow once and checkpoint' in str(page)
    old = key(page, 'checkpoint:')
    stopped = controller.open(old)
    assert 'Restore checkpoint and continue' in str(stopped)
    assert controller.open(old) == stopped
    return controller.bridge.owner_root / f'{controller.session}.json'


def test_resume_counts_only_remaining_characters_after_restart(monkeypatch):
    calls = []
    count = fixture._count

    def track(text, start, end, letters=0):
        calls.append((start, end, letters))
        return count(text, start, end, letters)

    monkeypatch.setattr(fixture, '_count', track)
    with ExitStack() as stack:
        c = demo_controller(stack)
        (c.bridge.owner_root / 'grammar.txt').write_text('Ab1!λd??')
        path = checkpoint(c)
        first = json.loads(path.read_text())
        source = first['turns'][0]['turn_id']
        assert first['checkpoint']['letters'] == 2 and calls == [(0, 4, 0)]
        stale = key(c.open('resume'), 'confirm:')
        sid = c.session
        c = c.reopen(restart=True)
        page = c.open(sid)
        assert 'Checkpoint saved · 4/8 characters · 2 letters' in str(page)
        assert c.open(stale) == page
        review = c.open('resume')
        assert 'input' not in review and source in str(review) and 'fresh read consent' in str(review)
        assert c.back()['focus'] == 'resume' and json.loads(path.read_text()) == first
        confirmation = key(c.open('resume'), 'confirm:')
        running = c.open(confirmation)
        assert 'Restored 4/8' in str(running) and 'checkpoint:' not in str(running)
        assert c.open('allow:' + source) == c.open(confirmation) == running and len(calls) == 1
        allow = key(running, 'allow:')
        done = c.open(allow)
        assert 'Checkpoint complete · 8/8 characters · 4 letters' in str(done)
        assert c.open(allow) == c.open(confirmation) == done
        assert calls == [(0, 4, 0), (4, 8, 2)]
        result = json.loads(path.read_text())
        assert result['turn_count'] == 2 and 'checkpoint' not in result
        assert result['grammar_result'] == dict(source=source, cursor=8, letters=4)
        c = c.reopen(restart=True)
        assert 'Restore checkpoint and continue' not in str(c.open(sid))
        assert json.loads(path.read_text()) == result


@pytest.mark.parametrize('change', ['file', 'transcript', 'cursor', 'policy', 'archive'])
def test_changed_review_cannot_dispatch(change, monkeypatch):
    with ExitStack() as stack:
        c = demo_controller(stack)
        path = checkpoint(c)
        handle = key(c.open('resume'), 'confirm:')
        if change == 'file':
            (path.parent / 'grammar.txt').write_text('other')
        elif change == 'policy':
            monkeypatch.setattr(c.bridge, '_policy', lambda p: gate_policy.Effective(p, 'new', gate_policy.Policy()))
        elif change == 'archive':
            (path.parent / 'inbox-archive.json').write_text(json.dumps([c.session]))
        else:
            data = json.loads(path.read_text())
            if change == 'cursor':
                data['checkpoint']['cursor'] += 1
            else:
                data['messages'][0][1] = 'replacement'
            path.write_text(json.dumps(data))
        before = path.read_bytes()
        assert 'unavailable' in c.open(handle)['title']
        c.open(handle)
        assert path.read_bytes() == before and not c.pending and not c.bridge.server.service.active


@pytest.mark.parametrize('action', ['deny', 'cancel', 'continue', 'changed', 'restart'])
def test_consumed_checkpoint_never_reopens(action, monkeypatch):
    with ExitStack() as stack:
        c = demo_controller(stack)
        path = checkpoint(c)
        sid = c.session
        reads = []
        service = c.bridge.server.service
        read = service._read_grammar

        def track():
            reads.append(True)
            return read()

        monkeypatch.setattr(service, '_read_grammar', track)
        running = confirm(c, 'continue' if action == 'continue' else 'resume')
        assert not reads
        if action == 'restart':
            c = c.reopen(restart=True)
            page = c.open(sid)
        elif action == 'cancel':
            page = confirm(c, 'cancel')
        elif action == 'changed':
            (path.parent / 'grammar.txt').write_text('new')
            page = c.open(key(running, 'allow:'))
            assert 'Sandbox read unavailable' in str(page)
        else:
            page = c.open(key(running, 'deny:'))
        assert c.open('resume') == page and 'Restore checkpoint and continue' not in str(page)
        record = json.loads(path.read_text())
        assert 'checkpoint' not in record and 'grammar_result' not in record
        assert record['turn_count'] == 2 and len(reads) == int(action == 'changed')
