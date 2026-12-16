"""Allocate seats or report one student's allocation."""
import argparse
import json
from pathlib import Path
import sys

from .allocation import allocate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog', type=Path)
    parser.add_argument('requests', type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('allocate')
    commands.add_parser('student').add_argument('id')
    args = parser.parse_args()
    try:
        catalog, requests = (json.loads(path.read_text(encoding='utf-8')) for path in (args.catalog, args.requests))
        result = allocate(catalog, requests)
        if args.command == 'student':
            result = next((row for row in result['students'] if row['id'] == args.id), None)
            if result is None:
                raise ValueError('unknown student')
    except (OSError, ValueError) as exc:
        print(f'Enrollment: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
