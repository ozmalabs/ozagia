"""Compare committed controller and SDK inputs before running the reviewed media suites."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile

from ozagia.core import suite_selection as suites
from ozagia.core.migration_delivery import original as git
from ozagia.core.work_generation import digest
from .local_authority import require


class ControllerPaused(PermissionError):
    """The controller's own marker interrupted a disposable comparison."""


def _selection(work, project, kind, inputs, run, parent, guard):
    def checked():
        try:
            return run()
        except ControllerPaused:
            return dict(
                status="held", reason="controller marker during check", dispatch_authorized=False
            )

    key = work.add(project, kind, inputs, checked, heavy=True, parents=[parent])
    if (
        work.records[key]["status"] == "interrupted"
        or work.results.get(key, {}).get("reason") == "controller marker during check"
    ):
        guard()
        return work.add(
            project, kind, [*inputs, "retry-once", key], checked, heavy=True, parents=[parent]
        )
    return key


def head(controller):
    return git(controller, "rev-parse", "--verify", "HEAD").decode().strip()


EDITION = "test_offer_selection_api_respects_requested_edition"


def inspect_edition(proc, control):
    import json
    from ozagia.core import controller_hls as hls

    phases = [
        [EDITION, step, "failed" if control and step == "call" else "passed"]
        for step in ("setup", "call", "teardown")
    ]
    require(proc.returncode == int(control) and proc.stdout.strip())
    require(json.loads(proc.stdout.splitlines()[-1]) == dict(hls.VERSIONS, phases=phases))
    if control:
        require(
            (hls.TEST + ":1269: in " + EDITION).encode() in proc.stdout
            and b"AssertionError: assert 'offer-theatrical' == 'offer-director-cut'" in proc.stdout
        )
    return phases


def compare_edition(controller, tmp, packages, guard):
    import io
    import tarfile
    from hashlib import sha256
    from ozagia.core import controller_hls as hls
    from ozagia.edit import txn

    guard()
    raw = git(
        controller,
        "archive",
        hls.media.impact.inventory.PIN,
        "--",
        "controller",
        "tests/conftest.py",
        "tests/unit/conftest.py",
        hls.TEST,
    )
    require(sha256(raw).hexdigest() == hls.ARCHIVE)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        require(all(m.isfile() or m.isdir() for m in archive))
        archive.extractall(tmp, filter="data")
    guard()
    baseline = inspect_edition(hls.execute(tmp, packages, case=EDITION), False)
    guard()
    path = "controller/api.py"
    original = txn.read_source(tmp, path, suffixes=(".py",), max_bytes=889825, error_cls=ValueError)
    txn.check_base(original, hls.media.impact.SOURCES[path], ValueError)
    before = (tmp / path).read_text()
    require(before.count("edition_id=edition_id,") == 1)
    txn.write_source(
        tmp,
        original,
        before.replace("edition_id=edition_id,", "edition_id=None,"),
        error_cls=ValueError,
    )
    guard()
    control = inspect_edition(hls.execute(tmp, packages, case=EDITION), True)
    guard()
    return dict(baseline=baseline, control=control, archive=hls.ARCHIVE)


