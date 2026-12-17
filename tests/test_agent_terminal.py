"""Exercise the terminal with a headless backend, without a live provider."""
import curses
import json
import errno
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import sys
import termios
import time
from types import SimpleNamespace
from hashlib import sha256
from pathlib import Path

import pytest

from ozagia.harness import terminal
from ozagia.harness.agent_workflow import AgentWorkflow
from ozagia.harness import coordinator as coordinator_module
from ozagia.harness.coordinator import Assignment, Continuation, Coordinator, Plan, WorkerCancellation
from ozagia.harness.coordinator_admission import Admission, forecast_for_goal, recorded_duration, review_if_needed
from ozagia.core.project_registry import add_project
from ozagia.core.outcomes import OutcomeStore
from ozagia.harness.terminal_catalog import Catalog
from ozagia.harness.terminal_layout import WorkspaceLayout
from ozagia.harness.terminal_project_plan import is_project_plan_request, parse_proposal, record_plan
from ozagia.harness.terminal_reports import implementation_lines, report_lines
from ozagia.harness.workspace_brief import repository_brief, workspace_brief
from ozagia.harness.terminal_screen import Screen
from ozagia.harness.terminal_workspace import Workspace
from ozagia.integrations.outcomes.tracker import TrackerError, TrackerItem


def test_activity_signals_follow_running_workers_and_respect_reduced_motion(monkeypatch):
    screen = Screen.__new__(Screen)
    screen.worker = True
    screen.cancellation = SimpleNamespace(requested=False)
    screen.task_workers = {'active', 'done'}
    screen.workers = {'done': ('Review', 'Finished', '', None),
                      'active': ('Write', 'Running', 'editing', None)}
    screen.worker_counts = {'active': (4, 1)}
    screen.worker_changes = {'active': ['notes.md']}
    screen.worker_signal_at = {}
    screen.working_accent = 0
    screen.activity_phase = ''
    screen.animate = True
    monkeypatch.setattr(time, 'monotonic', lambda: 1.0)
    first = [line for line, _ in screen.activity_rows(48)[0]]
    monkeypatch.setattr(time, 'monotonic', lambda: 1.2)
    second = [line for line, _ in screen.activity_rows(48)[0]]
    assert first[2] != second[2]
    assert first[1] == '├─ Write · Running'
    assert first[-2:] == second[-2:]
    assert any('Edit reported: notes.md' in line for line in first)
    screen.update_worker_counts('active', 5, 1)
    assert '█' in screen.activity_rows(48)[0][2][0]
    screen.cancellation.requested = True
    assert all('█' not in line for line, _ in screen.activity_rows(48)[0])
    screen.cancellation.requested = False
    screen.animate = False
    assert set(screen.activity_signal(12, 0)) == {'─'}
    screen.worker = False
    assert all('█' not in line for line, _ in screen.activity_rows(48)[0])


@pytest.mark.parametrize('width', [48, 80, 128])
def test_full_screen_terminal(tmp_path, width, monkeypatch):
    backend = tmp_path / 'backend'
    backend.write_text(f'''#!{sys.executable}
import json, sys, time
text = sys.stdin.read()
if text.startswith('Plan the requested outcome'):
    assert '--agent' in sys.argv and sys.argv[-1].endswith('-plan')
    if 'Request:\\nstop me' in text:
        time.sleep(30)
    plan = {{'goal': 'Find the source', 'workers': [{{'title':'Inspect A','task':'Read A', 'steps':8}},
            {{'title':'Inspect B','task':'Read B'}}], 'follow_up':{{'title':'Cross-check','task':'Compare the reports'}}}}
    if 'Request:\\nfind source' in text:
        plan['workers'][0]['steps'] = 4
    elif 'Request:\\nfix logo' in text:
        plan = {{'goal':'Deliver the requested outcome', 'kind':'implementation',
                 'workers':[{{'title':'Restore the Ozma logo in the header', 'task':'Edit fixture'}}]}}
    else:
        plan['boundary'] = 'Requires external access.'
    print(json.dumps({{'type':'text','part':{{'text':json.dumps(plan)}}}}), flush=True)
elif text.startswith('Investigate and report findings'):
    assert '--agent' in sys.argv and not sys.argv[-1].endswith('-plan')
    print(json.dumps({{'type':'tool_use','part':{{'tool':'read','state':{{'title':'worker private trace', 'status':'completed'}}}}}}), flush=True)
    print(json.dumps({{'type':'text','sessionID':'ses_worker','part':{{'text':'Finding at fixture.py:1'}}}}), flush=True)
elif text.startswith('Implement the requested change'):
    def send(kind, part):
        print(json.dumps({{'type':kind, 'part':part}}), flush=True)
    send('text', {{'text':"I'll start by reading the files."}})
    send('tool_use', {{'tool':'edit', 'state':{{'title':'fixture.py', 'status':'completed'}}}})
    time.sleep(0.6)
    send('text', {{'text':'## Summary\\nRepaired the logo header.'}})
elif text.startswith('Inspect repository documentation and source'):
    proposal = {{'goal':'Prepare the release', 'milestones':[{{'title':'Release readiness',
                 'tasks':[{{'title':'Run smoke tests', 'detail':'Record the results.'}}]}}]}}
    print(json.dumps({{'type':'text','part':{{'text':json.dumps(proposal)}}}}), flush=True)
else:
    raise AssertionError('Ordinary requests must not bypass coordination')
''')
    backend.chmod(0o755)
    workspace = tmp_path / 'repo'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), '-c', 'user.name=Fixture', '-c',
                    'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture', '--allow-empty'], check=True)
    state = tmp_path / 'state'
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(state))
    add_project(workspace, 'fixture', 'Fixture', workspace, state_dir=state / 'outcomes')
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 27, width, 0, 0))
    env = dict(os.environ, TERM='xterm-256color', OZAGIA_STATE_DIR=str(state),
               PYTHONPATH=str(Path(terminal.__file__).resolve().parents[2]))
    if width == 48:
        env['NO_COLOR'] = '1'
    else:
        env.pop('NO_COLOR', None)
    proc = subprocess.Popen([sys.executable, '-m', 'ozagia.harness.terminal', str(backend)],
                            cwd=workspace, stdin=slave, stdout=slave, stderr=slave, env=env)
    os.close(slave)
    output = bytearray()

    def until(text):
        deadline = time.monotonic() + 5
        while text not in output and time.monotonic() < deadline:
            if select.select([master], [], [], .1)[0]:
                try:
                    output.extend(os.read(master, 65536))
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
        assert text in output, bytes(output)[-1500:]

    def click(x, y):
        os.write(master, f'\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m'.encode())

    try:
        until(b'What would you like to do?')
        until(b'WORKLOG')
        until(b'STATUS')
        until(b'[Project]')
        until(b'Goal: None set')
        if width >= 96:
            until(b'PROJECTS')
            until(b'Registered workspace')
        else:
            until(b'ozAGIa \xc2\xb7 Ozma   /   Fixture')
        until('┘'.encode())
        for color in (b'32', b'33', b'35', b'36'):
            if color == b'32' or width == 48:
                assert b'\x1b[' + color + b'm' not in output
            else:
                until(b'\x1b[' + color + b'm')
        assert output.index(b'Goal: None set') < output.index(b'STATUS') < output.index(b'WORKLOG')
        assert output.index(b'WORKLOG') < output.index(b'What would you like to do?')
        for corner in '┌┐├┤└┘':
            assert corner.encode() in output
        assert b'\x1b[?1049h' in output
        if width == 80:
            click(25, 6)
            until(b'No agent activity yet.')
            output.clear()
            click(16, 6)
            until(b'What would you like to do?')
        os.write(master, b'Check the progress of the TUI icon work\r')
        until(b'No matching active saved goal')
        os.write(master, b'/')
        until(b'Enter select')
        os.write(master, b'\x1b')
        os.write(master, b'\x1b[200~one\ntwo\x1b[201~')
        until(b'two')
        assert b'multiline received' not in output
        os.write(master, b'\r')
        until(b'Needs a scope decision')
        until(b'No workers started')
        os.write(master, b'\x0f')
        until(b'Inspect A')
        os.write(master, b'\x0f')
        if width == 80:
            fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack('HHHH', 10, 48, 0, 0))
            proc.send_signal(signal.SIGWINCH)
            until('Resize to 34×13'.encode())
            output.clear()
            fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack('HHHH', 27, width, 0, 0))
            proc.send_signal(signal.SIGWINCH)
            until('ozAGIa · Ozma'.encode())
        os.write(master, b'stop me\r')
        until(b'stop me')
        until(b'Working')
        os.write(master, b'\x1b')
        until(b'Request interrupted.')
        output.clear()
        os.write(master, b'find source\r')
        until(b'Continue now')
        assert b'TOOL REPORT' not in output
        assert b'worker private trace' not in output
        assert len(list(state.glob('outcomes/coordinator-workers/*.json'))) == 2
        os.write(master, b'\r')
        until(b'Continue: Cross-check')
        until(b'Cross-check \xc2\xb7 Reported')
        os.write(master, b'\x14')
        until(b'[Agents]')
        until(b'1 calls \xc2\xb7 0 edits')
        os.write(master, b'\x17')
        until(b'WORKER SESSIONS')
        until(b'Session: ses_worker')
        until(b'Tool: read')
        assert len(list(state.glob('outcomes/coordinator-workers/*.json'))) == 3
        journal = OutcomeStore(workspace, state_dir=state / 'outcomes').materialize()
        assert len(journal.intents) == 1
        goal = next(iter(journal.intents.values())).summary()
        assert goal['requested_outcome'] == 'find source'
        assert goal['interpretation'] == 'Find the source'
        assert len(journal.attempts) == 3
        assert all(attempt.outcome == 'succeeded' for attempt in journal.attempts.values())
        os.write(master, b'\x1b\x14')
        until(b'[Activity]')
        until(b'Coordinator \xc2\xb7 Idle')
        os.write(master, b'\x14')
        until(b'[Project]')
        output.clear()
        os.write(master, b'fix logo\r')
        until(b'Implementation agent')
        until(b'1 calls \xc2\xb7 1 edits')
        if width != 48:
            until(b'\x1b[32m')
        else:
            assert b'\x1b[32m' not in output
        until(b'Repaired the logo header.')
        assert b'Restore the Ozma logo in the header' in output
        assert b'Deliver the requested outcome' not in output
        assert b"I'll start by reading the files." not in output
        assert b'AGENT-REPORTED CHANGES' not in output
        assert b'Edit reported: fixture.py' not in output
        assert b'IMPLEMENTATION AGENT REPORT' in output
        os.write(master, b'\x14')
        until(b'Edit reported: fixture.py')
        output.clear()
        os.write(master, b'/activity\r')
        until(b'[Activity]')
        os.write(master, b'\x1b[6~')
        until(b'Edit reported: fixture.py')
        os.write(master, b'\t')
        until(b'Enter Open')
        os.write(master, b'n')
        until(b'New session attached')
        os.write(master, b'Build a project plan\r')
        until(b'1 milestones')
        current = OutcomeStore(workspace, state_dir=state / 'outcomes').materialize()
        assert {item.title for item in current.work.values() if item.kind in {'milestone', 'task'}} == {
            'Release readiness', 'Run smoke tests',
        }
        os.write(master, b'/exit\r')
        until(b'\x1b[?1049l')
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
        os.close(master)


