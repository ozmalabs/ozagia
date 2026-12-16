"""Apply an ordered sequence of transfers without mutating the input."""


def account_id(value):
    return isinstance(value, str) and bool(value)


def reconcile(manifest):
    if not isinstance(manifest, dict):
        raise ValueError('expected a manifest object')
    opening, transfers = manifest.get('opening'), manifest.get('transfers')
    if not isinstance(opening, dict) or not isinstance(transfers, list):
        raise ValueError('opening and transfers are required')
    if any(not account_id(key) or type(value) is not int or value < 0 for key, value in opening.items()):
        raise ValueError('invalid opening balance')
    balances, applied = dict(opening), {}
    for row in transfers:
        if not isinstance(row, dict) or set(row) != {'id', 'source', 'target', 'amount'}:
            raise ValueError('invalid transfer record')
        key, source, target, amount = (row[field] for field in ('id', 'source', 'target', 'amount'))
        if not all(map(account_id, (key, source, target))) or source == target:
            raise ValueError('invalid transfer identifiers')
        if source not in balances or target not in balances or type(amount) is not int or amount <= 0:
            raise ValueError('invalid transfer accounts or amount')
        if key in applied:
            if applied[key] != row:
                raise ValueError(f'conflicting transfer: {key}')
            continue
        if amount > balances[source]:
            raise ValueError(f'insufficient balance: {source}')
        balances[source] -= amount
        balances[target] += amount
        applied[key] = row
    return {'balances': balances, 'applied': list(applied)}
