import pytest

from ozagia.core.diagnostic_suite import classify


def example():
    name = "suite.Test.test_example (value=1)"
    return dict(
        status="control_test_error",
        baseline_count=1,
        observation=dict(
            tests=["suite.Test.test_example"],
            count=1,
            excluded=[],
            errors=[name],
            details=[dict(test=name, stage="test", exception="ValueError")],
            failures=1,
            failed_tests=["suite.Test.test_example"],
        ),
    )


@pytest.mark.parametrize('fault', ['valid', 'category', 'counts', 'credit', 'stage', 'grant', 'parent',
                                   'missing', 'empty'])
def test_control_audit(fault):
    from ozagia.core.drain_review import control_audit, digest

    result = example()
    ref = dict(source='example.py', line=8, status=result['status'])
    findings = {'probe': ref}
    diagnoses = dict(findings=findings, classification='check')
    item = dict(ref, **classify(result))
    summary = dict(items={'probe': item}, counts={'mixed': 1}, coverage_credit=False,
                   approval=None, dispatch_authorized=False)
    jobs = dict(probe=dict(kind='diagnose-v1', project='ozma-sdk'),
                check=dict(kind='control-classification-v1', project='ozagia'))
    rows = dict(probe=dict(scope=dict(jobs['probe'], parents={}, inputs='pin'), result=result, digest=digest(result)),
                check=dict(scope=dict(jobs['check'], parents={'probe': digest(result)}, inputs=digest(findings)),
                           result=summary))
    if fault == 'category':
        item['category'] = 'detected'
    elif fault == 'counts':
        summary['counts'] = {}
    elif fault == 'credit':
        summary['coverage_credit'] = 0
    elif fault == 'stage':
        item['stages'] = ['setup']
    elif fault == 'grant':
        summary['dispatch_authorized'] = True
    elif fault == 'parent':
        rows['check']['scope']['parents']['probe'] = 'other'
    elif fault == 'missing':
        del jobs['probe']
    elif fault == 'empty':
        diagnoses.update(findings={}, classification=None)

    def audit():
        control_audit(jobs, diagnoses, lambda key, kind: rows[key])

    if fault != 'valid':
        with pytest.raises(ValueError):
            audit()
        return
    audit()
    jobs['old'] = jobs['probe']
    jobs['probe'] = dict(kind='subtest-replay-v2', project='ozma-sdk')
    old = example()
    old['observation']['details'] = []
    rows['old'] = dict(scope=rows['probe']['scope'], result=old, digest=digest(old))
    rows['probe']['scope'] = dict(jobs['probe'], parents={'old': digest(old)}, inputs='pin')
    audit()
    rows['probe']['scope']['inputs'] = 'other'
    with pytest.raises(ValueError):
        audit()


@pytest.mark.parametrize('fault', ['valid', 'action', 'owner', 'line', 'consumers', 'grant', 'status',
                                   'parent', 'missing', 'duplicate'])
def test_gap_review(fault):
    from ozagia.core.drain_review import gap_review, digest
    from ozagia.core.selection_history import OWNER_TEST

    probe = dict(test=OWNER_TEST, line=12)
    consumers = [dict(task='C3', record='probe-a'), dict(task='D0.1', record='probe-b')]
    name = 'a' * 64
    shared = {name: dict(parents=consumers, outcome='error_review')}
    raw = dict(probe=probe, outcome='error_review')
    files = {name: raw, 'storage-suite': {'status': 'suite_passed'}}
    findings = dict(snapshot='s', findings={'diagnostic': {}})
    status = 'control_test_error'
    diag = dict(scope=dict(inputs=digest([raw, files['storage-suite']])), result=dict(status=status), digest='d')
    scope = dict(snapshot='s', project='ozma-sdk', kind='consumer-gap-v1', parents={'diagnostic': 'd'},
                 inputs=digest([dict(probe=probe, parents=consumers), status]))
    key = digest(scope)
    jobs = {key: scope, 'diagnostic': dict(project='ozma-sdk', kind='diagnose-v1')}
    result = dict(consumers=consumers.copy(), owner=OWNER_TEST, line=12, owner_result=status,
                  action='review owner exception', approval=None)
    rows = {key: dict(scope=scope, result=result), 'diagnostic': diag}
    if fault == 'parent':
        diag['digest'] = 'changed'
    elif fault == 'missing':
        del jobs[key]
    elif fault == 'duplicate':
        jobs['other'] = scope
    else:
        result.update({'action': dict(action='resolved'), 'owner': dict(owner='other'), 'line': dict(line=13),
                       'consumers': dict(consumers=consumers[:1]), 'grant': dict(dispatch_authorized=True),
                       'status': dict(owner_result='assertion_failure')}.get(fault, {}))

    def audit():
        gap_review(jobs, findings, shared, files.__getitem__, lambda k, kind: rows[k])

    if fault == 'valid':
        audit()
    else:
        with pytest.raises(ValueError):
            audit()


@pytest.mark.parametrize('fault', ['valid', 'baseline', 'skipped', 'error', 'wrong_test', 'survivor',
                                   'changed', 'grant'])
