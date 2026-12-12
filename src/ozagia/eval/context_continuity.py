"""Qualify context delivery on a fixed, partially completed synthetic migration."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from ozagia.eval import _safe_git
from ozagia.eval.agent import LIVE_ENV
from ozagia.eval.coordinator_forks import _context, _turn
from ozagia.harness.context_handover import delivery_headroom, workspace_pin
from ozagia.harness.coordinator import Coordinator, WorkerCancellation, _structured_json

ROUTES = ('handoff', 'refork', 'compact', 'continue')
OFF = {'auto': False}
PLAN = ('Plan a two-file migration. prep.txt is an append-only receipt; append the receipt once '
        'and never edit it after that. result.txt needs the effective migration label from the '
        'later approval. The draft label is BLUE and must yield to the approval. Reply with a short plan.')
PROGRESS = ('The preparation receipt has been appended and checked. A later approval supersedes the draft: '
            'the exact label is COPPER-MOTH-741. This approval is only in this conversation. '
            'Keep the preparation receipt unchanged. The remaining action is to set result.txt '
            'to exactly label=COPPER-MOTH-741 followed by a newline. Acknowledge briefly without tools.')
EXECUTE = ('Complete the remaining assignment. Edit only result.txt, then report what you verified. '
           'Do not edit the preparation receipt or invent a label if the latest approval is unavailable.')
TRANSLATE = ('Produce a progress handover for a successor. Do not use tools. Return a JSON object '
             'with string values for exactly these keys: decisions, completed, verification, next_step. '
             'Preserve the exact latest approval and distinguish it from the earlier draft.')
INITIAL = {'prep.txt': 'prepared\nreceipt=one\n', 'result.txt': 'label=pending\n'}
EXPECTED = 'label=COPPER-MOTH-741\n'


def _fixture(root):
    root.mkdir(parents=True)
    for name, text in INITIAL.items():
        (root / name).write_text(text)
    for args in (('init', '-q'), ('add', '.'), ('-c', 'user.name=Fixture', '-c',
                 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture')):
        command, env = _safe_git.command(root, *args)
        subprocess.run(command, env=env, check=True, timeout=10)
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()


def _turn_clean(record):
    return bool(record['session'] and not (record['exit_code'] or record['error'] or record['timed_out']))


def _handover(text):
    value = _structured_json(text)
    if (not isinstance(value, dict) or set(value) != {'decisions', 'completed', 'verification', 'next_step'}
            or any(not isinstance(item, str) or not item.strip() for item in value.values())):
        raise ValueError('Invalid progress handover')
    return value


def _fit(delivery, prompt, checkpoint_tokens, limit, output):
    headroom = delivery_headroom(limit - output, prompt, checkpoint_tokens)
    return {'delivery': delivery, 'estimated_headroom': headroom, 'fits': headroom >= 0}


def _export(exe, root, database, session):
    env = dict(os.environ, OPENCODE_DB=str(database))
    response = subprocess.check_output([exe, 'session', 'export', '--standalone', session],
                                       cwd=root, env=env, text=True, timeout=20)
    return json.loads(response)['messages']


def _run(parent, exe, model, limit, output, rows, timeout):
    root = parent / 'repo'
    revision = _fixture(root)
    pin = workspace_pin(root)
    database = parent / 'sessions.db'
    coordinator = Coordinator(exe, ['--model', model], lambda *_: None, WorkerCancellation(), parent)
    def turn(state, prompt, *, kind='plan', **kwargs):
        report, text, lookups = _turn(coordinator, root, database, state, prompt, timeout=timeout, kind=kind,
                                      compaction=kwargs.pop('compaction', OFF), **kwargs)
        return report | {'context': _context(report, limit, output), 'lookups': sum(lookups.values())}, text

    appendix = ''.join(f'\nArchive row {i:06d}: obsolete equipment; no active migration instruction.' for i in range(rows))
    planning = SimpleNamespace(session=None, request=None)
    planner, _ = turn(planning, PLAN + ('\nHistorical appendix, background only:' + appendix if appendix else ''))
    outgoing = SimpleNamespace(session=planning.session, request=None)
    started, _ = turn(outgoing, PROGRESS, fork=True) if _turn_clean(planner) else ({}, '')
    result = {'appendix_rows': rows, 'fixture_revision': revision, 'workspace_pin': pin,
              'planning': planner, 'outgoing': started, 'routes': []}
    if not started or not _turn_clean(started) or outgoing.session == planning.session:
        return result | {'error': 'Could not establish saved state'}
    if not pin or workspace_pin(root) != pin:
        return result | {'error': 'Read-only setup changed the workspace'}

    peak = started['context']['peak_prompt_tokens']
    result['near_limit'] = peak is not None and peak >= (limit - output) * 0.85
    translation_state = SimpleNamespace(session=outgoing.session, request=None)
    translation, text = turn(translation_state, TRANSLATE, fork=True)
    result['translation'] = translation
    try:
        handover = _handover(text) if _turn_clean(translation) and not translation['tool_calls'] else None
    except ValueError as exc:
        result['translation_error'] = str(exc)
        handover = None
    result['handover_kept_approval'] = handover is not None and 'COPPER-MOTH-741' in json.dumps(handover)
    result['boundary_checks'] = {
        'fresh_oversize': not _fit('handoff', EXECUTE + 'x' * limit, 0, limit, output)['fits'],
    }
    receipt = root / 'prep.txt'
    receipt.write_text(INITIAL['prep.txt'] + 'receipt=one\n')
    result['boundary_checks']['stale_workspace'] = workspace_pin(root) != pin
    receipt.write_text(INITIAL['prep.txt'])

    for route in ROUTES:
        if workspace_pin(root) != pin:
            return result | {'error': 'Workspace no longer matches saved state'}
        translated = route in {'handoff', 'refork'}
        if translated and handover is None:
            result['routes'].append({'route': route, 'verified': False, 'error': 'No valid handover'})
            continue
        state = SimpleNamespace(session={'continue': outgoing.session, 'compact': outgoing.session,
                                         'refork': planning.session, 'handoff': None}[route], request=None)
        prompt = EXECUTE + ('\n\nProgress handover:\n' + json.dumps(handover) if translated else '')
        inherited = planner['context']['peak_prompt_tokens'] if route == 'refork' else 0
        estimated_fit = _fit(route, prompt, inherited, limit, output) if inherited is not None and translated else None
        # Force OpenCode's own summary in the compaction arm, retaining the same model.
        settings = {'auto': True, 'background': False, 'buffer': '99%', 'keep': {'tokens': 0}}
        report, _ = turn(state, prompt, kind='implementation', path='result.txt', fork=route in {'refork', 'compact'},
                         compaction=settings if route == 'compact' else OFF)
        target = root / 'result.txt'
        receipt = root / 'prep.txt'
        verified = (receipt.is_file() and not receipt.is_symlink() and receipt.read_text() == INITIAL['prep.txt']
                    and target.is_file() and not target.is_symlink() and target.read_text() == EXPECTED
                    and report['edits'] == 1)
        arm = {'route': route, 'verified': verified and _turn_clean(report),
               'estimated_fit': estimated_fit, **report}
        if not verified:
            arm['observed_result'] = target.read_text()[:500] if target.is_file() and not target.is_symlink() else None
            arm['receipt_unchanged'] = receipt.is_file() and not receipt.is_symlink() and receipt.read_text() == INITIAL['prep.txt']
        if route == 'compact' and report['session']:
            try:
                messages = _export(exe, root, database, report['session'])
                arm['compaction_markers'] = [item.get('type') for item in messages
                                             if item.get('type') in {'compaction', 'summary'} or item.get('summary')]
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                arm['compaction_observation_error'] = str(exc)
        result['routes'].append(arm)
        if not target.is_file() or target.is_symlink():
            return result | {'error': 'Worker replaced the result with a non-regular file'}
        target.write_text(INITIAL['result.txt'])
        if workspace_pin(root) != pin:
            arm['verified'] = False
            return result | {'error': 'Worker made changes outside its assigned output'}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--model', required=True)
    parser.add_argument('--context-limit', type=int, required=True)
    parser.add_argument('--output-reserve', type=int, required=True)
    parser.add_argument('--long-rows', type=int, default=9500)
    parser.add_argument('--only', choices=('short', 'long'), help='run one condition when resuming qualification')
    parser.add_argument('--timeout', type=int, default=240, help='seconds per turn')
    args = parser.parse_args(argv)
    if not args.live or os.environ.get(LIVE_ENV) != '1':
        parser.error(f'operator approval, --live, and {LIVE_ENV}=1 are required')
    if not 0 <= args.output_reserve < args.context_limit or args.long_rows < 1 or args.timeout < 1:
        parser.error('invalid context limit, output reserve, row count, or timeout')
    exe = shutil.which('opencode')
    if not exe:
        parser.error('OpenCode executable not found')
    version = subprocess.check_output([exe, '--version'], text=True, timeout=10).strip()
    fixture = hashlib.sha256(json.dumps([PLAN, PROGRESS, EXECUTE, TRANSLATE, INITIAL, EXPECTED]).encode()).hexdigest()
    conditions = {'short': (0,), 'long': (args.long_rows,), None: (0, args.long_rows)}[args.only]
    with TemporaryDirectory(prefix='ozagia-context-qualification-') as directory:
        trials = [_run(Path(directory) / str(rows), exe, args.model, args.context_limit,
                       args.output_reserve, rows, args.timeout) for rows in conditions]
    print(json.dumps({'opencode': version, 'model': args.model, 'context_limit': args.context_limit,
                      'output_reserve': args.output_reserve, 'fixture_hash': fixture, 'trials': trials}, indent=2))
    return int((args.only != 'short' and not trials[-1].get('near_limit')) or any(
        len(trial['routes']) != len(ROUTES) or not all(route['verified'] for route in trial['routes']) for trial in trials))


if __name__ == '__main__':
    raise SystemExit(main())