def delivery(work, parent, controller, tip, guard, *, edition=False):
    from ozagia.core import controller_hls as hls
    from ozagia.edit import txn

    env = controller / ".venv/lib/python3.13/site-packages"
    if sys.version_info[:2] != (3, 13) or not env.is_dir():
        return dict(status="held", reason="requires Python 3.13 and controller .venv")
    paths = ["controller", "tests/conftest.py", "tests/unit/conftest.py", hls.TEST]
    base = hls.media.impact.inventory.PIN
    if git(
        controller,
        "diff",
        "--no-ext-diff",
        "--name-only",
        "--ignore-submodules=none",
        base,
        tip,
        "--",
        *paths,
    ):
        return dict(status="held", reason="controller media projection changed")

    def run():
        guard()
        with tempfile.TemporaryDirectory() as tmp:
            compare = compare_edition if edition else hls.compare
            report = compare(controller, Path(tmp), env, guard=guard)
        guard()
        return dict(
            status="passed",
            controller=tip,
            projection=base,
            report=report,
            acceptance=None,
            dispatch_authorized=False,
        )

    key = _selection(
        work,
        "ozma-controller",
        "media-edition-comparison" if edition else "media-hls-comparison",
        [
            tip,
            str(env.resolve()),
            digest(Path(hls.__file__).read_text()),
            *([digest(Path(txn.__file__).read_text())] if edition else []),
            digest(Path(__file__).read_text()),
        ],
        run,
        parent,
        guard,
    )
    executed = work.execute()
    guard()
    result = work.results.get(key, dict(status="held", reason=work.records[key]["status"]))
    return dict(result, record=key, reused=not executed)


def follow(work, parent, root, revision, current, controller, *, expected=None):
    controller = Path(controller).resolve(strict=True)
    identity = controller.stat()
    tip = head(controller)
    require(expected is None or tip == expected)
    member = dict(
        id="ozma-media",
        root=str(controller),
        revision=suites.PINS["ozma-media"][1],
        comparison_sdk=dict(id="ozma-sdk", root=str(root), revision=suites.SDK),
    )

    def guard():
        if any(
            os.path.lexists(d / name)
            for d in (controller, controller / ".ozagia")
            for name in ("STOP", "PAUSE")
        ):
            raise ControllerPaused()
        require(
            current() == revision
            and head(controller) == tip
            and os.path.samestat(identity, controller.stat())
        )

    def run():
        import pytest

        packages = Path(pytest.__file__).resolve().parent.parent
        results = {}
        with tempfile.TemporaryDirectory() as tmp:
            for phase in suites.SUITES:
                guard()
                _, files = suites.projection(member, phase, git)
                for name, raw in files.items():
                    repo, ref, path = (
                        (root, revision, name[4:])
                        if name.startswith("sdk/")
                        else (controller, tip, name)
                    )
                    require(git(repo, "show", ref + ":" + path) == raw)
                guard()
                row = suites.run(member, phase, git, packages, Path(tmp))
                check = suites.verify(member, phase, git, row)
                require(check["verified"])
                results[str(phase)] = dict(
                    check=check, inputs=row["inputs"], passed=row["result"]["passed"]
                )
        guard()
        return dict(
            status="passed",
            revision=revision,
            controller=tip,
            phases=results,
            tests=sum(len(v["passed"]) for v in results.values()),
            scope="offline media projection only",
            acceptance=None,
            dispatch_authorized=False,
        )

    try:
        guard()
        key = _selection(
            work,
            "ozma-media",
            "media-sdk-comparison",
            [
                str(controller),
                identity.st_dev,
                identity.st_ino,
                tip,
                digest(Path(__file__).read_text()),
                digest(Path(suites.__file__).read_text()),
            ],
            run,
            parent,
            guard,
        )
        executed = work.execute()
        guard()
        row = work.results.get(
            key,
            dict(
                status="held", revision=revision, controller=tip, reason=work.records[key]["status"]
            ),
        )
        if row.get("reason") == "controller marker during check":
            return dict(row, revision=revision, controller=tip, record=key, reused=not executed)
        require(row["revision"] == revision and row["controller"] == tip)
        result = dict(row, record=key, reused=not executed)
        if row["status"] == "passed":
            for name in ("delivery", "edition"):
                try:
                    guard()
                    result[name] = delivery(
                        work, key, controller, tip, guard, edition=name == "edition"
                    )
                except (OSError, ValueError, subprocess.SubprocessError):
                    result[name] = dict(status="held", reason=name + " comparison incomplete")
        return result
    except (PermissionError, subprocess.SubprocessError):
        return dict(
            status="held",
            revision=revision,
            controller=tip,
            reason="media inputs unavailable or changed",
        )


