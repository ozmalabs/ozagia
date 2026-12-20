"""Exercise successor SDK identifiers against both pinned registries offline."""
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import sdk_drift as drift, sdk_evidence as sdk, sdk_successor as successor
from ozagia.core.offline_suite import run_suite
from ozagia.core.work_generation import digest

KIND = 'sdk-registry-rollback-v1'
PINS = {sdk.CURRENT: drift.ARCHIVES[sdk.CURRENT], successor.REV: successor.ARCHIVE}
DIFF = 'bd911b55f0571bbd0edf44e0ea93f008a774ae7306027572370aacd6eb7c7b25'
IDS = ['code-graph/draft-1', 'org.ozma.change-ir/1', 'org.ozma.data.code-graph/1',
       'org.ozma.delta-fidelity/1'] + ['https://ozma.dev/schemas/core/' + name + '-draft-1.schema.json'
                                     for name in ('change-ir', 'code-graph', 'delta-fidelity')]
FILES = ['contracts/code-graph-draft-1.json'] + [key.removeprefix('https://ozma.dev/') for key in IDS[4:]] * 2
CASES = '''import unittest
from pathlib import Path
from schema_registry import load_registry
index = load_registry(Path('spec'))
class Registry(unittest.TestCase):
    def test_existing(self):
        self.assertEqual(index['git-graph/draft-1'], Path('spec/contracts/git-graph-draft-1.json').resolve())
''' + ''.join(f'    def test_lookup_{i}(self):\n        self.assertEqual(index.get({key!r}), Path("spec/{FILES[i]}").resolve())\n'
              for i, key in enumerate(IDS))


def scope():
    return [PINS, digest(Path(__file__).read_text()), digest(sdk.RUN)]


def validate(result):
    tests = ['test_registry_delta.Registry.test_existing'] + [f'test_registry_delta.Registry.test_lookup_{i}' for i in range(7)]
    passed = dict(count=8, tests=tests, failures=0, errors=[], excluded=[], failed_tests=[])
    if (digest([result['forward'], result['reverse']]) != DIFF
            or digest(result) != digest(dict(forward=result['forward'], reverse=result['reverse'],
                                             successor=passed, baseline=dict(passed, failures=7, failed_tests=tests[1:])))):
        raise ValueError('changed SDK rollback observations')


def compare(root, state, packages):
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        for rev, pin in PINS.items():
            raw = drift.delivery.original(root, 'archive', rev, '--', *drift.NAMES)
            if sha256(raw).hexdigest() != pin:
                raise ValueError('unexpected SDK archive')
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                if not all(m.isfile() or m.isdir() for m in archive):
                    raise ValueError('indirect SDK input')
                archive.extractall(tmp / rev, filter='data')
        mounts = {n: tmp / successor.REV / n for n in drift.NAMES}
        data = sdk.inspect_sdk(mounts, 'diff', tmp / sdk.CURRENT)
        sdk.diff_report(data)  # Validate both directions; its historical revision labels do not apply here.
        result = {k: data[k] for k in ('forward', 'reverse')}
        cases = tmp / 'cases/suites/core'
        cases.mkdir(parents=True)
        (cases / 'test_registry_delta.py').write_text(CASES)
        for label, rev in [('baseline', sdk.CURRENT), ('successor', successor.REV)]:
            result[label] = run_suite(dict(tools=mounts['tools'], spec=tmp / rev / 'spec',
                                           conformance=tmp / 'cases', packages=packages),
                                      ['test_registry_delta'], [], tmp)
        validate(result)
        return result


def summary(key):
    return dict(record=key, baseline=sdk.CURRENT, successor=successor.REV, missing_on_rollback=IDS,
                scope='offline identifier resolution only', compatibility='not assessed',
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def register(work, stages, member, packages):
    entry = stages['requirements'].get(sdk.G08, {})
    if work.snapshot != drift.delivery.V76 or 'sdk_drift' not in stages or 'verification' not in entry:
        return
    key = work.add('ozma-sdk', KIND, scope(), lambda: compare(Path(member['root']), work.state, packages),
                   heavy=True, parents=[entry['verification'], stages['sdk_drift']['record']])
    if key in work.results:
        validate(work.results[key])
        stages['sdk_rollback'] = summary(key)


def audit(graph, impl, queue, read):
    if graph['snapshot_digest'] != drift.delivery.V76:
        return
    key = queue['sdk_rollback']['record']
    row = read(key, KIND)
    a, b = impl['requirements'][sdk.G08]['verification'], queue['sdk_drift']['record']
    binding = dict(project='ozma-sdk', kind=KIND, snapshot=drift.delivery.V76, inputs=digest(scope()),
                   parents={a: read(a, 'independent-check-v1')['digest'], b: read(b, drift.KIND)['digest']})
    if not (digest(binding) == key == digest(row['scope']) and digest(summary(key)) == digest(impl['sdk_rollback'])
            == digest(queue['sdk_rollback']) and digest(row['result']) == row['digest']):
        raise ValueError('detached SDK rollback observations')
    validate(row['result'])
