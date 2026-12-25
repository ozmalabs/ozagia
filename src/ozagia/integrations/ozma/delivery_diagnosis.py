"""Compare failed test identities across hosted Python versions without retaining raw logs."""
from hashlib import sha256
import re

from ozagia.core.work_generation import digest
from .local_authority import require


def summarize(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 16 * 1024 * 1024)
    failures = []
    counts = []
    monitor = False
    previous = b''
    for line in raw.splitlines():
        _, _, message = line.partition(b' ')
        if message.startswith(b'FAILED '):
            name = message[7:].split(b' - ', 1)[0]
            require(re.fullmatch(rb'tests/test_[a-zA-Z0-9_]+\.py::[a-zA-Z0-9_:]+(?:\[[a-zA-Z0-9_-]+\])?', name)
                    and len(name) <= 240 and len(failures) < 100)
            failures.append(name.decode('ascii'))
        match = re.match(rb'([0-9]+) failed, [0-9]+ passed(?:,| in )', message)
        if match:
            counts.append(int(match[1]))
        if (re.fullmatch(rb'src/ozagia/integrations/ozma/sdk_premerge.py:[0-9]+: in capacity_slot', previous)
                and message.strip() == b"require(line.strip()==b'Watches established.')"):
            monitor = True
        previous = message
    require(failures and counts == [len(failures)] and len(set(failures)) == len(failures))
    return dict(log=sha256(raw).hexdigest(), failed=sorted(failures), monitor_startup=monitor)


def compare(held, logs):
    require(held['status'] == 'held' and held['reason'] == 'hosted_ci' and held['repair_authorized'] is False)
    jobs = held['jobs']
    require(len(jobs) == 2 and len(logs) == 2 and set(logs) == {job['job'] for job in jobs})
    versions = set()
    summaries = {}
    for job in jobs:
        match = re.fullmatch(r'test \((3\.1[23]), [1-4]/4\)', job['name'])
        require(match and job['outcome'] == 'failure' and
                [step['name'] for step in job['steps'] if step['outcome'] != 'skipped'] == ['Test'])
        versions.add(match[1])
        summaries[str(job['job'])] = summarize(logs[job['job']])
    left, right = summaries.values()
    require(len(versions) == 2 and left['failed'] == right['failed'] and left['log'] != right['log'])
    return dict(status='held', hold=digest(held), revision=held['revision'], run=held['run'], reports=summaries,
                repair_authorized=False, approval=None, acceptance=None, dispatch_authorized=False)