def test_cursor_boundary(fault):
    from ozagia.core import cursor_boundary as m

    tests = [m.TEST + '::test_terminal_cursor', m.TEST + '::test_final_page']
    witness = [m.TEST + '::test_extra_page']
    result = dict(baseline=dict(collected=tests, passed=tests.copy(), failed=[], code=0),
                  control=dict(collected=tests, passed=[], failed=tests.copy(), code=1),
                  witness=dict(collected=witness, passed=witness.copy(), failed=[], code=0),
                  scope='isolated SDK pagination tests only', **m.LIMITS)
    if fault == 'baseline':
        result['baseline']['code'] = False
    elif fault == 'skipped':
        result['baseline']['passed'].pop()
    elif fault == 'error':
        result['control']['code'] = 3
    elif fault == 'wrong_test':
        result['control']['failed'][0] = 'other'
    elif fault == 'survivor':
        result['control'] = result['baseline']
    elif fault == 'changed':
        result['witness']['passed'] = []
    elif fault == 'grant':
        result['applied'] = True
    if fault == 'valid':
        m.validate(result)
    else:
        with pytest.raises(ValueError):
            m.validate(result)


@pytest.mark.parametrize('fault', ['valid', 'baseline', 'exception', 'missing', 'duplicate', 'wrong_case',
                                   'grant', 'control'])
def test_storage_boundaries(fault):
    from ozagia.core import storage_boundaries as m
    cases = dict(zip(('31', '34', '48', '57', '65'),
                     ('conflict', 'stale', 'receipt', 'unavailable', 'caller'), strict=True))
    names = [m.TEST + '::test_' + n for n in cases.values()]
    controls = {k: dict(code=1, collected=[n], passed=[], failed=[n])
                for k, n in zip(cases, names, strict=True)}
    error = [m.TEST + '::test_first_commit_error']
    result = dict(baseline=dict(code=0, collected=names, passed=names.copy(), failed=[]),
                  controls=controls, setup_error=dict(code=0, collected=error, passed=error, failed=[]),
                  excluded=[29], scope='isolated reference model only', coverage_credit=False, **m.LIMITS)
    if fault == 'valid':
        m.validate(result)
        return
    if fault == 'baseline':
        result['baseline']['code'] = False
    elif fault == 'exception':
        controls['31']['code'] = 3
    elif fault == 'missing':
        controls.pop('48')
    elif fault == 'duplicate':
        result['baseline']['passed'][1] = names[0]
    elif fault == 'wrong_case':
        controls['57'] = controls['65']
    elif fault == 'grant':
        result['coverage_credit'] = True
    elif fault == 'control':
        result['excluded'] = []
    with pytest.raises(ValueError):
        m.validate(result)


@pytest.mark.parametrize('fault', ['valid', 'baseline', 'missing', 'error', 'skipped', 'grant', 'duplicate',
                                   'wrong_case'])
def test_storage_combined(monkeypatch, fault):
    from ozagia.core import storage_combined as m
    base = dict(tests=['original'], count=1, failed_tests=[], failures=0, details=[], errors=[], excluded=[])
    monkeypatch.setattr(m, 'BASELINE', m.digest(base))
    names = ['test_storage_supplement.StorageSupplement.test_' + n for n in
             ('caller', 'conflict', 'final_page', 'receipt', 'stale', 'terminal_cursor', 'unavailable')]
    candidate = dict(base, tests=['original', *names], count=8)
    controls = {line: dict(candidate, failures=len(indices), failed_tests=[names[i] for i in indices])
                for line, indices in {'31': [1], '34': range(6), '48': [3], '57': [0, 6],
                                      '65': [0], '84': [2, 5]}.items()}
    error = "test_authority_boundaries.AuthorityBoundaries.test_receipt (case='Q04-same-instance')"
    controls['48'].update(errors=[error], details=[dict(test=error, exception='Refused', stage='test',
        frames=[['conformance/suites/core/test_authority_boundaries.py', 52], ['tools/storage_reference.py', 49]])])
    result = dict(baseline=base, candidate=candidate, controls=controls, excluded=[29],
                  supplement=m.SUPPLEMENT, coverage_credit=False, **m.cursor.LIMITS)
    if fault == 'valid':
        m.validate(result)
        return
    if fault == 'baseline':
        base['count'] = True
    elif fault == 'missing':
        del controls['84']
    elif fault == 'error':
        controls['48'].update(errors=[], details=[])
    elif fault == 'skipped':
        candidate['tests'].pop()
    elif fault == 'grant':
        result['coverage_credit'] = True
    elif fault == 'duplicate':
        candidate['tests'][0] = names[0]
    elif fault == 'wrong_case':
        controls['65']['failed_tests'] = [names[1]]
    with pytest.raises(ValueError):
        m.validate(result)


