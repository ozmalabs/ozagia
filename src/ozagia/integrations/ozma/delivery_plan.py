"""Bind a submitted private delivery to a supervised PR and its discovered workflow."""
import argparse
import json
import os
from pathlib import Path

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_submission, supervised_ci
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner
from .sdk_premerge import capacity_slot


def discover(folder, controls, lock, template, template_pin, submission_pin, number, output):
    scope = folder / 'work/delivery'
    stage = scope / 'operation/maintenance/stage/ozagia'
    source = folder / 'submission.json'
    first = scope / 'first.json'
    dirs = {d: d.lstat() for d in (folder, folder.parent, scope, scope.parent, scope/'operation', controls,
                                  controls.parent, template.parent, output, output.parent, stage)}
    files = {p: stamp(p) for p in (source, first, template, lock)}

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(p.resolve(strict=True) == p and stamp(p) == before for p, before in files.items()))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (folder, output)))
        require(not os.path.lexists(scope/'held.json'))

    guard()
    require(type(number) is int and number > 0 and not output.is_relative_to(folder)
            and not folder.is_relative_to(output) and not output.is_relative_to(controls))
    row = parse(load(source))
    require(digest(row) == submission_pin and digest(parse(load(template))) == template_pin)
    require(row == delivery_submission.prepare(scope, controls, lock, row['cycle'], row['branch']))
    packet = parse(load(first))['review_packet']
    require(digest(packet) == row['review'] and packet['selections'] == 15 and packet['repair']['rollback'] == 'restored')
    guard()
    plan = output / 'plan.json'
    receipt = output / 'discovery.json'
    with owner(folder), capacity_slot(lock, output, controls, True):
        guard()
        if os.path.lexists(receipt):
            files.update({p: stamp(p) for p in (plan, receipt)})
            guard()
            metadata = parse(load(plan))
        else:
            found = supervised_ci.discover_staged(template, template_pin, stage,
                scope/'operation/maintenance/jobs/result.json', packet['result_pin'], number, plan, controls)
            metadata = found['plan']
            require(found['proposed_pin'] == digest(metadata) and parse(load(plan)) == metadata)
        require(type(metadata['run_id']) is int and metadata['run_id'] > 0 and type(metadata['attempt']) is int
                and type(metadata['pull_request']) is int and metadata == dict(parse(load(template)),
                    revision=row['head'], branch=row['branch'], base_revision=row['base'], pull_request=number,
                    run_id=metadata['run_id'], attempt=1))
        require(metadata['repository'] == row['repository'] and metadata['pull_request'] == number
                and metadata['revision'] == row['head'] and metadata['base_revision'] == row['base']
                and metadata['branch'] == row['branch'] and metadata['base_branch'] == row['base_branch']
                and metadata['attempt'] == 1 and digest(metadata['jobs']) == supervised_ci.JOBS)
        result = dict(status='review_required', plan=digest(metadata), submission=submission_pin, template=template_pin,
                      review=row['review'], revision=row['head'], pull_request=number, run=metadata['run_id'],
                      approval=None, acceptance=None, dispatch_authorized=False, publication_authorized=False)
        raw = json.dumps(result, sort_keys=True).encode()
        guard()
        if not os.path.lexists(receipt):
            retain(output, receipt.name, raw, guard)
        require(load(receipt) == raw and digest(parse(load(plan))) == result['plan'])
        guard()
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder', 'controls', 'lock', 'template', 'output'):
        parser.add_argument('--' + name, required=True, type=lambda p: Path(p).absolute())
    for name in ('template-pin', 'submission-pin'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--number', type=int, required=True)
    print(json.dumps(discover(**vars(parser.parse_args())), sort_keys=True))
