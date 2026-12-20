from copy import deepcopy

import pytest

from ozagia.core import prerequisite_suite as suite


@pytest.mark.parametrize('fault', ['valid', 'rename', 'duplicate', 'skip', 'exit', 'input', 'grant',
                                   'parent', 'scope', 'queue', 'missing', 'snapshot'])
def test_prerequisite_inventory(monkeypatch, fault):
    names = [f'test_case{i}' for i in range(25)]
    ids = [suite.TEST + '::' + name for name in names]
    ids.extend(ids[0] + f'[{i}]' for i in range(26))
    monkeypatch.setattr(suite, 'CASES', suite.digest(sorted(ids)))
    monkeypatch.setattr(suite, 'projection', lambda graph: ({}, names))
    graph = dict(snapshot_digest=suite.V76)
    run = dict(collected=ids, passed=ids.copy(), failed=[], code=0)
    record = dict(inputs=dict(suite.PINS), result=run, **suite.LIMITS)
    proof = suite.verify(graph, record)
    scope = dict(project='ozagia', inputs=suite.digest(suite.scope()))
    parents = {task: dict(digest=task) for task in suite.TASKS}
    records = dict(parents, job=dict(scope=dict(scope, parents={k:k for k in parents}),
                                     digest=suite.digest(record), result=record),
                   check=dict(scope=dict(scope, parents={'job':suite.digest(record)}), digest=suite.digest(proof)))
    link = dict(record='job', verification='check', **proof)
    impl = dict(requirements={task:dict(check=task) for task in parents}, prerequisite_suite=link)
    queue = dict(prerequisite_suite=deepcopy(link))
    if fault == 'rename':
        run['passed'][0] = ids[0] = 'other'
    if fault == 'duplicate':
        run['passed'][0] = ids[0] = ids[1]
    if fault == 'skip':
        run['passed'].pop()
    if fault == 'exit':
        run['code'] = False
    if fault == 'input':
        del record['inputs']['src/ozagia/core/security.py']
    if fault == 'grant':
        record['dispatch_authorized'] = 0
    if fault == 'parent':
        records['job']['scope']['parents'].popitem()
    if fault == 'scope':
        records['check']['scope']['inputs'] = 'other'
    if fault == 'queue':
        queue['prerequisite_suite']['tests'] = 52
    if fault == 'missing':
        del impl['prerequisite_suite']
    if fault == 'snapshot':
        graph['snapshot_digest'] = 'other'

    def audit():
        suite.audit(graph, impl, queue, lambda key, kind: records[key])

    if fault == 'valid':
        audit()
        assert proof['tests'] == 51 and proof['acceptance'] is None
    else:
        with pytest.raises(ValueError):
            audit()
