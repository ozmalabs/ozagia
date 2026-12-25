"""Run one private launch and follow its separately submitted PR through reconciliation."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_chain, delivery_launch, delivery_selection, sdk_events
from .local_authority import require


def preflight(base, revision, *, source=None):
    import re
    require(all(re.fullmatch('[0-9a-f]{40}',v) for v in (base,revision)))
    source = Path(__file__).resolve().parents[4] if source is None else source
    require(original(source,'rev-parse','HEAD').decode().strip()==revision)
    require(original(source,'merge-base',base,revision).decode().strip()==base)
    require(not original(source,'diff','--check',base,revision))


def checked_source(base,revision,controls,lock,repair_output,guard,*,source=None):
    """Only the exact single-file EOF diagnostic can produce a private review candidate."""
    from . import delivery_eof
    try:
        if source is None:
            preflight(base,revision)
        else:
            require(repair_output is not None and source.resolve(strict=True)==source and source.name=='ozagia')
            require(not original(source,'--no-optional-locks','status','--porcelain'))
            guard()
            preflight(base,revision,source=source)
    except subprocess.CalledProcessError as exc:
        if repair_output is None or exc.returncode!=2 or exc.cmd[-4:]!=['diff','--check',base,revision]:
            raise
        import re
        match = re.fullmatch(rb'(src/ozagia/integrations/ozma/[a-z0-9_]+\.py):[1-9][0-9]{0,5}: new blank line at EOF\.\n',exc.output)
        if not match:
            raise
        guard()
        path = match[1].decode()
        root = Path(__file__).resolve().parents[4] if source is None else source
        result = delivery_eof.repair(root,base,revision,path,repair_output,controls,lock)
        guard()
        require(result['vacant'] is True and result['rollback']=='restored' and result['approval'] is result['acceptance'] is None
                and result['dispatch_authorized'] is result['publication_authorized'] is False)
        return dict(result,status='repair_review_required',source=revision,base=base,path=path,live_handover=False)
    require(source is None and (repair_output is None or not any(repair_output.iterdir())))


def pipeline(*, ci_template, ci_pin, notice, hosted, wire_output=None, repair_output=None, **inputs):
    template, journal, private = (inputs[n] for n in ('template','journal','output'))
    proposed = inputs['incoming']/'proposed.json'
    fixed = {p:stamp(p) for p in (ci_template,template,proposed)}
    request = parse(load(template))
    require(digest(request)==inputs['pin'] and digest(parse(load(ci_template)))==ci_pin)
    controls, lock = Path(request['controls']), Path(request['lock'])
    fixed[lock] = stamp(lock)
    sdk = parse(load(proposed))['plan']['revision']
    key = delivery_selection.identity(sdk,inputs['revision'])
    folder = journal/key
    roots = (journal,private,hosted)
    if wire_output is not None:
        roots += (wire_output,)
    if repair_output is not None:
        roots += (repair_output,)
    dirs = {d:d.lstat() for d in (*roots,controls,controls.parent,notice.parent,ci_template.parent)}
    for index,root in enumerate(roots):
        for d in (*roots[index+1:],controls,inputs['incoming'],inputs['objects'],ci_template.parent,notice.parent):
            require(not root.is_relative_to(d) and not d.is_relative_to(root))

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(info,d.lstat()))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in roots))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(not os.path.lexists(hosted/'observer-run/ci-hold.json'))

    guard()
    coordinator = journal/('.pipeline-'+key)
    coordinator.mkdir(mode=0o700,exist_ok=True)
    dirs[coordinator] = coordinator.lstat()
    guard()
    with sdk_events.owner(coordinator):
        guard()
        if not os.path.lexists(folder):
            require(not os.path.lexists(notice) and not any(hosted.iterdir()) and not any(private.iterdir()))
            repaired = checked_source(inputs['base'],inputs['revision'],controls,lock,repair_output,guard)
            guard()
            if repaired is not None:
                require(not os.path.lexists(folder) and not os.path.lexists(notice) and not any(private.iterdir()))
                return repaired
        launched = delivery_launch.launch(**inputs)
        for p in (private/'launch.json',private/'comparison.json',folder/'submission.json'):
            fixed[p] = stamp(p)
        guard()
        require(launched==parse(load(private/'launch.json')) and launched['key']==key
                and launched['comparison']==digest(parse(load(private/'comparison.json')))
                and launched['submission']==digest(parse(load(folder/'submission.json')))
                and launched['status']=='review_required' and launched['source']==inputs['revision']
                and launched['sdk']==sdk and launched['base']==inputs['base']
                and launched['approval'] is launched['acceptance'] is None
                and launched['dispatch_authorized'] is launched['publication_authorized'] is False)
        guard()
        if wire_output is not None:
            from .delivery_wire import compare
            wire = compare(folder,private,wire_output,controls,lock,launched['submission'])
            fixed.update({wire_output/n:stamp(wire_output/n) for n in ('wire.start','wire.json','wire.complete')})
            guard()
            require(wire['submission']==launched['submission'] and wire['source']==launched['source']
                    and wire['sdk']==launched['sdk'] and wire['status']=='passed')
            print(json.dumps(wire,sort_keys=True),flush=True)
        print(json.dumps(launched,sort_keys=True),flush=True)
        result = delivery_chain.chain(folder,private,notice,ci_template,hosted,controls,lock,launched['submission'],ci_pin)
        guard()
        require(result==parse(load(private/'reconciled.json')) and result['status']=='matched'
                and result['submission']==launched['submission'] and result['review']==launched['review']
                and result['private']==launched['comparison'] and result['dispatch_authorized'] is False
                and result['approval'] is result['acceptance'] is None)
        if wire_output is not None:
            require(result['sdk']==wire['sdk'] and result['records']==launched['records'])
            return dict(result,console_comparison=wire['receipt'])
        return result


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wire-output',type=lambda x:Path(x).absolute())
    parser.add_argument('--repair-output',type=lambda x:Path(x).absolute())
    for name in ('template','objects','incoming','journal','output','ci-template','notice','hosted'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    for name in ('pin','runtime','revision','base','proposal-branch','ci-pin'):
        parser.add_argument('--'+name,required=True)
    print(json.dumps(pipeline(**vars(parser.parse_args())),sort_keys=True))
