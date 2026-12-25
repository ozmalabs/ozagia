import pytest

from ozagia.integrations.ozma import delivery_joint as joint


@pytest.mark.parametrize('fault',['none','paths','ownership','callback','revision','handoff','tree','patch','published'])
def test_same_base_and_disjoint_private_products(fault):
    media = joint.media
    check = dict(media.LIMITS,verified=True,baseline=139,passed=148,added=list(range(9)),patch='patch',tree=media.REVIEW_TREE)
    handoff = dict(media.LIMITS,base=media.BASE,patch='patch',tree=media.REVIEW_TREE,status='awaiting_contributor',
                   publication_authorized=False)
    run = dict(status='verified',published=False,sdk=joint.span_revision.MERGED,patch='patch',check=check,handoff=handoff)
    report = dict(ownership=dict(paths_with_one_owner=963),callback={'pass':True})
    gateway = dict(media.LIMITS,revision=media.BASE,tests=20,patch=joint.sdk_media.GATEWAY_PATCH,
                   restored=[joint.inventory_repair.TABLE,'controller/state.py','controller/stream.py','controller/api.py',
                             joint.sdk_media.GATEWAY_TEST],publication='awaiting_contributor',**report)
    if fault=='none':
        joint.combined(run,gateway,report)
        return
    if fault=='paths':
        gateway['restored'][0]=next(iter(media.TARGETS.values()))
    if fault=='ownership':
        gateway['ownership']=dict(paths_with_one_owner=962)
    if fault=='callback':
        gateway['callback']={'pass':False}
    if fault=='revision':
        gateway['revision']='other'
    if fault=='handoff':
        handoff['publication_authorized']=True
    if fault in ('tree','patch'):
        handoff[fault]='other'
    if fault=='published':
        run['published']=True
    with pytest.raises(PermissionError):
        joint.combined(run,gateway,report)
