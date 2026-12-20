from hashlib import sha256
import json
from types import SimpleNamespace
import pytest

from ozagia.core.dependency_evidence import candidates, trace


@pytest.mark.parametrize('fault', ['source', 'revision', 'token', 'grant', 'duplicate', 'valid'])
def test_prerequisite_sources(monkeypatch, fault):
    from ozagia.core import prerequisite_sources as s

    files = {
        s.ACCESS: b'def _write(): pass\ndef _mutate(): _write()\n',
        s.ACCESS_TESTS: b'def test_local(): _write()\ndef test_direct(): access._mutate()\n',
        s.SECRETS: b'class SessionSecretStore:\n    def capture(self): pass\n',
        s.SECRET_TESTS: (b'def test_wrong():\n    store = Other()\n    store.capture()\n'
                         b'def test_right():\n    store = S.SessionSecretStore()\n    store.capture()\n'),
    }
    if fault == 'duplicate':
        files[s.ACCESS] += b'def _write(): pass\n'
    monkeypatch.setattr(s, 'PINS', {k: sha256(v).hexdigest() for k, v in files.items()})
    monkeypatch.setattr(s, 'REFERENCES', {('I0u', 'access'): ('_write', '_mutate'),
                                         ('I0r', 'session'): ('SessionSecretStore.capture',)})
    graph = dict(snapshot_digest=s.V76, members=[dict(id='ozagia', revision=s.REV, root='.')])
    review = dict(snapshot=s.V76, rows=[dict(task=s.PREFIX + local, token=token, category='manual',
                                              resolved=False, targets=[], line=1) for local, token in s.REFERENCES])
    def git(root, op, kind, ref):
        assert (op, kind) == ('cat-file', 'blob') and ref.startswith(s.REV + ':')
        return files[ref.split(':')[1]]
    if fault == 'source':
        files[s.ACCESS] += b'\n'
    if fault == 'revision':
        graph['members'][0]['revision'] = 'other'
    if fault == 'token':
        review['rows'][0]['token'] = 'other'
    if fault == 'grant':
        review['rows'][0]['resolved'] = 0
    if fault != 'valid':
        with pytest.raises(ValueError):
            s.inspect(graph, review, git)
        return
    report = s.inspect(graph, review, git)
    assert report['approval'] is None and not report['executed'] and not report['dispatch_authorized']
    write, mutate = report['rows'][0]['declarations']
    assert write['direct_test_calls'] == [] and write['access_callers'] == [dict(function='_mutate', line=2)]
    assert mutate['direct_test_calls'] == [dict(test='test_direct', line=2)]
    assert report['rows'][1]['declarations'][0]['direct_test_calls'] == [dict(test='test_right', line=6)]


@pytest.mark.parametrize('case', ['local', 'missing', 'cycle', 'impact', 'conditional', 'foreign',
                                  'qualified', 'ambiguous', 'omitted', 'injected', 'resolved', 'grant'])
