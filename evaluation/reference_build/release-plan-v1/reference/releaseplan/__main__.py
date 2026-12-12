"""Command-line entry point for a read-only release preview."""
import argparse
import json
from pathlib import Path

from .planner import make_plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--target', action='append', default=[])
    parser.add_argument('--jobs', type=int, default=2)
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
        batches = make_plan(manifest, args.target, args.jobs)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'error: {exc}\n')
    print(json.dumps({'batches': batches}))


if __name__ == '__main__':
    main()
