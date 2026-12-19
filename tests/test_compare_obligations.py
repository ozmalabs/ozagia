import hashlib
import json
from copy import deepcopy

import pytest

from scripts.compare_obligations import compare, read_report


def sample():
    return dict(format='org.ozma.bounded-evidence/1', revision='a' * 40, dispatch_authorized=False,
                sources={'spec/meta/obligations.json': 'a' * 64, 'tools/sdk_obligations.py': 'b' * 64},
                results={'one': dict(cases=3, mismatches=0, first_mismatch=None,
                                     vectors_sha256='c' * 64, observations_sha256='d' * 64)})


def test_independent_pins_and_duplicate_members(tmp_path):
    path = tmp_path / 'report.json'
    data = json.dumps(sample()).encode()
    path.write_bytes(data)
    pin = hashlib.sha256(data).hexdigest()
    report = read_report(path, pin, 'a' * 40)
    result = compare(report, report)
    assert result['status'] == 'bounded_match'
    assert result['approval'] is None and result['dispatch_authorized'] is False
    with pytest.raises(ValueError, match='stale'):
        read_report(path, pin, 'b' * 40)
    path.write_bytes(b'{"revision":"fake",' + data[1:])
    with pytest.raises(ValueError, match='digest'):
        read_report(path, pin, 'a' * 40)
    with pytest.raises(ValueError, match='duplicate'):
        read_report(path, hashlib.sha256(path.read_bytes()).hexdigest(), 'a' * 40)


@pytest.mark.parametrize('change', [dict(cases=True), dict(cases=0), dict(mismatches=False),
                                    dict(mismatches=1), dict(mismatches=4), dict(vectors_sha256='')])
def test_malformed_result(tmp_path, change):
    doc = sample()
    doc['results']['one'].update(change)
    path = tmp_path / 'report.json'
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        read_report(path, hashlib.sha256(path.read_bytes()).hexdigest(), doc['revision'])


def test_drift_and_counterexamples():
    old = sample()
    new = deepcopy(old)
    new['sources']['spec/meta/obligations.json'] = '0' * 64
    assert compare(old, new)['status'] == 'review_required'
    new = deepcopy(old)
    new['results']['one']['cases'] = 2
    assert compare(old, new)['changed_domains'] == ['one']
    new['results']['two'] = new['results'].pop('one')
    assert compare(old, new)['removed'] == ['one']
    assert compare(new, old)['added'] == ['one']
    new['results']['two'].update(mismatches=1, first_mismatch=dict(inputs=[], expected=True, actual=False))
    assert compare(old, new)['status'] == 'counterexample'
