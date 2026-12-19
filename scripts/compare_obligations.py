"""Compare two trusted offline SDK runs. No SDK imports, execution or grants."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON member')
    return obj


def digest(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def read_report(path, expected_sha256, revision):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError('report digest differs from independent capture')
    doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    if (type(doc) is not dict or set(doc) != {'format', 'revision', 'sources', 'results', 'dispatch_authorized'}
            or doc['format'] != 'org.ozma.bounded-evidence/1' or doc['dispatch_authorized'] is not False
            or not re.fullmatch('[0-9a-f]{40}', revision) or doc['revision'] != revision):
        raise ValueError('invalid or stale report')
    sources = doc['sources']
    if (type(sources) is not dict or not {'spec/meta/obligations.json', 'tools/sdk_obligations.py'} <= sources.keys()
            or not all(digest(value) for value in sources.values())):
        raise ValueError('missing or invalid input digests')
    if type(doc['results']) is not dict or not doc['results']:
        raise ValueError('empty results')
    for key, row in doc['results'].items():
        if (not key.strip() or type(row) is not dict or set(row) != {
                'cases', 'mismatches', 'first_mismatch', 'vectors_sha256', 'observations_sha256'}
                or type(row['cases']) is not int or row['cases'] <= 0
                or type(row['mismatches']) is not int or not 0 <= row['mismatches'] <= row['cases']
                or not digest(row['vectors_sha256']) or not digest(row['observations_sha256'])):
            raise ValueError('invalid comparison result')
        witness = row['first_mismatch']
        if row['mismatches']:
            if type(witness) is not dict or set(witness) != {'inputs', 'expected', 'actual'}:
                raise ValueError('missing counterexample')
        elif witness is not None:
            raise ValueError('unexpected counterexample')
    return doc


def compare(baseline, candidate):
    old, new = baseline['results'], candidate['results']
    common = old.keys() & new.keys()
    changed = sorted(k for k in baseline['sources'].keys() | candidate['sources'].keys()
                     if baseline['sources'].get(k) != candidate['sources'].get(k))
    domains = sorted(k for k in common if any(old[k][f] != new[k][f] for f in ('cases', 'vectors_sha256')))
    differences = sorted(k for k in common if old[k]['observations_sha256'] != new[k]['observations_sha256'])
    failures = sorted(k for k in new if new[k]['mismatches'])
    # Any input drift needs explicit review. A changed implementation can be
    # compared, but its older observations cannot serve as fresh evidence.
    review = bool(changed or domains or differences or old.keys() != new.keys()
                  or any(row['mismatches'] for row in old.values()))
    status = 'counterexample' if failures else 'review_required' if review else 'bounded_match'
    return dict(status=status, baseline=baseline['revision'], candidate=candidate['revision'],
                added=sorted(new.keys() - old.keys()), removed=sorted(old.keys() - new.keys()),
                changed_sources=changed, changed_domains=domains, changed_observations=differences,
                failures=failures, dispatch_authorized=False, approval=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('baseline', 'candidate'):
        parser.add_argument('--' + name, required=True, nargs=3, metavar=('PATH', 'SHA256', 'REVISION'))
    args = parser.parse_args()
    try:
        result = compare(*(read_report(Path(path), pin, rev) for path, pin, rev in (args.baseline, args.candidate)))
    except (ValueError, OSError, RecursionError) as exc:
        result = dict(status='unknown', reason=str(exc), dispatch_authorized=False, approval=None)
    print(json.dumps(result, sort_keys=True))
    return 0 if result['status'] == 'bounded_match' else 1


if __name__ == '__main__':
    raise SystemExit(main())