@pytest.mark.parametrize('fault', ['valid', 'baseline', 'missing', 'error', 'extra', 'grant', 'wrong_case', 'changed'])
def test_receipt_repair(monkeypatch, fault):
    from copy import deepcopy
    from ozagia.core import receipt_repair as m

    monkeypatch.setattr(m.combined, 'validate', lambda _: None)
    base = dict(tests=['receipt', 'supplement'], failures=0, failed_tests=[], errors=[], details=[])
    parent = dict(candidate=base, controls={'48': dict(base, failures=1, failed_tests=['supplement'],
                                                      errors=[m.CASE], details=[{'exception': 'Refused'}])})
    result = dict(baseline=deepcopy(base), control=dict(base, failures=2, failed_tests=[m.CASE, 'supplement']),
                  scope='private Q04 test repair only', coverage_credit=False, **m.LIMITS)
    if fault == 'valid':
        m.validate(parent, result)
        return
    if fault == 'baseline':
        result['baseline']['failures'] = False
    elif fault == 'missing':
        result['control']['failed_tests'].pop()
    elif fault == 'error':
        result['control']['errors'] = [m.CASE]
    elif fault == 'extra':
        result['control']['failures'] = 3
    elif fault == 'grant':
        result['applied'] = True
    elif fault == 'wrong_case':
        result['control']['failed_tests'][0] = 'Q03'
    elif fault == 'changed':
        result['baseline']['tests'].pop()
    with pytest.raises(ValueError):
        m.validate(parent, result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'error', 'scope', 'grant', 'patch', 'symlink', 'duplicate'])
def test_storage_delivery(tmp_path, fault):
    from copy import deepcopy
    from hashlib import sha256
    from ozagia.core import storage_delivery as m

    patch = b'private patch'
    path = tmp_path / 'storage.patch'
    if fault in ('symlink', 'duplicate'):
        if fault == 'symlink':
            path.symlink_to(tmp_path / 'absent')
        else:
            m.export(path, patch)
        with pytest.raises(FileExistsError):
            m.export(path, patch)
        return
    parent = dict(baseline=['a'], controls={'34': dict(failures=1, failed_tests=['b']), '48': {}})
    check = dict(baseline=['a', 'b'], control=dict(failures=2, failed_tests=[m.repair.CASE, 'b']))
    expected = dict(baseline=['a'], expanded=['a', 'b'], controls={'34': check['control'], '48': check['control']})
    result = dict(comparisons={k: deepcopy(expected) for k in (m.REV, m.NEW)}, files={'a': 'hash'},
                  patch=sha256(patch).hexdigest(), excluded=[29], coverage_credit=False,
                  publication_authorized=False, scope='private SDK test patch only', **m.LIMITS)
    if fault == 'missing':
        del result['comparisons'][m.NEW]
    elif fault == 'error':
        result['comparisons'][m.REV]['controls']['34']['errors'] = ['a']
    elif fault == 'scope':
        result['files']['extra'] = 'other'
    elif fault == 'grant':
        result['publication_authorized'] = True
    elif fault == 'patch':
        patch += b'changed'
    if fault == 'valid':
        m.validate(parent, check, patch, {'a': 'hash'}, result)
    else:
        with pytest.raises(ValueError):
            m.validate(parent, check, patch, {'a': 'hash'}, result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'error', 'scope', 'grant', 'patch', 'duplicate', 'status'])
def test_owner_comparison(fault):
    from copy import deepcopy
    from ozagia.core import storage_owner as m

    base = dict(tests=['consumer'], count=1, failures=0, failed_tests=[], errors=[], details=[])
    prior = dict(baseline=base, expanded=base, controls={'48': base})
    delivered = dict(comparisons={rev: prior for rev in m.REVISIONS})
    obs = dict(tests=m.TESTS, count=5, excluded=[], failed_tests=[m.TESTS[3]],
               errors=[m.TESTS[1]], details=[dict(exception='Refused')])
    expanded = dict(base, tests=['consumer', *m.TESTS], count=6)
    control = dict(expanded, failures=1, failed_tests=[m.TESTS[3]], errors=[m.TESTS[1]],
                   details=[dict(exception='Refused')])
    combined = dict(baseline=expanded, expanded=expanded, controls={'48': control})
    result = dict(comparisons={rev: deepcopy(combined) for rev in m.REVISIONS}, patch=m.PIN,
                  excluded=[29], coverage_credit=False, scope='private owner and consumer comparison', **m.LIMITS)
    row = result['comparisons'][m.REV]['controls']['48']
    if fault == 'valid':
        m.validate(delivered, {'48': obs}, result)
        return
    if fault == 'missing':
        del result['comparisons'][m.REVISIONS[-1]]
    elif fault == 'error':
        row.update(errors=[], details=[])
    elif fault == 'scope':
        result['scope'] = 'live'
    elif fault == 'grant':
        result['coverage_credit'] = True
    elif fault == 'patch':
        result['patch'] = 'other'
    elif fault == 'duplicate':
        row['tests'][1] = 'consumer'
    elif fault == 'status':
        row['failures'] = True
    with pytest.raises(ValueError):
        m.validate(delivered, {'48': obs}, result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'error', 'extra', 'grant', 'patch', 'duplicate', 'status'])
