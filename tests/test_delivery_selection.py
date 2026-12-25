import json
from contextlib import nullcontext
import pytest
from ozagia.integrations.ozma import delivery_selection as selection


@pytest.mark.parametrize('fault', ['none', 'pause', 'changed', 'overlap', 'interrupted', 'publication', 'held',
                                  'proposal', 'invalid', 'lost', 'tampered', 'missing_result', 'conflict', 'partial',
                                  'unreadable', 'stopped_wait'])
def test_one_cycle_per_scope(tmp_path, monkeypatch, fault):
    journal, controls, incoming = [tmp_path / k for k in ('journal', 'controls', 'incoming')]
    for path in (journal, controls, incoming):
        path.mkdir(mode=0o700)
    plan = dict(revision='a'*40)
    (incoming / 'proposed.json').write_text(json.dumps(dict(plan=plan)))
    (controls / 'event-status.json').write_text('{"pid": 44}')
    template = tmp_path / 'request.json'
    request = dict(decoded_snapshot=['', '', '', '', selection.digest(plan)], controls=str(controls), lock='lock')
    template.write_text(json.dumps(request))
    args = template, selection.digest(request), tmp_path, incoming, 'b'*40, journal, 'c'*40, 'd'*40
    queue = dict(snapshot='snapshot', sdk_tip=dict(record='review'))
    pub = dict(publication=selection.digest([queue, {}]), watcher=44)
    intake = dict(observation='review')
    calls = []
    monkeypatch.setattr(selection, 'capacity_slot', lambda *a: nullcontext())
    monkeypatch.setattr(selection.portfolio_event, 'await_publication', lambda *a, **kw: pub)
    monkeypatch.setattr(selection.portfolio_event, 'confirm_watcher', lambda *a: None)
    monkeypatch.setattr(selection.bootstrap_review, 'read_pair', lambda *a: (queue, {}))
    monkeypatch.setattr(selection.bootstrap_review, 'read_record', lambda *a: {})
    monkeypatch.setattr(selection.sdk_portfolio_readers, 'select', lambda *a: dict(ranked=[dict(task='C2')]))
    monkeypatch.setattr(selection.delivery_intake, 'validate', lambda *a: intake)

    def run(reservation, replay_only, **kwargs):
        calls.append(replay_only)
        if fault == 'interrupted':
            raise RuntimeError('unknown outcome')
        if fault == 'held':
            return dict(status='held')
        scope = reservation / 'delivery'
        if not replay_only:
            (scope / 'operation').mkdir(parents=True)
            (scope / 'operation/intake.json').write_text(json.dumps(intake))
            (scope / 'publication.json').write_text(json.dumps({} if fault == 'publication' else pub))
        return dict(status='review_required', review_pin='review', head='head')

    monkeypatch.setattr(selection.delivery_cycle, 'cycle', run)
    folder = journal / selection.identity(plan['revision'], 'c'*40)
    if fault == 'none':
        with pytest.raises(PermissionError):
            selection.select(*args,replay_only=True)
        assert not any(journal.iterdir()) and not calls
    if fault in ('unreadable', 'stopped_wait'):
        def failed(state, waiting, runtime, *, checkpoint, extra_dirs, expected_revision):
            assert not folder.exists() and not list(waiting.iterdir())
            assert journal in extra_dirs and expected_revision == plan['revision']
            if fault == 'stopped_wait':
                (journal/'PAUSE').touch()
            checkpoint()
            raise ValueError('invalid input file')
        monkeypatch.setattr(selection.portfolio_event, 'await_publication', failed)
        with pytest.raises(PermissionError if fault == 'stopped_wait' else ValueError):
            selection.select(*args)
        assert not folder.exists() and not calls
        if fault == 'stopped_wait':
            return
        monkeypatch.setattr(selection.portfolio_event, 'await_publication', lambda *a, **kw: pub)
        assert selection.select(*args)['status'] == 'review_required' and calls == [False]
        return
    if fault in ('proposal', 'invalid', 'lost', 'tampered'):
        from ozagia.integrations.ozma import delivery_submission
        def prepare(scope, controls, lock, pin, branch):
            assert branch == 'dev/example' and scope == folder/'work/delivery'
            if fault == 'lost' and len(calls) == 1:
                raise RuntimeError('interrupted after result')
            return dict(review='review', head='head', base='d'*40, publication_authorized=False)
        monkeypatch.setattr(delivery_submission, 'prepare', prepare)
        with pytest.raises(PermissionError):
            selection.select(*args, proposal_branch='dev/supervised-execution')
        assert not folder.exists()
        if fault == 'invalid':
            return
        target = folder/'submission.json'
        if fault == 'lost':
            with pytest.raises(RuntimeError):
                selection.select(*args, proposal_branch='dev/example')
            assert not target.exists()
        selection.select(*args, proposal_branch='dev/example')
        before = target.stat().st_mtime_ns
        with pytest.raises(PermissionError):
            selection.select(*args, proposal_branch='dev/other')
        if fault == 'tampered':
            target.write_text('{}')
            with pytest.raises(PermissionError):
                selection.select(*args, proposal_branch='dev/example')
            assert target.read_text() == '{}'
        else:
            selection.select(*args, proposal_branch='dev/example')
            assert target.stat().st_mtime_ns == before
        assert calls == ([False, True, True] if fault == 'lost' else [False, True])
        return
    if fault in ('interrupted', 'publication'):
        with pytest.raises(RuntimeError if fault == 'interrupted' else PermissionError):
            selection.select(*args)
    else:
        row = selection.select(*args)
    if fault in ('missing_result', 'conflict', 'partial'):
        scope = folder/'work/delivery'
        cycle = {k:v for k,v in row.items() if k != 'admission'}
        (folder/'result.json').unlink()
        if fault != 'partial':
            (scope/'cycle.json').write_text(json.dumps(cycle))
        if fault == 'conflict':
            (scope/'held.json').write_text('{}')
        if fault == 'missing_result':
            assert selection.select(*args) == row and calls == [False, True]
            assert json.loads((folder/'result.json').read_bytes()) == row
        else:
            with pytest.raises(PermissionError):
                selection.select(*args)
            assert calls == [False] and not (folder/'result.json').exists()
        return
    if fault == 'none':
        with pytest.raises(PermissionError):
            selection.select(*args,replay_only=True)
        cycle = {k:v for k,v in row.items() if k != 'admission'}
        (folder/'work/delivery/cycle.json').write_text(json.dumps(cycle))
        assert selection.select(*args,replay_only=True) == row and calls == [False, True]
        return
    if fault == 'pause':
        (controls / 'PAUSE').touch()
    if fault == 'changed':
        args = (*args[:-1], 'e'*40)
    if fault == 'overlap':
        with selection.sdk_events.owner(folder), pytest.raises(selection.sdk_events.ScopeBusy):
            selection.select(*args)
    else:
        with pytest.raises(PermissionError):
            selection.select(*args)
    assert calls == [False]
