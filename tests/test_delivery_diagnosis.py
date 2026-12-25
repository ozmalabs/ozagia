import json

import pytest

from ozagia.integrations.ozma.delivery_diagnosis import compare

@pytest.mark.parametrize('fault', ['none', 'oversize', 'hold_changed', 'pause', 'timeout'])
def test_bounded_job_reader_and_retained_replay(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import delivery_diagnosis as reader
    jobs = [dict(job=i, name=f'test (3.{i}, 3/4)', outcome='failure',
                 steps=[dict(name='Test', outcome='failure')]) for i in (12, 13)]
    held = dict(status='held', reason='hosted_ci', revision='head', run=1, jobs=jobs, repair_authorized=False)
    hold = tmp_path/'ci-hold.json'
    hold.write_text(json.dumps(dict(held=held)))
    target = tmp_path/'diagnosis.json'
    calls = []
    monkeypatch.setenv('UNRELATED_SETTING', 'omitted')

    def fetch(cmd, *, cwd, env, stdout, stderr, timeout, check):
        job = 12 + len(calls)
        assert cmd == ['prlimit', '--fsize=16777217:16777217', '--', 'gh', 'api', '--hostname',
                       'github.com', f'repos/ozmalabs/ozagia/actions/jobs/{job}/logs']
        assert timeout == 60 and check and stderr == reader.subprocess.DEVNULL
        assert 'UNRELATED_SETTING' not in env and env['GH_PROMPT_DISABLED'] == '1'
        calls.append(job)
        if fault == 'oversize':
            stdout.seek(16777216)
        if fault == 'timeout':
            raise reader.subprocess.TimeoutExpired(cmd, timeout)
        if fault == 'hold_changed':
            hold.write_text('{"held":{}}')
        stdout.write(f't FAILED tests/test_a.py::test_b - omitted {job}\nt 1 failed, 2 passed in 1s\n'.encode())

    def guard():
        if calls and fault == 'pause':
            raise PermissionError()

    monkeypatch.setattr(reader.subprocess, 'run', fetch)
    if fault != 'none':
        with pytest.raises((PermissionError, reader.subprocess.TimeoutExpired)):
            reader.diagnose(tmp_path, held, guard)
        assert calls == [12] and not target.exists()
        return
    reader.diagnose(tmp_path, held, guard)
    original = target.read_bytes(), target.stat().st_ctime_ns
    assert b'omitted' not in original[0] and json.loads(original[0])['repair_authorized'] is False
    reader.diagnose(tmp_path, held, guard)
    assert calls == [12, 13] and original == (target.read_bytes(), target.stat().st_ctime_ns)


@pytest.mark.parametrize('fault', ['none', 'truncated', 'different', 'duplicate', 'same', 'version', 'path', 'step'])
def test_summary_preserves_failure_and_drops_log_text(fault):
    jobs = [dict(job=i, name=f'test (3.{i}, 3/4)', outcome='failure',
                 steps=[dict(name='Test', outcome='failure')]) for i in (12, 13)]
    held = dict(status='held', reason='hosted_ci', revision='head', run=1, jobs=jobs, repair_authorized=False)
    raw = (b't src/ozagia/integrations/ozma/sdk_premerge.py:159: in capacity_slot\n'
           b"t     require(line.strip()==b'Watches established.')\n"
           b't FAILED tests/test_github_ci.py::test_route[held] - sensitive details\n'
           b't 1 failed, 23 passed in 2s\n')
    logs = {12:raw, 13:b't more details\n'+raw}
    if fault == 'none':
        report = compare(held, logs)
        assert report['status'] == 'held' and report['repair_authorized'] is False
        assert all(row['monitor_startup'] for row in report['reports'].values())
        assert 'details' not in json.dumps(report)
        return
    if fault == 'truncated':
        logs[13] = raw.split(b't 1 failed')[0]
    if fault == 'different':
        logs[13] = raw.replace(b'[held]', b'[pass]')
    if fault == 'duplicate':
        logs[13] = raw + raw
    if fault == 'same':
        logs[13] = raw
    if fault == 'version':
        jobs[1]['name'] = jobs[0]['name']
    if fault == 'path':
        logs[13] = raw.replace(b'tests/', b'../')
    if fault == 'step':
        jobs[0]['steps'][0]['name'] = 'Build'
    with pytest.raises(PermissionError):
        compare(held, logs)
