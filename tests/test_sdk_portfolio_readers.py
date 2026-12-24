import pytest
import json
from hashlib import sha256
import shutil
import subprocess
from pathlib import Path

from ozagia.integrations.ozma import sdk_portfolio_readers as readers


@pytest.mark.parametrize('fault', ['none', 'missing', 'changed', 'alias', 'replacement'])
def test_storage_format_projection(tmp_path, monkeypatch, fault):
    target = tmp_path/'staged'
    target.mkdir()
    for name in readers.FORMATS:
        raw = name.encode()
        monkeypatch.setitem(readers.FORMATS, name, sha256(raw).hexdigest())
        (tmp_path/name).write_bytes(raw)
    module = tmp_path/'rfc3339_validator.py'
    if fault == 'none':
        readers.formats(tmp_path, target)
        assert all((target/k).read_bytes()==k.encode() for k in readers.FORMATS)
        return
    if fault=='replacement':
        load = readers.load
        def replace(path):
            raw = load(path)
            if path.name=='six.py':
                replacement = tmp_path/'new'
                replacement.write_bytes(raw)
                replacement.replace(path)
            return raw
        monkeypatch.setattr(readers,'load',replace)
    else:
        module.unlink()
    if fault == 'changed':
        module.write_bytes(b'drift')
    if fault == 'alias':
        original = tmp_path/'original'
        original.write_bytes(module.name.encode())
        module.symlink_to(original)
    with pytest.raises((PermissionError, FileNotFoundError)):
        readers.formats(tmp_path, target)
    assert not list(target.iterdir())


def test_storage_and_matrix_rank_from_queue():
    names = [readers.PREFIX + k for k in ('D0.1','Q1')]
    tasks = [dict(id=k,project='ozma-sdk-coherence',source_revision_state='current',blockers=[]) for k in names]
    graph = dict(snapshot_digest='snapshot',tasks=tasks, edges=[],
                 members=[dict(id=name,state='ready',revision=readers.CURRENT) for name in ('ozma-sdk','ozma-sdk-coherence')])
    queue = dict(snapshot_digest='snapshot',verified_done=[],candidates=tasks[::-1])
    assert readers.rank(graph, queue) == [dict(task=k,affected=1) for k in names]


@pytest.mark.skipif(not shutil.which('inotifywait') or not shutil.which('setpriv'),reason='Linux watcher tools')
def test_listener_rearms_for_new_directory_and_publication_record(tmp_path):
    import select
    import sys

    checkout = tmp_path/'sdk'
    root = tmp_path/'portfolio'
    wave = root/'wave-1'
    wave.mkdir(parents=True)
    packages = tmp_path/'packages'
    packages.mkdir()
    (root/'portfolio-v79').mkdir()
    subprocess.run(['git','init','-q',checkout],check=True)
    subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                    'commit','-q','--allow-empty','-m','test'],cwd=checkout,check=True)
    script = '''
from pathlib import Path
import sys
sys.path.insert(0,sys.argv[2])
from ozagia.integrations.ozma import sdk_events as events
def observe(root, *, portfolio_readers, **kwargs):
    folder = Path(portfolio_readers)
    return dict(status='passed',latest=max(p.name for p in folder.glob('portfolio-v*')),
                published=(folder/'wave-1/status.md').exists())
events.wake=observe
raise SystemExit(events.watch(Path.cwd(), portfolio_readers=sys.argv[1], schema_packages=sys.argv[3]))
'''
    src = Path(__file__).resolve().parents[1]/'src'
    with subprocess.Popen([sys.executable,'-IB','-c',script,str(root),str(src),str(packages)],cwd=checkout,stdout=subprocess.PIPE) as proc:
        def receive():
            assert select.select([proc.stdout],[],[],12)[0]
            return json.loads(proc.stdout.readline())
        try:
            assert receive()['latest']=='portfolio-v79'
            (root/'portfolio-v80').mkdir()
            assert receive()==dict(status='passed',latest='portfolio-v80',published=False)
            (wave/'status.md').touch()
            assert receive()['published']
            for name in readers.FORMATS:
                pending = tmp_path/'pending'
                pending.write_bytes(b'new')
                pending.rename(packages/name)
                assert receive()['published']
                (packages/name).write_bytes(b'changed')
                assert receive()['published']
            (checkout/'STOP').touch()
            assert proc.wait(timeout=12)==0
        finally:
            if proc.poll() is None:
                proc.terminate()


