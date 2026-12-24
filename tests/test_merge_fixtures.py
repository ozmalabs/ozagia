from hashlib import sha256
import os
import pytest

from ozagia.integrations.ozma import merge_fixtures as native


@pytest.mark.parametrize('fault',['none','pause','stop','alias','pin','graph','queue','archive','replaced','staged'])
def test_native_inputs(tmp_path,monkeypatch,fault):
    portfolio = tmp_path/'portfolio-v74'
    repo = tmp_path/'sdk'
    dest = tmp_path/'private'
    for folder in (repo,dest,portfolio):
        folder.mkdir()
    bridge = tmp_path/'fixture'
    bridge.write_bytes(b'binary')
    pin = sha256(bridge.read_bytes()).hexdigest()
    for name in ('graph','queue'):
        raw = name.encode()
        (portfolio/(name+'.json')).write_bytes(b'changed' if fault==name else raw)
        monkeypatch.setattr(native.connected_fixture,name.upper(),sha256(raw).hexdigest())
    monkeypatch.setattr(native.inventory_attestation,'ARCHIVE',sha256(b'archive').hexdigest())
    monkeypatch.setattr(native.subprocess,'check_output',lambda *a,**kw:b'wrong' if fault=='archive' else b'archive')
    if fault=='alias':
        (tmp_path/'alias').symlink_to(bridge)
        bridge=tmp_path/'alias'
    if fault in ('pause','stop'):
        (repo/fault.upper()).touch()
    if fault=='pin':
        pin='0'*64
    args=((bridge,pin,portfolio,repo),dest,{},lambda:None)
    if fault not in ('none','replaced','staged'):
        with pytest.raises(PermissionError):
            native.prepare(*args)
        return
    command,env,verify=native.prepare(*args)
    assert '-n' in command and env['TMPDIR']=='/tmp' and env['G07_BRIDGE']!=str(bridge)
    assert os.stat(env['G07_BRIDGE']).st_mode & 0o777 == 0o500
    verify()
    if fault!='none':
        target=bridge if fault=='replaced' else dest/'native/bridge'
        target.chmod(0o600)
        target.write_bytes(b'drift')
        with pytest.raises(PermissionError):
            verify()