def test_owner_repair(fault):
    from copy import deepcopy
    from ozagia.core import owner_repair as m

    prior = dict(expanded={'count': 34}, controls={'48': dict(failed_tests=['Q04', 'parent'], failures=2,
                                                              errors=['stale', 'quota'], details=['a', 'b'])})
    parent = dict(comparisons={rev: prior for rev in m.owner.REVISIONS})
    check = dict(baseline={'count': 34}, controls={'48': dict(failures=4, errors=[], details=[],
                                                             failed_tests=['Q04', 'stale', 'quota', 'parent'])})
    result = dict(comparisons={rev: deepcopy(check) for rev in m.owner.REVISIONS}, candidate='test',
                  excluded=[29], scope='private storage owner tests only', coverage_credit=False, **m.LIMITS)
    row = result['comparisons'][m.owner.REV]['controls']['48']
    if fault == 'valid':
        m.validate(parent, {'candidate': 'test'}, result)
        return
    if fault == 'missing':
        del result['comparisons'][m.owner.REVISIONS[-1]]
    elif fault == 'error':
        row['errors'].append('unexpected')
    elif fault == 'extra':
        result['excluded'] = []
    elif fault == 'grant':
        result['applied'] = True
    elif fault == 'patch':
        result['candidate'] = 'changed'
    elif fault == 'duplicate':
        row['failed_tests'][1] = 'quota'
    elif fault == 'status':
        row['failed_tests'].sort()
    with pytest.raises(ValueError):
        m.validate(parent, {'candidate': 'test'}, result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'scope', 'grant', 'patch', 'duplicate', 'status', 'drift'])
def test_storage_bundle(fault):
    from copy import deepcopy
    from ozagia.core import storage_bundle as m

    files = {name: 'hash' for name in (m.OWNER_TEST, m.storage_delivery.repair.FILE, m.storage_delivery.EXTRA)}
    obs = {rev: dict(tests=['a', 'b'], failures=0) for rev in m.storage_owner.REVISIONS}
    check = dict(comparisons={rev: dict(baseline=v) for rev, v in obs.items()})
    result = deepcopy(m.report(files, check, obs))
    rev = m.storage_owner.REV
    if fault == 'valid':
        m.validate(files, check, result)
        return
    if fault == 'missing':
        del result['observations'][rev]
    elif fault == 'scope':
        result['files']['other'] = 'hash'
    elif fault == 'grant':
        result['publication_authorized'] = True
    elif fault == 'patch':
        result['patch'] = 'other'
    elif fault == 'duplicate':
        result['observations'][rev]['tests'][0] = 'b'
    elif fault == 'status':
        result['observations'][rev]['failures'] = False
    elif fault == 'drift':
        result['files'][m.OWNER_TEST] = 'other'
    with pytest.raises(ValueError):
        m.validate(files, check, result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'error', 'extra', 'grant', 'patch', 'duplicate', 'status'])
def test_bundle_regression(monkeypatch, fault):
    from ozagia.core import bundle_regression as m
    base = dict(count=210, tests=[str(i) for i in range(210)], errors=[], excluded=['native'])
    monkeypatch.setattr(m, 'BASELINES', {'rev': m.digest(base)})
    expanded = dict(base, count=217, tests=base['tests'] + m.CASES)
    result = dict(comparisons={'rev': dict(baseline=base, expanded=expanded)}, patch=m.storage_bundle.PIN,
                  scope='offline SDK regression only', publication_authorized=False, **m.LIMITS)
    if fault == 'valid':
        m.validate(result)
        return
    if fault == 'missing':
        expanded['tests'].pop()
    elif fault == 'error':
        expanded['errors'] = ['unexpected']
    elif fault == 'extra':
        result['comparisons']['other'] = {}
    elif fault == 'grant':
        result['publication_authorized'] = True
    elif fault == 'patch':
        result['patch'] = 'other'
    elif fault == 'duplicate':
        expanded['tests'][-1] = expanded['tests'][0]
    elif fault == 'status':
        base['excluded'] = []
    with pytest.raises(ValueError):
        m.validate(result)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'error', 'extra', 'grant', 'patch', 'duplicate', 'status'])
def test_storage_review(fault):
    from copy import deepcopy
    from ozagia.core import storage_review as m

    revisions = m.storage_owner.REVISIONS
    results = {key: {} for key in m.PARENTS.values()}
    results[m.bundle_regression.BUNDLE] = dict(patch='hash', files={'test': 'pin'}, excluded=[29],
        observations={rev: dict(tests=['test']) for rev in revisions})
    results[m.REGRESSION] = dict(comparisons={rev: dict(baseline=dict(tests=['a']),
        expanded=dict(tests=['a', 'b'], excluded=['gio'])) for rev in revisions})
    for key, errors in [(m.owner_repair.PARENT, ['a']), (m.PARENTS[m.owner_repair.CHECK], [])]:
        results[key] = dict(comparisons={rev: dict(controls={'48': dict(errors=errors, failures=2)})
                                        for rev in revisions})
    stages = dict(storage_review=m.summary(results))
    queue = deepcopy(stages)
    link = queue['storage_review']
    if fault == 'missing':
        del stages['storage_review']
    elif fault == 'error':
        link['comparisons'][revisions[0]]['original_errors'] = 0
    elif fault == 'extra':
        link['files']['other'] = 'pin'
    elif fault == 'grant':
        link['publication_authorized'] = True
    elif fault == 'patch':
        link['patch'] = 'other'
    elif fault == 'duplicate':
        link['excluded_controls'] = [29, 29]
    elif fault == 'status':
        link['status'] = 'accepted'

    def audit():
        m.audit(dict(snapshot_digest=m.V76), stages, queue, lambda key, kind: dict(result=results[key]))

    if fault == 'valid':
        audit()
        assert link['acceptance'] is None and link['publication_authorized'] is False
    else:
        with pytest.raises(ValueError):
            audit()


