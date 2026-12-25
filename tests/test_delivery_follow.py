import json
import pytest
from ozagia.integrations.ozma import delivery_follow as follow


def test_readers_serialize_before_taking_capacity(tmp_path):
    with follow.sdk_events.owner(tmp_path):
        with pytest.raises(TimeoutError), follow.returned_scope(tmp_path, lambda: None, 0.1):
            pytest.fail('admission owner was still active')
    with follow.returned_scope(tmp_path, lambda: None, 2):
        with pytest.raises(follow.sdk_events.ScopeBusy), follow.sdk_events.owner(tmp_path):
            pytest.fail('two simultaneous readers')
    with follow.sdk_events.owner(tmp_path):
        pass


@pytest.mark.parametrize('fault', ['none', 'replaced', 'pause', 'hold', 'priority', 'revision', 'proposal', 'overlap', 'lost'])
def test_follow_reopens_without_writing_work(tmp_path, monkeypatch, fault):
    journal, controls, output = (tmp_path/n for n in ('journal','controls','output'))
    for d in (journal, controls, output):
        d.mkdir(mode=0o700)
    lock = tmp_path/'capacity'
    lock.touch()
    sdk, revision, base = ('a'*40, 'b'*40, 'c'*40)
    folder = journal/follow.delivery_selection.identity(sdk, revision)
    scope = folder/'work/delivery'
    target = folder/'submission.json'
    from ozagia.integrations.ozma import sdk_portfolio_readers as readers
    tasks = [readers.PREFIX+n for n in ('C1','C0','C2','C3','Q1','D0.1')] + [readers.G08]
    ranking = dict(ranked=[dict(task=k,affected=10-i) for i,k in enumerate(tasks)],approval=None,
                   acceptance=None,dispatch_authorized=False,scope='offline SDK evidence only')
    start = dict(key=folder.name, intake=dict(revision=sdk,ranking=ranking),
                 priority=ranking['ranked'][2 if fault=='priority' else 0])
    cycle = dict(review_pin='pin', source=base if fault=='revision' else revision, sdk=sdk, base=base, status='review_required')
    proposal = dict(review='pin', head='d'*40, tree='e'*40, records='audit', tests=4,
                    publication_authorized=False, dispatch_authorized=False)
    waits = []

    def wait(path, dirs, guard, timeout):
        guard()
        assert path.parent in dirs and 0 < timeout <= 3600
        waits.append(path)
        if path != target:
            path.mkdir(mode=0o700)
            return
        for name, row in [(folder/'start.json', start), (scope/'cycle.json', cycle),
                          (folder/'result.json', dict(cycle, admission=follow.digest(start))), (target,proposal)]:
            name.write_text(json.dumps(row))
        if fault=='hold':
            (scope/'held.json').touch()

    def prepare(*args):
        assert args == (scope, controls, lock, follow.digest(cycle), 'dev/work')
        if fault=='replaced':
            target.rename(folder/'previous')
            target.write_text(json.dumps(proposal))
        if fault=='pause':
            (controls/'PAUSE').touch()
        return dict(proposal, tests=5) if fault=='proposal' else proposal

    monkeypatch.setattr(follow, 'wait_capture', wait)
    monkeypatch.setattr(follow.delivery_submission, 'prepare', prepare)
    args = journal, controls, lock, output, sdk, revision, base, 'dev/work'
    if fault=='overlap':
        with follow.sdk_events.owner(output), pytest.raises(follow.sdk_events.ScopeBusy):
            follow.follow(*args)
        assert not waits
    elif fault in ('none','lost'):
        row = follow.follow(*args)
        assert row['submission']==follow.digest(proposal) and row['approval'] is None
        before = {p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
        if fault=='lost':
            target.unlink()
            with pytest.raises(PermissionError):
                follow.follow(*args)
        else:
            assert follow.follow(*args)==row and before=={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
        assert waits==[folder, scope.parent, scope, scope/'operation', target]
    else:
        with pytest.raises(PermissionError):
            follow.follow(*args)
        assert not any(output.iterdir())
