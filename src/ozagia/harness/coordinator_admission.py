"""Bridge terminal worker dispatch to canonical outcomes admission."""
import json
from dataclasses import replace
from math import ceil
from statistics import mean, stdev
from time import time
from uuid import uuid4

from ozagia.core.outcomes.errors import OutcomeError, OutcomeTransitionError
from ozagia.core.outcomes.forecast import project_forecasts
from ozagia.core.outcomes.gates import gate_status
from ozagia.core.outcomes.quota import active_hard_window_ids, admit_work, assess_admission, settle_work

STEP_UNIT = 'worker-steps'
BUDGET_POLICY = 'terminal-worker-steps-v1'


def review_if_needed(coordinator, admission, plan, emit, *, observed=None, prior_upper=None, prior_kind=None):
    """Use a separate bounded reviewer before any additional dispatch."""
    from .coordinator import DECISION_STEPS, Assignment, Plan

    assessment = admission.budget(plan)
    remaining, upper = assessment['remaining'], assessment['upper_per_worker']
    if plan.kind == 'implementation' and remaining is None and observed is None:
        return plan
    exceeds_cap = remaining is not None and plan.steps > remaining
    assignments = (*plan.workers, plan.follow_up) if plan.follow_up else plan.workers
    exceeds_forecast = (upper is not None and any(step.steps > upper for step in assignments)
                        or observed is not None and prior_upper is not None and observed > prior_upper)
    if not exceeds_cap and not exceeds_forecast:
        return plan
    store, intent = admission.store, admission.intent_id
    details = store.inspect(intent)
    forecast = forecast_for_goal(store, intent)
    context = {'assessment': assessment, 'plan': plan.payload(),
               'intent': details['intent']['requested_outcome'], 'criteria': details['intent']['criteria'],
               'actual_steps': observed, 'previous_forecast_upper': prior_upper, 'previous_kind': prior_kind,
               'evidence_refs': [row['record_id'] for row in details['evidence'][-10:]],
               'duration_forecast_ref': forecast['event_ref'] if forecast else None}
    review = store.append_event(intent, 'terminal.budget_review_requested', context,
                                expected_revision_hash=admission.revision)
    decision, reason, chosen = 'escalate', 'No allowance remains for an independent review.', None
    if not coordinator.cancellation.requested and (remaining is None or remaining >= DECISION_STEPS):
        assignment = Assignment('Independent budget review', plan.goal, DECISION_STEPS)
        attempt = None
        try:
            attempt = admission.start(coordinator.reviewer, assignment, 'budget-review')
            verdict = coordinator.review_budget(context)
            decision, reason = verdict['decision'], verdict['reason'][:600]
            if decision == 'approve':
                chosen = plan
            elif decision == 'replan':
                chosen = replace(Plan.parse(json.dumps(verdict['plan'])), model=plan.model)
                if (chosen.kind != plan.kind or chosen.goal != plan.goal or chosen.boundary
                        or chosen.steps >= plan.steps or (chosen.follow_up and not plan.follow_up)):
                    raise ValueError('Proposed replan changed the outcome or failed to reduce the budget.')
        except (KeyError, OSError, ValueError, OutcomeError) as exc:
            decision, reason, chosen = 'escalate', str(exc)[:600], None
        finally:
            if attempt:
                admission.finish(attempt, assignment, 'Stopped' if coordinator.cancellation.requested else
                                 'Needs review' if decision == 'escalate' else 'Reported')
    if coordinator.cancellation.requested:
        decision, reason, chosen = 'escalate', 'Review interrupted.', None
    fresh = None
    if chosen:
        try:
            fresh = admission.budget(chosen)
            if fresh['remaining'] is not None and chosen.steps > fresh['remaining']:
                raise OutcomeTransitionError('The resulting plan exceeds the remaining hard allowance.')
        except OutcomeError as exc:
            decision, reason, chosen = 'escalate', str(exc)[:600], None
    review_ref = review['record']['record_id']
    store.append_event(intent, 'terminal.budget_review_decided', {
        'policy': BUDGET_POLICY, 'review_ref': review_ref, 'reviewer': coordinator.reviewer,
        'decision': decision, 'reason': reason, 'plan': chosen.payload() if chosen else None,
        'rechecked_allowance': fresh,
    }, causation_id=review_ref, expected_revision_hash=admission.revision)
    emit('Budget review', f'{decision.capitalize()} · {reason}')
    return chosen


def forecast_for_goal(store, intent_id):
    revision = store.inspect(intent_id)['intent']['revision_hash']
    return next((row for row in reversed(project_forecasts(store, intent_id))
                 if row['revision_hash'] == revision), None)


def recorded_duration(snapshot):
    if not snapshot:
        return None
    duration = snapshot['forecast']['verified_duration_ms']
    if not duration['sufficient_evidence']:
        return None
    return (f'Verified runs: {duration["p10"] / 1000:g}–{duration["p90"] / 1000:g}s '
            f'(median {duration["median"] / 1000:g}s; n={duration["observed_count"]}).\n'
            f'Comparable-run forecast: {snapshot["event_ref"]}. Applies to the saved goal.')


