import json
from datetime import datetime, timedelta, timezone

import pytest

from ozagia.core.receipt_refresh import merge_verified, _publish, renewal_plan


@pytest.mark.parametrize('fault', ['valid', 'operator', 'stop', 'indirect', 'early', 'partial', 'replace'])
def test_expiry_recovery_requires_unchanged_hold_and_new_observations(tmp_path, fault):
    from ozagia.core.receipt_refresh import expiry_marker
    now = datetime.now(timezone.utc)
    state = tmp_path / 'ozagia-rounds'
    state.mkdir()
    marker = state / 'PAUSE'
    text = 'Expired receipts; revalidate and refresh portfolio: a\n'
    marker.write_text(text)
    prior = [dict(task=k, revision='x', observed_revision='x', state='passed', max_age_seconds=60,
                  observed_at=(now - timedelta(seconds=n)).isoformat()) for k, n in [('a', 70), ('b', 68)]]
    fresh = [dict(row, observed_at=now.isoformat()) for row in prior]
    binding = expiry_marker(tmp_path, prior, fresh, now)
    if fault == 'valid':
        assert expiry_marker(tmp_path, prior, fresh, now) == binding and marker.read_text() == text
        return
    if fault == 'replace':
        marker.rename(state / 'previous')
        marker.write_text(text)
        assert expiry_marker(tmp_path, prior, fresh, now) != binding
        return
    if fault == 'operator':
        marker.write_text('operator pause')
    elif fault == 'stop':
        (state / 'STOP').symlink_to('missing')
    elif fault == 'indirect':
        marker.rename(state / 'original')
        marker.symlink_to('original')
    elif fault == 'early':
        fresh[0]['observed_at'] = (now - timedelta(seconds=11)).isoformat()
    else:
        fresh.pop()
    with pytest.raises(ValueError):
        expiry_marker(tmp_path, prior, fresh, now)


@pytest.mark.parametrize('fault', ['valid','prepared','reversed','count','duplicate','unconfirmed',
                                   'scope','queue','stale','other_wave','wrong_digest',
                                   'missing_review','review_mode','review_type','review_extra',
                                   'review_duplicate','linked_review','extra_file','wrong_queue_snapshot'])
def test_consumer_requires_published_refresh(tmp_path,monkeypatch,fault):
    from hashlib import sha256
    from ozagia.core import receipt_refresh as refresh
    from ozagia.core.connected_fixture import BINDINGS

    now=datetime.now(timezone.utc)
    monkeypatch.setattr(refresh,'_now',lambda:now)
    prior,folder,wave=[tmp_path/name for name in ('portfolio-v75','portfolio-v76','wave-62')]
    for path in (prior,folder,wave):
        path.mkdir()
    snapshot='e'*64
    fresh=dict(state='passed', revision='x', observed_revision='x', max_age_seconds=60,
               observed_at=now.isoformat())
    old=dict(fresh,observed_at=(now-timedelta(seconds=1)).isoformat())
    (prior/'portfolio.json').write_text(json.dumps(dict(ci=[dict(old,task='t')])))
    manifest=folder/'portfolio.json'
    manifest.write_text(json.dumps(dict(ci=[dict(fresh,task='t')])))
    graph=json.dumps(dict(snapshot_digest=snapshot,manifest=str(manifest),ci_evidence={'t':fresh},
                          counts={'tasks':1},tasks=[dict(id='t',source_revision_state='current')],members=[],
                          manifest_digest=sha256(manifest.read_bytes()).hexdigest())).encode()
    queue=json.dumps(dict(snapshot_digest='f'*64 if fault=='wrong_queue_snapshot' else snapshot,
                          candidates=[],blocked=[],unknown=[],ambiguous=[],verified_done=[dict(id='t')])).encode()
    review=folder/'review.json'
    report=dict(mode='observation only, no admission',counts={'tasks':1},sources={'current':1},
                unresolved_dependencies={},members={},candidates_for_review_only=[],
                partitions=dict(candidates=0,blocked=0,unknown=0,ambiguous=0,verified_done=1))
    if fault == "review_mode":
        report["mode"] = "admitted"
    if fault == "review_type":
        report["partitions"]["verified_done"] = True
    if fault == "review_extra":
        report["dispatch_authorized"] = True
    if fault != "missing_review":
        review.write_text(json.dumps(report))
    if fault == "review_duplicate":
        review.write_text('{"mode":"admitted",' + review.read_text()[1:])
    if fault == "linked_review":
        (tmp_path / "alias").hardlink_to(review)
    if fault == "extra_file":
        (folder / "extra").touch()
    (folder/'graph.json').write_bytes(graph)
    (folder/'queue.json').write_bytes(queue)
    monkeypatch.setitem(BINDINGS,snapshot,tuple(sha256(raw).hexdigest() for raw in (graph,queue)))
    prepared=f'Prepared receipt refresh v76 {snapshot}; publication pending.'
    published=f'Published receipt refresh v76 {snapshot}; 1 fresh checks.'
    lines=[prepared,published]
    if fault=='prepared':
        lines.pop()
    elif fault=='reversed':
        lines.reverse()
    elif fault=='count':
        lines[1]=published.replace('1 fresh','2 fresh')
    elif fault=='duplicate':
        lines.append(published)
    elif fault=='unconfirmed':
        lines.append(f'Receipt refresh v76 {snapshot} not confirmed; reconcile before retry.')
    elif fault=='scope':
        manifest.write_text(json.dumps(dict(ci=[dict(fresh,task='t')],links=[])))
    elif fault=='queue':
        (folder/'queue.json').write_bytes(queue+b' ')
    elif fault=='stale':
        now+=timedelta(seconds=60)
    elif fault=='other_wave':
        (tmp_path/'wave-63').mkdir()
        (tmp_path/'wave-63/status.md').write_text(prepared)
    elif fault=='wrong_digest':
        lines[1]=published.replace(snapshot,'f'*64)
    (wave/'status.md').write_text('\n'.join(lines))
    if fault=='valid':
        assert refresh.confirm_publication(folder,snapshot)==1
    else:
        with pytest.raises(ValueError):
            refresh.confirm_publication(folder,snapshot)


