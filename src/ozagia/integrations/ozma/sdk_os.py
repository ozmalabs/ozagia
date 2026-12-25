"""Optional offline OS lease verification after SDK role checks."""

import io
import os
from pathlib import Path
import re
import tarfile
import tempfile

from ozagia.core import os_lease_review as leases
from ozagia.core.work_generation import digest
from .local_authority import require

ARCHIVES = {
    "68034c111e5843742560b9117e94358696d63408": "3a1fa629d2c8238f3171d6f35166eadb7d27cbd2e8ea836f959e9593bc5206cd",
    "0d879871937b4de7c5b9df5a6954941da327e02b": "20e2014468fbfe6e2fdce872e2d74c30d1990e8548b7669b35b1504c47ca3429",
    "1da5b9ded9f70c75550bde097b1197d097ee3444": "45742d94209784e16d2096a6a6e391b79c6725a2ec55d8a266e1327cfb2df12d",
    "110e4f1b938ee2f9d9baaf0c1a6a77eeec9fef0f": "622cd31beccc9caee415a9ee9020e5ec362498e9c8f9ea8130f19f853ed8244e",
    "abce6d2217cf005fbf791e352fbb00de29210483": "c3a2cda145e4fd21fd68a3d4379a43bd0b42521aa3abdf8948a1577acd26dc48",
}
TESTS = [
    *leases.TESTS,
    "local_lease_coordinator::tests::successful_native_style_drain_persists_sampled_reclamation_without_extra_capacity",
    "local_lease_coordinator::tests::native_process_adapter_rejects_best_effort_mode_before_start",
]


HANDOFF_REVISION = '68034c111e5843742560b9117e94358696d63408'
HANDOFF_TESTS = [
    'capability_lease_handoff::tests::handoff_crash_cuts_never_grant_before_fence_and_drain',
    'capability_lease_handoff::tests::sdk_epoch_and_resource_fencing_epoch_are_independent',
    'capability_lease_handoff::tests::recovery_requires_both_dispatch_and_resource_lease_journals',
    'resource_graph_lease::tests::renewal_receipts_must_bind_an_existing_lease_and_valid_cas_epoch',
]

def failure_summary(proc, *, handoff=False):
    """Keep counts and reviewed test names only. Cargo output can include local paths."""
    text = proc.stdout.decode(errors='replace')
    expected = set(TESTS + HANDOFF_TESTS if handoff else TESTS)
    names = re.findall(r'^test (\S+) \.\.\. ok$', text, re.M)
    failed = set(re.findall(r'^test (\S+) \.\.\. FAILED$', text, re.M))
    return dict(exit_code=proc.returncode, output_sha256=leases.sha256(proc.stdout).hexdigest(),
                passed_count=len(names), missing=sorted(expected.difference(names)),
                failed=sorted(expected.intersection(failed)), unexpected_count=len(set(names) - expected),
                duplicates=len(names) - len(set(names)))


def completed(proc, *, handoff=False):
    text = proc.stdout.decode()
    expected = TESTS + HANDOFF_TESTS if handoff else TESTS
    count, filtered = (18, 822) if handoff else (14, 826)
    names = re.findall(r"^test (\S+) \.\.\. ok$", text, re.M)
    require(
        proc.returncode == 0
        and sorted(names) == sorted(expected)
        and re.findall(r"^running (\d+) tests?$", text, re.M) == [str(count)]
        and re.findall(r"^test result: (.*?); finished in ", text, re.M)
        == [f"ok. {count} passed; 0 failed; 0 ignored; 0 measured; {filtered} filtered out"]
    )
    return sorted(names)


