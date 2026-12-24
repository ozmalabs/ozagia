import pytest
from ozagia.integrations.ozma.interaction_delivery import validate


@pytest.mark.parametrize('fault', ['none', 'prior', 'overlap', 'mutation', 'matrix', 'profile', 'branch'])
@pytest.mark.parametrize('snapshot', [False, True])
def test_web_subject_receipt(fault, snapshot):
    from ozagia.integrations.ozma.interaction_delivery import successor
    base = '1052cb7241d7934eb8a0612f1c85417f9ffd4aac'
    head = 'da66098f46f1144d684844269a2c2fc3c39daac1'
    tree = 'babe157d2958a1555ec1cec58bd30b0c57b5ee73'
    writer = dict(base=base, tree=tree, pid=1, files={'rust/ozma-interaction/src/lib.rs': 'a',
                                                     'rust/ozma-interaction/tests/ozagia.rs': 'b'})
    review = dict(tree=tree, pid=2, approval=None, passed=4, cases=32, rejected=16,
                  matrix='01831583fa9a570b59bc6786e59131431f1479ebc51df992f83ca411d8c7cb06',
                  mutation=['inspect_and_snapshot_match_only_the_requested_run', 'rendered_console_snapshots',
                            'subject_uses_declared_fields_and_requires_both'])
    pr = dict(number=74, state='MERGED', isCrossRepository=False, baseRefName='main', headRefOid=head,
              baseRefOid=base, headRefName='dev/web-subject-comparison', mergeCommit={'oid': 'merged'})
    prior = dict(status='matched', task='C2', merged=base, history='history', vacant=True,
                 main=dict(runs=[1]), branch=dict(runs=[2]))
    row = dict(task='web-subject', status='matched', vacant=True, base=base, merged='merged', head=head,
               main=dict(runs=[3], revision='merged', verified=True), branch=dict(runs=[4], revision=head),
               acceptance=None, approval=None, dispatch_authorized=False, live_handover=False)
    if snapshot:
        base = 'c0c8636cd927a49347de0bc691f25a369d14a201'
        head = '4476d531bc751d4cc18937d6592dc0d2bdc76a9d'
        tree = 'a76a4ac44c07f49d8744c309706c71b333cb05b5'
        writer.update(base=base, tree=tree)
        review.update(tree=tree, passed=6, mutation=['rendered_console_snapshots',
                      'route_distinguishes_snapshots_from_control_frames', 'route_uses_configured_subject_inside_frame_only'])
        pr.update(number=75, baseRefOid=base, headRefOid=head, headRefName='dev/decoded-snapshot-subject')
        prior = dict(prior, predecessor=prior, task='web-subject', merged=base, main=dict(runs=[5]), branch=dict(runs=[6]))
        row.update(task='decoded-snapshot', base=base, head=head, branch=dict(runs=[4], revision=head))
    if fault == 'prior':
        prior['task'] = 'other'
    if fault == 'overlap':
        prior.get('predecessor', prior)['main']['runs'] = [4]
    if fault == 'mutation':
        review['mutation'].pop()
    if fault == 'matrix':
        review['matrix'] = 'other'
    if fault == 'branch':
        pr['headRefName'] = 'dev/native-interaction-replay'

    def join():
        validate([dict(value=v) for v in (writer, review, head)], pr, 'merged', web=fault != 'profile', snapshot=snapshot)
        return successor(prior, row, web=True, snapshot=snapshot)

    if fault == 'none':
        assert join() == dict(row, predecessor=prior, history='history')
    else:
        with pytest.raises(PermissionError):
            join()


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
