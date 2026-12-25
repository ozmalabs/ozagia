import json

import pytest

from ozagia.integrations.github_ci import _digest, main, reconcile


def captures():
    repo = 'org/project'
    sha = '2' * 40
    url = f'https://github.com/{repo}/actions/runs/23'
    plan = dict(repository=repo, revision=sha, branch='topic', event='pull_request', pull_request=12,
                base_branch='main', base_revision='1'*40, workflow_id=17, path='.github/workflows/ci.yml',
                run_id=23, attempt=1, jobs={'tests': _digest([[2, 'Run tests']])})
    ok = dict(status='completed', conclusion='success')
    source = dict(url='https://api.github.com/repos/' + repo)
    pr = dict(number=12, head=dict(ref='topic', sha=sha, repo=source),
              base=dict(ref='main', sha='1'*40, repo=source))
    run = dict(**ok, id=23, workflow_id=17, run_attempt=1, html_url=url, path=plan['path'],
               event='pull_request', head_sha=sha, head_branch='topic', pull_requests=[pr],
               repository=dict(full_name=repo), head_repository=dict(full_name=repo))
    step = dict(**ok, number=2, name='Run tests')
    job = dict(**ok, id=45, name='tests', run_id=23, run_attempt=1, head_sha=sha,
               html_url=url+'/job/45', steps=[step])
    return plan, run, dict(total_count=1, jobs=[job])


def test_cross_event_and_revision_binding():
    plan, run, page = captures()
    result = reconcile(plan, run, page)
    assert result['passed'] and not result['dispatch_authorized'] and result['approval'] is None
    for change in [dict(base_revision='0'*40), dict(branch='main'), dict(revision='3'*40),
                   dict(pull_request=11), dict(workflow_id=18), dict(attempt=True), dict(event='push')]:
        with pytest.raises(ValueError):
            reconcile(plan | change, run, page)
    run['event'] = 'push'
    with pytest.raises(ValueError):
        reconcile(plan, run, page)
    for field in ('base_revision','base_branch','pull_request'):
        del plan[field]
    assert reconcile(plan | {'event':'push'}, run, page)['passed']


@pytest.mark.parametrize('fault', ['none', 'success', 'changed', 'attempt', 'association', 'skip'])
def test_failed_delivery_summary_binds_original_attempt(fault):
    from ozagia.integrations.ozma.delivery_ci_event import failure
    plan, run, page = captures()
    job = page['jobs'][0]
    if fault == 'skip':
        job['steps'][0]['conclusion'] = 'skipped'
    elif fault != 'success':
        run['conclusion'] = job['conclusion'] = job['steps'][0]['conclusion'] = 'failure'
    result = dict(reconcile(plan, run, page), ready_for_review=False)
    if fault == 'changed':
        result['capture_digest'] = 'x'*64
    if fault == 'attempt':
        job['run_attempt'] = 2
    if fault == 'association':
        run['pull_requests'][0]['head']['sha'] = 'a'*40
    if fault in ('none', 'skip'):
        held = failure(plan, result, run, page)
        assert held['jobs'][0]['job'] == 45 and held['jobs'][0]['steps'][0]['number'] == 2
        assert held['repair_authorized'] is held['dispatch_authorized'] is False and held['approval'] is None
    else:
        with pytest.raises((PermissionError, ValueError)):
            failure(plan, result, run, page)


@pytest.mark.parametrize('fault', ['partial', 'repeat', 'step', 'incomplete', 'fork', 'rerun', 'revision'])
def test_invalid_captures(fault):
    plan, run, page = captures()
    job = page['jobs'][0]
    if fault == 'partial':
        page['total_count'] = 2
    elif fault == 'repeat':
        page['jobs'].append(job)
    elif fault == 'step':
        job['steps'][0]['name'] = 'No tests'
    elif fault == 'incomplete':
        job['status'] = 'queued'
    elif fault == 'fork':
        run['head_repository']['full_name'] = 'other/project'
    elif fault == 'rerun':
        job['run_attempt'] = 2
    else:
        job['head_sha'] = 'f'*40
    with pytest.raises(ValueError):
        reconcile(plan, run, page)


def test_cli_rejects_hidden_skip_and_duplicate_fields(tmp_path, capsys):
    plan, run, page = captures()
    page['jobs'][0]['steps'][0]['conclusion'] = 'skipped'
    paths = [tmp_path/name for name in ('plan','run','jobs')]
    for path, data in zip(paths, (plan,run,page), strict=True):
        path.write_text(json.dumps(data))
    assert main(list(map(str,paths))) == 1
    assert json.loads(capsys.readouterr().out)['failures'] == ['tests:2']
    paths[0].write_text('{"attempt":1,' + json.dumps(plan)[1:])
    with pytest.raises(ValueError, match='duplicate'):
        main(list(map(str,paths)))