def test_transcript_headings_only_change_when_the_visible_role_changes():
    screen = Screen.__new__(Screen)
    screen.accent = 7
    screen.worker = None
    screen.messages = [('Coordinator', 'Planning'), ('Backend', 'Hidden'),
                       ('Coordinator', 'Checking\nresults'), ('Status', 'Ready'),
                       ('Status', 'No errors'), ('Coordinator', 'Done')]
    assert [text for text, _ in screen.transcript_rows(80)] == [
        'COORDINATOR', 'Planning', 'Checking', 'results', '',
        'STATUS', 'Ready', 'No errors', '', 'COORDINATOR', 'Done',
    ]
    screen.worker = object()
    screen.active_task = screen.messages[0]
    screen.cancellation = None
    screen.working_accent = 9
    rows = screen.transcript_rows(80)
    assert rows[2][0][0] in '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
    assert rows[2][0].endswith('Working…') and rows[2][1] == 9


def test_workspace_layout_keeps_worklog_and_composer_available():
    assert WorkspaceLayout.fit(24, 1, status_rows=2) == WorkspaceLayout(2, 5, 20, 21)
    assert WorkspaceLayout.fit(24, 3, status_rows=8) == WorkspaceLayout(2, 11, 18, 19)
    assert WorkspaceLayout.fit(13, 1, status_rows=8) == WorkspaceLayout(2, 5, 9, 10)


def test_project_plan_report_points_to_artifact_instead_of_pasting_markdown(tmp_path):
    path = tmp_path / 'docs/plans/roadmap.md'
    path.parent.mkdir(parents=True)
    path.write_text('# Roadmap\n\n## 1. Release sequencing\n\n## 2. Next steps\n')
    answer = 'Wrote `docs/plans/roadmap.md`.\n## Changed files\n| File | Change |\n' + 'x' * 3000
    assert implementation_lines(tmp_path, answer)[:3] == [
        'Plan document: docs/plans/roadmap.md',
        'Covers: Release sequencing; Next steps',
        'Plan document only. Milestones and tasks were not imported into project records.',
    ]
    assert report_lines('## Summary\n| Table |\n---\n**Restored** the `logo`.') == ['Restored the logo.']


def test_workspace_brief_uses_cache_until_project_journal_changes(tmp_path, monkeypatch):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    assert repository_brief(tmp_path) == ('Empty Git repository.', 'What do you want to build?')
    workspace = Workspace(tmp_path)
    add_project(tmp_path, 'example', 'Example', tmp_path)
    assert 'No saved project plan.' in workspace_brief(workspace, workspace.projects())
    monkeypatch.setattr('ozagia.harness.workspace_brief.repository_brief', lambda _: pytest.fail('cache missed'))
    assert 'No saved project plan.' in workspace_brief(workspace, workspace.projects())
    monkeypatch.setattr('ozagia.harness.workspace_brief.repository_brief', lambda _: ('Git checkout.', 'Inspect it.'))
    intent = workspace.store.submit_intent('Build a project plan')['intent_id']
    record_plan(workspace.store, intent, 'example', ('Release', [('Prepare release', [('Smoke test', 'Record results.')])]))
    rows = workspace_brief(workspace, workspace.projects())
    assert '1 saved project plan' in rows and '1 milestone · 1 task' in rows