@pytest.mark.parametrize('fault', ['absent', 'changed', 'unverified', 'other'])
def test_storage_deferral(tmp_path, monkeypatch, fault):
    import json
    from ozagia.core import bootstrap_review, storage_review as m

    path = tmp_path / 'review.patch'
    path.write_bytes(b'known')
    path.chmod(0o600)
    link = dict(file=path.name, publication_authorized=False)
    queue = dict(snapshot=m.V76, storage_review=link)
    monkeypatch.setattr(m, 'REVIEW_PIN', m.digest(link))
    monkeypatch.setattr(m.storage_bundle, 'PIN', m.sha256(b'known').hexdigest())
    assert m.current(tmp_path, queue)
    if fault == 'absent':
        path.unlink()
    elif fault == 'changed':
        path.write_bytes(b'other')
    elif fault == 'other':
        queue['snapshot'] = 'other'
    else:
        target = tmp_path / 'decision-queue.json'
        target.write_text(json.dumps(queue))
        bootstrap_review.withdraw_stale(tmp_path, m.V76, 'runtime')
        assert 'storage_review' not in json.loads(target.read_bytes())
        link['publication_authorized'] = True
    assert not m.current(tmp_path, queue)


@pytest.mark.parametrize('fault', ['valid', 'acceptance', 'brief', 'evidence', 'missing'])
def test_handover_deferral(tmp_path, monkeypatch, fault):
    import json
    from ozagia.core import bootstrap_review as b
    from ozagia.core.connected_fixture import V76

    limits = dict(approval=None, dispatch_authorized=False, live_handover=False)
    common = dict(snapshot=V76, pins=dict(runtime='r'), packet_verified=True, packet_check='proof', **limits)
    brief = dict(record='a' * 64, sha256='b' * 64)
    external = dict(packet='packet', gates={'B0': dict(acceptance=None)}, **limits)
    queue = dict(common, independent_review='packet', inventory_brief=brief, external_reviews=external)
    if fault == 'acceptance':
        external['gates']['B0']['acceptance'] = 'invalid'
    if fault == 'brief':
        brief['record'] = 'c' * 64
    review = dict(common, gate_packet='packet', candidate_packet='packet', consistent=True,
                  status='observed', packet_status='observed', queue_digest=b.digest(queue))
    target = tmp_path / 'decision-queue.json'
    target.write_text(json.dumps(queue))
    (tmp_path / 'handover-review.json').write_text(json.dumps(review))
    (tmp_path / b.PAIR).write_text(json.dumps(dict(queue=queue, summary=review)))
    (tmp_path / 'bootstrap.json').write_text(json.dumps(common))
    if fault != 'missing':
        (tmp_path / 'implementation.json').write_text(json.dumps(common))

    def audit(folder, graph, bootstrap, stages, q, h, read):
        if fault == 'evidence':
            read('d' * 64, 'gate-packet-v1')
        if q['external_reviews']['gates']['B0']['acceptance'] is not None or q['inventory_brief']['record'] != 'a' * 64:
            raise ValueError('changed decision')

    monkeypatch.setattr(b, 'audit_handover', audit)
    b.withdraw_stale(tmp_path, V76, 'r', graph=dict(snapshot_digest=V76))
    assert ('external_reviews' in json.loads(target.read_bytes())) == (fault == 'valid')


@pytest.mark.parametrize('fault', ['valid', 'brief', 'storage', 'digest', 'standalone'])
def test_review_publication(tmp_path, monkeypatch, fault):
    from types import SimpleNamespace
    from ozagia.core import bootstrap_review as b
    from ozagia.core.connected_fixture import V76

    work = SimpleNamespace(state=tmp_path, snapshot=V76)
    limits = dict(approval=None, dispatch_authorized=False, live_handover=False)
    brief = dict(record='a' * 64, sha256='b' * 64)
    queue = dict(snapshot=V76, packet_verified=True, independent_review='packet', packet_check='check',
                 inventory_brief=brief, external_reviews=dict(packet='packet', **limits), **limits)
    if fault == 'storage':
        queue['storage_review'] = dict(publication_authorized=True)
    summary = dict(candidate_packet='packet', status='observed', packet_status='observed', pins=dict(runtime='r'),
                   queue_digest=b.digest(queue) if fault != 'digest' else 'wrong', **limits)
    writes = []
    save = b.save

    def capture(path, row):
        writes.append((path.name, row))
        save(path, row)

    monkeypatch.setattr(b, 'save', capture)
    monkeypatch.setattr(b, 'handover_current', lambda *args: fault != 'brief')
    if fault == 'standalone':
        with pytest.raises(ValueError):
            b.publish_queue(work, {}, {}, 'packet', 'check', brief)
        assert not writes
    elif fault == 'valid':
        b.publish_pair(work, {}, queue, summary)
        assert writes == [('decision-queue.json', queue), ('handover-review.json', summary),
                          (b.PAIR, dict(queue=queue, summary=summary))]
        writes.clear()
        queue['packet_verified'] = summary['packet_verified'] = False
        with pytest.raises(ValueError):
            b.publish_pair(work, {}, queue, summary)
        assert 'inventory_brief' not in writes[0][1]
    else:
        with pytest.raises(ValueError):
            b.publish_pair(work, {}, queue, summary)
        assert len(writes) == 2 and all(row['packet_verified'] is False for _, row in writes)


