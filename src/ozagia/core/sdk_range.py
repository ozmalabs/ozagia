"""Rebuild the private lease review range and reconcile direct module test links."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from ozagia.core import migration_delivery, sdk_delta, sdk_expiry, sdk_integration, sdk_lease_review, sdk_minimum
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

KIND = 'sdk-lease-range-v1'
STATIC = '32004613b89a966405010b6419126d6133391672a69850cb88e00efea05067a9'
RESULT = '74bdfecccd1b8650fbce7b5e07284adad3e993928e8e5e582d94cd1e40eca7f9'
BRANCH = 'review/lease-retirement'
CONFIG = '''[index]
source_dirs = ["python", "tools", "examples", "rust"]
test_dirs = ["conformance/suites", "tests"]
import_roots = ["python", "tools"]
'''
BUILD = '''import sys
from ozagia.core.memory import build_index
build_index(sys.argv[1], sys.argv[2], include_docs='none')'''


def require(ok):
    if not ok:
        raise ValueError('inconsistent SDK lease range review')


def reconcile(report, graph, head, executed):
    plan = report['test_plan']
    require(report['base_commit'] == sdk_delta.REV and report['head_commit'] == head
            and report['preflight']['ok'] is True and report['graph']['freshness'] == 'fresh'
            and report['graph']['snapshot_head'] == head and report['findings'] == []
            and report['model_review']['status'] == 'not_run' and report['tests_executed'] is False
            and plan['fallback_used'] is False and plan['counts']['cap_exceeded'] is False
            and sorted(plan['changed_files']) == sorted(sdk_expiry.BASE))
    nodes = {n['id']: n for n in graph['nodes']}
    linked = []
    for edge in graph['edges']:
        if edge['type'] != 'tests_module' or nodes[edge['tgt']]['key'] != 'file:python/ozma_sdk/delta_lease.py':
            continue
        node = nodes[edge['src']]
        path = node['attrs']['file']
        require(node['type'] == 'Test' and path in plan['selected_files']
                and Path(path).parent == Path('conformance/suites/python'))
        linked.append(Path(path).stem + '.' + node['attrs']['qualname'])
    require(len(linked) == len(set(linked)) and set(linked) == {
        name for name in executed if name.startswith(('test_delta_lease.', 'test_delta_operations.'))})
    selected = sorted(plan['selected_files'])
    covered = {'conformance/suites/python/' + name.split('.')[0] + '.py' for name in executed}
    return dict(base=sdk_delta.REV, tree=sdk_integration.TREE, patch=sdk_lease_review.PATCH,
                linked=sorted(linked), selected=selected, without_execution_record=sorted(set(selected) - covered),
                findings=[], caller_coverage=None, scope='isolated static range review', **sdk_expiry.LIMITS)


SUITE = '''import json,sys,unittest,io
from pathlib import Path
sys.path[:0]=['/work/python','/packages']
class Results(unittest.TextTestResult):
    def addSuccess(self,test):
        super().addSuccess(test)
        passed.append(test.id())
passed=[]
suite=unittest.TestSuite()
for path in json.load(sys.stdin):
    p=Path(path)
    suite_dir=str(p.parent.resolve())
    sys.path.insert(0,suite_dir)
    module=__import__(p.stem)
    if p.stem=='test_infrastructure':
        for cls in vars(module).values():
            if isinstance(cls,type) and issubclass(cls,unittest.TestCase) and hasattr(cls,'test_real_apply'):
                cls.test_real_apply=unittest.skip('Terraform apply excluded')(cls.test_real_apply)
    suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
    sys.path[:]=[entry for entry in sys.path if entry is not suite_dir]
out=io.StringIO()
result=unittest.TextTestRunner(stream=out,resultclass=Results).run(suite)
if result.failures or result.testsRun!=len(passed)+len(result.skipped)+len(result.errors):
    print(out.getvalue()[-4000:],file=sys.stderr)
    raise SystemExit(1)
print(json.dumps(dict(passed=sorted(passed),skipped=sorted((t.id(),why) for t,why in result.skipped),
                     errors=sorted(t.id() for t,_ in result.errors))))'''


def selected_tests(root, packages, selected, *, repaired=False):
    cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
           '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
           '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--setenv', 'PATH', '/usr/bin',
           '--setenv', 'HOME', '/tmp', '--setenv', 'OPENSSL_CONF', '/dev/null',
           '--setenv', 'LC_ALL', 'C.UTF-8', '--ro-bind', root, '/work',
           '--ro-bind', packages, '/packages', '--chdir', '/work', '/usr/bin/python3', '-IB', '-c', SUITE]
    require(all(path.startswith('conformance/suites/') and Path(path).name.startswith('test_')
                and Path(path).suffix == '.py' and '..' not in Path(path).parts for path in selected))
    proc = subprocess.run(cmd, input=json.dumps(selected).encode(), capture_output=True, timeout=150, check=True)
    result = json.loads(proc.stdout)
    if repaired:
        require(not result['errors'] and 'test_ozma_s3.Visibility.test_rclone' in result['passed'])
        return result
    require(result['errors'] == ['test_ozma_s3.Visibility.test_rclone'] and b'StatusCode: 501' in proc.stderr)
    return dict(result, rclone_status=501)


S3 = 'python/ozma_sdk/ozma_s3.py'
TEST = 'conformance/suites/python/test_ozma_s3.py'
CONTROL = '''    def test_get_object_operation_hint(self):
        self.store.create('sample')
        self.store.put('sample', 'a', b'keep')
        with server(self.store) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                for method, path, status in [
                    ('GET', 'a?x-id=GetObject', 200),
                    ('GET', 'a?x-id=DeleteObject', 501),
                    ('GET', 'a?x-id=GetObject&x-id=GetObject', 501),
                    ('GET', 'a?x-id=GetObject&versionId=1', 501),
                    ('GET', '?x-id=GetObject', 501),
                    ('DELETE', 'a?x-id=GetObject', 501),
                    ('GET', 'a', 200),
                ]:
                    conn = HTTPConnection('127.0.0.1', http.server_port, timeout=5)
                    try:
                        conn.request(method, '/sample/' + path)
                        response = conn.getresponse()
                        self.assertEqual(response.status, status, path)
                        if status == 200:
                            self.assertEqual(response.read(), b'keep')
                    finally:
                        conn.close()
            finally:
                http.shutdown()
                thread.join()

'''


def supplement(root):
    for path, anchor, addition in [
        (S3, '        params = dict(pairs)\n',
         "        # The AWS SDK used by rclone adds this operation hint to object reads.\n"
         "        if key and self.command == 'GET' and query == 'x-id=GetObject':\n"
         "            pairs = []\n"),
        (TEST, '    def test_http_fail_closed(self):\n', CONTROL),
    ]:
        source = (root / path).read_text()
        require(source.count(anchor) == 1)
        (root / path).write_text(source.replace(anchor, addition + anchor))


def review(repo, state, link, integration, packages):
    require(digest(integration) == sdk_integration.RESULT and sdk_lease_review.current(
        state, dict(snapshot=migration_delivery.V76, lease_review=link)))
    patch = _read(state, link['file'])
    require(sha256(patch).hexdigest() == sdk_lease_review.PATCH)
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        root = tmp / 'sdk'
        root.mkdir()
        config = tmp / 'index.toml'
        config.write_text(CONFIG)
        graph = tmp / 'graph.json'
        env = dict(PATH='/usr/bin', HOME=str(tmp), TMPDIR=str(tmp), GIT_CONFIG_NOSYSTEM='1',
                   GIT_CONFIG_GLOBAL='/dev/null', GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file',
                   OZAGIA_CONFIG=str(config), OZAGIA_ROOT=str(root), CARGO_NET_OFFLINE='true', CARGO_BUILD_JOBS='1')

        def run(*args, data=None):
            return subprocess.run(args, cwd=root, env=env, input=data, capture_output=True,
                                  timeout=90, check=True).stdout.decode().strip()

        rev = sdk_delta.REV
        run('git', 'init', '--template=', '-b', BRANCH)
        run('git', 'fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), rev)
        run('git', 'checkout', '-B', BRANCH, rev)
        require(run('git', 'rev-parse', 'HEAD^{tree}') == sdk_integration.BASE)
        baseline = tmp / 'base'
        run('git', 'worktree', 'add', '--detach', baseline, rev)
        run('git', 'apply', '--index', '--whitespace=error', '-', data=patch)
        require(run('git', 'write-tree') == sdk_integration.TREE)
        run('git', '-c', 'user.name=Ozagia disposable review', '-c', 'user.email=review@invalid.invalid',
            'commit', '-m', 'Temporary lease review tree; no approval or publication')
        head = run('git', 'rev-parse', 'HEAD')
        require(run('git', 'rev-list', rev + '..HEAD') == head and not run('git', 'remote'))
        run(sys.executable, '-IB', '-c', BUILD, root, graph)
        report = json.loads(run(sys.executable, '-IB', '-m', 'ozagia.code_review_cli', '--root', root,
                                '--range', rev + '..' + head, '--worktree-base', BRANCH, '--graph', graph, '--json'))
        require(not run('git', 'status', '--porcelain') and run('git', 'rev-parse', 'HEAD^{tree}') == sdk_integration.TREE)
        result = reconcile(report, json.loads(graph.read_bytes()), head, integration['candidate']['tests'])
        require(digest(result) == STATIC)
        suites = {label: selected_tests(path, packages, result['selected'])
                  for label, path in [('baseline', baseline), ('candidate', root)]}
        require(digest(suites) == '6a5cb4b700541aa264e3df72c64e7a55bc58adec3326f28f149a925b4e3ebf37')
        supplement(baseline)
        patch = run('git', '-C', baseline, 'diff', '--no-color', '--full-index', '--', S3, TEST) + '\n'
        repaired = selected_tests(baseline, packages, result['selected'], repaired=True)
        require(sorted(suites['baseline']['passed'] + ['test_ozma_s3.Visibility.test_rclone',
                'test_ozma_s3.Visibility.test_get_object_operation_hint']) == repaired['passed']
                and repaired['skipped'] == suites['baseline']['skipped'])
        return dict(result, suites=suites, separate_s3_proposal=dict(patch=patch, tests=repaired,
                    revision=rev, **sdk_expiry.LIMITS))


def scope():
    core = Path(__file__).parent
    return [RESULT, sdk_lease_review.PATCH, {name: digest((core / name).read_text())
            for name in ('sdk_range.py', 'memory.py', 'code_review.py')}]


def summary(key, result):
    require(digest(result) == RESULT)
    proposal = result['separate_s3_proposal']
    return dict(record=key, revision=sdk_delta.REV, tree=sdk_integration.TREE,
                linked=len(result['linked']), selected_files=len(result['selected']),
                passed={k: len(v['passed']) for k, v in result['suites'].items()},
                shared_errors=result['suites']['candidate']['errors'], skipped=result['suites']['candidate']['skipped'],
                separate_s3_patch=sha256(proposal['patch'].encode()).hexdigest(),
                repaired_base_passed=len(proposal['tests']['passed']), caller_coverage=None,
                status='awaiting_independent_review', **sdk_expiry.LIMITS)


def register(work, stages, member, packages):
    if work.snapshot != migration_delivery.V76 or 'sdk_minimum' not in stages:
        return
    integration = stages['sdk_integration']['record']
    minimum = stages['sdk_minimum']['record']
    sdk_minimum.validate(work.results[minimum])

    def run():
        result = review(Path(member['root']), work.state, stages['lease_review'], work.results[integration], packages)
        require(digest(result) == RESULT)
        return result

    key = work.add('ozma-sdk', KIND, scope(), run, parents=[integration, minimum], heavy=True)
    if key in work.results:
        stages['sdk_range'] = summary(key, work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    parents = {}
    for name, module in [('sdk_integration', sdk_integration), ('sdk_minimum', sdk_minimum)]:
        key = queue[name]['record']
        row = read(key, module.KIND)
        require(row['digest'] == digest(row['result']) == module.RESULT)
        parents[key] = module.RESULT
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope()), parents=parents))
    row = read(key, KIND)
    require(digest(row['scope']) == key and row['digest'] == RESULT and digest(summary(key, row['result']))
            == digest(stages['sdk_range']) == digest(queue['sdk_range']))
