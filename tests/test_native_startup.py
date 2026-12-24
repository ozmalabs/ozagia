from contextlib import ExitStack

import pytest

from ozagia import native_runtime_status as status
from ozagia import native_workspace as workspace
from scripts import native_runtime as runtime
from test_native_runtime import package, signed  # noqa: F401


def test_unsigned_startup_requires_pin_and_exposes_only_report(package, monkeypatch):  # noqa: F811
    _, folder, manifest, pin = package
    runtime.install(*package)
    monkeypatch.setattr(status, '_helper', lambda: runtime)
    monkeypatch.setenv('OZAGIA_NATIVE_DIR', str(folder))
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    shown = []

    def show(ws):
        view = ws.browse('settings')
        shown.append(ws.open(next(r['id'] for r in view['rows'] if r['label'] == 'Native runtime')))

    monkeypatch.setattr(workspace, 'run_native', show)
    args = ['--demo', '--runtime-manifest', str(manifest)]
    for extra in ([], ['--runtime-sha256', '0' * 64]):
        with pytest.raises(SystemExit):
            workspace.main(args + extra)
    assert not shown
    workspace.main(args + ['--runtime-sha256', pin])
    assert pin in str(shown) and str(folder) not in str(shown)
    assert 'host_step_v4' in str(shown)
    with ExitStack() as stack:
        ws = workspace.demo_workspace(stack)
        settings = ws.browse('settings')
        view = ws.open(next(r['id'] for r in settings['rows'] if r['label'] == 'Native runtime'))
        assert 'Manifest not checked' in str(view)


def test_signed_preflight_does_not_accept_older_runtime(signed, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(status, '_helper', lambda: runtime)
    archive, manifest, trust = signed(2, 'new')
    directory = tmp_path / 'runtime'
    runtime.install(archive, directory, manifest, **trust)
    monkeypatch.setenv('OZAGIA_NATIVE_DIR', str(directory))
    report = status.preflight(manifest, **trust)
    assert 'Signed runtime · version 2' in str(status.status_view(report))
    _, old, previous = signed(1, 'old')
    with pytest.raises(ValueError, match='downgrade'):
        status.preflight(old, **previous)
