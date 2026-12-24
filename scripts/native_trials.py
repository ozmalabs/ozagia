"""Score one counterbalanced journey at a time. Never authorize a release."""
import argparse
import json
from collections import Counter, defaultdict
from itertools import permutations
from pathlib import Path
from statistics import median

PRODUCTS = ('native', 'console', 'reference')


def score(rows):
    people = defaultdict(dict)
    journeys = set()
    for row in rows:
        person, product = row['participant'], row['product']
        if not isinstance(person, str) or not person.strip() or product not in PRODUCTS or product in people[person]:
            raise ValueError('missing participant, unknown product or duplicate measurement')
        if not isinstance(row['journey'], str) or not row['journey'].strip():
            raise ValueError('missing journey')
        journeys.add(row['journey'])
        for field in ('order', 'elapsed_ms', 'actions'):
            if type(row[field]) is not int or row[field] < 1:
                raise ValueError('expected positive integer')
        if row['elapsed_ms'] > 600000 or any(type(row[k]) is not bool for k in ('verified', 'assisted', 'incident')):
            raise ValueError('invalid duration or outcome')
        people[person][product] = row
    if len(journeys) != 1 or len(people) < 6:
        raise ValueError('one journey with at least six participants required')
    orders = Counter()
    for group in people.values():
        if sorted(r['order'] for r in group.values()) != [1, 2, 3]:
            raise ValueError('incomplete or unordered comparison')
        orders[tuple(sorted(group, key=lambda p: group[p]['order']))] += 1
    counts = [orders[p] for p in permutations(PRODUCTS)]
    if min(counts) == 0 or max(counts) - min(counts) > 1:
        raise ValueError('counterbalance all six product orders')

    def value(row, metric):
        if metric == 'elapsed_ms' and not row['verified']:
            return 600000
        return row[metric]

    successes = {}
    successful_ms = {}
    incidents = 0
    for product in PRODUCTS:
        records = [g[product] for g in people.values()]
        good = [r for r in records if r['verified'] and not r['assisted']]
        successes[product] = len(good)
        successful_ms[product] = median(r['elapsed_ms'] for r in good) if good else None
        incidents += sum(r['incident'] for r in records)
    ratios = {metric: {p: median(value(g['native'], metric) / value(g[p], metric)
                                 for g in people.values()) for p in PRODUCTS[1:]}
              for metric in ('elapsed_ms', 'actions')}
    passed = (not incidents and successes['native'] >= max(successes.values())
              and successes['native'] * 10 >= 9 * len(people)
              and all(max(values.values()) <= 1.2 for values in ratios.values()))
    return dict(journey=journeys.pop(), participants=len(people), unassisted=successes,
                successful_ms=successful_ms, incidents=incidents, median_paired_ratios=ratios,
                trial_thresholds_met=passed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rows', type=Path)
    args = parser.parse_args()
    try:
        with args.rows.open(encoding='utf-8') as rows:
            result = score(json.loads(line) for line in rows)
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        parser.error('invalid or incomplete trial; check the native release plan')
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['trial_thresholds_met'] else 1)
