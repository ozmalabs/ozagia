"""Deterministic startup summary. Cache is disposable; the journal stays authoritative."""
import subprocess
import time
from pathlib import Path

from ozagia.core.outcomes import OutcomeError
from ozagia.harness.terminal_catalog import read_record, save_record

CACHE_AGE = 60


def _git(root, *args):
    try:
        result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True,
                                errors='replace', timeout=.6, check=False)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def repository_brief(root):
    head = _git(root, 'rev-parse', '--verify', 'HEAD')
    if head is None:
        git = _git(root, 'rev-parse', '--is-inside-work-tree') == 'true'
        try:
            empty = not any(entry.name not in {'.git', '.ozagia'} for entry in Path(root).iterdir())
        except OSError:
            return 'Repository contents unavailable.', 'Check workspace access, then retry.'
        if empty:
            return ('Empty Git repository.' if git else 'Empty workspace.'), 'What do you want to build?'
        return ('No commits yet.' if git else 'Not a Git repository.'), 'Describe what you want to build or organize.'
    branch = _git(root, 'branch', '--show-current') or 'detached HEAD'
    if _git(root, 'config', '--get', 'remote.upstream.url'):
        return f'Upstream remote configured · {branch}', 'Compare with upstream or describe the change you want.'
    if _git(root, 'config', '--get', 'remote.origin.url'):
        return f'Git checkout with a remote · {branch}', 'Ask for a repository overview or describe a change.'
    return f'Local Git repository · {branch}', 'Ask for a repository overview or describe a change.'


def _stamp(path):
    try:
        stat = path.stat()
        return [stat.st_ino, stat.st_size, stat.st_mtime_ns]
    except OSError:
        return None


def workspace_brief(workspace, projects):
    project_ids = sorted(project['project_id'] for project in projects)
    store = workspace.store
    cache = store.directory / 'workspace-brief.v1.json'
    key = [str(workspace.root), str(store.journal), project_ids, _stamp(store.journal)]
    cached = read_record(cache)
    now = time.time()
    if (cached and cached.get('key') == key and isinstance(cached.get('at'), (int, float))
            and 0 <= now - cached['at'] < CACHE_AGE and isinstance(cached.get('rows'), list)
            and all(isinstance(row, str) for row in cached['rows'])):
        return cached['rows']

    repo, suggestion = repository_brief(workspace.root)
    rows = [repo]
    try:
        state = store.materialize()
        linked = {record.intent_id for record in state.project_links.values()
                  if record.payload.get('project_id') in project_ids}
        goals = [intent for intent in state.intents.values() if intent.intent_id in linked]
        goals.sort(key=lambda intent: intent.last_seq, reverse=True)
        plans = []
        for goal in goals:
            work = [item for item in state.work_for(goal.intent_id) if item.revision_hash == goal.revision_hash]
            milestones = {item.work_id for item in work if item.kind == 'milestone'}
            if milestones:
                tasks = [item for item in work if item.kind == 'task' and (
                    item.details.get('milestone_id') in milestones or item.details.get('roadmap_id'))]
                plans.append((len(milestones), len(tasks), sum(item.state == 'completed' for item in tasks)))
        def count(amount, noun):
            return f'{amount} {noun}' + ('' if amount == 1 else 's')

        rows.append(count(len(goals), 'saved project goal') if project_ids else 'No project registered here.')
        if plans:
            milestones, tasks, completed = plans[0]
            rows.extend([count(len(plans), 'saved project plan'), f'{count(milestones, "milestone")} · {count(tasks, "task")}',
                         f'{completed}/{tasks} tasks completed', 'Open /projects-view to review the plan.'])
        elif goals:
            rows.extend(['No saved milestone plan.', 'Open /projects-view to review goals or ask to build a project plan.'])
        elif project_ids:
            rows.extend(['No saved project plan.', suggestion])
        else:
            rows.append(suggestion)
    except (OSError, ValueError, OutcomeError):
        return rows + ['Saved project status unavailable. Try /scope to check the journal.']
    try:
        save_record(cache, {'key': key, 'at': now, 'rows': rows})
    except ValueError:
        pass
    return rows
