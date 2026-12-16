"""Validate input and count ranked ballots."""


def validate_options(options):
    if (not isinstance(options, list) or len(options) < 2
            or any(not isinstance(option, str) or not option for option in options)
            or len(set(options)) != len(options)):
        raise ValueError('expected at least two distinct nonempty options')
    return options


def parse_ballots(rows, options):
    if next(rows, None) != ['voter', 'rank', 'option']:
        raise ValueError('expected the voter,rank,option header')
    rankings = {}
    choices = set(options)
    for row in rows:
        if len(row) != 3:
            raise ValueError('invalid ballot row')
        voter, rank, option = row
        if not voter or not rank.isascii() or not rank.isdecimal() or option not in choices:
            raise ValueError('invalid voter, rank, or option')
        rank = int(rank)
        ballot = rankings.setdefault(voter, {})
        if rank < 1 or rank in ballot or option in ballot.values():
            raise ValueError('duplicate or invalid rank or option')
        ballot[rank] = option
    ballots = []
    for ranks in rankings.values():
        if max(ranks) != len(ranks):
            raise ValueError('ranks must be contiguous')
        ballots.append([ranks[rank] for rank in range(1, len(ranks) + 1)])
    return ballots


def tally(options, ballots):
    remaining = list(options)
    rounds = []
    while True:
        counts = dict.fromkeys(remaining, 0)
        exhausted = 0
        for ballot in ballots:
            choice = next((option for option in ballot if option in counts), None)
            if choice is None:
                exhausted += 1
            else:
                counts[choice] += 1
        leader = max(counts, key=counts.get)
        active = len(ballots) - exhausted
        winner = leader if counts[leader] * 2 > active else None
        eliminated = None if winner or not active else min(reversed(remaining), key=counts.get)
        rounds.append(dict(counts=counts, exhausted=exhausted, eliminated=eliminated))
        if eliminated is None:
            return dict(winner=winner, rounds=rounds)
        remaining.remove(eliminated)
