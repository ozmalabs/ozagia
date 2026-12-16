"""Bounded source evidence for a search that identifies one small source file."""
import ast
from pathlib import Path
import re

from ozagia.core.bounded_read import read_bytes

_MATCH = re.compile(r'  Line (\d+): (.*)')
_MAX_BYTES = 2048
_MAX_LINES = 40
_MAX_PARSE_BYTES = 64 * 1024


def source_evidence(workdir: Path, output: str, *, definition_excerpt: bool = False,
                    focused_context: bool = False) -> str | None:
    """Preserve the original result and supply current source if unambiguous."""
    rows = output.split('\n')
    if len(rows) < 3 or not re.fullmatch(r'Found \d+ matches', rows[0]) or not rows[1].endswith(':'):
        return None
    matches = [_MATCH.fullmatch(row) for row in rows[2:]]
    if not all(matches) or int(rows[0].split()[1]) != len(matches):
        return None
    target = Path(rows[1][:-1])
    if not target.is_absolute() or target.suffix != '.py':
        return None
    try:
        relative = target.relative_to(workdir)
        data = read_bytes(workdir, target, _MAX_PARSE_BYTES if definition_excerpt else _MAX_BYTES)
        if b'\0' in data:
            return None
        lines = data.decode('utf-8').splitlines()
    except (OSError, ValueError):
        return None
    for match in matches:
        number = int(match[1])
        if not 1 <= number <= len(lines) or lines[number - 1] != match[2]:
            return None
    start, end = 1, len(lines)
    scope = 'complete file'
    if len(data) > _MAX_BYTES or end > _MAX_LINES:
        if not definition_excerpt or len(matches) != 1:
            return None
        try:
            tree = ast.parse(data)
        except (SyntaxError, ValueError, RecursionError):
            return None
        number = int(matches[0][1])
        definitions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                       and node.lineno == number]
        if len(definitions) != 1:
            if not focused_context:
                return None
            start, end = max(1, number - 5), min(len(lines), number + 7)
            scope = f'match context, lines {start}–{end}; surrounding file omitted'
        else:
            definition = definitions[0]
            start = min((node.lineno for node in definition.decorator_list), default=definition.lineno)
            end = definition.end_lineno
            scope = f'complete definition `{definition.name}`, lines {start}–{end}; surrounding file omitted'
        if end - start + 1 > _MAX_LINES or len('\n'.join(lines[start - 1:end]).encode()) > _MAX_BYTES:
            return None
    return _format_excerpt(relative, lines, start, end, scope)


def _format_excerpt(relative, lines, start, end, scope):
    body = '\n'.join(f'{i}: {line}' for i, line in enumerate(lines[start - 1:end], start))
    return f'[ozagia] Source evidence: {relative}, {scope}\n{body}'


def source_excerpt_for_test(root, relative, terms, *, priority_terms=frozenset(), symbols=frozenset()):
    """Select a bounded Python excerpt using terms from a declared test."""
    target = root / relative
    if target.suffix != '.py':
        return None
    try:
        data = read_bytes(root, target, _MAX_PARSE_BYTES)
        lines = data.decode('utf-8').splitlines()
        tree = ast.parse(data)
    except (OSError, ValueError, SyntaxError, RecursionError):
        return None
    if not lines:
        return None
    if len(data) <= _MAX_BYTES and len(lines) <= _MAX_LINES:
        return _format_excerpt(relative, lines, 1, len(lines), 'complete file')
    tokens = [terms.intersection(re.findall(r'[a-z]+', line.lower())) for line in lines]
    definitions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    candidates = [node for node in definitions if node.name in symbols]
    if candidates:
        definitions = candidates
    if not definitions:
        return None
    windows = [(start, min(node.end_lineno, start + 29)) for node in definitions
               for start in range(node.lineno, max(node.lineno, node.end_lineno - 29) + 1)]
    def relevance(window):
        start, end = window
        matched = set().union(*tokens[start - 1:end])
        return len(matched & priority_terms), len(matched)

    start, end = max(windows, key=relevance)
    if not candidates and not any(tokens[start - 1:end]):
        return None
    while end >= start and len('\n'.join(lines[start - 1:end]).encode()) > _MAX_BYTES:
        end -= 1
    if end < start:
        return None
    return _format_excerpt(relative, lines, start, end, f'match context, lines {start}–{end}; surrounding file omitted')


def evidence_lines(output: str) -> tuple[str, frozenset[str]] | None:
    """Read the bounded source formats used by the native read/fulfillment tools."""
    heading, _, body = output.partition('\n')
    evidence = re.fullmatch(r'\[ozagia\] Source evidence: (.+?), (?:complete |match context).*', heading)
    plain = re.fullmatch(r'Read file (.+), lines \d+-\d+(?: of \d+)?', heading)
    match = evidence or plain
    if match is None:
        return None
    return match[1], frozenset(line for line in body.splitlines() if re.match(r'^\d+: ', line))


def transaction_edit(workdir: Path, args: dict) -> dict:
    """Preview and apply one scoped native edit; return its checked receipt."""
    from ozagia.edit.code_edit import CodeEditError
    from ozagia.edit.span_edit import apply_span_edit
    from ozagia.edit.txn import in_git_dir, read_source

    path, old, new = (args.get(key) for key in ('path', 'oldString', 'newString'))
    if not all(isinstance(value, str) for value in (path, old, new)) or not old:
        return {'output': 'Edit requires a path and a nonempty oldString.', 'is_error': True}
    try:
        source = read_source(workdir, path, suffixes=('.py',), max_bytes=_MAX_PARSE_BYTES, error_cls=CodeEditError)
        if in_git_dir(source.rel) or '.ozagia' in Path(source.rel).parts:
            return {'output': 'Edit target is outside the source scope.', 'is_error': True}
        options = dict(base_sha256=source.sha256, replace_all=bool(args.get('replaceAll')))
        preview = apply_span_edit(workdir, source.rel, old, new, **options)
        if not preview.get('ok'):
            return {'output': f'Edit preview refused: {preview}', 'is_error': True}
        applied = apply_span_edit(workdir, source.rel, old, new, write=True, **options)
    except (CodeEditError, OSError) as exc:
        return {'output': str(exc), 'is_error': True}
    if not applied.get('applied'):
        return {'output': f'Edit not applied: {applied}', 'is_error': True}
    return {'output': f'Edit applied to {source.rel}.', 'is_error': False,
            'edit_receipt': {'path': source.rel, 'base_sha256': source.sha256, 'applied': True}}
