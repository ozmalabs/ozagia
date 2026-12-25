import pytest
from ozagia.integrations.ozma.delivery_intake import validate


@pytest.mark.parametrize('fault', ['none', 'pause', 'wrong', 'changed', 'occupied', 'restart'])
@pytest.mark.parametrize('snapshot', [False, True])
def test_confirm_once(tmp_path, monkeypatch, fault, snapshot):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import delivery_intake as intake, sdk_premerge, sdk_events
    import shutil
    if not all(shutil.which(n) for n in ('inotifywait', 'setpriv')):
        pytest.skip('requires Linux watcher tools')
    args = SimpleNamespace(lock=tmp_path / 'capacity', branch_pin='branch', plan_pin='plan', evidence_pin='candidate')
    args.snapshot_reader = snapshot
    args.stream_reader = False
    args.query_reader = False
    args.response_reader = False
    args.lock.touch()
    for field in ('captures', 'candidate', 'sdk', 'controls'):
        path = tmp_path / field
        path.mkdir(mode=0o700)
        setattr(args, field, path)
    target = args.captures / 'verified.json'
    calls = []
    row = dict(merged='revision', main=dict(runs=[3, 1, 2], capture=intake.digest([1, 2, 3])))

    def github(*command):
        calls.append(int(command[2]))
        if fault == 'pause':
            (args.controls / 'PAUSE').touch()
        return 9 if fault == 'wrong' else calls[-1]

    def compare(*a, **kw):
        assert kw['web'] is True and kw['snapshot'] is snapshot
        return dict(row, changed=True) if fault == 'changed' and calls else row

    monkeypatch.setattr(sdk_premerge, 'github', github)
    monkeypatch.setattr(intake, 'original', lambda *a: b'revision\n')
    monkeypatch.setattr(intake.interaction_delivery, 'compare', compare)
    if fault == 'occupied':
        with sdk_events.owner(args.captures), pytest.raises(sdk_events.ScopeBusy):
            intake.confirm(args)
        assert not calls
    elif fault == 'restart':
        assert intake.confirm(args) == row
        before = intake.stamp(target)
        assert intake.confirm(args) == row and before == intake.stamp(target) and calls == [1, 2, 3]
    elif fault == 'none':
        assert intake.confirm(args) == row and calls == [1, 2, 3] and target.is_file()
    else:
        with pytest.raises(PermissionError):
            intake.confirm(args)
        assert not target.exists()


@pytest.mark.parametrize('fault', ['none', 'rank', 'snapshot', 'old', 'record', 'scope', 'dispatch', 'phase', 'expired'])
def test_only_observed_top_ranked_work(fault):
    tip = dict(tracking='revision', status='revision_review_required', approval=None, acceptance=None,
               publication_authorized=False, applied=False, dispatch_authorized=False, live_handover=False)
    record = dict(scope=dict(project='ozma-sdk', kind='sdk-tracking-observation-v1'), result=tip.copy())
    queue = dict(snapshot='snapshot', sdk_tip=dict(tip, record='key'))
    status = dict(phase='idle', next_wake_us=10**18, evidence=dict(snapshot='snapshot'))
    rank = dict(snapshot='snapshot', ranked=[dict(task='sdk:C2')])
    if fault == 'rank':
        rank['ranked'] = []
    if fault == 'snapshot':
        rank['snapshot'] = 'stale'
    if fault == 'old':
        queue['sdk_tip']['tracking'] = 'previous'
    if fault == 'record':
        record['result']['status'] = 'changed'
    if fault == 'scope':
        record['scope']['project'] = 'other'
    if fault == 'dispatch':
        queue['sdk_tip']['dispatch_authorized'] = record['result']['dispatch_authorized'] = True
    if fault == 'phase':
        status['phase'] = 'running'
    if fault == 'expired':
        status['next_wake_us'] = 0
    if fault == 'none':
        result = validate(queue, status, rank, 'revision', record)
        assert result['observation'] == 'key' and result['dispatch_authorized'] is False
    else:
        with pytest.raises(PermissionError):
            validate(queue, status, rank, 'revision', record)