def follow(work, parent, revision, current, checkout, *, expected=None):
    root = Path(checkout).resolve(strict=True)
    git = leases.delivery.original

    def head():
        return git(root, "rev-parse", "--verify", "HEAD").decode().strip()

    tip = head()
    require(expected is None or tip == expected)

    def guard():
        require(
            not any(
                os.path.lexists(d / n) for d in (root, root / ".ozagia") for n in ("STOP", "PAUSE")
            )
            and head() == tip
            and current() == revision
        )

    if tip not in ARCHIVES:
        return dict(status="held", revision=tip, reason="unreviewed OS revision")

    def run():
        guard()
        raw = git(root, "archive", tip, "--", *leases.PATHS)
        require(leases.sha256(raw).hexdigest() == ARCHIVES[tip])
        with tempfile.TemporaryDirectory(dir=work.state) as scratch:
            tmp = Path(scratch)
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                require(all(m.isfile() or m.isdir() for m in archive))
                archive.extractall(tmp / "src", filter="data")
            guard()
            handoff = tip == HANDOFF_REVISION
            if handoff:
                proc = leases.execute(tmp, selectors=TESTS + HANDOFF_TESTS, scratch_cwd=True)
            else:
                proc = leases.execute(tmp, selectors=TESTS)
            guard()
            try:
                passed = completed(proc, handoff=True) if handoff else completed(proc)
            except (PermissionError, UnicodeDecodeError):
                diagnostic = failure_summary(proc, handoff=handoff)
                guard()
                return dict(status='held', reason='OS test inventory incomplete', revision=tip,
                            sdk_revision=revision, archive=ARCHIVES[tip], diagnostic=diagnostic,
                            host_lease=None, acceptance=None, dispatch_authorized=False, live_handover=False)
        guard()
        return dict(
            status="passed",
            revision=tip,
            sdk_revision=revision,
            archive=ARCHIVES[tip],
            tests=passed,
            host_lease=None,
            acceptance=None,
            dispatch_authorized=False,
            live_handover=False,
        )

    guard()
    inputs = [
        str(root),
        tip,
        ARCHIVES[tip],
        digest(Path(__file__).read_text()),
        digest(Path(leases.__file__).read_text()),
    ]

    def select_job(values):
        return work.add("ozmaos", "sdk-os-lease-check", values, run, heavy=True, parents=[parent])

    key = select_job(inputs)
    interrupted = []
    if work.records[key]["status"] == "interrupted":
        guard()
        interrupted.append(key)
        key = select_job([*inputs, "scratch-retry-once", key])
    executed = work.execute()
    guard()
    result = work.results.get(
        key, dict(status="held", revision=tip, reason=work.records[key]["status"])
    )
    require(result["revision"] == tip)
    return dict(result, record=key, reused=not executed, interrupted=interrupted)


PROVIDER_SDK='c7c514af70a17c8a1e96d73f945abc1022a2d6ee'
PROVIDER_ARCHIVE='b8d0694e1f2422331f9d23c328f53ebbca50ccd1abe72b20d3ca5b51598e731f'


CURSOR_TREE='d222ec1260fdc9ff99bd140363ac1734b712faf9'
CURSOR_ARCHIVE='0a2942ad57e3a22f7b1bab82c3d4a49c6f1db8046a14ce341701f3763cdc4edf'


