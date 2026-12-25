import pytest
from ozagia.integrations.ozma.delivery_checkout import references

@pytest.mark.parametrize('last', range(74, 80))
def test_capture_pairs_preserve_each_predecessor(tmp_path, last):
    from types import SimpleNamespace
    from ozagia.integrations.ozma.delivery_checkout import proposal_pairs
    names = ('interaction', 'web_subject', 'decoded_snapshot', 'stream_subject', 'stream_query', 'json_response','span')
    args = SimpleNamespace(extend_history=['', '', tmp_path/'72/proposed.json', '72', ''])
    for i, name in enumerate(names, 73):
        setattr(args, name, ['', tmp_path/str(i), '', '', str(i)] if i <= last else None)
    incoming = tmp_path/'incoming'
    paths, pins = proposal_pairs(args, incoming)
    assert list(zip(paths, pins)) == [(tmp_path/str(i)/'proposed.json', str(i)) for i in range(72,last)] + [
        (incoming/'proposed.json', str(last))]
    with pytest.raises(PermissionError):
        proposal_pairs(args, tmp_path/'73')
    args.web_subject = None
    with pytest.raises(PermissionError):
        proposal_pairs(args, incoming)


@pytest.mark.parametrize('fault', ['none', 'overlap', 'renew', 'old_release', 'stale', 'vacant', 'missing'])
def test_consumer_ownership_evidence(tmp_path, fault):
    from ozagia.integrations.ozma.delivery_checkout import verify_consumer
    from hashlib import sha256
    import json
    phases = dict(start=[1, 1], overlap='excluded', release='release', takeover=[2, 1],
                  old_write='fenced', old_release='fenced', renew=None, recover=[2, 2], stale='fenced',
                  finish='release', repeat_release='release')
    if fault in phases:
        phases[fault] = 'changed'
    if fault == 'missing':
        del phases['repeat_release']
    audit = dict(transitions=5, last_generation=2, last_revision=2, vacant=fault != 'vacant', renewal='a'*64)
    consumer = dict(revision='sdk', audit=audit, phases=phases, provider='local-mock')
    raw = json.dumps(dict(consumer=consumer, revision='sdk', status='passed', dispatch_authorized=False,
                          acceptance=None, independent_review=False)).encode()
    (tmp_path / 'operation').mkdir()
    (tmp_path / 'operation/event.json').write_bytes(raw)
    result = dict(event=sha256(raw).hexdigest(), delivery='sdk')
    if fault == 'none':
        assert verify_consumer(tmp_path, result)['phases'] == 11
    else:
        with pytest.raises(PermissionError):
            verify_consumer(tmp_path, result)


@pytest.mark.parametrize('fault', ['none', 'rollback', 'processes', 'vacant', 'effects', 'ledger', 'approval', 'pin'])
def test_bound_repair(tmp_path, fault):
    import json
    from hashlib import sha256
    from ozagia.integrations.ozma.delivery_checkout import verify_repair
    from ozagia.integrations.ozma.overview_verifier import CASES
    limits = dict(approval=None, acceptance=None, dispatch_authorized=False)
    repair = dict(limits, status='verified', rollback='restored', cases=list(CASES), baseline_failures=2,
                  candidate_passes=2, processes=[111, 222], candidate_tree='tree')
    transfer = dict(limits, vacant=True, effects=3, transitions=6, ledger='ledger', revision='head', tree='tree')
    if fault in ('rollback', 'processes'):
        repair[fault] = [111, 111] if fault == 'processes' else 'failed'
    elif fault not in ('none', 'pin'):
        transfer[fault] = 'changed'
    path = tmp_path / 'operation/maintenance/jobs/result.json'
    path.parent.mkdir(parents=True)
    raw = json.dumps(dict(ozagia=dict(overview_verification=repair), overview_transfer=transfer)).encode()
    path.write_bytes(raw)
    result = dict(result='0'*64 if fault == 'pin' else sha256(raw).hexdigest(),
                  private_merge=dict(limits, ledger='ledger', head='head', tree='tree'))
    if fault == 'none':
        assert verify_repair(tmp_path, result)['rollback'] == 'restored'
    else:
        with pytest.raises(PermissionError):
            verify_repair(tmp_path, result)


@pytest.mark.parametrize('fault', ['none', 'missing', 'extra', 'duplicate', 'invalid', 'order'])
def test_import_only_pinned_heads(fault):
    rows = [dict(number=n, headRefOid=f'{n:040x}') for n in range(60, 75)]
    if fault == 'missing':
        rows.pop(4)
    if fault == 'extra':
        rows.append(dict(number=75, headRefOid='a'*40))
    if fault == 'duplicate':
        rows[-1]['headRefOid'] = rows[0]['headRefOid']
    if fault == 'invalid':
        rows[-1]['headRefOid'] = 'HEAD'
    if fault == 'order':
        rows.reverse()
    args = dict(rows=rows[:-3]), [dict(pr=r) for r in rows[-3:]]
    if fault == 'none':
        refs = references(*args)
        assert len(refs) == 15 and refs['refs/ozagia/review/sdk74'] == rows[-1]['headRefOid']
        assert refs['refs/ozagia/history/72'] == rows[-3]['headRefOid']
    else:
        with pytest.raises(PermissionError):
            references(*args)
