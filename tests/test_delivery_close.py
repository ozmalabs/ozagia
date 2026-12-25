import pytest
from ozagia.integrations.ozma import delivery_close as close, delivery_evidence


@pytest.mark.parametrize('fault',['pause','replace','hold'])
def test_wait_leaves_comparison_available_for_restart(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import sdk_events
    folder, private, observer, controls, lock = (tmp_path/n for n in ('work','private','observer','controls','lock'))
    for d in (folder,private,observer,controls,folder/'work/delivery/operation',observer/'comparison',observer/'output/suite'):
        d.mkdir(parents=True,mode=0o700)
    lock.touch()
    proof = private/'comparison.json'
    proof.write_bytes(b'{}')
    seen = []

    def wait(path,dirs,guard,timeout):
        guard()
        with sdk_events.owner(private):
            seen.append(path)
            if fault=='replace':
                proof.write_bytes(b'{ }')
            elif fault=='pause':
                (controls/'PAUSE').touch()
            else:
                (observer/'ci-hold.json').touch()
            path.write_bytes(b'{}')

    monkeypatch.setattr(close,'wait_capture',wait)
    with pytest.raises(PermissionError):
        close.close(folder,private,observer,controls,lock,'submission','plan')
    assert seen==[observer/'lanes.json'] and not (private/'reconciled.json').exists()


@pytest.mark.parametrize('fault', ['none','hold','grant','ledger','return','records','capture','tests',
                                  'tree','revision','plan','private','profile','order','media','provider','consumer'])
def test_independent_receipts_must_agree(fault):
    limits = dict(approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)
    claim = dict(scope='project',prior=1,successor=2)
    products = dict(claim=claim, records='records', publication='awaiting_contributor', private_merge='local',
                    media='media', gateway='gateway', provider='provider')
    packet = dict(limits, products_pin=close.digest(products), sdk='sdk', claim=claim, records='records',
                  private_merge='local', tree='tree', tests=8, inventory='cases', result_pin='pin',
                  repair=dict(ledger='ledger', rollback='restored', vacant=True), consumer=dict(vacant=True),
                  ownership_return=dict(returned_to=1), base='base', head='head', suite_pin='before', selections=15)
    local = dict(limits, private_merge='local', hosted_merge='remote', tree='tree', tests=8, inventory='cases',
                 hosted_report='report')
    delivery = dict(limits, merged='sdk', main=dict(revision='sdk', verified=True, steps=69), branch=dict(steps=122),
                    dependents=dict(records='records', selections=15))
    hosted = dict(limits, products=products, private_comparison=local, merge='remote', tree='tree', inventory='cases',
                  tested='report', result='pin', ledger='ledger', delivery=delivery, capture='capture', plan='plan')
    transfer = dict(first_gate='B0', accountable_writer=None, inventory_acceptance=None,
                    lanes=[dict(lane=name, status='held') for name in close.LANES])
    queue = dict(transfer_review=transfer, packet_verified=True, sdk_tip=dict(tracking='sdk'),
                 pins=dict(runtime='runtime'), snapshot='snapshot')
    lanes = dict(delivery_evidence.compare(packet, hosted, queue), integration=close.digest(hosted), replay_files=5)
    comparison = dict(limits, passed=True, ready_for_review=True, failures=[], attempt=1, run_id=44, jobs=10, steps=106,
                      revision='head', plan_digest='plan', capture_digest='capture')
    result = dict(comparison, integration='matched', tree='tree', merge='remote')
    readback = dict(limits, comparison=comparison, integration=result, tree='tree', review=close.digest(packet),
                    publication_authorized=False)
    proof = dict(limits, review=close.digest(packet), head='head', tree='tree', records='records', tests=8,
                 submission='submitted', publication_authorized=False)
    suite = dict(base='base', head='head', merge='remote', tree='tree', inventory='cases', passed=8, before='before',
                 after='report', reused=False, dispatch_authorized=False, acceptance=None, status='matched')
    request = dict(plan='plan', revision='remote', tree='tree', capture='capture', before='before', profile='profile')
    args = proof, packet, readback, hosted, lanes, suite, request, 'profile'
    if fault == 'none':
        summary = close.reconcile(*args)
        assert summary['merge']=='remote' and not summary['live_handover'] and summary['acceptance'] is None
        return
    if fault == 'order':
        lanes['lanes'].reverse()
    elif fault in ('media','provider','consumer'):
        lanes['lanes'][{'media':2,'provider':4,'consumer':1}[fault]]['local'] = {}
    else:
        obj, key = {'hold':(comparison,'passed'), 'grant':(proof,'approval'), 'ledger':(hosted,'ledger'),
                    'return':(lanes,'ownership_return'), 'records':(proof,'records'), 'capture':(result,'capture_digest'),
                    'tests':(suite,'passed'), 'tree':(result,'tree'), 'revision':(comparison,'revision'),
                    'plan':(request,'plan'), 'private':(local,'private_merge'), 'profile':(request,'profile')}[fault]
        obj[key] = 'changed'
        lanes['integration'] = close.digest(hosted)
    with pytest.raises(PermissionError):
        close.reconcile(*args)
