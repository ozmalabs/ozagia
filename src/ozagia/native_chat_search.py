"""Local-only search across explicitly opened, locked conversation ledgers."""
from .native_chat import row, text


class HistorySearch:
    def __init__(self, owners):
        self.owners = owners
        self.query = ''
        self.selected = None
        self.matches = []
        self.offset = 0
        self.notice = ''

    def view(self):
        if self.selected is not None:
            label, turn = self.matches[self.selected]
            return dict(title=label, show_details=True, rows=[
                row('return', 'Return to matches', 'Inspection only · no messages sent'),
                row('question', 'You', text(turn['question'])),
                row('answer', 'Local model', text(turn['answer'] or 'No answer available'))])
        rows = []
        if self.query:
            for i in range(self.offset, min(len(self.matches), self.offset + 8)):
                label, turn = self.matches[i]
                rows.append(row(f'match:{i}', label, text(turn['question'])))
            if self.offset:
                rows.append(row('previous', 'Previous matches', 'Earlier results'))
            if self.offset + 8 < len(self.matches):
                rows.append(row('next', 'More matches', 'Later results'))
        rows.append(row('close', 'Close search', 'Clears the query and results · no change to model context'))
        title = f'{len(self.matches)} matching turns' if self.query else f'Search {len(self.owners)} local conversations'
        return dict(title=self.notice or title, show_details=True, rows=rows,
                    input=dict(label='Search prompts and answers locally', value=self.query))

    def submit(self, value):
        if self.selected is not None:
            raise ValueError('no search input')
        self.offset = 0
        self.query = self.notice = ''
        self.matches.clear()
        value = value.strip()
        if not value.isprintable() or not 1 <= len(value) <= 128:
            self.notice = 'Enter 1–128 visible characters'
            return self.view()
        needle = value.casefold()
        found = []
        for name, owner in self.owners.items():
            history = owner.history()
            for i in reversed(range(len(history))):
                turn = history[i]
                if any(needle in (turn[k] or '').casefold() for k in ('question', 'answer')):
                    found.append((f"{name} · Turn {i + 1} · {turn['status']}", turn))
        self.matches, self.query = found, value
        return self.view()

    def open(self, key):
        if key not in {r['id'] for r in self.view()['rows']}:
            raise ValueError('expired search result')
        if key in ('return', 'close'):
            return self.back()
        if key.startswith('match:'):
            self.selected = int(key.split(':')[1])
        elif key in ('next', 'previous'):
            self.offset += 8 if key == 'next' else -8
        return self.view()

    def back(self):
        if self.selected is not None:
            prior, self.selected = self.selected, None
            return dict(self.view(), focus=f'match:{prior}')
        self.matches.clear()
        self.query = self.notice = ''
        self.offset = 0
        return None