def test_renewal_events_and_scope():
    at = datetime(2026,12,19,tzinfo=timezone.utc)
    row = dict(state='passed',revision='a',observed_revision='a',observed_at=at.isoformat(),max_age_seconds=86400)
    graph = dict(ok=True,snapshot_digest='v',members=[dict(id='sdk',revision='a',observed=dict(state='clean',head='a'))],
                 ci_evidence={'sdk:p:2':row,'sdk:p:1':row})
    before = json.dumps(graph)
    plan = renewal_plan(graph,'v',at)
    assert plan['next_event']==(at+timedelta(hours=22)).isoformat()
    assert plan['batches'][0]['phase']=='upcoming'
    due = renewal_plan(graph,'v',at+timedelta(hours=22))
    assert due['batches'][0]['tasks']==['sdk:p:1','sdk:p:2'] and due['batches'][0]['phase']=='due'
    assert due['next_event']==(at+timedelta(days=1)).isoformat()
    expired = renewal_plan(graph,'v',at+timedelta(days=1))
    assert expired['batches'][0]['phase']=='expired' and expired['next_event'] is None
    assert not expired['dispatch_authorized'] and expired['approval'] is None and json.dumps(graph)==before
    with pytest.raises(ValueError):
        renewal_plan(graph,'other',at)
    with pytest.raises(ValueError):
        renewal_plan(graph,'v',at-timedelta(seconds=1))
    row['observed_revision']='wrong'
    with pytest.raises(ValueError):
        renewal_plan(graph,'v',at)


def test_renewal_keeps_scope_and_unchecked_times():
    now = datetime.now(timezone.utc)
    old = dict(task='t', state='passed', revision='a', observed_revision='a', max_age_seconds=60,
               observed_at=(now-timedelta(seconds=20)).isoformat())
    fresh = dict(old, observed_at=now.isoformat())
    other = dict(old, task='u')
    assert merge_verified([old,other],[fresh],now)==[fresh,other]
    for invalid in [[],[old],[fresh,fresh],[dict(fresh,task='x')],[dict(fresh,revision='b')],
                    [dict(fresh,max_age_seconds=61)],[dict(fresh,state='failed')]]:
        with pytest.raises(ValueError):
            merge_verified([old],invalid,now)
    with pytest.raises(ValueError):
        merge_verified([old,other],[fresh],now+timedelta(seconds=41))


