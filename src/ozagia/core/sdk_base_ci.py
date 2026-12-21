"""Reconcile reviewed hosted results for the unchanged SDK integration base only."""
from hashlib import sha256
from pathlib import Path

from ozagia.core import consumer_intake, delivery_ci, sdk_delta, sdk_integration
from ozagia.core.work_generation import digest

NAME = 'sdk-lease-base-ci.json'
KIND = 'sdk-lease-base-ci-v1'
PIN = 'd57f7b0c806648f987d83d495be3c6e032354ef065cc2720669e0001fe8f921e'
RUNS = {'Core draft conformance': 50690212787, 'Protocol compatibility': 50690212804,
        'Controller HTTP snapshot': 50690212845}
DISCOVERY = 'Run python -m unittest discover -s conformance/suites/python -v'


def inspect(rows):
    require = sdk_integration.require
    require(len(rows) == len(RUNS) and {row['name'] for row in rows} == set(RUNS))
    jobs = set()
    steps = 0
    for row in rows:
        name = row['name']
        workflow, _, expected = delivery_ci.RUNS[name]
        url = f'https://github.com/ozmalabs/ozma-sdk/actions/runs/{RUNS[name]}'
        require(row['url'] == url and row['databaseId'] == RUNS[name] and row['workflowDatabaseId'] == workflow
                and row['headSha'] == sdk_delta.REV and row['headBranch'] == 'main' and row['event'] == 'push'
                and type(row['attempt']) is int and row['attempt'] == 1 and row['status'] == 'completed'
                and row['conclusion'] == 'success' and len(row['jobs']) == len(expected)
                and {j['name'] for j in row['jobs']} == set(expected))
        for job in row['jobs']:
            key = job['databaseId']
            items = job['steps']
            numbers = [s['number'] for s in items]
            require(type(key) is int and key > 0 and key not in jobs and job['url'] == f'{url}/job/{key}'
                    and len(items) == expected[job['name']] and numbers == sorted(set(numbers))
                    and all(type(n) is int and n > 0 for n in numbers)
                    and all(s['status'] == 'completed' and s['conclusion'] == 'success' for s in [job, *items]))
            if job['name'] == 'python-minimum':
                require(sum(s['name'] == DISCOVERY for s in items) == 1)
            jobs.add(key)
            steps += len(items)
    return dict(runs=sorted(RUNS.values()), jobs=len(jobs), steps=steps, python_discovery=True)


def capture(state):
    base = dict(revision=sdk_delta.REV, base_tree=sdk_integration.BASE, candidate_tree=sdk_integration.TREE,
                candidate_ci=None, scope='reviewed GitHub capture for SDK base only',
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)
    try:
        raw = consumer_intake.load(state / NAME)
        if raw is None:
            return dict(base, status='awaiting_capture')
        base['sha256'] = sha256(raw).hexdigest()
        if base['sha256'] != PIN:
            return dict(base, status='unreviewed_capture')
        return dict(base, status='observed', **inspect(consumer_intake.parse(raw)))
    except (KeyError, ValueError, TypeError, OSError, RecursionError):
        return dict(base, status='invalid_capture')


def scope(report):
    return [report, digest(Path(__file__).read_text())]


def register(work, stages):
    if work.snapshot != delivery_ci.V76 or 'sdk_integration' not in stages:
        return
    parent = stages['sdk_integration']['record']
    sdk_integration.require(digest(work.results[parent]) == sdk_integration.RESULT)
    report = capture(work.state)
    key = work.add('ozma-sdk', KIND, scope(report), lambda: report, parents=[parent])
    if key in work.results:
        stages['sdk_base_ci'] = dict(record=key, **work.results[key])


def audit_record(graph, stages, queue, read):
    if graph['snapshot_digest'] != delivery_ci.V76:
        return
    parent = queue['sdk_integration']['record']
    proof = read(parent, sdk_integration.KIND)
    link = queue['sdk_base_ci']
    row = read(link['record'], KIND)
    report = row['result']
    sdk_integration.require(report['candidate_ci'] is None and report['revision'] == sdk_delta.REV
                            and report['base_tree'] == sdk_integration.BASE and report['candidate_tree'] == sdk_integration.TREE
                            and report['approval'] is None and report['acceptance'] is None
                            and report['dispatch_authorized'] is False and report['live_handover'] is False)
    binding = dict(project='ozma-sdk', kind=KIND, snapshot=delivery_ci.V76, inputs=digest(scope(report)),
                   parents={parent: sdk_integration.RESULT})
    sdk_integration.require(proof['digest'] == sdk_integration.RESULT and row['digest'] == digest(report)
                            and digest(row['scope']) == digest(binding) == link['record']
                            and digest(link) == digest(stages['sdk_base_ci'])
                            == digest(dict(record=digest(binding), **report)))
    return report


def audit(state, graph, stages, queue, read):
    if graph['snapshot_digest'] != delivery_ci.V76:
        return
    if digest(audit_record(graph, stages, queue, read)) != digest(capture(state)):
        raise consumer_intake.InputChanged('reassess SDK base CI capture')
