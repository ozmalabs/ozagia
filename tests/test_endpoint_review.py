import ast

import pytest

from ozagia.core.endpoint_review import CASES, controls, extend


def test_distinct_controls_are_bound_to_one_function():
    raw = b"""def parse_single_byte_range():
    if len(match[1]) > 20 or len(match[2]) > 20: return
    if end < start: return
"""
    variants = controls(raw)
    assert len(set(variants.values())) == 3
    assert all(data.count(b">=") + data.count(b"<=") == 1 for data in variants.values())
    with pytest.raises(ValueError):
        controls(raw.replace(b"20", b"19"))


def test_only_parameter_rows_can_change():
    raw = """@pytest.mark.parametrize(
    ("header", "size", "expected"),
    [
        ("bytes=0-1", 2, (0,1)),
    ],
)
def test_single_byte_range(header,size,expected):
    assert expected
"""
    candidate = extend(raw, list(CASES))
    fn = ast.parse(candidate).body[0]
    assert len(ast.literal_eval(fn.decorator_list[0].args[1])) == 4
    assert ast.dump(fn.body[0]) == ast.dump(ast.parse(raw).body[0].body[0])
    with pytest.raises(ValueError):
        extend(candidate, list(CASES))
    with pytest.raises(ValueError):
        extend(raw.replace("header", "query"), list(CASES))
