"""Reviewed labels and single-parent task trees for native Projects."""

from ozagia.native_projects_comments import append_reviewed, task_preview

FIELDS = {'set_labels': 'labels', 'set_parent': 'parent'}
KINDS = {f'project_work.{field}_set': field for field in FIELDS.values()}


class InvalidEntry(ValueError):
    """A correctable input error with a static, display-safe message."""


def _data(work, field, value):
    return dict(schema='ozagia.task_taxonomy.v1', project_id=work.project_ref,
                project_link_id=work.project_link_id, revision_hash=work.revision_hash,
                work_id=work.work_id, **{field: value})


def _scope(work):
    return work.project_ref, work.project_link_id, work.intent_id, work.revision_hash


def _validate(state, values, key, field, value):
    if field == 'labels':
        if (not isinstance(value, list) or len(value) > 12
                or any(not isinstance(s, str) or not 1 <= len(s) <= 48 or ',' in s
                       or not s.isprintable() or s.strip() != s for s in value)
                or len({s.casefold() for s in value}) != len(value)):
            raise InvalidEntry('Use up to 12 distinct printable labels of 1–48 characters each')
        return
    if value is None:
        return
    if (not isinstance(value, str) or value not in values
            or _scope(state.work[key]) != _scope(state.work[value])):
        raise InvalidEntry('Parent unavailable in this project, goal and revision')
    # Only validated edges enter the projection, so every chain terminates.
    while value is not None:
        if value == key:
            raise InvalidEntry('Task hierarchy would contain a cycle')
        value = values[value]['parent']


def display(field, value):
    if field == 'labels':
        return ', '.join(value) or 'No labels'
    return value or 'No parent'


def project(state, visible):
    values = {}
    completed = set()
    for record in state.records:
        if record.event == 'work.added':
            key = record.payload['work_id']
            if key in visible:
                values[key] = dict(labels=[], parent=None, children=[], taxonomy_history={})
            continue
        if record.event == 'work.transitioned' and record.payload['to_state'] == 'completed':
            completed.add(record.payload['work_id'])
            continue
        if record.event != 'event.appended':
            continue
        field = KINDS.get(record.payload.get('kind'))
        data = record.payload.get('data')
        if not field or not isinstance(data, dict):
            continue
        key = data.get('work_id')
        if not isinstance(key, str) or key not in values or key in completed:
            continue
        work = state.work[key]
        value = data.get(field)
        if record.intent_id != work.intent_id or data != _data(work, field, value):
            continue
        try:
            _validate(state, values, key, field, value)
        except ValueError:
            continue
        card = values[key]
        previous = display(field, card[field])
        card['taxonomy_history'][record.seq] = (field, f'{previous} → {display(field, value)}')
        card[field] = value
    for key in sorted(values):
        parent = values[key]['parent']
        if parent is not None:
            values[parent]['children'].append(key)
    return values


def preview(owner, state, work_id, operation, text):
    field = FIELDS[operation]

    def build(work, raw):
        value = raw
        if field == 'labels':
            if raw is not None and (not isinstance(raw, str) or not raw.isprintable()):
                raise ValueError('Enter comma-separated labels')
            value = [] if raw is None else [part.strip() for part in raw.split(',')]
        visible = {key for key, item in state.work.items() if _scope(item) == _scope(work)}
        values = project(state, visible)
        _validate(state, values, work_id, field, value)
        if values[work_id][field] == value:
            raise InvalidEntry('Task already has this value')
        return _data(work, field, value)

    return task_preview(owner, state, work_id, operation, text, build)


def approve(owner, work_id, proposal):
    operation = proposal['operation']
    append_reviewed(owner, proposal, f'project_work.{FIELDS[operation]}_set',
                    lambda state: preview(owner, state, work_id, operation, proposal['value']))
