"""Reconcile one supervised merge on a coordinator's tracking-ref update."""

import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
from pathlib import Path
import select
import subprocess

from ozagia.core.media_delivery import git
from .supervised_ci import digest, hosted, load, parse, require

REF = "refs/remotes/origin/dev/supervised-execution"


def staged_tests(root,request,stage,proof,plan,pin,guard,*,maintenance=False):
    """Resolve the reviewed staged test pin without executing the staging checkout."""
    import re
    from hashlib import sha256
    from . import merge_tests
    from .sdk_self_check import pinned_report
    from ozagia.core.consumer_intake import stamp
    from ozagia.core.migration_delivery import original
    require(re.fullmatch('[a-f0-9]{64}',pin) and re.fullmatch('[a-f0-9]{64}',proof['report_sha256']))
    folder=root/'suite'
    require(request['stage_suite']==str(folder) and request['stage_review']==str(root/'stage'))
    source=Path(request['source'])
    revision=request['revision']
    require(re.fullmatch('[a-f0-9]{40}',revision) and revision==stage['base'])
    require(source.resolve(strict=True)==source and source.is_dir())
    guard()
    profile=original(source,'show',revision+':src/ozagia/integrations/ozma/merge_tests.py')
    key=digest([stage,proof['report_sha256'],sha256(profile).hexdigest()])
    marker=folder/(key+'.stage.json')
    report=folder/(pin+'-tests.json')
    started=folder/'started'
    identity=folder.lstat()
    stamps={p:stamp(p) for p in (marker,started,report)}
    def stable():
        guard()
        now=folder.lstat()
        require(os.path.samestat(identity,now) and folder.resolve(strict=True)==folder and folder.is_dir()
                and now.st_uid==os.geteuid() and not now.st_mode&0o077)
        require(not any(os.path.lexists(d/n) for d in (folder,source,source/'.ozagia') for n in ('STOP','PAUSE')))
        require(set(folder.iterdir())==set(stamps) and all(stamp(p)==info for p,info in stamps.items()))
    stable()
    require(load(started)==key.encode())
    expected=dict(status='matched',revision=plan['revision'],base=plan['base_revision'],tree=stage['tree'],
                  before=proof['report_sha256'],after=pin,inventory=stage['inventory'],passed=stage['tests'],
                  approval=None,acceptance=None,independent_review=False,dispatch_authorized=False)
    require(digest(parse(load(marker)))==digest(expected))
    require(proof['report_file']==proof['report_sha256']+'-tests.json')
    bundle = root / ('bundle' if maintenance else 'work/bundle')
    raw,check=pinned_report(bundle/proof['report_file'],proof['report_sha256'],stable)
    output,recheck=pinned_report(report,pin,check)
    before,after=[json.loads(data,object_pairs_hook=merge_tests.unique) for data in (raw,output)]
    inventories=[merge_tests.inventory(row,plan['base_revision'],plan['revision']) for row in (before,after)]
    require(inventories[0]==inventories[1] and inventories[0]['inventory']==stage['inventory']
            and inventories[0]['total']==stage['tests']
            and before['selection']['changed_files']==after['selection']['changed_files'])
    recheck()
    return (report,pin),recheck


