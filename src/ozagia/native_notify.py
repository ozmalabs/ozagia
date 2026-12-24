"""Opt-in local notification delivery, independent of the native UI."""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

from ozagia.native_notifications import _notices, controller
from ozagia.native_notifications_preferences import CATEGORIES, LIMIT, _read, _replace
from ozagia.native_projects_preferences import _locked


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _encode(scope, position, seen, head, serial, settings):
    doc = dict(version=1, scope=scope, position=position, seen=seen,
               head=head, serial=serial, settings=settings)
    doc['checksum'] = _digest(json.dumps(doc).encode())
    return json.dumps(doc).encode()


def _resume(raw, prefs, state):
    if raw is None:
        return 0
    doc = json.loads(raw)
    position, seen, serial = doc['position'], doc['seen'], doc['serial']
    if (type(position) is not int or type(seen) is not int
            or not 0 <= position <= seen <= state.cursor
            or type(serial) is not int or not 0 <= serial <= prefs.serial):
        raise ValueError('Invalid delivery position')
    head = state.records[seen - 1].record_hash if seen else None
    settings = doc['settings']
    if (not re.fullmatch('[0-9a-f]{64}', settings)
            or (serial == prefs.serial and settings != _digest(prefs.original or b''))
            or raw != _encode(prefs.scope, position, seen, head, serial, settings)):
        raise ValueError('Delivery source changed')
    return position


def _poll(inbox, name, limit, previous):
    prefs = inbox.preferences
    state = inbox._snapshot()
    # Recheck the subscription snapshot and serialize competing consumers
    # through the flush and durable checkpoint.
    with _locked(prefs.path) as (directory, identity):
        prefs._check_location()
        if identity != prefs.identity or _read(directory, prefs.name) != prefs.original:
            raise ValueError('Preferences changed during poll')
        raw = _read(directory, name)
        if previous is not None and raw != previous:
            raise ValueError('Delivery cursor changed')
        position = _resume(raw, prefs, state)
        lines = []
        for category, record, _, _ in _notices(state, inbox.project):
            if record.seq <= position or category in inbox.muted:
                continue
            if len(lines) == limit:
                position = record.seq - 1
                break
            lines.append(json.dumps(dict(category=category, label=CATEGORIES[category],
                                         sequence=record.seq)) + '\n')
        else:
            position = state.cursor
        data = _encode(prefs.scope, position, inbox.cursor, inbox.head, prefs.serial,
                       _digest(prefs.original or b''))
        if lines:
            sys.stdout.writelines(lines)
            sys.stdout.flush()
        if data != raw:
            _replace(directory, name, data)
        return data


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('Invalid arguments')


def main(argv=None):
    parser = _Parser(prog='ozagia-notify', description=__doc__, allow_abbrev=False)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--project', required=True)
    parser.add_argument('--notification-preferences', type=Path, required=True, metavar='DIR')
    parser.add_argument('--polls', type=int, default=1, help='1 to 1440 (default: 1)')
    parser.add_argument('--interval', type=int, default=30, help='seconds between polls (1 to 3600)')
    parser.add_argument('--limit', type=int, default=LIMIT, help=f'lines per poll (1 to {LIMIT})')
    try:
        args = parser.parse_args(argv)
        if not (1 <= args.polls <= 1440 and 1 <= args.interval <= 3600 and 1 <= args.limit <= LIMIT):
            return 2
    except ValueError:
        return 2
    try:
        inbox = controller(args.root, args.project, preferences=args.notification_preferences)
        # Keep the filename stable across repository/state remaps so a new
        # registration cannot silently start a fresh stream for the same ID.
        key = _digest(json.dumps([str(inbox.root), inbox.project]).encode())
        name = f'delivery-{key}.json'
        previous = None
        for index in range(args.polls):
            if index:
                time.sleep(args.interval)
                prefs = inbox.preferences
                identity = prefs.identity
                inbox.muted, inbox.read = prefs.load()
                if identity != prefs.identity:
                    raise ValueError('Directory replaced')
            previous = _poll(inbox, name, args.limit, previous)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, LookupError, TypeError, OverflowError):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
