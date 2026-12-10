import json
import subprocess
from pathlib import Path

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.harness import coordinator as coordinator_module
from ozagia.harness.agent_workflow import AgentWorkflow
from ozagia.harness.roadmap_import import import_roadmap, pinned_excerpts
from ozagia.harness.terminal_workspace import Workspace
from ozagia.harness.workspace_brief import workspace_brief

ROADMAP = '''# Ozma project plan
## Delivery milestones
| **M0 — Clean baseline** | Reproduce CI. | Inventory consumers. |
## Work packages
### R — SDK adoption
| **R1 Baseline and adoption** | Pin the release and verify tests. | Entry work; delivers M0 |
## SDK adoption map
| **Ignored** | Reference only | R1 |
'''


def test_roadmap_import_is_idempotent_and_visible_without_dispatch(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    add_project(tmp_path, 'ozma', 'Ozma', tmp_path)
    root = Path(tmp_path)
    store = OutcomeStore(root)
    ref = 'git:fixture:docs/project-plan.md'
    intent, _ = import_roadmap(store, 'ozma', ROADMAP, ref)
    assert import_roadmap(store, 'ozma', ROADMAP.rstrip('\n'), ref)[0] == intent
    detail = OutcomeStore(root).inspect(intent)
    assert len(detail['work']) == 2 and not detail['attempts']
    assert detail['work'][1]['details']['dependency_notes'] == 'Entry work; delivers M0'
    assert detail['work'][1]['depends_on'] == []
    assert detail['work'][1]['details']['source_ref'] == ref
    workspace = Workspace(root)
    assert '1 milestone · 1 task' in workspace_brief(workspace, workspace.projects())


def test_roadmap_review_uses_pinned_packet_and_does_not_complete_item(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    workspace = Workspace(tmp_path)
    workspace.intent, _ = import_roadmap(workspace.store, 'ozma', ROADMAP, 'git:fixture:docs/project-plan.md')

    def turn(state, exe, options, prompt, emit, **kwargs):
        assert 'Pin the release and verify tests.' in prompt and 'Proof not yet supplied' in prompt
        rules = json.loads(kwargs['env']['OPENCODE_CONFIG_CONTENT'])['agents'][options[-1]]['permissions']
        assert rules == [{'action': '*', 'resource': '*', 'effect': 'deny'}]
        emit('Ozagia', 'Compare the released pin and CI evidence before qualifying the baseline.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    AgentWorkflow(workspace, 'stub', [], lambda *_: None).submit('Review R1: Proof not yet supplied')
    detail = workspace.store.inspect(workspace.intent)
    assert next(row for row in detail['work'] if row['details'].get('roadmap_id') == 'R1')['state'] == 'queued'
    event = next(row['payload']['data'] for row in detail['events'] if row['payload'].get('kind') == 'roadmap.item_review')
    assert event['roadmap_id'] == 'R1' and event['status'] == 'Reported' and event['verified'] is False
    rows = []
    workspace.output = lambda *parts: rows.append(' '.join(map(str, parts)))
    workspace.goal_status()
    assert 'Roadmap review: R1 · Reported · Agent observation, not delivery evidence' in rows


def test_pinned_review_reads_committed_bytes_and_records_sources(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'state'))
    def git(*args):
        return subprocess.check_output(['git', '-C', str(tmp_path), *args], text=True).strip()
    git('init', '-q')
    (tmp_path / 'docs').mkdir()
    evidence = tmp_path / 'docs/schema.json'
    evidence.write_text('Only on line one\n{"version":"pinned"}\n')
    git('add', 'docs/schema.json')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'Contract')
    commit = git('rev-parse', 'HEAD')
    evidence.write_text('{"version":"worktree-only"}\n')
    source = f'git:{commit}:docs/project-plan.md'
    with pytest.raises(ValueError, match='repository-relative'):
        pinned_excerpts(tmp_path, source, ['docs/../secret.json'])
    with pytest.raises(ValueError, match='1–45 lines'):
        pinned_excerpts(tmp_path, source, ['docs/schema.json#L1-L46'])
    with pytest.raises(ValueError, match='exceeds'):
        pinned_excerpts(tmp_path, source, ['docs/schema.json#L3'])
    workspace = Workspace(tmp_path)
    workspace.intent, _ = import_roadmap(workspace.store, 'ozma', ROADMAP, source)
    def turn(state, exe, options, prompt, emit, **kwargs):
        assert '2: ' in prompt and 'pinned' in prompt and 'worktree-only' not in prompt
        assert 'Only on line one' not in prompt
        assert 'Compare the versions' in prompt
        emit('Ozagia', 'The committed source reports version pinned.')
        return 0
    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    AgentWorkflow(workspace, 'stub', [], lambda *_: None).submit('Review R1 using docs/schema.json#L2: Compare the versions')
    detail = workspace.store.inspect(workspace.intent)
    review = next(row['payload']['data'] for row in detail['events'] if row['payload'].get('kind') == 'roadmap.item_review')
    assert review['pinned_sources'] == [dict(path='docs/schema.json', commit=commit,
                                             sha256=pinned_excerpts(tmp_path, source, ['docs/schema.json'])[0]['sha256'],
                                             partial=True, clipped=False, line_start=2, line_end=2)]
    rows = []
    workspace.output = lambda *parts: rows.append(' '.join(map(str, parts)))
    workspace.goal_status()
    assert any('docs/schema.json#L2-L2' in row for row in rows)
