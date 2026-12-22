"""Import or verify an offline Studio graph distribution. Never fetch at build time."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

DEST = Path(__file__).resolve().parents[1] / 'web/vendor/studio-graph'
PIN = DEST / 'studio.json'


def hashes(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.iterdir()) if p.is_file() and p.name != PIN.name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--studio', type=Path, help='Studio checkout with a fresh graph build')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--update', action='store_true')
    args = parser.parse_args()
    if args.update and not args.studio:
        parser.error('--update requires --studio')
    if args.studio:
        source = args.studio / 'graph/dist'
        files = hashes(source)
        if not {'index.js', 'index.d.ts'} <= files.keys() or any(
                not name.endswith(('.js', '.d.ts')) for name in files):
            parser.error('incomplete or unexpected Studio build')
        if args.update:
            def git(*command):
                return subprocess.check_output(['git', *command], cwd=args.studio, text=True).strip()
            if git('status', '--porcelain', '--', 'graph'):
                parser.error('commit Studio graph changes before importing')
            DEST.mkdir(parents=True, exist_ok=True)
            for name in hashes(DEST).keys() - files.keys():
                if name.endswith(('.js', '.d.ts')):
                    (DEST / name).unlink()
            for name in files:
                (DEST / name).write_bytes((source / name).read_bytes())
            pin = {'repository': 'https://github.com/ozmalabs/ozmastudio',
                   'commit': git('rev-parse', 'HEAD'), 'files': files}
            PIN.write_text(json.dumps(pin, indent=2) + '\n')
    pin = json.loads(PIN.read_text())
    if hashes(DEST) != pin['files'] or (args.studio and files != pin['files']):
        raise SystemExit('Studio distribution mismatch; rebuild and review before updating')
    print(f"Verified {len(pin['files'])} Studio files at {pin['commit']}")


if __name__ == '__main__':
    main()
