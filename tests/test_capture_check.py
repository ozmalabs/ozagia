import json
import shutil
import pytest
from ozagia.integrations.ozma import capture_check as check
from ozagia.integrations.ozma.sdk_events import ScopeBusy


@pytest.mark.parametrize('fault', ['none', 'STOP', 'PAUSE', 'changed', 'plan', 'different', 'timeout', 'owner'])
def test_capture_readback(tmp_path, monkeypatch, fault):
    if not all(shutil.which(n) for n in ('inotifywait', 'setpriv')):
        pytest.skip('requires Linux watcher tools')
    source, output, controls = [tmp_path / n for n in ('source', 'output', 'controls')]
    for d in (source, output, controls):
        d.mkdir(mode=0o700)
    lock = tmp_path / 'capacity'
    lock.touch()
    plan = tmp_path / 'plan'
    plan.write_text('{}')
    pin = check.digest({})
    target = source / 'capture.json'
    row = dict(plan_digest=pin, ready_for_review=True, passed=True, capture_digest='abc', approval=None,
               acceptance=None, dispatch_authorized=False)
    if fault != 'timeout':
        target.write_text(json.dumps(dict(row, run_file='abc-run.json', jobs_file='abc-jobs.json')))

    def hosted(path, expected, checkpoint):
        assert path == plan and expected == pin
        if fault in ('STOP', 'PAUSE'):
            (source / fault).touch()
        if fault == 'changed':
            target.write_text('{}')
        if fault == 'plan':
            plan.write_text('[]')
        checkpoint()
        return dict(row, passed=fault != 'different')

    monkeypatch.setattr(check, 'hosted', hosted)
    args = plan, pin, source, output, controls, lock
    result = output / 'comparison.json'
    if fault == 'none':
        assert check.compare(*args) == row
        before = check.stamp(result)
        assert check.compare(*args) == row and check.stamp(result) == before
    elif fault == 'owner':
        with check.owner(output), pytest.raises(ScopeBusy):
            check.compare(*args)
    else:
        with pytest.raises(TimeoutError if fault == 'timeout' else PermissionError):
            check.compare(*args, timeout=0.5)
        assert not result.exists()
