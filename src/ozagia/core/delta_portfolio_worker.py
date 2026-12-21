"""Executed only inside the SDK sandbox. Never vote, dispatch, or satisfy a request."""
from copy import deepcopy
import json
import sys


def build(data):
    from ozma_sdk.delta_changes import Changes
    from ozma_sdk.delta_governed import Governed
    from ozma_sdk.delta_intent import impact, link, plan_requests
    from ozma_sdk.delta_ledger import Ledger

    actor = 'ozagia:projection'
    scope = 'portfolio:' + data['snapshot']
    resources = {'policy', 'team', 'project', 'amendment'} | set(data['tasks'])
    resources.update('contract:' + key for key in data['tasks'])
    resources.update('requires:' + str(i) for i in range(len(data['edges'])))

    def authorize(who, action, space, key):
        return (who == actor and space == scope and key in resources and
                (action in ('read', 'create') or (action, key) in {('submit', 'amendment'), ('propose', 'project')}))

    def admit(who, key, kind, old, value):
        return who == actor and key in resources and (old is None or (kind == 'project' and key == 'project'))

    def open_project():
        changes = Changes(Ledger('/tmp/portfolio.db'), scope, authorize=authorize, admit=admit)
        return changes, Governed(changes, 'team', verify=lambda *_: False)

    changes, projects = open_project()
    changes.create(actor, 'policy', 'policy', {'reviewers': ['unassigned:independent-review'], 'quorum': 1})

    def create(key, kind, value):
        return changes.create(actor, key, kind, value, policy='policy')

    create('team', 'team', dict(version=1, members={}, pools={}))
    contracts, assignments = {}, {}
    for key, task in data['tasks'].items():
        contract = 'contract:' + key
        checks = [dict(field=field, op='eq', expected=expected) for field, expected in
                  [('snapshot', data['snapshot']), ('task', key), ('revision', task['revision']),
                   ('requirement', task['requirement'])]]
        contracts[key] = create(contract, 'contract', dict(checks=checks, proof='independent-review'))
        create(key, 'request', dict(outcome=task['outcome'], contract=contract, contract_point=contracts[key]))
        assignments[key] = dict(assignee='unassigned', duration=1, capability=task['capability'])
    relations = []
    for i, (child, parent) in enumerate(data['edges']):
        ident = 'requires:' + str(i)
        link(changes, actor, ident, 'requires', child, parent, 'policy')
        relations.append(ident)
    plan = plan_requests(changes, actor, scope, assignments, relations)
    value = projects.baseline(actor, plan)
    baseline = create('project', 'project', value)
    proposal = None
    amendment = data['amendment']
    if amendment:
        desired = deepcopy(value)
        desired['plan']['nodes'][amendment['node']]['parents'].extend(amendment['parents'])
        point = changes.propose(actor, 'amendment', 'project', baseline, 'Expand I3–I5: ' + amendment['product'], desired)
        record = changes.read(actor, 'amendment', point=point)
        proposal = dict(point=point, base=record['base'], status=record['status'], votes=record['votes'],
                        product=amendment['product'], diff=changes.diff(actor, 'amendment'),
                        impact=impact(value, record['value']['desired']))
    changes, projects = open_project()
    view = projects.view(actor, 'project')
    if view['baseline'] != baseline or changes.read(actor, 'project')['value'] != value:
        raise ValueError('project changed on reopen')
    return dict(snapshot=data['snapshot'], requests=value['pins'], contracts=contracts, relations=len(relations),
                holds={k: t['blockers'] for k, t in data['tasks'].items() if t['blockers']}, proposal=proposal,
                scope='dependency projection only; unit durations, no assigned workers or task acceptance', **view)


if __name__ == '__main__':
    sys.path.insert(0, '/sdk')
    print(json.dumps(build(json.load(sys.stdin)), sort_keys=True, allow_nan=False))
