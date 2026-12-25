import pytest
from ozagia.integrations.ozma import stream_ci as ci


@pytest.mark.parametrize('fault', ['none', 'base', 'task', 'duplicate', 'wrong_profile', 'no_snapshot'])
@pytest.mark.parametrize('response', [False, True])
def test_query_requires_all_distinct_predecessors(fault, response):
    from ozagia.integrations.ozma.interaction_delivery import successor
    prior = None
    for i, task in enumerate(('C2', 'web-subject', 'decoded-snapshot', 'stream-subject')):
        prior = dict(task=task, status='matched', vacant=True, merged=ci.MERGED, history='history',
                     main=dict(runs=[i]), branch=dict(runs=[10+i]), predecessor=prior)
    result = dict(task='stream-query', status='matched', vacant=True, base=ci.MERGED, merged=ci.QUERY_MERGED,
                  head=ci.QUERY_HEAD, branch=dict(revision=ci.QUERY_HEAD, runs=[21]),
                  main=dict(revision=ci.QUERY_MERGED, verified=True, runs=[22]),
                  approval=None, acceptance=None, live_handover=False, dispatch_authorized=False)
    if response:
        prior = successor(prior, result, web=True, snapshot=True, stream=True, query=True)
        result = dict(result, task='json-response', base=ci.QUERY_MERGED, head=ci.JSON_HEAD, merged=ci.JSON_MERGED,
                      main=dict(revision=ci.JSON_MERGED, verified=True, runs=[24]), branch=dict(revision=ci.JSON_HEAD, runs=[23]))
    if fault == 'none':
        assert successor(prior, result, web=True, snapshot=True, stream=True, query=True, response=response)['predecessor'] == prior
        return
    if fault == 'base':
        result['base'] = ci.BASE
    if fault == 'task':
        prior['task'] = 'decoded-snapshot'
    if fault == 'duplicate':
        result['main']['runs'] = [10]
    with pytest.raises(PermissionError):
        successor(prior, result, web=True, snapshot=fault != 'no_snapshot', stream=True, query=fault != 'wrong_profile', response=response)


@pytest.mark.parametrize('fault', ['none', 'workflow', 'run', 'job', 'skip', 'extra', 'wrong', 'missing', 'failed'])
@pytest.mark.parametrize('main', [True, False])
def test_stream_ci_exact_workflows_and_tag_skip(monkeypatch, main, fault):
    branch = 'main' if main else ci.BRANCH
    revision = ci.MERGED if main else ci.HEAD
    rows = []
    for i, name in enumerate([ci.PROTO, ci.TYPESCRIPT, ci.CONTROLLER if main else ci.PROTO], 1):
        workflow, job, pin = ci.JOBS[name]
        url = f'https://github.com/ozmalabs/ozma-sdk/actions/runs/{i}'
        ok = dict(status='completed', conclusion='success')
        count = {ci.PROTO: 7, ci.TYPESCRIPT: 13, ci.CONTROLLER: 8}[name]
        steps = [dict(ok, number=n, name=pin) for n in range(1, count+1)]
        if name == ci.TYPESCRIPT:
            steps[2].update(name='Check snapshot version', conclusion='skipped')
        jobs = [dict(ok, databaseId=i+5, url=f'{url}/job/{i+5}', name=job, steps=steps)]
        rows.append(dict(ok, databaseId=i, url=url, name=name, headSha=revision, headBranch=branch, jobs=jobs,
                         event='push' if main or i==1 else 'pull_request', attempt=1, workflowDatabaseId=workflow))
    monkeypatch.setattr(ci, '_digest', lambda steps: steps[0][1])
    if fault == 'none':
        report = ci.inventory(rows, revision, branch)
        assert report['steps'] == (28 if main else 27) and report['skipped'] == 1
        if not main:
            for row in rows:
                row.update(headSha=ci.QUERY_HEAD, headBranch=ci.QUERY_BRANCH)
            assert ci.inventory(rows, ci.QUERY_HEAD, ci.QUERY_BRANCH)['steps'] == 27
            from ozagia.integrations.ozma.sdk_premerge import reviewed_paths
            with pytest.raises(PermissionError):
                ci.inventory(rows, ci.JSON_HEAD, ci.JSON_BRANCH)
            with pytest.raises(PermissionError):
                reviewed_paths(ci.MERGED, ci.JSON_HEAD, ci.JSON_TREE, 'json-response')
            assert reviewed_paths(ci.QUERY_MERGED, ci.JSON_HEAD, ci.JSON_TREE, 'json-response').count(b'\0') == 2
            newer = [dict(r, headSha=ci.JSON_HEAD, headBranch=ci.JSON_BRANCH) for r in rows]
            assert ci.inventory(newer, ci.JSON_HEAD, ci.JSON_BRANCH)['steps'] == 27
            with pytest.raises(PermissionError):
                ci.inventory(rows, ci.HEAD, ci.QUERY_BRANCH)
            with pytest.raises(PermissionError):
                ci.inventory(rows, ci.QUERY_HEAD, ci.BRANCH)
        return
    if fault == 'workflow':
        rows[0]['workflowDatabaseId'] = 1
    if fault == 'run':
        rows[0]['attempt'] = 2
    if fault == 'job':
        rows[2]['jobs'][0]['databaseId'] = 6
    if fault == 'skip':
        rows[1]['jobs'][0]['steps'][2]['conclusion'] = 'success'
    if fault == 'extra':
        rows[1]['jobs'][0]['steps'][3]['conclusion'] = 'skipped'
    if fault == 'wrong':
        rows[1]['jobs'][0]['steps'][2]['name'] = 'Test'
    if fault == 'missing':
        rows.pop()
    if fault == 'failed':
        rows[1]['jobs'][0]['steps'][8]['conclusion'] = 'failure'
    with pytest.raises(PermissionError):
        ci.inventory(rows, revision, branch)
