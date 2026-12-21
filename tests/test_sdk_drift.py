import pytest

from ozagia.core import sdk_drift as m


def test_suite_import_path(tmp_path):
    import json
    import subprocess
    import sys
    from ozagia.core import sdk_range

    modules = tmp_path / 'cases'
    tools = tmp_path / 'tools'
    modules.mkdir()
    tools.mkdir()
    (tools / 'late_tool.py').write_text('value = 7\n')
    test = modules / 'test_late.py'
    test.write_text(f'''import sys, unittest
sys.path.insert(0, {str(tools)!r})
class Deferred(unittest.TestCase):
    def test_run(self):
        import late_tool
        self.assertEqual(late_tool.value, 7)
        self.assertNotIn({str(modules)!r}, sys.path)
''')
    raw = subprocess.check_output([sys.executable, '-IB', '-c', sdk_range.SUITE], cwd=tmp_path,
                                  input=json.dumps([str(test)]).encode())
    assert json.loads(raw) == dict(passed=['test_late.Deferred.test_run'], skipped=[], errors=[])


@pytest.mark.parametrize('fault', ['valid', 'dropped', 'replay', 'skipped', 'errors', 'tree', 'duplicate'])
def test_meta_comparison(fault):
    from copy import deepcopy
    from ozagia.core import sdk_meta_review as meta

    old = dict(baseline=dict(passed=['one'], errors=['rclone'], skipped=['mount']),
               candidate=dict(passed=['one', 'rclone'], errors=[], skipped=['mount']))
    result = deepcopy(old)
    result['baseline']['passed'].append('archive')
    result['candidate']['passed'].extend(['archive', 'retry'])
    result.update(revision=meta.REV, trees=meta.TREES[:], restored=deepcopy(result['baseline']))
    if fault == 'valid':
        meta.validate(result, old)
        return
    if fault == 'dropped':
        result['candidate']['passed'].remove('one')
    elif fault == 'replay':
        result['restored']['passed'].append('retry')
    elif fault == 'tree':
        result['trees'].reverse()
    elif fault == 'duplicate':
        result['candidate']['passed'].append('one')
    else:
        result['candidate'][fault].append('extra')
    with pytest.raises(ValueError):
        meta.validate(result, old)


@pytest.mark.parametrize('fault', ['valid', 'wrong', 'missing', 'survived', 'error', 'duplicate'])
def test_receipt_controls(fault):
    from ozagia.core import sdk_receipt_tests as receipts

    tests = ['retry', 'instance']
    row = dict(tests=tests[:], errors=[], details=[], excluded=[], failures=1, failed_tests=['retry'])
    if fault == 'valid':
        assert receipts.detected(row, tests) == ['retry']
        return
    if fault == 'wrong':
        row['failed_tests'] = ['unrelated']
    elif fault == 'missing':
        row['tests'].pop()
    elif fault == 'survived':
        row.update(failures=0, failed_tests=[])
    elif fault == 'error':
        row['errors'].append('instance')
    else:
        row.update(failures=2, failed_tests=['retry', 'retry'])
    with pytest.raises(ValueError):
        receipts.detected(row, tests)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'duplicate', 'error', 'setup', 'survived'])
def test_interaction_contracts(fault):
    from ozagia.core import sdk_interaction_tests as contracts

    expected = ['registry', 'controller', 'command', 'rpc']
    row = dict(tests=expected[:], errors=[], details=[], excluded=[], failures=1, failed_tests=['registry'])
    if fault == 'valid':
        assert contracts.detected(row, expected) == ['registry']
        return
    if fault == 'missing':
        row = dict(load_error='ValueError')
    elif fault == 'duplicate':
        row.update(failures=2, failed_tests=['registry', 'registry'])
    elif fault == 'error':
        row['errors'].append('command')
    elif fault == 'setup':
        row['details'].append(dict(stage='setup'))
    else:
        row.update(failures=0, failed_tests=[])
    with pytest.raises(ValueError):
        contracts.detected(row, expected)


