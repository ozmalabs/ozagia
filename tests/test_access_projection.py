import pytest

from ozagia.core import access_projection as m


@pytest.mark.parametrize('fault', ['valid', 'grant', 'input', 'failed', 'skip', 'duplicate', 'rename', 'exit',
                                   'parent', 'scope', 'verification', 'queue', 'snapshot'])
def test_access_projection(monkeypatch, fault):
    files = m.fixtures()
    monkeypatch.setattr(m, 'projection', lambda graph: files)
    graph = dict(snapshot_digest=m.V76)
    cases = ['absent', 'visibility', 'identity', 'unchanged']
    cases.extend('rejected[' + case + ']' for case in ('schema', 'json', 'role', 'flag', 'principal', 'oversize'))
    ids = [m.TEST + '::test_' + case for case in cases]
    result = dict(code=0, failed=[], collected=ids, passed=ids.copy())
    row = dict(inputs=m.inventory(files), result=result, **m.LIMITS)
    verified = m.verify(graph, row)
    scope = dict(project='ozagia', inputs=m.digest(m.scope()))
    records = dict(parent=dict(result=dict(task=m.TASK), digest='base'),
                   run=dict(result=row, digest=m.digest(row), scope=dict(scope, parents={'parent':'base'})),
                   check=dict(digest=m.digest(verified), scope=dict(scope, parents={'run':m.digest(row)})))
    link = dict(record='run', verification='check', **verified)
    impl = dict(requirements={m.TASK:dict(check='parent')}, access_projection=link)
    queue = dict(access_projection=link.copy())
    if fault == 'grant':
        row['dispatch_authorized'] = 0
    if fault == 'input':
        row['inputs'].popitem()
    if fault == 'failed':
        result['failed'].append(ids[0])
    if fault == 'skip':
        result['passed'].pop()
    if fault == 'duplicate':
        result['passed'][0] = ids[0] = ids[1]
    if fault == 'rename':
        result['passed'][0] = ids[0] = 'other'
    if fault == 'exit':
        result['code'] = False
    if fault == 'parent':
        records['parent']['result']['task'] = 'other'
    if fault == 'scope':
        records['run']['scope']['inputs'] = 'changed'
    if fault == 'verification':
        records['check']['scope']['parents'] = {}
    if fault == 'queue':
        queue['access_projection']['acceptance'] = True
    if fault == 'snapshot':
        graph['snapshot_digest'] = 'other'

    def audit():
        m.audit(graph, impl, queue, lambda key, kind: records[key])

    if fault == 'valid':
        audit()
        assert verified['tests'] == 10 and verified['acceptance'] is None
    else:
        with pytest.raises(ValueError):
            audit()