def portfolio_inputs(reservation,operation,request_pin,completed_pin,plan,controls,lock,*,stage_pin=None):
    """Resolve a readback from an independently pinned, completed comparison only."""
    import re
    from hashlib import sha256
    from .sdk_self_check import pinned_report
    from ozagia.core.consumer_intake import stamp
    require(all(re.fullmatch('[a-f0-9]{64}',k) for k in (operation,request_pin,completed_pin)))
    root=Path(reservation).absolute()
    work=root/'work'
    ledger=root/'operations'
    output=work/'results'
    dirs=(root,work,output,ledger,root/'native',work/'bundle',root/'stage',root/'stage/ozagia',root/'stage/ozagia/.git',Path(controls).absolute())
    identities={p:p.lstat() for p in dirs}
    files={}
    def guard():
        for p,info in identities.items():
            require(p.resolve(strict=True)==p and p.is_dir() and os.path.samestat(info,p.lstat())
                    and not any(os.path.lexists(p/n) for n in ('STOP','PAUSE')))
        require(all(stamp(path)==prior for path,prior in files.items()))
    def read(path):
        guard()
        files[path]=stamp(path)
        raw=load(path)
        guard()
        return raw
    raw=read(ledger/(operation+'.request.json'))
    require(sha256(raw).hexdigest()==request_pin)
    request=parse(raw)
    saved=parse(read(ledger/(operation+'.completed.json')))
    require(saved['operation']==operation and saved['request']==request_pin and saved['completed']==completed_pin)
    require(operation==digest(dict(runtime=request['on_publication'],history=request['reviewed_history'][2],
                                   revision=request['revision'],base=request['base'],state=request['state'],
                                   os_ci=request['os_ci'])))
    require(request['state']==str(Path(controls).absolute()) and request['lock']==str(Path(lock).absolute())
            and request['operation_dir']==str(ledger) and request['review']==str(work)
            and request['output']==str(output) and request['bundle']==str(work/'bundle')
            and request['stage_review']==str(root/'stage') and not request['prepare_next']
            and request['base']==plan['base_revision'] and request['native_follow'][1]==str(root/'native'))
    summary,stable=pinned_report(output/'comparison.json',completed_pin,guard)
    summary=parse(summary)
    require(summary['status']=='matched' and summary['overview']==plan['revision'] and summary['sdk'])
    first,check=pinned_report(output/'first.json',summary['first_pin'],stable)
    event=parse(first)
    proof=event['overview_integration']
    stage=parse(read(root/'stage/ozagia/.git/ozagia-stage.json'))
    require(stage['head']==proof['revision']==plan['revision'] and stage['tree']==proof['tree']
            and stage['report']==summary['first_pin'] and stage['ledger']==summary['overview_ledger']
            and stage['base']==request['revision']==event['ozagia']['revision']
            and stage['inventory']==proof['inventory'] and stage['tests']==proof['tests'])
    require(event['revision']==event['prepared']['base'] and event['prepared']['candidate']==summary['candidate']
            and event['tracking_comparison']['hosted']['revision']==summary['sdk']
            and event['tracking_comparison']['hosted']['review_digest']==saved['review'])
    manifest=Path(request['reviewed_history'][1])
    require(saved['plan']==str(manifest.parent/('sdk-'+summary['sdk'][:8]+'-review.json')))
    require(digest(parse(read(Path(saved['plan']))))==saved['review'])
    require(request['os_ci'][1:]==['push',str(event['os_ci']['run']),str(event['os_ci']['attempt'])]
            and event['os_ci']['verified'] is True)
    check()
    extra={}
    if stage_pin is not None:
        extra['verify_tests'],check=staged_tests(root,request,stage,proof,plan,stage_pin,check)
    return dict(**extra,overview_evidence=(request['source'],work/'bundle',output/'first.json',summary['first_pin']),
                native_records=(completed_pin,root/'native',request['native_follow'][2]),
                media_patch=request.get('media_patch'),sdk_integration=summary['sdk'],
                sdk_hosted=(controls,saved['plan'],saved['review']),sdk_history=request['reviewed_history'],
                dependent_media=(request['controller'],event['media']['controller']),
                dependent_ozmaos=(request['os'],event['ozmaos']['revision']),
                sdk_base=event['revision'],os_push=request['os_ci']),check


