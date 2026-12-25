"""One bounded private admission, followed by independent readback and credential-free replay."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_run, delivery_selection, sdk_events
from .local_authority import require
from .portfolio_handoff import retain


def launch(template, pin, objects, incoming, runtime, journal, revision, base, proposal_branch, output):
    request = parse(load(template))
    require(digest(request) == pin)
    controls, lock = Path(request['controls']), Path(request['lock'])
    sdk = parse(load(incoming/'proposed.json'))['plan']['revision']
    key = delivery_selection.identity(sdk, revision)
    folder = journal/key
    scope = folder/'work/delivery'
    fixed = {p:stamp(p) for p in (template,incoming/'proposed.json',lock)}
    dirs = {d:d.lstat() for d in (journal,journal.parent,controls,controls.parent,objects,incoming,output,output.parent)}
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in (journal,controls,objects,incoming)))

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
        require(not any(os.path.lexists(d/n) for d in (*dirs,folder,scope.parent,scope,scope/'operation') for n in ('STOP','PAUSE')))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode & 0o077 for d in (journal,output)))
        require(all(v and p.resolve(strict=True)==p and stamp(p)==v for p,v in fixed.items()))
        require(not os.path.lexists(scope/'held.json'))

    prefix = [sys.executable,'-IB','-m']
    shared = ['--journal',journal,'--revision',revision,'--base',base]
    select = [*prefix,'ozagia.integrations.ozma.delivery_selection',*shared,'--template',template,'--pin',pin,
              '--objects',objects,'--incoming',incoming,'--runtime',runtime,'--proposal-branch',proposal_branch]
    reader = [*prefix,'ozagia.integrations.ozma.delivery_follow',*shared,'--controls',controls,'--lock',lock,
              '--output',output,'--sdk',sdk,'--branch',proposal_branch]
    offline = dict(PATH='/usr/bin:/bin',HOME='/nonexistent',LANG='C.UTF-8')

    def run(cmd, *, initial=False):
        guard()
        # The admission subprocess enforces its own bounded process-group cleanup.
        env = delivery_run.environment(reader=True) if initial else offline
        if initial:
            env.update({k:os.environ[k] for k in ('CARGO_HOME','RUSTUP_HOME') if k in os.environ})
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                env=env, check=False, timeout=24000 if initial else 1200)
        guard()
        if result.returncode:
            raise RuntimeError(f'{cmd[3]} exited {result.returncode}; preserve scope for inspection')
        return parse(result.stdout)

    guard()
    coordinator = journal/('.launch-'+key)
    require(output.stat().st_uid==journal.stat().st_uid==os.geteuid())
    require(not os.path.lexists(output/'launch.json') or coordinator.is_dir())
    coordinator.mkdir(mode=0o700, exist_ok=True)
    dirs[coordinator] = coordinator.lstat()
    require(coordinator.stat().st_uid==os.geteuid() and not coordinator.stat().st_mode & 0o077)
    guard()
    with sdk_events.owner(coordinator):
        guard()
        receipt = output/'launch.json'
        replay = os.path.lexists(receipt)
        if replay:
            fixed[receipt] = stamp(receipt)
        if not os.path.lexists(folder):
            require(not replay and not any(output.iterdir()))
            first = run(select,initial=True)
        else:
            # A completed admission can be compared again. Never reconstruct a partial one.
            require((folder/'result.json').is_file())
            first = parse(load(folder/'result.json'))
        files = (folder/'start.json', folder/'result.json', folder/'submission.json', scope/'cycle.json',
                 scope/'first.json', scope/'restart.json', scope/'owner-return.json')
        fixed.update({p:stamp(p) for p in files})
        guard()
        require(first == parse(load(folder/'result.json')) and first['status']=='review_required')
        if replay:
            fixed[output/'comparison.json'] = stamp(output/'comparison.json')
            guard()
        proof = run(reader)
        fixed[output/'comparison.json'] = stamp(output/'comparison.json')
        guard()
        require(proof == parse(load(output/'comparison.json')) and proof['key']==key
                and proof['submission']==digest(parse(load(folder/'submission.json')))
                and proof['review']==first['review_pin'] and proof['admission']==first['admission'])
        require(run([*select,'--replay-only']) == first)
        guard()
        row = dict(status='review_required', key=key, sdk=sdk, source=revision, base=base,
                   submission=proof['submission'], comparison=digest(proof), tests=proof['tests'],
                   records=proof['records'], review=proof['review'], approval=None, acceptance=None,
                   publication_authorized=False, dispatch_authorized=False, live_handover=False)
        data = json.dumps(row,sort_keys=True).encode()
        if not replay:
            retain(output,receipt.name,data,guard)
        require(load(receipt)==data)
        guard()
        return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('template','objects','incoming','journal','output'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    for name in ('pin','runtime','revision','base','proposal-branch'):
        parser.add_argument('--'+name,required=True)
    print(json.dumps(launch(**vars(parser.parse_args())),sort_keys=True))
