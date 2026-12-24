"""Run pinned local SDK dependents after an exact supervised merge comparison."""

import os
from pathlib import Path
import re
import subprocess

from ozagia.core.migration_delivery import original
from . import sdk_events
from .local_authority import require


def pinned(target):
    path, pin = target
    root = Path(path).absolute()
    require(
        root.resolve(strict=True) == root and root.is_dir() and re.fullmatch("[a-f0-9]{40}", pin)
    )
    identity = root.lstat()

    def guard():
        require(os.path.samestat(identity, root.lstat()) and root.resolve(strict=True) == root)
        require(
            not any(
                os.path.lexists(d / n) for d in (root, root / ".ozagia") for n in ("STOP", "PAUSE")
            )
        )
        require(original(root, "rev-parse", "--verify", "HEAD").decode().strip() == pin)

    guard()
    return root, guard


def compare_integration(root, candidate, revision, guard, *, source=None):
    from . import sdk_integration
    from ozagia.core.work_generation import digest

    checkout = root
    if source is not None:
        root = source
    base = candidate["base"]
    require(
        re.fullmatch("[a-f0-9]{40}", revision) and revision not in (base, candidate["candidate"])
    )
    guard()
    require(
        original(root, "rev-list", "--parents", "-n", "1", revision).decode().split()
        == [revision, base]
    )
    tree = original(root, "rev-parse", revision + "^{tree}").decode().strip()
    require(tree == candidate["tree"])
    path = sdk_events.SUPPLEMENT
    require(
        original(
            root,
            "diff",
            "--no-ext-diff",
            "--no-renames",
            "--ignore-submodules=none",
            "--name-only",
            "-z",
            base,
            revision,
        )
        == path.encode() + b"\0"
    )
    local = candidate["local"]
    match = local["readback"]
    assessment = candidate["assessment"]
    require(
        match["base"] == local["rollback_revision"] == base
        and match["integrated_tree"] == tree
        and match["path"] == path
        and match["revision"] == candidate["candidate"]
    )
    require(
        sdk_integration.case.checksum(original(root, "show", revision + ":" + path))
        == match["product"]
    )
    stored = sdk_integration.candidate_readback(
        checkout, match, local["storage"]["tests"], assessment["detected"], None
    )
    require(
        stored
        and stored["commit"] == candidate["candidate"]
        and stored["assessment_digest"] == digest(assessment)
    )
    guard()
    return dict(
        status="matched",
        revision=revision,
        base=base,
        tree=tree,
        private_candidate=stored,
        acceptance=None,
        dispatch_authorized=False,
        published=False,
    )


class PublicationUnavailable(ValueError):
    """The portfolio watcher has not published its current evidence pair."""


def historical_comparison(match, coordinates, guard):
    """Bind a paired branch and push capture to an already compared private tree."""
    from .sdk_history_check import compare

    guard()
    require(match['status'] == 'matched')
    report = compare(*coordinates)
    guard()
    delivery, = [row for row in report['deliveries'] if row['ci']['revision'] == match['revision']]
    require(delivery['base'] == match['base'] and delivery['tree'] == match['tree']
            and delivery['ci']['verified'] is True and 'branch_checks' in delivery
            and delivery['branch_checks']['revision'] == delivery['head'])
    return dict(status='matched', scope=report['scope'], manifest=report['manifest'],
                delivery=delivery, private_commit=match['private_candidate']['commit'],
                live_handover=False, approval=None, acceptance=None, dispatch_authorized=False)


