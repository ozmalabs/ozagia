"""Local, read-only preview for the existing one-file outcome adapter. No grant or token."""
from pathlib import Path
import os

from ozagia.core.consumer_intake import stamp
from ozagia.core.outcomes import effects
from ozagia.edit import txn
from .local_authority import require


def preview(store, request, checkpoint):
    """The caller supplies a trusted, scoped store and a current read-policy check."""
    checkpoint()
    values = effects._validate_request(request)
    target = values['target']
    relative = Path(target)
    require(not relative.is_absolute() and target == target.strip() == relative.as_posix() and relative.parts
            and not {'.git', '.ozagia', '..'}.intersection(relative.parts))
    root = store.root
    path = root / relative
    journal = store.journal
    require(path.resolve(strict=True) == path and effects.resolve_target(root, target) == path
            and journal.resolve(strict=True) == journal and not path.is_relative_to(store.directory))
    fixed = {p:stamp(p) for p in (path, journal)}

    def guard():
        checkpoint()
        require(not any(os.path.lexists(d/k) for d in (root, root/'.ozagia', store.directory)
                        for k in ('STOP', 'PAUSE')))
        require(all(p.resolve(strict=True) == p and p.is_file() and before and before[3] == 1 and stamp(p) == before
                    for p, before in fixed.items()))

    guard()
    scan, state = store._read_state()
    require(not scan.torn_bytes)
    intent = state.intent(values['intent_id'])
    attempt = state.attempts.get(values['attempt_id'])
    require(attempt is not None and attempt.intent_id == intent.intent_id)
    expected = values['expected_base']
    action = effects.action_digest_for(target, expected, values['new_text'])
    require(values['action_digest'] in (None, action))
    key = values['effect_key'] or effects._effect_key(intent.intent_id, attempt.attempt_id, target,
                                                     expected, values['new_text'])
    entries = effects._effect_records(state, intent.intent_id, key)
    guard()
    source = txn.read_source(root, target, suffixes=(path.suffix.lower(),) if path.suffix else (),
                             max_bytes=values['max_bytes'], error_cls=effects.EffectRefusedError)
    require(source.rel == target and source.path == path)
    after = effects.sha256_bytes(txn.encode_text(source, values['new_text']))
    guard()
    blockers = []
    if attempt.state != 'running':
        blockers.append('attempt_inactive')
    if attempt.revision_hash != intent.revision_hash:
        blockers.append('stale_revision')
    if values['lease_generation'] not in (None, attempt.lease_generation):
        blockers.append('stale_lease')
    if effects.pilot_revocation(state, intent.intent_id, grant_epoch=values['grant_epoch'], target=target):
        blockers.append('revoked')
    status = 'new'
    receipt = None
    if entries:
        latest = entries[-1]
        payload = latest.payload
        observation = effects._receipt(latest)
        receipt = latest.record_id
        if (payload.get('target') != target or payload.get('expected_base') != expected
                or observation.get('action_digest') != action or payload.get('attempt_id') != attempt.attempt_id):
            status = 'conflict'
        elif payload.get('state') in ('intended', 'uncertain'):
            status = 'reconcile'
        elif payload.get('state') == 'applied' or observation.get('resolution') == 'applied':
            status = 'recorded' if observation.get('new_hash') == source.sha256 == after else 'drift'
        else:
            status = 'terminal_failure'
        blockers.append(status)
    elif source.sha256 != expected:
        blockers.append('stale_base')
    guard()
    return dict(operation='one_file_edit', status=status, target=target, expected_base=expected,
                observed_base=source.sha256, proposed_hash=after, action_digest=action, effect_key=key,
                intent=intent.intent_id, attempt=attempt.attempt_id, revision=intent.revision_hash,
                lease_generation=attempt.lease_generation, grant_epoch=values['grant_epoch'],
                journal_records=len(state.records), receipt=receipt, blockers=blockers,
                approval=None, acceptance=None, dispatch_authorized=False, write_authorized=False)