@pytest.mark.parametrize('fault', ['valid', 'dropped', 'duplicate', 'skip', 'error', 'rollback', 'tree'])
def test_stack_review(fault):
    from ozagia.core import sdk_stack as stack

    prior = dict(passed=['one'], errors=['test_ozma_s3.Visibility.test_rclone'], skipped=[], rclone_status=501)
    after = dict(passed=prior['passed'] + prior['errors'] + ['two'], errors=[], skipped=[])
    result = dict(baseline=prior, restored=prior.copy(), candidate=after, revision=stack.REV, trees=stack.TREES[:])
    if fault == 'valid':
        stack.validate(result)
        return
    if fault == 'dropped':
        after['passed'].remove('one')
    elif fault == 'duplicate':
        after['passed'].append('two')
    elif fault == 'skip':
        after['skipped'].append('three')
    elif fault == 'error':
        after['errors'].append('three')
    elif fault == 'rollback':
        result['restored']['errors'] = []
    else:
        result['trees'].reverse()
    with pytest.raises(ValueError):
        stack.validate(result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'shifted', 'changed', 'replay'])
def test_dispatch_proposal(fault):
    from ozagia.core import sdk_dispatch_tests as dispatch

    lines = ['\n'] * 224
    lines[19] = '        verify(self.doc)\n'
    for n in (100, 110, 143, 168):
        lines[n-1] = '        verify(doc)\n'
    for n in (209, 214, 220):
        lines[n-1] = '        self.assertEqual(unit_observation(unit), {})\n'
    lines[25] = '            verify(doc)\n'
    if fault == 'missing':
        lines[19] = '\n'
    elif fault == 'shifted':
        lines.insert(0, '\n')
    elif fault == 'changed':
        lines[208] = '        unit_observation(unit)\n'
    source = ''.join(lines)
    if fault == 'valid':
        result = dispatch.propose(source)
        assert 'def test_reference_dispatch' in result and '            verify(doc)\n' in result
        assert result.count('self.observe_supported_unit(') == 3
    else:
        with pytest.raises(ValueError):
            dispatch.propose(dispatch.propose(source) if fault == 'replay' else source)


@pytest.mark.parametrize('fault', ['valid', 'mutated', 'replay', 'outcome', 'premature', 'fence'])
def test_lost_ack(fault):
    from ozagia.core import sdk_lost_ack as ack

    evidence = {}
    for name, version in [('before', 0), ('after', 1)]:
        row = dict(nodes={'publish': 'running', 'consume': 'pending'}, version=version,
                   body=ack.matrix.PATCH if version else None)
        evidence[name] = dict(exit=41 + version, interrupted=dict(row, active=1, fence=1),
                              reopened=dict(row, active=0, fence=2))
    if fault == 'valid':
        link = ack.summary('key', evidence)
        assert not link['dispatch_authorized'] and link['acceptance'] is None
        return
    target = evidence['after']['reopened']
    if fault == 'mutated':
        target['body'] = None
    elif fault == 'replay':
        target['version'] = 2
    elif fault == 'outcome':
        target['nodes']['publish'] = 'succeeded'
    elif fault == 'premature':
        target['nodes']['consume'] = 'running'
    else:
        target['fence'] = 1
    with pytest.raises(ValueError):
        ack.summary('key', evidence)


@pytest.mark.parametrize('fault', ['valid', 'repeat', 'swapped', 'fence', 'missing', 'grant'])
def test_local_dispatch(fault):
    from ozagia.core import sdk_local_dispatch as dispatch

    events = {phase: dispatch.expected(phase) for phase in dispatch.PHASES}
    if fault == 'repeat':
        events['reopen'] = events['forward']
    elif fault == 'swapped':
        events['reverse'].reverse()
    elif fault == 'fence':
        events['reverse'][0][-1] = 1
    elif fault == 'missing':
        events['forward'].pop()
    elif fault == 'grant':
        events['approval'] = True
    if fault == 'valid':
        dispatch.validate(events)
        assert [e[0] for e in events['reverse']] == ['consume', 'verify', 'apply']
    else:
        with pytest.raises(ValueError):
            dispatch.validate(events)


