import pytest

from toy_adder import add


def test_adds_two_integers():
    assert add(2, 3) == 5


def test_rejects_non_integers():
    with pytest.raises(TypeError, match="operands must be integers"):
        add(1, "2")
