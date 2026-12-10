"""Bounded task contracts and diagnostics for class-level repairs."""
import json
import re

FAILURE_PREFIX = 'OZAGIA_CHECK_FAILURE '
_ID = re.compile(r'[a-z][a-z0-9_-]{0,47}\Z')


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable() and bool(value.strip())


def validate(contract):
    if (not isinstance(contract, dict) or set(contract) != {'class', 'rule', 'cases'}
            or not isinstance(contract['class'], str) or not _ID.fullmatch(contract['class'])
            or not _text(contract['rule'], 320) or not isinstance(contract['cases'], list)
            or not 2 <= len(contract['cases']) <= 8):
        raise ValueError('Repair contract requires a class ID, invariant rule, and 2–8 behavior cases.')
    ids = set()
    for case in contract['cases']:
        if (not isinstance(case, dict) or set(case) != {'id', 'input', 'expected'}
                or not isinstance(case['id'], str) or not _ID.fullmatch(case['id']) or case['id'] in ids
                or not _text(case['input'], 160) or not _text(case['expected'], 160)):
            raise ValueError('Repair contract cases require unique IDs and bounded input/expected text.')
        ids.add(case['id'])


def brief(contract):
    return ('\nBehavior contract (apply the rule to the entire class, not just one example):\n'
            + json.dumps(contract, ensure_ascii=True))


def failures(contract, output):
    """Accept observations only for owner-declared cases; never accept suggested edits."""
    known = {case['id'] for case in contract['cases']}
    found = {}
    for line in output.splitlines():
        if not line.startswith(FAILURE_PREFIX):
            continue
        if len(line) > 1024:
            return []
        try:
            item = json.loads(line[len(FAILURE_PREFIX):])
        except ValueError:
            return []
        if (not isinstance(item, dict) or set(item) != {'case', 'actual'}
                or not isinstance(item['case'], str) or item['case'] not in known
                or item['case'] in found or not _text(item['actual'], 240)):
            return []
        found[item['case']] = item
    return list(found.values())
