"""Revision-scoped planning metadata for native Projects."""

from ozagia.native_projects_comments import append_reviewed, task_preview

FIELDS = {'set_iteration': 'iteration', 'set_estimate': 'estimate'}
KINDS = {f'project_work.{field}_set': field for field in FIELDS.values()}


def _valid(field, value):
    if value is None:
        return True  # explicit clear
    if field == 'estimate':
        return type(value) is int and 0 <= value <= 999
    return (isinstance(value, str) and 1 <= len(value) <= 64 and value.isprintable()
            and value == value.strip())


def _data(work, field, value):
    return dict(schema='ozagia.task_planning.v1', project_id=work.project_ref,
                project_link_id=work.project_link_id, revision_hash=work.revision_hash,
                work_id=work.work_id, **{field: value})


def preview(owner, state, work_id, operation, text):
    field = FIELDS[operation]
    if field == 'estimate' and text is not None:
        if not (isinstance(text, str) and 1 <= len(text) <= 3 and text.isascii()
                and text.isdecimal() and str(int(text)) == text):
            raise ValueError('Enter whole points from 0 to 999 without leading zeros')
        value = int(text)
    else:
        value = text
    if not _valid(field, value):
        raise ValueError('Enter a printable iteration name of 1–64 characters without outer spaces')
    return task_preview(owner, state, work_id, operation, text,
                        lambda work, _: _data(work, field, value))


def approve(owner, work_id, proposal):
    operation = proposal['operation']
    append_reviewed(owner, proposal, f'project_work.{FIELDS[operation]}_set',
                    lambda state: preview(owner, state, work_id, operation, proposal['value']))


def change(record, work):
    if record.event != 'event.appended' or record.intent_id != work.intent_id:
        return None
    field = KINDS.get(record.payload.get('kind'))
    data = record.payload.get('data')
    if field and isinstance(data, dict):
        value = data.get(field)
        if _valid(field, value) and data == _data(work, field, value):
            return field, value
    return None


def project(state, visible):
    values = {key: dict(iteration=None, estimate=None) for key in visible}
    for record in state.records:
        if record.event != 'event.appended' or record.payload.get('kind') not in KINDS:
            continue
        data = record.payload.get('data')
        key = data.get('work_id') if isinstance(data, dict) else None
        if isinstance(key, str) and key in values:
            update = change(record, state.work[key])
            if update:
                field, value = update
                values[key][field] = value
    return values


def group(card):
    return f"Iteration: {card['iteration']}" if card['iteration'] else 'No iteration'


def points(value):
    return 'Unestimated' if value is None else f'{value} points'


def totals(items):
    items = list(items)
    done = [item for item in items if item['state'] == 'completed']
    missing = sum(item['estimate'] is None for item in items)
    total = sum(item['estimate'] or 0 for item in items)
    completed = sum(item['estimate'] or 0 for item in done)
    return (f'{len(done)}/{len(items)} tasks completed · {completed}/{total} estimated points completed'
            f' · {missing} unestimated · {sum(item["blocked"] for item in items)} blocked')