def provider_archive(sdk,revision):
    if revision==PROVIDER_SDK:
        return PROVIDER_ARCHIVE
    require(re.fullmatch('[a-f0-9]{40}',revision))
    git=leases.delivery.original
    row=git(sdk,'show','-s','--format=%H %P %T',revision).decode().split()
    from . import stream_ci, span_revision, scene_revision
    if revision==scene_revision.TIP:
        return scene_revision.verify(git,sdk,row)
    if revision==span_revision.MERGED:
        return span_revision.verify(git,sdk,row)
    if row in ([stream_ci.MERGED, stream_ci.BASE, stream_ci.TREE],
               [stream_ci.QUERY_MERGED, stream_ci.MERGED, stream_ci.QUERY_TREE],
               [stream_ci.JSON_MERGED, stream_ci.QUERY_MERGED, stream_ci.JSON_TREE]):
        require(revision == row[0] and git(sdk,'diff','--no-renames','--name-only','-z',row[1],revision)==
                b'typescript/src/web-service.ts\0typescript/test/web-service.test.ts\0')
        return CURSOR_ARCHIVE
    if row in ([revision,'1052cb7241d7934eb8a0612f1c85417f9ffd4aac','babe157d2958a1555ec1cec58bd30b0c57b5ee73'],
               ['1b2a03ff7bb1cbb579761e2cf21c21a42157cf26','c0c8636cd927a49347de0bc691f25a369d14a201',
                'a76a4ac44c07f49d8744c309706c71b333cb05b5']):
        require(row[0] == revision)
        require(git(sdk,'diff','--no-renames','--name-only','-z',row[1],revision)==
                b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/ozagia.rs\0')
        return CURSOR_ARCHIVE
    if row == [revision,'cd8ac6cdf83321c35fdd50e0b4814a4b1fc162cb','5c10fa3d7f38001853c041c062e4e96e55074894']:
        require(git(sdk,'diff','--no-renames','--name-only','-z',row[1],revision)==
                b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/hosts.rs\0')
        return CURSOR_ARCHIVE
    if row == [revision,'7397bc64bef9321492d5c49f4bfadf282f29450d','950e79acc57d979088fa4bf911345a8444faf472']:
        from .sdk_history_check import change_paths
        require(git(sdk,'diff','--no-renames','--name-only','-z',row[1],revision)==change_paths(*row[1:]))
        return CURSOR_ARCHIVE
    require(row==[revision,PROVIDER_SDK,CURSOR_TREE])
    require(git(sdk,'diff','--no-renames','--name-only','-z',PROVIDER_SDK,revision)==
            b'conformance/suites/core/test_storage_supplement.py\0')
    return CURSOR_ARCHIVE


def provider_check(checkout,sdk,revision,scratch,guard):
    from .sdk_events import dependent_owner
    guard()
    expected_sdk=provider_archive(sdk,revision)
    git=leases.delivery.original
    with dependent_owner(checkout) as check,dependent_owner(sdk) as check_sdk:
        def current():
            check(guard)
            check_sdk(guard)
            require(git(checkout,'rev-parse','HEAD').decode().strip()==HANDOFF_REVISION)
            require(git(sdk,'rev-parse','HEAD').decode().strip()==revision)
        current()
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            tmp=Path(folder)
            for root,ref,paths,expected,dest in [
                (checkout,HANDOFF_REVISION,leases.PATHS,ARCHIVES[HANDOFF_REVISION],'src'),
                (sdk,revision,['rust/Cargo.toml','rust/crates/ozmapack-boot','python/ozma_sdk'],expected_sdk,'sdk')]:
                current()
                if dest=='sdk' and revision!=PROVIDER_SDK:
                    raw=git(root,'archive','--mtime=2000-01-01T00:00:00Z',ref+'^{tree}','--',*paths)
                else:
                    raw=git(root,'archive',ref,'--',*paths)
                require(leases.sha256(raw).hexdigest()==expected)
                with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                    require(all(m.isfile() or m.isdir() for m in archive))
                    archive.extractall(tmp/dest,filter='data')
            current()
            result=leases.execute(tmp,provider=True)
            current()
            return result


PROVIDER_TESTS=['tests::rejects_untrusted_or_unreadable_header','session_bound_range']


def provider_result(proc,revision=PROVIDER_SDK):
    from . import span_revision, scene_revision
    text=proc.stdout.decode()
    require(proc.returncode==0 and re.findall(r'^test (\S+) \.\.\. ok$',text,re.M)==PROVIDER_TESTS)
    require(re.findall(r'^running (\d+) tests?$',text,re.M)==['1','1'])
    require(re.findall(r'^test result: (.*?); finished in ',text,re.M)==[
        'ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out']*2)
    return dict(status='passed',tests=PROVIDER_TESTS,revision=HANDOFF_REVISION,sdk_revision=revision,
                sdk_archive=scene_revision.ARCHIVE if revision==scene_revision.TIP else span_revision.ARCHIVE if revision==span_revision.MERGED else (
                    PROVIDER_ARCHIVE if revision==PROVIDER_SDK else CURSOR_ARCHIVE),os_archive=ARCHIVES[HANDOFF_REVISION],host_lease=None,
                approval=None,acceptance=None,dispatch_authorized=False,live_handover=False)


def provider_follow(work,parent,event,summary,checkout,sdk,guard):
    checkout,sdk=Path(checkout).absolute(),Path(sdk).absolute()
    revision=summary['sdk']
    require(event['ozmaos']['revision']==HANDOFF_REVISION
            and event['os_ci']['verified'] is True and event['os_ci']['event']=='push'
            and event['tracking_comparison']['integration']['revision']==revision)
    def current():
        guard()
        for path,ref in [(checkout,HANDOFF_REVISION),(sdk,revision)]:
            require(path.resolve(strict=True)==path)
            require(not any(os.path.lexists(d/n) for d in (path,path/'.ozagia') for n in ('STOP','PAUSE')))
            require(leases.delivery.original(path,'rev-parse','HEAD').decode().strip()==ref)
    def run():
        current()
        result=provider_result(provider_check(checkout,sdk,revision,work.state,current),revision)
        current()
        return result
    current()
    inputs=[str(checkout),str(sdk),revision,HANDOFF_REVISION,provider_archive(sdk,revision),ARCHIVES[HANDOFF_REVISION],
            digest(Path(__file__).read_text()),digest(Path(leases.__file__).read_text())]
    key=work.add('ozmaos','sdk-native-provider',inputs,run,heavy=True,parents=[parent])
    reused=key in work.results
    if not reused:
        work.execute()
    current()
    require(key in work.results)
    row=work.results[key]
    require(row['sdk_archive']==provider_archive(sdk,revision))
    require(row['tests']==PROVIDER_TESTS and row['sdk_revision']==revision and row['revision']==HANDOFF_REVISION
            and row['host_lease'] is None and row['status']=='passed')
    return dict(row,record=key,reused=reused)



def missing_inventory(row,revision):
    """Permit one disposable rerun only when no selected case reported an outcome."""
    require(row['status']=='held' and row['reason']=='OS test inventory incomplete'
            and row['revision']==HANDOFF_REVISION and row['sdk_revision']==revision
            and row['archive']==ARCHIVES[HANDOFF_REVISION] and row['host_lease'] is None
            and row['acceptance'] is None and row['dispatch_authorized'] is False
            and row['live_handover'] is False)
    diagnostic=row['diagnostic']
    require(diagnostic['exit_code']==101 and diagnostic['passed_count']==diagnostic['unexpected_count']==0
            and diagnostic['duplicates']==0 and diagnostic['failed']==[]
            and diagnostic['missing']==sorted(TESTS+HANDOFF_TESTS)
            and re.fullmatch('[0-9a-f]{64}',diagnostic['output_sha256']))


def recover_inventory(checkout,sdk,folder,controls,report,pin,lock,coordinates,*,checkpoint=None):
    """Reconcile a separately journaled OS test attempt without entering the SDK writer."""
    import json
    from ozagia.core.bootstrap_review import read_record
    from ozagia.core.consumer_intake import load,parse
    from ozagia.core.work_generation import StartHistory,prior_selections,Worklist
    from .sdk_events import dependent_owner,owner
    from .sdk_premerge import capacity_slot
    from .os_ci import hosted
    from .portfolio_handoff import retain

    checkout,sdk,folder,controls,report,lock=[Path(p).absolute() for p in
        (checkout,sdk,folder,controls,report,lock)]
    require(re.fullmatch('[0-9a-f]{64}',pin) and folder.name.startswith('generated-'))
    snapshot=folder.name.removeprefix('generated-')
    require(re.fullmatch('[0-9a-f]{64}',snapshot) and folder.is_relative_to(sdk/'.ozagia/sdk-events'))
    from .sdk_self_check import pinned_report
    def active():
        if checkpoint is not None:
            checkpoint()
        require(not any(os.path.lexists(d/n) for d in (controls,controls.parent,report.parent) for n in ('STOP','PAUSE')))
    raw,stable=pinned_report(report,pin,active)
    data=parse(raw)
    require(data['integration']=='matched' and data['local_tests']['status']=='matched'
            and data['overview_transfer']['vacant'] is True)
    checks=data['dependents']['checks']
    row=checks['ozmaos']
    key=row['record']
    revision=checks['revision']
    require(row['interrupted']==[] and checks['sdk_integration']['status']=='matched')
    missing_inventory(row,revision)
    state=folder.parent
    require(state.parent==sdk/'.ozagia/sdk-events' and state.name==digest(str(sdk)))
    require(snapshot==digest([str(sdk),revision,checks['files']]))
    require(set(c[1] for c in coordinates)==set(checks['os_runs']) and len(coordinates)==len(checks['os_runs']))
    dirs=(folder,state,controls,controls.parent,report.parent,checkout,sdk,sdk.parent)
    ids={d:d.lstat() for d in dirs}
    def guard():
        for d,identity in ids.items():
            require(d.resolve(strict=True)==d and os.path.samestat(identity,d.lstat()))
            require(not any(os.path.lexists(x/n) for x in (d,d/'.ozagia') for n in ('STOP','PAUSE')))
        stable()
        require(leases.delivery.original(sdk,'rev-parse','HEAD').decode().strip()==revision)
        require(leases.delivery.original(checkout,'rev-parse','HEAD').decode().strip()==HANDOFF_REVISION)
    guard()
    with capacity_slot(lock,sdk,controls,True) as capacity,owner(sdk),dependent_owner(checkout):
        guard()
        history=StartHistory(state,snapshot,readonly=True)
        def verify():
            guard()
            require(os.path.samestat(lock.lstat(),capacity))
            parent=checks['record']
            prior=prior_selections(state,snapshot)
            for k in (parent,key):
                item=read_record(folder,k,snapshot)
                require(prior[k]==1 and history.check(k,item,readonly=True)==item)
                if k==parent:
                    parent_digest=item['digest']
            require(item['scope']['parents']=={parent:parent_digest} and item['scope']['project']=='ozmaos'
                    and item['scope']['kind']=='sdk-os-lease-check'
                    and item['result']=={k:v for k,v in row.items() if k not in ('record','reused','interrupted')})
        verify()
        output=sdk.parent/('os-recovery-'+key)
        if not os.path.lexists(output):
            output.mkdir(mode=0o700)
            retain(output,'source.json',json.dumps(dict(pin=pin,record=key)).encode(),verify)
            (output/'stream-events.jsonl').touch(mode=0o600,exist_ok=False)
        require(output.resolve(strict=True)==output and not output.stat().st_mode&0o077
                and output.stat().st_uid==os.geteuid())
        ids[output]=output.lstat()
        journal=output/'stream-events.jsonl'
        def current():
            verify()
            require(parse(load(output/'source.json'))==dict(pin=pin,record=key))
            require(journal.resolve(strict=True)==journal and journal.is_file() and journal.stat().st_nlink==1)
            return revision
        current()
        recovery=digest([key,pin])
        def allocate(tasks,done):
            current()
            require(len(tasks)<=1)
            selection=dict(snapshot=recovery,selected=[t['id'] for t in tasks],dispatch_authorized=False,
                           next_ms=None,deferred={})
            if tasks:
                require(sum(prior_selections(output,recovery).values())<2)
                with journal.open('a') as stream:
                    print(json.dumps(selection),file=stream)
                    stream.flush()
                    os.fsync(stream.fileno())
            return selection
        work=Worklist(output,recovery,allocate,require_journal=True,check_owner=current)
        parent=work.add('ozmaos','held-native-inventory',[pin,key],lambda:dict(record=key,diagnostic=row['diagnostic']))
        if parent not in work.results:
            work.execute()
        require(parent in work.results)
        selections=prior_selections(output,recovery)
        require(selections[parent]==1 and sum(selections.values())<=2)
        if len(selections)==2:
            replacement,=set(selections)-{parent}
            saved=read_record(work.folder,replacement,recovery)
            require(work.history.check(replacement,saved,readonly=True)==saved)
            require(saved['scope']['kind']=='sdk-os-lease-check' and saved['scope']['project']=='ozmaos'
                    and saved['scope']['parents']=={parent:digest(work.results[parent])})
            local=dict(saved['result'],record=replacement,reused=True,interrupted=[])
        else:
            local=follow(work,parent,revision,current,checkout,expected=HANDOFF_REVISION)
        require(local['status']=='passed' and local['tests']==sorted(TESTS+HANDOFF_TESTS))
        current()
        runs={}
        for coords in coordinates:
            require(coords[1] not in runs)
            runs[coords[1]]=hosted(HANDOFF_REVISION,coords,current)
        current()
        return dict(original=key,source=pin,merge=data['merge'],local=local,runs=runs,
                    approval=None,acceptance=None,dispatch_authorized=False,live_handover=False)



def reconcile_inventory(merged,receipt):
    """Keep the original hold visible while replacing only the verified OS checks."""
    dependent=merged['dependents']
    checks=dependent['checks']
    prior=checks['ozmaos']
    missing_inventory(prior,checks['revision'])
    require(merged['integration']=='matched' and merged['merge']==receipt['merge']==dependent['merge']
            and prior['record']==receipt['original'] and receipt['dispatch_authorized'] is False
            and receipt['approval'] is None and receipt['acceptance'] is None)
    local=receipt['local']
    require(local['record']!=prior['record'] and local['status']=='passed'
            and local['revision']==prior['revision'] and local['sdk_revision']==checks['revision']
            and local['archive']==prior['archive'] and local['host_lease'] is None
            and local['tests']==sorted(TESTS+HANDOFF_TESTS) and not local['interrupted']
            and local['dispatch_authorized'] is False and local['acceptance'] is None
            and local.get('approval') is None and local['live_handover'] is False)
    holds=dict(dependent['holds'])
    require(holds.pop('ozmaos')['status']=='held')
    runs=dict(checks['os_runs'])
    require(set(receipt['runs'])==set(runs) and set(runs)<= {'push','pull_request'})
    for kind,row in receipt['runs'].items():
        require(row['revision']==HANDOFF_REVISION and row['event']==kind
                and row['dispatch_authorized'] is False and row['approval'] is None
                and row['acceptance'] is None and type(row['verified']) is bool)
        require(runs[kind]['status']=='held' and holds['os_'+kind]['status']=='held')
        if row['verified']:
            require(not row['held_jobs'])
            del holds['os_'+kind]
        runs[kind]=dict(row,status='passed' if row['verified'] else 'held')
    return dict(merged,dependents=dict(dependent,status='held' if holds else 'passed',holds=holds,
                checks=dict(checks,ozmaos=local,os_runs=runs),os_recovery=dict(
                    source=receipt['source'],original=prior,replacement=local['record'])))


def resume_inventory(merged,targets,coordinates,controls,lock,checkpoint):
    """Retain a failed observation before any disposable replacement is admitted."""
    import json
    import subprocess
    from .portfolio_handoff import retain
    from .sdk_self_check import pinned_report
    from .merge_dependents import pinned
    from ozagia.core.consumer_intake import parse,load

    try:
        sdk,check_sdk=pinned(targets[0])
        checkout,check_os=pinned(targets[2])
        checks=merged['dependents']['checks']
        prior=checks['ozmaos']
        missing_inventory(prior,checks['revision'])
        require(merged['integration']=='matched' and merged['local_tests']['status']=='matched'
                and merged['overview_transfer']['vacant'] is True and not prior['interrupted']
                and checks['sdk_integration']['status']=='matched')
        require(targets[0][1]==checks['revision'] and targets[2][1]==HANDOFF_REVISION)
        base=sdk.parent
        identity=base.lstat()
        def guard():
            checkpoint()
            check_sdk()
            check_os()
            require(base.resolve(strict=True)==base and os.path.samestat(base.lstat(),identity)
                    and base.stat().st_uid==os.geteuid() and not base.stat().st_mode&0o077)
            require(not any(os.path.lexists(base/n) for n in ('STOP','PAUSE')))
        guard()
        key=prior['record']
        require(re.fullmatch('[0-9a-f]{64}',key))
        snapshot=digest([str(sdk),checks['revision'],checks['files']])
        folder=sdk/'.ozagia/sdk-events'/digest(str(sdk))/('generated-'+snapshot)
        source=base/('held-os-'+key+'.json')
        if not os.path.lexists(source):
            pin=retain(base,source.name,json.dumps(merged,sort_keys=True).encode(),guard)
        else:
            record=base/('os-recovery-'+key)/'source.json'
            require(record.resolve(strict=True)==record)
            pin=parse(load(record))['pin']
        guard()
        raw,stable=pinned_report(source,pin,guard)
        saved=parse(raw)
        previous=saved['dependents']['checks']
        require(saved['merge']==merged['merge'] and saved['tree']==merged['tree']
                and previous['record']==checks['record'] and previous['sdk_integration']==checks['sdk_integration']
                and dict(previous['ozmaos'],reused=prior['reused'])==prior)
        stable()
        receipt=recover_inventory(checkout,sdk,folder,controls,source,pin,lock,coordinates,checkpoint=guard)
        stable()
        return reconcile_inventory(merged,receipt)
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        checkpoint()
        return dict(merged,os_recovery_hold=type(exc).__name__)


if __name__=='__main__':
    import argparse
    import json
    import sys
    from .sdk_self_check import pinned_report
    from ozagia.core.consumer_intake import parse
    parser=argparse.ArgumentParser(description=recover_inventory.__doc__)
    for name in ('checkout','sdk','folder','controls','report','pin','lock'):
        parser.add_argument(name)
    parser.add_argument('--os-ci',action='append',nargs=4,default=[],dest='coordinates')
    args=parser.parse_args()
    require(sys.flags.isolated and sys.flags.dont_write_bytecode)
    def active():
        require(not any(os.path.lexists(Path(d)/n) for d in (args.checkout,args.sdk,args.controls)
                        for n in ('STOP','PAUSE')))
    raw,stable=pinned_report(Path(args.report),args.pin,active)
    recovery=recover_inventory(**vars(args))
    stable()
    print(json.dumps(reconcile_inventory(parse(raw),recovery),sort_keys=True))