def observe(
    root,
    path,
    pin,
    merged,
    lock,
    controls,
    *,
    on_capture=None,
    tests=None,
    save_tests=False,
    replay_tests=None,
    wait_capacity=False,
    dependents=None,
    prepare_storage=False,
    sdk_integration=None,
    sdk_hosted=None,
    sdk_history=None,
    os_runs=(),
    recover_os=False,
    native_records=None,
    media_patch=None,
    wait_publication=False,
    route_manifest=None,
    native_fixtures=None,
    merge_notice=None,
    overview_evidence=None,
    merge_response=False,
    retain_capture=False,
    portfolio_guard=None,
    suite_dir=None,
    extra_controls=(),
):
    require(suite_dir is None or (tests and not save_tests and replay_tests is None))
    require(native_fixtures is None or (tests is not None and replay_tests is None and len(native_fixtures)==4))
    require(route_manifest is None or (tests is not None and replay_tests is None))
    require(
        not (save_tests and replay_tests is not None)
        and (tests is not None or not save_tests and replay_tests is None)
    )
    root, path = Path(root).absolute(), Path(path).absolute()
    repo = root / ".git"
    require(
        root.resolve(strict=True) == root and repo.resolve(strict=True) == repo and repo.is_dir()
    )
    plan = parse(load(path) or b"")
    require(digest(plan) == pin and plan["base_branch"] == "dev/supervised-execution")
    require(
        git(root, "config", "--local", "--get", "remote.origin.url").strip()
        == b"https://github.com/ozmalabs/ozagia.git"
    )
    # A fresh clone may have only packed-refs. Watch the closest existing
    # ancestor until Git creates the loose tracking directory.
    def watch_parent():
        folder = (repo / REF).parent
        while folder != repo and not os.path.lexists(folder):
            folder = folder.parent
        require(folder.resolve(strict=True) == folder and folder.is_dir())
        return folder

    parent = watch_parent()
    require(parent.resolve(strict=True) == parent and parent.is_dir())
    controls = Path(controls).absolute()
    require(controls.resolve(strict=True) == controls and controls.is_dir())
    dirs = {root, repo, parent, path.parent, Path.cwd(), controls}
    for directory in extra_controls:
        directory = Path(directory).absolute()
        require(directory.resolve(strict=True) == directory and directory.is_dir())
        dirs.add(directory)
    if merge_response:
        require(merge_notice is None)
        # Keep the dedicated observer's control directory in scope even
        # when the response lives beside the plan in a separate directory.
        dirs.add(root.parent)
        merge_notice = path.parent / (pin + '-merge.json')
    if merge_notice is not None:
        from .merge_notice import notified, import_merge
        merge_notice = Path(merge_notice).absolute()
        require(merge_notice.parent.resolve(strict=True) == merge_notice.parent)
        dirs.add(merge_notice.parent)
    config = (repo / "config").stat()
    lock_info = Path(lock).stat()
    states = {root / ".ozagia", Path.cwd() / ".ozagia"}
    dirs.update(directory for directory in states if directory.is_dir())
    identities = {d: d.stat() for d in dirs}

    def guard():
        if portfolio_guard is not None:
            portfolio_guard()
        require(os.path.samestat(config, (repo / "config").stat()))
        require(os.path.samestat(lock_info, Path(lock).stat()))
        require(all(d.is_dir() == (d in dirs) for d in states))
        require(all(os.path.samestat(d.stat(), info) for d, info in identities.items()))
        require(
            not any(
                os.path.lexists(d / n)
                for d in (*dirs, root / ".ozagia", Path.cwd() / ".ozagia")
                for n in ("STOP", "PAUSE")
            )
        )
        require(digest(parse(load(path) or b"")) == pin)

    def tip():
        guard()
        watch_parent()
        return git(root, "rev-parse", "--verify", REF).decode().strip()

    @contextmanager
    def capacity():
        if not wait_capacity:
            with Path(lock).open("rb") as heavy:
                fcntl.flock(heavy, fcntl.LOCK_EX | fcntl.LOCK_NB)
                require(os.path.samestat(lock_info, os.fstat(heavy.fileno())))
                yield
            return
        from .sdk_events import _capacity

        with subprocess.Popen(
            [
                "setpriv",
                "--pdeathsig",
                "TERM",
                "--",
                "inotifywait",
                "-m",
                "-e",
                "close_write,moved_to,moved_from,delete,create,move_self,delete_self",
                "--format",
                "%e",
                "--",
                *sorted(dirs),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"PATH": "/usr/bin", "LC_ALL": "C"},
            bufsize=0,
        ) as monitor:
            try:
                for _ in range(2):
                    require(select.select([monitor.stderr], [], [], 10)[0])
                    line = monitor.stderr.readline()
                require(line.strip() == b"Watches established.")
                while True:
                    guard()
                    with _capacity((Path(lock), lock_info), monitor.stdout) as acquired:
                        if acquired:
                            guard()
                            monitor.terminate()
                            yield
                            return
                    event = monitor.stdout.readline()
                    require(event and b"SELF" not in event)
            finally:
                if monitor.poll() is None:
                    monitor.terminate()

    with ExitStack() as scope:
        owner = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
        scope.callback(os.close, owner)
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        guard()
        if retain_capture:
            from .merge_capture import retained
            require(merged is None)
            merged = retained(plan, pin, path.parent, guard)
            if merged and on_capture is not None:
                on_capture(dict(status='resumed', plan_digest=pin, capture_digest=merged[2],
                                approval=None, acceptance=None, dispatch_authorized=False))
        if merged is None:

            def before_merge():
                require(tip() == plan["base_revision"])

            with capacity():
                before_merge()
                captured = hosted(path, pin, save=True, checkpoint=before_merge)
                before_merge()
            if not captured["ready_for_review"]:
                return captured
            merged = (
                path.parent / captured["run_file"],
                path.parent / captured["jobs_file"],
                captured["capture_digest"],
            )
            if retain_capture:
                require(retained(plan, pin, path.parent, guard, save=captured) == merged)
            if on_capture is not None:
                on_capture(dict(captured))
            guard()
        cmd = [
            "setpriv",
            "--pdeathsig",
            "TERM",
            "--",
            "inotifywait",
            "-m",
            "-e",
            "close_write,moved_to,moved_from,delete,create,move_self,delete_self",
            "--format",
            "%e",
            "--",
            *sorted(dirs),
        ]
        def wait_for_ref():
            watched = watch_parent()
            with subprocess.Popen(
                cmd + ([] if watched in dirs else [watched]),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env={"PATH": "/usr/bin", "LC_ALL": "C"},
                bufsize=0,
            ) as proc:
                try:
                    for _ in range(2):
                        require(select.select([proc.stderr], [], [], 10)[0])
                        line = proc.stderr.readline()
                    require(line.strip() == b"Watches established.")
                    while (revision := tip()) == plan["base_revision"]:
                        if watch_parent() != watched:
                            require(watch_parent().is_relative_to(watched))
                            return None
                        if merge_notice is not None and notified(merge_notice, plan, response=merge_response):
                            with capacity():
                                if tip() == plan['base_revision']:
                                    import_merge(root, path, pin, plan, merged, merge_notice, tip, response=merge_response)
                            continue
                        event = proc.stdout.readline()
                        require(event and b"SELF" not in event)
                    return revision
                finally:
                    proc.terminate()

        revision = wait_for_ref()
        while revision is None:
            revision = wait_for_ref()
        with capacity():

            def checkpoint():
                require(tip() == revision)

            checkpoint()
            require(
                git(root, "config", "--local", "--get", "remote.origin.url").strip()
                == b"https://github.com/ozmalabs/ozagia.git"
            )
            parents = git(root, "show", "-s", "--format=%P", revision).decode().split()
            require(parents == [plan["base_revision"], plan["revision"]])
            tree = git(root, "rev-parse", revision + "^{tree}").decode().strip()
            require(git(root, "rev-parse", plan["revision"] + "^{tree}").decode().strip() == tree)
            result = hosted(path, pin, merged=merged, checkpoint=checkpoint)
            checkpoint()
            require(result["merge"] == revision and result["tree"] == tree)
            if tests is not None:
                from . import merge_tests

                try:
                    options = {}
                    if native_fixtures is not None:
                        options['native_fixtures'] = native_fixtures
                    if route_manifest is not None:
                        options['route_manifest'] = route_manifest
                    if save_tests:
                        options["save"] = path.parent
                    if replay_tests is not None:
                        options["replay"] = replay_tests
                    if suite_dir is not None:
                        check=merge_tests.retained_suite(root,plan,result,*tests,checkpoint,suite_dir,**options)
                    else:
                        check = merge_tests.verify(root, plan, result, *tests, checkpoint, **options)
                except (
                    OSError,
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    RuntimeError,
                    subprocess.SubprocessError,
                ) as exc:
                    check = dict(
                        status="held",
                        reason=type(exc).__name__,
                        independent_review=False,
                        acceptance=None,
                        dispatch_authorized=False,
                    )
                checkpoint()
                result = dict(result, local_tests=check)
                if overview_evidence is not None:
                    from . import overview_transfer
                    try:
                        receipt = overview_transfer.reconcile(*overview_evidence, controls, checkpoint, result)
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
                        receipt = dict(status='held', reason=type(exc).__name__, acceptance=None, live_handover=False)
                    checkpoint()
                    result = dict(result, overview_transfer=receipt)
            if dependents is not None:
                from . import merge_dependents

                try:
                    dependent = merge_dependents.run(
                        result,
                        *dependents,
                        checkpoint,
                        prepare=prepare_storage,
                        integrated=sdk_integration,
                        hosted=sdk_hosted,
                        history=sdk_history,
                        os_runs=os_runs,
                    )
                except (
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    subprocess.SubprocessError,
                ) as exc:
                    dependent = dict(
                        status="held",
                        reason=type(exc).__name__,
                        acceptance=None,
                        dispatch_authorized=False,
                        live_handover=False,
                    )
                checkpoint()
                result = dict(result, dependents=dependent)
                if native_records:
                    from .sdk_media import native_reconcile
                    try:
                        source,_,report,first_pin=overview_evidence
                        completed_pin,output,linked=native_records
                        require(dependent['checks']['sdk_integration']['status']=='matched'
                                and dependent['checks']['sdk_integration']['revision']==sdk_integration)
                        native=native_reconcile(source,report,first_pin,completed_pin,output,dependents[1][0],
                                                dependents[2][0],linked,result,checkpoint,
                                                media_patch=media_patch,controls=controls)
                        require(native['sdk']==sdk_integration)
                    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
                        native=dict(status='held',reason=type(exc).__name__,acceptance=None,dispatch_authorized=False)
                    checkpoint()
                    result=dict(result,native_records=native)
        if (
            wait_publication
            and sdk_hosted
            and dependents
            and result["dependents"].get("holds", {}).get("sdk_hosted", {}).get("reason")
            == "PublicationUnavailable"
        ):
            from .merge_dependents import resume_hosted

            if on_capture is not None:
                on_capture(dict(result, tracking_ref=REF))
            result = dict(
                result,
                dependents=resume_hosted(
                    result["dependents"], dependents, sdk_hosted, checkpoint, capacity, dirs
                ),
            )
            checkpoint()
        if recover_os and 'ozmaos' in result.get('dependents',{}).get('holds',{}):
            from .sdk_os import resume_inventory
            checkpoint()
            result=resume_inventory(result,dependents,os_runs,controls,lock,checkpoint)
            checkpoint()
        return dict(result, tracking_ref=REF)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "plan", "pin"):
        parser.add_argument(name)
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--follow", action="store_true")
    parser.add_argument('--retain-capture', action='store_true', help='resume --follow from a retained passing capture after restart')
    parser.add_argument('--merge-notice', help='import a verified merge on a local PR closed event')
    parser.add_argument('--overview-evidence', nargs=4, metavar=('SOURCE','FOLDER','REPORT','SHA256'),
                        help='compare an existing local transfer with the verified integration')
    parser.add_argument('--merge-response', action='store_true', help='watch PLAN_DIGEST-merge.json for a coordinator merge response')
    parser.add_argument(
        "--wait-capacity",
        action="store_true",
        help="wait for shared capacity while monitoring controls",
    )
    parser.add_argument(
        "--verify-tests",
        nargs=2,
        metavar=("REPORT", "SHA256"),
        help="execute trusted merged tests privately and compare with the pinned branch report",
    )
    reports = parser.add_mutually_exclusive_group()
    reports.add_argument('--suite-dir',help='private directory for a single merged suite and its restart evidence')
    reports.add_argument(
        "--save-tests",
        action="store_true",
        help="save matched merge report privately beside the plan",
    )
    reports.add_argument(
        "--replay-tests",
        nargs=2,
        metavar=("REPORT", "SHA256"),
        help="compare retained merge evidence without executing the checkout",
    )
    for name in ("sdk", "media", "ozmaos"):
        parser.add_argument("--dependent-" + name, nargs=2, metavar=("CHECKOUT", "COMMIT"))
    parser.add_argument(
        "--prepare-storage",
        action="store_true",
        help="prepare and verify a single private SDK test candidate after merge",
    )
    parser.add_argument(
        "--sdk-integration",
        metavar="COMMIT",
        help="compare private storage work with a pinned direct SDK integration already present locally",
    )
    parser.add_argument(
        "--sdk-history", nargs=3, metavar=("CHECKOUT", "MANIFEST", "PIN"),
        help="compare paired historical SDK branch and push evidence independently of live tracking",
    )
    parser.add_argument(
        "--sdk-hosted",
        nargs=3,
        metavar=("STATE", "PLAN", "PIN"),
        help="compare reviewed SDK push evidence for the matched integration",
    )
    parser.add_argument(
        "--os-ci",
        nargs=4,
        metavar=("BRANCH", "EVENT", "RUN", "ATTEMPT"),
        action="append",
        default=[],
    )
    parser.add_argument(
        "--wait-publication",
        action="store_true",
        help="emit the publication hold and wait for one SDK evidence return",
    )
    parser.add_argument('--route-manifest', help='stage pinned external B4 inputs in private offline storage')
    parser.add_argument('--native-fixtures',nargs=4,metavar=('BRIDGE','SHA256','V74','SDK'),
                        help='stage reviewed native lifecycle and SDK authority fixtures in private storage')
    parser.add_argument('--recover-os',action='store_true',help='allow one replacement for an empty OS test inventory')
    parser.add_argument('--native-records',nargs=3,metavar=('COMPLETED_PIN','OUTPUT','SDK'))
    parser.add_argument('--media-patch')
    parser.add_argument('--staged-tests-pin',help='independently reviewed staged suite digest for a completed portfolio operation')
    parser.add_argument('--portfolio-operation',nargs=4,metavar=('RESERVATION','OPERATION','REQUEST_PIN','COMPLETED_PIN'))
    args = parser.parse_args()
    portfolio_guard=None
    if args.staged_tests_pin and (not args.portfolio_operation or args.verify_tests):
        parser.error('--staged-tests-pin requires --portfolio-operation and replaces --verify-tests')
    if args.portfolio_operation:
        if (len(args.inputs)<2 or not args.dependent_sdk or not (args.verify_tests or args.staged_tests_pin) or not args.prepare_storage
                or any((args.media_patch,args.native_records,args.overview_evidence,args.sdk_integration,
                        args.sdk_hosted,args.sdk_history,args.dependent_media,args.dependent_ozmaos))):
            parser.error('supply separate observer and SDK checkout with pinned tests; omit derived coordinates')
        plan=parse(load(Path(args.plan)))
        require(digest(plan)==args.pin)
        values,portfolio_guard=portfolio_inputs(*args.portfolio_operation,plan,args.inputs[-1],args.inputs[-2],stage_pin=args.staged_tests_pin)
        require(values.pop('sdk_base')==args.dependent_sdk[1])
        args.os_ci.append(values.pop('os_push'))
        for name,value in values.items():
            setattr(args,name,value)
    if args.media_patch and not args.native_records:
        parser.error('--media-patch requires --native-records')
    if args.native_records and not (args.dependent_ozmaos and args.dependent_media and args.sdk_integration and args.overview_evidence):
        parser.error('--native-records requires pinned dependents and overview evidence')
    if args.recover_os and not (args.dependent_ozmaos and args.os_ci and args.sdk_integration and args.overview_evidence):
        parser.error('--recover-os requires OS, CI, SDK integration and overview evidence')
    if args.merge_response and args.merge_notice is not None:
        parser.error('choose one merge event source')
    if args.retain_capture and not args.follow:
        parser.error('--retain-capture requires --follow')
    if args.native_fixtures and (not args.verify_tests or args.replay_tests):
        parser.error('--native-fixtures requires fresh --verify-tests')
    if args.route_manifest and (not args.verify_tests or args.replay_tests):
        parser.error('--route-manifest requires a fresh --verify-tests run')
    if args.wait_publication and not args.sdk_hosted:
        parser.error("--wait-publication requires --sdk-hosted")
    events = [row[1] for row in args.os_ci]
    if events and (
        not args.dependent_ozmaos
        or len(events) != len(set(events))
        or not set(events) <= {"push", "pull_request"}
    ):
        parser.error(
            "--os-ci requires --dependent-ozmaos and at most one push and one pull_request"
        )
    if args.sdk_history and not args.sdk_integration:
        parser.error("--sdk-history requires --sdk-integration")
    if args.sdk_hosted and not args.sdk_integration:
        parser.error("--sdk-hosted requires --sdk-integration")
    if args.sdk_integration is not None and not args.prepare_storage:
        parser.error("--sdk-integration requires --prepare-storage")
    if args.prepare_storage and not args.dependent_sdk:
        parser.error("--prepare-storage requires --dependent-sdk")
    if args.overview_evidence and not args.verify_tests:
        parser.error('--overview-evidence requires --verify-tests')
    if args.dependent_sdk and not args.verify_tests:
        parser.error("--dependent-sdk requires --verify-tests")
    if (args.dependent_media or args.dependent_ozmaos) and not args.dependent_sdk:
        parser.error("dependent media and OS checks require --dependent-sdk")
    if (args.save_tests or args.replay_tests or args.suite_dir) and not args.verify_tests:
        parser.error("test retention and replay require --verify-tests")
    if len(args.inputs) != (2 if args.follow else 5):
        parser.error(
            "expected [RUN JOBS CAPTURE_PIN] LOCK CONTROLS; omit capture arguments with --follow"
        )
    result = observe(
        # Remote publication and merge decisions remain external.
        args.root,
        args.plan,
        args.pin,
        None if args.follow else tuple(args.inputs[:3]),
        *args.inputs[-2:],
        on_capture=lambda row: print(json.dumps(row), flush=True),
        tests=args.verify_tests,
        route_manifest=args.route_manifest,
        native_fixtures=args.native_fixtures,
        merge_notice=args.merge_notice,
        overview_evidence=args.overview_evidence,
        merge_response=args.merge_response,
        retain_capture=args.retain_capture,
        portfolio_guard=portfolio_guard,
        prepare_storage=args.prepare_storage,
        sdk_integration=args.sdk_integration,
        sdk_hosted=args.sdk_hosted,
        sdk_history=args.sdk_history,
        os_runs=args.os_ci,
        recover_os=args.recover_os,
        native_records=args.native_records,
        media_patch=args.media_patch,
        wait_publication=args.wait_publication,
        wait_capacity=args.wait_capacity,
        save_tests=args.save_tests,
        suite_dir=args.suite_dir,
        replay_tests=args.replay_tests,
        dependents=(args.dependent_sdk, args.dependent_media, args.dependent_ozmaos)
        if args.dependent_sdk
        else None,
    )
    print(json.dumps(result), flush=True)
    passed = result.get("integration") == "matched" and (
        not args.verify_tests or result["local_tests"]["status"] == "matched"
    )
    if passed and args.dependent_sdk:
        passed = result["dependents"]["status"] == "passed"
    if passed and args.overview_evidence:
        passed = result['overview_transfer']['status']=='matched'
    if passed and args.native_records:
        passed=result['native_records']['status']=='matched'
    raise SystemExit(0 if passed else 2)
