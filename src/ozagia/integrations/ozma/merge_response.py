"""Retain a coordinator's successful GitHub merge response without issuing writes to GitHub."""
import argparse
import os
from pathlib import Path
import re
import sys
import tempfile

from ozagia.core.consumer_intake import load, parse
from ozagia.core.project_backup import _publish_no_replace
from .local_authority import require
from .merge_capture import retained
from .supervised_ci import hosted


def publish(path, pin, controls, raw, *, checkpoint=None, expected_tree=None, expected_capture=None):
    path = Path(path).absolute()
    folder = path.parent
    controls = Path(controls).absolute()
    require(len(raw) <= 4096 and re.fullmatch('[a-f0-9]{64}', pin))
    response = parse(raw)
    require(isinstance(response, dict) and response.get('merged') is True
            and set(response) <= {'merged', 'message', 'sha'}
            and isinstance(response.get('sha'), str) and re.fullmatch('[a-f0-9]{40}', response['sha']))
    identities = {d:d.lstat() for d in (folder, controls)}
    plan = parse(load(path))
    dest = folder / (pin + '-merge.json')

    def guard():
        if checkpoint is not None:
            checkpoint()
        for d, info in identities.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info,d.lstat())
                    and not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(parse(load(path)) == plan)

    capture = retained(plan, pin, folder, guard)
    require(capture is not None)
    result = hosted(path, pin, merged=capture, checkpoint=guard)
    require(result['integration']=='matched' and result['passed'] is True and result['merge']==response['sha'])
    if expected_tree is not None:
        require(result['tree'] == expected_tree)
    if expected_capture is not None:
        require(result['capture_digest'] == expected_capture)
    require(retained(plan, pin, folder, guard) == capture)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        pending = Path(tmp) / 'response'
        with pending.open('xb') as stream:
            os.fchmod(stream.fileno(),0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        guard()
        if not os.path.lexists(dest):
            _publish_no_replace(pending,dest)
        require(load(dest)==raw)
        fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    guard()
    return result


if __name__ == '__main__':
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan')
    parser.add_argument('pin')
    parser.add_argument('controls')
    args = parser.parse_args()
    print(json.dumps(publish(args.plan,args.pin,args.controls,sys.stdin.buffer.read(4097))))
