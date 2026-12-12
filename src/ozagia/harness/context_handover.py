"""Context accounting and workspace pins for terminal worker handovers."""
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess


def occupied_tokens(part):
    tokens = part.get('tokens') if isinstance(part, dict) else None
    if not isinstance(tokens, dict) or type(tokens.get('input')) is not int:
        return None
    cache = tokens.get('cache')
    cache = cache if isinstance(cache, dict) else {}
    return tokens['input'] + sum(cache[key] for key in ('read', 'write') if type(cache.get(key)) is int) + (
        tokens['output'] if type(tokens.get('output')) is int else 0)


def context_limit():
    value = os.environ.get('OZAGIA_WORKER_CONTEXT_LIMIT', '')
    limit = int(value) if re.fullmatch(r'[1-9][0-9]{3,6}', value) else 0
    return limit if limit >= 8192 else None


def delivery_headroom(limit, prompt, inherited=0):
    """Conservative fit estimate including a worker frame and execution reserve."""
    reserve = max(2048, limit // 5)
    return limit - inherited - len(prompt.encode('utf-8')) - 2048 - reserve


def workspace_pin(root):
    """Pin HEAD, index, and raw tracked/unignored files, including dirty edits."""
    root = Path(root).resolve()

    def git(*args):
        return subprocess.check_output(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false', *args],
                                       cwd=root, stderr=subprocess.DEVNULL, timeout=5)

    digest = hashlib.sha256()
    try:
        if Path(os.fsdecode(git('rev-parse', '--show-toplevel').rstrip(b'\n'))).resolve() != root:
            return None
        digest.update(git('rev-parse', '--verify', 'HEAD'))
        index = git('ls-files', '--stage', '-z')
        if any(entry.startswith(b'160000 ') for entry in index.split(b'\0')):
            return None
        tracked = {entry.split(b'\t', 1)[1] for entry in index.split(b'\0') if entry}
        digest.update(index)
        names = git('ls-files', '--cached', '--others', '--exclude-standard', '-z')
        for name in sorted(set(names.split(b'\0')) - {b''}):
            path = root / os.fsdecode(name)
            # Ozagia and OpenCode bookkeeping are not source changes.
            if path.relative_to(root).parts[0] in {'.ozagia', '.opencode'} and name not in tracked:
                continue
            digest.update(name + b'\0')
            if not path.parent.resolve().is_relative_to(root):
                return None
            try:
                mode = path.lstat().st_mode
            except FileNotFoundError:
                digest.update(b'deleted\0')
                continue
            digest.update(f'{mode}\0'.encode())
            if stat.S_ISLNK(mode):
                digest.update(hashlib.sha256(os.fsencode(os.readlink(path))).digest())
            elif stat.S_ISREG(mode):
                with path.open('rb') as stream:
                    digest.update(hashlib.file_digest(stream, 'sha256').digest())
            else:
                return None
    except (OSError, subprocess.SubprocessError):
        return None
    return digest.hexdigest()