@pytest.mark.parametrize('fault', ['valid', 'first', 'second', 'final', 'changed', 'missing', 'pending'])
def test_pair_commit(tmp_path, monkeypatch, fault):
    from types import SimpleNamespace
    from ozagia.core import bootstrap_review as b
    from ozagia.core.connected_fixture import V76

    work = SimpleNamespace(state=tmp_path, snapshot=V76)
    limits = dict(approval=None, dispatch_authorized=False, live_handover=False)
    common = dict(snapshot=V76, pins=dict(runtime='r'), packet_verified=True, packet_check='check', **limits)
    queue = dict(common, independent_review='packet', inventory_brief=dict(record='a'*64, sha256='b'*64),
                 external_reviews=dict(packet='packet', **limits))
    summary = dict(common, candidate_packet='packet', gate_packet='packet', status='observed',
                   packet_status='observed', queue_digest=b.digest(queue))
    monkeypatch.setattr(b, 'handover_current', lambda *args: True)
    b.publish_pair(work, {}, queue, summary)
    assert b.read_pair(tmp_path) == (queue, summary)
    if fault == 'valid':
        return
    if fault == 'changed':
        b.save(tmp_path / 'handover-review.json', dict(summary, approval=True))
    elif fault == 'missing':
        (tmp_path / b.PAIR).unlink()
    elif fault == 'pending':
        b.publish_pending(tmp_path, V76, 'r')
    else:
        stop = {'first': 'decision-queue.json', 'second': 'handover-review.json', 'final': b.PAIR}[fault]
        save = b.save

        def interrupt(path, row):
            if path.name == stop:
                raise InterruptedError
            save(path, row)

        monkeypatch.setattr(b, 'save', interrupt)
        queue['version'] = 2
        summary['queue_digest'] = b.digest(queue)
        with pytest.raises(InterruptedError):
            b.publish_pair(work, {}, queue, summary)
    with pytest.raises((OSError, ValueError)):
        b.read_pair(tmp_path)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'mismatched', 'truncated', 'orphan', 'pending'])
def test_pair_deferral(tmp_path, monkeypatch, fault):
    import json
    from ozagia.core import bootstrap_review as b
    from ozagia.core.connected_fixture import V76

    limits = dict(approval=None, dispatch_authorized=False, live_handover=False)
    common = dict(snapshot=V76, pins=dict(runtime='r'), packet_verified=True, packet_check='check', **limits)
    queue = dict(common, independent_review='packet', inventory_brief=dict(record='a'*64, sha256='b'*64),
                 external_reviews=dict(packet='packet', **limits))
    summary = dict(common, candidate_packet='packet', gate_packet='packet', status='observed', consistent=True,
                   packet_status='observed', queue_digest=b.digest(queue))
    monkeypatch.setattr(b, 'handover_current', lambda *args: True)
    target = tmp_path / 'decision-queue.json'
    review = tmp_path / 'handover-review.json'
    pair = tmp_path / b.PAIR
    b.save(target, queue)
    b.save(review, summary)
    b.save(pair, dict(queue=queue, summary=summary))
    if fault == 'missing':
        pair.unlink()
    elif fault == 'mismatched':
        b.save(pair, dict(queue=queue, summary=dict(summary, consistent=False)))
    elif fault == 'truncated':
        review.write_bytes(b'{')
    elif fault == 'orphan':
        target.unlink()
        review.unlink()
    elif fault == 'pending':
        b.save(target, dict(packet_verified=False))
        b.save(review, dict(packet_verified=False))
    for _ in range(2):
        b.withdraw_stale(tmp_path, V76, 'r', graph=dict(snapshot_digest=V76))
        if fault == 'valid':
            assert b.read_pair(tmp_path) == (queue, summary)
        else:
            assert not pair.exists()
            if fault != 'orphan':
                for path in (target, review):
                    assert json.loads(path.read_bytes())['packet_verified'] is False


