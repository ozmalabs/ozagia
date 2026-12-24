from concurrent.futures import ThreadPoolExecutor
import os
from threading import Event

import pytest

from ozagia import native_chat_owner as owner
from ozagia.native_chat import ChatWorkspace, Conversation, run_native


def select(ws, label):
    return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))


@pytest.fixture
def chat(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(owner.local, 'installed', lambda _: 'f' * 64)
    monkeypatch.setattr(owner.local, '_local_completion', lambda *_: True)

    def ask(body):
        calls.append(body['messages'])
        return dict(model='example:1b', done=True, done_reason='stop', prompt_eval_count=20, eval_count=3,
                    message=dict(role='assistant', content='Answer ' + str(len(calls))))

    monkeypatch.setattr(owner, '_chat', ask)
    with ThreadPoolExecutor(max_workers=1) as pool:
        def session():
            ledger = owner.ChatOwner(tmp_path, 'example:1b')
            return ChatWorkspace(Conversation(ledger, pool, ledger.model))
        yield session, calls


def send(ws, question):
    select(ws, 'New message')
    ws.submit(question)
    select(ws, 'Send message')
    select(ws, 'Confirm · Send message')
    ws.controllers['inference'].job.result(timeout=3)
    return ws.tick()


def test_chat_history_review_and_reopen(chat):
    session, calls = chat
    ws = session()
    assert ws.current['local_chat'] and 'rehearsal' not in ws.current
    select(ws, 'New message')
    assert 'input' in ws.submit('é' * 257)
    ws.submit('draft')
    assert select(ws, 'Edit message')['input']['value'] == 'draft'
    ws.submit('first')
    select(ws, 'Send message')
    stale = ws.current['rows'][1]['id']
    select(ws, 'Cancel')
    with pytest.raises(ValueError):
        ws.open(stale)
    select(ws, 'Discard draft')
    assert not calls
    assert 'Answer 1' in str(send(ws, 'first'))
    ws = session()
    select(ws, 'New message')
    preview = ws.submit('next')
    assert 'Answer 1' in str(preview) and 'prior turns included: 1' in str(preview)
    select(ws, 'Send message')
    select(ws, 'Confirm · Send message')
    ws.controllers['inference'].job.result(timeout=3)
    ws.tick()
    assert [m['content'] for m in calls[1]] == ['first', 'Answer 1', 'next']
    assert 'Input 20' in str(select(session(), 'Turn 2 · completed'))


def test_chat_unknown_never_retries(chat, monkeypatch):
    session, _ = chat
    monkeypatch.setattr(owner, '_chat', lambda _: {})
    assert 'sending blocked' in str(send(session(), 'first'))
    page = session().current
    assert 'sending blocked' in str(page) and 'New message' not in str(page)


def test_model_change_after_confirmation_preview(chat, monkeypatch):
    session, calls = chat
    ws = session()
    select(ws, 'New message')
    ws.submit('pending')
    select(ws, 'Send message')
    monkeypatch.setattr(owner.local, '_local_completion', lambda *_: False)
    select(ws, 'Confirm · Send message')
    controller = ws.controllers['inference']
    assert isinstance(controller.job.exception(timeout=3), ValueError)
    assert 'Sending paused' in str(ws.tick())
    assert not controller.owner.history() and not calls


def test_terminal_chat_review(chat):
    from ozagia.native_workspace import run_terminal
    session, calls = chat
    ws = session()
    output = []

    def commands():
        yield from ('1', '>First', '1', '2')
        ws.controllers['inference'].job.result(timeout=3)
        yield from ('r', '2', 'q')

    inputs = commands()
    run_terminal(ws, read=lambda _: next(inputs), write=output.append)
    transcript = '\n'.join(output)
    assert 'New message: First' in transcript and 'Input 20 · output 3' in transcript
    assert len(calls) == 1


def test_history_while_pending(chat, monkeypatch):
    session, calls = chat
    ws = session()
    send(ws, 'first')
    release = Event()
    ask = owner._chat
    monkeypatch.setattr(owner, '_chat', lambda body: release.wait(5) and ask(body))
    try:
        select(ws, 'New message')
        ws.submit('second')
        select(ws, 'Send message')
        select(ws, 'Confirm · Send message')
        assert ws.tick() is None
        select(ws, 'Turn 1 · completed')
        assert ws.tick() is None
        ws.back()
    finally:
        release.set()
    ws.controllers['inference'].job.result(timeout=3)
    assert 'Answer 2' in str(ws.tick()) and len(calls) == 2


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_chat_qt(chat):
    session, calls = chat
    ws = session()
    run_native(ws, keys=iter(['space', 'submit:First', 'space', 'tab-space', 'wait-refresh', 'render']))
    assert 'Answer 1' in str(ws.current) and len(calls) == 1
