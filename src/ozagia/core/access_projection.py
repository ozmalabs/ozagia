"""I0t: read-only Python behavior with synthetic registries in a private mount."""
from hashlib import sha256
import json
from pathlib import Path

from ozagia.core import prerequisite_sources as sources, suite_selection
from ozagia.core.connected_fixture import V76
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest

TASK = sources.PREFIX + 'I0t'
KIND = 'access-read-projection-v1'
CHECK = 'access-read-check-v1'
TEST = 'tests/unit/test_access_projection.py'
PINS = {
    'src/ozagia/__init__.py': sha256(b'').hexdigest(),
    'src/ozagia/core/__init__.py': sha256(b'').hexdigest(),
    'src/ozagia/config.py': 'c1f6d06b0e7f66a9dd0bf329d7d56eb4c1094420db26d4ac36fe6293014569a5',
    sources.ACCESS: sources.PINS[sources.ACCESS],
}
LIMITS = dict(approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)
SUITE = b'''from pathlib import Path
import pytest
from ozagia.core import access

ROOT = Path('/work/fixtures')
ISSUER = 'https://fixture.invalid/'

def test_absent():
    root = ROOT / 'missing'
    assert access.read_registry(root)['present'] is False
    assert access.grants_for(root, ISSUER, 'sample') == access.NOBODY
    assert not root.exists()

def test_visibility():
    root = ROOT / 'valid'
    subject = access.grants_for(root, ISSUER, 'sample')
    assert subject.visible(['other', 'example']) == ['example']
    assert subject.allows('example', 'viewer')
    assert not subject.allows('example', 'contributor')
    assert not subject.allows('other', 'viewer')
    assert not subject.system_allowed

def test_identity():
    root = ROOT / 'valid'
    assert access.grants_for(root, ISSUER, 'other') == access.NOBODY
    assert access.grants_for(root, 'https://other.invalid/', 'sample') == access.NOBODY

@pytest.mark.parametrize('name', ['schema', 'json', 'role', 'flag', 'principal', 'oversize'])
def test_rejected(name):
    with pytest.raises(access.AccessError):
        access.read_registry(ROOT / name)

def test_unchanged():
    root = ROOT / 'valid'
    path = root / '.ozagia/access/registry.json'
    before = path.read_bytes()
    assert access.read_registry(root)['revision'] == 1
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]
'''


def fixtures():
    def registry(schema='ozagia.access_registry.v1', **change):
        row = dict(issuer='https://fixture.invalid/', subject='sample', label='example',
                   system=False, projects={'example': 'viewer'})
        row.update(change)
        return json.dumps(dict(schema=schema, revision=1, principals=[row], history=[]), sort_keys=True).encode()

    cases = dict(valid=registry(), schema=registry(schema='other'), json=b'{',
                 role=registry(projects={'example': 'unknown'}), flag=registry(system=1),
                 principal=registry(subject=''), oversize=registry() + b' ' * 1048576)
    return {f'fixtures/{name}/.ozagia/access/registry.json': raw for name, raw in cases.items()}


def projection(graph):
    member, = [m for m in graph['members'] if m['id'] == 'ozagia']
    if graph['snapshot_digest'] != V76 or member['revision'] != sources.REV:
        raise ValueError('unreviewed access projection')
    files = {TEST: SUITE, **fixtures()}
    for path, expected in PINS.items():
        raw = git(Path(member['root']), 'cat-file', 'blob', sources.REV + ':' + path)
        if sha256(raw).hexdigest() != expected:
            raise ValueError('changed access projection')
        files[path.removeprefix('src/')] = raw
    return files


def inventory(files):
    return {name: sha256(raw).hexdigest() for name, raw in files.items()}


def run(graph, packages, state):
    files = projection(graph)
    result = suite_selection.run_files(files, [TEST], packages, state)
    return dict(result=result, inputs=inventory(files), **LIMITS)


def verify(graph, record):
    names = ['test_absent', 'test_visibility', 'test_identity', 'test_unchanged']
    names += [f'test_rejected[{case}]' for case in ('schema', 'json', 'role', 'flag', 'principal', 'oversize')]
    ids = sorted(TEST + '::' + name for name in names)
    result = record['result']
    if (digest(record) != digest(dict(result=result, inputs=inventory(projection(graph)), **LIMITS))
            or set(result) != {'code', 'failed', 'collected', 'passed'}
            or type(result['code']) is not int or result['code'] != 0 or result['failed'] != []
            or any(not isinstance(result[k], list) or sorted(result[k]) != ids for k in ('collected', 'passed'))):
        raise ValueError('unverified access projection')
    return dict(task=TASK, revision=sources.REV, verified=True, tests=len(ids), inventory=digest(ids),
                scope='Python read-only synthetic registry fixtures', **LIMITS)


def scope():
    return [V76, TASK, sources.REV, PINS, digest(Path(__file__).read_text()),
            digest(Path(suite_selection.__file__).read_text())]


def register(work, graph, stages, packages):
    if work.snapshot != V76 or TASK not in stages['requirements']:
        return
    parent = stages['requirements'][TASK]['check']
    if parent not in work.results:
        return
    key = work.add('ozagia', KIND, scope(), lambda: run(graph, packages, work.state), heavy=True, parents=[parent])
    if key in work.results:
        proof = work.add('ozagia', CHECK, scope(), lambda: verify(graph, work.results[key]), parents=[key])
        if proof in work.results:
            stages['access_projection'] = dict(record=key, verification=proof, **work.results[proof])


def audit(graph, impl, queue, read):
    link = impl.get('access_projection')
    if graph['snapshot_digest'] != V76:
        if link is not None or queue.get('access_projection') is not None:
            raise ValueError('unexpected access projection')
        return
    if not isinstance(link, dict):
        raise ValueError('missing access projection')
    parent = impl['requirements'][TASK]['check']
    key, check = link['record'], link['verification']
    base = read(parent, 'requirement-check-v1')
    row, proof = read(key, KIND), read(check, CHECK)
    expected = verify(graph, row['result'])
    if (base['result']['task'] != TASK or row['scope']['parents'] != {parent: base['digest']}
            or proof['scope']['parents'] != {key: row['digest']}
            or any(r['scope']['project'] != 'ozagia' or r['scope']['inputs'] != digest(scope()) for r in (row, proof))
            or proof['digest'] != digest(expected) or digest(link) != digest(queue.get('access_projection'))
            or digest(link) != digest(dict(record=key, verification=check, **expected))):
        raise ValueError('unbound access projection')
