"""Isolated diagnostic replay from a reviewed read-only source projection."""

from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.coverage_probe import change


RUN = """import contextlib,io,json,sys,unittest,traceback
sys.path[:0]=['conformance/suites/core','tools','python','/packages']
spec=json.loads(sys.argv[1])
def flatten(suite):
    for entry in suite:
        if isinstance(entry,unittest.TestSuite):yield from flatten(entry)
        else:yield entry
cases=[]
for module in spec['modules']:
    try:
        __import__(module)
    except Exception as exc:
        print(json.dumps(dict(load_error=type(exc).__name__,module=module)))
        sys.exit(0)
    tests=list(flatten(unittest.defaultTestLoader.loadTestsFromName(module)))
    if not tests or any(not t.id().startswith(module+'.') for t in tests):
        raise ValueError('unavailable test module: '+module)
    cases.extend(tests)
excluded=[t.id() for t in cases if t.id().split('.')[-1] in spec['exclude']]
if sorted(t.split('.')[-1] for t in excluded)!=sorted(spec['exclude']):
    raise ValueError('changed exclusions')
selected=[t for t in cases if t.id() not in excluded]
ids=[t.id() for t in selected]
if not ids or len(ids)!=len(set(ids)):raise ValueError('ambiguous inventory')
with contextlib.redirect_stdout(io.StringIO()):
    class Results(unittest.TextTestResult):
        details=[]
        def record_error(self,test,err):
            frames=traceback.extract_tb(err[2])
            stage='setup' if any(f.name in ('setUp','setUpClass') for f in frames) else 'test'
            self.details.append(dict(test=test.id(),stage=stage,exception=err[0].__name__,
                frames=[[f.filename[6:],f.lineno] for f in frames if f.filename.startswith('/work/')]))
        def addError(self,test,err):
            self.record_error(test,err)
            super().addError(test,err)
        def addSubTest(self,test,subtest,err):
            if err and not issubclass(err[0],test.failureException):
                self.record_error(subtest,err)
            super().addSubTest(test,subtest,err)
    result=unittest.TextTestRunner(stream=io.StringIO(),resultclass=Results).run(unittest.TestSuite(selected))
if result.testsRun!=len(ids) or result.skipped or result.unexpectedSuccesses or result.expectedFailures:
    raise RuntimeError('incomplete suite')
print(json.dumps(dict(count=len(ids),tests=ids,excluded=excluded,details=result.details,
    failures=len(result.failures),failed_tests=[t.id() for t,_ in result.failures],
    errors=[t.id() for t,_ in result.errors])))"""


def run_suite(mounts, modules, exclude, scratch, *, objects=None, overlay=None):
    """Only host-selected directories, module names and explicit exclusions."""
    if (
        not modules
        or len(set(modules)) != len(modules)
        or any(not re.fullmatch("test_[a-z0-9_]+", m) for m in (*modules, *exclude))
        or not set(mounts) <= {"tools", "conformance", "python", "spec", "packages"}
    ):
        raise ValueError("invalid suite scope")
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        cmd = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--dir",
            "/work",
            "--clearenv",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "LC_ALL",
            "C.UTF-8",
        ]
        for key, path in mounts.items():
            cmd.extend(
                [
                    "--ro-bind",
                    str(Path(path).resolve()),
                    "/packages" if key == "packages" else "/work/" + key,
                ]
            )
        if objects:
            git = Path(tmp) / "git"
            (git / "refs/heads").mkdir(parents=True)
            (git / "objects").mkdir()
            (git / "HEAD").write_text("ref: refs/heads/main\n")
            cmd.extend(
                [
                    "--ro-bind",
                    str(git),
                    "/work/.git",
                    "--ro-bind",
                    str(objects),
                    "/work/.git/objects",
                ]
            )
        if overlay:
            name, raw = overlay
            if not re.fullmatch("tools/[a-z0-9_]+[.]py", name):
                raise ValueError("invalid control path")
            override = Path(tmp) / "control.py"
            override.write_bytes(raw)
            cmd.extend(["--ro-bind", str(override), "/work/" + name])
        cmd.extend(
            [
                "--chdir",
                "/work",
                "/usr/bin/python3",
                "-IB",
                "-c",
                RUN,
                json.dumps(dict(modules=modules, exclude=exclude)),
            ]
        )
        return json.loads(subprocess.check_output(cmd, timeout=45))


def diagnose(files, probe, baseline, mounts, scratch):
    """Reproduce an exceptional control against a healthy baseline in the same runner."""
    source = probe["source"]
    if (
        sha256(files[probe["test"]]).hexdigest() != probe["test_sha256"]
        or baseline["errors"]
        or baseline["failures"]
        or not baseline["count"]
    ):
        raise ValueError("invalid baseline")

    def run(overlay=None):
        return run_suite(mounts, probe["modules"], probe["exclude"], scratch, overlay=overlay)

    original = run()
    if (
        original.get("load_error")
        or original["errors"]
        or original["failures"]
        or original["tests"] != baseline["tests"]
    ):
        return dict(status="baseline_error", observation=original)
    control = run((source, change(files[source], probe)))
    if control.get("load_error"):
        return dict(status="control_import_error", observation=control)
    if control["tests"] != original["tests"]:
        raise ValueError("inventory changed")
    kinds = {item["stage"] for item in control["details"]}
    status = (
        "control_setup_error"
        if kinds == {"setup"} and len(control["details"]) == len(control["errors"])
        else "control_test_error"
        if control["errors"]
        else "assertion_failure"
        if control["failures"]
        else "not_reproduced"
    )
    return dict(status=status, baseline_count=original["count"], observation=control)
