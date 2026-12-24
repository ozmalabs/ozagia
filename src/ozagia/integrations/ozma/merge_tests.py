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


def execute(root, merged, base, head, recheck, *, route_manifest=None, native_fixtures=None):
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
        git("fetch", "--quiet", "--no-tags", "--depth=2", str(root), revision)
        git("checkout", "-q", "--detach", revision)

        def clean():
            require(
                git("show", "-s", "--format=%H %P %T", "HEAD").split()
                == [revision, base, head, merged["tree"]]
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
                 '--integrated','--json','--python',sys.executable],
                cwd=folder,env=test_env,stderr=subprocess.PIPE,timeout=350,
            )
        finally:
            if native_fixtures is not None:
                verify_native()
        if route_manifest is not None:
            check_route()
        clean()
        return output