@pytest.mark.parametrize('fault', ['first', 'second', 'future', 'missing', 'modified', 'duplicate'])
def test_successor_selection(fault):
    from ozagia.core import sdk_successors as successor

    paths = [f'test_{i}.py' for i in range(40)]
    rev = successor.SECOND if fault == 'second' else successor.FIRST
    if fault == 'future':
        rev = 'a' * 40
    elif fault == 'missing':
        paths.pop()
    elif fault == 'modified':
        paths[0] = 'test_delta_etcd_live.py'
    elif fault == 'duplicate':
        paths[0] = paths[1]
    if fault in ('first', 'second'):
        selected = successor.selection(rev, paths)
        assert len(selected) == (58 if fault == 'first' else 64)
        assert ('conformance/suites/python/test_delta_sharepoint.py' in selected) == (fault == 'second')
    else:
        with pytest.raises(ValueError):
            successor.selection(rev, paths)


@pytest.mark.parametrize('fault', ['same', 'advanced', 'absent', 'invalid'])
def test_service_history(fault):
    from ozagia.core import sdk_history as history

    tip = history.sdk_tip
    value = {'same': tip.REV, 'advanced': 'b' * 40, 'absent': None, 'invalid': 'invalid'}[fault]
    stages = dict(sdk_tip=tip.report(value), sdk_service=tip.report(tip.REV))
    historical = history.service_view(stages)
    assert historical['sdk_tip']['tracking'] == tip.REV
    assert stages['sdk_tip']['tracking'] == value
    assert (stages['sdk_tip']['status'] == 'compared') == (fault == 'same')
    assert historical['sdk_tip']['acceptance'] is None


@pytest.mark.parametrize('fault', ['valid', 'duplicate', 'omitted', 'changed', 'error', 'overlap'])
def test_extra_sdk(fault):
    from ozagia.core import sdk_optional as extra

    prior = dict(passed=['existing'])
    remaining = ['a', 'b', 'c', 'd', 'pending']
    result = dict(passed=['existing', 'a', 'b', 'c', 'd'], errors=[], skipped=[])
    if fault == 'duplicate':
        result['passed'].append('existing')
    elif fault == 'omitted':
        result['passed'].pop()
    elif fault == 'changed':
        result['passed'][0] = 'unrelated'
    elif fault == 'error':
        result['errors'].append('a')
    elif fault == 'overlap':
        remaining.append('existing')
    if fault == 'valid':
        assert extra.coverage(prior, remaining, result) == dict(additional=remaining[:4], unique_passed=6,
                                                               remaining_skips=['pending'])
    else:
        with pytest.raises(ValueError):
            extra.coverage(prior, remaining, result)


@pytest.mark.parametrize('fault', ['valid', 'skipped', 'duplicate', 'version', 'modified'])
def test_context_bridge(monkeypatch, fault):
    from ozagia.core import sdk_context_bridge as bridge

    prior = dict(both=dict(passed=['test_repository_context.original'], skipped=[(bridge.CASE, 'unavailable')]))
    result = dict(passed=sorted([*prior['both']['passed'], bridge.CASE]), version='local')
    if fault == 'skipped':
        result['passed'].remove(bridge.CASE)
    if fault == 'duplicate':
        result['passed'].append(bridge.CASE)
    monkeypatch.setattr(bridge.sdk_tip, 'RESULT', m.digest(prior))
    monkeypatch.setattr(bridge, 'RESULT', m.digest(result))
    if fault == 'version':
        result['version'] = 'other'
    if fault == 'modified':
        prior['both']['skipped'].clear()
    if fault == 'valid':
        assert bridge.reconcile(prior, result) == []
    else:
        with pytest.raises(ValueError):
            bridge.reconcile(prior, result)


