import json
from datetime import datetime, timedelta, timezone

import pytest

from ozagia.core.receipt_refresh import merge_verified, publish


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


def test_publish_only_after_reconciliation(tmp_path):
    prior = tmp_path/'portfolio-v1'
    stage = tmp_path/'.stage'
    final = tmp_path/'portfolio-v2'
    ledger = tmp_path/'ledger'
    now = datetime.now(timezone.utc)
    row = dict(task='x',state='passed',revision='a',observed_revision='a',max_age_seconds=60)
    for folder,at in [(prior,now-timedelta(seconds=5)),(stage,now)]:
        folder.mkdir()
        (folder/'portfolio.json').write_text(json.dumps({'ci':[dict(row,observed_at=at.isoformat())]}))
    queue = dict(snapshot_digest='new')
    (stage/'queue.json').write_text(json.dumps(queue))
    graph = dict(queue,ok=True,members=[],counts=dict(stale_ci=0,rejected_ci=0))
    args = (tmp_path,2,stage,ledger,[dict(row,observed_at=now.isoformat())],lambda _:graph)
    with pytest.raises(ValueError):
        publish(*args,lambda _:dict(snapshot_digest='wrong'))
    assert not final.exists() and not ledger.exists()
    assert publish(*args,lambda _:queue)=='new'
    assert 'new' in ledger.read_text() and (final/'graph.json').exists() and not stage.exists()
