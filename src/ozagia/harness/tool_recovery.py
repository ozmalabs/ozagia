"""Deterministic recovery of a single, fully specified local source read."""
import json
import os
from pathlib import Path
import re
import stat


_CALL = re.compile(
    r'<atem:function_calls>\s*<atem:invoke name="(?:read\.)?read">\s*'
    r'(?P<params>.*?)\s*</atem:invoke>\s*</atem:function_calls>', re.S)
_PARAM = re.compile(r'<atem:parameter name="(path|offset|limit)">([^<>\r\n]+)</atem:parameter>\s*')


def normalize_read(args):
    if not isinstance(args, dict) or set(args) - {'path', 'offset', 'limit'}:
        return None
    path = args.get('path')
    if not isinstance(path, str) or not path.isprintable() or not path.strip() or path != path.strip():
        return None
    result = {'path': path}
    for key in ('offset', 'limit'):
        if key in args:
            value = args[key]
            if isinstance(value, str) and re.fullmatch('[1-9][0-9]{0,6}', value):
                value = int(value)
            if type(value) is not int or not 1 <= value <= (2000 if key == 'limit' else 9999999):
                return None
            result[key] = value
    return result


def parse_read(text):
    """Accept the observed Glimmer suffix, never a fenced example or mixed batch."""
    if len(text) > 8192 or text.count('<atem:function_calls>') != 1:
        return None
    prefix, _, block = text.partition('<atem:function_calls>')
    if len(prefix) > 512 or any(mark in prefix for mark in ('<', '>', '```', '~~~')):
        return None
    match = _CALL.fullmatch('<atem:function_calls>' + block.rstrip())
    if not match:
        return None
    params = match['params']
    args = {}
    while params:
        field = _PARAM.match(params)
        if not field or field[1] in args or '&' in field[2]:
            return None
        args[field[1]] = field[2]
        params = params[field.end():]
    return normalize_read(args)


def structured_read(name, raw):
    """Repair only known read aliases and a single extra JSON encoding layer."""
    if name not in ('read', 'read.read', 'functions.read'):
        return None

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError('ambiguous argument')
        return dict(pairs)

    try:
        args = json.loads(raw, object_pairs_hook=unique) if isinstance(raw, str) else raw
        wrapped = isinstance(args, str)
        if wrapped:
            args = json.loads(args, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return None
    if not isinstance(args, dict):
        return None
    aliases = [key for key in ('filePath', 'file_path') if key in args]
    if aliases:
        if len(aliases) != 1 or 'path' in args:
            return None
        args = dict(args)
        args['path'] = args.pop(aliases[0])
    if name == 'read' and not wrapped and not aliases:
        return None
    return normalize_read(args)


def scoped_reads(root, paths, text):
    """Recover one complete batch or return no results. Keep one shared excerpt budget."""
    start = '<atem:function_calls>'
    if len(text) > 8192 or not 1 <= text.count(start) <= 3:
        return []
    prefix, *blocks = text.split(start)
    requests = [parse_read((prefix if i == 0 else '') + start + block) for i, block in enumerate(blocks)]
    if not all(requests):
        return []
    seen = set()
    results = []
    for args in requests:
        key = (Path(root).resolve() / args['path'], args.get('offset', 1))
        if key in seen:
            return []
        seen.add(key)
        output = local_read(root, paths, args, budget=12000 // len(requests))
        if not output:
            return []
        results.append(output)
    return results


def local_read(root, paths, args, *, budget=12000):
    """Only explicitly scoped files. No globs, links, directories or protected paths."""
    root = Path(root).resolve()
    path = root / args['path']
    if not path.is_relative_to(root) or '..' in path.parts:
        return None
    rel = path.relative_to(root)
    if (rel.as_posix() not in paths or any(p.startswith('.') or p.endswith(('.pem', '.key', '.env'))
                                           or '.env.' in p for p in (part.lower() for part in rel.parts))):
        return None
    try:
        if path.resolve(strict=True) != path:
            return None
        with open(path, 'rb', opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1_000_000:
                return None
            data = f.read(1_000_001)
        if b'\0' in data or len(data) > 1_000_000:
            return None
        lines = data.decode('utf-8-sig').splitlines()
    except (OSError, UnicodeError, RuntimeError):
        return None
    start = args.get('offset', 1) - 1
    if start and start >= len(lines):
        return None
    excerpt = []
    size = 0
    for i, line in enumerate(lines[start:start + min(args.get('limit', 200), 200)], start + 1):
        rendered = f'{i}: {line}'
        size += len(rendered) + 1
        if size > budget:
            break
        excerpt.append(rendered)
    if lines and not excerpt:
        return None
    return json.dumps(dict(path=rel.as_posix(), lines=excerpt, total=len(lines),
                           truncated=start + len(excerpt) < len(lines)), ensure_ascii=False)