@pytest.mark.parametrize('fault', ['matched', 'advanced', 'missing', 'symbolic', 'indirect', 'invalid', 'replay'])
def test_sdk_tip(tmp_path, fault):
    from ozagia.core import sdk_tip as tip

    path = tmp_path / 'main'
    if fault == 'indirect':
        path.symlink_to(tmp_path / 'absent')
    elif fault != 'missing':
        path.write_text({'advanced': 'b' * 40, 'symbolic': 'ref: refs/heads/main',
                         'invalid': 'abc'}.get(fault, tip.REV) + '\n')
    value = tip.observe(path)
    assert tip.report(value)['status'] == {'matched': 'compared', 'replay': 'compared',
                                          'advanced': 'revision_review_required'}.get(fault, 'tracking_unavailable')
    if value == tip.REV:
        with pytest.raises(ValueError):
            tip.summary('key', value, tip.report(None))
    else:
        assert tip.summary('key', value, tip.report(value))['acceptance'] is None
    if fault == 'replay':
        with pytest.raises(ValueError):
            tip.summary('key', 'a' * 40, tip.report('b' * 40))


@pytest.mark.parametrize('fault', ['valid', 'skipped', 'missing', 'duplicate', 'replay', 'authority'])
def test_provider_matrix(tmp_path, monkeypatch, fault):
    from hashlib import sha256
    from ozagia.core import sdk_provider_matrix as matrix

    raw = b'private patch'
    monkeypatch.setattr(matrix, 'PATCH', sha256(raw).hexdigest())
    link = matrix.summary('a' * 64)
    path = tmp_path / link['file']
    matrix.storage_delivery.export(path, raw)
    queue = dict(snapshot=matrix.migration_delivery.V76, sdk_provider_matrix=link)
    assert matrix.current(tmp_path, queue)
    if fault == 'valid':
        assert link['acceptance'] is None and not link['publication_authorized']
        return
    if fault == 'skipped':
        link['skipped_per_tree'] = 0
    elif fault == 'missing':
        path.unlink()
    elif fault == 'duplicate':
        path.write_bytes(raw * 2)
    elif fault == 'replay':
        queue['snapshot'] = 'b' * 64
    else:
        link['publication_authorized'] = True
    assert not matrix.current(tmp_path, queue)


@pytest.mark.parametrize('fault', ['valid', 'stale', 'missing', 'duplicate', 'finding', 'fallback'])
def test_sdk_range(fault):
    from ozagia.core import sdk_range as review

    path = 'conformance/suites/python/test_delta_lease.py'
    plan = dict(fallback_used=fault == 'fallback', counts=dict(cap_exceeded=False),
                changed_files=list(review.sdk_expiry.BASE), selected_files=[path, 'other.py'])
    report = dict(test_plan=plan, base_commit=review.sdk_delta.REV, head_commit='h', preflight=dict(ok=True),
                  graph=dict(freshness='stale' if fault == 'stale' else 'fresh', snapshot_head='h'),
                  findings=['issue'] if fault == 'finding' else [], model_review=dict(status='not_run'),
                  tests_executed=False)
    edge = dict(src=1, tgt=2, type='tests_module')
    graph = dict(nodes=[dict(id=1, type='Test', attrs=dict(file=path, qualname='Cases.test_one')),
                        dict(id=2, key='file:python/ozma_sdk/delta_lease.py')],
                 edges=[edge, edge] if fault == 'duplicate' else [edge])
    ran = [] if fault == 'missing' else ['test_delta_lease.Cases.test_one']
    if fault == 'valid':
        result = review.reconcile(report, graph, 'h', ran)
        assert result['without_execution_record'] == ['other.py'] and result['acceptance'] is None
    else:
        with pytest.raises(ValueError):
            review.reconcile(report, graph, 'h', ran)