GATEWAY_PATCH = 'fe2a6df69f0b1554daf9f807da1098ed9944e15f38603549f1f683a395272f98'
GATEWAY_REPORT = '695d3a64b79dc74dc133fe11fd168f5827df79096952147ca7ab89baa1a50614'
GATEWAY_TEST = 'tests/unit/controller/test_node_api_token_proxy.py'
CODEC_TEST = 'tests/unit/controller/test_stream_codec_proxy.py'


def gateway_phases(proc, expected, count):
    from ozagia.core import controller_hls as hls
    from ozagia.core.consumer_intake import parse
    require(proc.returncode==0 and len(expected)==count*3)
    names=expected[::3]
    require(len({name for name,_,_ in names})==count)
    require(expected==[[name,phase,'passed'] for name,_,_ in names for phase in ('setup','call','teardown')])
    require(parse(proc.stdout.splitlines()[-1])==dict(hls.VERSIONS,phases=expected))


def gateway(controller, packet, scratch, guard):
    """Rebuild the pinned private proposal and undo every edit after offline checks."""
    from hashlib import sha256
    import io
    import tarfile
    from ozagia.core import inventory_repair as inv,controller_hls as hls
    from ozagia.core.consumer_intake import load,parse
    from ozagia.edit import txn
    from .sdk_events import dependent_owner

    controller,packet,scratch=[Path(p).absolute() for p in (controller,packet,scratch)]
    rev='74ecd54ca63182e8124352dd22a2689365e53ea3'
    ids={d:d.lstat() for d in (controller,packet,scratch)}
    def check():
        guard()
        for d,info in ids.items():
            require(d.resolve(strict=True)==d and os.path.samestat(info,d.lstat()))
            require(not any(os.path.lexists(f/n) for f in (d,d/'.ozagia') for n in ('STOP','PAUSE')))
        require(head(controller)==rev)
        require(sha256(load(packet/'review.patch')).hexdigest()==GATEWAY_PATCH)
        require(sha256(load(packet/'report.json')).hexdigest()==GATEWAY_REPORT)
    check()
    with dependent_owner(controller), tempfile.TemporaryDirectory(dir=scratch) as tmp:
        check()
        raw=load(packet/'review.patch')
        saved=load(packet/'report.json')
        require(sha256(raw).hexdigest()==GATEWAY_PATCH and sha256(saved).hexdigest()==GATEWAY_REPORT)
        expected=parse(saved)
        require(expected['revision']==rev and expected['patch']==GATEWAY_PATCH and expected['integrated'] is False)
        src=Path(tmp)/'src'
        out=Path(tmp)/'out'
        out.mkdir()
        archive=git(controller,'archive',rev,'--','controller','tools/controller_migration',
                    'scripts/gen-controller-openapi.py','docs/openapi-controller.json','capabilities','docs/media-migration')
        require(sha256(archive).hexdigest()=='832a16fd8d37022bc49f397d43d455cc27035c1b1b95258fc90ea1c20743dbff')
        with tarfile.open(fileobj=io.BytesIO(archive)) as arc:
            require(all(m.isfile() or m.isdir() for m in arc))
            arc.extractall(src,filter='data')
        (src/'docs/controller-migration').mkdir()
        schema=git(controller,'show',rev+':'+inv.OPENAPI)
        require(sha256(schema).hexdigest()==inv.SCHEMA)
        (out/'openapi-working-tree.json').write_bytes(schema)
        for name in ('tests/conftest.py','tests/unit/conftest.py',GATEWAY_TEST,CODEC_TEST):
            path=src/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(git(controller,'show',rev+':'+name))
        names=[inv.TABLE,'controller/state.py','controller/stream.py','controller/api.py',GATEWAY_TEST]
        def read(name):
            return txn.read_source(src,name,suffixes=('.py',),max_bytes=1000000,error_cls=ValueError)
        originals={n:read(n) for n in names}
        applied={}
        try:
            for name in names:
                check()
                before=originals[name]
                product=gateway_product(name,before.text,raw.decode())
                txn.write_source(src,before,product,error_cls=ValueError)
                applied[name]=read(name)
                require(applied[name].text==product)
            for tool in inv.TOOLS:
                check()
                require(inv.run(src,out,tool).returncode==0)
            import json
            require(json.loads((out/'ownership-map.json').read_bytes())['summary']==expected['ownership'])
            require(json.loads((out/'callback-graph.json').read_bytes())['gate']==expected['callback'])
            packages=controller/'.venv/lib/python3.13/site-packages'
            cases=list(dict.fromkeys(GATEWAY_TEST+'::'+case.split('[')[0] for case,_,_ in expected['phases']))
            for selection,key,count in [(cases,'phases',9),([CODEC_TEST],'codec',11)]:
                check()
                gateway_phases(hls.execute(src,packages,selection=selection),expected[key],count)
        finally:
            for name in reversed(applied):
                txn.write_source(src,applied[name],originals[name].text,error_cls=ValueError)
            require(all(read(n).raw==originals[n].raw for n in names))
        check()
        return dict(revision=rev,patch=GATEWAY_PATCH,tests=20,restored=names,ownership=expected['ownership'],
                    callback=expected['callback'],integrated=False,publication='awaiting_contributor',**inv.LIMITS)


