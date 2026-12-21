"""Run a private SDK repair and dependent regression using OzmaDelta governed work orders."""
from hashlib import sha256
import io
import json
from pathlib import Path
import select
import sqlite3
import subprocess
import tarfile
import tempfile

from ozagia.core import delta_portfolio as portfolio, sdk_minimum
from ozagia.core.delta_portfolio import REV, require
from ozagia.core.renewal_review import _unique
from ozagia.core.work_generation import digest
from ozagia.edit import txn

KIND = 'ozmadelta-sdk-order-v1'
WORKER = Path(__file__).with_name('delta_order_worker.py')
FILE = 'conformance/suites/python/test_delta_evolution.py'
SOURCE = '3d32a3c6837f883d850032243a7c568ffca05f344888de0fd346b0822fb3a0f7'
TARGET = 'c4faac222e084e78e94c49bc8c1ceeb969abb98a75e9b951a53175c5d86a2cad'
PATCH = '193beed83e9f8fead39481eb4ea5a10d6c6f8e862475ff9e628538a587e9dc92'
SPEC = dict(revision=REV, repair=dict(revision=REV, source=SOURCE, product=TARGET, patch=PATCH),
            regression=dict(product=TARGET, minimum_passes=1, optional_skips=1, enabled_passes=2),
            outcomes=dict(repair='Guard only the optional delegation test',
                          regression='Verify minimum Python and delegation with signing available'))
SANDBOX = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
           '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
           '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--chdir', '/tmp']
TEST = '''import json,sys,unittest
sys.path[:0]=['/sdk','/tmp']
import test_delta_evolution as module
class Results(unittest.TestResult):
    def addSuccess(self,test): passed.append(test.id())
passed=[]
suite=unittest.defaultTestLoader.loadTestsFromModule(module)
result=Results();suite.run(result)
print(json.dumps(dict(count=result.testsRun,passed=passed,skips=[(t.id(),s) for t,s in result.skipped],
    errors=[(t.id(),s.splitlines()[-1]) for t,s in result.errors], failures=len(result.failures))))'''


def run_tests(root, path, minimum):
    cmd = [*SANDBOX, '--ro-bind', root / 'python', '/sdk', '--ro-bind', path, '/tmp/test_delta_evolution.py']
    if minimum:
        home = (Path.home() / '.local/share/uv/python/cpython-3.11.17-linux-x86_64-gnu').resolve(strict=True)
        executable = home / 'bin/python3.11'
        cmd.extend(['--ro-bind', home, '/minimum', '/minimum/bin/python3.11'])
    else:
        executable = Path('/usr/bin/python3')
        cmd.append(str(executable))
    require(sha256(executable.read_bytes()).hexdigest() == sdk_minimum.PYTHON['3.11.17' if minimum else '3.12.3'])
    return json.loads(subprocess.check_output([*cmd, '-IB', '-c', TEST], timeout=20), object_pairs_hook=_unique)


def order(root, state, phase, effect=None):
    cmd = [*SANDBOX, '--ro-bind', root / 'python', '/sdk', '--bind', state, '/state',
           '--ro-bind', WORKER, '/order.py', '/usr/bin/python3', '-IB', '/order.py', phase]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
        def receive():
            if not select.select([proc.stdout], [], [], 25)[0]:
                raise TimeoutError('SDK work order timeout')
            return json.loads(proc.stdout.readline(200000), object_pairs_hook=_unique)

        try:
            proc.stdin.write(json.dumps(SPEC, sort_keys=True).encode() + b'\n')
            if effect:
                request = receive()
                require(request['phase'] == phase)
                db = sqlite3.connect((state / 'queue').as_uri() + '?mode=ro', uri=True)
                try:
                    active = db.execute("SELECT attempt,capability FROM work WHERE status='running'").fetchall()
                    require(active == [(request['attempt'], phase)])
                finally:
                    db.close()
                result = effect()
                require(digest(result) == digest(SPEC[phase]))
                proc.stdin.write(json.dumps(result).encode() + b'\n')
            response = receive()
            require(proc.wait(timeout=10) == 0 and not proc.stdout.read())
            if effect:
                require(all(response[k] == request[k] for k in ('attempt', 'baseline')))
            return response
        finally:
            if proc.poll() is None:
                proc.kill()


def run(repo, scratch):
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        tmp = Path(folder).resolve()
        root, state = tmp / 'sdk', tmp / 'state'
        state.mkdir()
        raw = portfolio.original(repo, 'archive', REV, '--', 'python/ozma_sdk')
        require(sha256(raw).hexdigest() == portfolio.ARCHIVE)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            tar.extractall(root, filter='data')
        path = root / FILE
        path.parent.mkdir(parents=True)
        path.write_bytes(portfolio.original(repo, 'show', REV + ':' + FILE))
        source = txn.read_source(root, FILE, suffixes=('.py',), max_bytes=20000, error_cls=ValueError)
        txn.check_base(source, SOURCE, ValueError)
        prefix = 'test_delta_evolution.Evolution.test_'
        test, other = prefix + 'delegation', prefix + 'history_and_replanning'
        before = run_tests(root, path, True)
        require(before == dict(count=2, passed=[other], skips=[], failures=0,
                               errors=[[test, "ModuleNotFoundError: No module named 'cryptography'"]]))
        report = dict(before=before)

        def edit():
            text = source.text.replace('import tempfile', 'import importlib.util\nimport tempfile', 1).replace(
                '    def test_delegation(self):',
                "    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional cryptography')\n"
                '    def test_delegation(self):', 1)
            require(sha256(txn.encode_text(source, text)).hexdigest() == TARGET)
            txn.write_source(root, source, text, error_cls=ValueError)
            original = tmp / 'original'
            original.write_bytes(source.raw)
            diff = subprocess.run(['git', 'diff', '--no-index', '--full-index', '--no-color', '--no-ext-diff',
                                   'original', 'sdk/' + FILE], cwd=tmp, capture_output=True, timeout=10,
                                  env=dict(PATH='/usr/bin', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null'))
            require(diff.returncode == 1 and not diff.stderr)
            patch = diff.stdout.replace(b'a/original', ('a/' + FILE).encode()).replace(b'b/sdk/', b'b/')
            report['patch'] = patch.decode()
            return dict(revision=REV, source=source.sha256, product=sha256(path.read_bytes()).hexdigest(),
                        patch=sha256(patch).hexdigest())

        def regression():
            minimum = run_tests(root, path, True)
            enabled = run_tests(root, path, False)
            require(minimum == dict(count=2, passed=[other], errors=[], failures=0,
                                    skips=[[test, 'optional cryptography']])
                    and enabled == dict(count=2, passed=[test, other], errors=[], failures=0, skips=[]))
            report.update(minimum=minimum, enabled=enabled)
            return dict(product=sha256(path.read_bytes()).hexdigest(), minimum_passes=len(minimum['passed']),
                        optional_skips=len(minimum['skips']), enabled_passes=len(enabled['passed']))

        report['repair'] = order(root, state, 'repair', edit)
        report['regression'] = order(root, state, 'regression', regression)
        report['reopen'] = order(root, state, 'reopen')
        return dict(report, **portfolio.LIMITS)