def test_stale_publication_holds_even_with_original_hashes(tmp_path,monkeypatch):
    review = readers.review_portfolio
    prior = tmp_path/'portfolio-v79'
    prior.mkdir()
    snapshot = review.connected_fixture.V79
    raw = json.dumps({'snapshot_digest':snapshot}).encode()
    for name in ('portfolio.json','graph.json','queue.json'):
        (prior/name).write_bytes(raw)
    monkeypatch.setitem(readers.BINDINGS,snapshot,(sha256(raw).hexdigest(),)*2)
    monkeypatch.setattr(readers,'rank',lambda *args:[])
    monkeypatch.setattr(review.receipt_refresh,'confirm_publication',lambda *args:13)
    assert readers.select(prior,lambda:None)['snapshot']==snapshot
    assert readers.select(tmp_path,lambda:None)['snapshot']==snapshot
    latest = tmp_path/'portfolio-v80'
    latest.mkdir()
    with pytest.raises(ValueError,match='manifest'):
        readers.select(prior,lambda:None)
    (latest/'portfolio.json').write_text('{}')
    with pytest.raises(PermissionError):
        readers.select(prior,lambda:None)
    latest_snapshot = review.connected_fixture.V80
    raw = json.dumps({'snapshot_digest':latest_snapshot}).encode()
    for name in ('graph.json','queue.json'):
        (latest/name).write_bytes(raw)
    monkeypatch.setitem(readers.BINDINGS,latest_snapshot,(sha256(raw).hexdigest(),)*2)
    assert readers.select(tmp_path,lambda:None)['snapshot']==latest_snapshot
    monkeypatch.setattr(review.receipt_refresh,'confirm_publication',lambda *args:12)
    with pytest.raises(ValueError,match='count'):
        readers.select(prior,lambda:None)


@pytest.mark.parametrize('fault',['none','blocked','revision','stale','duplicate','queue','membership','dependency'])
def test_supported_evidence_only(fault):
    first = readers.PREFIX+'C2'
    second = readers.PREFIX+'C0'
    tasks = [dict(id=key,project=key.split(':')[0],source_revision_state='current',blockers=[])
             for key in (second,first,readers.G08,'ozmastudio:delivery:R03','ozma-sdk:meta:G07')]
    graph = dict(snapshot_digest='snapshot',tasks=tasks,edges=[dict(kind='depends_on',**{'from':second,'to':first})],
                 members=[dict(id=name,state='ready',revision=readers.CURRENT) for name in ('ozma-sdk','ozma-sdk-coherence')])
    queue = dict(snapshot_digest='snapshot',verified_done=[],candidates=tasks[1:])
    if fault=='none':
        assert readers.rank(graph,queue)==[dict(task=first,affected=2),dict(task=readers.G08,affected=1)]
        return
    if fault=='blocked':
        tasks[1]['blockers']=['missing']
    elif fault=='revision':
        graph['members'][1]['revision']='old'
    elif fault=='stale':
        tasks[1]['source_revision_state']='stale'
    elif fault=='duplicate':
        queue['candidates'].append(tasks[1])
    elif fault=='queue':
        queue['snapshot_digest']='old'
    elif fault=='membership':
        graph['members'][0]['state']='unknown'
    else:
        queue['candidates'].append(tasks[0])
    with pytest.raises((PermissionError,ValueError)):
        readers.rank(graph,queue)


@pytest.mark.parametrize('marker',['STOP','PAUSE'])
def test_portfolio_pause_before_import(tmp_path, marker):
    folder = tmp_path/'portfolio-v80'
    folder.mkdir()
    (tmp_path/'ozagia-rounds').mkdir()
    (tmp_path/'ozagia-rounds'/marker).touch()
    with pytest.raises(PermissionError):
        readers.select(folder,lambda:None)
