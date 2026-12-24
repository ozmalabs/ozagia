import json
from contextlib import nullcontext
import pytest
from ozagia.integrations.ozma import delivery_selection as selection


@pytest.mark.parametrize('fault', ['none', 'pause', 'changed', 'overlap', 'interrupted', 'publication', 'held'])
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
        return dict(status='review_required')

    monkeypatch.setattr(selection.delivery_cycle, 'cycle', run)
    folder = journal / selection.identity(plan['revision'], 'c'*40)
    if fault in ('interrupted', 'publication'):
        with pytest.raises(RuntimeError if fault == 'interrupted' else PermissionError):
            selection.select(*args)
    else:
        row = selection.select(*args)
    if fault == 'none':
        assert selection.select(*args) == row and calls == [False, True]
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