@pytest.mark.parametrize('client', ['backend', 'line'])
def test_plain_language_project_plan_records_native_work_without_starting_it(tmp_path, monkeypatch, client):
    request = 'Review the repo and documentation and build a project plan'
    assert is_project_plan_request(request)
    assert not is_project_plan_request('Create a project plan as a Markdown document')
    workspace = Workspace(tmp_path)
    add_project(tmp_path, 'example', 'Example', tmp_path)
    answer = json.dumps({'goal': 'Prepare the next release', 'milestones': [
        {'title': 'Release readiness', 'tasks': [{'title': 'Run smoke tests', 'detail': 'Record the results.'}]},
    ]})
    def batch(self, assignments, *, kind, admission, **_kwargs):
        assert kind == 'project-plan' and admission and assignments[0].task == request
        return [('Build plan', 'Reported', answer, 'worker')]
    monkeypatch.setattr(Coordinator, 'batch', batch)
    if client == 'line':
        monkeypatch.chdir(tmp_path)
        inputs = iter([request, '/exit'])
        monkeypatch.setattr('builtins.input', lambda _: next(inputs))
        monkeypatch.setattr(terminal, 'Workspace', lambda _: workspace)
        assert terminal.main(['stub']) == 0
    else:
        AgentWorkflow(workspace, 'stub', [], lambda *_: None).submit(request)
    intent = workspace.intent
    assert record_plan(workspace.store, intent, 'example', parse_proposal(answer)) == (1, 1)
    detail = workspace.store.inspect(intent)
    assert [link['project_id'] for link in detail['project_links']] == ['example']
    assert {row['kind'] for row in detail['work']} == {'task', 'milestone'}
    assert all(row['state'] == 'queued' for row in detail['work'])
    assert detail['attempts'] == []


def test_saved_goal_recovers_specific_label_from_legacy_plan(tmp_path):
    screen = Screen.__new__(Screen)
    screen.workspace = Workspace(tmp_path)
    screen.workspace_goal = None
    store = screen.workspace.store
    request = 'Could we get the Ozma logo back?'
    intent = store.submit_intent(request, interpretation='Deliver the requested outcome')['intent_id']
    screen.workspace.intent = intent
    revision = store.inspect(intent)['intent']['revision_hash']
    store.append_event(intent, 'terminal.coordinator_plan', {
        'request': request, 'outcome': 'Deliver the requested outcome', 'kind': 'implementation',
        'workers': [{'title': 'Restore the Ozma header logo', 'task': 'Edit header', 'steps': 4}],
        'follow_up': None, 'workspace_revision': None,
    }, expected_revision_hash=revision)
    screen.load_project_status()
    assert screen.display_goal == 'Restore the Ozma header logo'
    assert store.inspect(intent)['intent']['requested_outcome'] == request


def test_mouse_folds_plan_scrolls_worklog_and_opens_agent(monkeypatch):
    screen = Screen.__new__(Screen)
    screen.work_tab = 'Agents'
    screen.question = screen.palette = screen.worker_view = screen.navigation = False
    screen.plan_open = False
    screen.scroll = 0
    screen.workers = {'first': (), 'second': ()}
    screen.mouse_targets = {'plan': (0, 3, 60, 4), 'worklog': (0, 8, 60, 20),
                            ('agent', 'second', 10): (0, 10, 60, 11)}
    monkeypatch.setattr(screen, 'pause', lambda: None)
    monkeypatch.setattr(screen, 'open_workers', lambda: setattr(screen, 'worker_view', True))
    mouse = iter([(0, 4, 3, 0, curses.BUTTON1_CLICKED), (0, 4, 10, 0, curses.BUTTON4_PRESSED),
                  (0, 4, 10, 0, curses.BUTTON1_CLICKED)])
    monkeypatch.setattr(curses, 'getmouse', lambda: next(mouse))
    screen.mouse()
    assert screen.plan_open
    screen.mouse()
    assert screen.scroll == 3
    screen.mouse()
    assert screen.worker_view and screen.worker_selection == 1


def test_planner_reassembles_split_json_and_reports_empty_or_failed_turns(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)
    events = []

    def turn(state, exe, options, prompt, emit, **kwargs):
        config = json.loads(kwargs['env']['OPENCODE_CONFIG_CONTENT'])['agents'][options[-1]]
        assert config['steps'] == 2
        assert config['permissions'] == [{'action': '*', 'resource': '*', 'effect': 'deny'}]
        for kind, text in events:
            emit(kind, text)
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    events[:] = [('Ozagia', '```JSON\n{"goal":"Check pro'),
                 ('Ozagia', 'gress","workers":[{"title":"Inspect","task":"Read notes"}]}\n```')]
    assert coordinator.plan('Check progress').goal == 'Check progress'
    events[:] = [('Ozagia', 'Here is the plan.\n```json\n'
                 '{"goal":"Review icons","workers":[{"title":"Inspect","task":"Read notes"}]}\n```')]
    assert coordinator.plan('Review icons').goal == 'Review icons'
    events[:] = [('Ozagia', '```json\n{"goal":"Review icons","kind":"estimate|implementation|investigation",'
                 '"workers":[{"title":"Inspect","task":"Read notes"}]}\n```')]
    with pytest.raises(ValueError, match='Unknown requested outcome'):
        coordinator.plan('Review icons')
    events[:] = [('Agent error', 'provider detail')]
    with pytest.raises(ValueError, match='could not finish the decision turn'):
        coordinator.plan('Check progress')
    events.clear()
    with pytest.raises(ValueError, match='returned no text'):
        coordinator.plan('Check progress')

    def length_limited(state, exe, options, prompt, emit, *, finish_reasons, **kwargs):
        finish_reasons.append('length')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', length_limited)
    with pytest.raises(ValueError, match='finish reason: length'):
        coordinator.plan('Check progress')
    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    events[:] = [('Ozagia', 'Here is my plan. {}')]
    with pytest.raises(ValueError, match='No workers started'):
        coordinator.plan('Check progress')


def test_local_workers_can_inspect_status_but_do_not_get_unrestricted_shell(tmp_path):
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)
    for kind in ('investigation', 'implementation'):
        rules = json.loads(coordinator.environment('worker', 4, kind=kind)[
            'OPENCODE_CONFIG_CONTENT'])['agents']['worker']['permissions']
        shell = [rule for rule in rules if rule['action'] == 'shell']
        assert shell == [{'action': 'shell', 'resource': 'git -c core.fsmonitor=false --no-optional-locks status --short',
                          'effect': 'allow'}]


def test_planner_retries_scope_only_multi_stage_boundary_as_full_dag(tmp_path, monkeypatch):
    prompts = []
    narrowed = {'goal': 'Migrate ozagia to Rust', 'kind': 'implementation',
                'workers': [{'id': 'core', 'title': 'Bootstrap Rust workspace',
                             'task': 'Create the Cargo workspace.', 'steps': 8}],
                'follow_up': None,
                'boundary': 'This assignment covers only Stage 1: workspace bootstrap plus core graph/reingest '
                            'and CLI. Full Rust migration requires later bounded editing assignments for edit '
                            'adapters, LSP, MCP, web console, evaluators, and parity checks. Cargo build and test '
                            'verification remain pending locally.'}
    full = {'goal': 'Migrate ozagia to Rust', 'kind': 'implementation', 'workers': [
        {'id': 'core', 'title': 'Bootstrap Rust workspace', 'task': 'Create the Cargo workspace.', 'steps': 8,
         'depends_on': []},
        {'id': 'runtime', 'title': 'Port edit and LSP', 'task': 'Port edit adapters and LSP.', 'steps': 8,
         'depends_on': ['core']},
        {'id': 'web', 'title': 'Port web console', 'task': 'Port the web console.', 'steps': 8,
         'depends_on': ['core']},
        {'id': 'finish', 'title': 'Parity and cleanup', 'task': 'Remove Python and verify parity.', 'steps': 8,
         'depends_on': ['runtime', 'web']},
    ], 'follow_up': None, 'boundary': None}
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)

    def turn(_agent, prompt):
        prompts.append(prompt)
        return json.dumps(narrowed if len(prompts) == 1 else full)

    monkeypatch.setattr(coordinator, 'structured_turn', turn)
    plan = coordinator.plan('make and execute a plan to migrate ozagia to rust.')
    assert plan.kind == 'implementation' and plan.boundary == ''
    assert [worker.id for worker in plan.workers] == ['core', 'runtime', 'web', 'finish']
    assert plan.workers[-1].depends_on == ('runtime', 'web')
    assert len(prompts) == 2
    assert 'state that in boundary' not in prompts[0]
    assert 'return a dependency graph (DAG) of workers' in prompts[0]
    assert 'List the full dependency graph (DAG)' in prompts[1]


