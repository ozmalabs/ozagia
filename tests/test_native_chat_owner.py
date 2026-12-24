from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import signal
import sqlite3
import subprocess
import sys
from threading import Event
from types import SimpleNamespace

import pytest

from ozagia import native_chat_owner as chat


MODEL = 'local:1'


@pytest.fixture
def tmp_path():
    # A group-writable TMPDIR is intentionally unsafe for conversational history.
    with TemporaryDirectory(prefix='.ozagia-chat-test-', dir=Path.home().resolve()) as tmp:
        yield Path(tmp)


@pytest.fixture
def endpoint(monkeypatch):
    fake = SimpleNamespace(tag=dict(name=MODEL, digest='a' * 64), posts=[],
                           show=dict(details=dict(format='gguf'), capabilities=['completion']),
                           reply=dict(model=MODEL, done=True, done_reason='stop', prompt_eval_count=12,
                                      eval_count=3, message=dict(role='assistant', content='Atlas')))

    def metadata(path, body=None):
        if path == '/api/tags':
            return dict(models=[fake.tag])
        assert (path, body) == ('/api/show', dict(model=MODEL))
        return fake.show

    class Client:
        status = 200

        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ('127.0.0.1', 11434, 90)

        def request(self, method, path, data, headers):
            assert (method, path) == ('POST', '/api/chat')
            fake.posts.append(json.loads(data))

        def getresponse(self):
            return nullcontext(self)

        def read(self, limit):
            return getattr(fake, 'raw', json.dumps(fake.reply).encode())[:limit]

        def close(self):
            pass

    monkeypatch.setattr(chat.local, 'request', metadata)
    monkeypatch.setattr(chat, 'HTTPConnection', Client)
    return fake


@pytest.fixture
def owner(tmp_path, endpoint):
    with chat.chat_directory(tmp_path / 'private') as root:
        yield chat.ChatOwner(root, MODEL)


def test_conflicting_usage_keeps_reservation(owner, endpoint):
    endpoint.raw = b'{"eval_count":1000,' + json.dumps(endpoint.reply).encode()[1:]
    owner.send('Name?', owner.preview('Name?')['revision'])
    assert owner.history()[0]['status'] == 'unknown'
    with pytest.raises(ValueError, match='no retry'):
        owner.preview('Name?')
    assert len(endpoint.posts) == 1


def test_reopen_context_and_review(tmp_path, endpoint):
    path = tmp_path / 'chat'
    with chat.chat_directory(path):
        owner = chat.ChatOwner(path, MODEL)
        review = owner.preview('Name?')
        assert review == dict(revision=review['revision'], model=MODEL, digest='a' * 64,
                              reserve=chat.RESERVE, remaining=chat.CAP, context_turns=0)
        assert endpoint.posts == []
        with pytest.raises(ValueError):
            owner.send('Changed', review['revision'])
        owner.send('Name?', review['revision'])
    with chat.chat_directory(path):
        owner = chat.ChatOwner(path, MODEL)
        assert owner.history() == [dict(question='Name?', answer='Atlas', status='completed', input=12, output=3)]
        with pytest.raises(ValueError):
            owner.send('Name?', review['revision'])
        next_review = owner.preview('Again?')
        assert next_review['remaining'] == chat.CAP - 15 and next_review['context_turns'] == 1
        owner.send('Again?', next_review['revision'])
        assert len(endpoint.posts) == 2
        assert endpoint.posts[-1] == dict(model=MODEL, stream=False, options=chat.OPTIONS, messages=[
            dict(role='user', content='Name?'), dict(role='assistant', content='Atlas'),
            dict(role='user', content='Again?')])


def test_bounds(owner, endpoint):
    for text in ['', ' ', '\x1b', 'a\nb', 'é' * 257, None]:
        with pytest.raises(ValueError):
            owner.preview(text)
    for i in range(6):
        q = str(i)
        owner.send(q, owner.preview(q)['revision'])
    assert owner.preview('more')['context_turns'] == chat.CONTEXT_TURNS
    endpoint.reply['message']['content'] = 'é' * 600
    owner.send('more', owner.preview('more')['revision'])
    assert owner.preview('é' * 256)['context_turns'] == 0


