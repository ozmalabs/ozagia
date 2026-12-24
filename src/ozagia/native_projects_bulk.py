"""Bounded priority changes for the disposable Projects controller."""

from ozagia import project_work_owner as owner


class BulkPriority:
    def __init__(self, root, project, editor, read):
        self.root, self.project, self.editor, self.read = root, project, editor, read
        _, cards, state = read()
        self.cursor = state.cursor
        self.cards = {k: c for k, c in cards.items() if c['state'] != 'completed'}
        self.selected = []
        self.plan = []
        self.result = None

    def view(self, row):
        if self.result is not None:
            title, outcomes = self.result
            rows = [row('board', 'Return to board', 'Inspect task history for recorded changes')]
            for key, status, current in outcomes:
                rows.append(row(f'result:{key}', f'{key} · {status}', f'Priority: {current}'))
        elif self.plan:
            title = f'Review priority · {self.project} · cursor {self.cursor}'
            rows = [row('cancel', 'Cancel', 'Discard all changes')]
            for p in self.plan:
                key = p['work_id']
                before = self.cards[key]['priority'] or 'unset'
                rows.append(row(f'change:{key}', f"{key}: {before} → {p['value']}",
                                f"{self.cards[key]['title']} · {p['intent_id']} · {p['revision_hash']}"))
            rows.append(row('confirm', f'Confirm {len(self.plan)} changes as {self.editor[1]}',
                            'Applied in order. If one fails, earlier changes remain.'))
        else:
            title = f'Bulk priority · {len(self.selected)}/5 selected · Choose at least two'
            rows = [row('cancel', 'Cancel', 'Discard selection')]
            for key, card in self.cards.items():
                picked = key in self.selected
                if picked or len(self.selected) < 5:
                    rows.append(row(f'toggle:{key}', f"{'[x]' if picked else '[ ]'} {card['title']}",
                                    f"{key} · Priority: {card['priority'] or 'unset'}"))
            if len(self.selected) >= 2:
                used = {self.cards[k]['priority'] for k in self.selected}
                if used >= {'urgent', 'high', 'normal', 'low'}:
                    title += ' · All priorities in use; deselect a task to offer a new priority'
                for target in ('urgent', 'high', 'normal', 'low'):
                    if target not in used:
                        rows.append(row(f'priority:{target}', f'Preview priority: {target}',
                                        'Only priorities that change every selected task are offered'))
        return dict(title=title, rows=rows, show_details=True)

    def open(self, action):
        if action.startswith('toggle:'):
            key = action.split(':', 1)[1]
            if key in self.selected:
                self.selected.remove(key)
            else:
                self.selected.append(key)
        elif action.startswith('priority:'):
            self._check_selection()
            target = action.split(':', 1)[1]
            self.plan = [self._preview(key, target, self.cursor) for key in self.selected]
        elif action == 'confirm':
            self._apply()

    def _check_selection(self):
        _, cards, state = self.read()
        if state.cursor != self.cursor or any(cards.get(k) != self.cards[k] for k in self.selected):
            raise ValueError('Stale selection; return to the board and select again')

    def _preview(self, key, target, cursor):
        card = self.cards[key]
        p = owner.preview_project_work_change(
            self.root, project_id=self.project, principal=self.editor, intent_id=card['intent_id'],
            work_id=key, operation='set_priority', value=target,
        )
        if p['journal_cursor'] != cursor or p['revision_hash'] != card['revision_hash']:
            raise ValueError('Stale priority preview')
        return p

    def _apply(self):
        status = dict.fromkeys(self.selected, 'Not attempted')
        cursor = self.cursor
        try:
            self._check_selection()
            for reviewed in self.plan:
                key = reviewed['work_id']
                # Each successful owner append advances the cursor exactly once.
                # Renew the token only for that advance and identical reviewed fields.
                p = self._preview(key, reviewed['value'], cursor)
                token = p['approval_token']
                if p != dict(reviewed, journal_cursor=cursor, approval_token=token):
                    raise ValueError('Changed proposal')
                status[key] = 'Write unconfirmed'
                receipt = owner.approve_project_work_change(
                    self.root, project_id=self.project, principal=self.editor, preview=p,
                    approval_token=token, idempotency_key=f'demo-{token}',
                )
                cursor += 1
                if receipt['duplicate'] or receipt['seq'] != cursor:
                    raise ValueError('Unexpected owner receipt')
                status[key] = 'Recorded'
        except Exception as exc:
            # Even an unexpected owner failure can follow a committed append.
            count = list(status.values()).count('Recorded')
            title = f'Stopped · {count}/{len(status)} confirmed · stale or rejected change ({type(exc).__name__})'
        else:
            title = 'Priority changes recorded'

        try:
            _, cards, state = self.read()
            if state.cursor != cursor or any(cards[k]['priority'] != self.plan[0]['value']
                                              for k in self.selected if status[k] == 'Recorded'):
                title += ' · Journal changed; check current values'
        except Exception:
            cards = {}
            title += ' · Readback unavailable'
        outcomes = [(k, status[k], (cards[k]['priority'] or 'unset') if k in cards else 'unavailable')
                    for k in self.selected]
        self.result = title, outcomes
