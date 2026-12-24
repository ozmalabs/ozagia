import sys

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia import native_runtime_status as status
from ozagia import native_verified as verified
from ozagia import native_workspace as workspace


@pytest.fixture
def paths(tmp_path, monkeypatch):
    env = {
        name: tmp_path / f'with spaces={name}'
        for name in ('OZAGIA_NATIVE_DIR', *verified._TRUST.values())
    }
    for name, path in env.items():
        monkeypatch.setenv(name, str(path))
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    return env


@pytest.mark.parametrize('name', ['OZAGIA_NATIVE_DIR', *verified._TRUST.values()])
@pytest.mark.parametrize('value', [None, '', 'relative', '/tmp/../other'])
def test_required_paths(paths, monkeypatch, name, value):
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(workspace, 'main', lambda args: pytest.fail('forwarded invalid config'))
    with pytest.raises(SystemExit, match='2'):
        verified.main(['--demo'])


@pytest.mark.parametrize('option', [
    *verified._TRUST, '--runtime-sha256', '--runtime-sha', '--runtime-m',
    '--runtime-p', '--runtime-si', '--runtime-st', '--run', '--',
])
@pytest.mark.parametrize('attached', [True, False])
def test_no_argument_override(paths, monkeypatch, option, attached):
    monkeypatch.setattr(workspace, 'main', lambda args: pytest.fail('forwarded override'))
    override = [option + '=/other'] if attached else [option, '/other']
    with pytest.raises(SystemExit, match='2'):
        verified.main(['--demo', '--json', *override])


def test_signed_startup_and_failure_before_workspace(paths, monkeypatch):
    helper = status._helper()
    monkeypatch.setattr(status, '_helper', lambda: helper)
    directory = paths['OZAGIA_NATIVE_DIR']
    state = paths['OZAGIA_RUNTIME_STATE']
    state.write_bytes(b'0\n')
    state.chmod(0o600)
    key = Ed25519PrivateKey.generate()
    paths['OZAGIA_RUNTIME_PUBLIC_KEY'].write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    files = {name: name.encode() for name in helper.MODES}
    events = []

    def snapshot(folder, *, installed):
        assert installed and folder == directory
        return files

    def sign(version):
        record = helper.manifest(files, helper.archive(files), version)
        paths['OZAGIA_RUNTIME_MANIFEST'].write_bytes(record)
        paths['OZAGIA_RUNTIME_SIGNATURE'].write_bytes(key.sign(record))

    def show(ws):
        assert ws.factories['settings']().runtime_report['version'] == 2
        events.append('ui')

    monkeypatch.setattr(helper, 'snapshot', snapshot)
    monkeypatch.setattr(helper, 'probe', lambda folder: events.append('probe'))
    monkeypatch.setattr(workspace, 'run_native', show)
    monkeypatch.setattr(sys, 'argv', ['ozagia-verified-workspace', '--demo', '--section=settings'])
    sign(2)
    verified.main()
    assert events == ['probe', 'ui']
    floor = state.read_bytes()
    assert floor.startswith(b'2 ')

    def unexpected(*args, **kwargs):
        pytest.fail('constructed workspace before successful verification')

    monkeypatch.setattr(workspace, 'demo_workspace', unexpected)
    monkeypatch.setattr(workspace, 'local_workspace', unexpected)
    sign(1)
    for mode in ([], ['--json'], ['--intent'], ['--terminal']):
        with pytest.raises(SystemExit, match='2'):
            verified.main(['--demo', *mode])
    sign(3)
    paths['OZAGIA_RUNTIME_SIGNATURE'].write_bytes(bytes(64))
    with pytest.raises(SystemExit, match='2'):
        verified.main(['--root=/project'])
    sign(3)
    files['host.so'] += b'tampered'
    with pytest.raises(SystemExit, match='2'):
        verified.main(['--demo'])
    assert state.read_bytes() == floor
    assert events == ['probe', 'ui']
