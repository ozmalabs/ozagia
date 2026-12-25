import pytest
from ozagia.integrations.ozma import scene_delivery as scene


@pytest.mark.parametrize('fault',['none','event','wrong','missing','job','step','duplicate','cross','attempt'])
def test_direct_pushes_are_distinct_and_complete(fault):
    rows = []
    for revision in (scene.scene.FIRST,scene.scene.TIP):
        for workflow,counts in ((443561846,[7]),(445076985,[8]),(440446556,[10,10,10,10,14]),(463006756,[16])):
            jobs = [dict(databaseId=100*len(rows)+i,status='completed',conclusion='success',
                         steps=[dict(conclusion='success') for _ in range(count)]) for i,count in enumerate(counts)]
            rows.append(dict(databaseId=len(rows)+1,headSha=revision,workflowDatabaseId=workflow,event='push',
                             attempt=1,headBranch='main',status='completed',conclusion='success',jobs=jobs))
    if fault=='none':
        assert [row['steps'] for row in scene.inventory(rows)]==[85,85]
        return
    if fault=='event':
        rows[0]['event']='pull_request'
    if fault=='wrong':
        rows[0]['headSha']=scene.scene.TIP
    if fault=='missing':
        rows.pop()
    if fault=='job':
        rows[1]['jobs'][0]['conclusion']='cancelled'
    if fault=='step':
        rows[1]['jobs'][0]['steps'][0]['conclusion']='skipped'
    if fault=='duplicate':
        rows[4]['databaseId']=rows[0]['databaseId']
    if fault=='cross':
        rows[4]['jobs']=rows[0]['jobs']
    if fault=='attempt':
        rows[1]['attempt']=2
    with pytest.raises(PermissionError):
        scene.inventory(rows)
