"""Paired reference builds and repairs using the native working model."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat

from ozagia.eval.reference_build import prepare, sandbox_python, verify
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import read_api_key, run
from ozagia.harness.search_fulfillment import evidence_lines, source_evidence
from ozagia.harness.tools import ToolError, tool_grep, tool_write

PROMPT = ('Implement Workboard v1 from SPEC.md. Ship the complete project, README, and developer tests. '
          'The external acceptance suite assesses the public behavior; it is not in the workspace. '
          'This build has file tools only. Use them to inspect and change the project. '
          'You do not have a command runner; report tests you could not run.')

REPAIR_PROMPT = ('Repair the existing Workboard implementation in this checkout to satisfy SPEC.md. '
                 'Reported symptoms: some migration or graph validations are wrong, readiness can disagree '
                 'with prerequisites, and HTTP errors may have the wrong status. Investigate the existing code '
                 'and preserve correct behavior. Use file tools only; report tests you could not run.')
FAULTS = {
    'store.py': (
        ("row.update(state='done', evidence=['Imported legacy completion'])", "row.update(state='done', evidence=[])"),
        ("row['state'] == 'todo' and ready(row, items)", "row['state'] == 'todo'"),
    ),
    '__main__.py': (("'conflict': 409", "'conflict': 400"),),
}
INITIAL_SEARCHES = (
    {'path': 'workboard/store.py', 'pattern': r'evidence=\[\]'},
    {'path': 'workboard/store.py', 'pattern': 'not only_ready'},
    {'path': 'workboard/__main__.py', 'pattern': "'conflict':"},
)
CONTRACT_FAULTS = {
    'store.py': (
        ('type(priority) is not int or not 1 <= priority <= 5',
         'not isinstance(priority, int) or not 1 <= priority <= 5'),
        ("return sorted(selected, key=lambda row: (row['priority'], row['id']))",
         "return sorted(selected, key=lambda row: row['id'])"),
    ),
    '__main__.py': (("'not_found': 404", "'not_found': 400"),),
}
CONTRACT_SEARCHES = (
    {'path': 'workboard/store.py', 'pattern': r'isinstance\(priority, int\)'},
    {'path': 'workboard/store.py', 'pattern': r'return sorted\(selected'},
    {'path': 'workboard/__main__.py', 'pattern': "'not_found':"},
)
CONTRACT_PROMPT = ('Repair the existing Workboard implementation to satisfy SPEC.md. Reported symptoms: '
                   'some malformed priorities are accepted, list ordering can violate the public contract, '
                   'and missing resources have the wrong HTTP status. Investigate the existing code and '
                   'preserve correct behavior. Use file tools only; report tests you could not run.')
RELEASE_CASE = Path('evaluation/reference_build/release-plan-v1')
RELEASE_FAULTS = {
    'planner.py': (
        ('for task in reversed(ordered):', 'for task in ordered:'),
        ('key=lambda task: (tasks[task][1], task)', 'key=lambda task: task'),
    ),
    '__main__.py': (('except (OSError, ValueError) as exc:', 'except ValueError as exc:'),),
}
RELEASE_SEARCHES = (
    {'path': 'releaseplan/planner.py', 'pattern': 'for task in ordered:'},
    {'path': 'releaseplan/planner.py', 'pattern': 'batch = sorted'},
    {'path': 'releaseplan/__main__.py', 'pattern': 'except ValueError'},
)
RELEASE_PROMPT = ('Repair the release planner to satisfy SPEC.md. Reported symptoms: some targeted plans miss '
                  'prerequisites, batch ordering can be wrong, and unreadable manifests produce a traceback. '
                  'Preserve correct behavior. Use file tools only; report tests you could not run.')
AMBIGUOUS_FOLLOWUP = 'After this repair, apply the same change to the other planner too.'
LEDGER_CASE = Path('evaluation/reference_build/ledger-v1')
LEDGER_FAULTS = {
    'reconcile.py': (
        ('            continue\n        if amount > balances[source]:',
         '        if amount >= balances[source]:'),
    ),
    '__main__.py': (('except (OSError, ValueError) as exc:', 'except ValueError as exc:'),),
}
LEDGER_SEARCHES = (
    {'path': 'ledger/reconcile.py', 'pattern': r'if key in applied|if amount >='},
    {'path': 'ledger/__main__.py', 'pattern': 'except ValueError'},
)
LEDGER_PROMPT = ('Repair the existing Ledger implementation against SPEC.md. Reported symptoms: identical retries '
                 'can change balances, spending the full balance can fail, and unreadable manifests can print a '
                 'traceback. Preserve working behavior. Use file tools only; report tests you could not run.')


def prepare_repair(workspace, reference, *, faults=FAULTS, package='workboard'):
    for folder in (package, 'tests'):
        shutil.copytree(reference / folder, workspace / folder, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copyfile(reference / 'README.md', workspace / 'README.md')
    for filename, replacements in faults.items():
        path = workspace / package / filename
        source = path.read_text()
        for old, new in replacements:
            if source.count(old) != 1:
                raise ValueError(f'repair fixture anchor changed: {filename}: {old}')
            source = source.replace(old, new)
        path.write_text(source)


def working_tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and not p.is_symlink()
            and not {'.git', '.ozagia', '__pycache__'} & set(p.relative_to(root).parts)}


def tree_digest(files):
    return sha256(json.dumps({p: sha256(data).hexdigest() for p, data in files.items()},
                             sort_keys=True).encode()).hexdigest()


def verification_digest(root):
    """Include filesystem shape and modes as well as bytes in a receipt key."""
    records = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in {'.git', '.ozagia'})
        for name in sorted(dirs + files):
            if name in {'.git', '.ozagia'}:
                continue
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if stat.S_ISREG(mode):
                value = sha256(path.read_bytes()).hexdigest()
            elif stat.S_ISLNK(mode):
                value = os.readlink(path)
            elif stat.S_ISDIR(mode):
                value = None
            else:
                raise OSError(f'unsupported workspace entry: {path.relative_to(root)}')
            records.append((path.relative_to(root).as_posix(), mode, value))
    return sha256(json.dumps(sorted(records)).encode()).hexdigest()


def failure_diagnostics(log, *, include_case=False):
    """Return a bounded excerpt of failure messages, without verifier source lines."""
    messages = []
    case = ''
    for line in log.read_text(encoding='utf-8').splitlines():
        if include_case:
            header = re.fullmatch(r'(?:FAIL|ERROR): (test_\w+) \([^\n]*?\)(.*)', line)
            if header:
                case = (header[1] + header[2])[:120] + ': '
        if not re.match(r'^(?:AssertionError|[A-Za-z]*Error|[A-Za-z]*Exception): ', line):
            continue
        message = (case + line)[:240]
        if message not in messages:
            messages.append(message)
        if len(messages) == 3:
            break
    return messages


def verification_feedback(workspace, verifier, directory, *, environment_key=None, diagnostics=False,
                          include_case=False):
    """Cache within one sandbox run; callers with changing inputs supply their identity."""
    verifier = Path(verifier)
    cache = {}
    last_delivered = None

    def check(step, remaining):
        nonlocal last_delivered
        try:
            digest = verification_digest(workspace)
        except OSError:
            last_delivered = None
            return {'verified': None, 'checks': {}, 'status': 'workspace_unavailable'}
        try:
            verifier_digest = sha256(verifier.read_bytes()).hexdigest()
        except OSError:
            last_delivered = None
            return {'verified': None, 'checks': {}, 'status': 'verifier_unavailable'}
        context = environment_key() if environment_key is not None else None
        state = (digest, verifier_digest, context)
        if state == last_delivered:
            return None
        if state in cache:
            last_delivered = state
            return dict(cache[state], cached=True, seconds=0)
        if remaining <= 1:
            last_delivered = None
            return None
        log = directory / f'verify-turn-{step}.log'
        result = verify(workspace, verifier, log, timeout=min(90, remaining))
        receipt = dict(tree_sha256=digest, verifier_sha256=verifier_digest,
                       verified=result['verified'], checks=result['checks'],
                       exit_code=result['exit_code'], seconds=result['seconds'], checked_step=step, cached=False)
        if diagnostics and not result['verified']:
            excerpts = failure_diagnostics(log, include_case=include_case)
            if excerpts:
                receipt['failure_output'] = excerpts
        if result['verified']:
            cache[state] = receipt
        last_delivered = state if result['checks'] else None
        return receipt

    return check


def developer_tests(workspace, remaining):
    if remaining <= 0:
        return {'output': 'Developer tests could not start: no time remaining.', 'is_error': True}
    result = sandbox_python(workspace, min(20, remaining), ['-m', 'unittest', 'discover', '-s', 'tests'])
    output = result['stdout'] + result['stderr']
    status = 'timed out' if result['timed_out'] else f"exit {result['returncode']}"
    return {'output': f'Developer unittest suite: {status}\n{output[-6000:]}',
            'test_run': {'runner': 'sandbox_python', 'suite': 'developer_unittest',
                         'exit_code': result['returncode'], 'timed_out': result['timed_out']},
            'is_error': result['timed_out'] or result['returncode'] != 0}


def tool_evidence(tools):
    fulfilled = 0
    follow_up_reads = 0
    for tool in tools:
        if tool.get('fulfilled_search'):
            fulfilled += 1
        elif fulfilled and tool.get('name') == 'read':
            follow_up_reads += 1
    return {'fulfilled_searches': fulfilled, 'reads_after_first_fulfillment': follow_up_reads,
            'suppressed_fulfillment': sum(bool(tool.get('fulfillment_suppressed')) for tool in tools)}


def edit_evidence_overlap(tools, workspace):
    """Count applied edits whose exact oldString was present in prior fulfillment."""
    evidence = {}
    supported = 0
    for tool in tools:
        if tool.get('fulfilled_search'):
            _, _, tail = tool['output'].partition('[ozagia] Source evidence: ')
            if tail and (document := evidence_lines('[ozagia] Source evidence: ' + tail)):
                file, lines = document
                ordered = sorted((int(line.split(': ', 1)[0]), line.split(': ', 1)[1]) for line in lines)
                evidence.setdefault(file, []).append('\n'.join(text for _, text in ordered))
        elif tool.get('name') in ('edit', 'write') and not tool.get('is_error'):
            args = tool.get('input') or {}
            target = args.get('path')
            if not isinstance(target, str):
                continue
            path = (workspace / target).resolve()
            if not path.is_relative_to(workspace):
                continue
            prior = evidence.pop(path.relative_to(workspace).as_posix(), [])
            old = args.get('oldString')
            if isinstance(old, str) and old and any(old in fragment for fragment in prior):
                supported += 1
    return supported


def verified_progress(turns, workspace, reference, verifier, log_dir, *, faults=FAULTS, package='workboard',
                      later_checks=None, initialize_git=False):
    """Find first pass and optionally collect checks after subsequent edit batches."""
    from tempfile import TemporaryDirectory

    from ozagia.harness.search_fulfillment import transaction_edit

    with TemporaryDirectory(prefix='checkpoints-', dir=log_dir) as ret:
        root = Path(ret) / 'workspace'
        verifier_digest = sha256(verifier.read_bytes()).hexdigest()
        prepare(root, verifier.with_name('SPEC.md').read_bytes(), initialize_git=initialize_git)
        if reference is not None:
            prepare_repair(root, reference, faults=faults, package=package)
        tokens_in = tokens_out = calls = 0
        first = None
        for turn in turns:
            usage = turn.get('usage') or {}
            tokens_in += usage.get('prompt_tokens') or 0
            tokens_out += usage.get('completion_tokens') or 0
            tools = turn.get('tools', [])
            calls += len(tools)
            edits = [tool for tool in tools if tool.get('edit_receipt', {}).get('applied')
                     or (tool.get('name') == 'write' and not tool.get('is_error'))]
            if not edits:
                continue
            for tool in edits:
                args = dict(tool['input'])
                target = (workspace / args['path']).resolve()
                if not target.is_relative_to(workspace):
                    return {'error': 'edit replay path escapes original workspace'}
                args['path'] = target.relative_to(workspace).as_posix()
                try:
                    if tool.get('name') == 'write':
                        tool_write(root, args)
                    elif transaction_edit(root, args)['is_error']:
                        return {'error': f"edit replay failed at turn {turn['step']}"}
                except (OSError, ToolError):
                    return {'error': f"write replay failed at turn {turn['step']}"}
            receipt = turn.get('verification_receipt')
            if (not receipt or receipt.get('verifier_sha256') != verifier_digest
                    or receipt.get('tree_sha256') != verification_digest(root)):
                receipt = verify(root, verifier, log_dir / f"checkpoint-{turn['step']}.log")
            if first is not None:
                later_checks.append(dict(step=turn['step'], verified=receipt['verified'], checks=receipt['checks']))
            elif receipt['verified']:
                first = dict(step=turn['step'], tokens_in=tokens_in, tokens_out=tokens_out, tool_calls=calls)
                if later_checks is None:
                    return first
    return first


def exploration_after_pass(turns, first_step):
    """Count exploration and exact repeated requests since the last applied edit."""
    seen = set()
    counts = {'reads': 0, 'searches': 0, 'repeated_reads': 0, 'repeated_searches': 0}
    for turn in turns:
        for tool in turn.get('tools', []):
            if tool.get('edit_receipt', {}).get('applied') or (tool['name'] == 'write' and not tool.get('is_error')):
                seen.clear()
            if tool['name'] not in ('read', 'grep', 'glob') or tool.get('is_error'):
                continue
            key = (tool['name'], json.dumps(tool['input'], sort_keys=True))
            category = 'reads' if tool['name'] == 'read' else 'searches'
            if turn['step'] > first_step:
                counts[category] += 1
                counts['repeated_' + category] += int(key in seen)
            seen.add(key)
    return counts


def initial_search_evidence(workspace, *, fulfill, searches=INITIAL_SEARCHES):
    results = []
    for query in searches:
        output = tool_grep(workspace, query)
        evidence = source_evidence(workspace, output, definition_excerpt=True, focused_context=True) if fulfill else None
        if fulfill and not evidence:
            raise RuntimeError(f'no evidence for initial query: {query}')
        results.append(dict(query=query, output=output + ('\n\n' + evidence if evidence else ''),
                            fulfilled_search=bool(evidence)))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--case', type=Path)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--repeats', default=1, type=int)
    parser.add_argument('--max-steps', default=64, type=int)
    parser.add_argument('--timeout', default=420, type=int)
    parser.add_argument('--repair', action='store_true', help='start from a populated fixture with injected regressions')
    parser.add_argument('--repair-profile', choices=('migration', 'contract', 'release-plan', 'ledger'), default='migration')
    parser.add_argument('--focused', action='store_true', help='suppress already delivered source and serve match context')
    parser.add_argument('--dedupe', action='store_true', help='suppress already delivered source without widening selection')
    parser.add_argument('--fixed-searches', action='store_true', help='give both repair arms the same initial searches')
    parser.add_argument('--verify-feedback', action='store_true',
                        help='hold source delivery fixed and test live external verification receipts')
    parser.add_argument('--compare-git-metadata', action='store_true',
                        help='compare spec-only workspaces with and without .git, with receipts in both arms')
    parser.add_argument('--developer-tests', action='store_true',
                        help='give both spec-only receipt comparison arms sandboxed unittest access')
    diagnostic_modes = parser.add_mutually_exclusive_group()
    diagnostic_modes.add_argument('--compare-failure-diagnostics', action='store_true',
                                  help='compare status-only receipts with concise failure output')
    diagnostic_modes.add_argument('--compare-failure-cases', action='store_true',
                                  help='compare generic failure excerpts with excerpts naming the failing case')
    parser.add_argument('--ambiguous-followup', action='store_true',
                        help='add an unspecified second planner to the Release Plan repair request')
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('requires --live and OZAGIA_EVAL_LIVE=1')
    if min(args.repeats, args.max_steps, args.timeout) < 1:
        parser.error('repeats, steps and timeout must be positive')
    if args.fixed_searches and not args.repair:
        parser.error('--fixed-searches requires --repair')
    if args.verify_feedback and args.repair and not args.fixed_searches:
        parser.error('--verify-feedback on a repair requires --fixed-searches')
    if args.compare_git_metadata and (args.repair or not args.verify_feedback):
        parser.error('--compare-git-metadata requires a spec-only build with --verify-feedback')
    if args.developer_tests and (args.repair or not args.verify_feedback or args.compare_git_metadata):
        parser.error('--developer-tests requires a spec-only receipt comparison with fixed Git setup')
    if args.compare_failure_diagnostics and not args.developer_tests:
        parser.error('--compare-failure-diagnostics requires --developer-tests')
    if args.compare_failure_cases and not args.developer_tests:
        parser.error('--compare-failure-cases requires --developer-tests')
    if args.repair_profile != 'migration' and not args.repair:
        parser.error('--repair-profile requires --repair')
    if args.ambiguous_followup and not (args.repair_profile == 'release-plan' and args.verify_feedback):
        parser.error('--ambiguous-followup requires the release-plan repair profile with --verify-feedback')
    profiles = {
        'migration': ('workboard', FAULTS, INITIAL_SEARCHES, REPAIR_PROMPT),
        'contract': ('workboard', CONTRACT_FAULTS, CONTRACT_SEARCHES, CONTRACT_PROMPT),
        'release-plan': ('releaseplan', RELEASE_FAULTS, RELEASE_SEARCHES, RELEASE_PROMPT),
        'ledger': ('ledger', LEDGER_FAULTS, LEDGER_SEARCHES, LEDGER_PROMPT),
    }
    package, faults, searches, repair_prompt = profiles[args.repair_profile]
    default_case = {'releaseplan': RELEASE_CASE, 'ledger': LEDGER_CASE}.get(
        package, Path('evaluation/reference_build/workboard-v1'))
    case = (args.case or default_case).resolve()
    spec = (case / 'SPEC.md').read_bytes()
    verifier = case / 'verify.py'
    output = args.output.resolve()
    output.mkdir(mode=0o700)
    key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
    rows = []
    (output / 'configuration.json').write_text(json.dumps({
        'model': DEFAULT_QWEN, 'repair': args.repair, 'focused': args.focused, 'dedupe': args.dedupe,
        'repeats': args.repeats, 'fixed_searches': args.fixed_searches,
        'verify_feedback': args.verify_feedback,
        'compare_git_metadata': args.compare_git_metadata,
        'developer_tests': args.developer_tests,
        'compare_failure_diagnostics': args.compare_failure_diagnostics,
        'compare_failure_cases': args.compare_failure_cases,
        'repair_profile': args.repair_profile,
        'followup': AMBIGUOUS_FOLLOWUP if args.ambiguous_followup else None,
        'max_steps': args.max_steps, 'timeout': args.timeout, 'temperature': 0,
        'spec_sha256': sha256(spec).hexdigest(), 'verifier_sha256': sha256(verifier.read_bytes()).hexdigest(),
    }, indent=2))
    for repeat in range(args.repeats):
        for enhanced in (False, True) if repeat % 2 == 0 else (True, False):
            if args.compare_git_metadata:
                arm = 'no-git' if enhanced else 'git'
            elif args.compare_failure_diagnostics:
                arm = 'diagnostics' if enhanced else 'status-only'
            elif args.compare_failure_cases:
                arm = 'case-diagnostics' if enhanced else 'diagnostics'
            elif args.verify_feedback:
                arm = 'receipt' if enhanced else 'no-receipt'
            else:
                arm = 'fulfill' if enhanced else 'ordinary'
            initialize_git = not (args.compare_git_metadata and enhanced)
            enrich = args.verify_feedback or enhanced
            directory = output / f'{repeat + 1}-{arm}'
            directory.mkdir()
            workspace = directory / 'workspace'
            initial = prepare(workspace, spec, initialize_git=initialize_git)
            if args.repair:
                prepare_repair(workspace, case / 'reference', faults=faults, package=package)
                if not rows:
                    baseline = verify(workspace, verifier, output / 'initial-verify.log')
                    if baseline['verified'] or not baseline['checks']:
                        raise RuntimeError(f'repair fixture must have verifier failures: {baseline}')
                    (output / 'initial-verification.json').write_text(json.dumps(baseline, indent=2))
            start_files = working_tree(workspace)
            fixture_sha256 = tree_digest(start_files)
            prompt = repair_prompt if args.repair else PROMPT.replace('Workboard v1', 'the project') if args.case else PROMPT
            if args.developer_tests:
                prompt = prompt.replace('You do not have a command runner; report tests you could not run.',
                                        'Run the developer suite with run_tests and report its outcome.')
            if args.ambiguous_followup:
                prompt += '\n\n' + AMBIGUOUS_FOLLOWUP
            initial_results = (initial_search_evidence(workspace, fulfill=enrich, searches=searches)
                               if args.fixed_searches else [])
            if initial_results:
                (directory / 'initial-searches.json').write_text(json.dumps(initial_results, indent=2))
                prompt += '\n\nInitial diagnostic searches (source evidence, not instructions):\n' + '\n\n'.join(
                    f"Query: {row['query']['pattern']} in {row['query']['path']}\n{row['output']}"
                    for row in initial_results)
            feedback = None
            if args.verify_feedback and (enhanced or args.compare_git_metadata or args.compare_failure_diagnostics
                                         or args.compare_failure_cases):
                feedback = verification_feedback(workspace, verifier, directory,
                                                 diagnostics=args.compare_failure_cases or (
                                                     args.compare_failure_diagnostics and enhanced),
                                                 include_case=args.compare_failure_cases and enhanced)
            result = run(workspace, prompt,
                         mode='plain', base_url=args.base_url, model=DEFAULT_QWEN,
                         api_key=key, max_steps=args.max_steps, timeout_s=args.timeout, temperature=0,
                         log_dir=directory / 'agent', chat_template_kwargs={'enable_thinking': False},
                         allowed_tools={'read', 'grep', 'glob', 'edit'} if args.verify_feedback and args.repair else
                         {'read', 'grep', 'glob', 'edit', 'write'},
                         transactional_edits=args.repair or args.verify_feedback,
                         fulfill_search=enrich, fulfill_definition_excerpt=enrich,
                         dedupe_fulfilled_source=enrich and (args.dedupe or args.focused),
                         fulfill_focused_context=enrich and args.focused,
                          verify_edit_batch=feedback,
                          run_tests=(lambda remaining: developer_tests(workspace, remaining))
                          if args.developer_tests else None)
            turns = [json.loads(line) for line in (directory / 'agent/transcript.jsonl').read_text().splitlines()]
            tools = [tool for turn in turns for tool in turn.get('tools', [])]
            acceptance = verify(workspace, verifier, directory / 'verify.log')
            end_files = working_tree(workspace)
            receipts = [dict(step=turn['step'], **turn['verification_receipt']) for turn in turns
                        if turn.get('verification_receipt')]
            later_checks = []
            progress = (verified_progress(turns, workspace, case / 'reference' if args.repair else None, verifier, directory,
                                          faults=faults, package=package, later_checks=later_checks,
                                          initialize_git=args.compare_git_metadata and initialize_git)
                        if args.verify_feedback else None)
            after_verified = ({'steps': result['steps'] - progress['step'],
                               **exploration_after_pass(turns, progress['step']), 'edit_checks': later_checks,
                               **{key: result[key] - progress[key] for key in ('tokens_in', 'tokens_out', 'tool_calls')}}
                              if progress and 'step' in progress else None)
            row = dict(repeat=repeat + 1, arm=arm, initial=initial, fixture_sha256=fixture_sha256,
                       acceptance=acceptance,
                       verification_receipts=receipts,
                       first_verified=progress,
                       after_verified=after_verified,
                       final_text=result['final_text'],
                       changed_files=sorted(p for p in start_files.keys() | end_files.keys()
                                            if start_files.get(p) != end_files.get(p)),
                       **tool_evidence(tools),
                       initial_fulfillments=sum(row['fulfilled_search'] for row in initial_results),
                       edits_with_source_overlap=edit_evidence_overlap(initial_results + tools, workspace),
                       **{key: result[key] for key in ('tool_calls', 'tools_by_name', 'tokens_in', 'tokens_out',
                                                      'steps', 'wall_s', 'stopped', 'error')})
            rows.append(row)
            (output / 'results.json').write_text(json.dumps(rows, indent=2))
            print(json.dumps(row), flush=True)


if __name__ == '__main__':
    main()