def test_plan_parse_rejects_cyclic_or_unknown_dag_dependencies():
    base = {'goal': 'Migrate', 'kind': 'implementation', 'workers': [
        {'id': 'a', 'title': 'A', 'task': 'Task A', 'depends_on': ['b']},
        {'id': 'b', 'title': 'B', 'task': 'Task B', 'depends_on': ['a']},
    ]}
    with pytest.raises(ValueError, match='acyclic'):
        Plan.parse(json.dumps(base))
    unknown = {'goal': 'Migrate', 'kind': 'implementation', 'workers': [
        {'id': 'a', 'title': 'A', 'task': 'Task A', 'depends_on': ['missing']},
    ]}
    with pytest.raises(ValueError, match='Unknown assignment dependency'):
        Plan.parse(json.dumps(unknown))


def test_planner_keeps_permission_boundary(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)
    result = {'goal': 'Migrate ozagia to Rust', 'kind': 'implementation',
              'workers': [{'id': 'core', 'title': 'Bootstrap Rust workspace',
                           'task': 'Create the Cargo workspace.', 'steps': 8}],
              'follow_up': None, 'boundary': 'Requires network access to download crates for later stages.'}
    monkeypatch.setattr(coordinator, 'structured_turn', lambda *_: json.dumps(result))
    assert coordinator.plan('make and execute a plan to migrate ozagia to rust.').boundary == result['boundary']


def test_multi_stage_plan_asks_for_confirmation_then_runs_full_dag(tmp_path, monkeypatch):
    result = {'goal': 'Migrate ozagia to Rust', 'kind': 'implementation', 'workers': [
        {'id': 'core', 'title': 'Bootstrap Rust workspace', 'task': 'Create the Cargo workspace.', 'steps': 8,
         'depends_on': []},
        {'id': 'runtime', 'title': 'Port edit and LSP', 'task': 'Port edit adapters and LSP.', 'steps': 8,
         'depends_on': ['core']},
        {'id': 'web', 'title': 'Port web console', 'task': 'Port the web console.', 'steps': 8,
         'depends_on': ['core']},
        {'id': 'finish', 'title': 'Parity and cleanup', 'task': 'Remove Python and verify parity.', 'steps': 8,
         'depends_on': ['runtime', 'web']},
    ], 'follow_up': None, 'boundary': None}
    planner_calls = []

    def turn(_self, _agent, prompt):
        planner_calls.append(prompt)
        return json.dumps(result)

    monkeypatch.setattr(Coordinator, 'structured_turn', turn)
    batch_calls = []

    def batch(self, assignments, *, kind, admission, **kwargs):
        assignment = assignments[0]
        batch_calls.append((assignment, kind, kwargs))
        return [(assignment.title, 'Reported', f'{assignment.id} done', f'worker-{len(batch_calls)}')]

    monkeypatch.setattr(Coordinator, 'batch', batch)
    emitted = []
    workspace = Workspace(tmp_path)
    workflow = AgentWorkflow(workspace, 'stub', [], lambda *event: emitted.append(event))
    request = 'make and execute a plan to migrate ozagia to rust.'
    workflow.submit(request)
    assert len(planner_calls) == 1 and batch_calls == []
    assert workspace.pending_plan and workspace.pending_plan['request'] == request
    assert any('Are you sure?' in str(event) and 'full plan graph of 4 implementation tasks' in str(event)
               for event in emitted)
    workflow.submit('yes, make it a multi stage project using any ozagia features as necessary.')
    assert len(planner_calls) == 1
    assert workspace.pending_plan is None
    assert [call[0].id for call in batch_calls] == ['core', 'runtime', 'web', 'finish']
    assert all(call[1] == 'implementation' for call in batch_calls)
    assert all(call[2].get('implementation_request') == request for call in batch_calls)
    assert 'core done' in batch_calls[1][2].get('context', '')
    assert 'core done' in batch_calls[2][2].get('context', '')
    finish_context = batch_calls[3][2].get('context', '')
    assert 'runtime done' in finish_context and 'web done' in finish_context
    assert not any('Needs a scope decision' in str(event) for event in emitted)


def test_dag_plan_stops_and_reports_remaining_tasks_after_failure(tmp_path, monkeypatch):
    result = {'goal': 'Migrate ozagia to Rust', 'kind': 'implementation', 'workers': [
        {'id': 'core', 'title': 'Bootstrap Rust workspace', 'task': 'Create the Cargo workspace.', 'steps': 8,
         'depends_on': []},
        {'id': 'runtime', 'title': 'Port edit and LSP', 'task': 'Port edit adapters and LSP.', 'steps': 8,
         'depends_on': ['core']},
        {'id': 'web', 'title': 'Port web console', 'task': 'Port the web console.', 'steps': 8,
         'depends_on': ['core']},
        {'id': 'finish', 'title': 'Parity and cleanup', 'task': 'Remove Python and verify parity.', 'steps': 8,
         'depends_on': ['runtime', 'web']},
    ], 'follow_up': None, 'boundary': None}
    monkeypatch.setattr(Coordinator, 'structured_turn', lambda *_: json.dumps(result))
    batch_calls = []

    def batch(self, assignments, *, kind, admission, **kwargs):
        batch_calls.append(assignments[0].id)
        return [(assignments[0].title, 'Needs review', 'edit did not apply', 'worker-1')]

    monkeypatch.setattr(Coordinator, 'batch', batch)
    emitted = []
    workspace = Workspace(tmp_path)
    workflow = AgentWorkflow(workspace, 'stub', [], lambda *event: emitted.append(event))
    workflow.submit('make and execute a plan to migrate ozagia to rust.')
    workflow.submit('yes')
    assert batch_calls == ['core']
    assert any('Stopped the full plan after Bootstrap Rust workspace' in str(event)
               and '3 remaining task(s) were not started' in str(event) for event in emitted)


def test_multi_stage_confirmation_can_be_declined(tmp_path, monkeypatch):
    result = {'goal': 'Migrate ozagia to Rust', 'kind': 'implementation', 'workers': [
        {'id': 'core', 'title': 'Bootstrap Rust workspace', 'task': 'Create the Cargo workspace.', 'steps': 8,
         'depends_on': []},
        {'id': 'runtime', 'title': 'Port edit and LSP', 'task': 'Port edit adapters and LSP.', 'steps': 8,
         'depends_on': ['core']},
    ], 'follow_up': None, 'boundary': None}
    monkeypatch.setattr(Coordinator, 'structured_turn', lambda *_: json.dumps(result))
    monkeypatch.setattr(Coordinator, 'batch', lambda *_args, **_kwargs: pytest.fail('declined plan must not dispatch'))
    emitted = []
    workspace = Workspace(tmp_path)
    workflow = AgentWorkflow(workspace, 'stub', [], lambda *event: emitted.append(event))
    workflow.submit('make and execute a plan to migrate ozagia to rust.')
    workflow.submit('no')
    assert workspace.pending_plan is None
    assert any('Cancelled. No workers started.' in str(event) for event in emitted)


