import pytest

from ozagia.core import rust_storage_review as review


def test_named_origin_inventory_excludes_http_and_rejects_wrong_module():
    tests = review.inventory()
    assert len(tests) == len(set(tests)) == 12 and not any("http" in t for t in tests)
    rust = (
        "running 12 tests\n"
        + "".join(f"test {t} ... ok\n" for t in sorted(tests))
        + "\ntest result: ok. 12 passed; 0 failed; 0 ignored; 0 measured; 856 filtered out; finished in 0.01s\n"
    )
    python = (
        "".join(
            f"{n} (test_sqlite_reference.SqliteReferenceTests.{n}) ... ok\n" for n in review.PYTHON
        )
        + "\n"
        + "-" * 70
        + "\nRan 3 tests in 0.007s\n\nOK\n"
    )
    review.check_logs(rust, python, tests, qualified=True)
    with pytest.raises(ValueError):
        review.check_logs(
            rust.replace(review.ORIGIN_PREFIX, review.PREFIX), python, tests, qualified=True
        )


def test_origin_reference_requires_reviewed_errors_and_memory_fixture():
    raw = "".join(
        "    #[test]\n    fn "
        + name
        + "() {\n        fetch_verified_object(MemoryOrigin(None));\n"
        + "".join("        Err(OriginError::" + e + ");\n" for e in errors)
        + "    }\n"
        for name, errors in review.ORIGIN_TESTS.items()
    ).encode()
    assert len(review.origin_anchors(raw)) == 3
    for changed in (
        raw.replace(b"MemoryOrigin", b"HttpOrigin"),
        raw.replace(b"NotFound", b"Timeout"),
        raw.replace(b"#[test]", b"#[ignore]"),
    ):
        with pytest.raises(ValueError):
            review.origin_anchors(changed)


def test_shared_inventory_refuses_missing_or_duplicate_slice_tests():
    tests = review.TESTS + sum(review.EXTRA.values(), ())
    assert len(set(tests)) == len(tests) == 9
    rust = (
        "running 9 tests\n"
        + "".join(f"test {review.PREFIX}{t} ... ok\n" for t in sorted(tests))
        + "\ntest result: ok. 9 passed; 0 failed; 0 ignored; 0 measured; 859 filtered out; finished in 0.02s\n"
    )
    python = (
        "".join(
            f"{n} (test_sqlite_reference.SqliteReferenceTests.{n}) ... ok\n" for n in review.PYTHON
        )
        + "\n"
        + "-" * 70
        + "\nRan 3 tests in 0.007s\n\nOK\n"
    )
    review.check_logs(rust, python, tests)
    for names in review.EXTRA.values():
        with pytest.raises(ValueError):
            review.check_logs(rust.replace(names[0], review.TESTS[0]), python, tests)


def test_slices_require_shared_verification_and_keep_ods_scope_open(monkeypatch):
    class Work:
        results = {"obs": {}}
        records = {}

        def add(self, project, kind, scope, callback, *, parents):
            assert parents[:2] == ["obs", "checked"]
            self.records[scope[0]] = dict(status="observed")
            self.results[scope[0]] = callback()
            return scope[0]

    work = Work()
    shared = dict(observation="obs", verification="checked", status="pending")
    rows = {"ozmaos:ozmads:D4": dict(shared_vectors=shared)}
    for phase in review.EXTRA:
        rows["ozmaos:ozmads:" + phase] = dict(
            stage="adapter_required", criteria="source", check=phase
        )
    monkeypatch.setattr(
        review, "check_slice", lambda m, g, r, p: dict(verified=True, outstanding=review.OPEN[p])
    )
    review.register_slices(work, {}, None, dict(requirements=rows))
    assert not work.records
    shared["status"] = "verified"
    review.register_slices(work, {}, None, dict(requirements=rows))
    for phase in review.EXTRA:
        row = rows["ozmaos:ozmads:" + phase]
        assert row["outstanding"] == review.OPEN[phase] and not row["ods_qualified"]
        assert row["stage"] == "evidence_review" and row["observation"] == "obs"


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
