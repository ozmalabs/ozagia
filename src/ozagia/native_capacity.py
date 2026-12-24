"""Iteration budgets in planning points, independent of inference accounting."""
from collections import defaultdict

from .core import access, contracts, project_registry
from .native_projects_comments import append_reviewed
from .project_backlog import _safe
from .project_work_owner import _authorize, _project

KIND = 'project_work.capacity_set'


def _row(key, label, detail):
    return dict(id=key, label=label, detail=detail)


def _data(project, scope, points):
    intent, revision, link, name = scope
    return dict(schema='ozagia.iteration_capacity.v1', project_id=project, intent_id=intent,
                revision_hash=revision, project_link_id=link, iteration=name, points=points)


def _budgets(state, project, groups):
    budgets = {}
    for record in state.records:
        if record.event != 'event.appended' or record.payload['kind'] != KIND:
            continue
        data = record.payload.get('data')
        if not isinstance(data, dict):
            continue
        scope = (record.intent_id, data.get('revision_hash'), data.get('project_link_id'), data.get('iteration'))
        if not all(isinstance(key, str) for key in scope) or scope not in groups:
            continue
        points = data.get('points')
        if (points is None or type(points) is int and 0 <= points <= 99999) and data == _data(project, scope, points):
            budgets[scope] = points
    return budgets


def _plan(owner, state, scope, points):
    intent, revision, link, _ = scope
    if (intent != owner.intent or revision != owner.revision or state.intent(intent).revision_hash != revision
            or _project(owner.owner, owner.project) != owner.registration
            or not any(r.payload['link_id'] == link and r.payload['project_id'] == owner.project
                       for r in state.project_links_for(intent))):
        raise ValueError('Iteration scope changed')
    if points is not None and (type(points) is not int or not 0 <= points <= 99999):
        raise ValueError('Invalid capacity')
    proposal = dict(actor=_authorize(owner.owner, owner.project, owner.worker), journal_cursor=state.cursor,
                    head=state.records[-1].record_hash, data=_data(owner.project, scope, points),
                    access_revision=access.read_registry(owner.owner)['revision'],
                    registry_revision=project_registry.read_registry(owner.owner)['revision'])
    return dict(proposal, approval_token=contracts.content_hash(proposal))


def _summary(cards, budget, partial):
    total = sum(c['estimate'] or 0 for c in cards)
    missing = sum(c['estimate'] is None for c in cards)
    done = sum(c['estimate'] or 0 for c in cards if c['state'] == 'completed')
    if budget is None:
        status = 'No capacity set'
    elif total > budget:
        status = f'Over capacity by at least {total - budget} points'
    elif missing or partial:
        status = 'Remaining capacity unknown'
    else:
        status = f'{budget - total} points remaining'
    return (f'{status} · {total} planned · {done} completed · {missing} unestimated · '
            f'{sum(bool(c["blocked"]) for c in cards)} blocked')


class Capacity:
    def __init__(self, board):
        self.board = board
        self.selected = self.preview = self.edit = None
        self.targets = {}

    def _read(self):
        from .native_projects import _snapshot
        if self.board._demo:
            page, cards, state = _snapshot(self.board._root, self.board._project, 'state', '', None)
        else:
            page, cards, state = self.board._read()
        groups = defaultdict(list)
        for key, card in cards.items():
            if card['iteration']:
                work = state.work[key]
                groups[work.intent_id, work.revision_hash, work.project_link_id, card['iteration']].append(card)
        filtered = not self.board._demo and (self.board._settings.query or self.board._settings.blocked is not None)
        return state, groups, bool(filtered or 'Partial snapshot' in page['title'])

    def view(self):
        state, groups, partial = self._read()
        project = self.board._project
        budgets = _budgets(state, project, groups)
        if self.selected is None:
            self.targets = {contracts.content_hash(list(key)): key for key in groups}
            rows = []
            for key, scope in self.targets.items():
                budget = budgets.get(scope)
                label = f'{scope[3]} · {scope[0]}'
                rows.append(_row(key, label, _summary(groups[scope], budget, partial)))
            if not rows:
                rows.append(_row('leave', 'No iterations', 'Assign an iteration on a task to start planning.'))
            return dict(title='Iteration capacity · ' + ('Partial snapshot' if partial else 'All project tasks'),
                        rows=rows, show_details=True)
        scope = self.selected
        if scope not in groups:
            raise ValueError('Iteration no longer available')
        cards = groups[scope]
        budget = budgets.get(scope)
        current = 'Unset' if budget is None else str(budget)
        title = f'{project} · {scope[0]} · {scope[3]}'
        if self.preview:
            points = self.preview['data']['points']
            detail = (f"{title} · {current} → {points if points is not None else 'Unset'} · {self.preview['actor']}\n"
                      + _summary(cards, points, partial))
            return dict(title='Review capacity', show_details=True, rows=[_row('cancel', 'Cancel', 'Keep previous capacity'),
                        _row('confirm', 'Confirm capacity', detail)])
        if self.edit is not None:
            return dict(title=title, input=dict(label='Capacity in points (0–99999)', value='' if budget is None else current),
                        rows=[_row('cancel', 'Cancel', 'Discard entry')])
        rows = [_row('leave', 'Capacity · ' + current, _summary(cards, budget, partial))]
        if self.board._demo and not partial:
            rows.append(_row('edit', 'Set capacity…', 'Preview the effect on planned points'))
            if budget is not None:
                rows.append(_row('clear', 'Clear capacity', 'Remove the point limit after review'))
        for i, card in enumerate(cards):
            points = 'Unestimated' if card['estimate'] is None else f"{card['estimate']} points"
            rows.append(_row(f'task:{i}', _safe(card['title'])[:400], f"{points} · {card['state']}"))
        return dict(title=title + (' · Partial snapshot' if partial else ''), rows=rows, show_details=True)

    def open(self, key):
        if self.selected is None and key in self.targets:
            self.selected = self.targets[key]
        elif key in ('cancel', 'leave'):
            return self.back()
        elif self.board._demo and self.selected:
            state, groups, partial = self._read()
            if partial or self.selected not in groups:
                raise ValueError('Incomplete scope')
            owner = self.board._acceptance
            if key == 'edit':
                self.edit = state.cursor
            elif key == 'clear':
                self.preview = _plan(owner, state, self.selected, None)
            elif key == 'confirm' and self.preview:
                proposal, self.preview = self.preview, None
                append_reviewed(owner, proposal, KIND, lambda live: _plan(
                    owner, live, self.selected, proposal['data']['points']))
        return self.view()

    def submit(self, value):
        state, groups, partial = self._read()
        if not self.board._demo or partial or self.selected not in groups or self.edit != state.cursor:
            raise ValueError('Stale capacity input')
        if not (1 <= len(value) <= 5 and value.isascii() and value.isdecimal() and str(int(value)) == value):
            return dict(self.view(), title='Enter whole points without leading zeros')
        self.preview = _plan(self.board._acceptance, state, self.selected, int(value))
        self.edit = None
        return self.view()

    def back(self):
        if self.preview or self.edit is not None:
            self.edit = self.preview = None
        elif self.selected:
            self.selected = None
        else:
            return None
        return self.view()
