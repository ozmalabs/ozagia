from src.timeout import timeout_seconds
assert timeout_seconds({}) == 20
assert timeout_seconds({"timeout": 45}) == 45
assert timeout_seconds({"timeout": 0}) == 0
