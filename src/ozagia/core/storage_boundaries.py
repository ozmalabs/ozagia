"""Isolated SDK reference-model proposals; no provider or consumer coverage credit."""
from hashlib import sha256
from pathlib import Path

from ozagia.core import suite_selection
from ozagia.core.cursor_boundary import BASE, LIMITS, REV, SOURCE, V76
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest

KIND = 'storage-boundary-proposal-v1'
CHECK = 'storage-boundary-verification-v1'
TEST = 'tests/unit/test_storage_boundaries.py'
GAPS = {
    29: 'db91699ee434406b59530a584701a1d6226e89d1a000b8b1e4b2c8f684110d9f',
    31: 'e9dcdb91bbcf2f2b3d650de82360b43e30d85814c51987c64cb00abea17b1871',
    34: 'ce94bd1d5082510c9000cf192397c8baadd23ef993e74d5ecfe8d6259b0bd8f2',
    48: '420b262a9720a1aacbc4323b5bd7e0fefdfea6a8418acf22b03d82fd8b67980d',
    57: '966f80d1314872606f8a4f519087b0eff404b6a6af6d3f641a6fc43e51515bb1',
    65: '1ff848d135a3b013fca374cd36421c484e26199f0545a8aaa12fd3a603da5420',
}
CONTROLS = {
    29: '96c8363e41b417e8af560296e259f3d1defd8018b6cc97c4140b3937fed6b948',
    31: '36b22251b8c5b0e99db6855426468929ba9373f9935747f03d582d35ab06979e',
    34: '8a9722965f64d5e824cbecf4c76ea50adc34c00ca5bd3954b0be6b42fa1cd08b',
    48: '1de7b24c360e9c3c5c24cf6dd12a09796a9b48285f0dae755b228a4c4eecc0a2',
    57: '83b4cc6c684efacc0252737a1920f49356306700b858a07c8f840a35f1742ffa',
    65: 'fc9da7944670788cad1d09cdcd0b36417b182ca30fbfd9e6ce3395d92622cc88',
}
CASES = {31: 'conflict', 34: 'stale', 48: 'receipt', 57: 'unavailable', 65: 'caller'}
PROPOSAL = '''import pytest
from storage_reference import Collection, Refused


@pytest.fixture
def store():
    return Collection(lambda *_: True, lambda _: 1)


def outcome(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except Refused as exc:
        return ('refused', str(exc))
    except Exception:
        pytest.exit('unexpected reference error', returncode=3)


def test_conflict(store):
    assert outcome(store.commit, 'a', 'id', 'item', None, b'x') == ('committed', '1')
    assert outcome(store.commit, 'a', 'id', 'item', None, b'y') == ('refused', 'conflict')


def test_stale(store):
    assert outcome(store.commit, 'a', 'id', 'item', 'old', b'x') == ('stale_revision', None)


def test_receipt(store):
    assert outcome(store.commit, 'a', 'id', 'item', None, b'x') == ('committed', '1')
    assert outcome(store.receipt, 'a', 'id') == ('committed', '1')


def test_unavailable(store):
    assert outcome(store.open, 'a', 'item', revision='absent') == ('refused', 'unavailable')


def test_caller(store):
    assert outcome(store.commit, 'a', 'id', 'item', None, b'x') == ('committed', '1')
    handle, revision = outcome(store.open, 'a', 'item')
    assert revision == '1'
    assert outcome(store.read, 'b', handle) == ('refused', 'denied')
'''
ERROR_CHECK = '''import pytest
from storage_reference import Collection

def test_first_commit_error():
    store = Collection(lambda *_: True, lambda _: 1)
    with pytest.raises(KeyError) as failure:
        store.commit('a', 'id', 'item', None, b'x')
    assert failure.value.args == (('a', 'id'),)
'''


def scope():
    return [REV, BASE, digest(Path(__file__).read_text()), digest(Path(suite_selection.__file__).read_text())]


def propose(results):
    for line, key in GAPS.items():
        gap = results[key]
        if (gap['line'] != line or gap['approval'] is not None or gap['action'] != 'review owner exception'
                or gap['owner_result'] != ('control_setup_error' if line == 29 else 'control_test_error')):
            raise ValueError('changed storage exception')
    return dict(revision=REV, source=SOURCE, base=BASE, file=TEST, candidate=PROPOSAL,
                gaps=list(GAPS.values()), **LIMITS)


def validate(result):
    names = [TEST + '::test_' + name for name in CASES.values()]
    error = [TEST + '::test_first_commit_error']
    expected = dict(baseline=dict(code=0, collected=names, passed=names, failed=[]),
                    controls={str(line): dict(code=1, collected=[name], passed=[], failed=[name])
                              for line, name in zip(CASES, names, strict=True)},
                    setup_error=dict(code=0, collected=error, passed=error, failed=[]),
                    excluded=[29], scope='isolated reference model only', coverage_credit=False, **LIMITS)
    if digest(result) != digest(expected):
        raise ValueError('changed storage comparison')


def verify(graph, packages, state, results, proposal):
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    if graph['snapshot_digest'] != V76 or member['revision'] != REV or digest(proposal) != digest(propose(results)):
        raise ValueError('unbound storage proposal')
    raw = git(Path(member['root']), 'cat-file', 'blob', REV + ':' + SOURCE)
    if sha256(raw).hexdigest() != BASE:
        raise ValueError('changed storage source')

    def run(source, tests, functions=None):
        return suite_selection.run_files({'storage_reference.py': source, TEST: tests.encode()},
                                         [TEST], packages, state, functions=functions)

    baseline = run(raw, PROPOSAL)
    controls = {}
    for line, pin in CONTROLS.items():
        lines = raw.splitlines(True)
        old, new = {29: (b' in ', b' not in '), 48: (b' not in ', b' in '),
                    57: (b' not in ', b' in ')}.get(line, (b'!=', b'=='))
        lines[line - 1] = lines[line - 1].replace(old, new)
        mutant = b''.join(lines)
        if sha256(mutant).hexdigest() != pin:
            raise ValueError('changed storage control')
        if line == 29:
            error = run(mutant, ERROR_CHECK)
        else:
            controls[str(line)] = run(mutant, PROPOSAL, ['test_' + CASES[line]])
    result = dict(baseline=baseline, controls=controls, setup_error=error, excluded=[29],
                  scope='isolated reference model only', coverage_credit=False, **LIMITS)
    validate(result)
    return result


def register(work, graph, packages):
    if work.snapshot != V76 or not all(k in work.results for k in GAPS.values()):
        return
    parents = list(GAPS.values())
    key = work.add('ozma-sdk', KIND, scope(), lambda: propose(work.results), parents=parents)
    if key in work.results:
        work.add('ozma-sdk', CHECK, scope(),
                 lambda: verify(graph, packages, work.state, work.results, work.results[key]),
                 parents=[*parents, key], heavy=True)


def audit(snapshot, jobs, read):
    if snapshot != V76:
        return
    gaps = {k: read(k, 'consumer-gap-v1') for k in GAPS.values()}
    parents = {k: row['digest'] for k, row in gaps.items()}
    for kind in (KIND, CHECK):
        key, = [k for k, job in jobs.items() if job['kind'] == kind]
        row = read(key, kind)
        if (row['scope']['parents'] != parents or row['scope']['project'] != 'ozma-sdk'
                or row['scope']['inputs'] != digest(scope())):
            raise ValueError('unbound storage comparison')
        if kind == KIND:
            if row['digest'] != digest(propose({k: v['result'] for k, v in gaps.items()})):
                raise ValueError('changed storage proposal')
            parents[key] = row['digest']
        else:
            validate(row['result'])
