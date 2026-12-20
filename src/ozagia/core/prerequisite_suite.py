"""Pinned, offline I0p–I0s source tests. No live provider or owner acceptance."""
import ast
from hashlib import sha256
from pathlib import Path

from ozagia.core import prerequisite_sources as sources, suite_selection
from ozagia.core.connected_fixture import V76
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest

TASKS = [sources.PREFIX + 'I0' + suffix for suffix in 'pqrs']
TEST = 'tests/unit/test_secrets.py'
PINS = {
    sources.SECRETS: sources.PINS[sources.SECRETS],
    sources.SECRET_TESTS: sources.PINS[sources.SECRET_TESTS],
    'src/ozagia/__init__.py': sha256(b'').hexdigest(),
    'src/ozagia/core/__init__.py': sha256(b'').hexdigest(),
    'src/ozagia/config.py': 'c1f6d06b0e7f66a9dd0bf329d7d56eb4c1094420db26d4ac36fe6293014569a5',
    'src/ozagia/core/security.py': 'ce83160a7e6865e506c46b6b5769e86cc2000f6c9d2e03f3772ac089aab7da96',
}
FUNCTIONS = '2645135a11c4d46b56f28c7bf681d9b9c0a6c3f5ef46d09fe019bbbde2705591'
CASES = '815b9794f61c5b661ed6b92d4f78ba41dac3921b4f54d30452d3a55df82eac56'
KIND = 'prerequisite-suite-v1'
CHECK = 'prerequisite-suite-check-v1'
LIMITS = dict(approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def projection(graph):
    member, = [m for m in graph['members'] if m['id'] == 'ozagia']
    if graph['snapshot_digest'] != V76 or member['revision'] != sources.REV:
        raise ValueError('unreviewed prerequisite suite')
    files = {}
    for path, expected in PINS.items():
        raw = git(Path(member['root']), 'cat-file', 'blob', sources.REV + ':' + path)
        if sha256(raw).hexdigest() != expected:
            raise ValueError('changed prerequisite suite input')
        files[TEST if path == sources.SECRET_TESTS else path.removeprefix('src/')] = raw
    prefixes = ('test_session_', 'test_secret_request_', 'test_redactor_', 'test_secret_value_', 'test_parse_ref_')
    names = [n.name for n in ast.parse(files[TEST]).body
             if isinstance(n, ast.FunctionDef) and n.name.startswith(prefixes)]
    if digest(names) != FUNCTIONS:
        raise ValueError('changed prerequisite function inventory')
    return files, names


def scope():
    return [V76, sources.REV, PINS, TASKS, FUNCTIONS, CASES, digest(Path(__file__).read_text()),
            digest(Path(suite_selection.__file__).read_text())]


def run(graph, packages, state):
    files, names = projection(graph)
    result = suite_selection.run_files(files, [TEST], packages, state, functions=names)
    return dict(result=result, inputs=PINS, **LIMITS)


def verify(graph, record):
    _, names = projection(graph)
    result = record['result']
    ids = result['collected']
    if (digest(record) != digest(dict(result=result, inputs=PINS, **LIMITS))
            or type(result['code']) is not int or result['code'] != 0 or result['failed'] != []
            or not isinstance(ids, list) or not isinstance(result['passed'], list)
            or len(set(ids)) != 51 or len(ids) != 51 or sorted(result['passed']) != sorted(ids)
            or digest(sorted(ids)) != CASES
            or {case.split('[', 1)[0] for case in ids} != {TEST + '::' + name for name in names}):
        raise ValueError('incomplete prerequisite test evidence')
    return dict(verified=True, tests=51, functions=len(names), inventory=CASES, tasks=TASKS,
                revision=sources.REV, scope='isolated Python source tests only', **LIMITS)


def register(work, graph, stages, packages):
    if work.snapshot != V76:
        return
    if not all(task in stages['requirements'] for task in TASKS):
        return
    parents = [stages['requirements'][task]['check'] for task in TASKS]
    if not all(key in work.results for key in parents):
        return
    key = work.add('ozagia', KIND, scope(), lambda: run(graph, packages, work.state), heavy=True, parents=parents)
    if key in work.results:
        check = work.add('ozagia', CHECK, scope(), lambda: verify(graph, work.results[key]), parents=[key])
        if check in work.results:
            stages['prerequisite_suite'] = dict(record=key, verification=check, **work.results[check])


def audit(graph, impl, queue, read):
    link = impl.get('prerequisite_suite')
    if graph['snapshot_digest'] != V76:
        if link is not None or queue.get('prerequisite_suite') is not None:
            raise ValueError('unreviewed suite link')
        return
    if not isinstance(link, dict):
        raise ValueError('missing prerequisite suite')
    parents = [impl['requirements'][task]['check'] for task in TASKS]
    expected = {key: read(key, 'requirement-check-v1')['digest'] for key in parents}
    key, check = link['record'], link['verification']
    row, proof = read(key, KIND), read(check, CHECK)
    result = verify(graph, row['result'])
    if (len(expected) != len(TASKS) or row['scope']['parents'] != expected
            or proof['scope']['parents'] != {key: row['digest']}
            or any(r['scope']['project'] != 'ozagia' or r['scope']['inputs'] != digest(scope()) for r in (row, proof))
            or proof['digest'] != digest(result) or digest(link) != digest(queue.get('prerequisite_suite'))
            or digest(link) != digest(dict(record=key, verification=check, **result))):
        raise ValueError('unbound prerequisite suite')
