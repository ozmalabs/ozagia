"""Disposable web host projection. Presentation data has the same lifetime as its frame."""
from .native_intent import Frame
from .native_navigation import Workspace, VIEWS, HOME_GROUP
from .native_workspace import Rehearsal, demo_workspace
from . import native_why


class DecisionReview(Rehearsal):
    def back(self):
        if self.review:
            self.review = None
            return dict(self.view(), focus='review')
        return super().back()


class Preview(Workspace):
    def __init__(self, stack):
        factories = demo_workspace(stack).factories
        factories['decisions'] = lambda: DecisionReview(stack)
        factories['performance'] = native_why.demo_controller
        super().__init__({}, 'Demo', factories=factories, demo=True)

    def home(self):
        if self._guarded:
            raise ValueError('Finish or cancel the current action')
        self.pending = None
        previous, self.section = self.section, None
        self.depth = self.page = 0
        self.paging = False
        self.query = ''
        self.sources = tuple(self.factories)
        self.menu = dict(title='Examples', focus=previous, layout='board', rows=[
            dict(id=k, label=VIEWS[k][0], detail=VIEWS[k][1], group=HOME_GROUP[k]) for k in self.sources if k in VIEWS])
        self.menu['rows'].append(dict(id='performance', label='Investigate a slowdown',
                                      detail='Compare a document opening with earlier runs', group='Operate'))
        return self._render(self.menu, search=False)

    def _render(self, data, *, search=True):
        if self.section == 'sessions' and any(r['id'] == 'start' for r in data['rows']):
            data = dict(data, filter_ids=[r['id'] for r in data['rows'] if r['id'] not in ('start', 'disconnect')])
        if self.section == 'decisions' and not data.get('show_details'):
            data = dict(data, rows=[dict(r, label=r['label'].replace('-', ' ')) for r in data['rows']])
        view = super()._render(data, search=search)
        projection = self.project(view)
        view['presentation'] = dict(schema='ozagia.web-view/1', section=self.section or 'examples', **projection)
        identities = {r['id']: r['entity']['id'] for r in self.frame.intent['content'] if r['id'] in self.actions}
        self.frame = Frame(self.instance, self.generation, self.section, view, identities)
        return view

    def project(self, view):
        from .native_decision_presentation import presentation as decision
        from .native_issue_presentation import presentation as issue
        section = self.section
        keys = self.row_keys
        targets = {key: handle for handle, key in keys.items() if key is not None}
        if section is None:
            return dict(kind='examples', tools=targets)
        if section not in self.controllers or 'leave' in targets:
            return dict(kind='unavailable')
        controller = self.controllers[section]
        if section == 'performance':
            page = native_why.presentation(controller)
            if page:
                for k in ('inspect', 'trace'):
                    if k in page:
                        page[k] = targets[page[k]]
                return page
            if 'return' in targets:
                return dict(kind='visit', title=view['title'])
        if section == 'decisions':
            page = decision(self)
            if page:
                return page
        if section == 'delivery':
            page = issue(self)
            if page:
                return page
        if section == 'settings':
            from .native_settings_presentation import presentation
            page = presentation(self)
            if page:
                return page
        kind = 'form' if 'input' in view else 'collection'
        values, commands, choices, facts = {}, [], {}, []
        result = dict(kind=kind, commands=commands, choices=choices, values=values, facts=facts,
                      clear=next((h for h, (a, _) in self.actions.items() if a == 'clear'), None))
        if kind == 'form':
            result.update(cancel=targets.get('cancel'), submit='Review task' if section == 'projects' else 'Review draft')
        elif self.pending or ('confirm' in targets and 'cancel' in targets and len(view['rows']) == 2):
            result.update(kind='confirmation', confirm=targets.get('confirm'), cancel=targets.get('cancel'))
        elif section == 'projects':
            board = controller.board
            if view.get('layout') == 'board':
                result.update(kind='board', title='Launch handbook')
                commands.extend(h for h, key in keys.items() if key and key.startswith('/'))
                _, cards, _ = board._read()
                for key, card in cards.items():
                    if key in targets:
                        values[targets[key]] = card_summary(card, cards)
            elif board._page == 'card' and 'history' in targets:
                cards = board._read()[1]
                card = cards[board._selected]
                result.update(kind='task', title=card['title'], summary=card_summary(card, cards))
                for key, item in cards.items():
                    if 'dependency:' + key in targets:
                        values[targets['dependency:' + key]] = item['title']
                for field, label in [('priority','Priority'), ('assign','Assignee'), ('due','Due date'), ('milestone','Milestone')]:
                    group = [h for h, key in keys.items() if key and key.startswith(field + ':')]
                    if group:
                        choices[label] = group
                commands.extend(h for h, k in keys.items() if k and k.startswith(('dependency:', 'journey:')))
        elif section == 'sessions':
            if 'start' in targets:
                result.update(kind='sessions', title='Agent sessions')
                commands.extend(targets[k] for k in ('start','disconnect') if k in targets)
            elif 'archive' in targets:
                result.update(kind='transcript', title='Session history')
                facts.extend(h for h, k in keys.items() if k and (k == controller.session or ':message:' in k))
        elif section == 'inference' and 'route' in targets and 'catalog' in targets:
            result.update(kind='routing', title='Inference simulator')
            facts.append(targets['route'])
            commands.extend(targets[k] for k in ('task','evidence','revision') if k in targets)
        elif section == 'changes' and 'inbox' in targets:
            result.update(kind='changes', title='Orchard · Changes')
            commands.append(targets['inbox'])
        elif view.get('layout') == 'graph':
            result['kind'] = 'graph'
        return result


def card_summary(card, cards):
    return dict(state=card['state'], blocked=card['blocked'], waiting=card['blocked_by'],
                waiting_titles=[cards[k]['title'] if k in cards else k for k in card['blocked_by']],
                assignee=card['assignee'], priority=card['priority'], due=card['due_date'], milestone=card['milestone'])
