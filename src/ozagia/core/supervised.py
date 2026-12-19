"""Supervised proposal lifecycle. Callbacks and scope come from the reviewing host."""
import ast
import difflib
from hashlib import sha256
from pathlib import Path

from ozagia.edit import txn
from ozagia.harness.structured_output import loads_model_json, recover_fenced_json


def select(queue, packets, snapshot, allowed):
    """Select only explicitly scoped review work. Never infer permission from readiness."""
    if not snapshot or queue['snapshot_digest'] != snapshot:
        raise ValueError('refresh queue')
    candidates = [row for row in queue['candidates'] if row['id'] in allowed]
    if len({row['id'] for row in candidates}) != len(candidates):
        raise ValueError('ambiguous candidates')
    for row in candidates:
        p = packets.get(row['id'])
        if (p and p['ok'] is True and p['dispatch_authorized'] is False
                and p['snapshot'] == snapshot and p['task']['id'] == row['id']
                and p['revision'] == allowed[row['id']] and not p['unknown_dependencies']
                and row['source_revision_state'] == p['task']['source_revision_state'] == 'current'
                and not row['blockers'] and not p['blockers']
                and len(p['prerequisites']) == len(p['task']['needs'])
                and all(x['readiness'] == 'verified_done' for x in p['prerequisites'])):
            return p
    raise ValueError('no scoped review candidate')


def handlers(text, scope):
    """Enumerate simple exception tuples inside explicitly approved functions."""
    result = {}
    for fn in ast.parse(text).body:
        if not isinstance(fn, ast.FunctionDef) or fn.name not in scope:
            continue
        for node in ast.walk(fn):
            if (isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Tuple)
                    and node.type.lineno == node.type.end_lineno):
                result[node.lineno] = node.type
    return result


def extend_handlers(text, scope, exception, raw):
    """No generated source: a reply can only select existing AST nodes."""
    if exception not in ('RecursionError', 'UnicodeDecodeError', 'TypeError', 'ValueError'):
        raise ValueError('unsupported exception')
    fence = recover_fenced_json(raw)
    if fence and (fence.prefix.strip() or fence.suffix.strip()):
        raise ValueError('ambiguous reply')
    obj = loads_model_json(raw)
    ids = obj.get('handlers') if isinstance(obj, dict) else None
    options = handlers(text, scope)
    if (not isinstance(ids, list) or not ids or set(obj) != {'handlers'}
            or any(type(i) is not int or i not in options for i in ids) or len(set(ids)) != len(ids)):
        raise ValueError('invalid handler selection')
    lines = text.splitlines(keepends=True)
    for i in ids:
        node = options[i]
        line = lines[i-1].encode()
        if line[node.col_offset:node.col_offset+1] != b'(' or any(
                isinstance(n, ast.Name) and n.id == exception for n in node.elts):
            raise ValueError('unsupported tuple')
        pos = node.col_offset + 1
        lines[i-1] = (line[:pos] + exception.encode() + b', ' + line[pos:]).decode()
    candidate = ''.join(lines)
    ast.parse(candidate)
    return candidate


def propose(root, rel, base, packet, check, strategies):
    """Preview only. Check returns named failed obligations; infrastructure errors raise."""
    src = source(root, rel, base)
    failures = check(src.raw)
    if not failures:
        raise ValueError('baseline defect not reproduced')
    report = dict(task=packet['task']['id'], snapshot=packet['snapshot'], revision=packet['revision'],
                  file=rel, base=base, baseline=failures, attempts=[], status='blocked',
                  dispatch_authorized=False, approval=None)
    for name, strategy in strategies[:3]:
        attempt = {'strategy': name}
        report['attempts'].append(attempt)
        try:
            text = strategy(src.text, tuple(failures))
        except ValueError:
            attempt['rejected'] = 'invalid choice'
            continue
        data = txn.encode_text(src, text)
        attempt['sha256'] = sha256(data).hexdigest()
        failures = check(data)
        attempt['failed'] = failures
        if type(failures) is not list or any(not isinstance(x, str) for x in failures):
            raise ValueError('missing check evidence')
        if not failures and data != src.raw:
            source(root, rel, base)
            report.update(status='review_required', diff=''.join(difflib.unified_diff(
                src.text.splitlines(True), text.splitlines(True), rel, rel)))
            return report, text
    return report, None


def source(root, rel, base):
    src = txn.read_source(root, rel, suffixes=('.py',), max_bytes=131072, error_cls=ValueError)
    if not base or src.rel != rel or (Path(root).resolve() / rel) != src.path:
        raise ValueError('invalid scope')
    txn.check_base(src, base, ValueError)
    return src


def stage(root, rel, base, text, reviewed_digest):
    """Separate operator action on a disposable worktree. No commit or dispatch."""
    src = source(root, rel, base)
    if sha256(txn.encode_text(src, text)).hexdigest() != reviewed_digest:
        raise ValueError('candidate changed')
    return txn.write_source(root, src, text, error_cls=ValueError)