def test_plain_language_logo_request_can_survive_false_scope_block(tmp_path, monkeypatch):
    goal = 'Add icons/visuals of ozAGIa and the Ozma logo in the same style as Codex TUI.'
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)
    local_edit = coordinator_module.local_ui_edit(goal)
    assert local_edit == goal
    assert coordinator_module.local_ui_edit('Add a logo to the TUI and push the changes.') is None
    assert coordinator_module.local_ui_edit('Where should I add a logo to the TUI?') is None
    result = {'goal': goal, 'kind': 'implementation', 'workers': [{'title': 'Edit', 'task': goal}],
              'boundary': 'Requires shell access to inspect code and test terminal output'}
    monkeypatch.setattr(coordinator, 'structured_turn', lambda *_: json.dumps(result))
    assert coordinator.plan(goal, local_edit=local_edit) == Plan.local_edit(goal)
    result['boundary'] = 'Requires external access and shell'
    assert coordinator.plan(goal, local_edit=local_edit).boundary == result['boundary']
    monkeypatch.setattr(coordinator, 'structured_turn', lambda *_: 'not JSON')
    assert coordinator.plan(goal, local_edit=local_edit) == Plan.local_edit(goal)


@pytest.mark.parametrize(('request_text', 'task'), [
    ('/implement Add a local logo', 'Add a local logo'),
    ('Add the Ozma logo to the TUI', 'Add the Ozma logo to the TUI'),
])
def test_direct_implementation_dispatches_one_worker_without_model_plan(tmp_path, monkeypatch, request_text, task):
    monkeypatch.setattr(Coordinator, 'plan', lambda *_args, **_kwargs: pytest.fail('must not call the model planner'))
    calls = []

    def batch(self, assignments, *, kind, admission, **_kwargs):
        calls.append((assignments, kind, admission.intent_id))
        return []

    monkeypatch.setattr(Coordinator, 'batch', batch)
    AgentWorkflow(Workspace(tmp_path), 'stub', [], lambda *_: None).submit(request_text)
    assert len(calls) == 1
    assignments, kind, intent_id = calls[0]
    assert kind == 'implementation' and intent_id
    assert assignments == (Assignment('Implement local change', task, 8),)


@pytest.mark.parametrize('request_text', [
    '/coordinate Add the Ozma logo to the TUI',
    'Add the Ozma logo to the TUI and push the changes.',
])
def test_explicit_planning_or_external_scope_keeps_planner(tmp_path, monkeypatch, request_text):
    requests = []

    def plan(self, request, **_kwargs):
        requests.append(request)
        return Plan('Change terminal logo', (Assignment('Edit', request),), None,
                    kind='implementation', boundary='Scope decision required')

    monkeypatch.setattr(Coordinator, 'plan', plan)
    monkeypatch.setattr(Coordinator, 'batch', lambda *_args, **_kwargs: pytest.fail('boundary must block dispatch'))
    AgentWorkflow(Workspace(tmp_path), 'stub', [], lambda *_: None).submit(request_text)
    assert requests == [request_text.removeprefix('/coordinate ')]


def test_empty_planner_output_retries_with_shorter_prompt_on_same_model(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', ['--model', 'llama-cpp/qwen'], lambda *_: None,
                              WorkerCancellation(), tmp_path)
    prompts = []
    request = 'Repair the scorer and add a test.'

    def turn(_state, _exe, options, prompt, emit, **_kwargs):
        assert options[:2] == ['--model', 'llama-cpp/qwen']
        assert prompt.endswith(request)
        prompts.append(prompt)
        if len(prompts) == 2:
            emit('Ozagia', '{"goal":"Repair scorer","workers":[{"title":"Inspect","task":"Read scorer"}]}')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    assert coordinator.plan(request).model == 'llama-cpp/qwen'
    assert len(prompts[1]) < len(prompts[0])

def test_implementation_worker_receives_requirements_omitted_by_planner(tmp_path, monkeypatch):
    request = 'Fix the scorer, add regression tests, and do not run commands.'
    monkeypatch.setattr(Coordinator, 'plan', lambda *_args, **_kwargs: Plan(
        'Validate stock data', (Assignment('Patch scorer', 'Edit scorer.py.'),), None, kind='implementation'))
    prompts = []

    def turn(_state, _exe, _options, prompt, emit, **_kwargs):
        prompts.append(prompt)
        emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'scorer.py'})
        emit('Ozagia', 'Changed scorer.py; tests unrun.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    AgentWorkflow(Workspace(tmp_path), 'stub', [], lambda *_: None).submit(request)
    prompt, = prompts
    assert 'Assignment:\nEdit scorer.py.' in prompt
    assert request in prompt and 'do not expand permissions' in prompt

def test_worker_step_limit_summary_is_not_an_implementation_result(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)

    def turn(state, exe, options, prompt, emit, **kwargs):
        config = json.loads(kwargs['env']['OPENCODE_CONFIG_CONTENT'])['agents'][options[-1]]
        assert 'steps' not in config
        assert 'no Ozagia model-step cap for this attempt' in prompt
        for _ in range(4):
            emit('Step', '')
        emit('Ozagia', 'I reached the maximum number of steps.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    _, status, result, _ = coordinator.run(Assignment('Edit', 'Add a logo'), '', 'implementation', None)
    assert status == 'Needs review'
    assert result.startswith('Stopped at the step limit; the requested change was not confirmed.')


def test_read_only_worker_keeps_tool_error_when_no_report(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)

    def turn(state, exe, options, prompt, emit, **kwargs):
        config = json.loads(kwargs['env']['OPENCODE_CONFIG_CONTENT'])['agents'][options[-1]]
        assert config['steps'] == 4
        assert 'at most 4 OpenCode model steps for this attempt' in prompt
        emit('Tool', {'name': 'read', 'status': 'error', 'title': '', 'error': 'Permission denied'})
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    _, status, result, worker_id = coordinator.run(Assignment('Review', 'Read plan'), '', 'investigation', None)
    assert status == 'Needs review' and 'Permission denied' in result
    assert 'Permission denied' in (tmp_path / f'{worker_id}.json').read_text()


def test_uncapped_worker_pauses_repeated_identical_tool_calls(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path)

    def turn(state, exe, options, prompt, emit, **kwargs):
        for i in range(12):
            emit('Step', '')
            emit('Tool', {'name': 'read', 'status': 'completed', 'title': 'Source', 'input_digest': str(i)})
            assert not kwargs['cancellation'].requested
        for _ in range(4):
            emit('Tool', {'name': 'read', 'status': 'completed', 'title': 'Source', 'input_digest': '11'})
        assert kwargs['cancellation'].requested
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    _, status, result, _ = coordinator.run(Assignment('Edit', 'Add a logo'), '', 'implementation', None)
    assert status == 'Needs review'
    assert result.startswith('Paused after five identical tool calls without progress.')


def test_worker_persists_bounded_model_tool_and_failure_telemetry(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', ['--model', 'fixture/model-r3'], lambda *_: None,
                             WorkerCancellation(), tmp_path)

    def turn(state, exe, options, prompt, emit, **kwargs):
        emit('Step', {'tokens': {'input': 120, 'output': 18}})
        emit('Tool', {'name': 'read', 'status': 'completed', 'title': 'module.py'})
        emit('Tool', {'name': 'edit', 'status': 'error', 'title': '', 'error': 'stale base'})
        emit('Ozagia', 'Could not complete the edit.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    _, status, _, worker_id = coordinator.run(
        Assignment('Update module', 'Edit module.py'), '', 'implementation', None)
    worker = json.loads((tmp_path / f'{worker_id}.json').read_text())
    assert status == 'Needs review'
    assert worker['model'] == 'fixture/model-r3'
    assert worker['calls'] == 2 and worker['failed_calls'] == 1
    assert worker['model_turns'] == 1
    assert worker['tokens_in'] == 120 and worker['tokens_out'] == 18
    assert worker['input_usage_observations'] == 1
    assert worker['output_usage_observations'] == 1
    assert worker['tools_by_name'] == {'edit': 1, 'read': 1}
    assert isinstance(worker['elapsed_ms'], int) and worker['elapsed_ms'] >= 0


def test_worker_keeps_partial_token_usage_directions_unknown(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', ['--model', 'fixture/model-r3'], lambda *_: None,
                             WorkerCancellation(), tmp_path)

    def turn(state, exe, options, prompt, emit, **kwargs):
        emit('Step', {'tokens': {'input': 9, 'output': -1}})
        emit('Step', {'tokens': {'input': True, 'output': 7}})
        emit('Step', {'tokens': {'input': 4.5, 'output': 2}})
        emit('Ozagia', 'Observed partial usage.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    _, _, _, worker_id = coordinator.run(
        Assignment('Inspect module', 'Read module.py'), '', 'investigation', None)
    worker = json.loads((tmp_path / f'{worker_id}.json').read_text())
    assert worker['tokens_in'] == 9
    assert worker['tokens_out'] == 9
    assert worker['input_usage_observations'] == 1
    assert worker['output_usage_observations'] == 2


def test_worker_persists_backend_turn_failures(tmp_path, monkeypatch):
    coordinator = Coordinator('stub', ['--model', 'fixture/model-r3'], lambda *_: None,
                             WorkerCancellation(), tmp_path)

    def turn(state, exe, options, prompt, emit, **kwargs):
        emit('Step', {'reason': 'error'})
        emit('Agent error', 'provider request failed')
        return 1

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    _, status, _, worker_id = coordinator.run(
        Assignment('Inspect module', 'Read module.py'), '', 'investigation', None)
    worker = json.loads((tmp_path / f'{worker_id}.json').read_text())
    assert status == 'Needs review'
    assert worker['model'] == 'fixture/model-r3'
    assert worker['model_turns'] == 1 and worker['failed_turns'] == 1
    assert worker['failed_calls'] == 0 and worker['calls'] == 0
    assert worker['tokens_in'] is None and worker['tokens_out'] is None
    assert worker['input_usage_observations'] == 0
    assert worker['output_usage_observations'] == 0
    assert isinstance(worker['elapsed_ms'], int) and worker['elapsed_ms'] >= 0


def test_worklog_edit_counts_and_agent_report_are_distinct_from_tool_failures(tmp_path, monkeypatch):
    events = []
    coordinator = Coordinator('stub', [], lambda *event: events.append(event), WorkerCancellation(), tmp_path)

    def turn(state, exe, options, prompt, emit, **kwargs):
        emit('Tool', {'name': 'read', 'status': 'completed', 'title': 'fixture.py'})
        emit('Tool', {'name': 'edit', 'status': 'error', 'title': '', 'error': 'old text not found'})
        emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'fixture.py'})
        emit('Ozagia', 'Changed fixture.py.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    _, status, answer, worker_id = coordinator.run(
        Assignment('Update fixture', 'Edit fixture.py'), '', 'implementation', None)
    assert status == 'Needs review'
    assert implementation_lines(tmp_path, answer) == ['Tool error: old text not found', 'Changed fixture.py.']
    assert ('worker_counts', (worker_id, 3, 1)) in events
    assert [data for event, data in events if event == 'edit_report'] == [(worker_id, 'fixture.py')]
    record = json.loads((tmp_path / f'{worker_id}.json').read_text())
    assert (record['calls'], record['edits']) == (3, 1)
    assert record['changes'] == ['fixture.py']


