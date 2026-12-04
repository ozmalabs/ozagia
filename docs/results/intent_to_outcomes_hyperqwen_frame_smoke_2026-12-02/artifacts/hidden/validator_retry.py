from src.retry import max_retries
assert max_retries({}) == 5
assert max_retries({"max_retries": 7}) == 7
assert max_retries({"max_retries": 0}) == 0
