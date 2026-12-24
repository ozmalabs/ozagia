import pytest

from ozagia.integrations.ozma.catalog_observer import bind


@pytest.mark.parametrize('fault', ['none', 'base', 'head', 'published', 'report', 'ledger', 'scope',
                                   'inventory', 'tests', 'tree', 'occupied', 'effects', 'approved'])
def test_catalog_merge_binding(fault):
    request = dict(revision='source', base='previous')
    plan = dict(revision='repair', base_revision='previous')
    stage = dict(report='pin', base='source', head='repair', ledger='roles', scope='scope', tests=15,
                 tree='tree', inventory='cases', published=False, approval=None, acceptance=None,
                 dispatch_authorized=False)
    proof = dict(revision='repair', base='source', tree='tree', inventory='cases', tests=15, status='matched')
    transfer = dict(revision='repair', tree='tree', ledger='roles', scope='scope', vacant=True,
                    transitions=6, effects=3)
    event = dict(ozagia=dict(base='previous'), overview_integration=proof, overview_transfer=transfer)
    if fault == 'none':
        bind(event, stage, plan, 'pin', request)
        return
    if fault == 'occupied':
        transfer['vacant'] = False
    elif fault == 'effects':
        transfer['effects'] = 4
    elif fault == 'approved':
        stage['approval'] = True
    else:
        stage[fault] = 'other'
    with pytest.raises(PermissionError):
        bind(event, stage, plan, 'pin', request)
