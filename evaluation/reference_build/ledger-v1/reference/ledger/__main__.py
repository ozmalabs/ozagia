"""Read a ledger manifest and print its reconciliation."""
import argparse
import json
from pathlib import Path
import sys

from .reconcile import reconcile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    try:
        result = reconcile(json.loads(args.manifest.read_text(encoding='utf-8')))
    except (OSError, ValueError) as exc:
        print(f'Invalid manifest: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