def test_generic_edit_title_uses_only_the_local_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert terminal._tool_title('edit', {'title': 'edit', 'input': {
        'filePath': str(tmp_path / 'tools' / 'scorer.py'), 'newString': 'private source',
    }}) == 'tools/scorer.py'
    assert terminal._tool_title('write', {'title': 'write', 'input': {
        'filePath': str(tmp_path.parent / 'outside.py'),
    }}) == 'write'
    assert terminal._tool_title('edit', {'title': 'edit', 'input': {'filePath': '../outside.py'}}) == 'edit'

def test_project_catalog_uses_journal_guards(tmp_path, monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    add_project(tmp_path, 'release', 'Release', tmp_path)
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent('Prepare release')['intent_id']
    store.link_project(intent, 'release')
    prerequisite = store.add_work(intent, 'Collect evidence')['work_id']
    store.add_work(intent, 'Review evidence', depends_on=[prerequisite])
    catalog = Catalog(Workspace(tmp_path))
    project, = catalog.projects()
    goal, = catalog.goals(project)
    first, second = (dict(row, intent_id=intent) for row in goal['current_revision_work'])
    assert second['blocked_by'] == [first['work_id']]
    assert catalog.priority(project, second, 'High') == 'High'
    assert catalog.priority(project, second) == 'High'
    import pytest
    from ozagia.core.outcomes import OutcomeError
    with pytest.raises(OutcomeError):
        catalog.start_manual(project, second)
    assert catalog.start_manual(project, first)['attempt_id']
    session_id = 'a' * 32
    lock = catalog.lock_session(session_id)
    assert lock is not None and catalog.session_active(session_id)
    lock.close()
    assert not catalog.session_active(session_id)


def test_continuation_consumes_once_and_respects_pause_and_revision():
    step = Assignment('Check', 'Read the source')
    timer = Continuation.arm(step, b'rev1', now=lambda: 0)
    assert timer.take(b'rev1', now=lambda: 9) is None
    assert timer.take(b'rev1', now=lambda: 10) == step
    assert timer.take(b'rev1', immediate=True) is None

    timer = Continuation.arm(step, b'rev1', now=lambda: 0)
    timer.pause()
    assert timer.take(b'rev1', now=lambda: 10) is None

    timer = Continuation.arm(step, b'rev1', now=lambda: 0)
    assert timer.take(b'rev2', immediate=True) is None
    assert timer.take(b'rev1', immediate=True) is None


def test_requested_deliverables_use_different_worker_permissions(tmp_path):
    coordinator = Coordinator('opencode', [], lambda *_: None, WorkerCancellation(), tmp_path)
    assignment = {'title': 'Work', 'task': 'Deliver the requested outcome', 'steps': 6}
    for kind, may_edit in [('estimate', False), ('implementation', True)]:
        plan = Plan.parse(json.dumps({'goal': 'Requested outcome', 'kind': kind, 'workers': [assignment]}))
        assert plan.steps == 6
        config = coordinator.environment('worker', plan.workers[0].steps, kind=kind)
        worker = json.loads(config['OPENCODE_CONFIG_CONTENT'])['agents']['worker']
        allowed = {rule['action'] for rule in worker['permissions'] if rule['effect'] == 'allow'}
        assert ('edit' in allowed) == may_edit
        assert not {'external_directory', 'subagent'} & allowed


def test_coordinator_admission_respects_canonical_quota_and_gate(tmp_path):
    import pytest
    from ozagia.core.outcomes import OutcomeError
    from ozagia.core.outcomes.quota import admit_work

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    goal = store.submit_intent('Work')
    intent, revision = goal['intent_id'], goal['revision_hash']
    bootstrap = store.add_work(intent, 'Existing reservation')['work_id']
    now = int(time.time() * 1000)
    window = {'window_id': 'steps', 'starts_at_ms': now - 1000, 'ends_at_ms': now + 60_000,
              'limit_units': 5, 'consumed_units': 0, 'uncertainty_units': 0, 'settled_units_included': 0,
              'observed_at_ms': now, 'source_ref': 'fixture', 'unit': 'worker-steps',
              'mode': 'hard', 'enforcement': 'local_admission'}
    admit_work(store, intent, bootstrap, 'existing', 1, unit='worker-steps',
               windows=[window], required_window_ids=['steps'])
    admission = Admission(store, intent, revision)
    with pytest.raises(OutcomeError, match='exceeds'):
        admission.start('worker', Assignment('Too large', 'Check', 5), 'investigation')
    check = Assignment('Check', 'Read the source', 4)
    attempt = admission.start('worker', check, 'investigation')
    admission.finish(attempt, check, 'Reported')
    with pytest.raises(OutcomeError, match='exceeds'):
        admission.start('worker', Assignment('No room', 'Check', 1), 'investigation')
    store.record_gate(intent, 'fixture-gate')
    with pytest.raises(OutcomeError, match='fixture-gate'):
        admission.check()


@pytest.mark.parametrize('delivery', ['fresh', 'refork', 'stale', 'oversize', 'bounded-investigation'])
def test_context_handover_preserves_partial_edits_and_attempt(tmp_path, monkeypatch, delivery):
    root = tmp_path / 'repo'
    root.mkdir()
    monkeypatch.chdir(root)
    subprocess.run(['git', 'init', '-q'], check=True)
    source = root / 'fixture.py'
    source.write_text('LABEL = "old"\n')
    subprocess.run(['git', 'add', 'fixture.py'], check=True)
    subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '-qm', 'fixture'], check=True)
    monkeypatch.setenv('OZAGIA_WORKER_CONTEXT_LIMIT', '16000')
    store = OutcomeStore(root, state_dir=tmp_path / 'outcomes')
    goal = store.submit_intent('Change the label and check it')
    admission = Admission(store, goal['intent_id'], goal['revision_hash'])
    coordinator = Coordinator('stub', [], lambda *_: None, WorkerCancellation(), tmp_path / 'workers')
    if delivery == 'refork':
        coordinator.planning_checkpoint = ('ses_plan', 900)
    calls = []

    def turn(state, exe, options, prompt, emit, *, env, cancellation, fork=False):
        calls.append((state.session, fork))
        config = json.loads(env['OPENCODE_CONFIG_CONTENT'])
        if len(calls) == 1:
            assert config['compaction'] == {'auto': False}
            state.session = 'ses_outgoing'
            if delivery == 'bounded-investigation':
                emit('Tool', {'name': 'read', 'status': 'completed', 'title': 'fixture.py'})
            else:
                source.write_text('LABEL = "new"\n')
                emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'fixture.py'})
            emit('Step', {'reason': 'tool-calls', 'tokens': {'input': 500, 'output': 40, 'cache': {'read': 12400}}})
            assert cancellation.requested
            return 1
        if len(calls) == 2:
            assert all(rule['effect'] == 'deny' for rule in config['agents'][options[-1]]['permissions'])
            assert state.session == 'ses_outgoing' and not fork
            if delivery == 'stale':
                source.write_text('LABEL = "external change"\n')
            emit('Step', {})
            emit('Ozagia', json.dumps({'decisions': 'Keep the new label', 'failed_approaches': '',
                                      'verification': 'Still pending', 'next_step': 'Confirm the label'}))
            return 0
        assert 'Keep the new label' in prompt and 'Confirm the label' in prompt
        if delivery == 'bounded-investigation':
            assert config['agents'][options[-1]]['steps'] == 3
            assert source.read_text() == 'LABEL = "old"\n'
        else:
            assert source.read_text() == 'LABEL = "new"\n'
        state.session = 'ses_successor'
        emit('Step', {'reason': 'stop', 'tokens': {'input': 100}})
        emit('Ozagia', 'Confirmed the label.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', turn)
    kind = 'investigation' if delivery == 'bounded-investigation' else 'implementation'
    context = 'é' * 6000 if delivery == 'oversize' else ''
    _, status, report, _ = coordinator.run(Assignment('Change label', 'Edit fixture.py', 5), context, kind, admission)
    events = [record.payload.get('kind') for record in store.materialize().records]
    if delivery == 'stale':
        assert len(calls) == 2 and status == 'Needs review' and 'workspace changed' in report
        assert 'terminal.context_successor' not in events
    elif delivery == 'oversize':
        assert len(calls) == 2 and status == 'Needs review' and 'does not fit in a fresh session' in report
        assert 'terminal.context_handover' in events and 'terminal.context_successor' not in events
    else:
        branch = ('ses_plan', True) if delivery == 'refork' else (None, False)
        assert calls == [branch, ('ses_outgoing', False), branch], report
        assert status == 'Reported' and report == 'Confirmed the label.'
        assert events.count('terminal.context_handover') == events.count('terminal.context_successor') == 1
    assert events.count('terminal.worker_usage') == 1


