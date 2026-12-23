import pytest
from ozagia.integrations.ozma.overview_verifier import CASES, verify_report


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "missing",
        "duplicate",
        "other",
        "skip",
        "error",
        "exit",
        "malformed",
        "unexpected_pass",
    ],
)
@pytest.mark.parametrize("baseline", [True, False])
def test_exact_overview_results(fault, baseline):
    cases = list(CASES)
    if fault == "missing":
        cases.pop()
    if fault == "duplicate":
        cases[1] = cases[0]
    body = '<failure message="assert False is True">stable_same</failure>' if baseline else ""
    if fault == "other":
        body = '<failure message="assert False is True">different</failure>'
    if fault == "skip":
        body = "<skipped/>"
    if fault == "error":
        body = "<error/>"
    if fault == "unexpected_pass":
        body = "" if baseline else "<failure/>"
    raw = (
        "<testsuite>"
        + "".join(f'<testcase name="{case}">{body}</testcase>' for case in cases)
        + "</testsuite>"
    )
    if fault == "malformed":
        raw = raw[:-1]
    code = int(baseline) if fault != "exit" else 2
    if fault == "none":
        verify_report(raw.encode(), code, baseline)
    else:
        with pytest.raises((PermissionError, ValueError)):
            verify_report(raw.encode(), code, baseline)