@pytest.mark.parametrize('fault', ['missing', 'engine', 'result', 'duplicate', 'grant'])
def test_sdk_minimum(monkeypatch, fault):
    from ozagia.core import sdk_minimum as minimum

    row = dict(sqlite='3.53.1', tests=['read', 'write'], failures=[])
    result = dict(baseline={}, candidate={'3.11.17': row})
    monkeypatch.setattr(minimum, 'RESULT', m.digest(result))
    minimum.validate(result)
    if fault == 'missing':
        result['candidate'].clear()
    elif fault == 'engine':
        row['sqlite'] = 'other'
    elif fault == 'result':
        row['failures'].append('read')
    elif fault == 'duplicate':
        row['tests'][1] = 'read'
    else:
        result['approval'] = True
    with pytest.raises(ValueError):
        minimum.validate(result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'altered', 'candidate', 'failed', 'duplicate', 'discovery'])
def test_sdk_base_ci(tmp_path, monkeypatch, fault):
    import json
    from hashlib import sha256
    from ozagia.core import sdk_base_ci as ci

    rows = []
    ok = dict(status='completed', conclusion='success')
    for name, run in ci.RUNS.items():
        workflow, _, jobs = ci.delivery_ci.RUNS[name]
        url = f'https://github.com/ozmalabs/ozma-sdk/actions/runs/{run}'
        row = dict(ok, name=name, headSha=ci.sdk_delta.REV, headBranch='main', event='push', attempt=1,
                   databaseId=run, workflowDatabaseId=workflow, url=url, jobs=[])
        for index, (label, count) in enumerate(jobs.items()):
            key = run * 10 + index
            steps = [dict(ok, name=str(n), number=n) for n in range(1, count + 1)]
            if label == 'python-minimum' and fault != 'discovery':
                steps[0]['name'] = ci.DISCOVERY
            row['jobs'].append(dict(ok, name=label, databaseId=key, url=f'{url}/job/{key}', steps=steps))
        rows.append(row)
    if fault == 'candidate':
        rows[0]['headSha'] = ci.sdk_integration.TREE
    elif fault == 'failed':
        rows[0]['jobs'][0]['steps'][0]['conclusion'] = 'failure'
    elif fault == 'duplicate':
        rows[0]['jobs'][0]['steps'][1]['number'] = 1
    raw = json.dumps(rows).encode()
    monkeypatch.setattr(ci, 'PIN', sha256(raw).hexdigest())
    if fault != 'missing':
        (tmp_path / ci.NAME).write_bytes(raw + (b' ' if fault == 'altered' else b''))
    result = ci.capture(tmp_path)
    assert result['candidate_ci'] is None and result['approval'] is None
    assert result['status'] == {'missing': 'awaiting_capture', 'altered': 'unreviewed_capture',
                                'valid': 'observed'}.get(fault, 'invalid_capture')


@pytest.mark.parametrize('fault', ['valid', 'duplicate', 'changed', 'missing', 'stale', 'override'])
def test_sdk_recovery(tmp_path, monkeypatch, fault):
    from hashlib import sha256
    from ozagia.core import sdk_integration as sdk

    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    root = tmp_path.resolve()
    names = ('lease.py', 'test_lease.py')
    files, original, backups = {}, {}, {}
    for name in names:
        (root / name).write_text('# ' + name)
        src = sdk.read(root, name)
        original[name] = src.sha256
        backups[name] = sdk.txn.write_source(root, src, '# new', error_cls=ValueError)
        files[name] = sha256(b'# new').hexdigest()
    monkeypatch.setattr(sdk.sdk_expiry, 'BASE', original)
    monkeypatch.setattr(sdk.sdk_lease_review, 'PRODUCT', sdk.digest({}))
    backup = root / backups[names[0]]
    if fault == 'valid':
        pending, found = sdk.apply(root, {}, files)
        assert pending == [] and set(found) == set(names)
        return
    if fault == 'duplicate':
        backup.with_name('copy_' + backup.name).write_bytes(backup.read_bytes())
    elif fault == 'changed':
        backup.write_text('modified')
    elif fault == 'missing':
        backup.unlink()
    elif fault == 'stale':
        (root / names[0]).write_text('external edit')
    else:
        monkeypatch.setenv('OZAGIA_STATE_DIR', 'other')
    with pytest.raises(ValueError):
        sdk.apply(root, {}, files)
    assert (root / names[1]).read_text() == '# new'


