import json

import pytest

from ozagia.integrations.ozma import merge_capture as capture


@pytest.mark.parametrize('fault', ['none', 'wrong_pin', 'changed', 'missing', 'public', 'held', 'stopped', 'replaced'])
def test_retained_premerge_capture(tmp_path, monkeypatch, fault):
    tmp_path.chmod(0o700)
    plan = dict(revision='a' * 40)
    pin = capture.digest(plan)
    run, jobs = dict(run=1), dict(jobs=[])
    checksum = capture.digest([run, jobs])
    stored = tmp_path / (pin + '-premerge.json')
    files = [tmp_path / (checksum + '-' + name + '.json') for name in ('run', 'jobs')]
    for file, value in zip(files, [run, jobs]):
        file.write_text(json.dumps(value))
    saved = dict(ready_for_review=fault != 'held', plan_digest=pin, revision=plan['revision'],
                 passed=True, capture_digest=checksum)
    stopped = False

    def check():
        if stopped:
            raise PermissionError()

    def reconcile(reviewed, first, second):
        assert reviewed == plan
        return dict(passed=True, capture_digest=capture.digest([first, second]))

    monkeypatch.setattr(capture, 'reconcile', reconcile)
    args = (plan, pin, tmp_path, check)
    assert capture.retained(*args) is None
    if fault == 'held':
        with pytest.raises(PermissionError):
            capture.retained(*args, save=saved)
        assert not stored.exists()
        return
    first = capture.retained(*args, save=saved)
    assert first == (*files, checksum)
    if fault == 'none':
        before = stored.stat().st_ctime_ns
        assert first == capture.retained(*args) == capture.retained(*args, save=saved)
        assert before == stored.stat().st_ctime_ns
        return
    if fault == 'changed':
        files[0].write_text('{}')
    if fault == 'missing':
        files[1].unlink()
    if fault == 'public':
        tmp_path.chmod(0o755)
    if fault == 'wrong_pin':
        plan['revision'] = 'b' * 40
    if fault == 'stopped':
        stopped = True
    if fault == 'replaced':
        stored.write_text(json.dumps(dict(plan='other', capture=checksum)))
    with pytest.raises(PermissionError):
        capture.retained(*args)
