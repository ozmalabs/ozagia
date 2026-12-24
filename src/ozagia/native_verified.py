"""Launch the workspace with mandatory signed runtime verification."""

import argparse
import os
import sys
from pathlib import Path


_TRUST = {
    '--runtime-manifest': 'OZAGIA_RUNTIME_MANIFEST',
    '--runtime-public-key': 'OZAGIA_RUNTIME_PUBLIC_KEY',
    '--runtime-signature': 'OZAGIA_RUNTIME_SIGNATURE',
    '--runtime-state': 'OZAGIA_RUNTIME_STATE',
}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog='ozagia-verified-workspace', usage='%(prog)s [workspace options]',
        description=__doc__, allow_abbrev=False,
        epilog='Set absolute paths for OZAGIA_NATIVE_DIR and ' + ', '.join(_TRUST.values())
        + '. See ozagia-workspace --help for workspace options. Runtime flags are forbidden.',
    )
    if args in (['--help'], ['-h']):
        parser.print_help()
        return

    # The downstream parser accepts unique long-option prefixes and last value wins.
    # Reserve the entire runtime namespace, including abbreviations and --flag=value.
    for arg in args:
        option = arg.partition('=')[0]
        if option.startswith('--') and (option.startswith('--runtime') or '--runtime'.startswith(option)):
            parser.error('runtime overrides and option terminators are forbidden')

    paths = {}
    for name in ('OZAGIA_NATIVE_DIR', *_TRUST.values()):
        path = Path(os.environ.get(name, ''))
        if not path.is_absolute() or '..' in path.parts:
            parser.error(f'{name} must be an absolute path without parent traversal')
        paths[name] = path

    from . import native_workspace

    # Let the workspace perform its single preflight before constructing any UI.
    signed = [f'{option}={paths[name]}' for option, name in _TRUST.items()]
    return native_workspace.main([*signed, *args])


if __name__ == '__main__':
    main()
