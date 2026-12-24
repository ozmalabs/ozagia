import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia import native_managed as managed
from ozagia import native_runtime_status as status
from ozagia import native_workspace as workspace


def policy(paths):
    managed._CONFIG.write_text(''.join(f'{k} = {json.dumps(str(v))}\n' for k, v in paths.items()))


@pytest.fixture
def paths(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith(managed._FORBIDDEN) or name == 'OZAGIA_STATE_DIR':
            monkeypatch.delenv(name)
    monkeypatch.setattr(managed, '_ROOT', tmp_path)
    monkeypatch.setattr(managed, '_OPERATOR', os.geteuid())
    monkeypatch.setattr(managed, '_CONFIG', tmp_path / 'etc' / 'native-runtime.toml')
    managed._CONFIG.parent.mkdir(mode=0o755)
    paths = {k: tmp_path / f'operator {k}' for k in managed._FIELDS}
    paths['state'].mkdir(mode=0o700)
    paths['state'] /= 'floor'
    paths['directory'].mkdir(mode=0o755)
    for k, path in paths.items():
        if k != 'directory':
            path.write_bytes(b'0\n')
            path.chmod(0o600)
    policy(paths)
    managed._CONFIG.chmod(0o644)
    assert managed._settings() == {name: str(paths[k]) for k, name in managed._FIELDS.items()}
    return paths


def rejected(monkeypatch, args=('--demo',)):
    monkeypatch.setattr(workspace, 'main', lambda argv: pytest.fail('dispatched unsafe policy'))
    with pytest.raises(SystemExit, match='2'):
        managed.main(args)


@pytest.mark.parametrize('name', [*managed._FIELDS.values(), 'OZAGIA_RUNTIME_SHA256',
                                  'OZAGIA_MANAGED_CONFIG', 'LD_PRELOAD', 'PYTHONPATH', 'QT_PLUGIN_PATH'])
def test_environment_override(paths, monkeypatch, name):
    monkeypatch.setenv(name, '/other')
    rejected(monkeypatch)
    assert os.environ[name] == '/other'


@pytest.mark.parametrize('option', ['--runtime-public-key=x', '--run', '--runtime-sha256=x', '--', '--runtime-st'])
def test_cli_override(paths, monkeypatch, option):
    rejected(monkeypatch, ['--demo', option])
    assert not set(managed._FIELDS.values()).intersection(os.environ)


@pytest.mark.parametrize('case', ['missing', 'unknown', 'duplicate', 'relative', 'parent', 'wrong type',
                                  'missing file', 'symlink ancestor', 'hard link', 'wrong owner', 'runtime link'])
def test_policy(paths, monkeypatch, case):
    config = managed._CONFIG
    key = paths['public_key']
    if case == 'missing':
        config.unlink()
    elif case == 'unknown':
        policy(dict(paths, sha256='override'))
    elif case == 'duplicate':
        config.write_text(config.read_text() + 'directory = "/other"\n')
    elif case == 'relative':
        monkeypatch.chdir(key.parent)
        policy(dict(paths, public_key=key.name))
    elif case == 'parent':
        policy(dict(paths, public_key=config.parent / '..' / key.name))
    elif case == 'wrong type':
        config.write_text(config.read_text().replace(json.dumps(str(key)), '42'))
    elif case == 'missing file':
        paths['state'].unlink()
    elif case == 'symlink ancestor':
        config.parent.rename(config.parent.with_name('target'))
        config.parent.symlink_to('target')
    elif case == 'hard link':
        (key.parent / 'link').hardlink_to(key)
    elif case == 'wrong owner':
        original = Path.lstat

        def lstat(path):
            info = original(path)
            if path == key:
                return os.stat_result((*info[:4], info.st_uid + 1, *info[5:]))
            return info

        monkeypatch.setattr(Path, 'lstat', lstat)
    elif case == 'runtime link':
        (paths['directory'] / 'host.so').symlink_to(key)
    rejected(monkeypatch)


@pytest.mark.parametrize('field', [*managed._FIELDS, 'config', 'ancestor', 'private', 'binary'])
def test_permissions(paths, monkeypatch, field):
    binary = paths['directory'] / 'host.so'
    binary.touch()
    target = dict(paths, config=managed._CONFIG, ancestor=managed._CONFIG.parent,
                  private=paths['state'].parent, binary=binary)[field]
    target.chmod(0o755 if field == 'private' else 0o644 if field == 'state' else 0o775)
    rejected(monkeypatch)


def test_signed_launch(paths, monkeypatch):
    helper = status._helper()
    monkeypatch.setattr(status, '_helper', lambda: helper)
    events = []
    monkeypatch.setattr(helper, 'probe', lambda folder: events.append(folder))
    directory = paths['directory']
    for name, mode in helper.MODES.items():
        file = directory / name
        file.write_bytes(b'\x7fELF\x02\x01' + bytes(12) + b'>\0' + name.encode())
        file.chmod(mode)
    helper.LICENSE = helper.digest((directory / 'SDK-LICENSE').read_bytes())
    files = helper.snapshot(directory, installed=True)
    key = Ed25519PrivateKey.generate()
    paths['public_key'].write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))

    def sign(version):
        record = helper.manifest(files, helper.archive(files), version)
        paths['manifest'].write_bytes(record)
        paths['signature'].write_bytes(key.sign(record))

    def show(ws):
        assert status.runtime_directory() == directory
        events.append(ws.factories['settings']().runtime_report['version'])

    monkeypatch.setattr(workspace, 'run_native', show)
    sign(2)
    managed.main(['--demo', '--section=settings'])
    assert events == [directory, 2]
    assert not set(managed._FIELDS.values()).intersection(os.environ)
    floor = paths['state'].read_bytes()
    assert floor.startswith(b'2 ')
    monkeypatch.setattr(workspace, 'demo_workspace', lambda *a, **kw: pytest.fail('constructed workspace'))
    sign(1)
    with pytest.raises(SystemExit, match='2'):
        managed.main(['--demo', '--json'])
    sign(3)
    paths['signature'].write_bytes(bytes(64))
    with pytest.raises(SystemExit, match='2'):
        managed.main(['--demo', '--intent'])
    sign(3)
    (directory / 'host.so').write_bytes(files['host.so'] + b'changed')
    with pytest.raises(SystemExit, match='2'):
        managed.main(['--demo', '--terminal'])
    assert events == [directory, 2]
    assert paths['state'].read_bytes() == floor
