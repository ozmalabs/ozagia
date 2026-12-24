"""Run only a disposable workspace over an anonymous subprocess pipe for browser tests."""
from contextlib import ExitStack
import json
import os
import sys

from ozagia.native_workspace import demo_workspace


def main():
    if os.environ.get('OZAGIA_STATE_DIR') or sys.stdin.isatty():
        raise SystemExit('requires a pipe and isolated demo state')
    with ExitStack() as stack:
        shell = demo_workspace(stack, process_worker=True)
        while True:
            frame = shell.frame
            record = dict(application=frame.application, intent=frame.intent, view=shell.current)
            if 'decisions' in shell.controllers:
                store = shell.controllers['decisions'].store.materialize()
                record['effects'] = dict(decisions=len(store.decisions), attempts=len(store.attempts))
            print(json.dumps(record), flush=True)
            line = sys.stdin.buffer.readline(16385)
            if not line:
                return
            if len(line) > 16384 or not line.endswith(b'\n'):
                raise SystemExit('invalid test event')
            try:
                shell.interact(json.loads(line))
            except ValueError:
                # Signal rejection without exposing any controller exception text.
                print(json.dumps({'rejected': True}), flush=True)


if __name__ == '__main__':
    main()
