import json

import pytest

from ozagia.core import (
    measurement_review as mean,
    operator_evidence as operator,
    disposition_review as disposition,
)


def fixture():
    common = dict(approval=None, dispatch_authorized=False)
    data = {
        phase: dict(
            common,
            phase=phase,
            profile=mean.PIN,
            revision=mean.CURRENT,
            scope="synthetic reference only",
            results={name: mean.query(**case) for name, case in cases.items()},
        )
        for phase, cases in mean.CASES.items()
    }
    checks = {phase: mean.verify(phase, row) for phase, row in data.items()}
    data["writes"] = disposition.inspect(
        dict(
            lost=disposition.expected(),
            insert=disposition.expected_cut("insert"),
            commit=disposition.expected_cut("commit"),
        )
    )
    data["D12"] = dict(
        common, open_cases=operator.OPEN.copy(), missing=operator.GAPS.copy(), qualified=False
    )
    checks["D12"] = dict(common, verified=True, acceptance=None, open_cases=operator.OPEN.copy())
    checks["writes"] = dict(common, verified=True, acceptance=None, cases=11)
    return data, checks, operator.summarize(data)


def test_report_excludes_payloads_and_cannot_grant_authority():
    data, checks, report = fixture()
    assert operator.validate(data, checks, report)["verified"]
    assert report["write_examples"]["unknown"] == 5 and report["rollout"] == "blocked"
    assert report["live_metrics"] is None and not report["retry_authorized"]
    data["D7"]["results"]["interval"]["mean"] = "private-value"
    assert "private-value" not in json.dumps(operator.summarize(data))
    with pytest.raises(ValueError):
        operator.validate(data, checks, report)


@pytest.mark.parametrize(
    "change", ["grant", "missing", "swap", "live", "extra", "count", "qualified"]
)
def test_false_release_or_misleading_report_rejected(change):
    data, checks, report = fixture()
    if change == "grant":
        report["release_authorized"] = True
    elif change == "missing":
        report["missing"].pop()
    elif change == "swap":
        data["writes"]["decisions"].update(lost_reply="unknown", other_owner="committed")
    elif change == "live":
        report["live_metrics"] = {"leases": 0}
    elif change == "extra":
        report["payload"] = "extra"
    elif change == "count":
        report["coverage"]["complete"] = 8
    else:
        data["D12"]["qualified"] = True
    with pytest.raises(ValueError):
        operator.validate(data, checks, report)
