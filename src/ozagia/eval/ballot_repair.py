"""Compare feedback on matched reference-build repair checkpoints."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from time import monotonic

from ozagia.eval.fulfillment_build import LEDGER_CASE, developer_tests, failure_diagnostics, prepare_repair, verification_digest
from ozagia.eval.reference_build import prepare, sandbox_check, verify
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import read_api_key, run

CASE = Path('evaluation/reference_build/ballot-report-v1')
ENROLLMENT_CASE = Path('evaluation/reference_build/course-enrollment-v1')
ENROLLMENT_FAILURES = {'test_rounds_and_student_view', 'test_invalid_requests_before_student_output'}
ENROLLMENT_VALIDATION_FAILURE = 'test_invalid_requests_before_student_output'
FAILING_GROUP = 'test_invalid_ballots_and_options'
INVALID_ROWS = {'extra-field': 'v,1,A,extra', 'signed-rank': 'v,+1,A'}
LEDGER_FAULT = {'reconcile.py': (('            continue\n        if amount >', '        if amount >'),)}
PROMPT = ('Repair the existing Ballot Report CLI to satisfy SPEC.md. Preserve working behavior. '
          'The independent verifier reported this result on the current checkout. '
          'Run the developer suite with run_tests and report what you changed.\n\n')


def repair_tests(workspace, remaining, probe, probe_args, check_name):
    started = monotonic()
    developer = developer_tests(workspace, remaining)
    if probe is None:
        return developer
    remaining -= monotonic() - started
    if remaining <= 0:
        return {**developer, 'output': developer['output'] + f'\n{check_name}: no time remaining.', 'is_error': True}
    result = sandbox_check(workspace, probe, min(15, remaining), *probe_args)
    status = 'timed out' if result['timed_out'] else f"exit {result['returncode']}"
    details = (result['stdout'] + result['stderr'])[-1500:]
    return {**developer, 'output': f"{developer['output']}\n{check_name}: {status}\n{details}",
            'is_error': developer['is_error'] or result['timed_out'] or result['returncode'] != 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoint', help='path to retained checkout, or ledger-reference to inject a retry fault')
    parser.add_argument('output', type=Path)
    parser.add_argument('--case', type=Path)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--max-steps', type=int, default=8)
    parser.add_argument('--timeout', type=int, default=90)
    parser.add_argument('--fault', choices=(*INVALID_ROWS, 'ledger-retry', 'student-lookup', 'student-validation'),
                        default='extra-field')
    parser.add_argument('--compare-targeted-check', action='store_true',
                        help='show the failing case in both arms; add its public check to run_tests in one arm')
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('requires --live and OZAGIA_EVAL_LIVE=1')
    if min(args.repeats, args.max_steps, args.timeout) < 1:
        parser.error('repeats, steps and timeout must be positive')

    ledger = args.fault == 'ledger-retry'
    student_validation = args.fault == 'student-validation'
    enrollment = args.fault == 'student-lookup' or student_validation
    if (args.checkpoint == 'ledger-reference') != ledger or (ledger and not args.compare_targeted_check):
        parser.error('ledger-retry requires the ledger-reference checkpoint and --compare-targeted-check')
    if enrollment and not args.compare_targeted_check:
        parser.error(f'{args.fault} requires --compare-targeted-check')
    checkpoint = None if ledger else Path(args.checkpoint).resolve()
    default_case = ENROLLMENT_CASE if enrollment else LEDGER_CASE if ledger else CASE
    case = (args.case or default_case).resolve()
    output = args.output.resolve()
    if checkpoint is not None and output.is_relative_to(checkpoint):
        parser.error('output must be outside the checkpoint')
    spec = (case / 'SPEC.md').read_bytes()
    if checkpoint is not None and (checkpoint / 'SPEC.md').read_bytes() != spec:
        parser.error('checkpoint spec must match the selected case')
    verifier = case / 'verify.py'
    invalid_row = INVALID_ROWS.get(args.fault)
    probe_args = (invalid_row,) if invalid_row is not None else ()
    if student_validation:
        probe_args = ('--validate-requests',)
    probe_file, check_name, project = {
        'ledger-retry': ('check_retry.py', 'Public identical-retry check', 'Ledger'),
        'student-lookup': ('check_student_lookup.py', 'Public student lookup check', 'Course Enrollment'),
        'student-validation': ('check_student_lookup.py', 'Public student input validation check', 'Course Enrollment'),
    }.get(args.fault, ('check_extra_field.py', 'Public malformed-row check', 'Ballot Report'))
    probe = case / probe_file if args.compare_targeted_check else None
    output.mkdir(mode=0o700)
    workspace = output / 'workspace'
    snapshot = output / 'checkpoint'
    if ledger:
        prepare(snapshot, spec)
        prepare_repair(snapshot, case / 'reference', faults=LEDGER_FAULT, package='ledger')
    else:
        shutil.copytree(checkpoint, snapshot, symlinks=True)
    digest = verification_digest(snapshot)
    log = output / 'initial-verify.log'
    baseline = verify(snapshot, verifier, log)
    checks = baseline['checks']
    expected_failures = (ENROLLMENT_FAILURES if enrollment else
                         {'test_retry_is_idempotent' if ledger else FAILING_GROUP})
    if student_validation:
        expected_failures = {ENROLLMENT_VALIDATION_FAILURE}
    if (baseline['verified'] or len(checks) != 6 or
            {name for name, status in checks.items() if status != 'ok'} != expected_failures or
            any(checks[name] != 'FAIL' for name in expected_failures)):
        raise RuntimeError(f'checkpoint must reproduce only the {args.fault} failure: {baseline}')
    if invalid_row is not None:
        failure_lines = [line.strip() for line in log.read_text(encoding='utf-8').splitlines()
                         if line.startswith(f'  {FAILING_GROUP} (') and line.endswith((' ... FAIL', ' ... ERROR'))]
        expected_case = repr(invalid_row + '\n')
        if len(failure_lines) != 1 or not failure_lines[0].endswith(f'(rows={expected_case}) ... FAIL'):
            raise RuntimeError(f'checkpoint must reproduce only the {args.fault} subtest: {failure_lines}')

    if probe is None:
        excerpts = {arm: failure_diagnostics(log, include_case=arm == 'case-diagnostics')
                    for arm in ('diagnostics', 'case-diagnostics')}
    else:
        targeted = sandbox_check(snapshot, probe, 15, *probe_args)
        expected_failure = {
            'ledger-retry': '2 copies of payment:',
            'student-lookup': 'got exit 2.',
            'student-validation': 'expected exit 2, empty stdout, and a diagnostic; got exit 0.',
        }.get(args.fault, f'{invalid_row!r}: expected exit 2, got 0.')
        if targeted['returncode'] != 1 or expected_failure not in targeted['stdout']:
            raise RuntimeError(f'public check must reproduce the {args.fault} failure: {targeted}')
        excerpt = failure_diagnostics(log, include_case=True)
        if enrollment:
            excerpt = targeted['stdout'].strip().splitlines()
        excerpts = {'developer-only': excerpt, 'targeted-check': excerpt}
    (output / 'configuration.json').write_text(json.dumps(dict(
        checkpoint=str(checkpoint) if checkpoint else args.checkpoint,
        tree_sha256=digest, verifier_sha256=sha256(verifier.read_bytes()).hexdigest(),
        model=DEFAULT_QWEN, temperature=0, repeats=args.repeats, max_steps=args.max_steps, timeout=args.timeout,
        baseline=baseline, failure_output=excerpts, fault=args.fault, invalid_row=invalid_row, probe_args=probe_args,
        probe_sha256=sha256(probe.read_bytes()).hexdigest() if probe else None,
    ), indent=2))
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
    rows = []
    for repeat in range(1, args.repeats + 1):
        order = tuple(excerpts) if repeat % 2 else tuple(reversed(excerpts))
        for arm in order:
            directory = output / f'{repeat}-{arm}'
            directory.mkdir()
            shutil.copytree(snapshot, workspace, symlinks=True)
            goal = PROMPT.replace('Ballot Report', project)
            prompt = goal + json.dumps(dict(verified=False, checks=checks, failure_output=excerpts[arm]))
            result = run(workspace, prompt, mode='plain', base_url=DEFAULT_GATEWAY, model=DEFAULT_QWEN,
                         api_key=key, max_steps=args.max_steps, timeout_s=args.timeout, temperature=0,
                         log_dir=directory / 'agent', chat_template_kwargs={'enable_thinking': False},
                         allowed_tools={'read', 'grep', 'glob', 'edit', 'write'}, transactional_edits=True,
                         run_tests=lambda remaining: repair_tests(
                             workspace, remaining, probe if arm == 'targeted-check' else None, probe_args, check_name))
            acceptance = verify(workspace, verifier, directory / 'verify.log')
            workspace.rename(directory / 'workspace')
            rows.append(dict(repeat=repeat, arm=arm, acceptance=acceptance,
                             workspace_changed=verification_digest(directory / 'workspace') != digest, **{
                field: result[field] for field in ('stopped', 'steps', 'tokens_in', 'tokens_out', 'wall_s',
                                                   'tools_by_name', 'error')
            }))
            (output / 'results.json').write_text(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