@pytest.mark.parametrize('name', ['os_leases', 'controller_hls', 'media_hls', 'console_contract', 'sdk_rollback', 'absent'])
def test_delivery_reconstruction(name):
    from ozagia.core import bootstrap_review as review, sdk_evidence, os_lease_review

    graph = dict(snapshot_digest=m.delivery.V76)
    stages = dict(requirements={task: dict(verification='verified') for task in (sdk_evidence.G07, sdk_evidence.G08,
                                                                              os_lease_review.TASK)})
    queue = dict(media_impact=dict(record='impact'), sdk_drift=dict(record='drift'))
    seen = []

    def read(key, kind):
        seen.append(kind)
        raise ValueError('missing durable record')

    review.audit_deliveries(graph, stages, queue, read)
    assert not seen
    if name == 'absent':
        return
    if name == 'controller_hls':
        from ozagia.core import media_hls_review
        # The prerequisite is independently checked by its own test case.
        from unittest.mock import patch
        queue['media_hls'] = dict(record='parent')
        with patch.object(media_hls_review, 'audit'), pytest.raises(ValueError, match='missing durable record'):
            stages[name] = queue[name] = dict(record='unbound')
            review.audit_deliveries(graph, stages, queue, read)
    else:
        stages[name] = queue[name] = dict(record='unbound')
        with pytest.raises(ValueError, match='missing durable record'):
            review.audit_deliveries(graph, stages, queue, read)
    assert len(seen) == 1


@pytest.mark.parametrize('fault', ['ignored', 'duplicate', 'absent', 'renamed', 'exit', 'summary'])
def test_os_lease_results(fault):
    from ozagia.core import os_lease_review as os_review

    names = os_review.TESTS
    text = 'running 12 tests\n' + ''.join(f'test {n} ... ok\n' for n in names)
    text += 'test result: ok. 12 passed; 0 failed; 0 ignored; 0 measured; 823 filtered out; finished in 0.1s\n'
    assert os_review.completed(0, text) == sorted(names)
    if fault == 'ignored':
        text = text.replace('0 ignored', '1 ignored')
    elif fault == 'duplicate':
        text = text.replace(names[0], names[1])
    elif fault == 'absent':
        text = text.replace('... ok', '... ignored', 1)
    elif fault == 'renamed':
        text = text.replace(names[0], 'other')
    elif fault == 'summary':
        text += text.splitlines()[-1]
    with pytest.raises(ValueError):
        os_review.completed(int(fault == 'exit'), text)


@pytest.mark.parametrize('fault', ['status', 'assertion', 'case', 'skip', 'dependency', 'exit'])
def test_controller_hls(fault):
    import json
    from types import SimpleNamespace
    from ozagia.core import controller_hls as h

    proof = h.expected(True)
    trace = (h.TEST + ':1888: in ' + h.CASE + '\nassert variant.status_code == 200\n'
             'E   assert (404 == 200)\n<Response [404 Not Found]>.status_code\n')
    proc = SimpleNamespace(returncode=1, stdout=(trace + json.dumps(proof)).encode())
    assert h.inspect(proc, True) == proof
    if fault == 'status':
        trace = trace.replace('404', '500')
    elif fault == 'assertion':
        trace = trace.replace('variant', 'master')
    elif fault == 'case':
        proof['phases'][1][0] = 'other'
    elif fault == 'skip':
        proof['phases'][1][2] = 'skipped'
    elif fault == 'dependency':
        proof['fastapi'] = 'other'
    else:
        proc.returncode = 0
    proc.stdout = (trace + json.dumps(proof)).encode()
    with pytest.raises(ValueError):
        h.inspect(proc, True)


