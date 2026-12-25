import json
import os
from pathlib import Path

import pytest
from ozagia.integrations.ozma import console_wire as wire


@pytest.mark.parametrize('payload',[b'{}\n',b'{}',b'{}\n{}\n',b'x'*4096+b'\n'])
def test_bounded_frame(payload):
    import time
    r,w = os.pipe()
    with os.fdopen(r,'rb') as reader, os.fdopen(w,'wb') as writer:
        deadline = time.monotonic()+1
        wire.transfer(writer,deadline,data=payload)
        writer.close()
        if payload==b'{}\n':
            assert wire.transfer(reader,deadline)==payload
        else:
            with pytest.raises(PermissionError):
                wire.transfer(reader,deadline)


@pytest.mark.parametrize('fault',['none','method','url','session','extra','body','unknown'])
def test_wire_transport_restricts_the_one_cancel(fault):
    session = 'a'*32
    request = dict(method='POST',url='/api/runs/cancel',body=json.dumps(dict(session=session),separators=(',',':')))
    if fault=='none':
        assert wire.route('cancel',request,session)==request
        return
    if fault in ('session','unknown'):
        session = 'b'*32 if fault=='session' else None
    else:
        request[fault]='changed'
    with pytest.raises(PermissionError):
        wire.route('cancel',request,session)


def test_console_contract_on_pinned_sdk(request,tmp_path):
    from agent_harness import wait_for
    from test_console_runs import make_server, call_api, token_path, sse_events
    request.config.addinivalue_line('markers','runs_default: use the default local run policy')
    request.node.add_marker('runs_default')
    service = request.getfixturevalue('service')
    external = 'OZAGIA_CONSOLE_WIRE_SDK' in os.environ
    sdk = Path(os.environ['OZAGIA_CONSOLE_WIRE_SDK']).absolute() if external else tmp_path
    controls = Path(os.environ['OZAGIA_CONSOLE_WIRE_CONTROLS']).absolute() if external else tmp_path
    server = make_server(service)
    sessions = []
    calls = []

    def guard():
        assert controls.resolve(strict=True)==controls
        assert not any(os.path.lexists(d/k) for d in (controls,controls.parent,sdk,sdk/'.ozagia',service.root,tmp_path)
                       for k in ('STOP','PAUSE'))

    def exchange(name,request):
        nonlocal server
        guard()
        if name=='submit' and len(sessions)==1:
            # Discard the first console instance's in-memory request state. Keep
            # the service alive to detect duplicate turns after reopening.
            server.shutdown()
            server.server_close()
            server = make_server(service)
        headers = {'Origin':f'http://127.0.0.1:{server.port}','Content-Type':'application/json'} if request['method']=='POST' else {}
        status, meta, raw = call_api(server,request['method'],token_path(server,request['url']),
                                     headers=headers,raw=request.get('body'))
        assert status == (201 if request['method']=='POST' else 200)
        calls.append([name,status])
        if name=='submit':
            session = json.loads(raw)['session']
            sessions.append(session)
            wait_for(lambda:service.turns.count(session)==1)
        if name=='cancel':
            service.wait_idle()
        if name=='events':
            assert meta['Content-Type'].startswith('text/event-stream')
            return sse_events(raw)
        return dict(status=status,type=meta['Content-Type'],body=raw.decode())

    try:
        if external:
            result = wire.compare(sdk,tmp_path,exchange,guard)
            assert result['requests']==6 and result['frames']==2 and result['dispatch_authorized'] is False
        else:
            # Exercise real HTTP and socket behavior even without the optional SDK build.
            body = dict(request='Measure local console compatibility',idempotency_key='wire-check-78')
            for replayed in (False,True):
                row = dict(method='POST',url='/api/runs/submit',body=json.dumps(body,separators=(',',':')))
                result = exchange('submit',wire.route('submit',row,None))
                assert json.loads(result['body'])['replayed'] is replayed
            session = sessions[0]
            cancel = dict(method='POST',url='/api/runs/cancel',body=json.dumps(dict(session=session),separators=(',',':')))
            assert json.loads(exchange('cancel',wire.route('cancel',cancel,session))['body'])['cancelled'] is True
            stream = dict(method='GET',url='/api/runs/events?id='+session)
            frames = exchange('events',wire.route('events',stream,session))
            assert [name for name,_ in frames]==['snapshot','end'] and frames[0][1]['session']==session
        assert len(sessions)==2 and sessions[0]==sessions[1] and service.turns.count()==1
        if external:
            request.node.user_properties.append(('sdk_console',json.dumps(dict(result,calls=calls,
                submissions=len(sessions),turns=service.turns.count(),console_instances=2),sort_keys=True)))
    finally:
        server.shutdown()
        server.server_close()
