"""Run the exported SDK lease patch on the minimum Python and the system Python."""
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from ozagia.core import migration_delivery, sdk_delta, sdk_expiry, sdk_integration, sdk_lease_review
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

KIND = 'sdk-lease-minimum-v1'
RESULT = '4a307b71079b74d520880f728ee76e352afb704c27eb8b93c615a9acb85c9d3d'
ARCHIVE = '92f32044f2d3f852dfa292fc1614b0dddb833967705a0fb41388f6fe5b9bb166'
PYTHON = {'3.11.17': '2727341bc9512c124e1741a69b995657320a74a0e4a03f6dc67d83e9332e123a',
          '3.12.3': '6aadb2fdb67d93edade833a074619e6be6b060d25ef47b0cebb6f0aa952bd410'}
RUN = '''import json,platform,sqlite3,sys,unittest
from contextlib import closing
from pathlib import Path
sys.path[:0]=['/sdk/python','/sdk/conformance/suites/python']
from ozma_sdk.delta_lease import Leases
import test_delta_lease

class Independent(unittest.TestCase):
    def test_read_lock(self): self.exercise('BEGIN')
    def test_write_lock(self): self.exercise('BEGIN IMMEDIATE')
    def exercise(self, begin):
        db=Path('/tmp')/self._testMethodName
        now=[10]
        def reopen(): return Leases(db,clock=lambda:now[0])
        client=reopen()
        first=client.acquire('a','initial',5)
        other=client.acquire('b','other',40)
        now[0]=15
        with closing(sqlite3.connect(db)) as blocker:
            blocker.execute(begin)
            blocker.execute('SELECT scope FROM active_leases').fetchall()
            with self.assertRaisesRegex(ValueError,'retirement pending'):
                client.check(first)
            self.assertEqual(blocker.execute('SELECT count(*) FROM active_leases').fetchone(),(2,))
        with self.assertRaisesRegex(ValueError,'stale or expired') as denied:
            reopen().check(first)
        self.assertNotIn('pending',str(denied.exception))
        with closing(sqlite3.connect(db)) as reader:
            self.assertEqual(reader.execute('SELECT scope FROM active_leases').fetchall(),[('b',)])
            self.assertEqual(reader.execute('SELECT fence FROM lease_fences WHERE scope=?',('a',)).fetchone(),(1,))
        now[0]=11
        client=reopen()
        with self.assertRaises(ValueError):client.fenced(first,lambda _: self.fail('retired effect'))
        second=client.acquire('a','next',10)
        self.assertEqual(second.fence,2)
        self.assertTrue(client.check(other))
        client.release(second)
        self.assertEqual(reopen().acquire('a','initial',5).fence,3)

class Results(unittest.TestResult):
    def __init__(self):super().__init__();self.passed=[]
    def addSuccess(self,test):self.passed.append(test.id())
suite=unittest.defaultTestLoader.loadTestsFromModule(test_delta_lease)
if sys.argv[1]=='candidate':suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(Independent))
result=Results();suite.run(result)
print(json.dumps(dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,tests=sorted(result.passed),
                      failures=[t.id() for t,_ in result.failures],errors=[t.id() for t,_ in result.errors])))
if not result.wasSuccessful() or len(result.passed)!=result.testsRun:raise SystemExit(1)'''


def execute(tmp, version, phase):
    cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
           '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
           '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--chdir', '/tmp', '--ro-bind', tmp, '/sdk']
    if version == '3.11.17':
        root = (Path.home() / '.local/share/uv/python/cpython-3.11.17-linux-x86_64-gnu').resolve(strict=True)
        executable = root / 'bin/python3.11'
        cmd.extend(['--ro-bind', root, '/minimum', '/minimum/bin/python3.11'])
    else:
        executable = Path('/usr/bin/python3')
        cmd.append(str(executable))
    sdk_integration.require(sha256(executable.read_bytes()).hexdigest() == PYTHON[version])
    return subprocess.run([*cmd, '-IB', '-c', RUN, phase], capture_output=True, timeout=60)


def compare(repo, state, link):
    sdk_integration.require(sdk_lease_review.current(state, dict(snapshot=migration_delivery.V76, lease_review=link)))
    patch = _read(state, link['file'])
    sdk_integration.require(sha256(patch).hexdigest() == sdk_lease_review.PATCH)
    raw = migration_delivery.original(repo, 'archive', sdk_delta.REV, '--', 'python/ozma_sdk/__init__.py', *sdk_expiry.BASE)
    sdk_integration.require(sha256(raw).hexdigest() == ARCHIVE)
    results = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            sdk_integration.require(all(m.isfile() or m.isdir() for m in archive))
            archive.extractall(tmp, filter='data')
        for phase in ('baseline', 'candidate'):
            if phase == 'candidate':
                subprocess.run(['git', 'apply', '--whitespace=error', '-'], input=patch, cwd=tmp, check=True,
                               env=dict(PATH='/usr/bin', GIT_CEILING_DIRECTORIES=str(state.resolve()),
                                        GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1'), timeout=10)
            results[phase] = {}
            for version in PYTHON:
                proc = execute(tmp, version, phase)
                proc.check_returncode()
                results[phase][version] = json.loads(proc.stdout)
    validate(results)
    return results


def validate(results):
    if digest(results) != RESULT:
        raise ValueError('unexpected SDK minimum interpreter results')


def scope():
    return [ARCHIVE, PYTHON, sdk_lease_review.PATCH, digest(Path(__file__).read_text())]


def summary(key):
    return dict(record=key, revision=sdk_delta.REV, tree=sdk_integration.TREE,
                versions={'3.11.17': '3.53.1', '3.12.3': '3.45.1'}, baseline_per_version=4,
                candidate_per_version=11, scope='isolated Python and SQLite only', **sdk_expiry.LIMITS)


def register(work, stages, member):
    if work.snapshot != migration_delivery.V76 or 'sdk_integration' not in stages:
        return
    link = stages['lease_review']
    integration = stages['sdk_integration']['record']
    sdk_integration.require(digest(work.results[integration]) == sdk_integration.RESULT)
    key = work.add('ozma-sdk', KIND, scope(), lambda: compare(Path(member['root']), work.state, link),
                   parents=[link['record'], integration], heavy=True)
    if key in work.results:
        validate(work.results[key])
        stages['sdk_minimum'] = summary(key)


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    patch, integration = (queue[k]['record'] for k in ('lease_review', 'sdk_integration'))
    parents = {patch: read(patch, sdk_lease_review.CHECK)['digest'],
               integration: read(integration, sdk_integration.KIND)['digest']}
    sdk_integration.require(parents == {patch: sdk_lease_review.RESULT, integration: sdk_integration.RESULT})
    binding = dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76, inputs=digest(scope()), parents=parents)
    key = digest(binding)
    row = read(key, KIND)
    sdk_integration.require(digest(row['scope']) == key and row['digest'] == RESULT
                            and all(digest(src.get('sdk_minimum')) == digest(summary(key)) for src in (stages, queue)))
    validate(row['result'])
