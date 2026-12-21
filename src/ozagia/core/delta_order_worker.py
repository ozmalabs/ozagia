"""SDK side of an isolated, two-step conformance repair. No shared writer or votes."""
import json
import sys


def run(spec, phase):
    from ozma_sdk.delta_changes import Changes
    from ozma_sdk.delta_governed import Governed
    from ozma_sdk.delta_ledger import Ledger
    from ozma_sdk.delta_queue import WorkQueue
    from ozma_sdk.delta_work import Work

    scope = 'private-sdk:' + spec['revision']
    host = 'ozagia:planner'
    actors = {'repair': 'ozagia:edit', 'regression': 'ozagia:tests'}
    observer = 'ozagia:readback'
    keys = {'rules', 'team', 'project', 'repair', 'regression', 'repair-check', 'regression-check'}

    def allow(actor, action, space, key):
        if space != scope or actor not in {host, observer, *actors.values()}:
            return False
        if action == 'read':
            return key in keys
        if action == 'create':
            return actor == host and key in keys and phase == 'repair'
        if action == 'reference':
            return actor != host and len(key) == 64
        if action == 'verify':
            return actor == observer and key in {'project', *actors}
        return any(actor == who and ((action == 'realize' and key in {'project', name})
                   or (action == 'capability' and key == name)) for name, who in actors.items())

    ledger = Ledger('/state/ledger')
    changes = Changes(ledger, scope, authorize=allow,
                      admit=lambda actor, key, kind, old, value: actor == host and key in keys and old is None)
    queue = WorkQueue('/state/queue')
    proof = {}

    def verified(request, attempt, evidence):
        return (request['point'], attempt, evidence) == proof.get('binding') and queue.get(attempt) == {
            'attempt': attempt, 'status': 'finished', 'result': proof['facts']}

    projects = Governed(changes, 'team', verify=verified)
    work = Work(projects, queue)
    if phase == 'repair':
        changes.create(host, 'rules', 'policy', dict(reviewers=[observer], quorum=1))

        def create(key, kind, value):
            return changes.create(host, key, kind, value, policy='rules')

        members = {who: dict(active=True, capabilities=[name]) for name, who in actors.items()}
        members[observer] = dict(active=True, capabilities=['verify'])
        create('team', 'team', dict(version=1, members=members, pools={}))
        nodes = {}
        for name, who in actors.items():
            contract = name + '-check'
            checks = [dict(field=k, op='eq', expected=v) for k, v in spec[name].items()]
            pin = create(contract, 'contract', dict(checks=checks, proof=None))
            create(name, 'request', dict(outcome=spec['outcomes'][name], contract=contract, contract_point=pin))
            nodes[name] = dict(assignee=who, capability=name, duration=1, parents=list(nodes))
        create('project', 'project', projects.baseline(host, dict(title='SDK minimum Python conformance', nodes=nodes)))
    project = changes.read(host, 'project')
    base = project['point']
    before = projects.view(host, 'project')
    if phase == 'reopen':
        if before['schedule']['ready'] or set(before['results']) != set(actors):
            raise ValueError('incomplete project')
        for actor in actors.values():
            if work.run(actor, {}, 10**9) is not None:
                raise ValueError('duplicate work')
        return dict(baseline=base, results=before['results'], points=ledger.feed())
    if before['schedule']['ready'] != [phase]:
        raise ValueError('unexpected project frontier')
    actor = actors[phase]
    attempt = work.enqueue(actor, 'project', base, phase, base)

    def execute(order, pinned, reference):
        if order != attempt or reference != base or pinned['point'] != project['value']['pins'][phase]:
            raise ValueError('work order changed')
        print(json.dumps(dict(phase=phase, attempt=attempt, baseline=base)), flush=True)
        return json.loads(sys.stdin.readline())

    if work.run(actor, {phase: execute}, 60_000_000_000) != attempt:
        raise ValueError('wrong attempt')
    facts = queue.get(attempt)['result']
    if facts != spec[phase]:
        raise ValueError('unexpected observed result')
    evidence = ledger.append(scope, 'private-observation/1', facts, parents=[attempt])
    proof.update(binding=(project['value']['pins'][phase], attempt, evidence), facts=facts)
    result = projects.satisfy(observer, 'project', base, phase, attempt, evidence)
    return dict(attempt=attempt, baseline=base, evidence=evidence, result=result)


if __name__ == '__main__':
    sys.path.insert(0, '/sdk')
    print(json.dumps(run(json.loads(sys.stdin.readline()), sys.argv[1])))
