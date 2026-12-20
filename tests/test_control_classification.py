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
