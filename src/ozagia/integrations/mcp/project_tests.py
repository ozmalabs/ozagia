"""Project pytest execution for explicitly enabled worker sessions."""
import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from ozagia.config import state_path
from ozagia.core import testing
from ozagia.core.log_inspect import atomic_write
from ozagia.core.task_exec import LocalExecutor
from ozagia.harness.context_handover import workspace_pin

TOOL = {
    'name': 'dev_run_tests',
    'description': 'Run project pytest checks. Select affected tests, all discovered tests, or explicit test files. '
                   'Returns the actual selection, result, and a workspace-linked evidence reference. '
                   'When project test coverage rules are configured, reports evidence for each declared mapping.',
    'inputSchema': {'type': 'object', 'additionalProperties': False, 'properties': {
        'selection': {'type': 'string', 'enum': ['affected', 'all', 'files']},
        'files': {'type': 'array', 'minItems': 1, 'maxItems': 100, 'items': {'type': 'string'}},
    }, 'required': ['selection']},
}
PLAN_TOOL = {
    'name': 'dev_plan_tests',
    'description': 'Before editing, inspect test links for proposed source paths. Reports graph freshness, '
                   'selection evidence, and gaps without running tests.',
    'inputSchema': {'type': 'object', 'additionalProperties': False, 'properties': {
        'paths': {'type': 'array', 'minItems': 1, 'maxItems': 50, 'items': {'type': 'string'}},
    }, 'required': ['paths']},
}
MISSING_EVIDENCE = 'Missing current passing test evidence for: '


def plan_tests(root, args):
    plan = testing.plan(root, changed=args['paths'], task_class='worker_test')
    return {key: plan[key] for key in (
        'changed_files', 'mode', 'mode_reason', 'graph_freshness', 'selected_tests',
        'counts', 'omitted', 'omitted_truncated', 'fallback_used', 'fallback_reason',
        'refused', 'test_coverage_declaration', 'not_assessed',
    )} | {'executed': False}


def _declared_test_evidence(declaration, output, workspace):
    """Describe execution of declared test files, without inferring behavioral coverage."""
    selected = set(output.get('files') or [])
    rules = []
    for rule in declaration['rules']:
        missing = sorted(set(rule['tests']) - selected)
        if missing:
            status = 'not_fully_selected'
        elif workspace['unchanged'] is not True:
            status = 'workspace_unconfirmed'
        elif output.get('ok') is True:
            status = 'included_in_passing_run'
        else:
            status = 'run_did_not_pass'
        rules.append({**rule, 'status': status, 'missing_test_files': missing})
    return {**declaration, 'rules': rules}


def completion_evidence_gap(root):
    """Return a review reason for changed paths with unverified declared tests."""
    root = Path(root).resolve()
    if not (root / '.ozagia.toml').is_file():
        return None
    before = workspace_pin(root)
    plan = testing.plan(root, task_class='worker_test')
    declaration = plan['test_coverage_declaration']
    if declaration['status'] == 'invalid':
        return f"Project test coverage declaration is invalid: {declaration['reason']}"
    rules = testing.matching_coverage_rules(plan['changed_files'], declaration)
    if not rules:
        return None
    if before is None:
        return 'Could not confirm the final workspace for declared tests.'

    receipts = []
    for path in state_path(root, 'worker-tests').glob('*.json'):
        try:
            modified = path.stat().st_mtime_ns
            receipt = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(receipt, dict) or receipt.get('root') != str(root):
            continue
        if receipt.get('workspace') == {'before': before, 'after': before, 'unchanged': True}:
            receipts.append((modified, path.name, receipt))

    passed = set()
    for _, _, receipt in sorted(receipts):
        output = receipt.get('output')
        files = output.get('files') if isinstance(output, dict) else None
        if not isinstance(files, list) or not all(isinstance(file, str) for file in files):
            continue
        if receipt.get('test_status') == 'passed' and output.get('ok') is True:
            passed.update(files)
        else:
            passed.difference_update(files)
    if before != workspace_pin(root):
        return 'The workspace changed while checking declared test evidence.'
    missing = sorted({file for rule in rules for file in rule['tests']} - passed)
    if missing:
        return MISSING_EVIDENCE + ', '.join(missing)
    return None


def run_tests(root, args, python=None):
    root = Path(root).resolve()
    selection = args['selection']
    files = args.get('files')
    if (selection == 'files') != bool(files):
        raise ValueError('Supply files only for the files selection')

    before = workspace_pin(root)
    policy = testing.load_policy(root, task_class='worker_test', paths=testing.changed_files(root))
    if policy.mode == 'none':
        return {'status': 'blocked', 'summary': 'Project test policy selects none.'}
    if selection in {'all', 'files'}:
        policy = replace(policy, mode='all')
        # Discover beyond the run cap for exact file membership. Execution
        # still uses the project cap and never silently narrows a full run.
        test_plan = testing.plan(root, policy=policy, max_tests=100_000)
    else:
        test_plan = testing.plan(root, policy=policy)
    omitted = test_plan['counts']['omitted_files']
    if selection == 'files':
        unknown = sorted(set(files) - set(test_plan['selected_files']))
        if unknown:
            raise ValueError('Not a discovered repository test file: ' + ', '.join(unknown))
        test_plan['selected_files'] = files
        test_plan['mode'] = 'files'
        omitted += len(test_plan['selected_tests']) - len(set(files))
    elif selection == 'all' and test_plan['counts']['cap_exceeded']:
        return {'status': 'blocked', 'summary': 'Full discovery exceeded the selection limit.'}

    executor = LocalExecutor(root, python=python, policy={'max_test_files': min(policy.max_tests, 100)})
    result = executor.execute({'tool': 'test', 'args': {'test_plan': test_plan}})
    after = workspace_pin(root)
    result['workspace'] = {'before': before, 'after': after,
                           'unchanged': before == after if before and after else None}
    result['selection'] = {'requested': selection, 'effective': test_plan['mode'],
                           'omitted_files': omitted, 'fallback_reason': test_plan['fallback_reason']}
    output = result.get('output') or {}
    exit_code = output.get('exit_code')
    if output.get('timed_out'):
        result['test_status'] = 'timed_out'
    elif exit_code == 1 and 'No module named pytest' in output.get('text', ''):
        result['test_status'] = 'pytest_unavailable'
    elif exit_code in {0, 1, 2, 3, 4, 5}:
        result['test_status'] = {0: 'passed', 1: 'test_failed', 2: 'interrupted_or_collection_error',
                                 3: 'runner_error', 4: 'usage_error', 5: 'no_tests'}[exit_code]
    elif exit_code is not None:
        result['test_status'] = 'runner_error'

    declaration = test_plan['test_coverage_declaration']
    if declaration['status'] != 'not_configured':
        result['declared_test_evidence'] = _declared_test_evidence(declaration, output, result['workspace'])

    receipt = state_path(root, 'worker-tests', f'{uuid4().hex}.json')
    receipt.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    result['receipt'] = str(receipt)
    result['root'] = str(root)
    atomic_write(receipt, json.dumps(result, indent=2) + '\n')
    if len(output.get('text', '')) > 6000:
        text = output['text']
        output['text'] = text[:1000] + '\n... see receipt ...\n' + text[-4900:]
        output['response_truncated'] = True
    return result
