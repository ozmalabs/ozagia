"""Exercise ChatOwner recovery against a disposable, loopback-only Ollama."""
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import native_models_drill as models
from ozagia import native_chat_owner as chat


ROOT = Path('/chat')
FIRST = 'Project: Atlas. Reply with just the project name.'
SECOND = 'Repeat the project name only.'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def enter_root():
    # Host / and /tmp have unmapped owners under -Urn. Use a real, owned
    # ancestor for chat_directory. Load socket and path codecs before chroot.
    'localhost'.encode('idna')
    Path('/chat/chat.db').as_uri()
    os.chroot(Path.home() / 'state')
    os.chdir('/')


def contend():
    enter_root()
    try:
        with chat.chat_directory(ROOT):
            raise RuntimeError('second process acquired the lock')
    except BlockingIOError:
        print('Second process denied the directory lock', flush=True)


def complete(ready, release, counts):
    enter_root()
    with chat.chat_directory(ROOT):
        owner = chat.ChatOwner(ROOT, models.MODEL)
        ready.set()
        require(release.wait(30), 'contender timeout')
        review = owner.preview(FIRST)
        require(review['digest'] == models.DIGEST and review['remaining'] == chat.CAP, 'unexpected scope')
        generate = chat._chat

        def record(body):
            reply = generate(body)
            counts[:] = reply['prompt_eval_count'], reply['eval_count']
            return reply

        with patch.object(chat, '_chat', side_effect=record) as dispatch:
            owner.send(FIRST, review['revision'])
            dispatch.assert_called_once()
        turn, = owner.history()
        require(turn['status'] == 'completed', 'first generation failed')
        print(f"Completed: input={turn['input']} output={turn['output']}", flush=True)


def lose_reply(pipe, counts):
    enter_root()
    generate = chat._chat
    generated = False

    def drop(body):
        nonlocal generated
        reply = generate(body)
        require(reply['done'] is True and reply['done_reason'] == 'stop' and reply['model'] == models.MODEL
                and reply['message']['content'].strip() and reply['eval_count'] > 0, 'generation failed')
        generated = True
        print(f"Discarding generated reply: output={reply['eval_count']}", flush=True)
        raise ConnectionResetError('simulated lost reply')

    with chat.chat_directory(ROOT):
        owner = chat.ChatOwner(ROOT, models.MODEL)
        turn, = owner.history()
        review = owner.preview(SECOND)
        require([turn['input'], turn['output']] == counts[:], 'ledger differs from Ollama usage')
        remaining = chat.CAP - sum(counts)
        require(turn['status'] == 'completed' and review['remaining'] == remaining
                and review['context_turns'] == 1, 'wrong reopened accounting')
        print(f'Reopened: remaining={remaining}', flush=True)
        with patch.object(chat, '_chat', side_effect=drop) as dispatch:
            owner.send(SECOND, review['revision'])
            dispatch.assert_called_once()
        require(generated, 'no real reply to discard')
        pipe.send((turn, review['revision'], remaining))


def recover(first, revision, remaining):
    enter_root()
    with chat.chat_directory(ROOT), patch.object(chat, '_chat', side_effect=AssertionError('retry dispatched')) as dispatch:
        owner = chat.ChatOwner(ROOT, models.MODEL)
        expected = [first, dict(question=SECOND, status='unknown', answer=None, input=None, output=None)]
        with owner._transaction() as db:
            history, balance = owner._snapshot(db)
        require(history == expected and balance == remaining - chat.RESERVE, 'lost reservation')
        for action in (lambda: owner.preview(SECOND), lambda: owner.send(SECOND, revision)):
            try:
                action()
            except ValueError as exc:
                if str(exc) != 'unknown outcome; no retry':
                    raise
            else:
                raise RuntimeError('retry permitted')
        dispatch.assert_not_called()
        require(owner.history() == expected, 'retry changed history')
        print(f'Reopened: unknown held={chat.RESERVE} remaining={balance}; preview and send denied, 0 dispatches')


def exercise():
    (Path.home() / 'state').mkdir(mode=0o700)
    ctx = multiprocessing.get_context('fork')
    ready, release = ctx.Event(), ctx.Event()

    def run(target, *args, contend_first=False):
        process = ctx.Process(target=target, args=args)
        process.start()
        try:
            if contend_first:
                require(ready.wait(15), 'owner startup timeout')
                run(contend)
                release.set()
            process.join(110)
            require(process.exitcode == 0, f'{target.__name__} failed: {process.exitcode}')
        finally:
            if process.is_alive():
                process.kill()
                process.join()

    counts = ctx.RawArray('i', 2)
    run(complete, ready, release, counts, contend_first=True)
    reader, writer = ctx.Pipe(duplex=False)
    with reader, writer:
        run(lose_reply, writer, counts)
        writer.close()
        run(recover, *reader.recv())


if __name__ == '__main__':
    if os.getenv('OZAGIA_EVAL_LIVE') != '1':
        raise SystemExit('set OZAGIA_EVAL_LIVE=1 to run the isolated drill')
    if sys.argv[1:] == ['--isolated']:
        with patch.object(models, 'exercise', exercise):
            models.isolated()
    elif len(sys.argv) == 1:
        with TemporaryDirectory() as home:
            models.copy_model(Path('/usr/share/ollama/.ollama/models'), Path(home) / 'models')
            env = dict(os.environ, HOME=home, ORIGINAL_NET=os.readlink('/proc/self/ns/net'))
            subprocess.run(['unshare', '-Urn', sys.executable, __file__, '--isolated'], env=env, check=True)
    else:
        raise SystemExit('unexpected arguments')
