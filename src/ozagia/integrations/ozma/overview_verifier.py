"""Reproduce both overview failures, check the candidate and reverse it privately."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

from ozagia.core.consumer_intake import load
from .local_authority import require

TARGET = "REPO_SHAPE.md"
SUITE = "tests/test_repo_shape.py"
CASES = (
    "test_this_repository_check_ignores_a_new_head",
    "test_this_repository_reference_is_stable_and_secret_free",
)


def verify_report(raw, code, baseline):
    require(raw)
    try:
        suite = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise ValueError("invalid overview result") from exc
    cases = list(suite.iter("testcase"))
    require(code == int(baseline) and sorted(c.get("name") for c in cases) == sorted(CASES))
    for case in cases:
        require(not case.findall("skipped") and not case.findall("error"))
        failures = case.findall("failure")
        require(len(failures) == int(baseline))
        if baseline:
            require(
                "assert False is True" in failures[0].get("message", "")
                and "stable_same" in (failures[0].text or "")
            )


def rehearse(root, revision, preview, guard):
    require(
        preview["revision"] == revision
        and preview["status"] == "review_required"
        and preview["file"] == TARGET
        and preview["attempts"] == 1
    )
    guard()
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        repo = folder / "ozagia"
        repo.mkdir()
        env = dict(
            PATH=os.environ["PATH"],
            HOME=temp,
            LC_ALL="C.UTF-8",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_ALLOW_PROTOCOL="file",
            GIT_NO_REPLACE_OBJECTS="1",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            PYTHONPATH=str(repo / "src"),
            PYTHONDONTWRITEBYTECODE="1",
        )

        def git(*args, data=None):
            guard()
            return subprocess.check_output(
                ["git", "-c", "core.hooksPath=/dev/null", *args],
                cwd=repo,
                env=env,
                input=data,
                timeout=60,
                stderr=subprocess.PIPE,
            )

        git("init", "-q", "--template=")
        git("fetch", "--quiet", "--no-tags", "--depth=1", str(root), revision)
        git("checkout", "-q", "--detach", revision)
        target = repo / TARGET
        before = load(target)
        patch = preview["diff"].encode()
        require(before and sha256(before).hexdigest() == preview["base"] and len(patch) <= 524288)
        stats = git("apply", "--numstat", "-z", "-", data=patch).split(b"\0")
        require(
            len(stats) == 2 and stats[1] == b"" and stats[0].split(b"\t")[2:] == [TARGET.encode()]
        )

        def check(changed):
            require(git("rev-parse", "HEAD").decode().strip() == revision)
            require(
                git("status", "--porcelain", "--untracked-files=all")
                == (b" M REPO_SHAPE.md\n" if changed else b"")
            )
            require(sha256(load(target)).hexdigest() == preview["product" if changed else "base"])

        pids = []

        def run(baseline):
            check(not baseline)
            report = folder / ("before.xml" if baseline else "after.xml")
            cmd = [
                sys.executable,
                "-B",
                "-m",
                "pytest",
                "-p",
                "no:cacheprovider",
                "--junitxml",
                str(report),
                *[SUITE + "::" + case for case in CASES],
            ]
            with subprocess.Popen(
                cmd, cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ) as proc:
                try:
                    code = proc.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
                pids.append(proc.pid)
            check(not baseline)
            verify_report(load(report), code, baseline)

        run(True)
        git("apply", "--include=" + TARGET, "-", data=patch)
        run(False)
        git('add', '--', TARGET)
        tree = git('write-tree').decode().strip()
        require(git('diff', '--cached', '--name-only', '-z', revision) == TARGET.encode() + b'\0')
        git('reset', '-q', revision, '--', TARGET)
        check(True)
        git("apply", "--reverse", "--include=" + TARGET, "-", data=patch)
        check(False)
        require(load(target) == before)
        guard()
        return dict(
            status="verified",
            cases=list(CASES),
            baseline_failures=2,
            candidate_passes=2,
            rollback="restored",
            processes=pids,
            product=preview["product"],
            candidate_tree=tree,
            approval=None,
            acceptance=None,
            dispatch_authorized=False,
        )

def compare_repair(root, revision, preview, rehearsal, successor, guard):
    """Match the rehearsed tree against a separately supplied one-file fix."""
    import re
    from ozagia.core.migration_delivery import original

    guard()
    require(re.fullmatch('[a-f0-9]{40}', successor) and successor != revision)
    require(preview['status'] == 'review_required' and preview['revision'] == revision
            and preview['file'] == TARGET and preview['attempts'] == 1)
    require(rehearsal['status'] == 'verified' and rehearsal['rollback'] == 'restored'
            and rehearsal['cases'] == list(CASES) and rehearsal['baseline_failures'] == 2
            and rehearsal['candidate_passes'] == 2 and rehearsal['product'] == preview['product'])
    tree = rehearsal['candidate_tree']
    require(re.fullmatch('[a-f0-9]{40}', tree))
    require(original(root, 'show', '-s', '--format=%H %P %T', successor).decode().split()
            == [successor, revision, tree])
    require(original(root, 'diff', '--no-renames', '--name-only', '-z', revision, successor)
            == TARGET.encode() + b'\0')
    for ref, key in [(revision, 'base'), (successor, 'product')]:
        require(original(root, 'ls-tree', ref, '--', TARGET).startswith(b'100644 blob '))
        require(sha256(original(root, 'show', ref + ':' + TARGET)).hexdigest() == preview[key])
    guard()
    return dict(status='matched', base=revision, revision=successor, tree=tree,
                product=preview['product'], approval=None, acceptance=None, dispatch_authorized=False)
