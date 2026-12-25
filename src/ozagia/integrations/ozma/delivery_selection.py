"""Admit a reviewed local cycle once per SDK observation and source revision."""
import argparse
import json
import os
from pathlib import Path
import re

from ozagia.core import bootstrap_review
from ozagia.core.consumer_intake import load, parse, stamp, unique
from ozagia.core.work_generation import digest
from . import delivery_cycle, delivery_intake, portfolio_event, sdk_events, sdk_portfolio_readers
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot


def identity(sdk, revision):
    require(all(isinstance(x, str) and re.fullmatch('[a-f0-9]{40}', x) for x in (sdk, revision)))
    return digest(['private-sdk-delivery-v1', sdk, revision])


def select(template, pin, objects, incoming, runtime, journal, revision, base, *, proposal_branch=None, replay_only=False):
    request = parse(load(template))
    require(digest(request) == pin)
    controls, lock = Path(request['controls']), Path(request['lock'])
    proposed = parse(load(incoming / 'proposed.json'))
    require(digest(proposed['plan']) == (request.get('span') or request.get('json_response') or request.get('stream_query') or request.get('stream_subject') or request['decoded_snapshot'])[4])
    sdk = proposed['plan']['revision']
    key = identity(sdk, revision)
    folder = journal / key
    reservation = folder / 'work'
    inputs = dict(template=template, pin=pin, objects=objects, incoming=incoming, runtime=runtime,
                  reservation=reservation, revision=revision, base=base)
    binding = digest({k: str(v) for k, v in inputs.items()})
    if proposal_branch is not None:
        require(re.fullmatch(r'dev/[a-z0-9]+(?:-[a-z0-9]+)*', proposal_branch)
                and proposal_branch != 'dev/supervised-execution')
        binding = digest([binding, proposal_branch])
    dirs = {d: d.lstat() for d in (controls, controls.parent, journal, journal.parent, incoming, template.parent)}
    fixed = {}

    def guard():
        for path, info in dirs.items():
            require(path.resolve(strict=True) == path and path.is_dir() and os.path.samestat(info, path.lstat()))
        require(not any(os.path.lexists(d / k) for d in (*dirs, folder, reservation) for k in ('STOP', 'PAUSE')))
        require(journal.stat().st_uid == os.geteuid() and not journal.stat().st_mode & 0o077)
        require(parse(load(template)) == request and parse(load(incoming / 'proposed.json')) == proposed)
        if fixed:
            require(not os.path.lexists(reservation / 'delivery/held.json'))
            require(all(p.resolve(strict=True) == p and stamp(p) == identity for p, identity in fixed.items()))

    guard()
    # Wait in scratch space. A failed read before admission must not leave
    # a durable reservation indistinguishable from interrupted work.
    waiting = journal / ('.waiting-' + key)
    with sdk_events.owner(journal):
        guard()
        if not os.path.lexists(folder):
            require(not replay_only)
            waiting.mkdir(mode=0o700, exist_ok=True)
            dirs[waiting] = waiting.lstat()
            require(waiting.resolve(strict=True) == waiting and waiting.is_dir()
                    and waiting.stat().st_uid == os.geteuid() and not waiting.stat().st_mode & 0o077)
    publication = None
    if waiting in dirs:
        guard()
        publication = portfolio_event.await_publication(controls, waiting, runtime, expected_revision=sdk,
                                                        checkpoint=guard, extra_dirs=(journal, journal.parent))
    with sdk_events.owner(journal):
        guard()
        fresh = not os.path.lexists(folder)
        if fresh:
            require(publication is not None and not any(waiting.iterdir()))
            folder.mkdir(mode=0o700)
        require(folder.resolve(strict=True) == folder and folder.is_dir() and not folder.stat().st_mode & 0o077
                and folder.stat().st_uid == os.geteuid())
        dirs[folder] = folder.lstat()
    if replay_only:
        from .delivery_follow import returned_scope
        require(not fresh and all((folder/name).is_file() for name in ('start.json','result.json','work/delivery/cycle.json')))
        if proposal_branch is not None:
            require((folder/'submission.json').is_file())
        fixed.update({path:stamp(path) for path in (folder/'start.json',folder/'result.json',reservation/'delivery/cycle.json')})
        if proposal_branch is not None:
            fixed[folder/'submission.json'] = stamp(folder/'submission.json')
    with returned_scope(folder,guard,120) if replay_only else sdk_events.owner(folder):
        guard()
        started, finished = folder / 'start.json', folder / 'result.json'
        recovering = False
        if not fresh:
            require(started.is_file())
            admitted = parse(load(started))
            require(admitted['binding'] == binding and admitted['key'] == key)
            if os.path.lexists(finished):
                saved = parse(load(finished))
                require(saved['admission'] == digest(admitted) and saved['status'] == 'review_required')
            else:
                # A cycle is committed only after restart and ownership return.
                require(not replay_only)
                # Never resume a worker from an incomplete or held reservation.
                receipt = reservation / 'delivery/cycle.json'
                require(receipt.is_file() and receipt.resolve(strict=True) == receipt
                        and not os.path.lexists(receipt.parent / 'held.json'))
                for directory in (reservation, receipt.parent):
                    dirs[directory] = directory.lstat()
                fixed.update({p: stamp(p) for p in (receipt, started)})
                recovering = True
        else:
            reservation.mkdir(mode=0o700)
            with capacity_slot(lock, folder, controls, True):
                guard()
                status_raw = load(controls / 'event-status.json')
                status = json.loads(status_raw, object_pairs_hook=unique)
                portfolio_event.confirm_watcher(controls, status)
                queue, review = bootstrap_review.read_pair(controls)
                require(digest([queue, review]) == publication['publication'] and status['pid'] == publication['watcher'])
                record = bootstrap_review.read_record(controls / ('generated-' + queue['snapshot']),
                                                       queue['sdk_tip']['record'], queue['snapshot'])
                ranking = sdk_portfolio_readers.select(controls.parent, guard)
                intake = delivery_intake.validate(queue, status, ranking, sdk, record)
                require(tuple(bootstrap_review.read_pair(controls)) == (queue, review))
                require(load(controls / 'event-status.json') == status_raw)
                portfolio_event.confirm_watcher(controls, status)
                admitted = dict(key=key, binding=binding, publication=publication, intake=intake,
                                priority=ranking['ranked'][0], dispatch_authorized=False, acceptance=None, approval=None)
                retain(folder, started.name, json.dumps(admitted, sort_keys=True).encode(), guard)
        guard()
        require(parse(load(started)) == admitted)
        result = delivery_cycle.cycle(**inputs, replay_only=not fresh, publication=admitted['publication'])
        guard()
        require(parse(load(started)) == admitted)
        if result['status'] == 'review_required':
            scope = reservation / 'delivery'
            intake = parse(load(scope / 'operation/intake.json'))
            require(parse(load(scope / 'publication.json')) == admitted['publication']
                    and all(intake[k] == v for k, v in admitted['intake'].items()))
        row = dict(result, admission=digest(admitted))
        if recovering:
            require(result['status'] == 'review_required' and parse(load(receipt)) == result
                    and not os.path.lexists(receipt.parent / 'held.json'))
        if fresh or recovering:
            retain(folder, finished.name, json.dumps(row, sort_keys=True).encode(), guard)
        require(parse(load(finished)) == row)
        guard()
        if proposal_branch is not None and result['status'] == 'review_required':
            from .delivery_submission import prepare
            proposal = prepare(scope, controls, lock, digest(result), proposal_branch)
            guard()
            require(proposal['review'] == result['review_pin'] and proposal['head'] == result['head']
                    and proposal['base'] == base and proposal['publication_authorized'] is False)
            require(parse(load(started)) == admitted and parse(load(finished)) == row)
            target = folder / 'submission.json'
            encoded = json.dumps(proposal, sort_keys=True).encode()
            if not os.path.lexists(target):
                require(not replay_only)
                retain(folder, target.name, encoded, guard)
            require(target.resolve(strict=True) == target and load(target) == encoded)
            guard()
        return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replay-only', action='store_true', help='wait for a completed reader to release; never admit new work')
    parser.add_argument('--proposal-branch', help='Prepare a review packet locally; never push or merge')
    for name in ('template', 'objects', 'incoming', 'journal'):
        parser.add_argument('--' + name, required=True, type=lambda value: Path(value).absolute())
    for name in ('pin', 'revision', 'runtime', 'base'):
        parser.add_argument('--' + name, required=True)
    result = select(**vars(parser.parse_args()))
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(2 if result['status'] == 'held' else 0)
