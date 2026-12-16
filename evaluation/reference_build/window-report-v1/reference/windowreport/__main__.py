"""Read room capacity and reservations, then report peak load."""
import argparse
import json
from pathlib import Path
import sys

from .report import build_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capacity', type=Path)
    parser.add_argument('bookings', type=Path)
    args = parser.parse_args()
    try:
        rooms = json.loads(args.capacity.read_text(encoding='utf-8'))
        with args.bookings.open(encoding='utf-8') as stream:
            report = build_report(rooms, (json.loads(line) for line in stream if line.strip()))
    except (OSError, ValueError) as exc:
        print(f'Invalid input: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(report))
    return 0


if __name__ == '__main__':
    sys.exit(main())
