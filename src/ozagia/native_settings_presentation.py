"""Project the current Settings rehearsal into the typed preview."""
from .native_settings import CHOICES, Settings, display


def _fact(label, value):
    return dict(label=label, value=str(value))


def presentation(workspace) -> dict | None:
    if workspace.section != 'settings' or not workspace.demo:
        return None
    controller = workspace.controllers.get('settings')
    if not isinstance(controller, Settings) or not controller.demo:
        return None
    key = controller.key
    rows = [(workspace.row_keys.get(row['id']), row) for row in workspace.current['rows']
            if row['id'] in workspace.actions]
    if key is None:
        # Search renders a fresh controller view before Workspace filters it.
        # Only the typed preview can show short labels independently of search text.
        controller.preview_search = True
        items = []
        for name, row in rows:
            if name in controller.items:
                items.append(dict(controller.items[name], target=row['id']))
            elif workspace.actions[row['id']][0] == 'clear':
                items.append(dict(target=row['id'], label=row['label'], group='Search',
                                  description='No settings match this filter.', value='', source='', key=''))
        return dict(kind='preferences', title='Repository settings', items=items)
    if key != 'members' and key not in CHOICES:
        return None

    facts, actions = [], []
    for name, row in rows:
        if name and name.startswith('member-'):
            facts.append(_fact(row['label'], row['detail']))
            continue
        label, style = row['label'], 'secondary'
        if name == 'confirm':
            if controller.member_review and controller.member_review[0] != controller.revision:
                continue
            removal = controller.member_review and controller.member_review[2] is None
            style = 'danger' if removal or controller.rollback else 'primary'
            if removal:
                label = 'Remove project access'
            elif controller.member_review:
                label = f'Grant {controller.member_review[2]} access'
        elif name and name.startswith('choice-'):
            label = 'Preview ' + display(CHOICES[key][int(name.split('-')[1])])
        actions.append(dict(target=row['id'], label=label, style=style))

    page = dict(facts=facts, actions=actions)
    if key == 'members':
        facts.insert(0, _fact('Project', controller.project))
        facts.append(_fact('Access revision', controller.revision))
        if controller.member_review:
            revision, subject, role = controller.member_review
            if revision != controller.revision:
                return dict(page, kind='preference', title='Project access changed',
                            summary='Review the current roles again.', message='No change was made.')
            old, new = controller.role or 'none', role or 'none'
            facts.extend([_fact('Member', subject), _fact('Current role', old), _fact('Proposed role', new)])
            return dict(page, kind='settingReview', title='Review project access',
                        summary=f'Teammate: {old} → {new}', diff=f'- {old}\n+ {new}',
                        consequence=f'{controller.role_effect} Only this demo project changes. System access is unchanged.')
        return dict(page, kind='preference', title='Project members', message=controller.message,
                    summary=f'Teammate’s current role: {controller.role or "none"}. Review changes to project access.')

    item = controller.item
    label = controller.items[key]['label']
    current = display(item['value'])
    facts.extend([_fact('Setting', key), _fact('Current value', current)])
    if controller.preview or controller.rollback:
        proposed = display(controller.proposed)
        facts.append(_fact('Proposed value', proposed))
        if controller.rollback:
            title = 'Review rollback'
            effect = ('Restore the previous settings file' if controller.applied.proposal.existed
                      else 'Remove the settings file created by this change')
        else:
            title = 'Review setting change'
            effect = 'Save this setting'
        return dict(page, kind='settingReview', title=title, summary=f'{label}: {current} → {proposed}',
                    diff=controller.diff, consequence=f'{effect} in the temporary repository only. '
                    'The running application is unchanged. Only the most recent file change can be undone here.')
    facts.extend([_fact('Source', item['source']), _fact('Default', display(item['default'])),
                  _fact('Allowed values', item['validation']),
                  _fact('Restart required', 'Yes' if item['restart_required'] else 'No')])
    return dict(page, kind='preference', title=label, summary=item['description'], message=controller.message)
