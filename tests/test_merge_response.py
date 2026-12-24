import json
import pytest
from ozagia.integrations.ozma import merge_response as relay


@pytest.mark.parametrize('fault', ['none','held','missing','wrong','pause','replaced','unexpected','existing'])
def test_response_relay(tmp_path,monkeypatch,fault):
    plan = tmp_path/'plan.json'
    plan.write_text('{}')
    controls = tmp_path/'controls'
    controls.mkdir()
    pin = 'a'*64
    target = tmp_path/(pin+'-merge.json')
    if fault=='existing':
        target.write_bytes(b'{}')
    message = dict(sha='b'*40,merged=True,message='ok')
    if fault=='unexpected':
        message['url']='unexpected'
    raw = json.dumps(message).encode()

    def capture(plan,pin,folder,guard):
        guard()
        return None if fault=='missing' else 'capture'

    def check(path,pin,merged,checkpoint):
        checkpoint()
        assert merged=='capture'
        if fault=='pause':
            (controls/'PAUSE').touch()
        if fault=='replaced':
            controls.rename(tmp_path/'old')
            controls.mkdir()
        return dict(integration='matched',passed=fault!='held',merge='c'*40 if fault=='wrong' else 'b'*40)

    monkeypatch.setattr(relay,'retained',capture)
    monkeypatch.setattr(relay,'hosted',check)
    if fault=='none':
        relay.publish(plan,pin,controls,raw)
        before = target.stat()
        relay.publish(plan,pin,controls,raw)
        assert target.read_bytes()==raw and before.st_ino==target.stat().st_ino and not before.st_mode & 0o077
    else:
        with pytest.raises(PermissionError):
            relay.publish(plan,pin,controls,raw)
        assert target.read_bytes()==b'{}' if fault=='existing' else not target.exists()
