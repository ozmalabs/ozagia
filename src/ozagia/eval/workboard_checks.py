"""Model-requested Workboard checks in the benchmark sandbox."""
import ast
import json
from pathlib import Path
import stat
import subprocess
import sys

from ozagia.eval import _safe_git
from ozagia.eval.reference_build import sandbox_check
from ozagia.harness.context_handover import workspace_pin
from ozagia.integrations.mcp.server import serve

TOOL = 'verify_project'
ACTION = f'workboard_{TOOL}'
CHECKS = ['smoke', 'developer_tests']
COMMANDS = {'python smoke.py': 'smoke', 'python -m unittest discover -v -s tests': 'developer_tests'}
CONTRACT_MAP = 'contract-checks.json'
OPERATION_NAMES = {
    'import': {'import_snapshot', 'snapshot_import', 'import_data', 'import_board'},
    'export': {'export', 'export_snapshot', 'snapshot_export', 'export_data', 'export_board'},
}


def changed_operations(root):
    """Find changed snapshot definitions with recognizable names in the build."""
    def git(*args):
        argv, env = _safe_git.command(root, *args)
        return subprocess.check_output(argv, env=env, stderr=subprocess.DEVNULL, timeout=3)

    def definitions(source):
        tree = ast.parse(source)
        return {(op, node.name): ast.dump(node) for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                for op, names in OPERATION_NAMES.items() if node.name in names}

    evidence = set()
    try:
        tracked = git('diff', '--no-ext-diff', '--no-textconv', '--name-only', '-z', 'HEAD', '--', 'workboard/').split(b'\0')
        added = set(git('ls-files', '--others', '--exclude-standard', '-z', '--', 'workboard/').split(b'\0'))
        for name in sorted(set(tracked) | added):
            rel = Path(name.decode(errors='surrogateescape'))
            path = root / rel
            if rel.suffix != '.py' or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                continue
            try:
                # Bound reads and skip files still being written or parsed.
                if not stat.S_ISREG(path.lstat().st_mode):
                    continue
                with path.open('rb') as stream:
                    source = stream.read(512_001)
                if len(source) > 512_000:
                    continue
                current = definitions(source)
                before = {} if name in added else definitions(git('show', f'HEAD:{rel.as_posix()}'))
            except (OSError, SyntaxError, ValueError, subprocess.SubprocessError):
                continue
            evidence.update((op, f'{rel.as_posix()}::{symbol}') for (op, symbol), body in current.items()
                            if before.get((op, symbol)) != body)
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted(evidence)


