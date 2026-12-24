import pytest
from ozagia.integrations.ozma import delivery_products as products


@pytest.mark.parametrize('fault', ['none', 'permission', 'patch', 'tests', 'callback', 'restored', 'publication',
                                   'revision', 'accepted', 'tree', 'approval', 'integrated'])
def test_product_holds(fault):
    limits = dict(approval=None, acceptance=None, integrated=False, dispatch_authorized=False, live_handover=False)
    check = dict(limits, verified=True, baseline=139, passed=148, added=list(range(9)), patch='patch', tree='tree')
    handoff = dict(base='controller', status='awaiting_contributor', publication_authorized=False, tree='tree')
    media = dict(status='verified', published=False, sdk='sdk', patch='patch', check=check, handoff=handoff)
    gateway = dict(limits, revision='controller', tests=20, patch=products.sdk_media.GATEWAY_PATCH,
                   restored=list(range(5)), callback={'pass': True}, publication='awaiting_contributor')
    if fault == 'none':
        products.inspect(media, gateway, 'sdk', 'controller')
        return
    if fault == 'permission':
        handoff['publication_authorized'] = True
    elif fault == 'callback':
        gateway['callback']['pass'] = False
    elif fault == 'restored':
        gateway['restored'] = [1] * 5
    elif fault == 'accepted':
        check['acceptance'] = True
    elif fault == 'tree':
        check['tree'] = 'other'
    else:
        gateway[fault] = 'changed'
    with pytest.raises(PermissionError):
        products.inspect(media, gateway, 'sdk', 'controller')
