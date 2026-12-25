import pytest
from ozagia.integrations.ozma.delivery_observer import bind, digest


@pytest.mark.parametrize('fault', ['none', 'head', 'base', 'pin', 'released_by', 'returned_to', 'scope',
                                   'successor_excluded', 'approval', 'publication_authorized', 'live_handover'])
def test_observer_requires_bound_return(fault):
    claim = dict(prior=100, successor=101, scope='work', overlap_denied=True, stale_denied=True)
    receipt = dict(returned_to=100, released_by=101, scope='work', successor_excluded=True)
    pins = dict(request_pin='request', result_pin='result', suite_pin='suite', products_pin='products')
    packet = dict(pins, head='head', base='base', claim=claim, ownership_return=receipt, status='review_required',
                  publication_authorized=False, live_handover=False, dispatch_authorized=False,
                  acceptance=None, approval=None)
    plan = dict(revision='head', base_revision='base')
    if fault == 'none':
        assert bind(packet, plan, digest(packet)) == pins
        return
    if fault in receipt:
        receipt[fault] = 'different'
    elif fault in packet:
        packet[fault] = 'different'
    with pytest.raises(PermissionError):
        bind(packet, plan, 'different' if fault == 'pin' else digest(packet))


def test_resume_observer_without_reissuing_capture(tmp_path, monkeypatch):
    import json
    from ozagia.integrations.ozma import delivery_observer as observer
    scope, controls, folder = [tmp_path / name for name in ('delivery', 'controls', 'observer-run')]
    for path in (scope, controls, folder, scope / 'operation', folder / 'observer', folder / 'output',
                 folder / 'comparison'):
        path.mkdir(mode=0o700)
    for name in ('owner-return', 'owner-transfer', 'handoff-brief'):
        (scope / (name + '.json')).write_text('{}')
    packet = dict(base='base', source='source', sdk='sdk', tree='tree', head='head')
    (scope / 'first.json').write_text(json.dumps(dict(review_packet=packet, review_pin=digest(packet))))
    plan = tmp_path / 'plan.json'
    plan.write_text('{}')
    hosted = dict(plan=digest({}), merge='merged', capture='capture', tree='tree', tested='tests')
    (folder / 'output/integration.json').write_text(json.dumps(hosted))
    saved = dict(capture_digest='capture', revision='head', ready_for_review=True, plan_digest=digest({}))
    (folder / 'comparison/comparison.json').write_text(json.dumps(saved))
    calls = []
    def resume(args, notice):
        calls.append(args.operation)
        notice(dict(status='resumed', capture_digest='capture', plan_digest=digest({})))
        return dict(merge='merged', capture_digest='capture', local_tests=dict(reused=True, after='tests'))
    route = tmp_path / 'ozagia-round-runtime/rust/noncore/route-policy/Cargo.toml'
    route.parent.mkdir(parents=True)
    route.touch()
    request = dict(route=str(route))
    (scope / 'operation/request.json').write_text(json.dumps(request))
    suite = scope / 'operation/maintenance/suite'
    suite.mkdir(parents=True)
    raw = json.dumps(dict(tests=[dict(nodeid='other', duration=0.12)], detail='x'*70000)).encode()
    pin = observer.sha256(raw).hexdigest()
    (suite / (pin + '-tests.json')).write_bytes(raw)
    monkeypatch.setattr(observer, 'bind', lambda *args: dict(request_pin=digest(request), suite_pin=pin))
    monkeypatch.setattr(observer.delivery_review, 'proposal', lambda *args, **kwargs: packet)
    monkeypatch.setattr(observer.catalog_observer, 'observe', resume)
    monkeypatch.setattr(observer.bootstrap_review, 'read_pair', lambda controls: ({'sdk_tip':{'tracking':'sdk'}}, None))
    monkeypatch.setattr(observer.delivery_evidence, 'compare', lambda *args: dict(live_handover=False))
    args = scope, controls, tmp_path / 'lock', folder, plan, digest({}), digest(packet)
    first = observer.observe(*args)
    stamp = observer.stamp(folder / 'lanes.json')
    assert observer.observe(*args) == first and observer.stamp(folder / 'lanes.json') == stamp
    assert calls == [scope / 'operation'] * 4
    (controls / 'PAUSE').touch()
    with pytest.raises(PermissionError):
        observer.observe(*args)
    assert len(calls) == 4


def test_route_bound_to_selected_cli_test():
    from ozagia.integrations.ozma.delivery_observer import selected_route, sha256
    raw = b'{"tests":[{"nodeid":"tests/test_harness_native.py::test_bootstrap_b4_mr1_cli"}]}'
    assert selected_route(raw, sha256(raw).hexdigest(), 'manifest') == 'manifest'
    other = raw.replace(b'cli', b'other')
    assert selected_route(other, sha256(other).hexdigest(), 'manifest') is None
    with pytest.raises(PermissionError):
        selected_route(other, sha256(raw).hexdigest(), 'manifest')
