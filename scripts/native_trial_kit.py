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


class Results:
    """Present only the validated aggregates. Never project observation rows."""

    def __init__(self, reports):
        self.reports = reports
        self.selected = None

    def view(self):
        if self.selected is None:
            rows = []
            for name, report in self.reports.items():
                status = 'Thresholds met' if report['trial_thresholds_met'] else 'Needs review'
                rows.append(dict(id=name, label=f'{name.title()} · {REFERENCES[name]}',
                                 detail=f"{status} · {report['participants']} participants · {report['incidents']} incidents"))
            return dict(title='Comparison results · no release approval', rows=rows, show_details=True)
        report = self.reports[self.selected]
        rows = [dict(id='return', label='Return to comparisons',
                     detail=f"{report['incidents']} incidents · check accessibility and raw evidence separately")]
        labels = dict(native='Native', console='Console', reference=REFERENCES[self.selected])
        for key, label in labels.items():
            elapsed = report['successful_ms'][key]
            timing = f'{elapsed / 1000:.3f} s median' if elapsed is not None else 'No successful unassisted runs'
            rows.append(dict(id=key, label=label,
                             detail=f"{report['unassisted'][key]}/{report['participants']} unassisted · {timing}"))
        for metric, ratios in report['median_paired_ratios'].items():
            rows.append(dict(id=metric, label='Paired time ratios' if metric == 'elapsed_ms' else 'Paired action ratios',
                             detail='\n'.join(f'Native / {labels[k]}: {v:.3f} · limit 1.20' for k, v in ratios.items())))
        return dict(title=self.selected.title() + ' · aggregate results', rows=rows, show_details=True)

    def open(self, key):
        if key == 'return':
            return self.back()
        if self.selected is None:
            self.selected = key
        return self.view()

    def back(self):
        if self.selected is not None:
            prior, self.selected = self.selected, None
            return dict(self.view(), focus=prior)


def inspect_results(reports, terminal):
    from ozagia.native_navigation import Workspace
    from ozagia.native_workspace import run_native, run_terminal
    shell = Workspace({}, 'Independent QA', factories={'settings': lambda: Results(reports)})
    shell.browse('settings')
    (run_terminal if terminal else run_native)(shell)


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
    inspect = commands.add_parser('inspect', help='open validated aggregate results in native Qt')
    inspect.add_argument('directory', type=Path)
    inspect.add_argument('--journey', choices=REFERENCES)
    inspect.add_argument('--terminal', action='store_true')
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
    if args.command == 'inspect':
        inspect_results(reports, args.terminal)
    else:
        print(json.dumps(reports, indent=2))
    return 0 if all(r['trial_thresholds_met'] for r in reports.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
