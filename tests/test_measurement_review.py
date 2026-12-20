import pytest

from ozagia.core import measurement_review as m


def record(phase):
    return dict(
        phase=phase,
        profile=m.PIN,
        revision=m.CURRENT,
        scope="synthetic reference only",
        results={k: m.query(**case) for k, case in m.CASES[phase].items()},
        approval=None,
        dispatch_authorized=False,
    )


@pytest.mark.parametrize("phase", ["D7", "D10"])
def test_reference_inventory_is_exact_and_unqualified(phase):
    row = record(phase)
    result = m.verify(phase, row)
    assert result["verified"] and result["cases"] == 6 and not result["ods_qualified"]
    row["results"].popitem()
    assert not m.verify(phase, row)["verified"]
    with pytest.raises(ValueError):
        m.verify(phase, dict(row, revision="different"))


def test_reference_detects_endpoint_and_partition_average_errors(monkeypatch):
    monkeypatch.setattr(m, "SQL", m.SQL.replace("t<3600", "t<=3600"))
    assert m.verify("D7", record("D7"))["mismatches"] == ["interval"]
    row = record("D10")
    row["results"]["unequal_partitions"]["mean"] = (40 + 43) / 2
    assert m.verify("D10", row)["mismatches"] == ["unequal_partitions"]


def test_unsupported_disclosure_does_not_open_store(monkeypatch):
    monkeypatch.setattr(m.sqlite3, "connect", lambda *_: pytest.fail("unexpected query"))
    for case in ("no_pushdown", "required_offline", "unknown_membership"):
        assert set(m.query(**m.CASES["D10"][case])) == {"status"}


def test_replay_and_bounds():
    with pytest.raises(ValueError):
        m.query(rows=m.ROWS + ((1, "a", 0, 41),))
    with pytest.raises(ValueError):
        m.query(rows=m.ROWS * 6)
