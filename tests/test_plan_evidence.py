import pytest

from ozagia.core.plan_evidence import section, boundary, regression, sandbox


def test_criteria_are_bounded_by_next_heading():
    lines = [
        "### D0",
        "1. Read inputs",
        "2. Check outputs",
        "**Exit:** first",
        "second",
        "### D1",
        "**Exit:** outside",
    ]
    task = dict(id="p:d:D0", line=1, project="ozmaos", source="plan.md")
    result = section(lines, task)
    assert len(result["requirements"]) == 3
    assert result["requirements"][-1]["text"] == "**Exit:** first second"
    with pytest.raises(ValueError):
        section(lines[:3] + lines[5:], task)


def test_media_subsections_and_controls_are_scoped(tmp_path):
    task = dict(id="p:d:Phase8", line=1, project="ozma-media", source="plan.md")
    result = section(
        [
            "### Phase 8",
            "1. example",
            "**Native delivery acceptance:** first",
            "",
            "**Migration and operations acceptance:** second",
        ],
        task,
    )
    assert len(result["requirements"]) == 2 and not result["dispatch_authorized"]
    raw = b"if self.requests_per_minute < 1:\n    raise ValueError()\n"
    assert b"<= 1" in boundary(raw)
    with pytest.raises(ValueError):
        boundary(raw + raw)
    with pytest.raises(ValueError):
        sandbox({"../x": raw}, "media", tmp_path, tmp_path)
    new = regression("import pytest\n", ("uncovered minimum",))
    with pytest.raises(ValueError):
        regression(new, ("uncovered minimum",))
