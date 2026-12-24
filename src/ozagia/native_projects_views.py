"""Named board settings for one disposable project."""

from dataclasses import dataclass, replace

GROUPS = ('state', 'assignee', 'priority', 'blocked', 'kind', 'milestone', 'due_date', 'iteration')


def valid_text(value, *, saving):
    return (isinstance(value, str) and value.isprintable() and value == value.strip()
            and int(saving) <= len(value) <= (64 if saving else 256))


@dataclass(frozen=True)
class Settings:
    group: str
    query: str | None
    blocked: bool | None

    def describe(self):
        status = {None: 'All tasks', True: 'Blocked only', False: 'Unblocked only'}
        text = f'Group by {self.group} · {status[self.blocked]}'
        return f'{text} · Text: {self.query}' if self.query else text


class SavedViews:
    limit = 32

    def __init__(self, project, *, preferences=None):
        self.project = project
        self.saved = {}
        self.serial = 0
        self.pending = None
        self.store = None
        if preferences is not None:
            from ozagia.native_projects_preferences import Preferences

            self.store = Preferences(preferences, project)
            self.serial, self.saved = self.store.load(self.limit)

    def _commit(self, serial, saved):
        if self.store:
            self.store.write(serial, saved)
        self.serial, self.saved = serial, saved

    def page(self, current):
        if self.pending:
            result = dict(show_details=True, rows=[dict(id='cancel', label='Cancel', detail='Keep current views')])
            if self.pending in self.saved:
                name, settings = self.saved[self.pending]
                result['title'] = f'Delete saved view · {self.project}'
                result['rows'].append(dict(id='confirm', label=f'Delete {name}', detail=settings.describe()))
            elif self.pending == 'save':
                result.update(title=current.describe(), input=dict(label='View name', value=''))
            else:
                result.update(title='Filter tasks', input=dict(label='Title or description', value=current.query or ''))
            return result

        rows = [
            dict(id='query', label='Filter by text…', detail='Match task title or description'),
            dict(id='blocked', label='Blocked only', detail='Recorded blocker or unfinished dependency'),
            dict(id='unblocked', label='Unblocked only', detail='No blocker or unfinished dependency'),
            dict(id='all', label='All blocker statuses', detail='Keep the text filter'),
            dict(id='clear', label='Clear filters', detail='Keep grouping'),
            dict(id='save', label='Save current view…', detail=current.describe()),
        ]
        for key, (name, settings) in self.saved.items():
            rows.append(dict(id=f'restore:{key}', label=f'Restore {name}', detail=settings.describe()))
            rows.append(dict(id=f'delete:{key}', label=f'Delete {name}…', detail='Review before deleting'))
        return dict(title=f'Saved views · {self.project} · {len(self.saved)}/{self.limit} · {current.describe()}',
                    rows=rows, show_details=True)

    def open(self, key, current):
        """Handle a displayed action. Return settings only when returning to the board."""
        if key in ('query', 'save'):
            self.pending = key
        elif key == 'cancel':
            self.pending = None
        elif key == 'confirm':
            saved = self.saved.copy()
            del saved[self.pending]
            self._commit(self.serial, saved)
            self.pending = None
        elif key.startswith('delete:'):
            self.pending = key.split(':')[1]
        elif key.startswith('restore:'):
            return self.saved[key.split(':')[1]][1]
        elif key == 'clear':
            return replace(current, query='', blocked=None)
        else:
            return replace(current, blocked={'blocked': True, 'unblocked': False, 'all': None}[key])

    def submit(self, value, current):
        saving = self.pending == 'save'
        maximum = 64 if saving else 256
        if not valid_text(value, saving=saving):
            return f'Use {int(saving)}–{maximum} printable characters without outer spaces'
        if saving:
            if any(name.casefold() == value.casefold() for name, _ in self.saved.values()):
                return 'View name already exists; choose another name'
            if len(self.saved) >= self.limit:
                return 'Saved views full; cancel and delete a view first'
            serial = self.serial + 1
            self._commit(serial, {**self.saved, str(serial): (value, current)})
        self.pending = None
        return current if saving else replace(current, query=value)