def hosted_comparison(match, coordinates, guard):
    from ozagia.core import sdk_tracking_ci, consumer_intake
    from ozagia.core.bootstrap_review import PAIR

    state, plan, pin = coordinates
    state = Path(state).absolute()
    plan = Path(plan).absolute()
    require(
        match["status"] == "matched"
        and state.resolve(strict=True) == state
        and plan.resolve(strict=True) == plan
    )
    identity = state.stat()
    stamp = consumer_intake.stamp(plan)
    require(stamp is not None and state.is_dir())
    publication = consumer_intake.stamp(state / PAIR)

    def check(tip):
        guard()
        require(
            tip == match["revision"]
            and os.path.samestat(identity, state.lstat())
            and consumer_intake.stamp(plan) == stamp
        )
        require(
            not any(
                os.path.lexists(d / n)
                for d in (state, state.parent, plan.parent)
                for n in ("STOP", "PAUSE")
            )
        )
        if publication is None or consumer_intake.stamp(state / PAIR) != publication:
            sdk_tracking_ci.reviewed_input(
                consumer_intake.parse(consumer_intake.load(plan)), pin, tip
            )
            raise PublicationUnavailable()

    check(match["revision"])
    report = sdk_tracking_ci.hosted(state, plan_path=plan, pin=pin, check_local=check)
    check(report["revision"])
    require(
        report["verified"] is True
        and report["review_digest"] == pin
        and not report["failures"]
        and report["dispatch_authorized"] is False
        and report["acceptance"] is None
    )
    return dict(
        report,
        status="passed",
        tree=match["tree"],
        private_commit=match["private_candidate"]["commit"],
    )


def resume_hosted(dependent, targets, coordinates, checkpoint, capacity, directories):
    """Wait without capacity; recheck the retained candidate before one readback."""
    import select
    import time
    from ozagia.core.bootstrap_review import PAIR
    from ozagia.core.consumer_intake import InputChanged

    holds = dependent["holds"].copy()
    require(holds["sdk_hosted"]["reason"] == "PublicationUnavailable")
    event = dependent["checks"]
    state, plan = (Path(p).absolute() for p in coordinates[:2])
    try:
        root, check_sdk = pinned(targets[0])
        watched = set(directories) | {state, state.parent, plan.parent, root, root / ".ozagia"}
        identities = {d: d.lstat() for d in watched}

        def check():
            checkpoint()
            check_sdk()
            for d, identity in identities.items():
                require(d.resolve(strict=True) == d and os.path.samestat(identity, d.lstat()))
                require(not any(os.path.lexists(d / name) for name in ("STOP", "PAUSE")))

        check()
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
                *sorted(watched),
            ],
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
                check()
                deadline = time.monotonic() + 1800
                while not os.path.lexists(state / PAIR):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
                        raise TimeoutError("portfolio publication absent")
                    notice = proc.stdout.readline()
                    require(notice and b"SELF" not in notice)
                    check()
            finally:
                proc.terminate()
        with capacity(), sdk_events.owner(root):
            check()
            previous = event["sdk_integration"]
            require(
                compare_integration(root, event["prepared"], previous["revision"], check)
                == previous
            )
            report = hosted_comparison(previous, coordinates, check)
            check()
            for key, target in zip(("media", "ozmaos"), targets[1:]):
                if target and key not in holds:
                    pinned(target)
            event = dict(event, sdk_hosted=report)
            del holds["sdk_hosted"]
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        InputChanged,
        subprocess.SubprocessError,
    ) as exc:
        holds["sdk_hosted"] = dict(holds["sdk_hosted"], reason=type(exc).__name__)
    return dict(
        dependent,
        checks=event,
        holds=holds,
        status="held" if holds else "passed",
        publication_retry=True,
    )