def test_recorded_estimate_uses_replayed_forecast(tmp_path):
    from ozagia.core.outcomes.forecast import record_forecast

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    submitted = store.submit_intent('Estimate this work')
    goal = submitted['intent_id']
    assert recorded_duration(forecast_for_goal(store, goal)) is None
    record_forecast(store, goal, forecast_id='baseline', revision_hash=submitted['revision_hash'], observations=[
        {'run_id': f'run-{n}', 'status': 'verified', 'elapsed_ms': n * 1000}
        for n in range(1, 6)
    ], deadline_ms=10_000)
    assert 'median 3s; n=5' in recorded_duration(forecast_for_goal(store, goal))


def test_independent_budget_review_replans_and_cannot_raise_cap(tmp_path):
    from types import SimpleNamespace

    from ozagia.core.outcomes.quota import admit_work

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    goal = store.submit_intent('Work', criteria=['Keep the outcome'])
    intent, revision = goal['intent_id'], goal['revision_hash']
    work = store.add_work(intent, 'Existing reservation')['work_id']
    now = int(time.time() * 1000)
    window = {'window_id': 'steps', 'starts_at_ms': now - 1000, 'ends_at_ms': now + 60_000,
              'limit_units': 6, 'consumed_units': 0, 'uncertainty_units': 0, 'settled_units_included': 0,
              'observed_at_ms': now, 'source_ref': 'fixture', 'unit': 'worker-steps',
              'mode': 'hard', 'enforcement': 'local_admission'}
    admit_work(store, intent, work, 'existing', 1, unit='worker-steps', windows=[window],
               required_window_ids=['steps'])
    admission = Admission(store, intent, revision)
    plan = Plan('Work', (Assignment('Investigate', 'Read the source', 8),), None)
    seen = []

    def review(context):
        seen.append(context)
        return {'decision': 'replan', 'reason': 'Use a targeted read',
                'plan': {'goal': 'Work', 'kind': 'investigation',
                         'workers': [{'title': 'Read', 'task': 'Read the relevant file', 'steps': 3}]}}

    coordinator = SimpleNamespace(reviewer='independent-budget-reviewer', review_budget=review,
                                  cancellation=WorkerCancellation())
    assert review_if_needed(coordinator, admission, plan, lambda *_: None).steps == 3
    assert seen[0]['criteria'] == ['Keep the outcome']
    assert seen[0]['assessment']['remaining'] == 5
    coordinator.review_budget = lambda _: {'decision': 'approve', 'reason': 'Keep the original'}
    assert review_if_needed(coordinator, admission, plan, lambda *_: None) is None
    records = store.inspect(intent)['events']
    decisions = [row['payload']['data'] for row in records
                 if row['payload'].get('kind') == 'terminal.budget_review_decided']
    assert [row['decision'] for row in decisions] == ['replan', 'escalate']


def test_review_checks_observed_overrun_before_follow_up(tmp_path):
    from types import SimpleNamespace

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    goal = store.submit_intent('Work')
    admission = Admission(store, goal['intent_id'], goal['revision_hash'])
    plan = Plan('Follow up', (Assignment('Read', 'Check result', 1),), None)
    called = []

    def review(context):
        called.append(context['actual_steps'])
        return {'decision': 'approve', 'reason': 'One step remains useful'}

    coordinator = SimpleNamespace(reviewer='reviewer', review_budget=review, cancellation=WorkerCancellation())
    assert review_if_needed(coordinator, admission, plan, lambda *_: None, observed=5, prior_upper=3) == plan
    assert called == [5]



