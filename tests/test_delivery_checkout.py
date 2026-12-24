import pytest
from ozagia.integrations.ozma.delivery_checkout import references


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