@pytest.mark.parametrize('fault', ['valid', 'baseline', 'duplicate', 'excluded', 'grant', 'patch', 'revision'])
def test_sdk_successor(monkeypatch, fault):
    from copy import deepcopy
    from ozagia.core import sdk_successor as m
    comparison = dict(baseline=dict(tests=['old']), expanded=dict(tests=['old', 'new']))
    prior = dict(comparisons={m.sdk_drift.NEW: comparison})
    selected = dict(tests=['a', 'b'], excluded=['test_real_apply'])
    monkeypatch.setattr(m, 'PYTHON', m.digest(selected))
    result = m.report(deepcopy(comparison), selected)
    if fault == 'valid':
        m.validate(prior, result)
        assert result['acceptance'] is None and result['publication_authorized'] is False
        return
    if fault == 'baseline':
        result['comparison']['baseline']['tests'] = []
    elif fault == 'duplicate':
        selected['tests'][1] = 'a'
    elif fault == 'excluded':
        selected['excluded'] = []
    elif fault == 'grant':
        result['publication_authorized'] = True
    elif fault == 'patch':
        result['patch'] = 'changed'
    elif fault == 'revision':
        result['revision'] = m.sdk_drift.NEW
    with pytest.raises(ValueError):
        m.validate(prior, result)


@pytest.mark.parametrize('fault', ['valid', 'tie', 'affected', 'cycle', 'advisory', 'broken', 'unknown', 'grant'])
def test_path_review(fault):
    from ozagia.core import path_review as m

    edges = [{'from': a, 'to': b, 'kind': 'depends_on'} for a, b in [('b', 'a'), ('c', 'a'), ('d', 'b')]]
    graph = dict(tasks=[dict(id=k) for k in 'abcd'], edges=edges, snapshot_digest=m.V76,
                 unresolved_dependencies=[dict(task='c')], critical_path=dict(state='partial', length=3,
                                                                           tasks=['a', 'b', 'd']))
    if fault in ('tie', 'affected'):
        edges.append({'from': 'd', 'to': 'c', 'kind': 'depends_on'})
    if fault == 'cycle':
        edges.append({'from': 'a', 'to': 'd', 'kind': 'depends_on'})
    if fault == 'advisory':
        edges.append({'from': 'a', 'to': 'd', 'kind': 'impacts'})
    if fault == 'broken':
        graph['critical_path']['tasks'] = ['a', 'c', 'd']
    if fault == 'unknown':
        edges[0]['to'] = 'absent'
    parity = dict(graph=m.digest(graph), verified=True)
    if fault in ('cycle', 'broken', 'unknown'):
        with pytest.raises(ValueError):
            m.build(graph, parity)
        return
    result = m.build(graph, parity)
    tied = fault in ('tie', 'affected')
    assert result['paths'] == (2 if tied else 1)
    assert result['shared'] == (['a', 'd'] if tied else ['a', 'b', 'd'])
    assert result['affected_on_longest'] == (['c', 'd'] if tied else [])
    assert result['downstream_only'] == (['d'] if tied else [])
    assert len(result['advisory']) == int(fault == 'advisory')
    ref = dict(record='p', sha256=m.digest(parity))
    rows = {'p': dict(result=parity, digest=ref['sha256']), 'r': dict(digest=m.digest(result),
            scope=dict(project='ozagia-bootstrap', inputs=m.digest(m.scope(graph)), parents={'p': ref['sha256']}))}
    queue = dict(path_review=m.link('r', result), external_reviews=dict(gates={m.TASK: dict(evidence=dict(parity=ref))}))
    if fault == 'grant':
        queue['path_review']['acceptance'] = True
        with pytest.raises(ValueError):
            m.audit(graph, queue, queue, lambda k, kind: rows[k])
    else:
        m.audit(graph, queue, queue, lambda k, kind: rows[k])


@pytest.mark.parametrize('fault', ['valid', 'missing', 'duplicate', 'cross', 'cycle', 'stale', 'grant'])
def test_plan_depth(fault):
    from ozagia.core import plan_depth as m
    first, second = m.PREFIX + 'D1', m.PREFIX + 'D2'
    rows = [dict(id=first, needs=[]), dict(id=second, needs=['D1']), dict(id=m.GATE, needs=['D2'])]
    graph = dict(tasks=[rows[0], dict(id=second, needs=['range']), rows[2]],
                 unresolved_dependencies=[dict(task=second, token='range')])
    imported = dict(verified=True, applied=False, tasks=3, added_edges=[[second, first]],
                    removed_ranges=[[second, 'range']])
    delivered = dict(verified=True, commit=m.plan.COMMIT, acceptance=None, approval=None,
                     dispatch_authorized=False, live_handover=False, tasks=3, added=1, edges=2)
    if fault == 'valid':
        result = m.compare(graph, imported, delivered, rows)
        assert result['depth'] == [2, 3] and result['ancestor_pairs'] == [1, 3]
        assert result['gate_before'] == [second] and result['gate_after'] == [first, second]
        assert result['unresolved'] == [1, 0] and result['acceptance'] is None
        return
    if fault == 'missing':
        imported['removed_ranges'] = []
    elif fault == 'duplicate':
        imported['added_edges'] *= 2
        delivered['added'] = 2
    elif fault == 'cross':
        imported['added_edges'][0][1] = 'other:plan:D1'
    elif fault == 'cycle':
        rows[0] = dict(id=first, needs=['G2'])
    elif fault == 'stale':
        delivered['commit'] = 'other'
    elif fault == 'grant':
        delivered['acceptance'] = True
    with pytest.raises(ValueError):
        m.compare(graph, imported, delivered, rows)


