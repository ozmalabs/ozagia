"""Compare a pinned pre-merge inventory with a disposable exact-tree run."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from ozagia.core.consumer_intake import unique
from ozagia.core.work_generation import digest
from .local_authority import require
from .sdk_self_check import pinned_report, validate_report


def inventory(report, base, head):
    selection = report["selection"]
    require(
        selection["refused"] is False
        and selection["range"]["base"] == base
        and selection["range"]["head"] == head
    )
    ids = sorted(t["nodeid"] for t in report["tests"])
    require(all(isinstance(n, str) and "::" in n for n in ids))
    result = dict(
        base=base,
        revision=head,
        selected=selection["selected_files"],
        reported=report["reported_files"],
        unreported=[],
        skipped=[],
        total=len(ids),
        inventory=digest(ids),
    )
    validate_report(result, report)
    return result


def retain(folder, data, checkpoint):
    folder = Path(folder).absolute()
    info = folder.lstat()

    def guard():
        checkpoint()
        current = folder.lstat()
        require(
            folder.resolve(strict=True) == folder
            and folder.is_dir()
            and os.path.samestat(info, current)
        )
        require(current.st_uid == os.geteuid() and not current.st_mode & 0o077)
        require(not any(os.path.lexists(folder / n) for n in ("STOP", "PAUSE")))

    guard()
    pin = sha256(data).hexdigest()
    dest = folder / (pin + "-tests.json")
    if not os.path.lexists(dest):
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            source = Path(tmp) / "report"
            with source.open("xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            guard()
            os.link(source, dest)
        fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    saved, recheck = pinned_report(dest, pin, guard)
    require(saved == data)
    recheck()
    return dest.name


def verify(root, plan, merged, report, pin, checkpoint, *, save=None, replay=None, route_manifest=None, native_fixtures=None):
    require(replay is None or (save is None and route_manifest is None and native_fixtures is None))
    raw, recheck = pinned_report(report, pin, checkpoint)
    base, head = plan["base_revision"], plan["revision"]
    before = json.loads(raw, object_pairs_hook=unique)
    expected = inventory(before, base, head)
    revision = merged["merge"]
    if replay is None:
        options = {}
        if native_fixtures is not None:
            ids = {t['nodeid'] for t in before['tests']}
            require('tests/test_local_authority.py::test_sdk_roundtrip' in ids
                    and any(n.startswith('tests/test_g07_lifecycle.py::') for n in ids))
            options['native_fixtures'] = native_fixtures
        if route_manifest is not None:
            require(any(t['nodeid']=='tests/test_harness_native.py::test_bootstrap_b4_mr1_cli' for t in before['tests']))
            options['route_manifest'] = route_manifest
        output = execute(root, merged, base, head, recheck, **options)
    else:
        output, check_saved = pinned_report(*replay, checkpoint)
    require(len(output) <= 4 * 1024 * 1024)
    after = json.loads(output, object_pairs_hook=unique)
    require(inventory(after, base, revision) == dict(expected, revision=revision))
    require(before["selection"]["changed_files"] == after["selection"]["changed_files"])
    recheck()
    result = dict(
        status="matched",
        base=base,
        head=head,
        merge=revision,
        tree=merged["tree"],
        passed=expected["total"],
        inventory=expected["inventory"],
        before=pin,
        after=sha256(output).hexdigest(),
        independent_review=False,
        acceptance=None,
        dispatch_authorized=False,
        reused=replay is not None,
    )
    if replay is not None:
        check_saved()
    if save is not None:
        result["report_file"] = retain(save, output, recheck)
    return result


def retained_suite(root,plan,merged,report,pin,checkpoint,folder,**options):
    """Journal one merged test execution. An incomplete start requires inspection."""
    import re
    from ozagia.core.consumer_intake import load,parse
    from .portfolio_handoff import retain as record
    from .sdk_events import owner
    folder=Path(folder).absolute()
    identity=folder.lstat()
    binding=dict(plan=digest(plan),revision=merged['merge'],tree=merged['tree'],before=pin,
                 capture=merged['capture_digest'],profile=sha256(Path(__file__).read_bytes()).hexdigest())
    def guard():
        checkpoint()
        info=folder.lstat()
        require(folder.resolve(strict=True)==folder and os.path.samestat(identity,info)
                and info.st_uid==os.geteuid() and not info.st_mode&0o077)
        require(not any(os.path.lexists(d/n) for d in (folder,folder.parent) for n in ('STOP','PAUSE')))
    guard()
    with owner(folder):
        guard()
        saved=load(folder/'completed.json')
        if saved is None:
            require(not any(folder.iterdir()))
            record(folder,'request.json',json.dumps(binding,sort_keys=True).encode(),guard)
        def current():
            guard()
            require(parse(load(folder/'request.json'))==binding)
        current()
        if saved is None:
            row=verify(root,plan,merged,report,pin,current,save=folder,**options)
            require(row['status']=='matched' and not row['reused'])
            record(folder,'completed.json',json.dumps(row,sort_keys=True).encode(),current)
        else:
            prior=parse(saved)
            after=prior['after']
            require(re.fullmatch('[0-9a-f]{64}',after) and prior['report_file']==after+'-tests.json')
            row=verify(root,plan,merged,report,pin,current,replay=(folder/prior['report_file'],after))
            row['report_file']=prior['report_file']
            require(row['reused'] and dict(row,reused=False)==prior and load(folder/'completed.json')==saved)
        current()
        require(parse(load(folder/'completed.json'))==dict(row,reused=False))
        require({p.name for p in folder.iterdir()}=={'request.json','completed.json',row['report_file']})
        return row


def staged_suite(checkout,stage,report,pin,folder,checkpoint,*,route_manifest=None):
    """Recheck a staged repair in a disposable checkout; never publish it."""
    import re
    from ozagia.core.consumer_intake import load,parse
    from ozagia.core.migration_delivery import original
    from . import sdk_events,overview_integration,overview_bundle
    checkout,folder=Path(checkout).absolute(),Path(folder).absolute()
    require(checkout.name=='ozagia' and not folder.is_relative_to(checkout.parent)
            and not checkout.is_relative_to(folder))
    with sdk_events.owner(checkout.parent),sdk_events.owner(folder):
        ids={p:p.lstat() for p in (checkout.parent,checkout,checkout/'.git',folder)}
        def guard():
            checkpoint()
            for path,info in ids.items():
                require(path.resolve(strict=True)==path and os.path.samestat(info,path.lstat())
                        and not any(os.path.lexists(path/n) for n in ('STOP','PAUSE')))
            require(folder.stat().st_uid==os.geteuid() and not folder.stat().st_mode&0o077)
            require(not any(os.path.lexists(checkout/'.ozagia'/n) for n in ('STOP','PAUSE')))
        before,stable=pinned_report(report,pin,guard)
        doc=json.loads(before,object_pairs_hook=unique)
        base,head=doc['integration']['base'],stage['head']
        require(all(re.fullmatch('[a-f0-9]{40}',v) for v in (base,head,stage['base'],stage['tree'])))
        expected=inventory(doc,base,head)
        require(stage['inventory']==expected['inventory'] and stage['tests']==expected['total']
                and stage['approval'] is stage['acceptance'] is None and stage['published'] is False
                and stage['dispatch_authorized'] is False)
        if not any(t['nodeid']==overview_integration.ROUTE for t in doc['tests']):
            route_manifest=None
        def current():
            stable()
            require(parse(load(checkout/'.git/ozagia-stage.json'))==stage)
            require(not original(checkout,'remote') and not os.path.lexists(checkout/'.git/objects/info/alternates'))
            require(original(checkout,'rev-parse','--abbrev-ref','HEAD')==b'HEAD\n')
            require(original(checkout,'show','-s','--format=%H %P %T','HEAD').decode().split()==
                    [head,stage['base'],stage['tree']])
            require(original(checkout,'diff','--name-only','-z','--no-renames',stage['base'],head)==
                    overview_bundle.TARGET.encode()+b'\0')
            require(not original(checkout,'--no-optional-locks','-c','core.fsmonitor=false','status','--porcelain','--untracked-files=all'))
        current()
        key=digest([stage,pin,sha256(Path(__file__).read_bytes()).hexdigest()])
        marker=folder/(key+'.stage.json')
        saved=load(marker)
        if saved is None:
            require(not any(folder.iterdir()))
            with (folder/'started').open('xb') as out:
                out.write(key.encode())
                out.flush()
                os.fsync(out.fileno())
            fd=os.open(folder,os.O_DIRECTORY|os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            current()
            output=execute(checkout,dict(merge=head,tree=stage['tree']),base,head,stable,
                           route_manifest=route_manifest,stage_parent=stage['base'])
            current()
        else:
            stored=parse(saved)
            require(re.fullmatch('[a-f0-9]{64}',stored['after']))
            output,unchanged=pinned_report(folder/(stored['after']+'-tests.json'),stored['after'],current)
        require(load(folder/'started')==key.encode() and len(output)<=4194304)
        after=json.loads(output,object_pairs_hook=unique)
        require(inventory(after,base,head)==expected and
                doc['selection']['changed_files']==after['selection']['changed_files'])
        result=dict(status='matched',revision=head,base=base,tree=stage['tree'],before=pin,
                    after=sha256(output).hexdigest(),inventory=expected['inventory'],passed=expected['total'],
                    approval=None,acceptance=None,independent_review=False,dispatch_authorized=False)
        if saved is None:
            from .portfolio_handoff import retain as publish
            retain(folder,output,current)
            publish(folder,marker.name,json.dumps(result,sort_keys=True).encode(),current)
        else:
            unchanged()
        current()
        require(parse(load(marker))==result and {p.name for p in folder.iterdir()}==
                {'started',marker.name,result['after']+'-tests.json'})
        return dict(result,reused=saved is not None)


def execute(root, merged, base, head, recheck, *, route_manifest=None, native_fixtures=None,stage_parent=None):
    revision = merged["merge"]
    if native_fixtures is not None:
        root = Path(root).resolve(strict=True)
        require(not root.parent.is_relative_to('/tmp') and not Path(sys.executable).is_relative_to('/tmp'))
    with tempfile.TemporaryDirectory(dir=root.parent if native_fixtures is not None else None) as tmp:
        folder = Path(tmp)
        repo = folder / "ozagia"
        repo.mkdir()
        env = dict(
            PATH="/usr/bin:/bin",
            HOME=tmp,
            LC_ALL="C.UTF-8",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_ALLOW_PROTOCOL="file",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            CARGO_NET_OFFLINE="true",
            CARGO_BUILD_JOBS="1",
        )

        def git(*args):
            recheck()
            return (
                subprocess.check_output(
                    ["git", "-c", "core.hooksPath=/dev/null", *args],
                    cwd=repo,
                    env=env,
                    timeout=90,
                    stderr=subprocess.PIPE,
                )
                .decode()
                .strip()
            )

        git("init", "-q", "--template=")
        depth=[] if stage_parent else ['--depth=2']
        git('fetch','--quiet','--no-tags',*depth,str(root),revision)
        git("checkout", "-q", "--detach", revision)

        def clean():
            require(
                git("show", "-s", "--format=%H %P %T", "HEAD").split()
                == ([revision,stage_parent,merged['tree']] if stage_parent else [revision,base,head,merged['tree']])
            )
            require(
                git("rev-parse", head + "^{tree}") == merged["tree"]
                and not git("status", "--porcelain")
            )

        clean()
        recheck()
        test_env = env.copy()
        prefix = []
        if native_fixtures is not None:
            from . import merge_fixtures
            prefix, additions, verify_native = merge_fixtures.prepare(native_fixtures,folder,env,recheck)
            test_env.update(additions)
        if route_manifest is not None:
            from .merge_route import prepare
            additions, check_route = prepare(route_manifest, folder, recheck)
            test_env.update(additions)
        if native_fixtures is not None:
            verify_native()
        try:
            output = subprocess.check_output(
                [*prefix,sys.executable,'-IB','-m','ozagia.check','--root',str(repo),
                 '--integrated',*(['--integration-base',base] if stage_parent else []),'--json','--python',sys.executable],
                cwd=folder,env=test_env,stderr=subprocess.PIPE,timeout=350,
            )
        finally:
            if native_fixtures is not None:
                verify_native()
        if route_manifest is not None:
            check_route()
        clean()
        return output
