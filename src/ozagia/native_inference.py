"""Operator inference inspection and isolated routing and loopback exercises."""

import contextlib
import json
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal, DecimalException, Inexact, localcontext
from pathlib import Path
from types import SimpleNamespace

from ozagia import native_inference_read as loopback
from ozagia.config import state_dir
from ozagia.core import intent_settings, settings
from ozagia.core.access import Grants, LOCAL_OPERATOR
from ozagia.core.agent_bridge import Actor, HIDDEN_CHARS_RE, RunBridge, RunError, local_actor
from ozagia.core.inference_profiles import validate_profile
from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import EffectivePolicy, IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment, resolve_shadow
from ozagia.core.project_registry import active_registrations
from ozagia.harness.agent_service import AgentService, PROTOCOL


@dataclass(frozen=True)
class Snapshot:
    """Host-authorized, display-safe facts for one principal and policy revision."""

    project: str
    policy_revision: str
    policy: EffectivePolicy
    catalog: CatalogSnapshot
    # Complete scoped recover() rows, or None for missing/partial accounting.
    charges: tuple[Mapping, ...] | None = None


def _money(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError("invalid charge")
    return amount


def _budget(charges):
    # Match the reservation ledger: never display a rounded-down hold.
    with localcontext() as ctx:
        ctx.traps[Inexact] = True
        return _budget_totals(charges)

def _budget_totals(charges):
    if charges is None:
        return None
    held = actual = booked = Decimal(0)
    seen = set()
    try:
        for row in charges:
            if not row['id'] or row['id'] in seen:
                return None
            seen.add(row['id'])
            amount = _money(row['budget_amount'])
            if row['budget_state'] in ('reserved', 'unknown'):
                held += amount
            elif row['budget_state'] == 'completed':
                receipt = row['receipt'] or {}
                if 'actual_spend' not in receipt:
                    booked += amount
                elif _money(receipt['actual_spend']) == amount:
                    actual += amount
                else:
                    return None
            else:
                return None
    except (KeyError, TypeError, ValueError, DecimalException):
        return None
    return held, actual, booked


def inference_view(grants: Grants, project: str, load: Callable[[], Snapshot], *,
                   policy_revision: str, catalog_revision: str, task: str = 'question',
                   pin: str | None = None, evidence: Mapping | None = None) -> dict:
    """Simulate one task against a host snapshot, requiring current revisions."""
    rows = []
    view = {'title': 'Inference · simulation only', 'rows': rows}
    if not project or grants.system_allowed is not True or not grants.allows(project, 'owner'):
        return view
    snapshot = load()
    if snapshot.project != project:
        return view
    catalog = snapshot.catalog
    if (not policy_revision or not catalog_revision or policy_revision != snapshot.policy_revision
            or catalog_revision != catalog.revision):
        rows.append(dict(id='route', label='blocked', detail='Stale policy or catalog; refresh required'))
        return view

    policy = snapshot.policy
    locality = policy.get('locality')
    cap = policy.get('budget_cap')
    rows.append(dict(id='policy', label=f'{project} · policy {policy_revision}',
                     detail=f'Catalog {catalog_revision} · locality {locality.value if locality else "unset"}'))
    budget = _budget(snapshot.charges)
    detail = 'Accounting unavailable'
    if budget is not None:
        held, actual, booked = budget
        detail = f'Held {held} · actual {actual} · completed without actuals {booked}'
    rows.append(dict(id='budget', label=f'Cap {cap.value}' if cap and cap.kind == 'mandatory' else 'No hard cap',
                     detail=detail))
    route, _ = _route(policy, catalog, budget, task, pin, evidence)
    rows.insert(0, route)
    if len({d.id for d in catalog.deployments}) != len(catalog.deployments):
        return view
    for d in catalog.deployments:
        location = {True: 'local', False: 'remote', None: 'location unknown'}[d.local]
        health = {True: 'available', False: 'unavailable', None: 'unverified'}[d.available]
        latency = f'{d.latency_ms} ms' if d.latency_ms is not None else 'latency unknown'
        price = d.max_cost if d.max_cost is not None else 'unknown'
        rows.append(dict(id=f'deployment:{d.id}', label=f'{d.id} · {health}',
                         detail=f'{location} · {", ".join(d.capabilities)} · {latency} · max cost {price}'))
    return view


def _route(policy, catalog, budget, task, pin, evidence):
    result = resolve_shadow(task=task, policy=policy, catalog=catalog, evidence=evidence, pin=pin)
    route, reason = result.route, result.reason
    chosen = None
    if result.deployment is not None:
        chosen = next(d for d in catalog.deployments if d.id == result.deployment)
        cap = policy.get('budget_cap')
        try:
            cost = _money(chosen.max_cost)
            with localcontext() as ctx:
                ctx.traps[Inexact] = True
                insufficient = cap and (cap.kind != 'mandatory' or budget is None
                                        or sum(budget) + cost > _money(cap.value))
            if insufficient:
                route, reason = 'blocked', 'Shared budget unavailable or insufficient'
            else:
                reason = f'{chosen.id} · {reason}'
        except Inexact:
            route, reason = 'blocked', 'Shared budget unavailable or insufficient'
        except (ValueError, DecimalException):
            route, reason = 'blocked', 'Price unavailable'
    return _row('route', route, reason), chosen


def profiles_view(bridge: RunBridge, actor: Actor) -> dict:
    """Operator service status; suppress session identity and unlisted profiles."""
    unavailable = {'title': 'Inference profiles unavailable', 'rows': []}
    if not actor.grants.system_allowed:
        return unavailable
    try:
        status = bridge.inference_status()
    except (RunError, OSError):
        return unavailable
    rows = [dict(id='service', label=status['state'], detail=status['model_source'])]
    seen = set()
    for profile in status['profiles']:
        ident = profile['id']
        if not ident or ident in seen or HIDDEN_CHARS_RE.search(ident):
            return unavailable
        seen.add(ident)
        role = 'active' if ident == status['active_profile'] else (
            'previous' if ident == status['previous_profile'] else 'listed')
        label = profile['label'] or ident
        detail = f"{profile['model'] or 'default model'} · revision {profile['revision'] or 'unknown'}"
        rows.append(dict(id=f'profile:{ident}', label=HIDDEN_CHARS_RE.sub('', f'{label} · {role}'),
                         detail=HIDDEN_CHARS_RE.sub('', detail)))
    return {'title': 'Inference profiles · service scope', 'rows': rows}


def mesh_usage_view(bridge: RunBridge, actor: Actor) -> dict:
    """Separate operator-wide mesh accounting, never mixed with project caps."""
    try:
        usage = bridge.mesh_usage(actor)
    except (RunError, OSError):
        return {'title': 'Mesh usage unavailable', 'rows': []}
    return {'title': 'Mesh usage · operator scope', 'rows': [
        dict(id='actual', label=f"Settled {usage['settled']}", detail=f"{usage['actual_micro_usd']} micro-USD actual"),
        dict(id='held', label=f"Unknown {usage['unknown']}", detail=f"{usage['reserved_micro_usd']} micro-USD reserved"),
        dict(id='tokens', label=f"{usage['elapsed_ms']} ms elapsed",
             detail=f"{usage['input_tokens']} input · {usage['output_tokens']} output tokens"),
    ]}


def demo_view(*, task='question', pin=None) -> dict:
    source = Provenance('explicit', 'atlas', 7)
    policy = resolve_policy([IntentRule('locality', 'host_only', 'mandatory', source),
                             IntentRule('budget_cap', 1, 'mandatory', source)])
    catalog = CatalogSnapshot('c12', (
        Deployment('edge/code', True, True, ('answer', 'code'), 120, 0.25),
        Deployment('cloud/fast', False, True, ('answer',), 40, 0.10),
        Deployment('edge/reviewer', True, False, ('independent_review',), None, None),
    ))
    charges = (dict(id='a1', budget_state='unknown', budget_amount='0.50'),
               dict(id='a2', budget_state='completed', budget_amount='0.20', receipt={'actual_spend': '0.20'}))
    return inference_view(LOCAL_OPERATOR, 'atlas', lambda: Snapshot('atlas', '7', policy, catalog, charges),
                          policy_revision='7', catalog_revision='c12', task=task, pin=pin)


def _row(ident, label, detail):
    return dict(id=ident, label=label, detail=detail)


def _page(title, *rows):
    return dict(title=title, rows=list(rows), show_details=True)


class _Navigation:
    section = None

    def back(self) -> dict | None:
        if self.section is None:
            return None
        focus, self.section = self.section, None
        return dict(self.view(), focus=focus)


def _registered_root(root, project_id):
    projects = active_registrations(root)
    matches = [p.root.resolve() for p in projects if p.project_id == project_id]
    if len(matches) != 1 or sum(p.root.resolve() == matches[0] for p in projects) != 1:
        raise ValueError('ambiguous or inactive project')
    return matches[0]


class _Service(_Navigation):
    def __init__(self, root, project_id, socket):
        self.registry, self.project = root, project_id
        self.bridge = RunBridge(_registered_root(root, project_id), socket)

    def view(self) -> dict:
        if self.section is None:
            return _page('Inference · read only',
                         _row('profiles', 'Service profiles', 'Drain state, models and revisions'),
                         _row('usage', 'Mesh usage', 'Operator totals · separate from project budgets'))
        actor = local_actor()
        try:
            if (actor.grants.system_allowed is not True or not actor.grants.allows(self.project, 'owner')
                    or _registered_root(self.registry, self.project) != self.bridge.owner_root):
                return _page('Inference unavailable')
            if self.section == 'usage':
                # mesh_usage alone does not check service protocol or workspace identity.
                self.bridge.inference_status()
                result = mesh_usage_view(self.bridge, actor)
            else:
                result = profiles_view(self.bridge, actor)
        except (RunError, OSError, ValueError):
            return _page('Inference unavailable')
        return dict(result, show_details=True)

    def open(self, row_id) -> dict:
        if self.section is None and row_id in ('profiles', 'usage'):
            self.section = row_id
        return self.view()


def local_controller(root, project_id, socket):
    """Bind a trusted local operator socket to one active project."""
    return _Service(root, project_id, socket)


_CATALOG = CatalogSnapshot('c12', (
    Deployment('edge/code', True, True, ('answer', 'code'), 120, 0.60),
    Deployment('cloud/fast', False, True, ('answer',), 40, 0.10),
    Deployment('edge/reviewer', True, False, ('independent_review',), None, 0.30),
    Deployment('edge/unpriced', True, True, ('answer',), 50, None),
))
_TASKS = ('question', 'change', 'change_review')
_PIN = 'models.tasks.question'


@dataclass
class _Scenario:
    task: str
    pin: str | None
    fresh: bool

    def cycle(self, field):
        if field == 'task':
            self.task = _TASKS[(_TASKS.index(self.task) + 1) % len(_TASKS)]
        elif field == 'pin':
            pins = (None, *(d.id for d in _CATALOG.deployments))
            self.pin = pins[(pins.index(self.pin) + 1) % len(pins)] if self.pin in pins else None
        elif field == 'evidence':
            self.fresh = not self.fresh

    def rows(self, policy, budget, stale):
        yield _row('task', f'Task · {self.task}', 'Cycle task')
        yield _row('pin', f'Pin · {self.pin or "automatic"}', 'Cycle exact pin or automatic')
        yield _row('evidence', 'Evidence · ' + ('fresh' if self.fresh else 'absent'), 'Toggle question evidence')
        if stale:
            yield _row('route', 'blocked', 'Stale catalog · refresh in demo')
            return

        evidence = dict(fresh=self.fresh, sufficient=self.fresh)
        route, chosen = _route(policy, _CATALOG, budget, self.task, self.pin, evidence)
        target = chosen or next((d for d in _CATALOG.deployments if d.id == self.pin), None)
        if route['label'] == 'reuse_evidence':
            price, fallback = 'No inference needed', 'Not needed'
        else:
            price = f'Max cost {target.max_cost}' if target and target.max_cost is not None else 'Price unknown'
            fallback = 'No eligible route'
            if self.pin:
                fallback = 'None · exact pin required'
            elif chosen and route['label'] != 'blocked':
                outage = replace(_CATALOG, deployments=tuple(d for d in _CATALOG.deployments if d != chosen))
                other, _ = _route(policy, outage, budget, self.task, None, evidence)
                fallback = f"If {chosen.id} fails: {other['label']} · {other['detail']}"
        yield dict(route, detail=f"{price} · {route['detail']}")
        yield _row('fallback', 'Fallback', fallback)
        exclusions = []
        for d in _CATALOG.deployments:
            probe, _ = _route(policy, _CATALOG, budget, self.task, d.id, evidence)
            if probe['label'] == 'blocked':
                exclusions.append(f"{d.id}: {probe['detail']}")
            elif self.pin and self.pin != d.id:
                exclusions.append(f'{d.id}: different exact pin required')
        yield _row('excluded', 'Exclusions · exact pin checks', '\n'.join(exclusions) or 'None')


class _FixtureBridge(RunBridge):
    """Use the normal bridge plans and status validation without opening a listener."""

    def __init__(self, root):
        super().__init__(root, root / 'unused.sock', map_path=root / 'sessions.json',
                         requests_path=root / 'requests.json')
        profiles = {key: validate_profile(dict(id=key, label=label, model=model))
                    for key, label, model in [('primary', 'Primary', 'edge/code'),
                                              ('standby', 'Standby', 'edge/backup')]}
        launch = profiles['primary']
        mesh = SimpleNamespace(principal='operator', mesh='fixture',
                               authorize=lambda p, m, op: (p, m, op) == ('operator', 'inference:fixture', 'usage'),
                               owner=SimpleNamespace(usage=lambda _: [
                                   dict(principal='operator', actual=12, receipt=dict(input=80, output=20, elapsed_ms=135)),
                                   dict(principal='operator', reserved=30)]))
        self.service = AgentService(root, None, ['--model', launch['model']], profiles=profiles,
                                    profile=launch, inference_mesh=mesh)

    def _rpc(self, op, **fields):
        if op not in {'status', 'mesh_usage', 'select_inference', 'drain', 'resume', 'stop'}:
            raise ValueError('Unsupported drill operation')
        try:
            return dict(ok=True, **self.service.handle(dict(op=op, protocol=PROTOCOL, **fields)))
        except (ValueError, PermissionError):
            return dict(ok=False)

    def control(self, op):
        if not self._rpc(op)['ok']:
            raise ValueError('Service refused operation')


class _ProfileDrill:
    def __init__(self, root, policy):
        self.bridge = _FixtureBridge(root)
        self.policy = policy
        self.plan = None
        self.selected = 'primary'
        self.notice = 'Launch profile · primary'
        self.history = []

    def view(self):
        try:
            status = self.bridge.inference_status()
        except (RunError, OSError):
            return _page('Disposable service unavailable')
        active = status['active_profile']
        draining = status['state'] == 'draining'
        busy = bool(status['active_session']) or status['state'] == 'busy'
        rows = [_row('health', f"AgentService · {status['state']}", f"{active} · {status['model']} · {self.notice}"),
                _row('capacity', 'Turn capacity', f"{int(not draining and not busy)}/1 accepting · provider quota unknown")]
        for p in status['profiles']:
            role = 'active' if p['id'] == active else 'previous' if p['id'] == status['previous_profile'] else 'listed'
            rows.append(_row('profile:' + p['id'], f"{p['label']} · {role}", f"{p['model']} · {p['revision']}"))
        if not draining:
            rows.append(_row('drain', 'Drain service', 'Block new turns before changes'))
        else:
            if self.plan and not busy:
                plan = self.plan
                rows.extend([_row('confirm', 'Confirm reviewed switch',
                                  f"{plan['current']['model_override']} → {plan['profile_id']} · {plan['model']} · "
                                  f"revision {plan['profile_revision']}"),
                             _row('cancel', 'Discard review', 'Keep current selection')])
            elif not busy:
                if active != self.selected:
                    rows.append(_row('recover', 'Review recovery', 'Restore last confirmed profile · ' + self.selected))
                elif active == 'primary':
                    rows.append(_row('preview', 'Review standby switch', 'Service scope · edge/backup'))
                else:
                    rows.append(_row('rollback', 'Review rollback', 'Restore launch profile · edge/code'))
            if not busy:
                rows.append(_row('restart', 'Restart disposable service', 'Reset to launch profile and discard review'))
            rows.append(_row('resume', 'Resume service', 'Accept turns again · discard review'))
        usage = mesh_usage_view(self.bridge, local_actor())
        rows.append(_row('usage', 'Fixture mesh usage', usage['title']))
        rows.extend(usage['rows'])
        rows.append(_row('fallback', 'Simulate fallback', 'Fixture outage · locality test only · no budget reservation'))
        rows.extend(_row(f'event:{i}', 'Fallback simulation', detail) for i, detail in enumerate(reversed(self.history)))
        return _page('Disposable service · no backend', *rows)

    def _fallback(self):
        status = self.bridge.inference_status()
        other = next(p['model'] for p in status['profiles'] if p['id'] != status['active_profile'])
        catalog = CatalogSnapshot('drill', (Deployment(status['model'], True, False, ('answer',), None, 0.6),
                                            Deployment('cloud/fast', False, True, ('answer',), 40, 0.1),
                                            Deployment(other, True, True, ('answer',), 150, 0.6)))
        remote = resolve_shadow(task='question', policy=self.policy, catalog=catalog, pin='cloud/fast')
        local = resolve_shadow(task='question', policy=self.policy, catalog=catalog)
        self.history.append(f"{status['model']} down · cloud {remote.route}: {remote.reason} · "
                            f"candidate {local.deployment or 'none'} · no switch")
        self.history = self.history[-5:]

    def act(self, action):
        try:
            if action == 'fallback':
                self._fallback()
            elif action in ('drain', 'resume'):
                self.plan = None
                self.bridge.control(action)
            elif action == 'restart':
                self.plan = None
                replacement = _FixtureBridge(self.bridge.owner_root)
                self.bridge.control('stop')
                self.bridge = replacement
                self.notice = 'Restarted at launch profile · last confirmed ' + self.selected
            elif action in ('preview', 'rollback', 'recover'):
                target = {'preview': 'standby', 'rollback': 'primary', 'recover': self.selected}[action]
                self.plan = self.bridge.inference_plan(target)
            elif action == 'cancel':
                self.plan = None
            elif action == 'confirm':
                plan, self.plan = self.plan, None
                self.selected = self.bridge.select_inference(plan)['active_profile']
                self.notice = 'Confirmed ' + self.selected
        except (RunError, ValueError, OSError):
            self.plan = None
            self.notice = 'Service refused change · refresh and review again'


class _Demo(_Navigation):
    def __init__(self, root):
        self.root = root
        source = Provenance('explicit', 'atlas', 7)
        self.policy = resolve_policy([IntentRule('locality', 'host_only', 'mandatory', source),
                                      IntentRule('budget_cap', 1, 'mandatory', source)])
        self.task, self.pin = 'question', None
        self.fresh = self.stale = False
        self.proposal = self.applied = None
        self.notice = ''
        self.receipt_path = root / 'fixture-receipt.json'
        self.drill = None
        self.read_review = None
        self.drop_reply = False
        self.read_notice = ''

    def back(self):
        self.read_review = None
        if self.section == 'service':
            self.drill.plan = None
        return super().back()

    def _owner(self):
        # Each read reopens the durable ledger. This driver has no backend.
        def lost_ack(deployment, task):
            if deployment == 'edge/code' and task == 'sample':
                self.root.joinpath('sample.txt').read_text(encoding='utf-8')
                self.read_completed = True
            return None

        return LocalAssignmentOwner(self.root / 'assignments.db', lost_ack)

    def _saved_pin(self):
        # Only the disposable repository layer; never inherit host/user pins.
        path = settings.repo_config_path(self.root)
        if not path.exists():
            return None
        with path.open('rb') as stream:
            return tomllib.load(stream).get('models', {}).get('tasks', {}).get('question')

    def _simulation(self, charges):
        snapshot = Snapshot('atlas', '7', self.policy, _CATALOG, charges)
        return inference_view(LOCAL_OPERATOR, 'atlas', lambda: snapshot, policy_revision='7',
                              catalog_revision='c11' if self.stale else 'c12', task=self.task,
                              pin=self.pin or (self._saved_pin() if self.task == 'question' else None),
                              evidence={'fresh': self.fresh, 'sufficient': self.fresh})['rows']

    def _read_page(self, route, charges):
        totals = _budget(charges)
        rows = [route, _row('cap', 'Atlas · revision 7 · cap 1',
                            'Held %s · actual %s · booked %s' % totals if totals else 'Accounting unavailable')]
        matches = [c for c in charges if c['task'] == loopback.TASK]
        if len(matches) > 1:
            self.read_review = None
            return _page('Loopback read · conflicting assignments', *rows)
        charge = matches[0] if matches else None
        eligible = (not charge and route['label'] == 'inference_candidate'
                    and route['detail'].startswith(loopback.MODEL + ' '))
        if not eligible or self.read_review != (totals, self.drop_reply):
            self.read_review = None
        if charge:
            if charge['budget_state'] == 'completed' and charge['state'] == 'revoked':
                rows.append(_row('revoked', 'Access revoked', 'Charge settled · answer withheld'))
            elif charge['budget_state'] == 'completed':
                receipt = charge['receipt']
                usage = receipt['usage']
                rows.append(_row('answer', 'Synthetic answer · ' + receipt['outcome'],
                                 f"{usage['prompt_tokens']} input · {usage['completion_tokens']} output tokens · "
                                 f"actual {receipt['actual_spend']} · no replay"))
            else:
                rows.append(_row('lookup', 'Check endpoint receipt',
                                 f"{charge['state']} · keep hold until verified · no retry"))
        elif eligible:
            rows.append(_row('prompt', 'One synthetic question · edge/code', loopback.PROMPT))
            mode = 'Drop reply' if self.drop_reply else 'Return reply'
            if self.read_review:
                rows.extend([_row('confirm', 'Confirm one loopback read',
                                  f'{mode} · 127.0.0.1 · reserve 0.60 · max 4 output tokens · 2 s HTTP timeout'),
                             _row('cancel', 'Cancel review', 'No request or reservation')])
            else:
                rows.extend([_row('reply', mode, 'Toggle lost reply after endpoint completion'),
                             _row('review', 'Review loopback read', 'Read only · synthetic usage at 0.02 per token')])
        else:
            rows.append(_row('blocked', 'Read unavailable', 'Requires a current automatic question route to edge/code'))
        if self.read_notice:
            rows.append(_row('status', 'Owner response', self.read_notice))
        return _page('Loopback read · disposable synthetic endpoint', *rows)

    def _read_action(self, action):
        if action == 'reply':
            self.drop_reply = not self.drop_reply
        elif action == 'review':
            self.read_review = (_budget(self._owner().recover()), self.drop_reply)
        elif action == 'cancel':
            self.read_review = None
        elif action == 'confirm':
            self.read_review = None
            result = loopback.run(self.root, self.policy, _CATALOG, drop=self.drop_reply)
            self.read_notice = result.reason or result.status
        elif action == 'lookup':
            charge, = [c for c in self._owner().recover() if c['task'] == loopback.TASK]
            result = loopback.reconcile(self.root, charge['id'])
            self.read_notice = result.reason or result.status

    def view(self) -> dict:
        if self.section == 'service':
            return self.drill.view()
        charges = tuple(self._owner().recover())
        if self.section == 'compare':
            budget = _budget(charges)
            # Six rows per column keeps both scenarios on one native host page.
            rows = [dict(row, id=f'{side}:{row["id"]}', group=f'Scenario {side}')
                    for side, scenario in self.scenarios.items()
                    for row in scenario.rows(self.policy, budget, self.stale)]
            return dict(_page('Routing what-if · host only · cap 1 · simulation only', *rows), layout='board')
        route, *facts = self._simulation(charges)
        if self.section == 'read':
            return self._read_page(route, charges)
        if self.section == 'catalog':
            return _page('Catalog · simulate an exact pin', route,
                         _row('automatic', 'Clear simulation pin', 'Use repository rules'), *facts[2:])
        if self.section == 'settings':
            rows = [_row('saved', 'Repository · question', self._saved_pin() or 'Automatic')]
            if self.proposal:
                rows.append(_row('apply', 'Confirm reviewed pin', self.proposal.diff))
            elif self.applied:
                rows.append(_row('rollback', 'Restore previous settings', 'Requires unchanged applied revision'))
            else:
                rows.append(_row('preview', 'Preview question pin', 'edge/code · disposable repository only'))
            return _page('Inference settings · disposable', *rows)
        if self.section == 'budget':
            totals = _budget(charges)
            rows = [_row('cap', 'Atlas · revision 7 · cap 1',
                         'Held %s · actual %s · booked %s' % totals if totals else 'Accounting unavailable')]
            for charge in charges:
                rows.append(_row('charge:' + charge['id'], charge['task'],
                                 f"{charge['budget_state']} · {charge['budget_amount']}"))
                if charge['task'] == 'sample' and charge['budget_state'] == 'unknown':
                    rows.extend([_row('missing', 'Check without a receipt', 'Keep uncertain spend held'),
                                 _row('recover', 'Reconcile fixture receipt', 'Validate identity and spend · no retry')])
            if any(c['task'] == loopback.TASK and c['budget_state'] != 'completed' for c in charges):
                rows.append(_row('resume-read', 'Recover loopback read', 'Inspect held assignment · no request'))
            if not charges and route['label'] == 'inference_candidate':
                rows.append(_row('reserve', 'Run one local fixture read', 'Reserve 0.60 · simulate lost acknowledgement'))
            if self.notice:
                rows.append(_row('result', 'Owner response', self.notice))
            return _page('Disposable budget · fixture units', route, *rows)
        return _page('Inference · disposable simulation', route,
                     _row('task', f'Task · {self.task}', 'Cycle question, change and review'),
                     _row('evidence', 'Evidence · ' + ('fresh' if self.fresh else 'absent'), 'Toggle question evidence'),
                     _row('revision', 'Catalog · ' + ('stale' if self.stale else 'current'), 'Toggle revision mismatch'),
                     _row('catalog', 'Catalog and pins', f'{self.pin or "Repository rules"} · host only'),
                     _row('settings', 'Repository settings', 'Review, apply or restore a question pin'),
                     _row('budget', 'Budget and recovery', 'Atlas · cap 1 · local fixture only'),
                     _row('service', 'Service profiles', 'Drain, review, restart, recover and inspect fixture usage'),
                     _row('compare', 'Compare routing scenarios', 'Cycle task, pin and evidence side by side'),
                     _row('read', 'Loopback inference read', 'Review one synthetic question · shared demo budget'))

    def _settings_action(self, action):
        if not state_dir(self.root).is_relative_to(self.root):
            raise settings.SettingsError('External lock directory')
        if action == 'preview':
            self.proposal = intent_settings.propose(self.root, {_PIN: 'edge/code'})
        elif action == 'apply':
            proposal, self.proposal = self.proposal, None
            reviewed = intent_settings.review(proposal, reviewed_diff=proposal.diff, base_digest=proposal.base_digest)
            self.applied = intent_settings.apply(reviewed)
        elif action == 'rollback':
            intent_settings.rollback(self.applied)
            self.applied = None

    def _lookup(self, ident):
        try:
            receipt = json.loads(self.receipt_path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return None
        return receipt if receipt.get('assignment_id') == ident else None

    def _budget_action(self, action):
        owner = self._owner()
        if action == 'reserve':
            self.root.joinpath('sample.txt').write_text('Atlas fixture', encoding='utf-8')
            self.read_completed = False
            result = owner.assign(authority=Authority('operator', 'sample', '7', True, True, True),
                                  task='question', policy=self.policy, catalog=_CATALOG,
                                  capability='answer', max_cost=0.60, ttl=60, enabled=True)
            if self.read_completed and result.status == 'unknown':
                receipt = dict(assignment_id=result.assignment_id, task_id='sample', policy_revision='7',
                               principal='operator', read_only=True, actual_spend='0.20')
                self.receipt_path.write_text(json.dumps(receipt), encoding='utf-8')
        elif action in ('missing', 'recover'):
            charge, = [c for c in owner.recover() if c['task'] == 'sample']
            lookup = self._lookup if action == 'recover' else lambda _: None
            result = owner.reconcile(charge['id'], owner_lookup=lookup)
        else:
            return
        self.notice = result.reason or result.status

    def open(self, row_id) -> dict:
        current = self.view()
        if row_id not in [r['id'] for r in current['rows']]:
            return current
        if self.section == 'read':
            self._read_action(row_id)
        elif self.section == 'service':
            self.drill.act(row_id)
        elif row_id == 'service':
            if self.drill is None:
                self.drill = _ProfileDrill(self.root, self.policy)
            self.section = row_id
        elif self.section == 'settings':
            try:
                self._settings_action(row_id)
            except (settings.SettingsError, OSError):
                return _page('Settings unavailable · check revision and state directory')
        elif self.section == 'budget':
            if row_id == 'resume-read':
                self.section = 'read'
            else:
                self._budget_action(row_id)
        elif self.section == 'catalog':
            if row_id == 'automatic' or row_id.startswith('deployment:'):
                self.pin = None if row_id == 'automatic' else row_id.removeprefix('deployment:')
        elif self.section == 'compare':
            side, field = row_id.split(':', 1)
            self.scenarios[side].cycle(field)
            return dict(self.view(), focus=row_id)
        elif row_id == 'compare':
            pin = self.pin or (self._saved_pin() if self.task == 'question' else None)
            baseline = _Scenario(self.task, pin, self.fresh)
            self.scenarios = {'A': baseline, 'B': replace(baseline, pin=None if pin else 'cloud/fast')}
            self.section = row_id
        elif row_id in ('catalog', 'settings', 'budget', 'read'):
            self.section = row_id
        elif row_id == 'task':
            self.task = _TASKS[(_TASKS.index(self.task) + 1) % len(_TASKS)]
        elif row_id == 'evidence':
            self.fresh = not self.fresh
        elif row_id == 'revision':
            self.stale = not self.stale
        return self.view()


def demo_controller(stack: contextlib.ExitStack):
    """Keep the demo repository and assignment database only until stack exit."""
    root = stack.enter_context(tempfile.TemporaryDirectory(prefix='ozagia-inference-'))
    return _Demo(Path(root).resolve())
