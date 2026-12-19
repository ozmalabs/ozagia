import json
import shutil

import pytest

from ozagia.core.work_plan import inventory, plan, regression, mutant
from ozagia.core.regression_review import review
from ozagia.core.coverage_probe import probes, measure, change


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
