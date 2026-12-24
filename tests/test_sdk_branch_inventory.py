import pytest

from ozagia.integrations.ozma import sdk_branch_inventory as branch


@pytest.mark.parametrize('fault', ['none','run','job','revision','attempt','workflow','event',
                                    'branch','missing','skip','rename','url'])
def test_paired_inventory(monkeypatch, fault):
    revision, name = 'a'*40, 'dev/example'
    ok = dict(status='completed', conclusion='success')
    rows = []
    for event in ('push','pull_request'):
        for workflow in ('Protocol compatibility','Core draft conformance'):
            number = len(rows)+1
            url = f'https://github.com/ozmalabs/ozma-sdk/actions/runs/{number}'
            wid, _, expected = branch.WORKFLOWS[workflow]
            jobs = []
            for i,(job,count) in enumerate(expected.items()):
                key = number*10+i
                steps = [dict(**ok, number=n+1, name='step') for n in range(count)]
                monkeypatch.setitem(branch.STEPS, job, branch._digest([[s['number'],s['name']] for s in steps]))
                jobs.append(dict(**ok,name=job,databaseId=key,url=f'{url}/job/{key}',steps=steps))
            rows.append(dict(**ok, name=workflow, event=event, headSha=revision, headBranch=name,
                             url=url, databaseId=number, workflowDatabaseId=wid, jobs=jobs, attempt=1))
    if fault == 'none':
        result = branch.inventory(rows,revision,name)
        assert result['steps']==122 and result['jobs']==12 and result['runs']==[1,2,3,4]
        return
    row = rows[-1]
    if fault=='job':
        row['jobs'][0].update(databaseId=10,url=row['url']+'/job/10')
    elif fault=='missing':
        row['jobs'].pop()
    elif fault in ('skip','rename'):
        row['jobs'][0]['steps'][0].update({'conclusion':'skipped'} if fault=='skip' else {'name':'changed'})
    else:
        row.update(dict(run={'databaseId':1},revision={'headSha':'b'*40},attempt={'attempt':True},
                        workflow={'workflowDatabaseId':3},event={'event':'push'},
                        branch={'headBranch':'main'},url={'url':'other'})[fault])
    with pytest.raises(PermissionError):
        branch.inventory(rows, revision, name)
