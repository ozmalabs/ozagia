import pytest

from ozagia.core.result_checks import expect_json, pytest_count, unittest_counts, binding_counts


def test_exact_results():
    expect_json(b'{"active":false}', {'active':False})
    for raw in [b'{"active":0}',b'{"active":true,"active":false}',b'{}']:
        with pytest.raises(ValueError):
            expect_json(raw,{'active':False})
    summary = b'..  [100%]\n2 passed, 1 deselected in 0.25s\n'
    pytest_count(summary,2,'1 deselected')
    for changed in (summary[1:], summary.replace(b'100%', b'99%'),
                    summary.replace(b'0.25s', b'..s'), summary.replace(b'.. ', b'. [100%]\n. ')):
        with pytest.raises(ValueError):
            pytest_count(changed,2,'1 deselected')
    pytest_count(b'. [ 50%]\n. [100%]\n2 passed, 1 deselected in 0.01s',2,'1 deselected')
    report = b'..\n----\nRan 2 tests in 0.10s\n\nOK\n'
    unittest_counts(report,[2])
    with pytest.raises(ValueError):
        unittest_counts(report+b'FAILED',[2])


def test_tap_and_rust_totals():
    raw = b'''test example ... ok
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
TAP version 13
ok 1 - sample
1..1
# tests 1
# suites 0
# pass 1
# fail 0
# cancelled 0
# skipped 0
# todo 0
'''
    binding_counts(raw,1,[1])
    for changed in [raw.replace(b'0 ignored',b'1 ignored'),raw.replace(b'fail 0',b'fail 1'),
                    raw.replace(b'ok 1',b'not ok 1'),raw+b'Bail out!\n',
                    raw.replace(b'1..1', b'1..2'),raw.replace(b'sample', b'sample # SKIP'),
                    raw.replace(b'0.00s', b'0.00s trailing'),b'test failed ... FAILED\n'+raw]:
        with pytest.raises(ValueError):
            binding_counts(changed,1,[1])