class CheckServer:
    def __init__(self, root, case, command_mode=False, legacy_check=False, order_check=False,
                 contract_context=False, recommend=False, infer_scope=False, remember_passes=False,
                 replacement_check=False, forward_check=False):
        self.root = root
        self.case = case
        self.command_mode = command_mode
        self.legacy_check = legacy_check
        self.order_check = order_check
        self.replacement_check = replacement_check
        self.forward_check = forward_check
        self.checks = list(CHECKS)
        if legacy_check:
            self.checks.append('legacy_dependencies')
        if order_check:
            self.checks.append('snapshot_order')
        if replacement_check:
            self.checks.append('legacy_replaces_existing')
        if forward_check:
            self.checks.append('legacy_forward_dependency')
        self.contracts = (json.loads((case / CONTRACT_MAP).read_text(encoding='utf-8'))
                          if contract_context else None)
        self.recommend = recommend
        self.infer_scope = infer_scope
        self.remember_passes = remember_passes
        self.passed_at = {}

    @staticmethod
    def _err(request_id, code, message):
        return {'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}

    def handle(self, request):
        request_id = request.get('id') if isinstance(request, dict) else None
        if not isinstance(request, dict):
            return self._err(request_id, -32600, 'Invalid request')
        method = request.get('method')
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26', 'capabilities': {'tools': {}},
                      'serverInfo': {'name': 'workboard', 'version': '1'}}
        elif method == 'tools/list':
            tool = {'name': TOOL, 'description': 'Run a project check on the current checkout. '
                                 'Choose smoke for CLI startup, first write, and snapshot round-trip, or '
                                 'developer_tests for the submitted unittest suite. Returns exit status and output.'
                                 + (' legacy_dependencies checks the SPEC.md rule that importing version 0 must '
                                    'preserve dependency links.' if self.legacy_check else '')
                                 + (' snapshot_order checks the SPEC.md rule that snapshots return projects and '
                                    'items sorted by ID.' if self.order_check else '')
                                 + (' legacy_replaces_existing checks whether version-0 import replaces data in a '
                                    'populated database.' if self.replacement_check else '')
                                 + (' legacy_forward_dependency checks a version-0 dependency on an item whose ID '
                                    'sorts later.' if self.forward_check else ''),
                                 'inputSchema': {'type': 'object', 'properties': {'check': {
                                     'type': 'string', 'enum': self.checks}}, 'required': ['check'],
                                     'additionalProperties': False}}
            if self.command_mode:
                tool = {'name': TOOL, 'description': 'Run a fixed verification command in the checkout sandbox.',
                        'inputSchema': {'type': 'object', 'properties': {'command': {
                            'type': 'string', 'enum': list(COMMANDS)}}, 'required': ['command'],
                            'additionalProperties': False}}
            if self.contracts:
                tool['inputSchema']['properties']['operations'] = {
                    'type': 'array', 'items': {'type': 'string', 'enum': sorted(self.contracts['operations'])},
                    'uniqueItems': True,
                    'description': 'Snapshot operations you are changing or verifying. Omit for unrelated work.',
                }
            result = {'tools': [tool]}
        elif method == 'tools/call':
            params = request.get('params') or {}
            arguments = params.get('arguments') if isinstance(params, dict) else None
            field = 'command' if self.command_mode else 'check'
            choices = COMMANDS if self.command_mode else {name: name for name in self.checks}
            allowed = {field, 'operations'} if self.contracts else {field}
            if (not isinstance(arguments, dict) or set(arguments) - allowed
                    or params.get('name') != TOOL or not isinstance(arguments.get(field), str)
                    or arguments[field] not in choices):
                return self._err(request_id, -32602, 'Select one of: ' + ', '.join(choices))
            operations = arguments.get('operations', [])
            if not isinstance(operations, list) or any(
                not isinstance(op, str) or op not in self.contracts['operations'] for op in operations
            ) or len(operations) != len(set(operations)):
                return self._err(request_id, -32602, 'Use distinct operations from the tool schema')
            inferred = changed_operations(self.root) if self.infer_scope and not operations else []
            if inferred:
                operations = list(dict.fromkeys(op for op, _ in inferred))
            script = self.case / 'smoke.py'
            check = choices[arguments[field]]
            track = self.infer_scope or self.remember_passes
            before = workspace_pin(self.root) if track else None
            output = sandbox_check(self.root, script, 25, check)
            current = workspace_pin(self.root) if track else None
            if track:
                with (self.root.parent / 'project-checks.jsonl').open('a', encoding='utf-8') as log:
                    log.write(json.dumps({'check': check, 'workspace': current if current == before else None,
                                          'returncode': output['returncode'], 'timed_out': output['timed_out'],
                                          'seconds': output.get('seconds')}) + '\n')
            if self.remember_passes:
                self.passed_at.pop(check, None)
                if current and current == before and output['returncode'] == 0 and not output['timed_out']:
                    self.passed_at[check] = current
            text = (f"Exit: {output['returncode']}; timed out: {output['timed_out']}\n"
                    + (output['stdout'] + output['stderr'])[-5000:])
            if self.recommend and operations:
                rule_ids = dict.fromkeys(rule for op in operations for rule in self.contracts['operations'][op])
                rules = [self.contracts['rules'][rule] for rule in rule_ids]
                relevant = [rule for rule in rules if rule['check'] in self.checks and rule['check'] != check]
                passed = {rule['check'] for rule in relevant if current and self.passed_at.get(rule['check']) == current}
                suggestions = [f"- {rule['check']}: {rule['requirement']}"
                               for rule in relevant if rule['check'] not in passed]
                if suggestions:
                    if inferred:
                        text += '\nLikely affected operations (changed definitions): ' + ', '.join(
                            f'{op} via {symbol}' for op, symbol in inferred[:8]) + '\n'
                    scope = 'inferred' if inferred else 'reported'
                    text += (f'\nRecommended checks for the {scope} operations (' + self.contracts['source']
                             + '; not executed by this call):\n' + '\n'.join(suggestions))
                if passed:
                    text += '\nAlready passed on this workspace (not rerun): ' + ', '.join(sorted(passed))
            result = {'content': [{'type': 'text', 'text': text}]}
        elif method == 'ping':
            result = {}
        elif request_id is None:
            return None
        else:
            return self._err(request_id, -32601, 'Unknown method')
        return {'jsonrpc': '2.0', 'id': request_id, 'result': result}


if __name__ == '__main__':
    sys.exit(serve(CheckServer(Path(sys.argv[1]), Path(sys.argv[2]), '--commands' in sys.argv[3:],
                               '--legacy-check' in sys.argv[3:], '--order-check' in sys.argv[3:],
                               '--contract-context' in sys.argv[3:], '--recommend' in sys.argv[3:],
                               '--infer-scope' in sys.argv[3:], '--remember-passes' in sys.argv[3:],
                               '--replacement-check' in sys.argv[3:], '--forward-check' in sys.argv[3:])))
