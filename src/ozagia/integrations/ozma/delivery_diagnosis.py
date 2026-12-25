"""Compare failed test identities across hosted Python versions without retaining raw logs."""
from hashlib import sha256
import json
import os
import re
import subprocess
import tempfile

from ozagia.core.consumer_intake import load, parse
from ozagia.core.work_generation import digest
from .local_authority import require
from .portfolio_handoff import retain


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


def diagnose(folder, held, checkpoint):
    """Called under the CI reader's directory and capacity locks, after durable hold."""
    target = folder / 'diagnosis.json'

    def guard():
        checkpoint()
        require(parse(load(folder/'ci-hold.json'))['held'] == held)

    guard()
    if os.path.lexists(target):
        require(target.resolve(strict=True) == target)
        saved = parse(load(target))
        require(saved['hold'] == digest(held) and saved['status'] == 'held' and saved['repair_authorized'] is False)
        guard()
        return
    jobs = held['jobs']
    require(len(jobs) == 2 and all(type(j['job']) is int and j['job'] > 0 and
            re.fullmatch(r'test \(3\.1[23], [1-4]/4\)', j['name']) for j in jobs))
    logs = {}
    with tempfile.TemporaryDirectory() as tmp:
        env = {k:os.environ[k] for k in ('PATH', 'HOME', 'GH_CONFIG_DIR', 'GH_TOKEN', 'GITHUB_TOKEN',
               'XDG_CONFIG_HOME', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR') if k in os.environ}
        env.update(GH_PROMPT_DISABLED='1', GH_NO_UPDATE_NOTIFIER='1')
        for job in jobs:
            guard()
            number = job['job']
            route = f'repos/ozmalabs/ozagia/actions/jobs/{number}/logs'
            with tempfile.TemporaryFile(dir=tmp) as output:
                subprocess.run(['prlimit', '--fsize=16777217:16777217', '--', 'gh', 'api', '--hostname',
                                'github.com', route], cwd=tmp, env=env, stdout=output,
                               stderr=subprocess.DEVNULL, timeout=60, check=True)
                require(output.tell() <= 16 * 1024 * 1024)
                output.seek(0)
                logs[number] = output.read(16 * 1024 * 1024 + 1)
    guard()
    report = compare(held, logs)
    retain(folder, target.name, json.dumps(report, sort_keys=True).encode(), guard)
    guard()
