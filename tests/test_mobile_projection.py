import pytest
from ozagia.core import mobile_projection as m


@pytest.mark.parametrize(
    "fault", ["valid", "grant", "extra", "wrong_path", "wrong_error", "method", "missing"]
)
def test_mobile_projection(monkeypatch, fault):
    spec = {p: {"get": {"operationId": f"op{i}"}} for i, p in enumerate(m.GAPS)}
    errors = []
    for i, path in enumerate(m.GAPS):
        errors.extend(
            [
                f"error TS2339: Property '{path}' does not exist on type 'paths'.",
                f"error TS2339: Property 'op{i}' does not exist on type 'operations'.",
            ]
        )
    report = dict(text=m.supplement(spec), errors=errors, attempts=1, **m.LIMITS)
    monkeypatch.setattr(m, "REPORT", m.digest(report))
    if fault == "valid":
        m.review(spec, report)
        return
    if fault == "grant":
        report["approval"] = True
    if fault == "extra":
        report["text"] += "unreviewed"
    if fault == "wrong_path":
        errors[0] = errors[2]
    if fault == "wrong_error":
        errors[1] = errors[1].replace("operations", "paths")
    if fault == "method":
        spec[m.GAPS[0]] = {"post": {"operationId": "op0"}}
    if fault == "missing":
        errors.pop()
    if fault in ("wrong_path", "wrong_error", "missing"):
        monkeypatch.setattr(m, "REPORT", m.digest(report))
    with pytest.raises(ValueError):
        m.review(spec, report)
