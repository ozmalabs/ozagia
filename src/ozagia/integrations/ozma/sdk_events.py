"""Local wake hints select bounded work from the actual SDK checkout."""

import fcntl
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from ozagia.config import state_path
from ozagia.core.work_generation import Worklist, digest
from . import local_sdk_workers as workers, sdk_reverse_case as case, sdk_consumer
from .local_authority import require

_listener_guard = ContextVar("sdk_listener_guard", default=None)


def _listener_sources():
    from . import (catalog_follow, catalog_records, delivery_intake, delivery_maintenance, delivery_products,
                   interaction_delivery, private_merge, sdk_history_check, sdk_premerge, stream_ci)
    from ozagia.core import controller_hls, diagnostic_suite, sdk_receipt_tests
    from ozagia.edit import txn
    from . import (
        catalog_cursor,
        span_revision,
        span_delivery,
        sdk_integration,
        sdk_storage_verifier,
        storage_isolation,
        sdk_media,
        sdk_os,
        sdk_self_check,
        overview_integration,
        overview_transfer,
        sdk_lease_comparison,
        sdk_aperture,
        sdk_schema_readers,
        sdk_portfolio_readers,
    )

    return tuple(
        Path(module.__file__)
        for module in (
            workers,
            catalog_follow,
            catalog_records,
            delivery_intake,
            delivery_maintenance,
            delivery_products,
            interaction_delivery,
            private_merge,
            sdk_history_check,
            sdk_premerge,
            stream_ci,
            span_revision,
            span_delivery,
            case,
            workers.retention,
            sdk_consumer,
            sdk_consumer.role_session,
            sdk_consumer.delta_role_lease,
            sdk_consumer.delta_ledger,
            diagnostic_suite,
            sdk_receipt_tests,
            catalog_cursor,
            sdk_integration,
            sdk_storage_verifier,
            storage_isolation,
            sdk_media,
            controller_hls,
            txn,
            sdk_os,
            sdk_self_check,
            sdk_self_check.overview_repair,
            sdk_self_check.overview_verifier,
            sdk_self_check.overview_bundle,
            overview_integration,
            overview_integration.merge_route,
            overview_integration.merge_tests,
            overview_transfer,
            sdk_lease_comparison,
            sdk_aperture,
            sdk_schema_readers,
            sdk_portfolio_readers,
            sdk_portfolio_readers.offline_suite,
            sdk_portfolio_readers.review_portfolio,
            sdk_portfolio_readers.review_portfolio.receipt_refresh,
            sdk_portfolio_readers.review_portfolio.connected_fixture,
        )
    ) + (Path(__file__),)


@contextmanager
def _stable_listener():
    paths = _listener_sources()

    def stamp():
        return [(p.stat().st_ino, p.read_bytes()) for p in paths]

    initial = stamp()

    def check():
        if stamp() != initial:
            raise PermissionError("SDK listener source changed; restart from a stable checkout")

    token = _listener_guard.set(check)
    try:
        yield check
    finally:
        _listener_guard.reset(token)


def completed_selection(folder, snapshot, key, history):
    from ozagia.core.bootstrap_review import read_record
    from ozagia.core.renewal_review import _unique

    records = folder / ("generated-" + snapshot)
    row = json.loads((records / (key + ".json")).read_bytes(), object_pairs_hook=_unique)
    if (row["scope"]["project"], row["scope"]["kind"]) in {
        ("ozma-media", "media-sdk-comparison"),
        ("ozma-controller", "media-hls-comparison"),
        ("ozmaos", "sdk-os-lease-check"),
        ("ozagia", "sdk-self-check"),
    }:
        require(
            digest(row["scope"]) == key
            and row["scope"]["snapshot"] == snapshot
            and row["status"] in ("running", "observed", "blocked")
        )
        history.check(key, row, readonly=True)
        return None
    if row["status"] == "running":
        require(
            digest(row["scope"]) == key
            and row["scope"]["snapshot"] == snapshot
            and row == history.running(row["scope"])
        )
        history.check(key, row, readonly=True)
        return None
    row = read_record(records, key, snapshot)
    history.check(key, row, readonly=True)
    return row


def readback(root, folder, revision, passed):
    """Compare a single-parent integration to a recorded local preview, if present."""
    from ozagia.core.bootstrap_review import read_record
    from ozagia.core.proposal_reconciliation import replay
    from ozagia.core.work_generation import StartHistory, prior_selections

    git = workers.retention.migration_delivery.original
    chain = git(root, "rev-list", "--parents", "-n", "1", revision).decode().split()
    if len(chain) != 2 or chain[0] != revision:
        return None
    parent = chain[1]
    snapshot = digest([str(root), parent, workers.retention.FILES])
    selected = prior_selections(folder, snapshot)
    if not selected:
        return None
    history = StartHistory(folder, snapshot, readonly=True)
    if len(selected) > 1:
        for key in list(selected):
            require(selected[key] == 1)
            if completed_selection(folder, snapshot, key, history) is None:
                del selected[key]
        if len(selected) != 1:
            return None
    for key, count in selected.items():
        require(count == 1 and type(passed) is list and len(passed) == 13 and case.CASE in passed)
        row = read_record(folder / ("generated-" + snapshot), key, snapshot)
        history.check(key, row, readonly=True)
        old = row["result"]
        require(
            row["scope"]["kind"] == "local-sdk-preview"
            and row["scope"]["project"] == "ozma-sdk"
            and old["dispatch_authorized"] is False
            and old["independent_review"] is False
            and old["revision"] == parent
            and old["files"] == workers.retention.FILES
            and old["status"] == "passed"
            and old["negative_control"] is True
            and old["passed"] == passed
            and old["acceptance"] is None
        )
        base = git(root, "show", parent + ":" + case.PATH)
        actual = git(root, "show", revision + ":" + case.PATH)
        require(
            old["rollback"] == case.checksum(base)
            and replay(base.decode(), old["preview"], case.PATH, plan=True).encode() == actual
        )
        paths = git(
            root,
            "diff",
            "--no-ext-diff",
            "--no-renames",
            "--ignore-submodules=none",
            "--name-only",
            "-z",
            parent,
            revision,
        )
        tree = git(root, "rev-parse", revision + "^{tree}").decode().strip()
        exact = paths == case.PATH.encode() + b"\0"
        if exact and "candidate_tree" in old:
            require(old["candidate_tree"] == tree)
        return dict(
            candidate_tree_match=old.get("candidate_tree") == tree
            if "candidate_tree" in old
            else None,
            integrated_tree=tree,
            preview_record=key,
            base=parent,
            revision=revision,
            product=case.checksum(actual),
            exact_single_file=paths == case.PATH.encode() + b"\0",
            path=case.PATH,
            acceptance=None,
        )


SUPPLEMENT = "conformance/suites/core/test_storage_supplement.py"


