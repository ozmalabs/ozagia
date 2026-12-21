"""Both access audit writers must serialize rotation and append across processes."""
import fcntl
import json
import multiprocessing
import os
from types import SimpleNamespace

import pytest

from ozagia import console
from ozagia.core import auto_gates


def write(root, writer, name):
    if writer == 'console':
        caller = SimpleNamespace(mode='oidc', session=SimpleNamespace(issuer='test', subject=name))
        console._audit(SimpleNamespace(root=root), caller, '/api/test', 'project', 200)
    else:
        auto_gates._audit(root, {'subject': name, 'route': 'policy:auto-decide'})


@pytest.fixture
def log(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    path = tmp_path / 'state/access/audit.jsonl'
    path.parent.mkdir(parents=True)
    return path


@pytest.mark.parametrize('writer', ['console', 'gate'])
def test_rotation_excludes_other_writer(log, tmp_path, monkeypatch, writer):
    previous = b'{"subject":"before"}\n'
    log.write_bytes(previous)
    monkeypatch.setattr(console, 'MAX_AUDIT_BYTES', 1)
    monkeypatch.setattr(auto_gates, 'MAX_AUDIT_BYTES', 1)
    replace = os.replace
    observed = []

    def rotate(src, dst):
        with log.with_suffix('.lock').open('a') as second:
            with pytest.raises(BlockingIOError):
                fcntl.flock(second, fcntl.LOCK_EX | fcntl.LOCK_NB)
        observed.append(src)
        replace(src, dst)

    monkeypatch.setattr(os, 'replace', rotate)
    write(tmp_path, writer, 'after')
    assert observed == [log]
    assert log.with_suffix('.jsonl.1').read_bytes() == previous
    assert json.loads(log.read_bytes())['subject'] == 'after'
    assert log.stat().st_mode & 0o777 == 0o600
    with log.with_suffix('.lock').open('a') as second:
        fcntl.flock(second, fcntl.LOCK_EX | fcntl.LOCK_NB)


def append_many(root, writer, barrier):
    barrier.wait(timeout=10)
    for i in range(20):
        write(root, writer, f'{writer}-{i}')


def test_shared_rotation(log, tmp_path):
    before = b'{"subject":"before"}\n' + b' ' * console.MAX_AUDIT_BYTES
    log.write_bytes(before)
    ctx = multiprocessing.get_context('fork')
    barrier = ctx.Barrier(2)
    workers = [ctx.Process(target=append_many, args=(tmp_path, name, barrier)) for name in ('console', 'gate')]
    for worker in workers:
        worker.start()
    try:
        for worker in workers:
            worker.join(15)
            assert worker.exitcode == 0
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(5)
    assert log.with_suffix('.jsonl.1').read_bytes() == before
    actual = [json.loads(line)['subject'] for line in log.read_bytes().splitlines()]
    assert sorted(actual) == sorted(f'{name}-{i}' for name in ('console', 'gate') for i in range(20))


@pytest.mark.parametrize('writer', ['console', 'gate'])
def test_indirect_lock_preserves_log(log, tmp_path, writer):
    log.write_bytes(b'original')
    log.with_suffix('.lock').symlink_to(log)
    if writer == 'console':
        write(tmp_path, writer, 'failed')  # Console reports audit failures through logging.
    else:
        with pytest.raises(OSError):
            write(tmp_path, writer, 'failed')
    assert log.read_bytes() == b'original'


def interrupt_rotation(root):
    replace = os.replace

    def interrupted(src, dst):
        replace(src, dst)
        os._exit(17)

    os.replace = interrupted
    auto_gates.MAX_AUDIT_BYTES = 1
    write(root, 'gate', 'interrupted')


def test_console_recovers_after_gate_rotation_exit(log, tmp_path):
    original = b'{"subject":"before"}\n'
    log.write_bytes(original)
    worker = multiprocessing.get_context('fork').Process(target=interrupt_rotation, args=(tmp_path,))
    worker.start()
    worker.join(10)
    if worker.is_alive():
        worker.terminate()
        worker.join(5)
    assert worker.exitcode == 17
    assert not log.exists()
    write(tmp_path, 'console', 'resumed')
    assert log.with_suffix('.jsonl.1').read_bytes() == original
    assert json.loads(log.read_bytes())['subject'] == 'resumed'
