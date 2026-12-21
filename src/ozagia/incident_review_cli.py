"""Review a pinned incident criterion. Exit 0 pass, 1 defect, 2 incomplete/error."""
import argparse
import json
import sqlite3
import subprocess
import sys

from ozagia.core import incident_review as audit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--project', choices=sorted(audit.RULES), required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--range')
    group.add_argument('--calibrate', action='store_true')
    group.add_argument('--events', action='store_true', help='read one local failure per JSON line from stdin')
    group.add_argument('--results', action='store_true', help='consume trusted local unittest result events')
    group.add_argument('--signed-events', action='store_true', help='verify signed OzmaDelta failure envelopes')
    parser.add_argument('--subscription', help='host-selected local policy outside the target checkout')
    parser.add_argument('--sdk', help='local repository containing the pinned SDK verifier')
    parser.add_argument('--repair', action='store_true', help='allow a pinned local restoration for --events')
    parser.add_argument('--verify-restoration', action='store_true', help='verify pinned SDK repair in isolated Python environments')
    args = parser.parse_args(argv)
    if args.signed_events != bool(args.subscription and args.sdk) or (not args.signed_events and (args.subscription or args.sdk)):
        parser.error('use --signed-events, --subscription and --sdk together')
    if args.repair and not (args.events or args.results or args.signed_events):
        parser.error('--repair requires --events, --signed-events or --results')
    if args.verify_restoration and (not args.repair or args.project != 'ozma-sdk'):
        parser.error('--verify-restoration requires --repair and --project ozma-sdk')
    try:
        if args.events or args.results or args.signed_events:
            from ozagia.core.failure_events import handle, signed, unittest_event
            from ozagia.core.renewal_review import _unique
            limit = 65536 if args.results else 4096
            while line := sys.stdin.readline(limit + 1):
                if len(line) > limit:
                    raise ValueError('event too large')
                event = json.loads(line, object_pairs_hook=_unique)
                if args.results:
                    if type(event) is not dict or set(event) != {'head', 'id', 'result'}:
                        raise ValueError('invalid result event')
                    event = unittest_event(args.project, event['head'], event['id'], event['result'])
                    if event is None:
                        print('{"status":"no_failure"}', flush=True)
                        continue
                if args.signed_events:
                    result = signed(args.root, args.project, event, args.subscription, args.sdk,
                                    repair=args.repair, verify=args.verify_restoration)
                else:
                    result = handle(args.root, args.project, event, repair=args.repair, verify=args.verify_restoration)
                print(json.dumps(result, sort_keys=True), flush=True)
            return 0
        packet = (audit.calibrate(args.root, args.project) if args.calibrate else
                  audit.review(args.root, args.project, args.range))
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError, audit.git.CodeReviewError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(packet, sort_keys=True, allow_nan=False))
    return {'pass': 0, 'fail': 1, 'hold': 2}[packet['after']['outcome']]


if __name__ == '__main__':
    sys.exit(main())
