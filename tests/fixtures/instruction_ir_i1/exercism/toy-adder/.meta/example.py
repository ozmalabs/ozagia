def add(a, b):
    if not (isinstance(a, int) and isinstance(b, int)):
        raise TypeError("operands must be integers")
    return a + b
