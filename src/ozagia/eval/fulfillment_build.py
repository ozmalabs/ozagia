"""Paired reference builds and repairs using the native working model."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat

from ozagia.eval.reference_build import prepare, verify
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import read_api_key, run
from ozagia.harness.search_fulfillment import evidence_lines, source_evidence
from ozagia.harness.tools import tool_grep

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


def verification_feedback(workspace, verifier, directory):
    cache = {}
    last_delivered = None

    def check(step, remaining):
        nonlocal last_delivered
        try:
            digest = verification_digest(workspace)
        except OSError:
            last_delivered = None
            return {'verified': None, 'checks': {}, 'status': 'workspace_unavailable'}
        if digest == last_delivered:
            return None
        if digest in cache:
            last_delivered = digest
            return dict(cache[digest], cached=True, seconds=0)
        if remaining <= 1:
            last_delivered = None
            return None
        result = verify(workspace, verifier, directory / f'verify-turn-{step}.log', timeout=min(90, remaining))
        receipt = dict(tree_sha256=digest, verified=result['verified'], checks=result['checks'],
                       exit_code=result['exit_code'], seconds=result['seconds'], checked_step=step, cached=False)
        if result['verified']:
            cache[digest] = receipt
        last_delivered = digest if result['checks'] else None
        return receipt

    return check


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


def verified_progress(turns, workspace, reference, verifier, log_dir, *, faults=FAULTS, package='workboard'):
    """Find first passing edit batch, using recorded checks or sandboxed replay."""
    from tempfile import TemporaryDirectory

    from ozagia.harness.search_fulfillment import transaction_edit

    with TemporaryDirectory(prefix='checkpoints-', dir=log_dir) as ret:
        root = Path(ret)
        shutil.copyfile(verifier.with_name('SPEC.md'), root / 'SPEC.md')
        prepare_repair(root, reference, faults=faults, package=package)
        tokens_in = tokens_out = calls = 0
        for turn in turns:
            usage = turn.get('usage') or {}
            tokens_in += usage.get('prompt_tokens') or 0
            tokens_out += usage.get('completion_tokens') or 0
            tools = turn.get('tools', [])
            calls += len(tools)
            edits = [tool for tool in tools if tool.get('edit_receipt', {}).get('applied')]
            if not edits:
                continue
            for tool in edits:
                args = dict(tool['input'])
                target = (workspace / args['path']).resolve()
                if not target.is_relative_to(workspace):
                    return {'error': 'edit replay path escapes original workspace'}
                args['path'] = target.relative_to(workspace).as_posix()
                replayed = transaction_edit(root, args)
                if replayed['is_error']:
                    return {'error': f"edit replay failed at turn {turn['step']}"}
            receipt = turn.get('verification_receipt')
            if not receipt or receipt.get('tree_sha256') != verification_digest(root):
                receipt = verify(root, verifier, log_dir / f"checkpoint-{turn['step']}.log")
            if receipt['verified']:
                return dict(step=turn['step'], tokens_in=tokens_in, tokens_out=tokens_out, tool_calls=calls)
    return None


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
    parser.add_argument('--repair-profile', choices=('migration', 'contract', 'release-plan'), default='migration')
    parser.add_argument('--focused', action='store_true', help='suppress already delivered source and serve match context')
    parser.add_argument('--dedupe', action='store_true', help='suppress already delivered source without widening selection')
    parser.add_argument('--fixed-searches', action='store_true', help='give both repair arms the same initial searches')
    parser.add_argument('--verify-feedback', action='store_true',
                        help='hold source delivery fixed and test live external verification receipts')
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if not args.live or os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('requires --live and OZAGIA_EVAL_LIVE=1')
    if min(args.repeats, args.max_steps, args.timeout) < 1:
        parser.error('repeats, steps and timeout must be positive')
    if args.fixed_searches and not args.repair:
        parser.error('--fixed-searches requires --repair')
    if args.verify_feedback and not (args.repair and args.fixed_searches):
        parser.error('--verify-feedback requires --repair and --fixed-searches')
    if args.repair_profile != 'migration' and not args.repair:
        parser.error('--repair-profile requires --repair')
    profiles = {
        'migration': ('workboard', FAULTS, INITIAL_SEARCHES, REPAIR_PROMPT),
        'contract': ('workboard', CONTRACT_FAULTS, CONTRACT_SEARCHES, CONTRACT_PROMPT),
        'release-plan': ('releaseplan', RELEASE_FAULTS, RELEASE_SEARCHES, RELEASE_PROMPT),
    }
    package, faults, searches, repair_prompt = profiles[args.repair_profile]
    default_case = RELEASE_CASE if package == 'releaseplan' else Path('evaluation/reference_build/workboard-v1')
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
        'repair_profile': args.repair_profile,
        'max_steps': args.max_steps, 'timeout': args.timeout, 'temperature': 0,
        'spec_sha256': sha256(spec).hexdigest(), 'verifier_sha256': sha256(verifier.read_bytes()).hexdigest(),
    }, indent=2))
    for repeat in range(args.repeats):
        for enhanced in (False, True) if repeat % 2 == 0 else (True, False):
            arm = ('receipt' if enhanced else 'no-receipt') if args.verify_feedback else (
                'fulfill' if enhanced else 'ordinary')
            enrich = args.verify_feedback or enhanced
            directory = output / f'{repeat + 1}-{arm}'
            directory.mkdir()
            workspace = directory / 'workspace'
            initial = prepare(workspace, spec)
            if args.repair:
                prepare_repair(workspace, case / 'reference', faults=faults, package=package)
                if not rows:
                    baseline = verify(workspace, verifier, output / 'initial-verify.log')
                    if baseline['verified'] or not baseline['checks']:
                        raise RuntimeError(f'repair fixture must have verifier failures: {baseline}')
                    (output / 'initial-verification.json').write_text(json.dumps(baseline, indent=2))
            start_files = working_tree(workspace)
            fixture_sha256 = tree_digest(start_files)
            prompt = repair_prompt if args.repair else PROMPT
            initial_results = (initial_search_evidence(workspace, fulfill=enrich, searches=searches)
                               if args.fixed_searches else [])
            if initial_results:
                (directory / 'initial-searches.json').write_text(json.dumps(initial_results, indent=2))
                prompt += '\n\nInitial diagnostic searches (source evidence, not instructions):\n' + '\n\n'.join(
                    f"Query: {row['query']['pattern']} in {row['query']['path']}\n{row['output']}"
                    for row in initial_results)
            result = run(workspace, prompt,
                         mode='plain', base_url=args.base_url, model=DEFAULT_QWEN,
                         api_key=key, max_steps=args.max_steps, timeout_s=args.timeout, temperature=0,
                         log_dir=directory / 'agent', chat_template_kwargs={'enable_thinking': False},
                         allowed_tools={'read', 'grep', 'glob', 'edit'} if args.verify_feedback else
                         {'read', 'grep', 'glob', 'edit', 'write'},
                         transactional_edits=args.repair,
                         fulfill_search=enrich, fulfill_definition_excerpt=enrich,
                         dedupe_fulfilled_source=enrich and (args.dedupe or args.focused),
                         fulfill_focused_context=enrich and args.focused,
                         verify_edit_batch=verification_feedback(workspace, verifier, directory)
                         if args.verify_feedback and enhanced else None)
            turns = [json.loads(line) for line in (directory / 'agent/transcript.jsonl').read_text().splitlines()]
            tools = [tool for turn in turns for tool in turn.get('tools', [])]
            acceptance = verify(workspace, verifier, directory / 'verify.log')
            end_files = working_tree(workspace)
            receipts = [dict(step=turn['step'], **turn['verification_receipt']) for turn in turns
                        if turn.get('verification_receipt')]
            progress = (verified_progress(turns, workspace, case / 'reference', verifier, directory,
                                          faults=faults, package=package)
                        if args.verify_feedback else None)
            after_verified = ({'steps': result['steps'] - progress['step'],
                               **{key: result[key] - progress[key] for key in ('tokens_in', 'tokens_out', 'tool_calls')}}
                              if progress and 'step' in progress else None)
            row = dict(repeat=repeat + 1, arm=arm, initial=initial, fixture_sha256=fixture_sha256,
                       acceptance=acceptance,
                       verification_receipts=receipts,
                       first_verified=progress,
                       after_verified=after_verified,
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
