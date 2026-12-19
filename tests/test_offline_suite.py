import shutil

import pytest

from ozagia.core.offline_suite import compare_control, followups, observe, run_suite
from ozagia.core.work_plan import inventory


@pytest.mark.skipif(not shutil.which('bwrap'),reason='requires isolated process')
def test_feedback_from_suite_to_controls(tmp_path):
    files = {'tools/limit.py': b'''class Limit:
    def check(self, n):
        if n > 1: return False
        if n < 0: return False
        return True
''', 'conformance/suites/core/test_limit.py':b'''import unittest
from limit import Limit
class Test(unittest.TestCase):
    def test_limit(self): self.assertTrue(Limit().check(1))
    def test_native(self): self.fail()
'''}
    for name,raw in files.items():
        path = tmp_path/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(raw)
    mounts = {k:tmp_path/k for k in ('tools','conformance')}
    modules = ['test_limit']
    exclude = ['test_native']
    base = run_suite(mounts,modules,exclude,tmp_path)
    packet = dict(task={'id':'job'},snapshot='s',revision='r')
    row = observe(packet,modules,exclude,base,{'tree':'abc'})
    assert row['status']=='suite_passed' and row['result']['count']==1 and row['approval'] is None
    controls = followups(inventory(files),modules,exclude,row['inputs'])
    assert [compare_control(files,p,base,mounts,tmp_path)['outcome'] for p in controls]==['detected','survived']
    assert (tmp_path/'tools/limit.py').read_bytes()==files['tools/limit.py']
    with pytest.raises(ValueError):
        observe(packet,modules,[],base,{'tree':'abc'})
    with pytest.raises(ValueError):
        run_suite(mounts,['../outside'],[],tmp_path)
