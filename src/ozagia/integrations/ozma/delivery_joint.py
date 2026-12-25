"""Check both reviewed private changes against one controller tree and undo them."""
from hashlib import sha256
import io
import os
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import bootstrap_review, controller_hls, inventory_repair, media_delivery as media
from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from ozagia.edit import txn
from . import delivery_products, sdk_events, sdk_media, span_revision
from .catalog_follow import once
from .local_authority import require
from .sdk_premerge import capacity_slot


def combined(media_run, gateway, report, sdk=span_revision.MERGED):
    from . import scene_revision
    require(sdk in (span_revision.MERGED,scene_revision.TIP))
    require(gateway['restored']==[inventory_repair.TABLE,'controller/state.py','controller/stream.py',
                                 'controller/api.py',sdk_media.GATEWAY_TEST])
    require(set(media.TARGETS.values()).isdisjoint(gateway['restored']))
    require(gateway['ownership']==report['ownership'] and gateway['callback']==report['callback'])
    require(gateway['ownership']['paths_with_one_owner']==963 and gateway['callback']['pass'] is True)
    require(media_run['handoff']['tree']==media.REVIEW_TREE and media_run['handoff']['patch']==media_run['patch'])
    delivery_products.inspect(media_run,gateway,sdk,media.BASE)


def run(controller, scratch, controls, patch, report, names, guard, sdk=span_revision.MERGED):
    queue, review = bootstrap_review.read_pair(controls)
    snapshot = queue['snapshot']
    require(queue['sdk_tip']['tracking']==sdk and snapshot in media.REVIEWED_SNAPSHOTS)

    def current():
        guard()
        require(bootstrap_review.read_pair(controls)==(queue,review))

    def record(key):
        return bootstrap_review.read_record(controls/('generated-'+snapshot),key,snapshot)['result']

    proof = record(queue['proposal_reconciliation'])
    refs = {proof['links'][task][k] for task in media.TARGETS for k in ('proposal','verification')}
    member = dict(id=media.PROJECT,revision=media.PINS[media.PROJECT][1],root=str(controller))
    files, edits = media.prepare(member,proof,{k:record(k) for k in refs},snapshot=snapshot)
    current()
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp)/'controller'
        index = media.stage(root,controller,files,edits)
        require(index==record(queue['media_change']['index']) and index['tree']==media.REVIEW_TREE)
        git = media.git

        def read(name):
            require((root/name).resolve(strict=True)==root/name)
            return txn.read_source(root,name,suffixes=('.py',),max_bytes=1000000,error_cls=ValueError)

        changed = {}
        try:
            for name in names:
                current()
                old = read(name)
                txn.check_base(old,sha256(git(root,'show',media.BASE+':'+name)).hexdigest(),ValueError)
                product = sdk_media.gateway_product(name,old.text,patch.decode())
                backup = txn.write_source(root,old,product,error_cls=ValueError)
                changed[name] = read(name)
                require(Path(backup).read_bytes()==old.raw and changed[name].text==product)
            git(root,'add','--',*names)
            tree = git(root,'write-tree').decode().strip()
            require(git(root,'diff','--cached','--name-only').decode().splitlines()==sorted([*edits,*names]))
            require(not git(root,'diff','--cached','--check') and not git(root,'remote'))
            current()
            projection = Path(tmp)/'projection'
            archive = git(root,'archive',tree,'--','controller','capabilities','tools/controller_migration',
                          'docs/media-migration','docs/openapi-controller.json','scripts/gen-controller-openapi.py',
                          'tests/conftest.py','tests/unit/conftest.py',*edits,sdk_media.GATEWAY_TEST,sdk_media.CODEC_TEST)
            with tarfile.open(fileobj=io.BytesIO(archive)) as arc:
                require(all(m.isfile() or m.isdir() for m in arc))
                arc.extractall(projection,filter='data')
            for name in (*names,*edits):
                require((projection/name).read_bytes()==git(root,'show',tree+':'+name))
            packages = controller/'.venv/lib/python3.13/site-packages'
            cases = list(dict.fromkeys(sdk_media.GATEWAY_TEST+'::'+case.split('[')[0] for case,_,_ in report['phases']))
            for selection,key,count in [(cases,'phases',9),([sdk_media.CODEC_TEST],'codec',11)]:
                current()
                sdk_media.gateway_phases(controller_hls.execute(projection,packages,selection=selection),report[key],count)
            current()
            inputs = {name:git(root,'show',tree+':'+name) for name in files}
            inputs.update({name:changed[name].raw for name in names})
            deps = Path(os.sys.prefix)/'lib/python3.13/site-packages'
            before = media.suites.run_files(files,sorted(edits),deps,Path(tmp))
            current()
            after = media.suites.run_files(inputs,sorted(edits),deps,Path(tmp))
            comparison = media.compare(before,after)
            current()
        finally:
            for name in reversed([*edits,*changed]):
                src = read(name)
                expected = edits[name].encode() if name in edits else changed[name].raw
                txn.check_base(src,sha256(expected).hexdigest(),ValueError)
                txn.write_source(root,src,git(root,'show',media.BASE+':'+name).decode(),error_cls=ValueError)
            git(root,'add','--',*edits,*changed)
            require(git(root,'write-tree')==git(root,'rev-parse',media.BASE+'^{tree}') and not git(root,'diff','--name-only'))
        current()
        return dict(tree=tree,base=media.BASE,media=comparison,controller=20,restored=sorted([*edits,*names]),
                    publication='awaiting_contributor',publication_authorized=False,**media.LIMITS)


def check(template, pin, operation, output, products, *, checkpoint=None, sdk=span_revision.MERGED):
    request = parse(load(template))
    require(digest(request)==pin)
    controls, lock, controller, packet = (Path(request[k]) for k in ('controls','lock','controller','gateway_packet'))
    dirs = {d:d.lstat() for d in (controls,controls.parent,controller,packet,operation,output,output.parent)}
    paths = [operation/'media.json',operation/'gateway.json',packet/'review.patch',packet/'report.json']
    fixed = {p:stamp(p) for p in (*paths,template,lock)}

    def guard():
        if checkpoint is not None:
            checkpoint()
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(x/n) for x in (d,d/'.ozagia') for n in ('STOP','PAUSE')))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(output.stat().st_uid==os.geteuid() and not output.stat().st_mode&0o077)
        require(sdk_media.head(controller)==media.BASE)

    guard()
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in (operation,controls,controller,packet)))
    with sdk_events.owner(output),capacity_slot(lock,output,controls,True),sdk_events.dependent_owner(controller) as held:
        def current():
            held(guard)
        current()
        raw = [load(p) for p in paths]
        hashes = [sha256(b).hexdigest() for b in raw]
        require(hashes==[products['media'],products['gateway'],sdk_media.GATEWAY_PATCH,sdk_media.GATEWAY_REPORT])
        first,second,report = (parse(raw[i]) for i in (0,1,3))
        combined(first,second,report,sdk)
        binding = [pin,hashes,media.BASE,digest(Path(__file__).read_text()),sdk]
        path,receipt = once(output,'joint',binding,lambda:run(controller,output,controls,raw[2],report,second['restored'],current,sdk),current)
        row = parse(load(path))
        require(row['base']==media.BASE and len(set(row['restored']))==10 and row['controller']==20
                and row['media']['passed']==148 and row['publication']=='awaiting_contributor'
                and row['publication_authorized'] is False and all(row[k] is v for k,v in media.LIMITS.items()))
        current()
        return dict(row,receipt=receipt)
