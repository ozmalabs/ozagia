import pytest

from ozagia.core import rust_storage_review as review


def test_both_exact_inventories_required():
    rust = (
        "running 3 tests\n"
        + "".join(f"test {review.PREFIX}{t} ... ok\n" for t in sorted(review.TESTS))
        + "\ntest result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 865 filtered out; finished in 0.02s\n"
    )
    python = (
        "".join(
            f"{n} (test_sqlite_reference.SqliteReferenceTests.{n}) ... ok\n" for n in review.PYTHON
        )
        + "\n"
        + "-" * 70
        + "\nRan 3 tests in 0.007s\n\nOK\n"
    )
    review.check_logs(rust, python)
    for invalid in (
        "",
        "running 0 tests\n\ntest result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 77 filtered out; finished in 0.00s",
        rust.replace("0 ignored", "1 ignored"),
        rust.replace(review.TESTS[0], review.TESTS[1]),
    ):
        with pytest.raises(ValueError):
            review.check_logs(invalid, python)
    for invalid in (
        "",
        python.replace(" ... ok", " ... skipped"),
        python.replace(review.PYTHON[1], review.PYTHON[0]),
    ):
        with pytest.raises(ValueError):
            review.check_logs(rust, invalid)