@pytest.mark.parametrize('fault', ['route', 'missing', 'skip', 'sample', 'engine', 'grant'])
def test_hls_review(monkeypatch, fault):
    from ozagia.core import media_hls_review as hls

    result = dict(samples=[['master', '360p/index']], routes=[dict(manifest=['master', '360p/index'])],
                  tests=[['aligned', 'call', 'passed']], starlette='1.10.0')
    monkeypatch.setattr(hls, 'RESULT', m.digest(result))
    hls.validate(result)
    if fault == 'route':
        result['routes'][0]['manifest'].pop()
    elif fault == 'missing':
        result['tests'].clear()
    elif fault == 'skip':
        result['tests'][0][2] = 'skipped'
    elif fault == 'sample':
        result['samples'][0].pop()
    elif fault == 'engine':
        result['starlette'] = 'other'
    else:
        result['approval'] = True
    with pytest.raises(ValueError):
        hls.validate(result)


@pytest.mark.parametrize('fault', ['success', 'wrong_case', 'missing', 'unexpected', 'skip', 'setup'])
def test_console_probe(fault):
    import json
    from types import SimpleNamespace
    from ozagia.core import console_contract as console

    rows = console.expected(True)
    failure = b"E   AssertionError: ('settings', 200)\nE   assert 200 == 201\n"
    proc = SimpleNamespace(returncode=1, stdout=failure + json.dumps(rows).encode())
    assert console.inspect(proc, True) == rows
    if fault == 'success':
        proc.returncode = 0
    elif fault == 'wrong_case':
        rows[4][0] = 'other'
    elif fault == 'missing':
        rows.pop()
    elif fault == 'unexpected':
        rows.append(rows[0])
    elif fault == 'skip':
        rows[4][2] = 'skipped'
    else:
        rows[3][2] = 'failed'
    proc.stdout = failure + json.dumps(rows).encode()
    with pytest.raises(ValueError):
        console.inspect(proc, True)
    with pytest.raises(ValueError):
        console.inspect(SimpleNamespace(returncode=1, stdout=json.dumps(console.expected(True)).encode()), True)


@pytest.mark.parametrize('fault', ['prior', 'retry', 'result', 'patch', 'grant'])
def test_lock_review(monkeypatch, fault):
    from hashlib import sha256
    from ozagia.core import sdk_lease_review as review

    prior = dict(errors=['busy'])
    retry = dict(patches={name: 'test' for name in review.expiry.BASE})
    result = dict(patch=sha256(b'testtest').hexdigest(), approval=None)
    for name, row in [('PRIOR', prior), ('PRODUCT', retry), ('RESULT', result)]:
        monkeypatch.setattr(review, name, m.digest(row))
    monkeypatch.setattr(review, 'PATCH', result['patch'])
    assert review.checked(prior, retry, result) == b'testtest'
    if fault == 'prior':
        prior['errors'].clear()
    elif fault == 'retry':
        retry['attempt'] = 3
    elif fault == 'patch':
        retry['patches'][review.expiry.TEST] = 'other'
        monkeypatch.setattr(review, 'PRODUCT', m.digest(retry))
    elif fault == 'grant':
        result['approval'] = True
    else:
        result['errors'] = ['busy']
    with pytest.raises(ValueError):
        review.checked(prior, retry, result)


