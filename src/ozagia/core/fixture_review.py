"""Run a reviewed fixture suite against a closed set of pinned inputs."""
from hashlib import sha256
from pathlib import PurePosixPath

from ozagia.core.regression_review import sandbox


def fixture_review(packet, files, test, fixture, scratch):
    if (f'`{fixture}`' not in packet['task']['summary'] or fixture not in files
            or test not in files or not test.endswith('.py')):
        raise ValueError('unbound fixture')
    for name in files:
        path = PurePosixPath(name)
        if (name != test and (path.suffix not in ('.md', '.json') or '..' in path.parts
                              or not name.startswith(('spec/', 'conformance/golden/')))):
            raise ValueError('unexpected fixture input')
    result = sandbox(files, test, scratch)
    return dict(task=packet['task']['id'], revision=packet['revision'], snapshot=packet['snapshot'],
                status='blocked' if result['errors'] or result['failures'] else 'suite_passed',
                suite=test, result=result, inputs={k:sha256(v).hexdigest() for k,v in files.items()},
                qualification='unassessed', approval=None, dispatch_authorized=False)
