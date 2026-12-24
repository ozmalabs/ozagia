import json
import subprocess
import pytest
from ozagia.integrations.ozma import private_merge as pm


@pytest.mark.parametrize('fault', ['none', 'extra', 'changed', 'pause', 'interrupted', 'wrong_base',
                                   'missing_route', 'with_route', 'mode'])
def test_private_merge_ref_and_replay(tmp_path, monkeypatch, fault):
    maintenance = tmp_path / 'maintenance'
    stage = maintenance / 'stage/ozagia'
    output = maintenance / 'private'
    controls = tmp_path / 'controls'
    for path in (controls, stage, output / 'suite', maintenance / 'jobs'):
        path.mkdir(mode=0o700, parents=True)
    output.chmod(0o700)

    def git(*args, root=stage):
        return subprocess.check_output(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
                                        '-c', 'commit.gpgSign=false', '-c', 'core.hooksPath=/dev/null', *args],
                                       cwd=root).decode().strip()

    git('init', '--template=', '-q')
    revisions = []
    for name in ('base', 'source', 'repair'):
        (stage / 'example').write_text(name)
        git('add', 'example')
        git('commit', '-qm', name)
        revisions.append(git('rev-parse', 'HEAD'))
    base, source, head = revisions
    tree = git('rev-parse', 'HEAD^{tree}')
    transfer = dict(scope='scope', ledger='ledger', revision=head, tree=tree, vacant=True, effects=3, transitions=6)
    proof = dict(status='matched', base=source, revision=head, tree=tree, inventory='cases', tests=2)
    event = dict(ozagia=dict(base=base, skipped=[]), overview_integration=proof, overview_transfer=transfer)
    if fault in ('missing_route', 'with_route'):
        event['ozagia']['skipped'] = [pm.overview_integration.ROUTE]
    if fault == 'mode':
        output.chmod(0o755)
    raw = json.dumps(event).encode()
    (maintenance / 'jobs/result.json').write_bytes(raw)
    pin = pm.sha256(raw).hexdigest()
    marker = dict(scope='scope', ledger='ledger', report=pin, base=source, head=head, tree=tree,
                  inventory='cases', tests=2, published=False, approval=None, acceptance=None, dispatch_authorized=False)
    if fault == 'wrong_base':
        marker['base'] = base
    (stage / '.git/ozagia-stage.json').write_text(json.dumps(marker))
    monkeypatch.setattr(pm.supervised_ref, 'staged_tests', lambda *a, **kw: (('report', 'pin'), a[6]))
    monkeypatch.setattr(pm.overview_transfer, 'transfer', lambda *a, **kw: dict(transfer, reused=True))
    calls = []

    def suite(repo, plan, merged, report, checksum, check, folder, **kw):
        check()
        assert kw['route_manifest'] == (tmp_path / 'route' if fault == 'with_route' else None)
        done = folder / 'completed.json'
        reused = done.exists()
        if not reused:
            calls.append(merged['merge'])
            done.write_text('done')
        return dict(inventory='cases', passed=2, after='tests', reused=reused)

    monkeypatch.setattr(pm.merge_tests, 'retained_suite', suite)
    summary = dict(result=pin, suite=dict(after='pin'))
    args = maintenance, summary, tmp_path, controls, output, lambda: None
    if fault in ('wrong_base', 'missing_route', 'mode'):
        with pytest.raises(PermissionError):
            pm.integrate(*args)
        assert not calls
        return
    route = tmp_path / 'route' if fault == 'with_route' else None
    first = pm.integrate(*args, route=route)
    repo = output / 'integration.git'
    assert git('show', '-s', '--format=%P %T', pm.REF, root=repo).split() == [base, head, tree]
    assert not git('remote', root=repo) and not first['published']
    if fault == 'extra':
        git('update-ref', 'refs/heads/extra', head, root=repo)
    if fault == 'changed':
        git('update-ref', pm.REF, head, root=repo)
    if fault == 'pause':
        (controls / 'PAUSE').touch()
    if fault == 'interrupted':
        (output / 'suite/completed.json').unlink()
    if fault in ('none', 'with_route'):
        assert pm.integrate(*args, route=route) == dict(first, reused=True)
    else:
        with pytest.raises(PermissionError):
            pm.integrate(*args)
    assert calls == [first['revision']]
