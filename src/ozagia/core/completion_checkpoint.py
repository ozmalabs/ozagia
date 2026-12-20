"""Bounded completion batches using independently re-read durable work records."""

from collections import Counter
import json
import re

from ozagia.core.bootstrap_review import read_record
from ozagia.core.round_loop import save
from ozagia.core.work_generation import StartHistory, digest
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.renewal_checks import renewal_attention
from ozagia.core.candidate_history import candidate_attention


def guarded(state, stage, check):
    """Keep the watcher available for operator recovery after evidence errors."""
    if stage not in ("startup", "checkpoint", "drain"):
        raise ValueError("unknown checkpoint stage")
    try:
        return check()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RecursionError) as error:
        try:
            with (state / "PAUSE").open("x") as marker:
                marker.write(
                    f"Completion guard refused {stage}: {type(error).__name__}; inspect events.log before resuming.\n"
                )
        except FileExistsError:
            pass
        import traceback

        traceback.print_exc()
        return None


def _held(report):
    held = {key: job['status'] for key, job in report['jobs'].items()
            if job['status'] in ('blocked', 'interrupted')}
    if report.get('attention'):
        held['allocation'] = 'stalled'
    return held


def escalations(state, snapshot):
    """Summarize held work without suppressing unrelated deadlines or retrying it."""
    renewals = {**renewal_attention(state,snapshot), **candidate_attention(state,snapshot)}
    path = state / "worklist.json"
    if not path.exists():
        return renewals
    report = json.loads(_read(state, path.name), object_pairs_hook=_unique)
    if report["snapshot"] != snapshot:
        return renewals
    if re.fullmatch('[0-9a-f]{64}', snapshot):
        _verify_report(state, snapshot, report, final=True)
    return {**_held(report), **renewals}


class CompletionGuard:
    """Only a successful completion event consumes a round; waiting consumes none."""

    def __init__(self, state, snapshot, runtime):
        self.state = state
        self.snapshot = snapshot
        self.runtime = runtime
        self.before = observed(state, snapshot)
        self.count = 0
        self.batches = 0

    def drained(self):
        """Recheck the final partial batch, including a no-work restart."""
        return observed(self.state, self.snapshot, final=True)

    def drain_evidence(self):
        """Bind verified observations and escalations to one summary at drain."""
        from ozagia.core.followup_history import attention
        report = json.loads(_read(self.state, 'worklist.json'), object_pairs_hook=_unique)
        if report['snapshot'] != self.snapshot:
            raise ValueError('stale drain summary')
        results = _verify_report(self.state, self.snapshot, report, final=True)
        self.confirm_summary(digest(report))
        held = {**_held(report), **renewal_attention(self.state, self.snapshot),
                **candidate_attention(self.state, self.snapshot), **attention(self.state, self.snapshot)}
        return results, held, digest(report)

    def confirm_summary(self, expected):
        report = json.loads(_read(self.state, 'worklist.json'), object_pairs_hook=_unique)
        proof = json.loads(_read(self.state, 'worklist-drain.json'), object_pairs_hook=_unique)
        bound = dict(snapshot=self.snapshot, summary=expected, approval=None, dispatch_authorized=False)
        if digest(report) != expected or digest(proof) != digest(bound):
            raise ValueError('worklist changed during drain')
        return report

    def completed(self, snapshot):
        if snapshot != self.snapshot:
            raise ValueError("changed portfolio during batch")
        self.count += 1
        if self.count < 128:
            return False
        if self.batches >= 31:
            raise ValueError("completion batch budget exhausted")
        self.before = checkpoint(self.state, self.snapshot, self.before, self.runtime)
        self.count = 0
        self.batches += 1
        return True


def observed(state, snapshot, *, final=False):
    if not re.fullmatch("[0-9a-f]{64}", snapshot):
        raise ValueError("invalid snapshot")
    path = state / "worklist.json"
    report = json.loads(_read(state, path.name), object_pairs_hook=_unique) if path.exists() else None
    if report is not None and report['snapshot'] != snapshot:
        report = None
    return _verify_report(state, snapshot, report, final=final)


def _verify_report(state, snapshot, report, *, final):
    if not re.fullmatch('[0-9a-f]{64}', snapshot):
        raise ValueError('invalid snapshot')
    folder = state / ('generated-' + snapshot)
    marker = state / ('starts-' + snapshot + '.initialized')
    history = None
    if marker.exists():
        if _read(state, marker.name) != snapshot.encode() or not (state / ('starts-' + snapshot)).is_dir():
            raise ValueError('invalid start inventory')
        history = StartHistory(state, snapshot)
        history.audit(folder)
    if report is None:
        return {}
    if history is None and report['jobs']:
        raise ValueError('missing start inventory')
    if report["approval"] is not None or report["dispatch_authorized"] is not False:
        raise ValueError("unexpected authority")
    results = {}
    dependencies = {}
    for key, job in report["jobs"].items():
        if not re.fullmatch('[0-9a-f]{64}', key):
            raise ValueError('invalid worklist key')
        status = job['status']
        if status == 'pending':
            # A crash may leave a pending summary behind a durable preparation.
            if final and (folder / (key + '.json')).exists():
                raise ValueError('started job still pending at drain')
            continue
        if status in ('blocked', 'interrupted'):
            if history is None:
                raise ValueError('missing held start inventory')
            row = json.loads(_read(folder, key + '.json'), object_pairs_hook=_unique)
            history.check(key, row, readonly=True)
            scope = row['scope']
            expected = dict(project=scope['project'], kind=scope['kind'], status=status)
            if status == 'blocked' and ('diagnostic' in row or 'error' in job):
                expected['error'] = row['error']
                if 'diagnostic' in row:
                    expected['diagnostic'] = row['diagnostic']
            if (row['status'] != ('running' if status == 'interrupted' else 'blocked')
                    or digest(job) != digest(expected) or digest(scope) != key
                    or scope['snapshot'] != snapshot):
                raise ValueError('changed held job')
            dependencies[key] = scope['parents']
            continue
        if status != 'observed':
            raise ValueError('unknown worklist status')
        record = read_record(folder, key, snapshot)
        if any(record["scope"][k] != job[k] for k in ("kind", "project")):
            raise ValueError("changed observation identity")
        results[key] = record["digest"]
        dependencies[key] = record["scope"]["parents"]
    for key, parents in dependencies.items():
        if not isinstance(parents, dict) or any(
            parent not in results or results[parent] != expected
            for parent, expected in parents.items()
        ):
            raise ValueError("missing or changed parent for " + key)
    if digest(report['counts']) != digest(Counter(job['status'] for job in report['jobs'].values())):
        raise ValueError('changed worklist counts')
    return results


def checkpoint(state, snapshot, before, runtime):
    """Permit one further batch only after a strict, bounded increase in observations."""
    current = observed(state, snapshot)
    if not before.items() < current.items() or len(current) > 4096:
        raise ValueError("missing or excessive durable progress")
    if not re.fullmatch("[0-9a-f]{40}", runtime):
        raise ValueError("invalid runtime pin")
    path = state / ("completion-" + snapshot + "-" + runtime + ".json")
    if path.exists():
        previous = json.loads(path.read_bytes())
        if (
            previous["snapshot"] != snapshot
            or previous["runtime"] != runtime
            or not previous["observed"].items() < current.items()
            or previous["dispatch_authorized"] is not False
            or previous["approval"] is not None
        ):
            raise ValueError("repeated or changed checkpoint")
    save(
        path,
        dict(
            snapshot=snapshot,
            runtime=runtime,
            observed=current,
            approval=None,
            dispatch_authorized=False,
        ),
    )
    return current
