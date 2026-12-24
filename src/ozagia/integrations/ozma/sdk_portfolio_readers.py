"""Select bounded offline SDK reader checks from a confirmed portfolio queue."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile

from ozagia.core import offline_suite, review_portfolio
from ozagia.core.connected_fixture import BINDINGS
from ozagia.core.consumer_intake import load, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.sdk_evidence import CURRENT, G08
from ozagia.core.work_generation import digest, trace
from .local_authority import require

PREFIX = 'ozma-sdk-coherence:sdk-coherence-01:'
SUITES = {
    'D0.1': (['test_ozmafs','test_storage_query'], 20, '22e03a275997f6bacc880376ccb7995f69160ff10aedc98a0d25828727b03238'),
    'Q1': (['test_profile_qualification_matrix'], 18, '69cdc3d2a8ea07679bdec899ab148d7e4e6854b19e4146f15659d1aac494b941'),
    'C1': (['test_service_dispatch'], 12, 'b8674f47db020e9106c653ace6c973d7aeedfac4a60ad79721730365003d9376'),
    'C2': (['test_application_task_binding','test_application_composition_join','test_application_interaction'],
           24, '0ee52111b7e556c77ca2f766959ec8ac95de1cdfc55057f26a772b42e896584e'),
    'C3': (['test_authority_boundaries'], 2, '295e85873df1303341ca9363d27d78d1b8c07fb653118da492352aecbe7159a9'),
}
FORMATS = {'rfc3339_validator.py':'c220cb9495da5215a53ab173f695060294df2d1042a9cbaaf0cc622bcba09d6e',
           'six.py':'c51c91f703d3d4b3696c923cb5fec213e05e75d9215393befac7f2fa6a3904df'}


def formats(source, dest=None):
    before = {name:stamp(source/name) for name in FORMATS}
    files = {}
    for name, expected in FORMATS.items():
        path = source / name
        require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size <= 131072)
        raw = load(path)
        require(raw is not None and sha256(raw).hexdigest() == expected)
        files[name] = raw
    require(before == {name:stamp(source/name) for name in FORMATS})
    if dest is not None:
        for name, raw in files.items():
            with (dest / name).open('xb') as out:
                out.write(raw)


TREES = {'tools':'a7808dbacdd3e39323a345c5c7d34d58f2829a1d',
         'conformance':'9b8b8b73344975097f9054c4090224a1f805f027',
         'spec':'7b24e26e4ecbc19e4e441b16e7a386ea81c36476'}
EXAMPLES = {'examples/authoring/hall-controls.json':'9e691ab2daac6d6fce3bf51ef1fc053608d01728',
            'examples/runtime/dashboard-portable-app-v1.json':'3d0d6dad68d2273f18a59e37b032e3fee351c23f'}


def rank(graph, queue):
    allowed = {PREFIX+k for k in (*SUITES, 'C0')} | {G08}
    tasks = {t['id']:t for t in graph['tasks']}
    members = {m['id']:m for m in graph['members']}
    reports = {name:trace(graph,queue,name) for name in ('ozma-sdk','ozma-sdk-coherence')}
    ranked = []
    for item in queue['candidates']:
        key = item['id']
        if key not in allowed:
            continue
        task = tasks[key]
        project = key.split(':')[0]
        member = members[project]
        require(member['state']=='ready' and member['revision']==CURRENT)
        require(item['project']==task['project']==project and not item['blockers'] and not task['blockers'])
        require(item['source_revision_state']==task['source_revision_state']=='current')
        report = reports[project]
        require(report['roots'][key]==[key])
        ranked.append(dict(task=key, affected=len(report['affected'][key])))
    require(len({r['task'] for r in ranked}) == len(ranked))
    return sorted(ranked,key=lambda row:(-row['affected'],row['task']))


def publication_root(folder):
    path = Path(folder).absolute()
    return path.parent if path.name.startswith('portfolio-v') and path.name[11:].isdigit() else path


def select(folder, checkpoint):
    folder = Path(folder).absolute()
    checkpoint()
    root = publication_root(folder)
    require(root.resolve(strict=True)==root and not any(os.path.lexists(d/n)
            for d in (root,root/'ozagia-rounds') for n in ('STOP','PAUSE')))
    current = review_portfolio.current_portfolio(root, expected_changes=13)
    require(folder in (root,current))
    folder = current
    require(not any(os.path.lexists(folder/n) for n in ('STOP','PAUSE')))
    raw = [_read(folder,n) for n in ('graph.json','queue.json')]
    graph,queue = [json.loads(data,object_pairs_hook=_unique) for data in raw]
    snapshot = graph['snapshot_digest']
    require(snapshot==queue['snapshot_digest'] and tuple(sha256(data).hexdigest() for data in raw)==BINDINGS[snapshot])
    version = int(folder.name.removeprefix('portfolio-v'))
    require(snapshot == review_portfolio.connected_fixture.TRACKING_VERSIONS[version])
    checkpoint()
    require(review_portfolio.current_portfolio(root, expected_changes=13) == folder)
    require(not any(os.path.lexists(d/n) for d in (folder,root,root/'ozagia-rounds') for n in ('STOP','PAUSE')))
    return dict(snapshot=snapshot, ranked=rank(graph,queue), scope='offline SDK evidence only',
                approval=None, acceptance=None, dispatch_authorized=False)


def project(root, folder, name, guard):
    paths = list(TREES)
    for path, tree in TREES.items():
        require(original(root,'rev-parse',CURRENT+':'+path).decode().strip()==tree)
    if name=='C2':
        paths.extend(EXAMPLES)
        for path, blob in EXAMPLES.items():
            require(original(root,'ls-tree',CURRENT,'--',path)==f'100644 blob {blob}\t{path}\n'.encode())
    guard()
    entries = original(root,'ls-tree','-rz',CURRENT,'--',*paths).split(b'\0')[:-1]
    require(len(entries)==458+2*int(name=='C2'))
    for i,entry in enumerate(entries):
        if not i%50:
            guard()
        meta,raw = entry.split(b'\t',1)
        mode,kind,oid = meta.decode().split()
        path = Path(raw.decode())
        require(mode in ('100644','100755') and kind=='blob' and not path.is_absolute() and '..' not in path.parts)
        target = folder/path
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as stream:
            stream.write(original(root,'cat-file','blob',oid))


def run(root, packages, name, guard):
    from .sdk_schema_readers import stage

    modules, count, pin = SUITES[name]
    guard()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if name != 'Q1':
            stage(Path(packages).absolute(),folder/'packages')
            if name == 'D0.1':
                formats(Path(packages).absolute(), folder/'packages')
        else:
            (folder/'packages').mkdir()
        project(root,folder,name,guard)
        cmd = ['bwrap','--unshare-all','--die-with-parent','--ro-bind','/usr','/usr',
               '--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--proc','/proc','--dev','/dev',
               '--tmpfs','/tmp','--dir','/work','--clearenv','--setenv','PATH','/usr/bin',
               '--setenv','HOME','/tmp','--setenv','LC_ALL','C.UTF-8','--ro-bind',folder/'packages','/packages']
        for path in [*TREES, *(EXAMPLES if name=='C2' else ())]:
            cmd.extend(['--ro-bind',folder/path,'/work/'+path])
        guard()
        # The pinned C2 suite requires the system Gio bindings. Keep the
        # reviewed packages ahead of system modules and reject all skips.
        code = offline_suite.RUN
        if name == 'Q1':
            code = "import sys;sys.path.insert(0,'conformance')\n" + code
        row = json.loads(subprocess.check_output(cmd+['--chdir','/work','/usr/bin/python3','-IB','-c',
            code,json.dumps(dict(modules=modules,exclude=[]))],timeout=45))
        guard()
        require(row['count']==count and digest(row)==pin)
        return dict(task=PREFIX+name, revision=CURRENT, result=row, status='passed', approval=None,
                    acceptance=None, dispatch_authorized=False)


def follow(folder, packages, root, work, parent, scratch, checkpoint):
    from . import sdk_schema_readers as schemas, sdk_aperture, sdk_lease_comparison

    plan = select(folder, checkpoint)
    results = {}

    def guard():
        require(select(folder, checkpoint) == plan)

    def execute(name, module, callback, validate):
        guard()
        inputs = [plan, digest(Path(module.__file__).read_bytes().hex()),
                  digest(Path(__file__).read_bytes().hex()),digest(offline_suite.RUN)]
        if name not in ('lease', 'aperture', 'Q1'):
            if packages is None:
                results[name] = dict(status='held',reason='packages not supplied')
                return
            path = Path(packages).absolute()
            try:
                schemas.stage(path)
                if name == 'D0.1':
                    formats(path)
            except (OSError,RuntimeError,ValueError):
                results[name] = dict(status='held',reason='reviewed packages unavailable')
                return
            inputs.extend([str(path),schemas.PACKAGES,digest(Path(schemas.__file__).read_bytes().hex())])
        job = scratch('portfolio-reader-'+name,inputs,callback,parents=[parent])
        ran = work.execute()
        guard()
        if job not in work.results:
            results[name] = dict(status='held',record=job,reason=work.records[job]['status'])
            return
        row = work.results[job]
        require(validate(row))
        results[name] = dict(row,record=job,reused=not ran)

    for item in plan['ranked']:
        name = item['task'].split(':')[-1]
        if name == 'G08':
            for key,module in [('lease',sdk_lease_comparison),('aperture',sdk_aperture)]:
                execute(key,module,lambda m=module:m.compare(root,guard),
                        lambda row,m=module:digest(row)==digest(m.assess(row['observations'])))
        elif name == 'C0':
            execute(name,schemas,lambda:schemas.inspect(root,packages,guard),
                    lambda row:digest(row)==digest(schemas.assess(row['rows'])))
        else:
            execute(name,offline_suite,lambda n=name:run(root,packages,n,guard),
                    lambda row,n=name:row['task']==PREFIX+n and row['revision']==CURRENT
                    and row['status']=='passed' and digest(row['result'])==SUITES[n][2]
                    and row['approval'] is None and row['acceptance'] is None and row['dispatch_authorized'] is False)
    guard()
    return dict(plan,checks=results,held=[k for k,v in results.items() if v.get('status')=='held'])
