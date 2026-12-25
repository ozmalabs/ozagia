"""Read-only browser projection of the Atlas decision rehearsal."""

from .core.outcomes.gates import _snapshot_gate_status


_NAMES = {'review-source': 'Review source', 'check-tests': 'Check tests'}
_CONSEQUENCE = 'Recording a rejection updates only the temporary demo journal. No work will run.'


def _fact(label, value):
    return dict(label=label, value=str(value))


def presentation(workspace) -> dict | None:
    if workspace.section != 'decisions' or not workspace.demo:
        return None

    controller = workspace.controllers.get('decisions')
    actions = []
    facts = []

    def page(kind, title, summary, consequence=''):
        return dict(kind=kind, title=title, summary=summary, facts=facts,
                    consequence=consequence, actions=actions)

    def add(handle, label, style='secondary'):
        actions.append(dict(label=label, target=handle, style=style))

    # Only bind rows offered by this render, including workspace-owned empty states.
    targets = {key: handle for handle, key in workspace.row_keys.items() if handle in workspace.actions}

    def offer(key, label, style='secondary'):
        if key in targets:
            add(targets[key], label, style)

    if controller is None:
        offer('leave', 'Return to examples')
        return page('queue', 'Decisions unavailable', 'Reopen the example to check the current queue.')

    gate = controller.selected
    if gate is None:
        for key, handle in targets.items():
            if key in controller.gates and key in _NAMES:
                add(handle, f'{_NAMES[key]} · {controller.gates[key]}')
        count = len(actions)
        query = workspace.current.get('search')
        if query:
            facts.append(_fact('Filter', query))
        if count:
            summary = f'{count} pending decision{"s" if count != 1 else ""}'
            if query:
                summary += ' matching the filter'
        else:
            summary = 'No decisions match the filter.' if query else 'No pending decisions.'
            for handle, (operation, _) in workspace.actions.items():
                if operation == 'clear':
                    add(handle, 'Clear filter')
                elif operation == 'back':
                    add(handle, 'Return to examples')
        return page('queue', 'Atlas decisions', summary)

    intent = controller.gates[gate]
    state = controller.store.read_snapshot()
    status = _snapshot_gate_status(controller.store, state, intent, gate)
    revision = state.intent(intent).revision
    if controller.receipt:
        valid = status.status == 'rejected' and status.decision_ref == controller.receipt
    else:
        valid = status.status == 'pending'
        if controller.review:
            valid = (valid and controller.review == (state.cursor, status.gate_ref) and revision == 1
                     and status.policy_version == 'v1' and not status.evidence_refs)
    if not valid:
        offer('cancel', 'Cancel')
        offer('return', 'Return to decisions')
        return page('decision', 'Decision changed', 'Reopen the decision to verify its current status.')

    facts.extend([
        _fact('Project', 'Atlas'), _fact('Intent', intent), _fact('Gate', gate),
        _fact('Revision', revision), _fact('Status', status.status.capitalize()),
        _fact('Requirement', 'Required' if status.required else 'Optional'),
        _fact('Evidence', f'{len(status.evidence_refs)} references for this gate and revision'
              if status.evidence_refs else 'No evidence references supplied for this gate and revision.'),
    ])
    subject = f'{_NAMES[gate]} · {intent}'
    if controller.receipt:
        facts.append(_fact('Receipt', controller.receipt))
        offer('return', 'Return to decisions', 'primary')
        return page('receipt', 'Rejection recorded', subject,
                    'The rejection was recorded in the temporary demo journal. No work started.')
    if controller.review:
        offer('cancel', 'Cancel')
        offer('confirm', 'Record demo rejection', 'danger')
        return page('review', 'Review rejection', subject, _CONSEQUENCE)
    offer('return', 'Return to decisions')
    offer('review', 'Review rejection', 'primary')
    return page('decision', subject, 'You can rehearse rejecting this request.', _CONSEQUENCE)
