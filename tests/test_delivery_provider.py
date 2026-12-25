import json
from types import SimpleNamespace
import pytest
from ozagia.integrations.ozma import delivery_products as products


@pytest.mark.parametrize('fault',['build','failed','duplicate','unexpected','invalid','replaced'])
def test_incomplete_provider_preserves_only_counts(tmp_path,monkeypatch,fault):
    args = SimpleNamespace(folder=tmp_path,system=tmp_path/'os',sdk=tmp_path/'sdk')
    start = tmp_path/'provider.start'
    start.write_text(json.dumps(['audit','revision',str(args.system),products.sdk_os.HANDOFF_REVISION,'profile']))
    name = products.sdk_os.PROVIDER_TESTS[0].encode()
    line = b'test '+name+b' ... ok\n'
    logs = dict(build=b'private build log', failed=b'test '+name+b' ... FAILED\n', duplicate=line*2,
                unexpected=b'test private ... FAILED\n', invalid=b'\xff', replaced=b'')
    calls=[]
    def execute(*a):
        calls.append(1)
        if fault=='replaced':
            start.write_text('{}')
        return SimpleNamespace(returncode=101,stdout=logs[fault])
    monkeypatch.setattr(products.sdk_os,'provider_check',execute)
    with pytest.raises((PermissionError,UnicodeDecodeError)):
        products.provider_check(args,'revision',lambda:None)
    path = tmp_path/'provider-failure.json'
    if fault=='replaced':
        assert not path.exists()
        return
    data = path.read_bytes()
    report = json.loads(data)
    assert b'private' not in data and not report['retry_authorized'] and report['exit_code']==101
    assert report['unexpected']==int(fault=='unexpected')
    assert report['counts'][name.decode()]['ok']==(2 if fault=='duplicate' else 0)
    assert report['counts'][name.decode()]['FAILED']==int(fault=='failed')
    with pytest.raises(PermissionError):
        products.provider_check(args,'revision',lambda:None)
    assert calls==[1] and path.read_bytes()==data
