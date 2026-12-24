"""Export a verified one-file overview fix without writing to the source repository."""

import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from ozagia.core.migration_delivery import original
from . import overview_repair, overview_verifier
from .local_authority import require

REF = 'refs/heads/overview-repair'
TARGET = overview_repair.TARGET


def export(root, revision, destination, checkpoint, *, replay=False, rehearsal=None):
    root = Path(root).absolute()
    destination = Path(destination).absolute()
    require(root.name == 'ozagia' and root.resolve(strict=True) == root)
    require(re.fullmatch('[a-f0-9]{40}', revision) and destination.resolve(strict=True) == destination)
    require(destination != root and root not in destination.parents and destination not in root.parents)
    fd = os.open(destination, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = os.fstat(fd)

        def guard():
            checkpoint()
            info = destination.lstat()
            require(os.path.samestat(info, identity) and info.st_uid == os.geteuid() and not info.st_mode & 0o077)
            require(not any(os.path.lexists(d/n) for d in (root, root/'.ozagia', destination)
                            for n in ('STOP', 'PAUSE')))
            require(original(root, 'rev-parse', 'HEAD').decode().strip() == revision)
            require(not original(root, 'status', '--porcelain', '--untracked-files=all'))

        guard()
        preview = overview_repair.proposal(root, revision, replay=replay)
        guard()
        if preview['status'] == 'current':
            return preview
        require(preview['status'] == 'review_required' and preview['attempts'] == 1)
        name = revision + '-' + preview['product'] + '.bundle'
        path = destination/name
        reused = os.path.lexists(path)
        if reused:
            require(stat.S_ISREG(path.lstat().st_mode))
        checked = rehearsal if rehearsal is not None else overview_verifier.rehearse(root, revision, preview, guard)
        require(checked['status'] == 'verified' and checked['rollback'] == 'restored'
                and checked['product'] == preview['product'])
        guard()
        with tempfile.TemporaryDirectory(dir=destination) as temp:
            folder = Path(temp)
            env = dict(PATH='/usr/bin:/bin', HOME=temp, LC_ALL='C.UTF-8', GIT_CONFIG_NOSYSTEM='1',
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file')
            for role in ('AUTHOR', 'COMMITTER'):
                env[f'GIT_{role}_NAME'] = 'Ozagia local repair'
                env[f'GIT_{role}_EMAIL'] = 'repair@ozagia.invalid'
                env[f'GIT_{role}_DATE'] = '2000-01-01T00:00:00Z'

            def git(*args, data=None):
                guard()
                return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *args],
                    input=data, env=env, cwd=folder, timeout=90, stderr=subprocess.PIPE)

            git('init', '-q', '--template=')
            git('fetch', '-q', '--no-tags', '--depth=1', str(root), revision)
            git('read-tree', revision)
            git('apply', '--cached', '-', data=preview['diff'].encode())
            tree = git('write-tree').decode().strip()
            require(tree == checked['candidate_tree'])
            commit = git('commit-tree', tree, '-p', revision, '-m', 'Refresh verified repository overview').decode().strip()
            git('update-ref', REF, commit)
            comparison = overview_verifier.compare_repair(folder, revision, preview, checked, commit, guard)
            require(comparison['status'] == 'matched')
            git('bundle', 'create', 'repair.bundle', REF, '^'+revision)
            git('bundle', 'verify', 'repair.bundle')
            product = folder/'repair.bundle'
            raw = product.read_bytes()
            require(0 < len(raw) <= 1048576)
            guard()
            if not reused:
                with product.open('rb') as stream:
                    os.fsync(stream.fileno())
                os.link(product, name, dst_dir_fd=fd)
                os.fsync(fd)
            guard()
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), 'rb') as stream:
                info = os.fstat(stream.fileno())
                require(stat.S_ISREG(info.st_mode) and info.st_size == len(raw) and stream.read(len(raw)+1) == raw)
                guard()
                require(os.path.samestat(path.lstat(), info))
            return dict(comparison, status='review_required', bundle=name, sha256=sha256(raw).hexdigest(),
                        ref=REF, reused=reused, rehearsal=checked, published=False)
    finally:
        os.close(fd)
