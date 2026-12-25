"""Host-independent navigation for local intent views. No owner dispatch here."""
from __future__ import annotations

from collections.abc import Callable
from hashlib import sha256
import json
from secrets import token_hex
from typing import Protocol

from .native_intent import Frame


class Controller(Protocol):
    def view(self) -> dict: ...
    def open(self, row_id: str) -> dict: ...
    def back(self) -> dict | None: ...


VIEWS = {
    'decisions': ('Needs you', 'Inspect decisions and their evidence'),
    'projects': ('Projects', 'Plan work, priorities and dependencies'),
    'sessions': ('Sessions', 'Inspect agent activity and history'),
    'code': ('Code', 'Explore symbols, references and impact'),
    'changes': ('Changes', 'Browse generations and review changes'),
    'inference': ('Inference', 'Inspect deployments, policies and usage'),
    'settings': ('Settings', 'Inspect effective values, sources and restart requirements'),
    'delivery': ('Linked delivery', 'Follow issue 42 from investigation to a verified Pack'),
    'registry': ('Switch project', 'Choose another active registration'),
}
PAGE = 6
MAX_FRAME_ROWS = 96
HOME_GROUP = {'decisions': 'Plan', 'projects': 'Plan', 'delivery': 'Plan', 'sessions': 'Develop', 'code': 'Develop',
              'changes': 'Develop', 'inference': 'Operate', 'settings': 'Operate', 'registry': 'Operate'}


class Inspection:
    """Simple two-level read path, with a fresh scoped read on selection and return."""

    def __init__(self, source):
        self.source = source
        self.selected = None

    def view(self):
        data = self.source()
        if self.selected is None:
            return data
        matches = [row for row in data['rows'] if row['id'] == self.selected]
        if len(matches) != 1:
            self.selected = None
            return data
        return dict(title=data['title'], rows=matches, show_details=True)

    def open(self, row_id):
        if self.selected is not None:
            return self.back()
        self.selected = row_id
        return self.view()

    def back(self):
        if self.selected is None:
            return None
        previous, self.selected = self.selected, None
        return dict(self.view(), focus=previous)


