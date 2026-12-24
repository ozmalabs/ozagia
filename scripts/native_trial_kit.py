"""Prepare or validate counterbalanced trials. No release decision is made here."""
import argparse
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path

if __package__:
    from .native_trials import PRODUCTS, score
else:
    from native_trials import PRODUCTS, score


REFERENCES = {
    'triage': 'GitHub Projects',
    'routing': 'LiteLLM Router',
    'continuation': 'VS Code agents',
    'callers': 'Sourcegraph',
    'review': 'GitLab merge request reviews',
}
OUTCOMES = ('elapsed_ms', 'actions', 'verified', 'assisted', 'incident')


def manifest(seed, participants):
    if type(seed) is not int or type(participants) is not int or participants < 6:
        raise ValueError('integer seed and at least six participants per journey required')
    return dict(version=1, seed=seed, participants=participants, references=REFERENCES)


def template(journey, seed, participants):
    # Rank each block independently with a stable digest, including the partial last block.
    orders = list(permutations(PRODUCTS))
    for start in range(0, participants, len(orders)):
        def rank(order):
            return sha256(f'{seed}:{journey}:{start}:{",".join(order)}'.encode()).digest()

        block = sorted(orders, key=rank)[:participants - start]
        for number, order in enumerate(block, start + 1):
            for position, product in enumerate(order, 1):
                yield dict(participant=f'{journey}-{number:03d}', journey=journey,
                           product=product, order=position, **dict.fromkeys(OUTCOMES))


def generate(directory, seed, participants):
    plan = manifest(seed, participants)
    directory.mkdir(mode=0o700)
    (directory / 'plan.json').write_text(json.dumps(plan, indent=2) + '\n', encoding='utf-8')
    for journey in REFERENCES:
        with (directory / f'{journey}.jsonl').open('x', encoding='utf-8') as output:
            for row in template(journey, seed, participants):
                print(json.dumps(row), file=output)


def unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError('duplicate JSON field')
    return record


def validate(directory, journey=None):
    plan = json.loads((directory / 'plan.json').read_text(encoding='utf-8'),
                      object_pairs_hook=unique_fields)
    seed, participants = plan['seed'], plan['participants']
    if plan != manifest(seed, participants) or type(plan['version']) is not int:
        raise ValueError('unexpected trial plan')
    reports = {}
    for name in ([journey] if journey else REFERENCES):
        if name not in REFERENCES:
            raise ValueError('unknown journey')
        expected = {(r['participant'], r['product']): r for r in template(name, seed, participants)}
        rows = []
        with (directory / f'{name}.jsonl').open(encoding='utf-8') as source:
            for line in source:
                row = json.loads(line, object_pairs_hook=unique_fields)
                assignment = expected.pop((row['participant'], row['product']))
                if row.keys() != assignment.keys() or any(
                        row[k] != assignment[k] for k in ('journey', 'order')):
                    raise ValueError('unexpected fields or assignment')
                rows.append(row)
        if expected:
            raise ValueError('missing assignments')
        reports[name] = score(rows)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('generate')
    create.add_argument('directory', type=Path)
    create.add_argument('--seed', type=int, required=True)
    create.add_argument('--participants', type=int, default=6, help='per journey (default: 6)')
    check = commands.add_parser('validate')
    check.add_argument('directory', type=Path)
    check.add_argument('--journey', choices=REFERENCES)
    args = parser.parse_args()
    try:
        if args.command == 'generate':
            generate(args.directory, args.seed, args.participants)
            return 0
        reports = validate(args.directory, args.journey)
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        if args.command == 'generate':
            parser.error('use a new directory under a writable parent and at least six participants')
        parser.error('check plan, assignments and complete observations; see docs/results/native-trial-kit.md')
    print(json.dumps(reports, indent=2))
    return 0 if all(r['trial_thresholds_met'] for r in reports.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
