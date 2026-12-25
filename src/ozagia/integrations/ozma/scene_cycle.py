"""Run one direct-push SDK comparison into an isolated private Ozagia integration."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import catalog_records, delivery_checkout, delivery_joint, delivery_maintenance, delivery_os, delivery_owner
from . import delivery_pipeline, delivery_products, delivery_submission, private_merge, scene_delivery, scene_revision, sdk_events
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot

TEMPLATE = '5d61691dad2867ea1cb840c77bfcbd45dbcedbc2a77c2a2cd5c2628b6e85641e'
REVIEW = '7231812fbfa0ce46b70a63f7fa2f85cae2d13019642ca5d30273e5b4a72edfc7'
BASE = '25ab20b0f44073014a8a263b7dafdc7fe6b9fe48'


def read(path):
    return parse(load(path))


def check_inputs(args):
    source = Path(__file__).resolve().parents[4]
    request = read(args.template)
    require(digest(request)==TEMPLATE and Path(request['controls'])==args.controls)
    require(args.sdk==args.review.parent/'sdk' and args.folder.name=='operation')
    scope = args.folder.parent
    roots = (args.sdk,args.review.parent,args.evidence,args.controls,source,args.template.parent,
             Path(request['controller']),Path(request['system']),Path(request['gateway_packet']))
    require(not any(scope.is_relative_to(d) or d.is_relative_to(scope) for d in roots))
    dirs = {d:d.lstat() for d in (*roots,scope,scope.parent,args.controls.parent,args.folder)}
    fixed = {p:stamp(p) for p in (args.template,args.review,args.review.parent/'dependents.json',Path(request['lock']))}

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(x/k) for x in (d,d/'.ozagia') for k in ('STOP','PAUSE')))
        require(all(before and p.resolve(strict=True)==p and stamp(p)==before for p,before in fixed.items()))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (scope,args.folder)))
        require(original(source,'rev-parse','HEAD').decode().strip()==args.revision)
        require(original(args.sdk,'rev-parse','HEAD').decode().strip()==scene_revision.TIP)
        return scene_revision.TIP

    guard()
    require(sha256(load(args.review)).hexdigest()==REVIEW)
    delivery_pipeline.preflight(BASE,args.revision)
    require(not original(source,'--no-optional-locks','status','--porcelain'))
    return source,request,guard


def worker(args,argv,*,claimed=None,before_release=None):
    source,request,guard = check_inputs(args)
    root = args.folder
    controls,lock = args.controls,Path(request['lock'])
    maintenance = root/'maintenance'
    route = Path(request['route'])
    first = claimed is not None
    with sdk_events.owner(root.parent),sdk_events.owner(root):
        if first:
            claimed(guard)
            require(not any(root.iterdir()))
            for d in (maintenance,*(maintenance/n for n in ('jobs','bundle','stage','suite','private','private/suite'))):
                d.mkdir(mode=0o700)
        else:
            require((maintenance/'private/local.json').is_file() and (maintenance/'jobs/result.json').is_file())
        with capacity_slot(lock,root,controls,True):
            guard()
            review = read(args.review)
            comparison = scene_delivery.compare(args.sdk,args.evidence,controls,guard)
            require(comparison==review['comparison'])
            report = args.review.parent/'dependents.json'
            raw = load(report)
            require(sha256(raw).hexdigest()==review['report'])
            if first:
                retain(root,'event.json',raw,guard)
            require(load(root/'event.json')==raw)
            consumer = delivery_checkout.verify_consumer(root.parent,dict(event=review['report'],delivery=scene_revision.TIP))
            audit = catalog_records.audit(args.sdk,report,review['report'],review['audit']['records'],controls,
                                          dict(comparison,vacant=consumer['vacant']),guard)
            require(audit==review['audit'])
            row = dict(comparison,dependents=audit,report=review['report'])
            snapshot = digest([REVIEW,args.revision,BASE,str(root),row,digest(Path(__file__).read_text())])
            with sdk_events.owner(maintenance):
                summary = delivery_maintenance.maintain(source,args.revision,BASE,scene_revision.TIP,row,REVIEW,
                                                       maintenance,controls,route,guard,snapshot)
            require(summary['status']=='review_required' and summary['reused'] is not first)
            local = private_merge.integrate(maintenance,summary,source,controls,maintenance/'private',guard,route=route)
            require(local['reused'] is not first and local['tests']==summary['suite']['passed'])
            repair = delivery_checkout.verify_repair(root.parent,dict(summary,private_merge=local))
            stage = maintenance/'stage/ozagia'
            paths = delivery_submission.changes(original(stage,'diff','--name-only',BASE,local['head']).decode().splitlines())
            require(not original(stage,'diff','--check',BASE,local['head']) and not original(stage,'remote'))
            require(original(stage,'diff','--name-only',args.revision,local['head'])==b'REPO_SHAPE.md\n')
            guard()
            result = dict(summary,private_merge=local,consumer=consumer,repair=repair,audit=audit,files=paths,
                          sdk_review=REVIEW,observation=comparison['intake']['observation'],priority=comparison['priority'])
        if before_release:
            before_release(result,guard)
        guard()
        return result


def run(args,argv):
    source,request,guard = check_inputs(args)
    scope = args.folder.parent
    with sdk_events.owner(scope.parent):
        guard()
        target = scope/'completed.json'
        prior = scope/'first.json'
        replay = os.path.lexists(target)
        if replay:
            require(all((scope/n).is_file() for n in ('first.json','owner-start.json','owner-transfer.json',
                    'owner-return.json','restart.json','joint/joint.complete','os/dispatch.complete')))
            first = read(prior)
        else:
            require(set(scope.iterdir())=={args.folder} and not any(args.folder.iterdir()))
            first = delivery_owner.transfer(args,argv,scene=True)
            guard()
            retain(scope,prior.name,json.dumps(first,sort_keys=True).encode(),guard)
            for name in ('joint','os'):
                (scope/name).mkdir(mode=0o700)
        require(first==read(prior) and first['reused'] is False)
        claim = read(scope/'owner-transfer.json')
        require(claim['prior']!=claim['successor'] and first['ownership_return']==read(scope/'owner-return.json'))
        cmd = [sys.executable,'-IB','-m','ozagia.integrations.ozma.scene_cycle','--restart',*argv]
        guard()
        with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              env=dict(PATH='/usr/bin:/bin',HOME='/nonexistent',LANG='C.UTF-8')) as proc:
            raw = proc.communicate(timeout=1200)[0]
            require(proc.returncode==0 and proc.pid not in (claim['prior'],claim['successor']))
        guard()
        from .delivery_cycle import replayed
        replayed(first,parse(raw))
        if not replay:
            retain(scope,'restart.json',raw,guard)
        require(load(scope/'restart.json')==raw)
        from types import SimpleNamespace
        config = SimpleNamespace(folder=args.folder,sdk=args.sdk,controls=args.controls,**{
            k:Path(request[k]) for k in ('gateway_packet','controller','system','lock')})
        if replay:
            require(all((args.folder/(name+'.complete')).is_file() for name in ('media','gateway','provider')))
        media = delivery_products.follow(config,first['audit'],first['private_merge'],guard)
        joint = delivery_joint.check(args.template,TEMPLATE,args.folder,scope/'joint',media,checkpoint=guard,sdk=scene_revision.TIP)
        checked = delivery_os.check(Path(request['system']),scope/'os',args.controls,Path(request['lock']),digest([first,joint]),guard)
        guard()
        result = dict(status='matched',scope='private integration',revision=args.revision,review=REVIEW,
                      sdk=scene_revision.TIP,first=digest(first),claim=claim,returned=first['ownership_return'],
                      restart=read(target)['restart'] if replay else proc.pid,merge=first['private_merge']['revision'],
                      tree=first['private_merge']['tree'],head=first['private_merge']['head'],tests=first['private_merge']['tests'],
                      records=first['audit']['records'],joint=joint['receipt'],dispatch_inventory=checked['receipt'],
                      product_sdk=media['sdk'],products=media,host_lease=None,hosted_merge=None,
                      publication_authorized=False,dispatch_authorized=False,approval=None,acceptance=None,live_handover=False)
        data = json.dumps(result,sort_keys=True).encode()
        if not replay:
            retain(scope,target.name,data,guard)
        require(load(target)==data)
        guard()
        return result


if __name__=='__main__':
    mode = sys.argv.pop(1) if sys.argv[1:2] in (['--restart'],['--successor']) else None
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('sdk','controls','template','evidence','review','folder'):
        parser.add_argument('--'+name,type=lambda p:Path(p).absolute(),required=True)
    for name in ('revision',):
        parser.add_argument('--'+name,required=True)
    args = parser.parse_args()
    args.gateway_packet = None
    result = delivery_owner.transfer(args,sys.argv[1:],successor=mode=='--successor',scene=True) if mode else run(args,sys.argv[1:])
    print(json.dumps(result,sort_keys=True),flush=True)