@pytest.mark.parametrize('recovery', [False, True])
def test_publish_only_after_reconciliation(tmp_path, recovery):
    prior = tmp_path/'portfolio-v1'
    stage = tmp_path/'.stage'
    final = tmp_path/'portfolio-v2'
    ledger = tmp_path/'ledger'
    now = datetime.now(timezone.utc)
    row = dict(task='x',state='passed',revision='a',observed_revision='a',max_age_seconds=60)
    for folder,at in [(prior,now-timedelta(seconds=65 if recovery else 5)),(stage,now)]:
        folder.mkdir(mode=0o700)
        (folder/'portfolio.json').write_text(json.dumps({'ci':[dict(row,observed_at=at.isoformat())]}))
    queue = dict(snapshot_digest='new')
    (stage/'queue.json').write_text(json.dumps(queue))
    graph = dict(queue,ok=True,members=[],counts=dict(stale_ci=0,rejected_ci=0))
    args = (tmp_path,2,stage,ledger,[dict(row,observed_at=now.isoformat())],lambda _:graph)
    with pytest.raises(ValueError):
        _publish(*args,lambda _:dict(snapshot_digest='wrong'),lambda:args[4])
    assert not final.exists() and not ledger.exists()
    options = {}
    if recovery:
        from ozagia.core.receipt_refresh import expiry_marker
        marker = tmp_path / 'ozagia-rounds/PAUSE'
        marker.parent.mkdir()
        marker.write_text('Expired receipts; revalidate and refresh portfolio: x\n')
        with pytest.raises(ValueError, match='held'):
            _publish(*args,lambda _:queue,lambda:args[4])
        options['expiry_binding'] = expiry_marker(tmp_path, json.loads((prior/'portfolio.json').read_bytes())['ci'],
                                                  args[4], now)
    assert _publish(*args,lambda _:queue,lambda:args[4],**options)=='new'
    if recovery:
        assert marker.lstat().st_ino == options['expiry_binding'][1]
    assert 'new' in ledger.read_text() and (final/'graph.json').exists() and not stage.exists()
    assert ledger.read_text().index('Prepared') < ledger.read_text().index('Published')


@pytest.mark.parametrize('fault',['expiry','rename','after','graph','manifest','queue'])
def test_publication_cuts_preserve_previous_portfolio(tmp_path,monkeypatch,fault):
    from ozagia.core import receipt_refresh as refresh
    now=datetime.now(timezone.utc)
    prior=tmp_path/'portfolio-v1'
    stage=tmp_path/'.stage'
    dest=tmp_path/'portfolio-v2'
    ledger=tmp_path/'ledger'
    prior.mkdir()
    stage.mkdir(mode=0o700)
    fresh=dict(task='t',state='passed',revision='r',observed_revision='r',observed_at=now.isoformat(),max_age_seconds=60)
    old=dict(fresh,observed_at=(now-timedelta(seconds=20)).isoformat())
    original=json.dumps({'ci':[old]})
    (prior/'portfolio.json').write_text(original)
    (stage/'portfolio.json').write_text(json.dumps({'ci':[fresh]}))
    queue=dict(snapshot_digest='new')
    graph=dict(queue,ok=True,members=[],counts=dict(stale_ci=0,rejected_ci=0))
    (stage/'queue.json').write_text(json.dumps(queue))
    def clock():
        return now+timedelta(seconds=60) if fault=='expiry' and ledger.exists() else now
    monkeypatch.setattr(refresh,'_now',clock)
    original_note=refresh._note
    def note(out,text):
        if fault=='after' and dest.exists():
            raise OSError('ledger unavailable')
        original_note(out,text)
        if text.startswith('Prepared') and fault in ('manifest','queue','graph'):
            (stage/('portfolio.json' if fault=='manifest' else fault+'.json')).write_text('{}')
    monkeypatch.setattr(refresh,'_note',note)
    if fault=='rename':
        def fail(*args):
            raise OSError('rename refused')
        monkeypatch.setattr(type(stage),'rename',fail)
    with pytest.raises({'after':RuntimeError,'rename':OSError}.get(fault,ValueError)):
        _publish(tmp_path,2,stage,ledger,[fresh],lambda _:graph,lambda _:queue,lambda:[fresh])
    assert dest.exists()==(fault=='after') and stage.exists()!=(fault=='after')
    assert (prior/'portfolio.json').read_text()==original
    assert 'Published' not in ledger.read_text()
    assert ('not confirmed' in ledger.read_text())==(fault!='after')