def gateway_product(name,text,patch):
    import difflib
    import re
    header='--- a/'+name+'\n'
    require(patch.count(header)==1)
    delta=header+patch.split(header,1)[1].split('--- a/',1)[0]
    lines=text.splitlines(True)
    product=[]
    pos=0
    for line in delta.splitlines(True)[2:]:
        if line.startswith('@@ '):
            match=re.fullmatch(r'@@ -(\d+),\d+ \+\d+,\d+ @@\n',line)
            require(match is not None)
            start=int(match[1])-1
            require(pos<=start<=len(lines))
            product.extend(lines[pos:start])
            pos=start
        else:
            require(line[0] in ' +-')
            if line[0]!='+':
                require(pos<len(lines) and line[1:]==lines[pos])
                pos+=1
            if line[0]!='-':
                product.append(line[1:])
    product.extend(lines[pos:])
    require(''.join(difflib.unified_diff(lines,product,'a/'+name,'b/'+name))==delta)
    result=''.join(product)
    compile(result,name,'exec')
    return result


def gateway_follow(controller,packet,output,controls,lock,comparison,pin,provider=None,checkpoint=None):
    """Run once after a completed SDK comparison, keeping controller publication held."""
    from ozagia.core.consumer_intake import parse,load
    from ozagia.core.controller_hls import __file__ as runner
    from ozagia.core.work_generation import Worklist
    from .sdk_events import owner
    from .sdk_self_check import pinned_report
    from .sdk_premerge import capacity_slot
    from .portfolio_replay import compare
    import json

    controller,packet,output,controls,lock,comparison=[Path(p).absolute() for p in
        (controller,packet,output,controls,lock,comparison)]
    dirs=(controller,packet,output,controls,controls.parent,comparison)
    ids={d:d.lstat() for d in dirs}
    require(all(output!=p and output not in p.parents and p not in output.parents for p in
                (controller,packet,controls,comparison)))
    def guard():
        if checkpoint is not None:
            checkpoint()
        for d,info in ids.items():
            require(d.is_dir() and d.resolve(strict=True)==d and os.path.samestat(info,d.lstat()))
            require(not any(os.path.lexists(x/n) for x in (d,d/'.ozagia') for n in ('STOP','PAUSE')))
        require(output.stat().st_uid==os.geteuid() and not output.stat().st_mode&0o077)
    guard()
    with owner(output),capacity_slot(lock,output,controls,True) as info:
        guard()
        raw,stable=pinned_report(comparison/'comparison.json',pin,guard)
        summary=parse(raw)
        require(summary['status']=='matched')
        first,check_first=pinned_report(comparison/'first.json',summary['first_pin'],guard)
        replay,check_replay=pinned_report(comparison/'replay.json',summary['replay_pin'],guard)
        event=parse(first)
        require(all(summary[k]==v for k,v in compare(event,parse(replay)).items()))
        media=event['media']
        require(media['controller']==head(controller) and media['tests']==151
                and media['delivery']['status']==media['edition']['status']=='passed')
        require(event['tracking_comparison']['hosted']['revision']==summary['sdk'])
        inputs=[pin,str(controller),media['controller'],GATEWAY_REPORT,GATEWAY_PATCH,
                digest(Path(runner).read_text()),digest(Path(__file__).read_text())]
        snapshot=digest(inputs)
        def current():
            guard()
            stable()
            check_first()
            check_replay()
            require(os.path.samestat(info,lock.lstat()) and head(controller)==media['controller'])
            from hashlib import sha256
            require(sha256(load(packet/'review.patch')).hexdigest()==GATEWAY_PATCH
                    and sha256(load(packet/'report.json')).hexdigest()==GATEWAY_REPORT)
        current()
        journal=output/'stream-events.jsonl'
        if not journal.exists():
            require(not any(output.iterdir()))
            journal.touch(mode=0o600,exist_ok=False)
        require(journal.resolve(strict=True)==journal and journal.is_file() and journal.stat().st_nlink==1)
        def allocate(tasks,done):
            current()
            require(len(tasks)<=1)
            row=dict(snapshot=snapshot,selected=[t['id'] for t in tasks],dispatch_authorized=False,
                     next_ms=None,deferred={})
            if tasks:
                with journal.open('a') as stream:
                    print(json.dumps(row),file=stream)
                    stream.flush()
                    os.fsync(stream.fileno())
            return row
        work=Worklist(output,snapshot,allocate,require_journal=True,check_owner=current)
        parent=work.add('ozma-media','verified-sdk-media',[pin],lambda:dict(
            sdk=summary['sdk'],media=media['record'],tests=media['tests'],controller=media['controller']))
        if parent not in work.results:
            work.execute()
        require(parent in work.results and work.results[parent]['sdk']==summary['sdk'])
        extra={}
        if provider:
            from . import sdk_os
            try:
                current()
                extra['provider']=sdk_os.provider_follow(work,parent,event,summary,*provider,current)
            except (OSError,ValueError,subprocess.SubprocessError):
                extra['provider']=dict(status='held',reason='native provider unavailable',host_lease=None)
        key=_selection(work,'ozma-controller','gateway-rehearsal',inputs,
                       lambda:gateway(controller,packet,output,current),parent,current)
        reused=key in work.results
        if not reused:
            work.execute()
        current()
        require(key in work.results)
        result=work.results[key]
        require(result['patch']==GATEWAY_PATCH and result['tests']==20 and result['integrated'] is False
                and result['ownership']['paths_with_one_owner']==963 and result['callback']['pass'] is True
                and result['publication']=='awaiting_contributor' and not result['dispatch_authorized'])
        return dict(result,status='passed',record=key,reused=reused,parent=parent,sdk=summary['sdk'],**extra)


if __name__=='__main__':
    import argparse
    import json
    parser=argparse.ArgumentParser(description=gateway_follow.__doc__)
    for field in ('controller','packet','output','controls','lock','comparison','pin'):
        parser.add_argument(field)
    parser.add_argument('--provider',nargs=2,metavar=('OS','SDK'))
    require(sys.flags.isolated and sys.flags.dont_write_bytecode)
    print(json.dumps(gateway_follow(**vars(parser.parse_args())),sort_keys=True))
