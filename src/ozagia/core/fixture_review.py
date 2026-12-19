"""Run a reviewed fixture suite against a closed set of pinned inputs."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import time

from ozagia.core.regression_review import sandbox
from ozagia.core.round_loop import save


def fixture_review(packet, files, test, fixture, scratch, *, runner=None):
    if (f'`{fixture}`' not in packet['task']['summary'] or fixture not in files
            or test not in files or not test.endswith('.py')):
        raise ValueError('unbound fixture')
    for name in files:
        path = PurePosixPath(name)
        if (name != test and (path.suffix not in ('.md', '.json') or '..' in path.parts
                              or not name.startswith(('spec/', 'conformance/golden/')))):
            raise ValueError('unexpected fixture input')
    inputs = {k:sha256(v).hexdigest() for k,v in files.items()}
    common = dict(task=packet['task']['id'], revision=packet['revision'], snapshot=packet['snapshot'],
                  suite=test, inputs=inputs, qualification='unassessed', approval=None, dispatch_authorized=False)
    cache = None
    if runner and not packet.get('prerequisites') and packet['task'].get('needs') == []:
        # Only independent, deterministic suites. Never reuse a portfolio CI receipt.
        scope = dict(task=packet['task'], revision=packet['revision'], fixture=fixture,
                     suite=test, inputs=inputs, runner=runner)
        digest = sha256(json.dumps(scope,sort_keys=True,allow_nan=False).encode()).hexdigest()
        cache = Path(scratch)/('fixture-'+digest+'.json')
        if cache.exists():
            raw = cache.read_bytes()
            prior = json.loads(raw)
            result = prior['result']
            if (prior['scope'] != scope or not prior['snapshot'] or type(prior['observed_at']) is not int
                    or type(result['count']) is not int or result['count'] <= 0
                    or result['errors'] != [] or result['failures'] != 0):
                raise ValueError('invalid fixture history')
            key = sha256(json.dumps([prior['snapshot'],common['task'],runner['job']]).encode()).hexdigest()
            record = Path(scratch)/(key+'.json')
            if record.exists() and 0 <= time.time()-prior['observed_at'] < 86400:
                entry = json.loads(record.read_bytes())
                original = entry['evidence']
                if (entry['status'] != 'suite_passed' or original['executed'] is not True
                        or original['source_sha256'] != sha256(raw).hexdigest()
                        or original['scope_digest'] != digest or original['snapshot'] != prior['snapshot']
                        or original['observed_at'] != prior['observed_at'] or original['result'] != result):
                    raise ValueError('unbound fixture history')
                return dict(common,status='suite_reused',executed=False,result=result,
                            source_snapshot=prior['snapshot'],source_record=record.name,observed_at=prior['observed_at'],
                            source_sha256=sha256(raw).hexdigest(),scope_digest=digest)
    result = sandbox(files, test, scratch)
    passed = not result['errors'] and not result['failures'] and result['count'] > 0
    observed = int(time.time())
    report = dict(common,status='suite_passed' if passed else 'blocked',executed=True,
                  result=result,observed_at=observed)
    if cache and passed:
        save(cache,dict(scope=scope,snapshot=packet['snapshot'],result=result,observed_at=observed))
        report.update(scope_digest=digest,source_sha256=sha256(cache.read_bytes()).hexdigest())
    return report
