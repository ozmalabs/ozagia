"""Shared agent request workflow, independent of any terminal renderer."""
import json
import os
import re
import time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from ozagia.core.outcomes.quota import active_hard_window_ids
from ozagia.core.inference_profiles import load_setup
from ozagia.harness import reasoning
from ozagia.harness.coordinator import (
    DECISION_STEPS, Assignment, Coordinator, Plan, WorkerCancellation, local_ui_edit, workspace_revision,
)
from ozagia.harness.coordinator_admission import Admission, forecast_for_goal, recorded_duration, review_if_needed
from ozagia.harness.roadmap_import import pinned_excerpts
from ozagia.harness.terminal_project_plan import is_project_plan_request, parse_proposal, record_plan
from ozagia.harness.terminal_reports import implementation_lines, report_lines
from ozagia.harness.terminal_workspace import display

_CONFIRM_YES_RE = re.compile(
    r'(?i)^\s*(?:yes|y|yeah|yep|sure|confirm(?:ed)?|proceed|go\s+ahead|ok(?:ay)?|'
    r'start(?:\s+(?:it|the\s+chain|all(?:\s+stages)?))?)\b')
_CONFIRM_NO_RE = re.compile(r'(?i)^\s*(?:no|n|nope|stop|cancel|don\'t|do\s+not|abort)\b')
_CONFIRM_BLOCK_RE = re.compile(r'(?i)\b(?:no|not|don\'t|do\s+not|stop|cancel|but|except|instead|only)\b')


def confirmation_reply(text):
    """Classify a reply to a full-chain confirmation request."""
    text = text.strip()
    if _CONFIRM_YES_RE.match(text):
        return True if not _CONFIRM_BLOCK_RE.search(text) else None
    if _CONFIRM_NO_RE.match(text):
        return False
    return None


