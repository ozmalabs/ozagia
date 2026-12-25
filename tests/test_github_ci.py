import json

import pytest

from ozagia.integrations.github_ci import _digest, main, reconcile


@pytest.mark.parametrize('fault', ['none', 'action', 'id', 'head_sha', 'head_branch', 'run_attempt', 'event',
                                   'workflow_id', 'repository', 'head_repository', 'status'])
def test_completion_is_only_a_scoped_wakeup(fault):
    from ozagia.integrations.ozma.delivery_ci_event import completion
    repo = dict(full_name='ozmalabs/ozagia')
    plan = dict(repository=repo['full_name'], event='pull_request', revision='a'*40, branch='dev/work',
                run_id=78, attempt=1, workflow_id=456)
    run = dict(id=78, run_attempt=1, event='pull_request', head_repository=repo, workflow_id=456,
               status='completed', head_sha='a'*40, head_branch='dev/work', conclusion='failure')
    event = dict(action='completed', repository=repo, workflow_run=run)
    if fault == 'none':
        assert completion(plan, event) is None
        return
    if fault in ('repository', 'head_repository'):
        (event if fault == 'repository' else run)[fault] = dict(full_name='other/repo')
    elif fault == 'action':
        event[fault] = 'requested'
    else:
        run[fault] = True if fault == 'run_attempt' else 'different'
    with pytest.raises(PermissionError):
        completion(plan, event)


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


@pytest.mark.parametrize('mode', ['held', 'pass', 'pause', 'changed', 'overlap', 'replaced', 'conflict', 'promote'])
def test_ci_completion_routes_once(tmp_path, monkeypatch, mode):
    from ozagia.integrations.ozma import delivery_ci_event as event
    from ozagia.integrations.ozma.sdk_premerge import capacity_slot

    # This private lock is uncontended. Exercise the real flock without
    # requiring a Linux notification monitor for these routing tests.
    def immediate(lock, folder, controls, wait):
        assert wait is True
        return capacity_slot(lock, folder, controls, False)

    monkeypatch.setattr(event, 'capacity_slot', immediate)
    plan, run, page = captures()
    folder, controls, scope = (tmp_path / k for k in ('ci', 'controls', 'scope'))
    for d in (folder, controls, scope, scope/'operation', folder/'comparison', folder/'output'):
        d.mkdir(mode=0o700)
    lock = tmp_path/'heavy.lock'
    lock.touch()
    source = tmp_path/'plan.json'
    source.write_text(json.dumps(plan))
    packet = dict(status='review_required', head=plan['revision'], base=plan['base_revision'],
                  claim=dict(scope='s', prior=1, successor=2, overlap_denied=True, stale_denied=True),
                  ownership_return=dict(scope='s', returned_to=1, released_by=2, successor_excluded=True),
                  publication_authorized=False, dispatch_authorized=False, live_handover=False,
                  approval=None, acceptance=None, request_pin='q', result_pin='r', suite_pin='s', products_pin='p')
    pin = event.digest(packet)
    (scope/'first.json').write_text(json.dumps(dict(review_packet=packet, review_pin=pin)))
    calls = []

    def hosted(path, checksum, *, save, checkpoint):
        assert save and path == source and checksum == event.digest(plan)
        calls.append('capture')
        if mode == 'pause':
            (folder/'output'/'PAUSE').touch()
        if mode == 'replaced':
            source.rename(tmp_path/'old')
            source.write_text(json.dumps(plan))
        checkpoint()
        if mode == 'pass':
            return dict(passed=True, ready_for_review=True)
        job = page['jobs'][0]
        run['conclusion'] = job['conclusion'] = job['steps'][0]['conclusion'] = 'failure'
        result = dict(reconcile(plan, run, page), ready_for_review=False)
        for name, value in [('run', run), ('jobs', page)]:
            dest = tmp_path / ('held-' + result['capture_digest'] + '-' + name + '.json')
            dest.write_text(json.dumps(value))
            result[name + '_file'] = dest.name
        return result

    monkeypatch.setattr(event.supervised_ci, 'hosted', hosted)
    monkeypatch.setattr(event.delivery_observer, 'observe', lambda *a: calls.append('observe'))
    args = scope, controls, lock, folder, source, event.digest(plan), pin
    if mode == 'overlap':
        from ozagia.integrations.ozma.sdk_events import ScopeBusy
        with event.owner(folder), pytest.raises(ScopeBusy):
            event.consume(*args)
        assert not calls
    elif mode in ('pause', 'replaced'):
        with pytest.raises(PermissionError):
            event.consume(*args)
        assert calls == ['capture'] and not (folder/'ci-hold.json').exists()
    elif mode == 'pass':
        event.consume(*args)
        assert calls == ['capture', 'observe']
    else:
        held = event.consume(*args)
        receipt = folder/'ci-hold.json'
        before = receipt.stat().st_mtime_ns
        if mode == 'changed':
            next(tmp_path.glob('held-*-jobs.json')).write_text('{}')
            with pytest.raises((ValueError, PermissionError, KeyError)):
                event.consume(*args)
        elif mode in ('conflict', 'promote'):
            if mode == 'conflict':
                (folder/'comparison/comparison.json').write_text('{}')
            else:
                saved = json.loads(receipt.read_bytes())
                saved['comparison'].update(passed=True, ready_for_review=True)
                receipt.write_text(json.dumps(saved))
                before = receipt.stat().st_mtime_ns
            with pytest.raises(PermissionError):
                event.consume(*args)
        else:
            assert event.consume(*args) == held and held['status'] == 'held'
        assert calls == ['capture'] and receipt.stat().st_mtime_ns == before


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
