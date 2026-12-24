import json
import os
from types import SimpleNamespace

import pytest

from ozagia.integrations.ozma import delivery_owner as handoff


def test_truncated_notice_does_not_block_on_open_pipe():
    r, w = os.pipe()
    with os.fdopen(r, 'rb', buffering=0) as source, os.fdopen(w, 'wb', buffering=0) as target:
        target.write(b'{')
        with pytest.raises(PermissionError):
            handoff.line(source, 0.1)


@pytest.mark.parametrize('fault', ['none', 'revision', 'published', 'dispatch_authorized', 'status',
                                   'approval', 'acceptance', 'live_handover', 'records', 'publication'])
def test_return_brief_requires_completed_private_result(fault):
    claim = dict(scope='scope', prior=12, successor=15)
    limits = dict(approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)
    local = dict(limits, status='local_match', revision='merge', ledger='roles', published=False)
    products = dict(limits, sdk='sdk', publication='awaiting_contributor', records='checks', private_merge='merge')
    result = dict(limits, private_merge=local, delivery='sdk', status='review_required', result='report',
                  products=products, audit=dict(limits, status='matched', revision='sdk', records='checks'))
    if fault == 'none':
        record = handoff.brief(result, claim)
        assert record['incumbent'] == 12 and record['successor'] == 15 and record['merge'] == 'merge'
        return
    if fault == 'revision':
        result['audit']['revision'] = 'changed'
    elif fault in ('records', 'publication', 'approval'):
        products[fault] = 'changed'
    else:
        local[fault] = 'changed'
    with pytest.raises(PermissionError):
        handoff.brief(result, claim)


@pytest.mark.parametrize('fault', ['unowned', 'active', 'pause', 'interrupted', 'changed', 'partial', 'timeout'])
def test_private_scope_fails_closed(tmp_path, fault):
    args = SimpleNamespace(folder=tmp_path / 'operation', sdk=tmp_path / 'sdk', controls=tmp_path / 'controls')
    for d in (args.folder, args.sdk, args.controls):
        d.mkdir(mode=0o700)
    if fault == 'unowned':
        with pytest.raises(RuntimeError):
            handoff.excluded(tmp_path)
    elif fault == 'active':
        with handoff.sdk_events.owner(tmp_path):
            assert handoff.excluded(tmp_path)
            with pytest.raises(handoff.sdk_events.ScopeBusy):
                handoff.transfer(args, [])
        assert not (tmp_path / 'owner-start.json').exists()
    elif fault in ('timeout', 'partial'):
        r, w = os.pipe()
        with os.fdopen(r, 'rb', buffering=0) as stream:
            if fault == 'partial':
                os.write(w, b'{')
                os.close(w)
            with pytest.raises(PermissionError):
                handoff.line(stream, 0.1)
            if fault == 'timeout':
                os.close(w)
    else:
        if fault == 'pause':
            (args.controls / 'PAUSE').touch()
        else:
            (tmp_path / 'owner-start.json').write_text('{}')
            if fault == 'changed':
                row = dict(scope='other', prior=12, successor=13)
                (tmp_path / 'owner-transfer.json').write_text(json.dumps(row))
        with pytest.raises(PermissionError):
            handoff.transfer(args, [])
        assert not any(args.folder.iterdir())