class Workspace:
    """Route one active surface. Bind native handles to one instance and one render."""

    def __init__(self, sources, scope, *, factories: dict[str, Callable[[], Controller]] | None = None,
                 demo=False, guard=None, switch=None):
        self.factories = dict(factories or {})
        for name, source in sources.items():
            self.factories[name] = lambda source=source: Inspection(source)
        self.sources = tuple(name for name in VIEWS if name in self.factories)
        self.scope, self.demo = scope, demo
        self.guard, self.switch = guard, switch
        self.section = None
        self.controllers = {}
        self.instance = token_hex(8)
        self.generation = 0
        self.actions = {}
        self._guarded = False
        self.pending = None
        self.home()

    def _status(self, view):
        if self.demo:
            view['rehearsal'] = True

    def _monitor_allowed(self):
        return not self.demo and self.section in ('code', 'projects', 'sessions')

    def _render(self, data, *, search=True):
        self.generation += 1
        self.actions.clear()
        self.row_keys = {}
        rows = data['rows']
        ids = [r['id'] for r in rows]
        if not all(isinstance(i, str) and i.strip() for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('ambiguous identity')
        # Decisions returns a collection directly from inspection, review or receipt.
        # All its intermediate screens are detail views, regardless of click count.
        queue = self.section == 'decisions' and search and not data.get('show_details') and 'input' not in data
        if queue:
            self.depth = 0
        # A review must remain intact; filtering only applies to browse screens.
        guarded = ('input' in data or self.pending is not None or
                   (self.demo and data.get('show_details') and 'cancel' in ids
                    and any(key in ids for key in ('confirm', 'approve', 'create'))))
        searchable = search and not guarded and (
            data.get('searchable') is True or (not data.get('show_details') and not self.depth))
        commands = []
        if 'filter_ids' in data and searchable:
            records = set(data['filter_ids'])
            commands = [r for r in rows if r['id'] not in records]
            rows = [r for r in rows if r['id'] in records]
        if searchable and self.query:
            rows = [r for r in rows if self.query.casefold() in r['label'].casefold()]
        # Keep the resolver's subject set bounded, including on large registries.
        # The host can subpage, but explicit reviews must never be split.
        size = MAX_FRAME_ROWS if self.section is None or data.get('layout') == 'board' or data.get('show_details') else PAGE
        size -= len(commands)
        if size <= 0 or (len(rows) > size and guarded):
            raise ValueError('review exceeds host capacity')
        focus = data.get('focus')
        if queue and focus and rows and not any(r['id'] == focus for r in rows):
            focus = rows[0]['id']
        if focus and not self.paging:
            for index, row in enumerate(rows):
                if row['id'] == focus:
                    self.page = index // size
                    break
        self.paging = False
        last = max(0, (len(rows) - 1) // size)
        self.page = min(self.page, last)
        title = f"{self.scope} · {data['title']}"
        if last:
            title += f' · {self.page + 1}/{last + 1}'
        view = dict(title=title, rows=[])
        if data.get('watching') is True:
            if not self._monitor_allowed() or 'input' in data or self.pending or searchable:
                raise ValueError('invalid timeline monitor')
            view['watching'] = True
        self._status(view)
        if self.section is None:
            view['show_details'] = True
        if searchable:
            view['search'] = self.query
        if 'input' in data:
            control = data['input']
            # The local code explorer accepts in-memory symbol queries only.
            if ((not self.demo and self.section != 'code') or self.pending is not None or not isinstance(control, dict)
                    or set(control) != {'label', 'value'} or not all(isinstance(s, str) for s in control.values())
                    or not control['label'].strip() or any(len(s) > 1024 for s in control.values())
                    or any(c in s for s in control.values() for c in '\0\r\n')):
                raise ValueError('invalid draft or unqualified input surface')
            view['input'] = dict(control)
        for field in ('layout', 'show_details'):
            if field in data:
                view[field] = data[field]

        def add(row, action, key):
            handle = f'{self.instance}v{self.generation}r{len(view["rows"])}'
            self.actions[handle] = action, key
            if 'id' in row:
                self.row_keys[handle] = row['id']
            projected = dict(id=handle, label=row['label'], detail=row.get('detail', ''))
            if 'group' in row:
                projected['group'] = row['group']
            if action in ('open', 'review') and (key['id'] if action == 'review' else key) == focus:
                view['focus'] = handle
            view['rows'].append(projected)

        visible = rows[self.page * size:(self.page + 1) * size] + commands
        handles = {row['id']: f'{self.instance}v{self.generation}r{i}' for i, row in enumerate(visible)}
        for row in visible:
            if row['id'] in data.get('reviews', {}):
                if not self.demo:
                    raise ValueError('review requires a rehearsal')
                add(row, 'review', dict(row, review=data['reviews'][row['id']]))
            else:
                add(row, 'open', row['id'])
            if data.get('layout') == 'graph' and 'level' in row:
                view['rows'][-1].update(level=row['level'], links=[handles[k] for k in row['links'] if k in handles])
        if self.page:
            add(dict(label='Previous page'), 'page', -1)
        if self.page < last:
            add(dict(label='Next page'), 'page', 1)
        if not rows and (not commands or self.query):
            if not commands:
                view.pop('layout', None)
            empty = dict(label='Clear filter' if self.query and searchable else 'No items · Return')
            if commands:
                empty['group'] = 'View'
            add(empty, 'clear' if self.query and searchable else 'back', None)
            if queue and focus:
                view['focus'] = view['rows'][-1]['id']
        self._guarded = guarded
        self.current = view
        # Keep entity references stable across local filtering and reorder. Never
        # put an owner ID, project name or query in the generic intent document.
        identities = {}
        for handle, (action, key) in self.actions.items():
            if action == 'review':
                key = key['id']
            identity = [self.instance, self.scope, self.section, action, key]
            identities[handle] = sha256(json.dumps(identity).encode()).hexdigest()
        self.frame = Frame(self.instance, self.generation, self.section, view, identities)
        return view

    def home(self):
        if self._guarded:
            raise ValueError('finish or cancel the active draft or review')
        self.pending = None
        previous, self.section = self.section, None
        self.depth = self.page = 0
        self.paging = False
        self.query = ''
        self.menu = dict(title='Ozagia', focus=previous, layout='board', rows=[
            dict(id=k, label=VIEWS[k][0], detail=VIEWS[k][1], group=HOME_GROUP[k]) for k in self.sources])
        return self._render(self.menu)

    def _check(self):
        if self.guard and self.section != 'registry':
            self.guard()

    def _unavailable(self):
        # Never keep a stale row, confirmation, query or raw exception visible.
        discarded = self.controllers.pop(self.section, None)
        if self.section == 'changes' and self.demo and hasattr(discarded, 'close'):
            discarded.close()
        self.pending = None
        self.depth = self.page = 0
        self.query = ''
        return self._render(dict(title='Snapshot unavailable', rows=[
            dict(id='leave', label='Snapshot unavailable', detail='Check access and reopen this section.')]),
            search=False)

    def browse(self, section):
        if self._guarded:
            raise ValueError('finish or cancel the active draft or review')
        if section not in self.sources:
            raise ValueError('unavailable section')
        self.section, self.pending = section, None
        self.depth = self.page = 0
        self.query = ''
        try:
            self._check()
            if section not in self.controllers:
                self.controllers[section] = self.factories[section]()
            return self._render(self.controllers[section].view())
        except Exception:
            return self._unavailable()

    def search(self, query):
        return self.interact(self.frame.interaction('filter', query))

    def submit(self, value):
        return self.interact(self.frame.interaction('draft', value))

    def tick(self):
        if not self.current.get('watching') or not self._monitor_allowed():
            return None
        try:
            self._check()
            data = self.controllers[self.section].tick()
            return self._render(data) if data is not None else None
        except Exception:
            return self._unavailable()

    def interact(self, event):
        slot, value = self.frame.check(event)
        if slot == 'selection':
            return self._open(value)
        if slot == 'back':
            return self._back()
        if slot == 'draft':
            self.actions.clear()
            try:
                self._check()
                return self._render(self.controllers[self.section].submit(value))
            except Exception:
                return self._unavailable()
        return self._search(value)

    def _search(self, query):
        self.query = query.strip()
        self.page = 0
        try:
            if self.section is not None:
                self._check()
                return self._render(self.controllers[self.section].view())
            return self._render(self.menu)
        except Exception:
            return self._unavailable()

    def open(self, handle):
        return self.interact(self.frame.interaction('selection', handle))

    def _open(self, handle):
        if handle not in self.actions:
            raise ValueError('expired selection')
        action, key = self.actions[handle]
        self.actions.clear()
        if action == 'back':
            return self.back()
        if action == 'clear':
            return self.search('')
        if self.section is None and action == 'open':
            return self.browse(key)
        if self.section is not None and self.section not in self.controllers:
            return self.home()
        try:
            if self.section is not None:
                self._check()
            if action == 'page':
                self.page += key
                self.paging = True
                return self._render(self.controllers[self.section].view() if self.section else self.menu)
            if action == 'review':
                self.pending = key
                return self._render(dict(title='Review · ' + key['label'], show_details=True, rows=[
                    dict(id='cancel', label='Cancel', detail=key['review']),
                    dict(id='confirm', label='Confirm · ' + key['label'], detail=key['detail']),
                ]), search=False)
            if self.pending is not None:
                if key == 'cancel':
                    return self.back()
                expected, self.pending = self.pending, None
                live = self.controllers[self.section].view()
                matches = [dict(r, review=live.get('reviews', {}).get(r['id']))
                           for r in live['rows'] if r['id'] == expected['id']]
                if key != 'confirm' or matches != [expected]:
                    raise ValueError('stale review')
                key = expected['id']
            if self.section == 'registry' and self.switch:
                self.scope = self.switch(key)
                self.controllers.clear()
                return self.home()
            self.page = 0
            self.depth += 1
            return self._render(self.controllers[self.section].open(key))
        except Exception:
            return self._unavailable()

    def back(self):
        return self.interact(self.frame.interaction('back', True))

    def _back(self):
        self.actions.clear()
        if self.section not in self.controllers:
            return self.home()
        try:
            self._check()
            if self.pending is not None:
                expected, self.pending = self.pending, None
                return self._render(dict(self.controllers[self.section].view(), focus=expected['id']))
            data = self.controllers[self.section].back()
            if data is None:
                # The active controller accepted an explicit Back from its root.
                self._guarded = False
                return self.home()
            self.depth = max(0, self.depth - 1)
            self.page = 0
            return self._render(data)
        except Exception:
            return self._unavailable()
