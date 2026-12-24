import pytest
from ozagia.integrations.ozma.interaction_delivery import validate


@pytest.mark.parametrize('fault', ['none', 'branch', 'parent', 'main', 'occupied', 'ci', 'approval'])
def test_c2_successor_preserves_separate_receipts(fault):
    from ozagia.integrations.ozma.interaction_delivery import successor
    prior = dict(status='matched', vacant=True, merged='storage', history='history')
    result = dict(status='matched', task='C2', base='storage', head='candidate', merged='interaction',
                  branch=dict(revision='candidate'), main=dict(revision='interaction', verified=True),
                  vacant=True, approval=None, acceptance=None, live_handover=False, dispatch_authorized=False)
    if fault == 'none':
        assert successor(prior, result) == dict(result, predecessor=prior, history='history')
        return
    if fault in ('main', 'branch'):
        result[fault]['revision'] = 'storage'
    if fault == 'parent':
        result['base'] = 'other'
    if fault == 'occupied':
        prior['vacant'] = False
    if fault == 'ci':
        result['main']['verified'] = False
    if fault == 'approval':
        result['approval'] = True
    with pytest.raises(PermissionError):
        successor(prior, result)


@pytest.mark.parametrize('fault', ['none', 'pid', 'unexpected', 'cases', 'rejected', 'matrix', 'tree',
                                   'branch', 'base', 'foreign', 'head', 'outcome'])
def test_native_delivery(fault):
    base = 'cd8ac6cdf83321c35fdd50e0b4814a4b1fc162cb'
    head = '0405f4c70e772e468f4c56bac903be5e5575c40b'
    tree = '5c10fa3d7f38001853c041c062e4e96e55074894'
    writer = dict(base=base, tree=tree, pid=12, files={'rust/ozma-interaction/src/lib.rs': 'a',
                                                      'rust/ozma-interaction/tests/hosts.rs': 'b'})
    review = dict(tree=tree, pid=13, passed=7, cases=43, rejected=24, approval=None,
                  matrix='75bd0f927a5e73d61fb592a4286599d5750770ab62296433a9a319cc2d189457')
    pr = dict(state='MERGED', isCrossRepository=fault == 'foreign', baseRefName='main', headRefOid=head,
              baseRefOid=base, headRefName='dev/native-interaction-replay', mergeCommit={'oid': 'merged'})
    if fault in ('cases', 'rejected', 'matrix', 'tree'):
        review[fault] = 'changed'
    if fault == 'pid':
        review['pid'] = writer['pid']
    if fault == 'unexpected':
        writer['files']['other'] = 'c'
    if fault == 'branch':
        pr['headRefName'] = 'dev/other'
    if fault == 'head':
        pr['headRefOid'] = 'b' * 40
    if fault == 'base':
        pr['baseRefOid'] = 'a' * 40
    if fault == 'outcome':
        pr['state'] = 'OPEN'
    proofs = [dict(value=v) for v in (writer, review, head)]
    if fault == 'none':
        assert validate(proofs, pr, 'merged').count(b'\0') == 2
    else:
        with pytest.raises(PermissionError):
            validate(proofs, pr, 'merged')
