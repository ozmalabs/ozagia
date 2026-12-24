from hashlib import sha256
from pathlib import Path

import pytest

from ozagia.integrations.ozma import merge_route as route


@pytest.mark.parametrize('fault', ['none', 'pause', 'pin', 'archive', 'link', 'source', 'copy', 'stop'])
def test_private_route(tmp_path, monkeypatch, fault):
    source = tmp_path/'runtime/rust/noncore'
    folder = tmp_path/'scratch'
    home = tmp_path/'operator'
    monkeypatch.setenv('HOME', str(home))
    archive = b'example'
    lock = ('[[package]]\nname="syn"\nversion="1"\nsource="registry"\n'
            f'checksum="{sha256(archive).hexdigest()}"\n').encode()
    digest = sha256()
    for name in route.FILES:
        data = lock if name.endswith('.lock') else name.encode()
        route.write(source/name, data)
        digest.update(name.encode()+b'\0'+sha256(data).digest())
    if fault != 'pin':
        monkeypatch.setattr(route, 'PIN', digest.hexdigest())
    registry = home/'.cargo/registry'
    route.write(home/'.cargo/config.toml', b'private')
    route.write(registry/'index'/route.INDEX/'.cache/3/s/syn', b'index')
    route.write(registry/'cache'/route.INDEX/'syn-1.crate', b'bad' if fault=='archive' else archive)
    for tool in ('rustc','cargo'):
        route.write(tmp_path/tool, b'')
    monkeypatch.setattr(route.subprocess, 'check_output', lambda *a, **kw: str(tmp_path/'cargo'))
    manifest = source/'route-policy/Cargo.toml'
    if fault == 'link':
        manifest.rename(source/'other')
        manifest.symlink_to(source/'other')
    if fault == 'pause':
        (manifest.parent/'PAUSE').touch()
    if fault in ('pause','pin','archive','link'):
        with pytest.raises(PermissionError):
            route.prepare(manifest, folder, lambda: None)
        return
    env, check = route.prepare(manifest, folder, lambda: None)
    assert not (Path(env['CARGO_HOME'])/'config.toml').exists()
    copy = Path(env['OZAGIA_MR1_MANIFEST'])
    assert copy.read_bytes() == manifest.read_bytes() and folder in copy.parents
    if fault == 'none':
        check()
        return
    if fault == 'stop':
        (source/'portfolio-queue/STOP').touch()
    else:
        (manifest if fault=='source' else copy).write_bytes(b'changed')
    with pytest.raises(PermissionError):
        check()
