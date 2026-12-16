"""Transactional inventory and hold lifecycle."""
from contextlib import closing
import json
import sqlite3

LIMIT = 1_000_000_000
FIELDS = {
    'receive': {'op', 'sku', 'qty'}, 'hold': {'op', 'id', 'sku', 'qty'},
    'release': {'op', 'id'}, 'ship': {'op', 'id'},
}


def apply_event(db, event):
    if not isinstance(event, dict) or not isinstance(event.get('op'), str):
        raise ValueError('invalid event')
    operation = event['op']
    if operation not in FIELDS or event.keys() != FIELDS[operation]:
        raise ValueError('invalid operation or fields')
    for field in ('id', 'sku'):
        if field in event and (not isinstance(event[field], str) or not event[field]):
            raise ValueError(f'invalid {field}')
    if 'qty' in event and (type(event['qty']) is not int or not 1 <= event['qty'] <= LIMIT):
        raise ValueError('invalid quantity')

    if operation == 'receive':
        db.execute('INSERT INTO items VALUES (?, ?) ON CONFLICT(sku) DO UPDATE SET stock=stock+excluded.stock',
                   (event['sku'], event['qty']))
    elif operation == 'hold':
        sku, qty = event['sku'], event['qty']
        stock = db.execute('SELECT stock FROM items WHERE sku=?', (sku,)).fetchone()
        reserved = db.execute('SELECT COALESCE(SUM(qty), 0) FROM holds WHERE sku=? AND active', (sku,)).fetchone()[0]
        if stock is None or stock[0] - reserved < qty:
            raise ValueError('insufficient available stock')
        db.execute('INSERT INTO holds VALUES (?, ?, ?, 1)', (event['id'], sku, qty))
    else:
        hold = db.execute('SELECT sku, qty FROM holds WHERE id=? AND active', (event['id'],)).fetchone()
        if hold is None:
            raise ValueError('unknown active hold')
        if operation == 'ship':
            db.execute('UPDATE items SET stock=stock-? WHERE sku=?', (hold[1], hold[0]))
        db.execute('UPDATE holds SET active=0 WHERE id=?', (event['id'],))
    db.execute('INSERT INTO events(body) VALUES (?)', (json.dumps(event),))


def execute(path, command, batch=None):
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN IMMEDIATE' if command == 'apply' else 'BEGIN')
        db.execute(f'CREATE TABLE IF NOT EXISTS items(sku TEXT PRIMARY KEY, stock INTEGER CHECK(stock BETWEEN 0 AND {LIMIT}))')
        db.execute('CREATE TABLE IF NOT EXISTS holds(id TEXT PRIMARY KEY, sku TEXT, qty INTEGER, active INTEGER)')
        db.execute('CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, body TEXT)')
        if command == 'apply':
            if not isinstance(batch, list):
                raise ValueError('expected a batch array')
            for event in batch:
                apply_event(db, event)
            return {'applied': len(batch)}
        if command == 'history':
            return {'events': [dict(json.loads(body), seq=seq) for seq, body in
                               db.execute('SELECT seq, body FROM events ORDER BY seq')]}
        items = db.execute('SELECT sku, stock AS on_hand, stock - (SELECT COALESCE(SUM(qty), 0) FROM holds '
                           'WHERE holds.sku=items.sku AND active) AS available FROM items ORDER BY sku')
        holds = db.execute('SELECT id, sku, qty FROM holds WHERE active ORDER BY id')
        return {'items': list(map(dict, items)), 'holds': list(map(dict, holds))}
