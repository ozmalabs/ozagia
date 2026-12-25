import json

import pytest

from ozagia.integrations.ozma import delivery_plan as plan


@pytest.mark.parametrize('fault', ['none', 'pause', 'replace', 'branch', 'run', 'held', 'number', 'changed'])
def test_discovery_reopens_only_bound_metadata(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma.sdk_premerge import capacity_slot
    monkeypatch.setattr(plan, 'capacity_slot', lambda path, folder, controls, wait:
                        capacity_slot(path, folder, controls, False))
    folder, controls, output = (tmp_path / name for name in ('folder', 'controls', 'output'))
    for d in (folder, controls, output):
        d.mkdir(mode=0o700)
    scope = folder/'work/delivery'
    (scope/'operation/maintenance/stage/ozagia').mkdir(parents=True)
    lock, template = tmp_path/'heavy.lock', tmp_path/'template.json'
    lock.touch()
    packet = dict(selections=15, repair=dict(rollback='restored'), result_pin='report')
    (scope/'first.json').write_text(json.dumps(dict(review_packet=packet)))
    row = dict(review=plan.digest(packet), branch='dev/feature', base='base', head='head', cycle='cycle',
               repository='ozmalabs/ozagia', base_branch='dev/supervised-execution')
    submission = folder/'submission.json'
    submission.write_text(json.dumps(row))
    prior = dict(jobs={}, repository=row['repository'], base_branch=row['base_branch'])
    template.write_text(json.dumps(prior))
    calls = []

    def find(*args):
        calls.append(args[5])
        metadata = dict(prior, revision='head', base_revision='base', pull_request=208, branch='dev/feature',
                        attempt=1, run_id=123)
        if fault == 'pause':
            (controls/'PAUSE').touch()
        if fault == 'replace':
            submission.rename(folder/'old')
            submission.write_text(json.dumps(row))
        if fault == 'branch':
            metadata['branch'] = 'dev/other'
        if fault == 'run':
            metadata['run_id'] = True
        args[6].write_text(json.dumps(metadata))
        return dict(plan=metadata, proposed_pin=plan.digest(metadata))

    monkeypatch.setattr(plan.supervised_ci, 'JOBS', plan.digest({}))
    monkeypatch.setattr(plan.supervised_ci, 'discover_staged', find)
    monkeypatch.setattr(plan.delivery_submission, 'prepare', lambda *a: row)
    args = folder, controls, lock, template, plan.digest(prior), plan.digest(row), 208, output
    if fault == 'held':
        (scope/'held.json').touch()
    if fault == 'number':
        args = (*args[:-2], 209, output)
    if fault in ('none', 'changed'):
        receipt = plan.discover(*args)
        before = (output/'discovery.json').stat()
        if fault == 'changed':
            path = output/'plan.json'
            path.write_text(json.dumps(dict(json.loads(path.read_bytes()), run_id=124)))
            with pytest.raises(PermissionError):
                plan.discover(*args)
        else:
            assert plan.discover(*args) == receipt and receipt['publication_authorized'] is False
        assert calls == [208] and (output/'discovery.json').stat() == before
    else:
        with pytest.raises(PermissionError):
            plan.discover(*args)
        assert not (output/'discovery.json').exists()
