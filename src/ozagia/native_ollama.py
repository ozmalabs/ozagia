"""Explicit, read-only inspection of a trusted loopback Ollama service."""
from dataclasses import dataclass
from http.client import HTTPConnection
import json
import re


def _fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('ambiguous response')
    return result


def _models(path):
    client = HTTPConnection('127.0.0.1', 11434, timeout=2)
    try:
        client.request('GET', path)
        with client.getresponse() as response:
            if response.status != 200:
                raise ValueError('service unavailable')
            data = response.read(1048577)
        if len(data) > 1048576:
            raise ValueError('oversize inventory')
        rows = json.loads(data.decode('utf-8'), object_pairs_hook=_fields)['models']
        if type(rows) is not list or len(rows) > 512:
            raise ValueError('unsupported inventory')
        return rows
    finally:
        client.close()


def _size(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError('invalid size')
    return value


def _text(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/+ -]{0,159}', value):
        raise ValueError('invalid inventory field')
    return value


def _inventory(path):
    result = {}
    for row in _models(path):
        name = _text(row['name'])
        if name in result or not re.fullmatch('[0-9a-f]{64}', row['digest']):
            raise ValueError('ambiguous model')
        result[name] = row
    return result


@dataclass(frozen=True)
class Model:
    name: str
    digest: str
    disk: int
    params: str
    quant: str
    memory: int | None
    vram: int | None

    def summary(self):
        load = 'Not loaded' if self.memory is None else f'Loaded · {self.memory / 2**30:.2f} GiB memory'
        return f'{load} · {self.params} · {self.quant} · {self.disk / 2**30:.2f} GiB disk'


def snapshot():
    tags = _inventory('/api/tags')
    running = _inventory('/api/ps')
    if any(name not in tags or tags[name]['digest'] != item['digest'] for name, item in running.items()):
        raise ValueError('inventory changed')
    result = {}
    for name, row in sorted(tags.items()):
        details = row['details']
        live = running.get(name)
        result[name] = Model(name, row['digest'], _size(row['size']),
                             _text(details.get('parameter_size') or 'Unknown'),
                             _text(details.get('quantization_level') or 'Unknown'),
                             _size(live['size']) if live else None,
                             _size(live['size_vram']) if live else None)
    return result


def _row(key, label, detail):
    return dict(id=key, label=label, detail=detail)


class Inventory:
    def __init__(self):
        self.models = snapshot()
        self.selected = self.pin = None
        self.loaded_only = False

    def view(self):
        if self.selected is not None:
            model = self.models[self.selected]
            rows = [_row('return', 'Return to models', model.summary()),
                    _row('digest', 'Model digest', model.digest)]
            if model.memory is not None:
                rows.append(_row('memory', 'Reported residency',
                                 f'Memory {model.memory:,} bytes · VRAM {model.vram:,} bytes'))
            if self.pin is None:
                rows.append(_row('pin', 'Pin for comparison', 'Session only · no routing change'))
            else:
                rows.append(_row('clear', 'Clear comparison', self.pin.name))
                rows.append(_row('compare', 'Compared with ' + self.pin.name,
                                 f'{self.pin.summary()} · disk difference {(model.disk - self.pin.disk) / 2**30:+.2f} GiB'))
            return dict(title=model.name, rows=rows, show_details=True)
        loaded = sum(m.memory is not None for m in self.models.values())
        rows = [_row('refresh', 'Refresh inventory', '127.0.0.1:11434 · read-only · no model requests'),
                _row('filter', 'Show all models' if self.loaded_only else 'Show loaded only',
                     f'{loaded} loaded · {len(self.models)} installed')]
        if self.pin is not None:
            rows.append(_row('clear', 'Clear comparison', self.pin.name))
        for name, model in self.models.items():
            if not self.loaded_only or model.memory is not None:
                rows.append(_row('model:' + name, name, model.summary()))
        return dict(title=f'Local Ollama · {loaded} loaded · {len(self.models)} installed',
                    rows=rows, searchable=True, show_details=True)

    def open(self, key):
        if key not in {r['id'] for r in self.view()['rows']}:
            raise ValueError('expired selection')
        if key == 'return':
            return self.back()
        if key == 'refresh':
            self.models = snapshot()
            self.pin = None
        elif key == 'filter':
            self.loaded_only = not self.loaded_only
        elif key == 'clear':
            self.pin = None
        elif key == 'pin':
            self.pin = self.models[self.selected]
            return self.back()
        elif key.startswith('model:'):
            self.selected = key[6:]
        return self.view()

    def back(self):
        if self.selected is None:
            return None
        previous, self.selected = self.selected, None
        return dict(self.view(), focus='model:' + previous)
