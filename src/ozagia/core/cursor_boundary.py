"""Disposable pagination test proposal for the v76 shared SDK control."""
from hashlib import sha256
from pathlib import Path

from ozagia.core import suite_selection
from ozagia.core.connected_fixture import V76
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest

GAP = '63229a52ab13fb90fdecb65745a3341a724954d8e3674a876d85b62bb206457e'
REV = '05ebf951180f7b2a18e675c0b0fb3ca76ee49441'
SOURCE = 'tools/storage_reference.py'
BASE = '94eea71341908aacde6fcd40dea602e0f64c9538cc1ffadc0bcaebd0567e7aa4'
CONTROL = '5d9808c09b448877c1c1ee06bfd6df24653e78322ba4c8f1500ebbc6a718410e'
TEST = 'tests/unit/test_cursor_boundary.py'
KIND = 'cursor-boundary-proposal-v1'
CHECK = 'cursor-boundary-verification-v1'
LIMITS = dict(approval=None, acceptance=None, applied=False, dispatch_authorized=False, live_handover=False)
PROPOSAL = '''import pytest
from storage_reference import Collection


def page(store, **kwargs):
    try:
        return store.page('reader', None, **kwargs)
    except Exception:
        pytest.exit('unexpected pagination error', returncode=3)


def test_terminal_cursor():
    store = Collection(lambda *_: True, lambda _: 1)
    assert page(store) == ((), None)
    assert store.commit('reader', 'a', 'alpha', None, b'a') == ('committed', '1')
    assert page(store) == ((('alpha', '1'),), None)


def test_final_page():
    store = Collection(lambda *_: True, lambda _: 1)
    store.commit('reader', 'a', 'alpha', None, b'a')
    store.commit('reader', 'b', 'beta', None, b'b')
    rows, cursor = page(store)
    assert rows == (('alpha', '1'),) and cursor is not None
    assert page(store, cursor=cursor) == ((('beta', '2'),), None)
'''
WITNESS = '''from storage_reference import Collection


def test_extra_page():
    collection = Collection(lambda *_: True, lambda _: 7)
    collection.commit('sample', 'one', 'item', None, b'x')
    rows, token = collection.page('sample', 'text/plain')
    assert rows == (('item', '1'),) and token is not None
    assert collection.page('sample', 'text/plain', cursor=token) == ((), None)
'''


def scope():
    return [REV, SOURCE, BASE, CONTROL, digest(Path(__file__).read_text()),
            digest(Path(suite_selection.__file__).read_text())]


def propose(gap):
    if (gap['line'] != 84 or gap['owner_result'] != 'assertion_failure'
            or gap['action'] != 'review consumer coverage' or gap['approval'] is not None
            or [c['task'].split(':')[-1] for c in gap['consumers']] != ['C3', 'D0.1']):
        raise ValueError('unexpected cursor gap')
    return dict(gap=GAP, consumers=gap['consumers'], revision=REV, source=SOURCE, base=BASE,
                control=CONTROL, file=TEST, candidate=PROPOSAL, **LIMITS)


def verify(graph, gap, proposal, packages, state):
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    if (member['revision'] != REV or graph['snapshot_digest'] != V76
            or digest(proposal) != digest(propose(gap))):
        raise ValueError('unbound pagination proposal')
    raw = git(Path(member['root']), 'cat-file', 'blob', REV + ':' + SOURCE)
    mutant = raw.replace(b'if len(rows) > 1:', b'if len(rows) >= 1:')
    if sha256(raw).hexdigest() != BASE or sha256(mutant).hexdigest() != CONTROL:
        raise ValueError('changed cursor control')

    def run(source, tests):
        return suite_selection.run_files({'storage_reference.py': source, TEST: tests.encode()},
                                         [TEST], packages, state)

    result = dict(baseline=run(raw, PROPOSAL), control=run(mutant, PROPOSAL),
                  witness=run(mutant, WITNESS), scope='isolated SDK pagination tests only', **LIMITS)
    validate(result)
    return result


def validate(result):
    names = [TEST + '::test_terminal_cursor', TEST + '::test_final_page']
    witness = [TEST + '::test_extra_page']
    expected = dict(baseline=dict(code=0, collected=names, passed=names, failed=[]),
                    control=dict(code=1, collected=names, passed=[], failed=names),
                    witness=dict(code=0, collected=witness, passed=witness, failed=[]),
                    scope='isolated SDK pagination tests only', **LIMITS)
    if digest(result) != digest(expected):
        raise ValueError('incomplete pagination evidence')


def register(work, graph, packages):
    if work.snapshot != V76 or GAP not in work.results:
        return
    gap = work.results[GAP]
    key = work.add('ozma-sdk', KIND, scope(), lambda: propose(gap), parents=[GAP])
    if key in work.results:
        work.add('ozma-sdk', CHECK, scope(),
                 lambda: verify(graph, gap, work.results[key], packages, work.state),
                 heavy=True, parents=[GAP, key])


def audit(snapshot, jobs, read):
    if snapshot != V76:
        return
    gap = read(GAP, 'consumer-gap-v1')
    parents = {GAP: gap['digest']}
    for kind in (KIND, CHECK):
        key, = [k for k, job in jobs.items() if job['kind'] == kind]
        row = read(key, kind)
        if (row['scope']['parents'] != parents or row['scope']['project'] != 'ozma-sdk'
                or row['scope']['inputs'] != digest(scope())):
            raise ValueError('unbound cursor evidence')
        if kind == KIND:
            if row['digest'] != digest(propose(gap['result'])):
                raise ValueError('changed cursor proposal')
            parents[key] = row['digest']
        else:
            validate(row['result'])
