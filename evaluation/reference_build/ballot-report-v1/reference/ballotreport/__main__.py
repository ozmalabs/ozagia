"""Read ranked ballots and report instant-runoff rounds."""
import argparse
import csv
import json
from pathlib import Path
import sys

from .count import parse_ballots, tally, validate_options


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('options', type=Path)
    parser.add_argument('ballots', type=Path)
    args = parser.parse_args()
    try:
        options = validate_options(json.loads(args.options.read_text(encoding='utf-8')))
        with args.ballots.open(encoding='utf-8', newline='') as stream:
            ballots = parse_ballots(csv.reader(stream, strict=True), options)
    except (OSError, ValueError, csv.Error) as exc:
        print(f'Invalid input: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(tally(options, ballots)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