def storage_check(root, revision, current):
    """Run only the reviewed receipt and storage tests in a disposable projection."""
    import tempfile
    from ozagia.core import diagnostic_suite, sdk_receipt_tests as receipts
    from . import storage_isolation

    git = workers.retention.migration_delivery.original
    supplement = SUPPLEMENT
    expected = {
        receipts.TEST: "2ffdb84430b2995a7d8cd9a1b32502e8015a63dd",
        supplement: "00ab5e78d5e2be99d3a215333ec5210c045ab8b9",
        receipts.PATH: "45f537d5753855a76198470f05794911d537db40",
    }
    inventory = git(root, "ls-tree", "-rz", revision, "--", *sorted(expected))
    blob = git(root, "rev-parse", revision + ":" + supplement).decode().strip()
    parallel = blob == 'f461b414e75e77dc1f901e7ba2b479faf9ef8595'
    if parallel:
        expected[receipts.PATH] = 'dc80b0c08d0731a76d7262043619f25a9f1e1456'
    additions = {
        storage_isolation.EXPANDED: 1,
        storage_isolation.MEDIA_BLOB: 2,
        storage_isolation.REVISION_BLOB: 3,
        storage_isolation.ITEM_BLOB: 4,
        storage_isolation.EFFECT_BLOB: 4,
        storage_isolation.REVOCATION_BLOB: 5,
        storage_isolation.HEAD_BLOB: 6,
        storage_isolation.QUOTA_BLOB: 7,
        storage_isolation.STALE_BLOB: 8,
        storage_isolation.LOOKUP_BLOB: 9,
        storage_isolation.REJECTED_BLOB: 10,
        storage_isolation.CONFLICT_BLOB: 11,
        storage_isolation.DENIED_BLOB: 12,
        storage_isolation.RETRY_BLOB: 13,
        storage_isolation.CHANGE_BLOB: 14,
        storage_isolation.SCOPE_BLOB: 15,
        storage_isolation.REUSE_BLOB: 16,
        storage_isolation.COLLECTION_BLOB: 17,
        storage_isolation.CURSOR_BLOB: 18,
        'f461b414e75e77dc1f901e7ba2b479faf9ef8595': 19,
    }
    if blob in additions:
        expected[supplement] = blob
    if inventory != b"".join(
        f"100644 blob {expected[p]}\t{p}\0".encode() for p in sorted(expected)
    ):
        return dict(status="held", reason="storage sources changed", revision=revision)
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        for path in expected:
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(git(root, "show", revision + ":" + path))
        mounts = {name: folder / name for name in ("tools", "conformance")}

        def run(modules, **kw):
            require(current() == revision)
            return diagnostic_suite.run_suite(mounts, modules, [], folder, **kw)

        modules = [receipts.MODULE, "test_storage_supplement"]
        baseline = run(modules)
        require(
            baseline["count"] == 9 + additions.get(blob, 0)
            and not any(baseline[k] for k in ("errors", "failures", "excluded"))
        )
        detected = {}
        for line, raw in receipts.controls(folder, **({'parallel_pages': True} if parallel else {})):
            first = line == (32 if parallel else 29)
            row = run([modules[0 if first else 1]], overlay=(receipts.PATH, raw))
            require(
                row["tests"] == (baseline["tests"][:2] if first else baseline["tests"][2:])
                and row["failures"] > 0
                and not row["errors"]
            )
            detected[str(line)] = row["failed_tests"]
        require(current() == revision)
        return dict(
            status="passed",
            revision=revision,
            tests=baseline["tests"],
            controls=detected,
            files=expected,
            acceptance=None,
        )