def test_scoped_prerequisite_review(case):
    from ozagia.core.dependency_evidence import prerequisite_review, digest

    def task(project, plan, name):
        return dict(id=f'{project}:{plan}:{name}', project=project, local_id=name, plan=plan,
                    source='plan.md', line=1, owner='unknown', status='planned',
                    readiness='unknown', blockers=[], ci=dict(state='unknown'))

    token = 'I1–I3'
    source = task('p', 'a', 'G3')
    tasks = [source] + [task(project, 'a', 'I'+str(i)) for project in ('p', 'q') for i in range(1, 4)]
    edges = []
    if case in ('missing', 'foreign'):
        tasks.pop(2)
    if case in ('cycle', 'impact'):
        edges.append({'from': 'p:a:I2', 'to': source['id'], 'kind': 'depends_on' if case == 'cycle' else 'impacts'})
    if case in ('conditional', 'foreign'):
        token = 'I2 for writes'
    if case in ('qualified', 'ambiguous'):
        token = 'I2 candidate'
        if case == 'ambiguous':
            tasks.append(task('p', 'b', 'I2'))
    source['unknown_dependencies'] = [token]
    graph = dict(snapshot_digest='s', tasks=tasks, edges=edges)
    row = dict(task=source['id'], token=token, candidates=candidates(source, token, tasks), resolved=False)
    report = dict(snapshot='s', prerequisites=[row], approval=None, dispatch_authorized=False)
    if case == 'omitted':
        report['prerequisites'].clear()
    if case == 'injected':
        row['candidates'].append(dict(target='q:a:I2'))
    if case == 'resolved':
        row['resolved'] = 0
    if case == 'grant':
        report['approval'] = True
    if case in ('omitted', 'injected', 'resolved', 'grant'):
        with pytest.raises(ValueError):
            prerequisite_review(graph, report)
        return
    before = digest(graph)
    review = prerequisite_review(graph, report)
    assert digest(graph) == before and review['approval'] is None and review['dispatch_authorized'] is False
    output, = review['rows']
    category = {'missing': 'incomplete', 'cycle': 'cycle', 'qualified': 'qualified_reference',
                'conditional': 'conditional_reference', 'foreign': 'manual', 'ambiguous': 'manual'}.get(case, 'proposed')
    assert output['category'] == category and output['resolved'] is False
    assert output['targets'] == {'proposed': ['p:a:I1', 'p:a:I2', 'p:a:I3'],
                                 'qualified_reference': ['p:a:I2'],
                                 'conditional_reference': ['p:a:I2']}.get(category, [])


def test_suite_review_does_not_promote_or_hide_exclusions(tmp_path):
    from ozagia.core.dependency_evidence import review_suites

    work = SimpleNamespace(
        state=tmp_path, snapshot="s", results={"check": dict(task="t", revision="r")}
    )
    path = tmp_path / "implementation.json"
    path.write_text(
        json.dumps(
            dict(snapshot="s", requirements={"t": dict(check="check", stage="adapter_required")})
        )
    )
    common = dict(task="t", snapshot="s", status="suite_passed", dispatch_authorized=False)
    suite = dict(errors=[], failures=0, count=1, tests=["a"], excluded=["module.native"])
    evidence = dict(
        common, approval=None, revision="r", executed=True, inputs={"x": "y"}, result=suite
    )
    name = "a" * 64 + ".json"
    (tmp_path / name).write_text(json.dumps(dict(common, evidence=evidence)))
    row = dict(
        disposition="suite_passed",
        record=name,
        plan=dict(exclude=["native"], gaps=["requires review"]),
    )
    result = dict(snapshot="s", candidates={"t": row})
    review_suites(work, result, {"x": "y"})
    entry = json.loads(path.read_bytes())["requirements"]["t"]
    assert entry["stage"] == "evidence_review" and entry["suite_evidence"]["acceptance"] is None
    assert entry["suite_evidence"]["excluded"] == ["module.native"]
    row["plan"]["exclude"] = []
    with pytest.raises(ValueError):
        review_suites(work, result, {"x": "y"})


def test_qualified_references_are_scoped_and_all_or_nothing():
    task = dict(id="a:p:X", project="a")
    first = dict(
        id="a:q:Q1",
        project="a",
        local_id="Q1",
        owner="a",
        status="candidate",
        readiness="blocked",
        blockers=["other"],
        ci={"state": "unknown"},
        source="q",
        line=3,
    )
    second = dict(first, id="a:q:Q2", local_id="Q2")
    token = "Q1/Q2 readers"
    assert not candidates(task, token, [first, dict(second, project="b")])
    assert not candidates(task, token, [first, second, dict(first, id="a:other:Q1")])
    assert [x["target"] for x in candidates(task, token, [first, second])] == ["a:q:Q1", "a:q:Q2"]
    assert not candidates(task, "Q1 for writes", [first])


def test_mentions_are_not_declared_tasks():
    raw = b"do not start `R-media.impl`"
    m = dict(id="m", root=".", revision="pin", plans=[dict(id="p", digest=sha256(raw).hexdigest())])
    graph = dict(
        tasks=[dict(project="m", plan="p", source="doc")],
        edges=[dict(kind="impacts", state="unresolved", to="m:p:R-media.impl")],
    )
    (item,) = trace(m, graph, lambda *_: raw)["impacts"]
    assert item["citations"] == [1] and not item["declared_task"] and not item["blocking"]
