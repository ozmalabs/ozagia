import pytest

from ozagia.integrations.ozma import delivery_os as job


@pytest.mark.parametrize('fault',['none','exit','duplicate','unknown','filtered','ignored','missing','second'])
def test_exact_dispatch_inventory(fault):
    names = sorted(job.TESTS)
    if fault=='duplicate':
        names[0]=names[-1]
    if fault=='unknown':
        names[0]='other'
    if fault=='missing':
        names.pop()
    text = 'running 20 tests\n'+''.join('test '+name+' ... ok\n' for name in names)
    text += 'test result: ok. 20 passed; 0 failed; 0 ignored; 0 measured; 820 filtered out; finished in 0.01s\n'
    if fault=='filtered':
        text=text.replace('820','821')
    if fault=='ignored':
        text=text.replace('0 ignored','1 ignored')
    if fault=='second':
        text+='running 0 tests\n'
    if fault=='none':
        assert job.inventory(0,text.encode())==names and len(set(names))==20
    else:
        with pytest.raises(PermissionError):
            job.inventory(101 if fault=='exit' else 0,text.encode())