def test_cap(owner, endpoint):
    endpoint.reply.update(prompt_eval_count=2048, eval_count=128)
    for _ in range(chat.CAP // chat.RESERVE):
        owner.send('ok', owner.preview('ok')['revision'])
    with pytest.raises(ValueError, match='budget'):
        chat.ChatOwner(owner.path.parent, MODEL).preview('more')


def test_single_dispatch(owner, monkeypatch):
    started, release = Event(), Event()
    calls = []

    def slow(body):
        calls.append(body)
        started.set()
        release.wait(5)
        raise TimeoutError

    monkeypatch.setattr(chat, '_chat', slow)
    revision = owner.preview('one')['revision']
    with ThreadPoolExecutor() as pool:
        running = pool.submit(owner.send, 'one', revision)
        assert started.wait(5)
        assert owner.history()[0]['status'] == 'unknown'
        with pytest.raises(ValueError, match='unknown'):
            owner.send('one', revision)
        release.set()
        running.result()
    assert len(calls) == 1


def test_process_death_releases_lock_but_keeps_hold(tmp_path, endpoint):
    path = tmp_path / 'interrupted'
    worker = '''
from pathlib import Path
import os, signal, sys
from ozagia import native_chat_owner as chat
chat.local.installed = lambda name: 'a' * 64
chat.local._local_completion = lambda *_: True
def terminate(body):
    print('dispatch', flush=True)
    os.kill(os.getpid(), signal.SIGKILL)
chat._chat = terminate
with chat.chat_directory(Path(sys.argv[1])) as path:
    owner = chat.ChatOwner(path, 'local:1')
    owner.send('one', owner.preview('one')['revision'])
'''
    result = subprocess.run([sys.executable, '-c', worker, path], capture_output=True, timeout=10)
    assert result.returncode == -signal.SIGKILL and result.stdout == b'dispatch\n'
    with chat.chat_directory(path):
        recovered = chat.ChatOwner(path, MODEL)
        assert recovered.history()[0]['status'] == 'unknown'
        with pytest.raises(ValueError, match='unknown'):
            recovered.send('one', 'old revision')
    assert not endpoint.posts


def test_interrupted_dispatch(owner, monkeypatch):
    revision = owner.preview('one')['revision']

    def crash(body):
        raise SystemExit

    monkeypatch.setattr(chat, '_chat', crash)
    with pytest.raises(SystemExit):
        owner.send('one', revision)
    recovered = chat.ChatOwner(owner.path.parent, MODEL)
    assert recovered.history() == [dict(question='one', answer=None, status='unknown', input=None, output=None)]
    with pytest.raises(ValueError, match='unknown'):
        recovered.send('one', revision)
    with pytest.raises(ValueError, match='unknown'):
        recovered.preview('two')


@pytest.mark.parametrize('change', [dict(done=1), dict(model='wrong'), dict(done_reason='length'),
                                    dict(eval_count=True), dict(prompt_eval_count=2049), dict(eval_count=129),
                                    dict(message=dict(role='assistant', content='text', tool_calls=[{}])),
                                    dict(message=dict(role='assistant', content='\x1bunsafe')), dict(pad='x' * 65536)])
def test_unknown(owner, endpoint, change):
    endpoint.reply.update(change)
    owner.send('one', owner.preview('one')['revision'])
    assert owner.history()[0]['status'] == 'unknown'
    assert len(endpoint.posts) == 1


def test_model_checks(owner, endpoint, monkeypatch):
    revision = owner.preview('x')['revision']
    for change in [dict(remote_host='elsewhere'), dict(details=dict(format='other')), dict(capabilities=[])]:
        with monkeypatch.context() as patch:
            patch.setattr(endpoint, 'show', dict(endpoint.show, **change))
            with pytest.raises(ValueError):
                owner.send('x', revision)
    assert not endpoint.posts

    def switch(body):
        endpoint.tag['digest'] = 'b' * 64
        return endpoint.reply

    monkeypatch.setattr(chat, '_chat', switch)
    owner.send('x', revision)
    assert owner.history()[0]['status'] == 'unknown'
    with pytest.raises(ValueError, match='scope'):
        chat.ChatOwner(owner.path.parent, MODEL)


def test_private_lock_and_files(owner, tmp_path):
    root = owner.path.parent
    with pytest.raises(BlockingIOError), chat.chat_directory(root):
        pass
    link = tmp_path / 'alias'
    link.symlink_to(root)
    with pytest.raises((ValueError, OSError)), chat.chat_directory(link):
        pass
    other = tmp_path / 'other'
    other.mkdir(mode=0o700)
    (other / 'scope').touch(mode=0o600)
    os.link(owner.path, other / 'chat.db')
    with pytest.raises(ValueError, match='unsafe chat file'), chat.chat_directory(other):
        pass


def test_missing_turn(owner):
    owner.send('x', owner.preview('x')['revision'])
    with closing(sqlite3.connect(owner.path)) as db, db:
        db.execute('DELETE FROM turns')
    with pytest.raises(ValueError, match='incomplete'):
        owner.preview('x')