def wake(root, *, media=None, ozmaos=None, ozagia=None, checkpoint=None, pins=None, repair_revision=None, bundle_dir=None, lease_comparison=False, g08=False, schema_packages=None, portfolio_readers=None):
    root = Path(root).resolve(strict=True)
    folder = state_path(root, "sdk-events", digest(str(root)))

    def current():
        check=_listener_guard.get()
        if check is not None:
            check()
        if checkpoint is not None:
            checkpoint()
        require(
            not any(
                os.path.lexists(d / name)
                for d in (root, root / ".ozagia", folder.parent.parent, folder)
                for name in ("STOP", "PAUSE")
            )
        )
        return (
            workers.retention.migration_delivery.original(root, "rev-parse", "--verify", "HEAD")
            .decode()
            .strip()
        )

    revision = current()
    files = workers.retention.compare(root, revision)["files"]
    task = "verify" if files[case.PATH] == workers.retention.REVERSE_TEST else "preview"
    require(folder.resolve() == folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(folder.stat().st_uid == os.geteuid() and folder.stat().st_mode & 0o077 == 0)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(current() == revision)
        snapshot = digest([str(root), revision, files])
        journal = folder / "stream-events.jsonl"
        if not journal.exists():
            journal.touch(exist_ok=False)

        def allocate(tasks, done):
            require(len(tasks) <= 1 and current() == revision)
            row = dict(
                snapshot=snapshot,
                selected=[t["id"] for t in tasks],
                dispatch_authorized=False,
                next_ms=None,
                deferred={},
            )
            if tasks:
                with journal.open("a") as f:
                    print(json.dumps(row), file=f)
                    f.flush()
                    os.fsync(f.fileno())
            return row

        def run():
            require(current() == revision)
            result = workers.solo(root, preview=task == "preview")
            require(
                result["revision"] == revision == current()
                and result["status"] == "passed"
                and result["files"] == files
            )
            return result

        work = Worklist(folder, snapshot, allocate, require_journal=True)
        interrupted = []

        def scratch(kind, inputs, callback, *, parents=()):
            # Only these disposable checks may be restarted. Keep the first
            # selection and its incomplete record intact for reconciliation.
            job = work.add("ozma-sdk", kind, inputs, callback, heavy=True, parents=parents)
            if work.records[job]["status"] != "interrupted":
                return job
            require(current() == revision)
            interrupted.append(job)
            return work.add(
                "ozma-sdk",
                kind,
                [*inputs, "scratch-retry-once", job],
                callback,
                heavy=True,
                parents=parents,
            )

        key = scratch(
            "local-sdk-" + task,
            [
                digest(Path(p).read_bytes().hex())
                for p in (
                    __file__,
                    workers.__file__,
                    case.__file__,
                    workers.retention.__file__,
                    sdk_consumer.__file__,
                    sdk_consumer.role_session.__file__,
                    sdk_consumer.delta_role_lease.__file__,
                    sdk_consumer.delta_ledger.__file__,
                )
            ],
            run,
        )
        executed = work.execute()
        if key not in work.results:
            return dict(
                status="held",
                task=task,
                record=key,
                revision=revision,
                reason=work.records[key]["status"],
                interrupted=interrupted,
                dispatch_authorized=False,
            )
        result = work.results[key]
        require(
            current() == revision == result["revision"]
            and result["files"] == files
            and result["status"] == "passed"
            and result["independent_review"] is False
            and result["dispatch_authorized"] is False
            and result["acceptance"] is None
        )
        match = readback(root, folder, revision, result.get("passed")) if task == "verify" else None
        storage = None
        proposal = None
        if (
            task == "verify"
            and "consumer" in result
            and workers.retention.migration_delivery.original(
                root, "ls-tree", revision, "--", SUPPLEMENT
            )
        ):
            from ozagia.core import diagnostic_suite, sdk_receipt_tests

            extra = scratch(
                "storage-reference",
                [
                    digest(Path(m.__file__).read_bytes().hex())
                    for m in (diagnostic_suite, sdk_receipt_tests)
                ],
                lambda: storage_check(root, revision, current),
                parents=[key],
            )
            executed = work.execute() or executed
            storage = work.results.get(extra, dict(status="held", revision=revision))
            require(storage["revision"] == revision)
            storage = dict(storage, record=extra)
            if storage["status"] != "passed":
                result = dict(result, status="held", role_status=result["status"])
            elif storage.get('files', {}).get(SUPPLEMENT) == 'f461b414e75e77dc1f901e7ba2b479faf9ef8595':
                from . import catalog_cursor
                follow = scratch('catalog-rollback', [digest(Path(catalog_cursor.__file__).read_text())],
                                 lambda: catalog_cursor.rollback(root, revision, current, storage), parents=[extra])
                executed = work.execute() or executed
                proposal = dict(work.results.get(follow, dict(status='held', revision=revision)), record=follow)
                if proposal['status'] != 'matched':
                    result = dict(result, status='held', role_status=result['status'])
            else:
                from . import storage_isolation

                follow = scratch(
                    "storage-isolation",
                    [digest(Path(storage_isolation.__file__).read_bytes().hex())],
                    lambda: storage_isolation.propose(root, revision, current, storage),
                    parents=[extra],
                )
                executed = work.execute() or executed
                proposal = dict(
                    work.results.get(follow, dict(status="held", revision=revision)), record=follow
                )
                require(proposal["revision"] == revision)
                if proposal["status"] == "verified":
                    proposal["readback"] = storage_isolation.reconcile(
                        root, folder, revision, files, storage, proposal
                    )
                if proposal["status"] == "held":
                    result = dict(result, status="held", role_status=result["status"])
        comparison = None
        if media is not None and task == "verify" and result.get("consumer"):
            from . import sdk_media

            try:
                with dependent_owner(media) as check_media:
                    comparison = sdk_media.follow(
                        work, key, root, revision, lambda: check_media(current), media,
                        **({"expected": pins["media"]} if pins else {}),
                    )
                    require(check_media(current)==revision)
            except ScopeBusy:
                comparison = dict(status='held',revision=revision,reason='controller checkout already owned')
            except (OSError, subprocess.SubprocessError):
                comparison = dict(
                    status="held", revision=revision, reason="controller checkout unavailable"
                )
        os_check = None
        if ozmaos is not None and task == "verify" and result.get("consumer"):
            from . import sdk_os

            try:
                with dependent_owner(ozmaos) as check_os:
                    os_check = sdk_os.follow(
                        work, key, revision, lambda: check_os(current), ozmaos,
                        **({"expected": pins["ozmaos"]} if pins else {}),
                    )
                    require(check_os(current)==revision)
            except ScopeBusy:
                os_check = dict(status='held',reason='OS checkout already owned')
            except (OSError, subprocess.SubprocessError):
                os_check = dict(status="held", reason="OS checkout unavailable or paused")
        lease_result = {}
        if portfolio_readers is not None and task == 'verify':
            from . import sdk_portfolio_readers as portfolio

            def checkpoint_readers():
                require(current() == revision)

            try:
                lease_result['portfolio_readers'] = portfolio.follow(
                    portfolio_readers,schema_packages,root,work,key,scratch,checkpoint_readers)
            except (OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.SubprocessError) as exc:
                lease_result['portfolio_readers'] = dict(status='held',reason=type(exc).__name__,dispatch_authorized=False)
            checkpoint_readers()
        elif schema_packages is not None and task == 'verify':
            from . import sdk_schema_readers as readers

            def check_readers():
                def guard():
                    require(current() == revision)

                return readers.inspect(root, schema_packages, guard)

            package_path = Path(schema_packages).absolute()
            try:
                readers.stage(package_path)
            except (OSError, RuntimeError):
                lease_result['schema_readers'] = dict(status='held', reason='reviewed packages unavailable',
                                                     dispatch_authorized=False)
            else:
                job = scratch('schema-readers', [readers.TIP, readers.FIXTURE, readers.PACKAGES,
                    str(package_path), digest(Path(readers.__file__).read_bytes().hex())],
                    check_readers, parents=[key])
                ran = work.execute()
                require(current() == revision)
                if job in work.results:
                    evidence = work.results[job]
                    require(digest(evidence) == digest(readers.assess(evidence['rows'])))
                    lease_result['schema_readers'] = dict(evidence, record=job, reused=not ran)
                else:
                    lease_result['schema_readers'] = dict(status='held', record=job,
                        reason=work.records[job]['status'], dispatch_authorized=False)
        if (lease_comparison or g08) and task == 'verify':
            from . import sdk_aperture, sdk_lease_comparison

            def compare_model(module, kind):
                def guard():
                    require(current() == revision)

                job = scratch(kind, [module.BASE, module.CURRENT,
                    digest(Path(module.__file__).read_bytes().hex())],
                    lambda: module.compare(root, guard), parents=[key])
                ran = work.execute()
                guard()
                if job in work.results:
                    evidence = work.results[job]
                    require(digest(evidence) == digest(module.assess(evidence['observations'])))
                    return dict(evidence, record=job, reused=not ran)
                return dict(status='held', record=job, reason=work.records[job]['status'], dispatch_authorized=False)

            lease_result['lease_comparison'] = compare_model(sdk_lease_comparison, 'lease-comparison')
            if g08:
                lease_result['aperture_comparison'] = compare_model(sdk_aperture, 'aperture-comparison')
        own = None
        if ozagia and task == "verify" and result.get("consumer"):
            from . import sdk_self_check

            try:
                if bundle_dir is not None:
                    dest = Path(bundle_dir).absolute()
                    require(dest != root and root not in dest.parents and dest not in root.parents)
                own = sdk_self_check.follow(work, key, revision, current, ozagia,
                                             **({'bundle_dir':bundle_dir} if bundle_dir else {}),
                                             **({'repair_revision':repair_revision} if repair_revision else {}))
            except (OSError, subprocess.SubprocessError):
                own = dict(status="held", reason="Ozagia checkout missing, changed or paused")
        require(current() == revision)
        return dict(
            result,
            record=key,
            media=comparison,
            ozagia=own,
            ozmaos=os_check,
            task=task,
            reused=not executed,
            readback=match,
            storage=storage,
            proposal=proposal,
            interrupted=interrupted,
            **lease_result,
        )
    finally:
        os.close(fd)


class ScopeBusy(ValueError):
    """A cooperating listener is already assessing this checkout."""


@contextmanager
def dependent_owner(checkout):
    path=Path(checkout).absolute()
    require(path.resolve(strict=True)==path)
    identity=path.lstat()
    with owner(path) as claimed:
        require(claimed==path)
        def check(current):
            require(path.resolve(strict=True)==path and os.path.samestat(identity,path.lstat()))
            require(not any(os.path.lexists(d/n) for d in (path,path/'.ozagia') for n in ('STOP','PAUSE')))
            return current()
        check(lambda:None)
        yield check


@contextmanager
def owner(root, *, standby=False):
    """One foreground SDK event source per checkout, even with redirected job state."""
    root = Path(root).resolve(strict=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            if not standby:
                raise ScopeBusy("SDK event owner already active in this checkout") from exc
            import sys

            print("SDK listener waiting for checkout release", file=sys.stderr, flush=True)
            fcntl.flock(fd, fcntl.LOCK_EX)
        require(os.path.samestat(os.fstat(fd), root.stat(follow_symlinks=False)))
        yield root
    finally:
        os.close(fd)


def listen(root, stream, **options):
    with owner(root) as checkout:
        return _listen(checkout, stream, **options)


def _prepare(root, event, review_dir=None, reviewer=None, coordinator=None):
    from . import sdk_integration, sdk_storage_verifier

    proposal = event.get("proposal") or {}
    if proposal.get("status") == "verified":
        proposal = (
            proposal.get('cursor_check') or proposal.get('collection_check') or proposal.get('reuse_check') or proposal.get('scope_check') or proposal.get('denied_change_check') or proposal.get('denied_retry_check') or proposal.get('denied_check') or proposal.get('conflict_check') or proposal.get('rejected_check') or proposal.get('lookup_check') or proposal.get('stale_check') or proposal.get('quota_check') or proposal.get('head_check') or proposal.get("revocation_check")
            or proposal.get("effect_check")
            or proposal.get("item_check")
            or proposal.get("revision_check")
            or proposal.get("followup")
            or {}
        )
    if event["status"] != "passed" or proposal.get("status") != "review_required":
        return event
    require(reviewer is None or (review_dir and callable(reviewer)))
    folder = state_path(root, "sdk-events", digest(str(root)))

    def stopped():
        return any(os.path.lexists(folder / name) for name in ("STOP", "PAUSE"))

    result = sdk_integration._prepare_owned(
        root, review=sdk_storage_verifier.review, stopped=stopped, event=event
    )
    if review_dir:
        from . import sdk_review_packet

        result["review_checkout"] = sdk_integration.stage_review(root, result, review_dir, stopped)
        result["review_packet"] = sdk_review_packet.packet(result)
        if reviewer is not None:

            def guard():
                from ozagia.core.media_delivery import git

                require(
                    not stopped()
                    and not any(
                        os.path.lexists(p) for p in git_inputs(root) if p.name in ("STOP", "PAUSE")
                    )
                )
                require(git(root, "rev-parse", "HEAD").decode().strip() == event["revision"])

            from http.client import HTTPException

            try:
                result["advisory"] = sdk_review_packet.advisory(result, reviewer, guard)
            except (HTTPException, OSError, ValueError, subprocess.SubprocessError) as exc:
                guard()
                result["advisory"] = dict(
                    status="held",
                    reason="review needs reconciliation",
                    error=type(exc).__name__,
                    approval=None,
                )
            if coordinator and result["advisory"]["status"] == "reported":
                from . import sdk_coordinator

                try:
                    result["coordinator"] = sdk_coordinator.transfer(
                        result, coordinator, reviewer, guard
                    )
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    guard()
                    result["coordinator"] = dict(
                        status="held", error=type(exc).__name__, published=False
                    )
    return dict(event, prepared=result)


def candidate_checks(root, prepared, media, system, checkpoint):
    """Run downstream checks in the verified rehearsal after rollback."""
    from . import sdk_integration
    from ozagia.core.media_delivery import git

    base=prepared['base']
    commit=prepared['candidate']
    local=prepared['local']
    assessment=prepared['assessment']
    require(assessment['verified'] is True and assessment['base']==base
            and assessment['tree']==prepared['tree']==local['readback']['integrated_tree']
            and local['revision']==commit and local['rollback_revision']==base
            and local['consumer']['audit']['vacant'] is True and local['status']=='passed')
    repo=sdk_integration.candidate_folder(root,base)/'repo'
    folder=state_path(repo,'sdk-rehearsals',digest([str(repo),commit]))
    scratch=folder/'scratch'
    require(scratch.resolve(strict=True)==scratch)
    identities={path:path.lstat() for path in (root,repo,folder,scratch)}
    def guard():
        if checkpoint is not None:
            checkpoint()
        require(not any(os.path.lexists(d/k) for d in (root,root/'.ozagia',repo,repo/'.ozagia',folder,scratch,scratch/'.ozagia')
                        for k in ('STOP','PAUSE')))
        require(git(root,'rev-parse','HEAD').decode().strip()==base)
        require(all(path.resolve(strict=True)==path and os.path.samestat(info,path.lstat())
                    for path,info in identities.items()))
        require(git(repo,'rev-parse','HEAD').decode().strip()==commit)
        require(git(scratch,'rev-parse','HEAD','HEAD^','HEAD^{tree}','refs/ozagia/rollback').decode().split()
                ==[commit,base,prepared['tree'],base])
        require((folder/'integrated').read_text()==digest(local['readback']))

    with owner(repo), owner(folder), owner(scratch):
        guard()
        row=wake(scratch,media=media,ozmaos=system,checkpoint=guard)
        guard()
        require(row['status']=='passed' and row['revision']==commit and row['reused'] is True
                and row['record']==local['record'] and row['consumer']==local['consumer']
                and row['storage']==local['storage'])
        return dict(revision=commit,record=row['record'],media=row['media'],ozmaos=row['ozmaos'],
                    dispatch_authorized=False,acceptance=None)


def _tracking(root):
    from ozagia.core.media_delivery import git

    return git(root, "rev-parse", "--verify", "refs/remotes/origin/main").decode().strip()


def _portfolio_inputs(hosted):
    from ozagia.core.sdk_tip import tracking

    path = tracking(Path(hosted[0]).absolute())
    source = path.parents[4]
    return tuple(
        _plan_input(p)
        for p in (
            path,
            source / ".git/config",
            *(d / n for d in (source, source / ".ozagia") for n in ("STOP", "PAUSE")),
        )
    )


def _portfolio_tip(hosted):
    from ozagia.core.sdk_tip import tracking, observe

    path = tracking(Path(hosted[0]).absolute())
    rev = observe(path)
    return None if rev == "invalid" else rev


def _compare_tracking(root, event, hosted, *, portfolio=False, coordinator=None):
    """Read only the reviewed successor; the selected work stays on its base."""
    from ozagia.core import consumer_intake, sdk_tracking_ci
    from ozagia.core.media_delivery import git
    from . import merge_dependents

    held = dict(
        status="held", verified=False, approval=None, acceptance=None, dispatch_authorized=False
    )
    evidence = {}
    try:
        base = event["revision"]
        source = root
        if portfolio:
            from ozagia.core.sdk_tip import tracking

            source = tracking(Path(hosted[0]).absolute()).parents[4]
            require(
                source.resolve(strict=True) == source
                and source != root
                and (source / ".git").resolve(strict=True) == source / ".git"
            )
            identity = source.stat()
            original_inputs = _portfolio_inputs(hosted)
            require(all(stamp is None for _, stamp in original_inputs[2:]))
        revision = _tracking(source)
        if revision == base:
            return dict(event, tracking_comparison=dict(held, reason="awaiting tracking change"))
        _, plan, pin = hosted
        plan = Path(plan).absolute()
        require(plan.resolve(strict=True) == plan)
        before = _hosted_inputs(hosted)

        def guard():
            require(
                not any(os.path.lexists(p) for p in git_inputs(root) if p.name in ("STOP", "PAUSE"))
            )
            require(
                _hosted_inputs(hosted) == before and all(stamp is None for _, stamp in before[2:])
            )
            require(
                git(root, "rev-parse", "HEAD").decode().strip() == base
                and _tracking(source) == revision
            )
            if portfolio:
                require(
                    os.path.samestat(identity, source.lstat())
                    and _portfolio_inputs(hosted) == original_inputs
                    and _portfolio_tip(hosted) == revision
                )
                require(
                    git(source, "config", "--local", "--get", "remote.origin.url").strip()
                    == b"https://github.com/ozmalabs/ozma-sdk.git"
                )
            require(
                git(root, "config", "--local", "--get", "remote.origin.url").strip()
                == b"https://github.com/ozmalabs/ozma-sdk.git"
            )

        guard()
        sdk_tracking_ci.reviewed_input(
            consumer_intake.parse(consumer_intake.load(plan)), pin, revision
        )
        candidate = event["prepared"]
        require(candidate["base"] == base and candidate["assessment"]["verified"] is True)
        match = merge_dependents.compare_integration(
            root, candidate, revision, guard, **({"source": source} if portfolio else {})
        )
        if portfolio:
            evidence["source"] = "portfolio origin/main"
        evidence["integration"] = match
        report = merge_dependents.hosted_comparison(match, hosted, guard)
        guard()
        event = dict(
            event,
            tracking_comparison=dict(
                held, **evidence, hosted=report, status="matched", verified=True
            ),
        )
        if coordinator:
            from .sdk_coordinator import reconcile
            event=reconcile(root,coordinator,event,successor=source,checkpoint=guard)
        return event
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        consumer_intake.InputChanged,
        subprocess.SubprocessError,
    ) as exc:
        return dict(event, tracking_comparison=dict(held, **evidence, reason=type(exc).__name__))


def _discover(root, event, hosted=None):
    from ozagia.core import sdk_tracking_ci, consumer_intake
    from ozagia.core.media_delivery import git

    revision = event["revision"]
    reason = "checkout unavailable"

    def guard():
        nonlocal reason
        if hosted:
            reason = "portfolio paused, stopped or unavailable"
            state = Path(hosted[0]).absolute()
            require(state.resolve(strict=True) == state and state.is_dir())
            require(all(stamp is None for _, stamp in _hosted_inputs(hosted)[2:]))
        reason = "checkout paused or stopped"
        require(
            not any(os.path.lexists(p) for p in git_inputs(root) if p.name in ("STOP", "PAUSE"))
        )
        reason = "checkout or tracking revision missing or changed"
        require(
            git(root, "rev-parse", "HEAD").decode().strip() == revision
            and _tracking(root) == revision
        )
        reason = "origin is not the reviewed SDK repository"
        remote = git(root, "config", "--local", "--get", "remote.origin.url").decode().strip()
        require(
            remote
            in (
                "https://github.com/ozmalabs/ozma-sdk.git",
                "https://github.com/ozmalabs/ozma-sdk",
                "git@github.com:ozmalabs/ozma-sdk.git",
            )
        )
        reason = "GitHub metadata unavailable or inconsistent"

    try:
        guard()
        result = sdk_tracking_ci.discover_revision(revision, guard)
    except (ValueError, OSError, subprocess.SubprocessError, consumer_intake.InputChanged) as exc:
        result = dict(status="held", verified=False, reason=reason, error=type(exc).__name__)
    if hosted:
        state, plan, pin = hosted
        evidence = dict(status="held", verified=False, reason="discovery incomplete")
        if result["status"] == "review_required":

            def check_local(tip):
                guard()
                require(tip == revision)

            try:
                plan_path = Path(plan).absolute()
                before = _hosted_inputs(hosted)
                require(before[0][1] is not None and plan_path.resolve(strict=True) == plan_path)
                require(all(stamp is None for _, stamp in before[2:]))
                if before[1][1] is None:
                    from .merge_dependents import PublicationUnavailable
                    sdk_tracking_ci.reviewed_input(
                        consumer_intake.parse(consumer_intake.load(plan_path)), pin, revision
                    )
                    raise PublicationUnavailable()
                report = sdk_tracking_ci.hosted(
                    Path(state).absolute(),
                    plan_path=plan_path,
                    pin=pin,
                    check_local=check_local,
                )
                check_local(report["revision"])
                require(_hosted_inputs(hosted) == before)
                require(
                    report["verified"] is True and sorted(result["runs"].values()) == report["runs"]
                )
                evidence = dict(report, status="passed")
            except (
                ValueError,
                OSError,
                subprocess.SubprocessError,
                consumer_intake.InputChanged,
                IndexError,
            ) as exc:
                evidence = dict(
                    status="held",
                    verified=False,
                    reason="reviewed hosted comparison unavailable",
                    error=type(exc).__name__,
                )
        event = dict(event, hosted_ci=evidence)
    return dict(event, ci_discovery=result)


def _listen(
    root,
    stream,
    *,
    prepare=False,
    review_dir=None,
    reviewer=None,
    coordinator=None,
    discover=False,
    hosted=None,
    os_ci=None,
    **options,
):
    while line := stream.readline(65):
        if line != "wake\n":
            raise ValueError("expected one wake per line")
        result = wake(root, **options)
        if prepare:
            result = _prepare(root, result, review_dir, reviewer, coordinator)
        if discover:
            result = _discover(root, result, hosted)
        if os_ci:
            result = _os_inventory(root, result, options["ozmaos"], os_ci)
        if coordinator:
            from .sdk_coordinator import reconcile

            result = reconcile(root, coordinator, result)
        print(json.dumps(result, sort_keys=True), flush=True)
        if result["status"] != "passed":
            return 2
    return 0


def git_inputs(root, *, tracking=False):
    git = workers.retention.migration_delivery.original

    def path(name):
        return Path(
            os.fsdecode(
                git(root, "rev-parse", "--path-format=absolute", "--git-path", name).rstrip(b"\n")
            )
        )

    head = path("HEAD")
    paths = {head, path("packed-refs")}
    if tracking:
        paths.add(path("refs/remotes/origin/main"))
        paths.add(path("config"))
    ref = head.read_bytes().strip()
    if ref.startswith(b"ref: "):
        name = os.fsdecode(ref[5:])
        require(name.startswith("refs/heads/") and ".." not in name and "\n" not in name)
        paths.add(path(name))
    folder = state_path(root, "sdk-events", digest(str(root)))
    for directory in (root, root / ".ozagia", folder.parent.parent, folder):
        paths.update(directory / name for name in ("STOP", "PAUSE"))
    # Watch the nearest existing parent of a packed branch or missing state directory.
    watched = set()
    for target in paths:
        while not target.parent.is_dir():
            require(target != target.parent)
            target = target.parent
        watched.add(target)
    return watched


HANDOFF_PHASES={
    'storage_candidate':'candidate-reconstruction', '_prepare_owned':'candidate-preparation',
    'stage_review':'review-checkout', 'packet':'review-packet', 'candidate_checks':'dependent-checks',
    '_compare_tracking':'tracking', 'transfer':'transfer', 'wake':'assessment', '_watch':'listener',
}


def failure_phase(exc):
    """Return only a known operation name. Never serialize exception text or locals."""
    trace=exc.__traceback__
    phase='listener'
    while trace is not None:
        frame=trace.tb_frame
        if frame.f_globals.get('__name__','').startswith('ozagia.integrations.ozma.'):
            phase=HANDOFF_PHASES.get(frame.f_code.co_name,phase)
        trace=trace.tb_next
    return phase


def watch(root, *, standby=False, handoff_barrier=False, **options):
    with _stable_listener(), owner(root, standby=standby) as checkout:
        if handoff_barrier:
            import select
            require(options.get('once') and options.get('heavy_lock'))
            print('SDK checkout claimed',file=sys.stderr,flush=True)
            require(select.select([sys.stdin],[],[],60)[0] and os.read(sys.stdin.fileno(),32)==b'continue\n')
            options['handoff_report']=True
        try:
            return _watch(checkout, **options)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if handoff_barrier:
                print('SDK handoff phase: '+failure_phase(exc),file=sys.stderr,flush=True)
            raise


def _os_inventory(root, result, checkout, coordinates):
    from . import os_ci
    from ozagia.core.media_delivery import git

    local = result.get("ozmaos") or {}

    def guard():
        for path, rev in (
            (root, result["revision"]),
            (Path(checkout).resolve(strict=True), local["revision"]),
        ):
            require(
                not any(os.path.lexists(p) for p in git_inputs(path) if p.name in ("STOP", "PAUSE"))
            )
            require(git(path, "rev-parse", "HEAD").decode().strip() == rev)

    try:
        require(local.get("status") == "passed")
        report = os_ci.hosted(local["revision"], coordinates, guard)
        evidence = dict(report, status="passed" if report["verified"] else "held")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        evidence = dict(status="held", verified=False, reason=type(exc).__name__)
    return dict(result, os_ci=evidence)


def _secondary_tip(checkout):
    from . import sdk_media

    path = Path(checkout)
    before = path.stat()
    tip = sdk_media.head(path)
    require(os.path.samestat(before, path.stat()))
    return before.st_dev, before.st_ino, tip


def _secondary_inputs(checkout):
    """Watch the nearest existing parent while a dependent checkout is absent."""
    path = Path(checkout).absolute()
    targets = set()
    for candidate in (path, path / ".git", path / ".git/HEAD"):
        while not candidate.parent.is_dir():
            require(candidate != candidate.parent)
            candidate = candidate.parent
        targets.add(candidate)
        if not candidate.is_dir():
            break
    try:
        targets.update(git_inputs(path.resolve(strict=True)))
    except (OSError, subprocess.SubprocessError):
        pass
    return targets


def _plan_input(plan):
    from ozagia.core.consumer_intake import stamp

    path = Path(plan).absolute()
    target = path
    while not target.parent.is_dir():
        require(target != target.parent)
        target = target.parent
    try:
        return target, stamp(path)
    except OSError as exc:
        return target, ("unavailable", exc.errno)


def _intake_inputs(coordinator, checkout, *, prepared_base=False):
    from ozagia.core.media_delivery import git
    import re

    path = Path(coordinator).absolute()
    try:
        base = git(checkout, "rev-parse", "--verify", "HEAD" if prepared_base else "HEAD^1").decode().strip()
        require(re.fullmatch("[a-f0-9]{40}", base))
    except (OSError, subprocess.SubprocessError):
        return ()
    return tuple(
        _plan_input(path / ".git" / name) for name in ("refs/ozagia/review/" + base, "packed-refs")
    )


def _hosted_inputs(hosted):
    from ozagia.core.bootstrap_review import PAIR

    state, plan, _ = hosted
    state = Path(state).absolute()
    controls = [folder / name for folder in (state, state.parent) for name in ("STOP", "PAUSE")]
    return tuple(_plan_input(path) for path in (plan, state / PAIR, *controls))


def _workflow_notice(path, revision):
    """Only a wake hint. The notice cannot supply evidence, commands or a pin."""
    from ozagia.core import consumer_intake as inputs, sdk_tracking_ci as ci

    path = Path(path).absolute()
    try:
        require(
            path.resolve(strict=True) == path
            and path.stat().st_size <= 262144
            and path.parent.stat().st_uid == os.geteuid()
            and not path.parent.stat().st_mode & 0o077
        )
        before = inputs.stamp(path)
        raw = inputs.load(path)
        require(raw and len(raw) <= 262144 and inputs.stamp(path) == before)
        payload = inputs.parse(raw)
        require(
            payload["action"] == "completed"
            and payload["repository"]["full_name"] == "ozmalabs/ozma-sdk"
        )
        run = payload["workflow_run"]
        require(
            run["status"] == "completed"
            and run["event"] == "push"
            and run["head_branch"] == "main"
            and run["head_sha"] == revision
        )
        require(
            type(run["id"]) is int
            and run["id"] > 0
            and type(run["run_attempt"]) is int
            and run["run_attempt"] == 1
        )
        require(
            type(run["workflow_id"]) is int and run["workflow_id"] == ci.WORKFLOWS[run["name"]][0]
        )
        require(run["html_url"] == f"https://github.com/ozmalabs/ozma-sdk/actions/runs/{run['id']}")
        return run["name"], run["id"]
    except (KeyError, TypeError, ValueError, OSError, RecursionError, RuntimeError):
        return None


@contextmanager
def _capacity(binding, stream, *, deadline=None):
    """Wait on the shared file description or cancel on a new input event."""
    import select
    import stat

    if binding is None:
        yield True
        return
    path, identity = binding
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:

        def check():
            require(
                stat.S_ISREG(identity.st_mode)
                and os.path.samestat(identity, os.fstat(fd))
                and os.path.samestat(identity, path.lstat())
            )

        check()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            with subprocess.Popen(
                [
                    "/usr/bin/setpriv",
                    "--pdeathsig",
                    "TERM",
                    "--",
                    "/usr/bin/flock",
                    "--exclusive",
                    str(fd),
                ],
                pass_fds=(fd,),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
            ) as waiter:
                try:
                    timeout = None if deadline is None else max(0, deadline - time.monotonic())
                    ready = select.select([stream, waiter.stdout], [], [], timeout)[0]
                    if not ready or stream in ready:
                        yield False
                        return
                    require(waiter.wait(timeout=5) == 0)
                finally:
                    if waiter.poll() is None:
                        waiter.kill()
            # The waiter and this process share the same open file description.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check()
        yield True
        check()
    finally:
        os.close(fd)


def _await_publication(hosted, stream, binding, paths, verify, retry, *, timeout=1800):
    """Keep checkout ownership, but no capacity, until the missing pair returns."""
    import select

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        verify()
        if any(p.name in ('STOP', 'PAUSE') and os.path.lexists(p) for p in paths):
            return None
        if _hosted_inputs(hosted)[1][1] is not None:
            with _capacity(binding, stream, deadline=deadline) as acquired:
                if acquired and time.monotonic() < deadline:
                    verify()
                    if any(p.name in ('STOP', 'PAUSE') and os.path.lexists(p) for p in paths):
                        return None
                    return retry()
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([stream], [], [], remaining)[0]:
            return None
        require(stream.read(65536))
    return None

def _watch(
    root,
    *,
    media=None,
    ozmaos=None,
    ozagia=None,
    prepare=False,
    review_dir=None,
    reviewer=None,
    coordinator=None,
    discover=False,
    hosted=None,
    os_ci=None,
    workflow_event=None,
    compare_tracking=False,
    portfolio_tracking=False,
    heavy_lock=None,
    once=False,
    wait_publication=False,
    handoff_report=False,
    repair_revision=None,
    bundle_dir=None,
    verify_bundle=False,
    overview_route=None,
    transfer_controls=None,
    lease_comparison=False,
    g08=False,
    schema_packages=None,
    portfolio_readers=None,
):
    """Subscribe before reading HEAD, rearming after a branch or marker change."""
    import select

    root = Path(root).resolve(strict=True)
    require(not compare_tracking or (discover and hosted and prepare))
    require(not portfolio_tracking or compare_tracking)
    require(not wait_publication or (once and discover and hosted))
    require(not verify_bundle or (bundle_dir and ozagia and heavy_lock))
    require(overview_route is None or verify_bundle)
    require(transfer_controls is None or verify_bundle)
    if transfer_controls is not None:
        transfer_controls = Path(transfer_controls).absolute()
        require(transfer_controls.resolve(strict=True) == transfer_controls and transfer_controls.is_dir())
        controls_identity = transfer_controls.lstat()
    binding = None
    if heavy_lock is not None:
        path = Path(heavy_lock).absolute()
        require(path.resolve(strict=True) == path)
        binding = (path, path.lstat())

    if portfolio_readers is not None:
        from .sdk_portfolio_readers import FORMATS, publication_root
        publication = publication_root(portfolio_readers)

    def reader_inputs():
        paths = []
        if schema_packages is not None:
            folder = Path(schema_packages).absolute()
            paths.extend((folder,folder/'STOP',folder/'PAUSE'))
            if portfolio_readers is not None:
                paths.extend(folder / name for name in FORMATS)
        if portfolio_readers is not None:
            versions = [p for p in publication.glob('portfolio-v*') if p.name[11:].isdigit()]
            paths.extend(versions)
            paths.extend(p/'status.md' for p in publication.glob('wave-*')
                         if p.name[5:].isdigit() and not p.is_symlink() and p.is_dir())
            paths.extend(d/n for d in (publication,publication/'ozagia-rounds') for n in ('STOP','PAUSE'))
            if versions:
                folder = max(versions,key=lambda p:int(p.name[11:]))
                if not folder.is_symlink() and folder.is_dir():
                    paths.extend(folder/n for n in ('graph.json','queue.json','review.json','portfolio.json','STOP','PAUSE'))
        return tuple(_plan_input(p) for p in sorted(set(paths)))

    def inputs():
        primary = git_inputs(root, tracking=True) if discover else git_inputs(root)
        if transfer_controls is not None:
            require(os.path.samestat(controls_identity, transfer_controls.lstat()))
            primary = primary | {transfer_controls / n for n in ('STOP', 'PAUSE')}
        if binding:
            primary = primary | {binding[0]}
        secondary = {path for path, _ in reader_inputs()}
        if workflow_event:
            secondary.add(_plan_input(workflow_event)[0])
        if hosted:
            secondary.update(path for path, _ in _hosted_inputs(hosted))
        if portfolio_tracking:
            secondary.update(path for path,_ in _portfolio_inputs(hosted))
        if ozagia and len(ozagia) in (4, 5):
            secondary.add(_plan_input(ozagia[2])[0])
        if coordinator:
            secondary.update(p for p, _ in _intake_inputs(coordinator, root,prepared_base=compare_tracking))
        for checkout in (media, ozmaos, ozagia[0] if ozagia else None, coordinator):
            if checkout is None:
                continue
            secondary.update(_secondary_inputs(checkout))
        return primary, primary | secondary

    last = None
    notices = set()
    notice_tip = None
    while True:
        primary, paths = inputs()
        if any(p.name == "STOP" and os.path.lexists(p) for p in primary):
            return 0
        dirs = {p.parent for p in paths}
        if portfolio_readers is not None and publication.is_dir():
            dirs.add(publication)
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
            "%w%f%0",
            "--no-newline",
            "--",
            *sorted(dirs),
        ]
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"PATH": "/usr/bin", "LC_ALL": "C"},
            bufsize=0,
        ) as proc:
            try:
                for _ in range(3):
                    require(select.select([proc.stderr], [], [], 10)[0])
                    line = proc.stderr.readline()
                    require(line)
                    if line.strip() == b"Watches established.":
                        break
                else:
                    raise ValueError("Git event monitor unavailable")
                if (primary, paths) != inputs():
                    continue
                if any(p.name == "STOP" and os.path.lexists(p) for p in primary):
                    return 0
                if any(p.name == "PAUSE" and os.path.lexists(p) for p in primary):
                    last = None
                else:
                    revision = workers.retention.migration_delivery.original(
                        root, "rev-parse", "--verify", "HEAD"
                    )
                    if discover:
                        head = revision.decode().strip()
                        try:
                            tracking_tip = _portfolio_tip(hosted) if portfolio_tracking else _tracking(root)
                        except (OSError, subprocess.SubprocessError):
                            tracking_tip = None
                        revision = (revision, tracking_tip)
                        if portfolio_tracking:
                            revision=(revision,_portfolio_inputs(hosted))
                        if hosted:
                            revision = (revision, _hosted_inputs(hosted))
                        if workflow_event:
                            notice_revision = tracking_tip if compare_tracking else head
                            if notice_tip != notice_revision:
                                notices.clear()
                                notice_tip = notice_revision
                            notice = _workflow_notice(workflow_event, notice_revision) if notice_revision else None
                            if notice and len(notices) < 16:
                                notices.add(notice)
                            revision = (revision, tuple(sorted(notices)))
                    if ozagia and len(ozagia) in (4, 5):
                        revision = (revision, _plan_input(ozagia[2]))
                    if schema_packages is not None or portfolio_readers is not None:
                        revision = (revision, reader_inputs())
                    for checkout in (media, ozmaos, ozagia[0] if ozagia else None, coordinator):
                        if checkout is None:
                            continue
                        try:
                            tip = _secondary_tip(checkout)
                        except (OSError, subprocess.SubprocessError):
                            tip = None
                        revision = (
                            revision,
                            tip,
                            sorted(
                                str(p)
                                for p in paths - primary
                                if p.name in ("STOP", "PAUSE") and os.path.lexists(p)
                            ),
                        )
                    if coordinator:
                        revision = (
                            revision,
                            tuple(stamp for _, stamp in _intake_inputs(coordinator, root,prepared_base=compare_tracking)),
                        )
                    if revision != last:
                        if wait_publication:
                            initial_plan = _hosted_inputs(hosted)[0]
                        try:
                            with _capacity(binding, proc.stdout) as acquired:
                                if not acquired:
                                    continue
                                check=_listener_guard.get()
                                if check is not None:
                                    check()
                                result = (
                                    wake(root, media=media, ozmaos=ozmaos, ozagia=ozagia,
                                         **({'lease_comparison':True} if lease_comparison else {}),
                                         **({'g08':True} if g08 else {}),
                                         **({'schema_packages':schema_packages} if schema_packages is not None else {}),
                                         **({'portfolio_readers':portfolio_readers} if portfolio_readers is not None else {}),
                                         **({'bundle_dir':bundle_dir} if bundle_dir else {}),
                                         **({'repair_revision':repair_revision} if repair_revision else {}))
                                    if media is not None or ozmaos is not None or ozagia or lease_comparison or g08 or schema_packages is not None or portfolio_readers is not None
                                    else wake(root)
                                )
                                if verify_bundle and (result.get('ozagia') or {}).get('overview_bundle', {}).get('status') == 'review_required':
                                    from . import overview_integration

                                    def current_bundle():
                                        if check is not None:
                                            check()
                                        if transfer_controls is not None:
                                            require(os.path.samestat(controls_identity, transfer_controls.lstat()))
                                        require(not any(os.path.lexists(f) for f in paths if f.name in ('STOP', 'PAUSE')))

                                    try:
                                        result['overview_integration'] = overview_integration.follow(
                                            ozagia[0], result, bundle_dir, current_bundle, route_manifest=overview_route)
                                    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                                        result['overview_integration'] = dict(status='held', reason=type(exc).__name__,
                                                                              acceptance=None, published=False)
                                    if transfer_controls is not None and result['overview_integration']['status'] == 'matched':
                                        from . import overview_transfer
                                        try:
                                            result['overview_transfer'] = overview_transfer.follow(
                                                ozagia[0], bundle_dir, result, transfer_controls, current_bundle)
                                        except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                                            result['overview_transfer'] = dict(status='held', reason=type(exc).__name__,
                                                                               acceptance=None, live_handover=False)
                                if prepare:
                                    if check is not None:
                                        check()
                                    result = _prepare(
                                        root, result, review_dir, reviewer, coordinator
                                    )
                                if handoff_report and result.get('prepared') and media and ozmaos:
                                    result['candidate_checks']=candidate_checks(root,result['prepared'],media,ozmaos,check)
                                if compare_tracking and result.get('prepared'):
                                    result=_compare_tracking(root,result,hosted,portfolio=portfolio_tracking,coordinator=coordinator)
                                elif discover:
                                    result = _discover(root, result, hosted)
                                if os_ci:
                                    result = _os_inventory(root, result, ozmaos, os_ci)
                                if coordinator and 'tracking_comparison' not in result:
                                    from .sdk_coordinator import reconcile

                                    result = reconcile(root, coordinator, result)
                                if check is not None:
                                    check()
                        except PermissionError:
                            if any(
                                p.name in ("STOP", "PAUSE") and os.path.lexists(p)
                                for p in git_inputs(root)
                            ):
                                continue
                            raise
                        if wait_publication and result['status'] == 'passed':
                            tracked = compare_tracking and bool(result.get('prepared'))
                            report = result.get('tracking_comparison' if tracked else 'hosted_ci') or {}
                            if report.get('reason' if tracked else 'error') == 'PublicationUnavailable':
                                pair = _hosted_inputs(hosted)[1][0]

                                def stamps():
                                    return {p: _plan_input(p) for p in paths if p != pair and p.name not in ('STOP','PAUSE') and not p.is_dir()}

                                original = stamps()

                                def verify():
                                    if check is not None:
                                        check()
                                    require(initial_plan == _hosted_inputs(hosted)[0] and original == stamps())
                                    require(workers.retention.migration_delivery.original(root, 'rev-parse', '--verify', 'HEAD').decode().strip() == head)
                                    require((_portfolio_tip(hosted) if portfolio_tracking else _tracking(root)) == tracking_tip)

                                def retry():
                                    if tracked:
                                        updated = _compare_tracking(root, result, hosted, portfolio=portfolio_tracking, coordinator=coordinator)
                                    else:
                                        updated = _discover(root, result, hosted)
                                        if coordinator:
                                            from .sdk_coordinator import reconcile
                                            updated = reconcile(root, coordinator, updated)
                                    verify()
                                    return updated

                                print('SDK evidence missing; waiting for publication', file=sys.stderr, flush=True)
                                try:
                                    updated = _await_publication(hosted, proc.stdout, binding, paths, verify, retry)
                                except (OSError,ValueError,subprocess.SubprocessError) as exc:
                                    if handoff_report:
                                        print(json.dumps(dict(result,publication_interrupted=type(exc).__name__),sort_keys=True),flush=True)
                                    raise
                                result = dict(updated or result, publication_retry=updated is not None)
                                report = result.get('tracking_comparison' if tracked else 'hosted_ci') or {}
                            if report.get('verified') is not True:
                                print(json.dumps(result, sort_keys=True), flush=True)
                                return 2
                        print(json.dumps(result, sort_keys=True), flush=True)
                        if result["status"] != "passed":
                            return 2
                        if once:
                            return 0
                        last = revision
                if (primary, paths) != inputs():
                    continue
                pending = b""
                while True:
                    data = proc.stdout.read(65536)
                    require(data)
                    *events, pending = (pending + data).split(b"\0")
                    require(len(pending) < 65536)
                    if any(Path(os.fsdecode(event)) in paths | dirs for event in events):
                        break
                    if portfolio_readers is not None and any(
                        Path(os.fsdecode(event)).parent == publication
                        and Path(os.fsdecode(event)).name.startswith(('portfolio-v','wave-')) for event in events
                    ):
                        break
            finally:
                if proc.poll() is None:
                    proc.terminate()
