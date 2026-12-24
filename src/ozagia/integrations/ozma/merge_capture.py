"""A durable, create-only link from a reviewed plan to its passing premerge capture."""

import json
import os
from pathlib import Path
import re
import tempfile

from ozagia.core.consumer_intake import load, parse
from ozagia.core.work_generation import digest
from ozagia.integrations.github_ci import reconcile
from .local_authority import require


def retained(plan, pin, folder, guard, *, save=None):
    guard()
    require(digest(plan) == pin and re.fullmatch('[a-f0-9]{64}', pin))
    identity = folder.lstat()

    def check():
        guard()
        require(folder.resolve(strict=True) == folder and os.path.samestat(identity, folder.lstat())
                and identity.st_uid == os.geteuid() and not folder.stat().st_mode & 0o077)

    check()
    path = folder / (pin + '-premerge.json')
    raw = load(path)
    if save is None and raw is None:
        return None
    if save is not None:
        require(save['ready_for_review'] is True and save['plan_digest'] == pin
                and save['revision'] == plan['revision'] and save['passed'] is True)
        checksum = save['capture_digest']
    else:
        checksum = parse(raw)['capture']
    require(re.fullmatch('[a-f0-9]{64}', checksum))
    expected = json.dumps(dict(plan=pin, capture=checksum), sort_keys=True).encode()
    require(raw is None or raw == expected)
    files = tuple(folder / (checksum + '-' + name + '.json') for name in ('run', 'jobs'))
    data = [load(f) for f in files]
    require(all(data))
    result = reconcile(plan, *[parse(blob) for blob in data])
    require(result['passed'] is True and result['capture_digest'] == checksum)
    check()
    if raw is None:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            pending = Path(tmp) / 'capture'
            with pending.open('xb') as stream:
                stream.write(expected)
                stream.flush()
                os.fsync(stream.fileno())
            check()
            os.link(pending, path)
        fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    check()
    require(load(path) == expected and data == [load(f) for f in files])
    return (*files, checksum)