class AgentWorkflow:
    def __init__(self, workspace, exe, options, emit_event, *, session_id=None, cancellation=None,
                 messages=(), report_context='', interactive_routing=False, turn_mesh=None):
        self.turn_mesh = turn_mesh
        self.interactive_routing = interactive_routing
        self.workspace = workspace
        self.exe = exe
        self.options = options
        self.emit_event = emit_event
        self.session_id = session_id or uuid4().hex
        self.cancellation = cancellation or WorkerCancellation()
        self.messages = messages
        self.report_context = report_context
        self.worker_directory = workspace.store.directory / 'coordinator-workers'

    def publish(self, event):
        self.emit_event(*event)

    def submit(self, request, *, follow_up=None, prompt=None):
        def emit(kind, text):
            self.emit_event('message', (kind, text))

        output, old_prompt = self.workspace.output, self.workspace.prompt
        self.workspace.output = lambda *parts: emit('Workspace', ' '.join(map(str, parts)))
        if prompt is not None:
            self.workspace.prompt = prompt
        try:
            if follow_up or request.startswith(('/coordinate ', '/implement ')) or not request.startswith('/'):
                self.coordinate(request, follow_up, emit)
            else:
                command, _, argument = request.partition(' ')
                self.workspace.command(command, argument.strip())
        finally:
            self.workspace.output, self.workspace.prompt = output, old_prompt

    def coordinate(self, request, follow_up, emit):
        from ozagia.harness.turn_mesh import LOCAL, default_mesh
        options = self.options
        needs_default = not options or (isinstance(options, dict) and len(options) < 3)
        if needs_default and self.exe and Path(self.exe).name == 'opencode':
            from ozagia.integrations.opencode.inference import default_model
            selected = default_model(self.exe, self.workspace.root)
            if selected in LOCAL:
                options = ({**dict.fromkeys(('planner', 'reviewer', 'worker'), selected), **options}
                           if isinstance(options, dict) else ['--model', selected])
        coordinator = Coordinator(self.exe, options,
                                  self.emit_event,
                                  self.cancellation, self.worker_directory)
        if self.turn_mesh is None and (coordinator.model in LOCAL or any(m in LOCAL for m in coordinator.role_models.values())):
            self.turn_mesh = default_mesh(self.workspace.root)
        coordinator.turn_mesh = self.turn_mesh
        if follow_up:
            assignment, revision, admission, observed, baseline, kind = follow_up
            if workspace_revision(self.workspace.root) != revision:
                emit('Continuation', 'Paused: the reviewed workspace revision changed.')
                return
            plan = Plan(assignment.task, (assignment,), None, model=coordinator.model)
            self.publish(('activity_phase', 'Checking the follow-up against the work budget'))
            plan = review_if_needed(coordinator, admission, plan, emit,
                                    observed=observed if baseline is not None and observed is not None
                                    and observed > baseline else None,
                                    prior_upper=baseline, prior_kind=kind)
            if plan:
                self.publish(('plan', plan))
                self.publish(('activity_phase', 'Running a second check on the findings'))
                if plan.workers != (assignment,):
                    emit('Revised follow-up', '; '.join(f'{step.title} — {step.task}' for step in plan.workers))
                self.report(coordinator.batch(plan.workers, context=self.report_context, admission=admission,
                                              intent_id=admission.intent_id, revision_hash=admission.revision), emit)
            return
        explicit_edit = request.startswith('/implement ')
        goal = request.removeprefix('/implement ' if explicit_edit else '/coordinate ').strip()
        store = self.workspace.store
        pending = getattr(self.workspace, 'pending_plan', None)
        confirmed = None
        if pending is not None and not explicit_edit:
            if not isinstance(pending, dict):
                self.workspace.pending_plan = None
            else:
                answer = confirmation_reply(goal)
                if answer is False:
                    self.workspace.pending_plan = None
                    emit('Coordinator', 'Cancelled. No workers started.')
                    return
                if answer is True:
                    try:
                        confirmed = Plan.parse(json.dumps(pending['plan']))
                    except (KeyError, TypeError, ValueError) as exc:
                        self.workspace.pending_plan = None
                        raise ValueError('The saved staged plan could not be read. No workers started.') from exc
                    self.workspace.pending_plan = None
                    plan_request = pending.get('request')
                    if isinstance(plan_request, str) and plan_request.strip():
                        goal = plan_request
                    confirmed = replace(confirmed, model=coordinator.model)
                else:
                    self.workspace.pending_plan = None
        # Only an explicitly opted-in interactive session may change providers.
        # Pinned role maps, direct edits, evaluations and project-runner policies stay fixed.
        route_file = os.environ.get('OZAGIA_INFERENCE_ROUTES')
        if (self.interactive_routing and options is self.options and not explicit_edit and not coordinator.role_models
                and (route_file or (coordinator.model == reasoning.GLIMMER
                                    and os.environ.get('OZAGIA_ASTRA_ROUTING') == '1'))):
            if route_file:
                setup = load_setup(Path(route_file), self.workspace.root)
                if not coordinator.model or setup['default'] != coordinator.model or setup['roles']:
                    raise ValueError('Routing default must match the selected model without role overrides.')
                coordinator.enable_routes(setup['routes'])
            else:
                coordinator.enable_routes({'design': reasoning.ASTRA, 'escalation': reasoning.ASTRA})
            if route := reasoning.astra_route(goal):
                model = coordinator.resolve_model('worker', 'design' if route == 'complex design' else 'escalation')
                emit('Coordinator', f'Using {model} for {route}.')
                coordinator = Coordinator(self.exe, ['--model', model], self.emit_event,
                                          self.cancellation, self.worker_directory)
                coordinator.turn_mesh = self.turn_mesh
                if confirmed is not None:
                    confirmed = replace(confirmed, model=coordinator.model)
        local_edit = local_ui_edit(goal)
        auto_edit = local_edit is not None and not request.startswith('/coordinate ') and confirmed is None
        direct = explicit_edit or auto_edit
        if confirmed is None:
            if not direct and (review := re.fullmatch(
                    r'(?is)review (?:roadmap item )?([a-z]+\d+)(?: using ([^:\n—]+))?(?:\s*[:—]\s*(.+))?', goal)):
                paths = [part.strip() for part in review[2].split(',')] if review[2] else []
                self.review_roadmap(coordinator, review[1].upper(), review[3], emit, paths=paths)
                return
            if goal == 'estimate' and self.workspace.intent:
                duration = recorded_duration(forecast_for_goal(store, self.workspace.intent))
                if duration:
                    emit('Estimate', duration)
                    return
            if self.workspace.request is None:
                self.workspace.request = goal
            if subject := self.workspace.progress_subject(goal):
                rows = self.workspace.progress_rows(subject)
                emit('Workspace', '\n'.join(rows) if rows else (
                    f'No matching active saved goal for “{display(subject)}”. '
                    'Use /work to see saved goals or ask for a repository investigation.'))
                return
            if not direct and is_project_plan_request(goal):
                self.create_project_plan(coordinator, goal, emit)
                return
            if self.workspace.intent:
                revision_hash = store.inspect(self.workspace.intent)['intent']['revision_hash']
                Admission(store, self.workspace.intent, revision_hash).check()
            emit('Coordinator', 'Preparing a local editing worker.' if direct else 'Preparing a plan to delegate this request.')
            self.publish(('activity_phase', 'Preparing the local edit' if direct else 'Planning how to do the requested work'))
            context = '\n'.join(f'{kind}: {text[:750]}' for kind, text in list(self.messages)[-8:]
                                if kind in {'You', 'Plan', 'Coordinator report'})
            contents = goal + ('\n\nRecent coordinator context:\n' + context if context else '')
            had_intent = self.workspace.intent is not None
            state = store.materialize()
            active_caps = active_hard_window_ids(state, at_ms=int(time.time() * 1000))
            if direct:
                if not goal or len(goal) > 400:
                    raise ValueError('Use /implement followed by a task of 1–400 characters.')
                plan = Plan.local_edit(goal, model=coordinator.model)
            elif active_caps:
                if not self.workspace.intent:
                    self.workspace.intent = store.submit_intent(goal)['intent_id']
                revision_hash = store.inspect(self.workspace.intent)['intent']['revision_hash']
                admission = Admission(store, self.workspace.intent, revision_hash)
                planning = Assignment('Plan coordinator request', goal[:600], DECISION_STEPS * 2)
                attempt = admission.start(self.session_id, planning, 'plan')
                status = 'Needs review'
                try:
                    plan = coordinator.plan(contents, local_edit=local_edit)
                    status = 'Reported'
                finally:
                    admission.finish(attempt, planning, 'Stopped' if self.cancellation.requested else status)
            else:
                plan = coordinator.plan(contents, local_edit=local_edit)
        else:
            plan = confirmed
            had_intent = self.workspace.intent is not None
            state = store.materialize()
            active_caps = active_hard_window_ids(state, at_ms=int(time.time() * 1000))
            context = '\n'.join(f'{kind}: {text[:750]}' for kind, text in list(self.messages)[-8:]
                                if kind in {'You', 'Plan', 'Coordinator report'})
        if self.cancellation.requested:
            return
        self.publish(('plan', plan))
        if plan.kind == 'estimate':
            emit('Estimate', 'A worker will provide a heuristic estimate. Use “estimate” on a saved goal '
                 'to view its recorded comparable-run forecast.')
        revision = workspace_revision(self.workspace.root)
        step_note = ('No fixed Ozagia editing step limit' if plan.kind == 'implementation' and not active_caps
                     else f'up to {plan.steps} worker steps')
        if plan.kind == 'implementation' and len(plan.workers) > 1:
            stage_lines = '\n'.join(
                f'{step.id}: {step.title} — {step.task}'
                + (f' (after: {", ".join(step.depends_on)})' if step.depends_on else '')
                for step in plan.workers)
        else:
            stage_lines = '\n'.join(f'{step.title} — {step.task}' for step in plan.workers)
        emit('Plan', f'{plan.kind.capitalize()} · {plan.goal}\nWorkspace: {self.workspace.root}'
             f' · {step_note}\n' + stage_lines)
        if plan.boundary:
            emit('Coordinator', 'Needs a scope decision: ' + plan.boundary +
                 '\nNo workers started. Reply with a narrower request or use an interface that supports the required permission.')
            return
        if confirmed is None and plan.kind == 'implementation' and len(plan.workers) > 1:
            self.workspace.pending_plan = {
                'request': goal,
                'plan': dict(plan.payload(), boundary=plan.boundary),
            }
            emit('Coordinator', f'Are you sure? This starts the full plan graph of {len(plan.workers)} '
                 f'implementation tasks. No workers started. Reply yes to run all {len(plan.workers)} tasks, '
                 'or send a narrower request.')
            return
        if plan.follow_up:
            emit('Proposed continuation', f'{plan.follow_up.title} — {plan.follow_up.task}')
            if revision is None:
                emit('Continuation', 'Automatic continuation requires a clean Git checkout.')
        if not self.workspace.intent:
            self.workspace.intent = store.submit_intent(goal, interpretation=plan.goal)['intent_id']
        if not had_intent:
            self.publish(('workspace_goal', (self.workspace.intent, plan.goal)))
        detail = store.inspect(self.workspace.intent)
        self.publish(('project_status', detail['intent']))
        intent_revision = detail['intent']['revision_hash']
        admission = Admission(store, self.workspace.intent, intent_revision)
        admission.check()
        original = plan
        self.publish(('activity_phase', 'Checking scope and the work budget before starting agents'))
        plan = review_if_needed(coordinator, admission, plan, emit)
        if plan is None:
            return
        if plan != original:
            self.publish(('plan', plan))
            emit('Revised plan', ('Local implementation' if plan.kind == 'implementation' and not active_caps
                                  else f'{plan.steps} worker steps') + ' · ' + '; '.join(
                f'{step.title} — {step.task}' for step in plan.workers))
        baseline = admission.budget(plan)['upper_per_worker'] if plan.follow_up else None
        recorded = store.append_event(self.workspace.intent, 'terminal.coordinator_plan', {
            'request': goal, 'outcome': plan.goal, 'kind': plan.kind,
            'workers': [{'id': item.id, 'title': item.title, 'task': item.task, 'steps': item.steps,
                         'depends_on': list(item.depends_on)} for item in plan.workers],
            'follow_up': ({'title': plan.follow_up.title, 'task': plan.follow_up.task, 'steps': plan.follow_up.steps}
                          if plan.follow_up else None),
            'workspace_revision': revision.decode('ascii') if revision else None,
        }, expected_revision_hash=intent_revision)
        self.publish(('activity_phase', 'Waiting for the implementation agent' if plan.kind == 'implementation'
                         else 'Waiting for the agents to report back'))
        constraints = ({'implementation_request': goal}
                       if plan.kind == 'implementation' and (not direct or plan != original) else {})
        if auto_edit and not explicit_edit and context:
            constraints['context'] = context
        reports = []
        chain_complete = True
        steps_by_id = {step.id: step for step in plan.workers}
        has_graph = any(step.depends_on for step in plan.workers)
        if has_graph or (plan.kind == 'implementation' and len(plan.workers) > 1):
            remaining = {step.id: step for step in plan.workers}
            completed = {}
            total = len(plan.workers)
            while remaining:
                if self.cancellation.requested:
                    chain_complete = False
                    break
                ready = [step for step in plan.workers
                         if step.id in remaining
                         and all(dep in completed for dep in step.depends_on)]
                if not ready:
                    chain_complete = False
                    emit('Coordinator', f'Stopped the full plan: {len(remaining)} task(s) have unmet dependencies '
                                        'and were not started.')
                    break
                wave = [ready[0]] if plan.kind == 'implementation' else ready
                if plan.kind == 'implementation':
                    dep_context = '\n\n'.join(
                        f'{dep} · {steps_by_id[dep].title} · Reported:\n'
                        f'{display(completed[dep][1])[:1500]}'
                        for dep in wave[0].depends_on if dep in completed)
                    combined_context = '\n\n'.join(
                        part for part in (dep_context, constraints.get('context', '')) if part)
                else:
                    completed_context = '\n\n'.join(
                        f'{step.id} · {step.title} · Reported:\n'
                        f'{display(completed[step.id][1])[:1500]}'
                        for step in plan.workers if step.id in completed)
                    combined_context = '\n\n'.join(
                        part for part in (completed_context, constraints.get('context', '')) if part)
                label = (wave[0].title if len(wave) == 1 else f'{len(wave)} ready tasks')
                self.publish(('activity_phase', f'Task {total - len(remaining) + 1} of {total} · {label}'))
                wave_constraints = dict(constraints)
                if combined_context:
                    wave_constraints['context'] = combined_context[-6000:]
                stage_reports = coordinator.batch(
                    tuple(wave), kind=plan.kind, admission=admission,
                    intent_id=admission.intent_id, revision_hash=admission.revision, **wave_constraints)
                self.report(stage_reports, emit, kind=plan.kind)
                reports.extend(stage_reports)
                for step in wave:
                    remaining.pop(step.id, None)
                failed = next(((step, row) for step, row in zip(wave, stage_reports)
                               if row[1] != 'Reported'), None)
                if len(stage_reports) != len(wave) or failed is not None:
                    step, row = failed if failed is not None else (wave[0], ('', 'Needs review', '', ''))
                    chain_complete = False
                    emit('Coordinator', f'Stopped the full plan after {step.title} ({row[1]}). '
                                        f'{len(remaining)} remaining task(s) were not started.')
                    break
                for step, row in zip(wave, stage_reports):
                    completed[step.id] = (row[0], row[2])
        else:
            reports = coordinator.batch(plan.workers, kind=plan.kind, admission=admission,
                                        intent_id=admission.intent_id, revision_hash=admission.revision, **constraints)
            self.report(reports, emit, kind=plan.kind)
        if (plan.follow_up and revision and chain_complete and not self.cancellation.requested
                and all(status == 'Reported' for _, status, _, _ in reports)):
            context = '\n'.join(f'{title}: {answer}' for title, _, answer, _ in reports)
            observed = (admission.observed_peak(recorded['record']['seq'], {row[3] for row in reports})
                        if baseline is not None else None)
            self.publish(('offer', (plan.follow_up, revision, context, admission, observed, baseline, plan.kind)))
        elif plan.follow_up:
            emit('Continuation', 'Waiting: a worker needs review or the workspace could not be pinned.')

    def report(self, reports, emit, *, kind='investigation'):
        if kind == 'implementation':
            entries = [(title, status, implementation_lines(self.workspace.root, answer), worker_id)
                       for title, status, answer, worker_id in reports]
            self.publish(('implementation_report', entries))
            return
        lines = []
        for title, status, answer, _ in reports:
            notes = report_lines(answer)
            summary = '\n'.join(notes[:3 if kind == 'estimate' else 1])
            lines.append(f'{title} · {status}' + (f' — {summary[:320]}' if summary else ''))
        emit('Coordinator report', '\n'.join(lines) + '\nWorker observations are unverified. Ctrl+W opens details.')

    def review_roadmap(self, coordinator, code, question, emit, *, paths=()):
        store = self.workspace.store
        if not self.workspace.intent:
            raise ValueError('Open the saved roadmap goal before reviewing a work item.')
        intent_id = self.workspace.intent
        detail = store.inspect(intent_id)
        revision = detail['intent']['revision_hash']
        candidates = [row for row in detail['work'] if row['revision_hash'] == revision and row['kind'] == 'task'
                      and row['details'].get('roadmap_id') == code]
        if len(candidates) != 1:
            raise ValueError(f'Could not identify one current roadmap item named {code}.')
        work = candidates[0]
        source = work['details']['source_ref']
        evidence = pinned_excerpts(self.workspace.root, source, paths) if paths else []
        packet = {'item': work['title'], 'delivery_state': work['state'], 'pinned_criteria': work['details'],
                  'operator_supplied_context': question or 'No external evidence supplied.', 'pinned_sources': evidence}
        assignment = Assignment(f'Review {work["title"]}', json.dumps(packet, ensure_ascii=False), 4)
        admission = Admission(store, intent_id, revision)
        admission.check()
        self.publish(('activity_phase', f'Reviewing pinned roadmap item {code}'))
        self.publish(('project_status', detail['intent']))
        emit('Roadmap review', f'{work["title"]} · Read-only review; no delivery status changes.')
        ((_, status, answer, worker_id),) = coordinator.batch((assignment,), kind='roadmap-review', admission=admission)
        store.append_event(intent_id, 'roadmap.item_review', {
            'work_id': work['work_id'], 'roadmap_id': code, 'source_ref': source,
            'pinned_sources': [{key: value for key, value in row.items() if key != 'excerpt'} for row in evidence],
            'worker_id': worker_id, 'model': coordinator.model, 'status': status,
            'observation': answer if len(answer) <= 8000 else answer[:7930] + '\n[Preview capped; see the worker transcript for the full report.]',
            'verified': False,
        }, expected_revision_hash=revision)
        summary = '\n'.join(report_lines(answer, limit=5)) or 'No review text was returned.'
        emit('Roadmap review', f'{code} · {status}\n{summary}\nReview recorded. Delivery status unchanged.')

    def create_project_plan(self, coordinator, request, emit):
        projects = self.workspace.projects()
        store = self.workspace.store
        if self.workspace.intent:
            linked = {link['project_id'] for link in store.inspect(self.workspace.intent)['project_links']}
            if linked:
                projects = [project for project in projects if project['project_id'] in linked]
        if len(projects) != 1:
            raise ValueError('A project plan needs one destination. Register this workspace with ozagia project add, '
                             'or link the saved goal to one project with /link PROJECT before retrying.')
        project = projects[0]
        if not self.workspace.intent:
            self.workspace.intent = store.submit_intent(request, interpretation=f'Build the {project["name"]} project plan')[
                'intent_id']
        intent_id = self.workspace.intent
        detail = store.inspect(intent_id)
        revision = detail['intent']['revision_hash']
        if any(row['kind'] == 'milestone' and row['revision_hash'] == revision for row in detail['work']):
            emit('Project plan', 'This goal already has a native plan. Open /projects-view to inspect it.')
            return
        admission = Admission(store, intent_id, revision)
        admission.check()
        task = Assignment('Build a native project plan', request, 8)
        self.publish(('project_status', detail['intent']))
        self.publish(('activity_phase', 'Waiting for the planning agent to review the repository'))
        emit('Project plan', f'Reviewing the repository for {project["name"]}. No source edits or task execution.')
        reports = coordinator.batch((task,), kind='project-plan', admission=admission)
        if self.cancellation.requested:
            return
        if len(reports) != 1 or reports[0][1] not in {'Reported', 'Needs review'}:
            raise ValueError('The agent did not return a project plan. Ctrl+W opens the agent transcript.')
        proposal = parse_proposal(reports[0][2])
        if project not in self.workspace.projects() or store.inspect(intent_id)['intent']['revision_hash'] != revision:
            raise ValueError('The project or goal changed while planning. No plan records were added.')
        admission.check()
        milestones, tasks = record_plan(store, intent_id, project['project_id'], proposal)
        emit('Project plan', f'{project["name"]} · {milestones} milestones · {tasks} proposed tasks\n'
             + '\n'.join(f'{title} · {len(items)} tasks' for title, items in proposal[1])
             + '\nOpen /projects-view to inspect the plan. No proposed tasks were started.')

