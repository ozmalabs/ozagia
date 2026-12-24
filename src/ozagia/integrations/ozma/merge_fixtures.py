"""Stage only reviewed local inputs for the native lifecycle and authority tests."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess

from ozagia.core import connected_fixture, inventory_attestation
from .local_authority import require


def prepare(inputs, folder, env, checkpoint):
    bridge, pin, portfolio, repo = inputs
    bridge, portfolio, repo = [Path(p).absolute() for p in (bridge, portfolio, repo)]
    for path in (bridge,portfolio,repo):
        require(path.resolve(strict=True)==path)
    require(portfolio.name=='portfolio-v74' and repo.is_dir())
    source = {bridge:pin,portfolio/'graph.json':connected_fixture.GRAPH,
              portfolio/'queue.json':connected_fixture.QUEUE}
    private = folder/'native'
    private.mkdir(mode=0o700)
    scratch = private/'tmp'
    scratch.mkdir(mode=0o700)
    sdk = private/'sdk'

    def guard():
        checkpoint()
        for root in (bridge.parent,portfolio,repo,repo/'.ozagia'):
            require(not any(os.path.lexists(root/n) for n in ('STOP','PAUSE')))

    def checked(path, expected):
        guard()
        require(path.resolve(strict=True)==path and path.is_file() and path.stat().st_size<=64*1024*1024)
        raw = path.read_bytes()
        require(sha256(raw).hexdigest()==expected)
        return raw

    for path, expected in source.items():
        target = private/('bridge' if path==bridge else path.name)
        with target.open('xb') as stream:
            stream.write(checked(path,expected))
        target.chmod(0o500 if path==bridge else 0o400)

    def git(*args):
        guard()
        return subprocess.check_output(['git','-c','core.hooksPath=/dev/null',*args],
            env=env,cwd=private,timeout=60,stderr=subprocess.PIPE)

    git('init','-q','--template=',sdk)
    git('-C',sdk,'fetch','--no-tags','--depth=1',repo,inventory_attestation.SDK)

    def verify():
        for path,expected in source.items():
            checked(path,expected)
            checked(private/('bridge' if path==bridge else path.name),expected)
        archive = git('-C',sdk,'archive',inventory_attestation.SDK,'--','python/ozma_sdk')
        require(sha256(archive).hexdigest()==inventory_attestation.ARCHIVE)
        guard()

    verify()
    additions = dict(G07_BRIDGE=str(private/'bridge'),G07_PORTFOLIO=str(private),
                     OZAGIA_AUTHORITY_TEST_SDK=str(sdk),TMPDIR='/tmp')
    command = ['/usr/bin/unshare','-Ur','-m','-n','--propagation','private','/bin/sh','-ec',
               '/usr/bin/mount --bind "$1" /tmp\nshift\nexec "$@"','fixture',scratch]
    return command, additions, verify
