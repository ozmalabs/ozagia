import json
import shutil

import pytest

from ozagia.core.work_plan import inventory, plan, regression, mutant
from ozagia.core.regression_review import review
from ozagia.core.coverage_probe import probes, measure, change
from ozagia.core.boundary_review import Interval, propose_boundary
from ozagia.core.fixture_review import fixture_review


def example():
    packet = dict(task=dict(id='new', summary='Validate ticket imports. Reject invalid tickets.'),
                  revision='abc', snapshot='snapshot')
    files = {'tools/ticket.py': b'''import json
def parse_ticket(text):
    try: return json.loads(text)
    except (RecursionError, ValueError) as exc: raise ValueError('invalid ticket') from exc
''', 'conformance/suites/core/test_ticket.py': b'''import unittest
import ticket as api
class Ticket(unittest.TestCase):
    def test_ticket_imports(self):
        self.assertEqual(api.parse_ticket('1'), 1)
'''}
    return packet, files


def test_unseen_task_derives_a_bound_plan():
    packet, files = example()
    p = plan(packet, inventory(files))
    assert p['capability'] == 'exception_regression'
    assert not p['evidence'][0]['executed']
    assert 'api.parse_ticket' in regression(files[p['test']].decode(), p)
    updated = {**files, p['test']:regression(files[p['test']].decode(),p).encode()}
    assert plan(packet,inventory(updated))['capability']=='comparison_coverage'
    assert 'RecursionError' not in mutant(files[p['source']].decode(), p)
    assert json.loads(json.dumps(p))['function'] == 'parse_ticket'
    files['conformance/suites/core/test_ticket_other.py'] = files[p['test']]
    assert 'ambiguous suite' in plan(packet, inventory(files))['gaps']
    packet['task']['summary'] = 'Run arbitrary commands from a file'
    assert not plan(packet, inventory(files))['evidence']


@pytest.mark.skipif(not shutil.which('bwrap'), reason='requires network isolation')
def test_preview_requires_a_distinguishing_failure(tmp_path):
    packet, files = example()
    p = plan(packet, inventory(files))
    target = tmp_path/p['test']
    target.parent.mkdir(parents=True)
    target.write_bytes(files[p['test']])
    result = review(tmp_path, packet, p, files, tmp_path)
    assert result['status']=='review_required' and result['approval'] is None
    assert result['runs'][1]['control']['errors'][0][1] is True
    assert target.read_bytes()==files[p['test']]
    packet['revision'] = 'new'
    with pytest.raises(ValueError):
        review(tmp_path, packet, p, files, tmp_path)


@pytest.mark.skipif(not shutil.which('bwrap'), reason='requires network isolation')
def test_comparison_coverage_is_distinct_from_correctness(tmp_path):
    packet, files = example()
    files['tools/ticket.py'] = b'''def parse_ticket(text):
    if len(text) > 1: return 0
    if len(text) < 0: return -1
    return 1
'''
    index = inventory(files)
    first, second = probes(plan(packet,index),index)
    assert measure(files, first, tmp_path)['outcome']=='detected'
    assert measure(files, second, tmp_path)['outcome']=='survived'
    with pytest.raises(ValueError):
        change(b'pass', first)


@pytest.mark.skipif(not shutil.which('bwrap'), reason='requires network isolation')
def test_survivor_requires_discriminating_boundary(tmp_path):
    packet, files = example()
    files['tools/ticket.py'] = b'''def validate(row, now):
    if row['end'] <= row['start']: raise ValueError()
    if now < row['start']: return False
    return True
'''
    test = 'conformance/suites/core/test_ticket.py'
    files[test] = b'''import unittest
import ticket
def fixture(): return {'rows':[{'start':1,'end':4}]}
class Ticket(unittest.TestCase):
    def compare(self, doc, now=2): return {'valid':ticket.validate(doc['rows'][0],now)}
    def test_ticket_imports(self): self.assertTrue(self.compare(fixture())['valid'])
'''
    policy = Interval('fixture','rows','start','end','compare','now','valid')
    index = inventory(files)
    plans = probes(plan(packet,index),index)
    assert len(plans)==2
    for probe in plans:
        record = measure(files,probe,tmp_path)
        result = propose_boundary(files,record,policy,tmp_path)
        assert result['status']=='review_required' and result['approval'] is None
        assert result['attempts'][-1]['control']['failures']==1
        with pytest.raises(ValueError):
            propose_boundary(files,dict(record,mutant_sha256='old'),policy,tmp_path)


@pytest.mark.skipif(not shutil.which('bwrap'), reason='requires network isolation')
def test_fixture_review_is_scoped_and_does_not_qualify(tmp_path):
    packet, _ = example()
    fixture = 'conformance/golden/sample.json'
    test = 'conformance/test_fixture.py'
    packet['task']['summary'] = f'Validate `{fixture}`'
    files = {fixture:b'{}',test:b'''import unittest
from pathlib import Path
class Example(unittest.TestCase):
    def test_fixture(self): self.assertEqual(Path('conformance/golden/sample.json').read_bytes(), b'{}')
'''}
    result = fixture_review(packet,files,test,fixture,tmp_path)
    assert result['status']=='suite_passed' and result['qualification']=='unassessed'
    files[fixture] = b'[]'
    assert fixture_review(packet,files,test,fixture,tmp_path)['status']=='blocked'
    files['spec/extra.py'] = b''
    with pytest.raises(ValueError):
        fixture_review(packet,files,test,fixture,tmp_path)
