"""Optional installed runtime preflight and non-secret native Settings summary."""
import json
from pathlib import Path

from .native_host import SDK, runtime_directory


def _helper():
    # Use only the packaged module or this checkout's build helper, never a
    # scripts package found on the operator's project import path.
    from importlib.util import module_from_spec, spec_from_file_location
    module = Path(__file__).with_name('_runtime_helper.py')
    if not module.is_file():
        module = Path(__file__).resolve().parents[2] / 'scripts/native_runtime.py'
        if not module.is_file() or module.parent.parent / 'src/ozagia' != Path(__file__).resolve().parent:
            raise ValueError('Runtime helper unavailable')
    spec = spec_from_file_location('ozagia._runtime_helper', module)
    helper = module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


def preflight(manifest, pin=None, **trust):
    helper = _helper()
    if helper.SDK != SDK or (pin is not None and len(pin) != 64):
        raise ValueError('Unexpected runtime pin')
    folder = runtime_directory()
    with helper.trusted(manifest, pin, **trust) as (record, version):
        helper.verify_directory(folder, record, version)
        metadata = json.loads(record)
    return dict(pin=helper.digest(record), version=version, sdk=metadata['sdk'], abi=metadata['abi'], platform=metadata['platform'],
                files={name: item['sha256'] for name, item in metadata['files'].items()})


def status_view(report):
    rows = [dict(id='return', label='Return to settings', detail='Startup check only · no automatic updates')]
    if report is None:
        rows.append(dict(id='trust', label='Manifest not checked',
                         detail='Supply --runtime-manifest and --runtime-sha256 at launch with an independently trusted digest.'))
    else:
        label = f"Signed runtime · version {report['version']}" if report['version'] else 'Manifest matched at startup'
        rows.append(dict(id='trust', label=label, detail=report['pin']))
        rows.append(dict(id='abi', label=report['platform'], detail=report['abi']))
        for index, (name, digest) in enumerate(report['files'].items()):
            rows.append(dict(id=f'file-{index}', label=name, detail='SHA-256 · ' + digest))
    rows.append(dict(id='sdk', label='Expected SDK revision', detail=SDK))
    return dict(title='Native runtime · startup verification', rows=rows, show_details=True)
