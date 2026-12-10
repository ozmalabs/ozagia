from src.timeout import timeout_seconds

def test_default_timeout():
    assert timeout_seconds({}) == 20

def test_explicit_timeout_is_retained():
    assert timeout_seconds({"timeout": 45}) == 45