def run(
    merged,
    sdk,
    media,
    os_target,
    checkpoint,
    *,
    prepare=False,
    integrated=None,
    hosted=None,
    history=None,
    os_runs=(),
):
    require(not os_runs or os_target is not None)
    require(len(os_runs) <= 2 and len({row[1] for row in os_runs}) == len(os_runs))
    require(integrated is None or prepare)
    require(hosted is None or integrated is not None)
    require(history is None or integrated is not None)
    held = dict(status="held", acceptance=None, dispatch_authorized=False, live_handover=False)
    if merged.get("local_tests", {}).get("status") != "matched":
        return dict(held, reason="merge tests unavailable")
    checkpoint()
    root, check_sdk = pinned(sdk)
    options = {}
    guards = {}
    holds = {}
    pins = {}
    for key, target in [("media", media), ("ozmaos", os_target)]:
        if target is None:
            continue
        try:
            options[key], guards[key] = pinned(target)
            pins[key] = target[1]
        except (OSError, ValueError, subprocess.SubprocessError):
            holds[key] = dict(held, reason="checkout unavailable or changed")

    def guard():
        checkpoint()
        check_sdk()

    with sdk_events.owner(root):
        guard()
        event = sdk_events.wake(root, checkpoint=guard, pins=pins, **options)
        guard()
        require(
            event["revision"] == sdk[1]
            and event["status"] == "passed"
            and event["task"] == "verify"
            and event.get("consumer")
            and (event.get("storage") or {}).get("status") == "passed"
        )
        if prepare:
            # Only results established during this invocation may feed comparison.
            event = {k:v for k,v in event.items() if k not in (
                'prepared', 'sdk_integration', 'sdk_history', 'sdk_hosted')}
            try:
                from . import sdk_integration, sdk_storage_verifier

                def stopped():
                    guard()
                    return any(
                        os.path.lexists(p)
                        for p in sdk_events.git_inputs(root)
                        if p.name in ("STOP", "PAUSE")
                    )

                require(not stopped())
                candidate = sdk_integration._prepare_owned(
                    root, review=sdk_storage_verifier.review, stopped=stopped, event=event
                )
                guard()
                local = candidate["local"]
                require(
                    candidate["base"] == sdk[1] == local["rollback_revision"]
                    and candidate["tree"] == local["readback"]["integrated_tree"]
                    and candidate["assessment"]["verified"] is True
                    and local["published"] is False
                )
                event = dict(event, prepared=candidate)
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                holds["preparation"] = dict(held, reason=type(exc).__name__)
            if integrated is not None:
                try:
                    event = dict(
                        event,
                        sdk_integration=compare_integration(
                            root, event["prepared"], integrated, guard
                        ),
                    )
                except (
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    subprocess.SubprocessError,
                ) as exc:
                    holds["sdk_integration"] = dict(held, reason=type(exc).__name__)
                if history is not None:
                    from ozagia.core.consumer_intake import InputChanged

                    try:
                        event = dict(event, sdk_history=historical_comparison(
                            event['sdk_integration'], history, guard))
                    except (OSError, ValueError, TypeError, KeyError, IndexError,
                            InputChanged, subprocess.SubprocessError) as exc:
                        holds['sdk_history'] = dict(held, reason=type(exc).__name__)
                if hosted is not None:
                    from ozagia.core.consumer_intake import InputChanged

                    try:
                        event = dict(
                            event,
                            sdk_hosted=hosted_comparison(event["sdk_integration"], hosted, guard),
                        )
                    except (
                        OSError,
                        ValueError,
                        TypeError,
                        KeyError,
                        IndexError,
                        InputChanged,
                        subprocess.SubprocessError,
                    ) as exc:
                        holds["sdk_hosted"] = dict(held, reason=type(exc).__name__)
        if os_runs:
            from . import os_ci

            reports = {}
            for coordinates in os_runs:
                kind = coordinates[1]
                require(kind in ("push", "pull_request"))
                try:

                    def check_os():
                        guard()
                        guards["ozmaos"]()
                        require(
                            event["ozmaos"]["status"] == "passed"
                            and event["ozmaos"]["revision"] == os_target[1]
                        )

                    check_os()
                    report = os_ci.hosted(os_target[1], coordinates, check_os)
                    check_os()
                    require(report["revision"] == os_target[1] and report["event"] == kind)
                    reports[kind] = dict(report, status="passed" if report["verified"] else "held")
                except (
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    subprocess.SubprocessError,
                ) as exc:
                    reports[kind] = dict(held, reason=type(exc).__name__)
                if reports[kind]["status"] != "passed":
                    holds["os_" + kind] = dict(held, reason="OS workflow incomplete")
            event = dict(event, os_runs=reports)
        for key, check in guards.items():
            try:
                check()
                row = event[key]
                require(row["status"] == "passed")
                if key == "media":
                    require(row["controller"] == media[1] and row["delivery"]["status"] == "passed")
                    if (row.get('edition') or {}).get('status') != 'passed':
                        holds['controller_edition'] = dict(held, reason='controller edition comparison incomplete')
                else:
                    require(row["revision"] == os_target[1])
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                holds[key] = dict(held, reason="dependent check incomplete")
        guard()
    return dict(
        held,
        status="held" if holds else "passed",
        merge=merged["merge"],
        test_inventory=merged["local_tests"]["inventory"],
        checks=event,
        holds=holds,
    )
