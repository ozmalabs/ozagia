"""Import one already verified supervised integration into a dedicated observer."""

from pathlib import Path
import re
import subprocess

from ozagia.core.consumer_intake import load, parse, stamp
from .local_authority import require
from .supervised_ci import hosted

URL = 'https://github.com/ozmalabs/ozagia.git'
BRANCH = 'dev/supervised-execution'
REF = 'refs/remotes/origin/' + BRANCH


def notified(path, plan, *, response=False):
    raw = load(path)
    if raw is None:
        return False
    row = parse(raw)
    if response:
        # This response lacks a repository and PR number. Only accept it
        # on the dedicated per-plan path and check its SHA against GitHub.
        return (isinstance(row, dict) and row.get('merged') is True
                and isinstance(row.get('sha'), str)
                and re.fullmatch('[a-f0-9]{40}', row['sha']) is not None)
    return (isinstance(row, dict) and isinstance(row.get('pull_request'), dict)
            and isinstance(row.get('repository'), dict)
            and row.get('action') == 'closed' and row['pull_request'].get('merged') is True
            and row.get('repository', {}).get('full_name') == 'ozmalabs/ozagia'
            and type(row.get('number')) is int and row['number'] == plan['pull_request'])


def import_merge(root, path, pin, plan, captures, notice, tip, *, response=False):
    """Called with both locks. A notice supplies no Git coordinates or permission."""
    initial = stamp(notice)
    base = plan['base_revision']

    def guard():
        require(tip() == base and initial is not None and stamp(notice) == initial)

    guard()
    require(notified(notice, plan, response=response) and plan['base_branch'] == BRANCH)
    result = hosted(path, pin, merged=captures, checkpoint=guard)
    require(result['integration'] == 'matched' and result['passed'] is True)
    revision = result['merge']
    if response:
        guard()
        require(parse(load(notice))['sha'] == revision)

    def git(*args):
        guard()
        return subprocess.check_output(
            ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'gc.auto=0', *args],
            cwd=root, timeout=90, stderr=subprocess.PIPE,
            env=dict(PATH='/usr/bin:/bin', HOME='/nonexistent', LC_ALL='C',
                     GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
                     GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='https',
                     GIT_NO_REPLACE_OBJECTS='1'),
        ).decode().strip()

    require(git('ls-remote', '--get-url', URL) == URL)
    remote = 'refs/heads/' + BRANCH
    require(git('ls-remote', '--refs', URL, remote) == revision + '\t' + remote)
    git('fetch', '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules',
        '--no-auto-maintenance', '--refmap=', URL, revision)
    require(git('show', '-s', '--format=%H %P %T', revision).split()
            == [revision, base, plan['revision'], result['tree']])
    require(git('rev-parse', plan['revision'] + '^{tree}') == result['tree'])
    require(git('ls-remote', '--refs', URL, remote) == revision + '\t' + remote)
    require(not (Path(root) / '.git' / REF).is_symlink())
    git('update-ref', '--no-deref', REF, revision, base)
    require(tip() == revision)
