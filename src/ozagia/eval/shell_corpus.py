"""Extract model shell calls into a private, read-only replay corpus."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import UUID


# A deliberately narrow Codex Code Mode form: one literal exec_command object.
# Dynamic JavaScript arguments, multiple calls, and computed properties stay opaque.
_STRING = r'"(?:[^"\\]|\\.)*"'
_FIELD = rf'(?:"[a-z_]+"|[a-z_]+)\s*:\s*(?:{_STRING}|-?\d+|true|false|null)'
_CODEX_EXEC = re.compile(
    rf'\s*(?:const \w+\s*=\s*)?await tools\.exec_command\(\s*'
    rf'\{{(?P<fields>\s*{_FIELD}(?:\s*,\s*{_FIELD})*\s*,?\s*)\}}\s*\)\s*;?'
    r'\s*(?:(?:text|emit)\(\w+(?:\.output)?\)\s*;?\s*)?\Z', re.S)
_CODEX_FIELD = re.compile(rf'(?P<key>"[a-z_]+"|[a-z_]+)\s*:\s*(?P<value>{_STRING}|-?\d+|true|false|null)', re.S)


def object_value(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def codex_literal(source):
    match = _CODEX_EXEC.fullmatch(source) if isinstance(source, str) else None
    if not match:
        return {}
    result = {}
    try:
        for field in _CODEX_FIELD.finditer(match['fields']):
            key = field['key'].strip('"')
            if key in result:
                return {}
            result[key] = json.loads(field['value'])
    except ValueError:
        return {}
    return result


def event(call_id, args, *, cwd=None, model=None, prose=None):
    args = object_value(args)
    command = args.get('command', args.get('cmd'))
    if not isinstance(command, (str, list)) or not command or not call_id:
        return None
    if isinstance(command, list) and not all(isinstance(arg, str) for arg in command):
        return None
    return dict(call_id=call_id, command=command, cwd=args.get('cwd') or args.get('workdir') or cwd,
                model=model, model_description=prose or args.get('description'),
                tool_options={k: args[k] for k in ('shell', 'timeout', 'timeout_ms', 'background',
                                                    'run_in_background', 'login') if k in args})


def transcript(path, source, counts):
    calls, results = {}, {}
    cwd = model = None
    with path.open(encoding='utf-8') as lines:
        for line_no, line in enumerate(lines, 1):
            try:
                row = object_value(line)
            except RecursionError:
                row = {}
            if not row:
                counts['unreadable_lines'] += 1
                continue
            location = dict(line=line_no, timestamp=row.get('timestamp'))
            found = None
            if source == 'claude':
                msg = object_value(row.get('message'))
                content = msg.get('content')
                blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
                if row.get('type') == 'assistant':
                    prose = '\n'.join(b['text'] for b in blocks if b.get('type') == 'text'
                                      and isinstance(b.get('text'), str))
                    for b in blocks:
                        if b.get('type') == 'tool_use' and b.get('name') == 'Bash':
                            found = event(b.get('id'), b.get('input'), cwd=row.get('cwd'),
                                          model=msg.get('model'), prose=prose)
                            if found:
                                calls.setdefault(found['call_id'], dict(found, **location))
                    found = None
                elif row.get('type') == 'user':
                    for b in blocks:
                        if b.get('type') == 'tool_result':
                            results[b.get('tool_use_id')] = dict(line=line_no, is_error=b.get('is_error'),
                                                                 output=b.get('content'))
            elif source == 'codex':
                p = object_value(row.get('payload'))
                if row.get('type') in ('session_meta', 'turn_context'):
                    cwd = p.get('cwd', cwd)
                    model = p.get('model', model)
                if row.get('type') != 'response_item':
                    continue
                kind, name, call_id = p.get('type'), p.get('name'), p.get('call_id')
                if kind == 'function_call' and name in {'exec_command', 'shell', 'shell_command'}:
                    found = event(call_id, p.get('arguments'), cwd=cwd, model=model)
                elif kind == 'custom_tool_call' and name == 'exec':
                    found = event(call_id, codex_literal(p.get('input')), cwd=cwd, model=model)
                    if not found and 'tools.exec_command' in str(p.get('input', '')):
                        counts['opaque_codex_shell_wrappers'] += 1
                elif kind in ('function_call_output', 'custom_tool_call_output'):
                    results[call_id] = dict(line=line_no, output=p.get('output'))
            else:
                p = object_value(row.get('payload'))
                if p.get('type') == 'tool_call' and p.get('toolName') in {'execute_bash', 'shell'}:
                    found = event(p.get('toolCallId'), p.get('args'))
                elif p.get('type') == 'tool_result':
                    results[p.get('toolCallId')] = dict(line=line_no, success=p.get('success'),
                                                         output=p.get('content'))
                elif row.get('kind') in ('AssistantMessage', 'ToolResults'):
                    for b in object_value(row.get('data')).get('content', []):
                        data = object_value(b.get('data'))
                        call_id = data.get('toolUseId')
                        if b.get('kind') == 'toolUse' and data.get('name') in {'execute_bash', 'shell'}:
                            found = event(call_id, data.get('input'))
                            if found:
                                calls.setdefault(call_id, dict(found, **location))
                        elif b.get('kind') == 'toolResult':
                            results[call_id] = dict(line=line_no, status=data.get('status'),
                                                    output=data.get('content'))
                    found = None
            if found:
                calls.setdefault(found['call_id'], dict(found, **location))
    for call_id, call in calls.items():
        yield dict(call, result=results.get(call_id))


def opencode(database):
    query = """
        SELECT p.session_id, s.project_id, s.directory, m.seq, p.ordinal, p.time_created,
               p.call_id, json_extract(m.data, '$.model.id'), p.data
        FROM session_part p JOIN session_message m ON m.id=p.message_id
        JOIN session_v2 s ON s.id=p.session_id
        WHERE p.type='tool' AND m.type='assistant'
          AND json_extract(p.data, '$.name')='shell'
        ORDER BY p.session_id, m.seq, p.ordinal
    """
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        for session, project, cwd, seq, ordinal, timestamp, call_id, model, data in db.execute(query):
            part = json.loads(data)
            state = part['state']
            call = event(call_id or part.get('id'), state.get('input'), cwd=cwd, model=model)
            if call:
                result = dict(status=state.get('status'), output=state.get('content'),
                              error=state.get('error'))
                yield dict(call, session=session, project=project, seq=seq, ordinal=ordinal, timestamp=timestamp,
                           result=result if state.get('status') in ('completed', 'error') else None)


def kiro_history(path):
    if path.name == 'messages.jsonl':
        return True
    try:
        UUID(path.stem)
    except ValueError:
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=Path.home())
    parser.add_argument('--opencode-db', type=Path)
    parser.add_argument('--output', required=True, type=Path, help='new private JSONL file outside the checkout')
    args = parser.parse_args()
    home = args.home
    data_home = Path(os.environ.get('XDG_DATA_HOME', home / '.local/share')) if home == Path.home() else home / '.local/share'
    db = args.opencode_db or data_home / 'opencode/opencode.db'
    paths = {
        'claude': sorted((home / '.claude/projects').rglob('*.jsonl')),
        'kiro': sorted(p for p in (home / '.kiro/sessions').rglob('*.jsonl') if kiro_history(p)),
        'codex': sorted(p for directory in ('.codex/sessions', '.codex/archived_sessions')
                        for p in (home / directory).rglob('*.jsonl')),
    }
    report = {}
    # Exclusive create keeps a previous corpus intact; the descriptor is private from creation.
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as out:
        for source, files in paths.items():
            counts = Counter(files=len(files))
            for path in files:
                session = str(path.relative_to(home))
                any_calls = False
                for call in transcript(path, source, counts):
                    any_calls = True
                    counts['calls'] += 1
                    counts['joined_results'] += call['result'] is not None
                    out.write(json.dumps(dict(call, source=source, session=session)) + '\n')
                counts['files_with_calls'] += any_calls
            report[source] = dict(counts)
        counts = Counter()
        if db.is_file():
            sessions = set()
            for call in opencode(db):
                sessions.add(call['session'])
                counts['calls'] += 1
                counts['joined_results'] += call['result'] is not None
                out.write(json.dumps(dict(call, source='opencode')) + '\n')
            counts['sessions_with_calls'] = len(sessions)
        report['opencode'] = dict(counts)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
