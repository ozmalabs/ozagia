"""Device gauges with explicit units and optional source averaging windows."""
from decimal import Decimal
import re

from .ozmaspan import identifier, validate
from .ozmaspan_hardware import number

SCHEMA = 'org.ozma.span.resource/1'
FIELDS = {'schema', 'observation', 'device', 'metric', 'value', 'unit', 'window_ns'}
UNITS = {'gpu.busy': '%', 'gpu.memory_busy': '%', 'cpu.busy': '%', 'power.draw': 'W',
         'temperature': 'Cel', 'memory.available': 'By'}


def resource(raw):
    if type(raw) is not dict or set(raw) != FIELDS or raw['schema'] != SCHEMA:
        raise ValueError('Invalid resource observation shape')
    event = validate(raw['observation'])
    if (event['purpose'], event['basis'], event['phase']) != ('observation', 'observed', 'completed'):
        raise ValueError('Expected an observed gauge reading')
    identifier(raw['device'])
    metric, unit, value = identifier(raw['metric']), raw['unit'], raw['value']
    if metric not in UNITS or unit != UNITS[metric]:
        raise ValueError('Invalid metric or unit')
    if type(value) is not str or not re.fullmatch(r'-?(?:0|[1-9][0-9]{0,19})(?:\.[0-9]{1,9})?', value):
        raise ValueError('Invalid decimal reading')
    reading = Decimal(value)
    if reading < (Decimal('-273.15') if unit == 'Cel' else 0) or (unit == '%' and reading > 100):
        raise ValueError('Outside gauge range')
    if unit == 'By':
        number(value)
    if raw['window_ns'] is not None and not number(raw['window_ns']):
        raise ValueError('Expected positive averaging window')
    return dict(raw, observation=event)
