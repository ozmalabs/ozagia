"""Launch the signed workspace using the machine's runtime policy."""

import argparse
import os
import stat
import sys
import tomllib
from pathlib import Path

from . import native_verified

_CONFIG = Path('/etc/ozagia/native-runtime.toml')
_ROOT = Path('/')
_OPERATOR = 0
_FIELDS = {'directory': 'OZAGIA_NATIVE_DIR', **{
    option.removeprefix('--runtime-').replace('-', '_'): name
    for option, name in native_verified._TRUST.items()
}}
_FORBIDDEN = ('OZAGIA_NATIVE_', 'OZAGIA_RUNTIME_', 'OZAGIA_MANAGED_', 'LD_',
              'PYTHON', 'QT_', 'QML', 'GLIBC_TUNABLES')


def _check(path, *, owner, directory=False, mode=None):
    info = path.lstat()
    if info.st_uid != owner or info.st_mode & 0o022:
        raise ValueError('unsafe ownership or permissions')
    if mode is not None and stat.S_IMODE(info.st_mode) != mode:
        raise ValueError('incorrect private state permissions')
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError('expected real directory')
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('expected singly linked regular file')
    return info


def _parents(path):
    # Walk from the trusted root down, before inspecting anything below it.
    current = _ROOT
    for part in path.relative_to(_ROOT).parts:
        current /= part
        _check(current, directory=True, owner=_OPERATOR)


def _settings():
    _check(_ROOT, owner=_OPERATOR, directory=True)
    _parents(_CONFIG.parent)
    if _check(_CONFIG, owner=_OPERATOR).st_size > 16384:
        raise ValueError('oversized policy')
    with _CONFIG.open('rb') as stream:
        config = tomllib.load(stream)
    if config.keys() != _FIELDS.keys():
        raise ValueError('unexpected policy fields')
    for field, value in config.items():
        if not isinstance(value, str) or not value.startswith('/') or value.startswith('//'):
            raise ValueError('expected absolute path')
        path = Path(value)
        if not path.name or '..' in path.parts or str(path) != value:
            raise ValueError('expected canonical path')
        if field == 'state':
            # trusted() locks this directory and atomically replaces the floor.
            if path.parent == _ROOT:
                raise ValueError('expected dedicated state directory')
            _parents(path.parent.parent)
            _check(path.parent, directory=True, owner=os.geteuid(), mode=0o700)
            _check(path, owner=os.geteuid(), mode=0o600)
        elif field == 'directory':
            _parents(path)
            for entry in path.iterdir():
                _check(entry, owner=_OPERATOR)
        else:
            _parents(path.parent)
            _check(path, owner=_OPERATOR)
    return {name: config[field] for field, name in _FIELDS.items()}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog='ozagia-managed-workspace', usage='%(prog)s [workspace options]',
        description=__doc__, epilog=f'Policy: {_CONFIG}. Runtime overrides are forbidden.',
    )
    if args in (['--help'], ['-h']):
        parser.print_help()
        return
    if any(name.startswith(_FORBIDDEN) for name in os.environ):
        parser.error('runtime, managed policy and loader environment overrides are forbidden')
    try:
        settings = _settings()
    except (OSError, ValueError, RecursionError):
        parser.error(f'missing or unsafe managed runtime policy or paths: {_CONFIG}')

    # The verified launcher checks CLI overrides. Keep the directory pinned
    # through host construction, which reads it again after preflight.
    try:
        os.environ.update(settings)
        return native_verified.main(args)
    finally:
        for name in settings:
            os.environ.pop(name, None)


if __name__ == '__main__':
    main()