@pytest.mark.parametrize('fault', ['valid', 'projection', 'parent', 'control', 'scope', 'grant', 'extra'])
def test_connected_review(tmp_path, monkeypatch, fault):
    from copy import deepcopy
    from ozagia.core import connected_fixture as c

    pins = dict(runtime='test')
    checks = {name: dict(record=name) for name in ('journal', 'admission', 'recovery', 'coordination')}
    bootstrap = dict(snapshot=c.V76, pins=pins, checks=checks)
    task = dict(stage='review_required', check='check', proposal='proposal', verification='verification')
    impl = dict(requirements={c.TASK: task})
    queue = dict(candidate_review=dict(verification='review'), pins=pins)
    link = dict(scope=c.LABEL)
    inputs = [pins, c.GRAPH, c.QUEUE, c.PRODUCT, c.RUBRIC, list(c.BINDINGS[c.V76])]
    parents = {k: c.digest(k) for k in [*checks, 'check', 'proposal', 'verification', 'review']}
    rows = {k: dict(digest=v) for k, v in parents.items()}
    proof, controls, drill = dict(receipt='receipt'), dict(revision=0), dict(restored=True)
    monkeypatch.setattr(c, 'inspect', lambda *args: proof)
    monkeypatch.setattr(c, 'inspect_controls', lambda *args: controls)
    monkeypatch.setattr(c, 'only_backup', lambda *args: None)
    monkeypatch.setattr(c, 'restored', lambda *args: drill)

    def add(label, result, sources, scope):
        binding = dict(project='ozagia-bootstrap', kind='connected-' + label + '-v1', snapshot=c.V76,
                       inputs=c.digest(scope), parents=sources)
        key = link[label] = c.digest(binding)
        rows[key] = dict(scope=binding, result=deepcopy(result), digest=c.digest(result))
        return key

    if fault == 'parent':
        del parents['admission']
    key = add('producer', proof, parents, inputs)
    source = {key: c.digest(proof)}
    result = c.consumer_result(key, proof)
    if fault == 'projection':
        result['projection']['acceptance'] = 'invalid'
    if fault == 'grant':
        result['projection']['dispatch_authorized'] = True
    consumer = add('consumer', result, source, inputs)
    add('controls', dict(revision=False) if fault == 'control' else controls, source, inputs)
    add('rollback', drill, {**source, consumer: c.digest(result)}, [inputs, 'wrong' if fault == 'scope' else c.ORIGINAL])
    if fault == 'extra':
        link['approval'] = True
    impl['connected_fixture'] = queue['connected_fixture'] = link

    def audit():
        c.audit_link(tmp_path, c.V76, impl, queue, lambda k, kind: rows[k], bootstrap)

    if fault == 'valid':
        audit()
    else:
        with pytest.raises(ValueError):
            audit()


@pytest.mark.parametrize('fault', ['valid', 'grant', 'fixture', 'owner', 'lane', 'rollback', 'missing', 'stale'])
def test_transfer_review(fault):
    from copy import deepcopy
    from ozagia.core import transfer_review as m

    expected = dict(lanes=[dict(lane=n, release=None, claim=None, rollback_drill=None) for n in m.LANES],
                    live_evidence=[], accountable_writer=None, dispatch_authorized=False)
    binding = dict(parents={'packet': 'proof', 'brief': 'inventory'})
    row = dict(scope=deepcopy(binding), result=deepcopy(expected))
    if fault == 'grant':
        row['result']['dispatch_authorized'] = True
    elif fault == 'fixture':
        row['result']['live_evidence'].append('historical fixture')
    elif fault == 'owner':
        row['result']['accountable_writer'] = 'inferred'
    elif fault == 'lane':
        row['result']['lanes'].reverse()
    elif fault == 'rollback':
        row['result']['lanes'][0]['rollback_drill'] = 'fixture'
    elif fault == 'missing':
        del row['scope']['parents']['brief']
    row['digest'] = m.digest(row['result'])
    link = dict(record=m.digest(row['scope']), sha256=row['digest'], **deepcopy(row['result']))
    if fault == 'stale':
        link['record'] = 'other'
    if fault == 'valid':
        m.validate(link, row, expected, binding)
    else:
        with pytest.raises(ValueError):
            m.validate(link, row, expected, binding)


def test_mixed_subtest_preserves_assertion():
    row = example()
    assert classify(row)["category"] == "mixed"
    row["observation"].update(failures=0, failed_tests=[])
    assert classify(row)["category"] == "test"
    row["observation"]["details"][0]["stage"] = "setup"
    row["status"] = "control_setup_error"
    assert classify(row)["category"] == "setup"


@pytest.mark.parametrize(
    "field,value",
    [
        ("details", []),
        ("failures", 0),
        ("count", 2),
        ("failed_tests", ["other"]),
        ("excluded", ["suite.Test.test_example"]),
    ],
)
def test_unbound_inventory(field, value):
    row = example()
    row["observation"][field] = value
    with pytest.raises(ValueError):
        classify(row)


def test_import_error_cannot_include_test_results():
    row = dict(
        status="control_import_error", observation=dict(module="example", load_error="KeyError")
    )
    assert classify(row)["category"] == "import"
    row["observation"]["failures"] = 0
    with pytest.raises(ValueError):
        classify(row)