@pytest.mark.parametrize('fault', ['patch', 'before', 'after', 'grant'])
def test_lease_proposal(monkeypatch, fault):
    from ozagia.core import sdk_expiry as expiry

    proposal = dict(patch='original')
    result = dict(before=4, after=0, approval=None)
    monkeypatch.setattr(expiry, 'PROPOSAL', m.digest(proposal))
    monkeypatch.setattr(expiry, 'EVIDENCE', m.digest(result))
    expiry.validate(proposal, result)
    if fault == 'patch':
        proposal['patch'] = 'changed'
    else:
        result['approval' if fault == 'grant' else fault] = True
    with pytest.raises(ValueError):
        expiry.validate(proposal, result)


def test_storage_runner_binding():
    from ozagia.core import bundle_regression as suite, storage_review as review, sdk_successor

    parent = '8890cc542f51244ebf80156802f3efe832375c8be4c78fb934533aca503ca947'
    scope = dict(project='ozma-sdk', kind=suite.KIND, snapshot=suite.V76, inputs=m.digest(suite.scope()),
                 parents={suite.BUNDLE: parent})
    assert m.digest(scope) == review.REGRESSION == sdk_successor.PARENTS[suite.KIND]


@pytest.mark.parametrize('fault', ['before', 'after', 'grant', 'incident'])
def test_delta_projection(monkeypatch, fault):
    from ozagia.core import sdk_delta as delta

    monkeypatch.setattr(delta, 'BEFORE', m.digest(['FileNotFoundError']))
    monkeypatch.setattr(delta, 'AFTER', m.digest([]))
    result = dict(before=['FileNotFoundError'], after=[], incident=delta.INCIDENT)
    delta.validate(result)
    result[fault] = True
    with pytest.raises(ValueError):
        delta.validate(result)


@pytest.mark.parametrize('fault', ['forward', 'reverse', 'errors', 'removed', 'extra', 'grant'])
def test_registry_rollback(monkeypatch, fault):
    from ozagia.core import sdk_rollback as rollback

    monkeypatch.setattr(rollback, 'DIFF', m.digest(['add', 'remove']))
    prefix = 'test_registry_delta.Registry.test_'
    names = [prefix + 'existing'] + [prefix + 'lookup_' + str(i) for i in range(7)]
    ok = dict(count=8, tests=names, failures=0, errors=[], excluded=[], failed_tests=[])
    result = dict(forward='add', reverse='remove', successor=ok,
                  baseline=dict(ok, failures=7, failed_tests=names[1:]))
    rollback.validate(result)
    if fault in ('forward', 'reverse'):
        result[fault] = 'other'
    elif fault == 'errors':
        result['baseline']['errors'] = ['setup']
    elif fault == 'removed':
        result['baseline']['failed_tests'].pop()
    elif fault == 'extra':
        result['successor']['excluded'] = ['unknown']
    else:
        result['approval'] = True
    with pytest.raises(ValueError):
        rollback.validate(result)


@pytest.mark.parametrize(
    "fault", ["native", "error", "missing", "extra", "changed", "wrong_test", "count"]
)
def test_c2_comparison_scope(monkeypatch, fault):
    before = dict(
        excluded=["native"], count=1, tests=[m.FAILURE], errors=[], failures=0, failed_tests=[]
    )
    monkeypatch.setattr(m, "SUITE", m.digest(before))
    old = {str(i): "hash" for i in range(7)}
    current = {**old, "code-graph/draft-1": m.ADDED}
    control = dict(before, failures=1, failed_tests=[m.FAILURE])
    result = dict(
        previous=old, current=current, before=before, after=before.copy(), old_spec=control
    )
    m.validate(result)
    if fault == "native":
        result["after"]["excluded"] = []
    elif fault == "error":
        control["errors"] = ["setup"]
    elif fault == "missing":
        del current["code-graph/draft-1"]
    elif fault == "extra":
        current["other"] = "hash"
    elif fault == "changed":
        current["0"] = "replaced"
    elif fault == "wrong_test":
        control["failed_tests"] = ["other"]
    else:
        result["after"]["count"] = True
    with pytest.raises(ValueError):
        m.validate(result)
