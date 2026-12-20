import pytest

from ozagia.core import storage_comparison as storage


def observation():
    initial = [
        "null",
        "bytes:" + b"other".hex(),
        "bytes:",
        "bytes:" + b"alpha".hex(),
        "missing",
        "missing",
    ]
    sql = initial.copy()
    sql[3] = "bytes:" + b"beta".hex()
    result = dict(
        storage.ENVIRONMENT,
        before=dict(sql=initial.copy(), kv=initial.copy()),
        after=dict(sql=sql, kv=initial.copy()),
        revision=2,
        applied=1,
        stale=0,
    )
    return dict(
        task=storage.TASK,
        runner=storage.sha256(storage.RUNNER.encode()).hexdigest(),
        result=result,
        scope="disposable SQLite and GNU dbm only",
        approval=None,
        dispatch_authorized=False,
    )


def test_sql_only_cas_does_not_qualify_key_value_receipts():
    result = storage.verify(observation())
    assert result["verified"] and not result["ods_qualified"] and not result["retry_authorized"]
    assert result["kv_native_cas"] == result["receipt_coupling"] == "unassessed"


@pytest.mark.parametrize(
    "fault", ["null", "empty", "scope", "cas", "version", "revision", "kv", "grant"]
)
def test_independent_inventory_rejects_changed_observations(fault):
    row = observation()
    data = row["result"]
    if fault == "null":
        data["before"]["kv"][0] = "missing"
    elif fault == "empty":
        data["before"]["sql"][2] = "null"
    elif fault == "scope":
        data["before"]["kv"][5] = "bytes:616c706861"
    elif fault == "cas":
        data["stale"] = 1
    elif fault == "version":
        data["gdbm"] = "other"
    elif fault == "revision":
        data["revision"] = 3
    elif fault == "kv":
        data["after"]["kv"] = data["after"]["sql"]
    else:
        row["dispatch_authorized"] = True
    with pytest.raises(ValueError):
        storage.verify(row)
