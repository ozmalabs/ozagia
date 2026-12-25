import pytest

from ozagia.integrations.ozma import delivery_rehearsal as repair


@pytest.mark.parametrize('fault', ['none', 'generation', 'scope', 'release', 'order', 'epoch', 'holder', 'incomplete'])
def test_lease_pairs_are_exact(fault):
    rows = []
    for actor, role in [('producer','writer'), ('checker','review')]:
        lease = dict(id=actor, role=role, holder=dict(agent=actor), generation=1, revision=1,
                     graph=repair.KEY, scope='overview.'+repair.KEY, epoch=77)
        rows.append(dict(agent=actor, role=role, action='acquire', request='claim.'+actor, result=lease))
        rows.append(dict(agent=actor, role=role, action='release', request='release.'+actor,
                         result=dict(id=actor, action='release', revision=1)))
    if fault == 'none':
        repair.audit(rows, 77)
        return
    if fault in ('generation', 'scope', 'epoch'):
        rows[0]['result'][fault] = 2
    if fault == 'release':
        rows[3]['result']['id'] = 'producer'
    if fault == 'order':
        rows.reverse()
    if fault == 'incomplete':
        rows.pop()
    if fault == 'holder':
        rows[2]['result']['holder']['agent'] = 'producer'
    with pytest.raises(PermissionError):
        repair.audit(rows, 77)
