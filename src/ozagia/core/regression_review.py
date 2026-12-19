"""Check generated regression tests in separate local processes with no network."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import subprocess
import tempfile

from ozagia.core.supervised import propose
from ozagia.core.work_plan import mutant, regression


RUN = '''import json,sys,unittest,io
sys.path[:0]=['conformance/suites/core','conformance','tools']
suite=unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
result=unittest.TextTestRunner(stream=io.StringIO()).run(suite)
if not result.testsRun or result.skipped or result.expectedFailures or result.unexpectedSuccesses:
    raise RuntimeError('incomplete run')
print(json.dumps({'count': result.testsRun, 'failures': len(result.failures),
    'errors': [[test.id(), 'RecursionError:' in trace] for test,trace in result.errors]}))'''


def sandbox(files, test, scratch):
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        for name, raw in files.items():
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or path.suffix not in ('.py','.json','.md'):
                raise ValueError('invalid inventory path')
            target = Path(tmp)/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        output = subprocess.check_output([
            'bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
            '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
            '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--ro-bind', tmp, '/work',
            '--chdir', '/work', '--clearenv', '/usr/bin/python3', '-IB', '-c', RUN,
            PurePosixPath(test).stem], timeout=20)
        return json.loads(output)


def review(root, packet, plan, files, scratch):
    test, source = plan['test'], plan['source']
    base = plan['evidence'][0]['sha256']
    if (plan['revision'] != packet['revision'] or plan['snapshot'] != packet['snapshot']
            or plan['task'] != packet['task']['id'] or plan['evidence'][0]['path'] != test
            or sha256(files[test]).hexdigest() != base
            or sha256(files[source]).hexdigest() != plan['source_sha256']):
        raise ValueError('unbound plan')
    inputs = {p:b for p,b in files.items() if p == test or p.startswith('tools/')}
    changed = mutant(files[source].decode(), plan).encode()
    runs = []

    def check(data):
        original = sandbox({**inputs, test:data}, test, scratch)
        control = sandbox({**inputs, test:data, source:changed}, test, scratch)
        runs.append(dict(original=original, control=control))
        if original['failures'] or original['errors'] or original['count'] != control['count']:
            raise ValueError('unhealthy suite')
        if data == files[test]:
            if control != original:
                raise ValueError('existing suite already catches change')
            return ['uncovered error path']
        errors = control['errors']
        if (original['count'] == runs[0]['original']['count']+1 and not control['failures']
                and len(errors)==1 and errors[0][0].endswith('.test_excessive_json_depth_is_a_validation_error')
                and errors[0][1] is True):
            return []
        return ['missing discriminating counterexample']

    report, text = propose(root, test, base, packet, check,
                           [('exception_regression', lambda text, _: regression(text, plan))])
    report.update(plan=plan, runs=runs, control_sha256=sha256(changed).hexdigest(), candidate=text)
    return report
