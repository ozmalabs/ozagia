"""Build the optional Linux display host from the wheel sources and a trusted SDK checkout."""
import argparse
from pathlib import Path
import subprocess


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sdk', type=Path, help='trusted local Git checkout of ozma-sdk')
    args = parser.parse_args(argv)
    here = Path(__file__).resolve().parent
    script = here / 'native_build_sources/native_host_build.sh'
    if not script.is_file():
        script = here.parents[1] / 'scripts/native_host_build.sh'
        if not (here.parents[1] / 'pyproject.toml').is_file() or not script.is_file():
            parser.error('the native build sources are missing')
    if not args.sdk.is_dir():
        parser.error('expected a trusted local SDK checkout')
    return subprocess.run(['bash', script, args.sdk.resolve()]).returncode


if __name__ == '__main__':
    raise SystemExit(main())
