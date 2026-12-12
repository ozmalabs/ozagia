"""Validate and atomically update a workboard snapshot."""
import json
import re
import sqlite3


class Rejected(ValueError):
    def __init__(self, code='invalid'):
        super().__init__(code)
        self.code = code


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', value):
        raise Rejected()
    return value


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise Rejected()
    return value


def item(data):
    priority = data['priority']
    if type(priority) is not int or not 1 <= priority <= 5:
        raise Rejected()
    return {'id': identifier(data['id']), 'project': identifier(data['project']),
            'title': text(data['title']), 'priority': priority, 'state': 'todo',
            'dependencies': [], 'evidence': []}


def project(data):
    return {'id': identifier(data['id']), 'name': text(data['name'])}


def insert(table, row):
    if row['id'] in table:
        raise Rejected('conflict')
    table[row['id']] = row
    return row


def lookup(table, key):
    try:
        return table[identifier(key)]
    except KeyError as exc:
        raise Rejected('not_found') from exc


def ready(row, items):
    return all(items[key]['state'] == 'done' for key in row['dependencies'])


def validate_graph(projects, items):
    from graphlib import CycleError, TopologicalSorter

    for row in items.values():
        deps = row['dependencies']
        if (row['project'] not in projects or len(set(deps)) != len(deps)
                or any(key not in items or items[key]['project'] != row['project'] for key in deps)
                or (row['state'] != 'todo' and not ready(row, items))
                or (row['state'] == 'done' and not row['evidence'])):
            raise Rejected()
    try:
        TopologicalSorter({key: row['dependencies'] for key, row in items.items()}).prepare()
    except CycleError as exc:
        raise Rejected() from exc


def load(data):
    version = data['version']
    if type(version) is not int or version not in (0, 1):
        raise Rejected()
    if not isinstance(data['projects'], list) or not isinstance(data['items'], list):
        raise Rejected()
    projects, items = {}, {}
    for raw in data['projects']:
        insert(projects, project(raw))
    for raw in data['items']:
        row = item(raw)
        if not isinstance(raw['dependencies'], list):
            raise Rejected()
        row['dependencies'] = sorted(identifier(key) for key in raw['dependencies'])
        if version == 0:
            if type(raw['done']) is not bool:
                raise Rejected()
            if raw['done']:
                row.update(state='done', evidence=['Imported legacy completion'])
        else:
            if raw['state'] not in ('todo', 'doing', 'done') or not isinstance(raw['evidence'], list):
                raise Rejected()
            row.update(state=raw['state'], evidence=[text(entry) for entry in raw['evidence']])
        insert(items, row)
    validate_graph(projects, items)
    return projects, items


def snapshot(projects, items):
    return {'version': 1, 'projects': [projects[key] for key in sorted(projects)],
            'items': [items[key] for key in sorted(items)]}


def apply(operation, data, projects, items):
    if operation == 'project-add':
        return insert(projects, project(data))
    if operation == 'item-add':
        row = item(data)
        lookup(projects, row['project'])
        return insert(items, row)
    if operation == 'export':
        return snapshot(projects, items)
    if operation == 'import':
        try:
            new_projects, new_items = load(data)
        except Rejected as exc:
            raise Rejected() from exc
        projects.clear()
        projects.update(new_projects)
        items.clear()
        items.update(new_items)
        return snapshot(projects, items)
    if operation == 'list':
        lookup(projects, data['project'])
        state, only_ready = data.get('state'), data.get('ready', False)
        if ('state' in data and state not in ('todo', 'doing', 'done')) or type(only_ready) is not bool:
            raise Rejected()
        selected = [row for row in items.values() if row['project'] == data['project']
                    and (state is None or row['state'] == state)
                    and (not only_ready or (row['state'] == 'todo' and ready(row, items)))]
        return sorted(selected, key=lambda row: (row['priority'], row['id']))
    row = lookup(items, data['id'])
    if operation == 'evidence-add':
        row['evidence'].append(text(data['text']))
    elif operation == 'transition':
        target = data['state']
        if target not in ('todo', 'doing', 'done'):
            raise Rejected()
        if ((row['state'], target) not in (('todo', 'doing'), ('doing', 'done')) or not ready(row, items)
                or (target == 'done' and not row['evidence'])):
            raise Rejected('conflict')
        row['state'] = target
    elif operation == 'depend':
        key = lookup(items, data['requires'])['id']
        if row['state'] != 'todo':
            raise Rejected('conflict')
        row['dependencies'] = sorted([*row['dependencies'], key])
        try:
            validate_graph(projects, items)
        except Rejected as exc:
            raise Rejected('conflict') from exc
    else:
        raise Rejected()
    return row


def execute(path, operation, data):
    from contextlib import closing

    if not isinstance(data, dict):
        raise Rejected()
    try:
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS board (id INTEGER PRIMARY KEY, body TEXT NOT NULL)')
            raw = db.execute('SELECT body FROM board WHERE id = 1').fetchone()
            projects, items = load(json.loads(raw[0])) if raw else ({}, {})
            result = apply(operation, data, projects, items)
            if operation not in ('list', 'export'):
                db.execute('INSERT OR REPLACE INTO board VALUES (1, ?)', (json.dumps(snapshot(projects, items)),))
            return result
    except (KeyError, TypeError) as exc:
        raise Rejected() from exc
