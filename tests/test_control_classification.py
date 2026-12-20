import pytest

from ozagia.core.diagnostic_suite import classify


def example():
    name = "suite.Test.test_example (value=1)"
    return dict(
        status="control_test_error",
        baseline_count=1,
        observation=dict(
            tests=["suite.Test.test_example"],
            count=1,
            excluded=[],
            errors=[name],
            details=[dict(test=name, stage="test", exception="ValueError")],
            failures=1,
            failed_tests=["suite.Test.test_example"],
        ),
    )


@pytest.mark.parametrize('fault', ['valid', 'category', 'counts', 'credit', 'stage', 'grant', 'parent',
                                   'missing', 'empty'])
def test_control_audit(fault):
    from ozagia.core.drain_review import control_audit, digest

    result = example()
    ref = dict(source='example.py', line=8, status=result['status'])
    findings = {'probe': ref}
    diagnoses = dict(findings=findings, classification='check')
    item = dict(ref, **classify(result))
    summary = dict(items={'probe': item}, counts={'mixed': 1}, coverage_credit=False,
                   approval=None, dispatch_authorized=False)
    jobs = dict(probe=dict(kind='diagnose-v1', project='ozma-sdk'),
                check=dict(kind='control-classification-v1', project='ozagia'))
    rows = dict(probe=dict(scope=dict(jobs['probe'], parents={}, inputs='pin'), result=result, digest=digest(result)),
                check=dict(scope=dict(jobs['check'], parents={'probe': digest(result)}, inputs=digest(findings)),
                           result=summary))
    if fault == 'category':
        item['category'] = 'detected'
    elif fault == 'counts':
        summary['counts'] = {}
    elif fault == 'credit':
        summary['coverage_credit'] = 0
    elif fault == 'stage':
        item['stages'] = ['setup']
    elif fault == 'grant':
        summary['dispatch_authorized'] = True
    elif fault == 'parent':
        rows['check']['scope']['parents']['probe'] = 'other'
    elif fault == 'missing':
        del jobs['probe']
    elif fault == 'empty':
        diagnoses.update(findings={}, classification=None)

    def audit():
        control_audit(jobs, diagnoses, lambda key, kind: rows[key])

    if fault != 'valid':
        with pytest.raises(ValueError):
            audit()
        return
    audit()
    jobs['old'] = jobs['probe']
    jobs['probe'] = dict(kind='subtest-replay-v2', project='ozma-sdk')
    old = example()
    old['observation']['details'] = []
    rows['old'] = dict(scope=rows['probe']['scope'], result=old, digest=digest(old))
    rows['probe']['scope'] = dict(jobs['probe'], parents={'old': digest(old)}, inputs='pin')
    audit()
    rows['probe']['scope']['inputs'] = 'other'
    with pytest.raises(ValueError):
        audit()


def test_mixed_subtest_preserves_assertion():
    row = example()
    assert classify(row)["category"] == "mixed"
    row["observation"].update(failures=0, failed_tests=[])
    assert classify(row)["category"] == "test"
    row["observation"]["details"][0]["stage"] = "setup"
    row["status"] = "control_setup_error"
    assert classify(row)["category"] == "setup"


@pytest.mark.parametrize(
    "field,value",
    [
        ("details", []),
        ("failures", 0),
        ("count", 2),
        ("failed_tests", ["other"]),
        ("excluded", ["suite.Test.test_example"]),
    ],
)
def test_unbound_inventory(field, value):
    row = example()
    row["observation"][field] = value
    with pytest.raises(ValueError):
        classify(row)


def test_import_error_cannot_include_test_results():
    row = dict(
        status="control_import_error", observation=dict(module="example", load_error="KeyError")
    )
    assert classify(row)["category"] == "import"
    row["observation"]["failures"] = 0
    with pytest.raises(ValueError):
        classify(row)