@pytest.mark.parametrize('exit_command', ['/quit', '/exit'])
def test_line_client_uses_shared_workflow_and_resets_context(tmp_path, monkeypatch, capsys, exit_command):
    monkeypatch.chdir(tmp_path)
    seen = []
    def plan(self, request, **kwargs):
        task = request.splitlines()[0]
        seen.append((task, request))
        return Plan(task, (Assignment('Investigate', task),), None)
    monkeypatch.setattr(Coordinator, 'plan', plan)
    monkeypatch.setattr(Coordinator, 'batch', lambda self, assignments, **_: [
        ('Investigate', 'Reported', 'reply: ' + assignments[0].task, 'worker')])
    inputs = iter(['first', 'follow up', '/new', 'another', exit_command])
    monkeypatch.setattr('builtins.input', lambda _: next(inputs))
    assert terminal.main(['stub']) == 0
    output = capsys.readouterr().out
    assert all('reply: ' + text in output for text in ('first', 'follow up', 'another'))
    assert 'You: first' in seen[1][1]
    assert 'You: first' not in seen[2][1]


def test_review_save_link_and_resume(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    add_project(tmp_path, 'release', 'Release', tmp_path)
    workspace = Workspace(tmp_path)
    workspace.request = 'What is holding up the release?'
    workspace.session = 'ses_release'
    answers = iter(['n', 'y', 'n', 'y', 'github', 'example/app#42',
                    'https://github.com/example/app/pull/42', 'rev1', 'y'])
    monkeypatch.setattr('builtins.input', lambda _: next(answers))
    workspace.review_scope()
    workspace.save()
    assert not workspace.store.journal.exists()
    workspace.save()
    goal = workspace.intent
    assert goal is not None
    workspace.link('release')
    assert not workspace.store.inspect(goal)['project_links']
    workspace.link('release')
    workspace.add_reference('release')
    workspace.reset()
    workspace.command('/work', '')
    workspace.command('/open', goal)
    workspace.review_scope()
    assert workspace.session == 'ses_release'
    detail = workspace.store.inspect(goal)
    assert len(detail['revisions']) == 1
    assert detail['project_links'][0]['project_id'] == 'release'
    mapping = detail['backend_mappings'][0]
    assert mapping['backend_ref'] == 'example/app#42'
    assert mapping['backend_revision'] == 'rev1'
    assert mapping['sync_status'] == 'unknown'
    assert not mapping['capabilities']['write']
    assert 'Projects: release' in capsys.readouterr().out

    monkeypatch.setattr('builtins.input', lambda _: 'y')
    monkeypatch.setattr('ozagia.harness.terminal_workspace.read_item',
                        lambda *_: TrackerItem('42', 'Release fix', 'open', 'rev2'))
    mapping_id = mapping['mapping_id']
    workspace.refresh_reference(mapping_id)
    assert workspace.tracker_mapping(mapping_id)['sync_status'] == 'current'

    def offline(*_):
        raise TrackerError('Unavailable')

    monkeypatch.setattr('ozagia.harness.terminal_workspace.read_item', offline)
    workspace.refresh_reference(mapping_id)
    stale = workspace.tracker_mapping(mapping_id)
    assert stale['sync_status'] == 'stale'
    assert stale['backend_revision'] == 'rev2'

    evidence = workspace.store.record_evidence(goal, source='release-check')
    answers = iter([evidence['record_id'], 'The release fix is ready for review.', '.', 'y'])
    monkeypatch.setattr('builtins.input', lambda *_: next(answers))
    workspace.draft_update(mapping_id)
    draft, = (workspace.store.directory / 'tracker-drafts').glob('*.json')
    data = json.loads(draft.read_text())
    assert data['backend_revision'] == 'rev2'
    assert data['url'] == 'https://github.com/example/app/pull/42'
    assert data['status'] == 'draft'
    assert data['evidence_refs'] == [evidence['record_id']]
    monkeypatch.setattr('builtins.input', lambda _: 'y')
    monkeypatch.setattr('ozagia.harness.terminal_workspace.read_item',
                        lambda *_: TrackerItem('42', 'Release fix', 'closed', 'rev3'))
    workspace.refresh_reference(mapping_id)
    workspace.list_drafts()
    output = capsys.readouterr().out
    assert 'Destination or revision changed' in output
    assert 'Post status: no reported comments.' in output
    workspace.review_draft(draft.stem)
    output = capsys.readouterr().out
    assert 'Revision changed: rev2 → rev3' in output
    assert 'State changed: open → closed' in output
    assert evidence['record_id'] in output
    assert 'Post status: no reported comments.' in output

    # Older drafts did not store a provider.
    data.pop('provider')
    draft.write_text(json.dumps(data))

    comment = data['url'] + '#issuecomment-123'
    answers = iter([data['url'] + '?token=secret', comment, 'n', comment, 'y', comment, 'y'])
    monkeypatch.setattr('builtins.input', lambda *_: next(answers))
    workspace.record_post(draft.stem)
    workspace.record_post(draft.stem)
    assert len(workspace.store.inspect(goal)['evidence']) == 1
    workspace.record_post(draft.stem)
    workspace.record_post(draft.stem)
    reports = [row for row in workspace.store.inspect(goal)['evidence']
               if row['source'] == 'manual-tracker-post']
    assert len(reports) == 1
    receipt = reports[0]
    assert receipt['refs'] == [f'draft:{draft.stem}', f'mapping:{mapping_id}', comment]
    other_comment = data['url'] + '#issuecomment-456'
    answers = iter([other_comment, 'y'])
    workspace.record_post(draft.stem)
    capsys.readouterr()

    def assert_post_status(status):
        for command, argument in (('/drafts', ''), ('/review-draft', draft.stem)):
            workspace.command(command, argument)
            lines = [line for line in capsys.readouterr().out.splitlines()
                     if line.startswith('Operator-reported post:')]
            assert lines == [f'Operator-reported post: {comment} · {status}',
                             f'Operator-reported post: {other_comment} · not yet checked']

    assert_post_status('not yet checked')

    # A legacy matching check used a key based on the body and coverage alone.
    digest = sha256(data['text'].encode()).hexdigest()
    coverage = 'matched saved draft'
    workspace.store.record_evidence(
        goal, source='tracker-comment-check', method='read-only-tracker-api', coverage=coverage,
        artifact_digest=f'sha256:{digest}', refs=[*receipt['refs'][:-1], receipt['record_id'], comment],
        idempotency_key='terminal.check:' + sha256(
            f'{receipt["record_id"]}\0{digest}\0{coverage}'.encode()).hexdigest())
    assert_post_status('latest check: matched saved draft')

    monkeypatch.setattr('builtins.input', lambda _: '1')
    for body, coverage in (('Different public text', 'differs from saved draft'),
                           (data['text'], 'matched saved draft'),
                           ('Different public text', 'differs from saved draft')):
        monkeypatch.setattr('ozagia.harness.terminal_workspace.read_comment', lambda *_: body)
        workspace.verify_post(draft.stem)
        workspace.verify_post(draft.stem)
        capsys.readouterr()
        assert_post_status('latest check: ' + coverage)
    checks = [row for row in workspace.store.inspect(goal)['evidence']
              if row['source'] == 'tracker-comment-check']
    assert [row['coverage'] for row in checks] == [
        'matched saved draft', 'differs from saved draft', 'matched saved draft', 'differs from saved draft']
