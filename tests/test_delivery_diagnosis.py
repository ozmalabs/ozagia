import json

import pytest

from ozagia.integrations.ozma.delivery_diagnosis import compare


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