class Admission:
    def __init__(self, store, intent_id, revision):
        self.store, self.intent_id, self.revision = store, intent_id, revision

    def check(self):
        detail = self.store.inspect(self.intent_id)
        intent = detail['intent']
        if intent['revision_hash'] != self.revision or intent['state'] not in {'accepted', 'running'}:
            raise OutcomeTransitionError('The goal changed or is not executable.')
        for gate in detail['gates']:
            if gate['required'] and gate.get('revision_hash') == self.revision:
                gate_id = gate['gate_id']
                decision = gate_status(self.store, self.intent_id, gate_id)
                if decision.status != 'approved':
                    raise OutcomeTransitionError(f'Required decision {gate_id}: {decision.status}.')

    def budget(self, plan):
        """Observe the comparable goal cohort and applicable windows without reserving."""
        self.check()
        state = self.store.materialize()
        now = int(time() * 1000)
        required = sorted(active_hard_window_ids(state, at_ms=now))
        windows = [state.quota_window_latest[key] for key in required]
        remaining = None
        if windows:
            if any(window['unit'] != STEP_UNIT for window in windows):
                raise OutcomeTransitionError('This worker cannot enforce the active quota unit.')
            remaining = self.remaining_steps(state, now, windows, required)
        samples = []
        for record in reversed(state.records):
            if record.intent_id != self.intent_id or record.payload.get('kind') != 'terminal.worker_usage':
                continue
            data = record.payload['data']
            if (data.get('revision') == self.revision and data.get('kind') == plan.kind
                    and data.get('model') == plan.model and data.get('status') == 'Reported'
                    and plan.model is not None and type(data.get('steps')) is int and data['steps'] > 0):
                samples.append((record.record_id, data['steps']))
            if len(samples) == 20:
                break
        values = [steps for _, steps in samples]
        expected = round(mean(values) * 1000) if len(values) >= 5 else None
        deviation = round(stdev(values) * 1000) if expected is not None else None
        upper = ceil((expected + 2 * deviation) / 1000) if expected is not None else None
        return {'policy': BUDGET_POLICY, 'revision': self.revision, 'unit': STEP_UNIT,
                'remaining': remaining, 'windows': windows, 'planned': plan.steps,
                'sample_refs': [ref for ref, _ in samples], 'observed_steps': values,
                'expected_millisteps': expected, 'sd_millisteps': deviation,
                'upper_per_worker': upper, 'model': plan.model}

    def remaining_steps(self, state, now, windows, required):
        # The shared quota function rejects a non-fitting amount.
        low, high = 0, min(window['limit_units'] for window in windows)
        while low < high:
            amount = (low + high + 1) // 2
            try:
                assess_admission(state, intent_id=self.intent_id, at_ms=now,
                                 units=amount, unit=STEP_UNIT, windows=windows,
                                 required_window_ids=required)
            except OutcomeTransitionError as exc:
                if not str(exc).startswith('quota admission exceeds required window '):
                    raise
                high = amount - 1
            else:
                low = amount
        return low

    def start(self, worker_id, assignment, kind, *, uncapped=False):
        self.check()
        now = int(time() * 1000)
        state = self.store.materialize()
        required = sorted(active_hard_window_ids(state, at_ms=now))
        reservation = None
        windows = [state.quota_window_latest[key] for key in required]
        if uncapped and windows:
            raise OutcomeTransitionError('A hard quota became active before dispatch. Retry within that budget.')
        if any(window['unit'] != STEP_UNIT for window in windows):
            raise OutcomeTransitionError('This worker cannot enforce the active quota unit.')
        work = self.store.add_work(self.intent_id, assignment.title, kind='terminal-worker',
                                   revision_hash=self.revision,
                                   details={'assignment': assignment.task, 'mode': kind,
                                             'max_worker_steps': None if uncapped else assignment.steps})
        work_id = work['work_id']
        try:
            if required:
                key = 'terminal-' + uuid4().hex
                admit_work(self.store, self.intent_id, work_id, key, assignment.steps,
                           unit=STEP_UNIT, windows=windows, required_window_ids=required, now_ms=now)
                reservation = key
            self.check()
            baseline = self.store.delta_head(self.intent_id)
            attempt = self.store.start_attempt(self.intent_id, work_id, revision_hash=self.revision,
                                               worker_ref=worker_id, quota_reservation_id=reservation,
                                               baseline_ref=baseline)
        except OutcomeError:
            self.store.transition_work(self.intent_id, work_id, 'cancelled', expected_state='queued',
                                       reason='Worker admission changed before dispatch')
            if reservation:
                settle_work(self.store, self.intent_id, reservation, disposition='released')
            raise
        return attempt['attempt_id'], reservation

    def finish(self, attempt, assignment, status, *, steps=None, kind=None, model=None, worker_id=None):
        attempt_id, reservation = attempt
        outcome = {'Reported': 'succeeded', 'Stopped': 'cancelled'}.get(status, 'failed')
        self.store.finish_attempt(self.intent_id, attempt_id, outcome, detail=status)
        if reservation:
            # The transport does not yet provide authoritative usage for all
            # exits. Conservatively charge the whole reservation.
            settle_work(self.store, self.intent_id, reservation,
                        disposition='settled', actual_units=assignment.steps)
        if steps is not None:
            self.store.append_event(self.intent_id, 'terminal.worker_usage', {
                'revision': self.revision, 'attempt_id': attempt_id, 'steps': steps,
                'kind': kind, 'model': model, 'status': status, 'worker_id': worker_id,
            }, idempotency_key=f'terminal.usage:{attempt_id}')

    def observed_peak(self, after, worker_ids):
        state = self.store.materialize()
        return max((record.payload['data']['steps'] for record in state.records
                    if record.seq > after and record.intent_id == self.intent_id
                    and record.payload.get('kind') == 'terminal.worker_usage'
                    and record.payload['data'].get('worker_id') in worker_ids), default=None)
