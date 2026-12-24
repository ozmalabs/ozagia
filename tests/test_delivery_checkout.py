import pytest
from ozagia.integrations.ozma.delivery_checkout import references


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
