"""Command-line entry point for Stockroom."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from .store import execute


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    commands.add_parser('history')
    commands.add_parser('apply').add_argument('file', type=Path)
    args = parser.parse_args()
    try:
        batch = json.loads(args.file.read_text(encoding='utf-8')) if args.command == 'apply' else None
        result = execute(args.database, args.command, batch)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f'Stockroom: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
