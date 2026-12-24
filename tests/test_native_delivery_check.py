from contextlib import ExitStack
from hashlib import sha256
import json
import sqlite3
import subprocess

import pytest

from ozagia import native_delivery_check as ci
from ozagia.native_delivery import Delivery, Package
from ozagia.native_workspace import demo_workspace


def candidate(path, **changes):
    files = {'parser.py': ci.HEAD, 'test_parser.py': ci.TEST, **changes}
    with Package.create(path) as pack:
        with pack.workspace(expected=pack.head) as batch:
            for name, data in files.items():
                batch.put('file:' + name, data, metadata=dict(path=name, git_mode='100644'))
        return pack.head


def test_local_ci_evidence_and_replayed_check(monkeypatch):
    monkeypatch.setenv('PYTHONOPTIMIZE', '2')
    with ExitStack() as stack:
        delivery = Delivery(stack)
        actor = delivery.client('check')
        check = actor.view()['checks'][delivery.change]
        assert check['passed'] is True
        evidence = json.loads(check['evidence'])
        assert evidence['generation'] == delivery.head
        assert evidence['result'] == 'PASS test_parser.py::test_name'
        assert evidence['parser_sha256'] == sha256(ci.HEAD).hexdigest()
        assert evidence['test_sha256'] == sha256(ci.TEST).hexdigest()
        assert check['point'] in delivery.view()['rows'][4]['detail']
        replacement = actor.check(check['decision'], passed=True, evidence=check['evidence'])
        assert replacement['point'] != check['point']
        with pytest.raises(ValueError, match='stale Atlas CI'):
            delivery.open('bea')


@pytest.mark.parametrize('name', ['parser.py', 'test_parser.py', 'sitecustomize.py'])
def test_wrong_payload_never_starts_process(tmp_path, monkeypatch, name):
    path = tmp_path / 'candidate.ozma'
    head = candidate(path, **{name: b'raise AssertionError()'})
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: pytest.fail('unexpected child'))
    with pytest.raises(ValueError, match='content mismatch'):
        ci.run_check(path, head)


def test_corrupt_block_rejected(tmp_path):
    path = tmp_path / 'candidate.ozma'
    head = candidate(path)
    with sqlite3.connect(path) as db:
        assert db.execute('UPDATE blocks SET data=? WHERE data=?', (b'x', ci.TEST)).rowcount == 1
    db.close()
    with pytest.raises(ValueError):
        ci.run_check(path, head)


def test_generation_changes_during_run(tmp_path, monkeypatch):
    path = tmp_path / 'candidate.ozma'
    head = candidate(path)
    run = subprocess.run

    def advance(*args, **kwargs):
        result = run(*args, **kwargs)
        with Package.open(path, writable=True) as pack:
            with pack.workspace(expected=head) as batch:
                batch.put('file:extra', b'extra')
        return result

    monkeypatch.setattr(subprocess, 'run', advance)
    with pytest.raises(ValueError, match='changed Atlas generation'):
        ci.run_check(path, head)


def test_candidate_tampering_after_publication_preview():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        shell.browse('delivery')
        delivery = shell.controllers['delivery']
        if not delivery.expected:
            pytest.skip('Git unavailable')

        def click(label):
            key, = [r['id'] for r in shell.current['rows'] if r['label'] == label]
            return shell.open(key)

        for actor, action in [('Review as Bea', 'Approve'), ('Review as Cy', 'Approve'),
                              ('Inspect integration', 'Create new local Pack')]:
            click(actor)
            click(action)
            click('Confirm · ' + action)
            shell.back()
        click('Inspect Git publication')
        click('Publish to disposable main')
        with sqlite3.connect(delivery.candidate) as db:
            assert db.execute('UPDATE blocks SET data=? WHERE data=?', (b'x', ci.HEAD)).rowcount == 1
        db.close()
        assert 'unavailable' in click('Confirm · Publish to disposable main')['title']
        assert delivery.publication.result is None


@pytest.mark.parametrize('status,output', [(1, b'PASS test_parser.py::test_name\n'), (0, b'')])
def test_no_evidence_on_failed_or_missing_result(tmp_path, monkeypatch, status, output):
    path = tmp_path / 'candidate.ozma'
    head = candidate(path)

    def fail(args, **kwargs):
        assert kwargs['env'] == {} and kwargs['timeout'] == 5
        assert args[1:4] == ['-I', '-S', '-B']
        return subprocess.CompletedProcess(args, status, output, b'')

    monkeypatch.setattr(subprocess, 'run', fail)
    with pytest.raises(ValueError, match='local CI failed'):
        ci.run_check(path, head)
