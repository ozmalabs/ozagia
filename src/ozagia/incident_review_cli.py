"""Review a pinned incident criterion. Exit 0 pass, 1 defect, 2 incomplete/error."""
import argparse
import json
import sys

from ozagia.core import incident_review as audit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--project', choices=sorted(audit.RULES), required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--range')
    group.add_argument('--calibrate', action='store_true')
    args = parser.parse_args(argv)
    try:
        packet = (audit.calibrate(args.root, args.project) if args.calibrate else
                  audit.review(args.root, args.project, args.range))
    except (ValueError, audit.git.CodeReviewError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(packet, sort_keys=True, allow_nan=False))
    return {'pass': 0, 'fail': 1, 'hold': 2}[packet['after']['outcome']]


if __name__ == '__main__':
    sys.exit(main())
