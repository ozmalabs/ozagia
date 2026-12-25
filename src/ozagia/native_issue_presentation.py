"""Semantic views of the disposable Atlas delivery and its pinned comparison."""

import json

from .native_changes import Browser, Package
from .native_delivery import Delivery, FILE


def _targets(workspace):
    keys = getattr(workspace, 'row_keys', None)
    return {key: handle for handle, (operation, key) in workspace.actions.items()
            if operation == 'open' and (keys is None or keys.get(handle) == key)}


def _actions(targets, primary, entries):
    return [dict(label=label, target=targets[key], group=group,
                 style='primary' if key == primary else 'secondary')
            for key, label, group in entries if key in targets]


def _issue(delivery, targets, work, item, receipt, observation):
    recorded = receipt and delivery._observed(delivery.store.read_snapshot(), receipt)
    publication = delivery.publication and delivery.publication.result
    facts = [
        dict(label='Task', value=work.state),
        dict(label='Candidate', value=f"{FILE.removeprefix('file:')} · {delivery.head[:12]}"),
        dict(label='Local check', value=observation['result']),
        dict(label='Review', value=f"{len(item['votes'])}/2 votes · {item['status']}"),
        dict(label='Integration', value='Integrated into a local Pack' if receipt else 'Not integrated'),
        dict(label='Issue journal', value='Integration recorded' if recorded else 'No integration recorded'),
        dict(label='Publication', value='Published to disposable main' if publication else 'No publication observed'),
    ]
    actions = _actions(targets, 'diff', [
        ('diff', 'Review change', 'Issue'),
        ('task', 'View task', 'Issue'),
        ('session', 'Inspect investigation', 'Evidence'),
        ('trace', 'Trace behavior', 'Evidence'),
        ('code', 'Explore candidate impact', 'Evidence'),
        ('receipt', 'Verify integration receipt', 'Delivery'),
        ('publication', 'Inspect Git publication', 'Delivery'),
        ('releases', 'View local releases', 'Delivery'),
        ('remote', 'Inspect disposable remote', 'Delivery'),
        ('bea', 'Review as Bea', 'Temporary demo roles'),
        ('cy', 'Review as Cy', 'Temporary demo roles'),
        ('integrator', 'Inspect as integrator', 'Temporary demo roles'),
        ('route', 'Simulate a question', 'Simulation'),
    ])
    # The Atlas journey specifies both cases. Its local check exercises only one.
    outcomes = [dict(label='Accept a1', status='Passed', basis='observed'),
                dict(label='Reject 1a', status='Required · not observed', basis='unknown')]
    return dict(kind='issue', title='Accept identifiers like a1',
                summary=f"Atlas · Issue #42 · {item['value']['title']}",
                facts=facts, outcomes=outcomes, actions=actions)


def _diff(delivery, targets, item, observation):
    with Package.open(delivery.candidate) as pack:
        change, = Browser.pin(pack, delivery.head).compare(delivery.base)
    if change['resource_id'] != FILE or not change.get('unified'):
        return None
    path = change['after']['metadata']['path']
    key = json.dumps([change['resource_id'], change['representation_id']])
    actions = _actions(targets, 'impact', [
        ('impact', 'Trace to test', 'Evidence'),
        ('behavior', 'Inspect affected behavior', 'Evidence'),
        (key, f'View {path}', 'Source'),
        ('tree', 'Browse pinned tree', 'Source'),
    ])
    facts = [dict(label='Base → candidate', value=f'{delivery.base[:12]} → {delivery.head[:12]}'),
             dict(label='Local check', value=observation['result']),
             dict(label='Test coverage', value='a1 observed · 1a not observed')]
    kinds = {'@': 'hunk', ' ': 'context', '+': 'add', '-': 'remove'}
    lines = []
    for line in change['unified']:
        # File headers precede the first hunk. Preserve source markers and indentation.
        if lines or line.startswith('@@'):
            lines.append(dict(text=line.rstrip('\n'), kind=kinds[line[0]]))
    return dict(kind='diff', title=path, summary=f"Atlas · Issue #42 · {item['value']['title']}",
                facts=facts, lines=lines, actions=actions)


def presentation(workspace) -> dict | None:
    if workspace.section != 'delivery' or workspace.pending is not None:
        return None
    delivery = workspace.controllers.get('delivery')
    if not isinstance(delivery, Delivery) or delivery.page != 'overview':
        return None
    if delivery.child is not None and (delivery.focus != 'diff' or delivery.diff_parent is not None
                                       or not delivery.child.at_root):
        return None
    work, item, receipt = delivery._read()
    observation = json.loads(delivery.check['evidence'])
    if (not delivery.check['passed'] or observation['generation'] != delivery.head
            or observation['case'] != 'a1' or observation['observed_call'] != 'parser.py::identifier'
            or observation['result'] != 'PASS test_parser.py::test_name'):
        raise ValueError('Unverified Atlas observation')
    targets = _targets(workspace)
    if delivery.child is None:
        return _issue(delivery, targets, work, item, receipt, observation)
    return _diff(delivery, targets, item, observation)
