"""Fixed-window journey indicators over trusted, finalized ingress and completion records."""
from dataclasses import dataclass

from .journeys import Journey


@dataclass(frozen=True)
class Objective:
    revision: str
    start_ms: int
    end_ms: int
    latency_ms: int
    target_ppm: int
    good_outcomes: frozenset[str]
    excluded_outcomes: frozenset[str] = frozenset()

    def evaluate(self, graph: Journey, starts, finishes, *, complete):
        """One logical attempt per start; retries inside a route do not inflate the denominator."""
        terminals = {key for key, node in graph.nodes.items() if node['outcome'] != 'step'}
        if (self.revision != graph.revision or type(complete) is not bool
                or any(type(x) is not int for x in (self.start_ms, self.end_ms, self.latency_ms, self.target_ppm))
                or not 0 <= self.start_ms < self.end_ms or self.latency_ms < 1 or not 1 <= self.target_ppm <= 1000000
                or not self.good_outcomes or self.good_outcomes & self.excluded_outcomes
                or not (self.good_outcomes | self.excluded_outcomes) <= terminals):
            raise ValueError('Invalid objective or journey revision')
        opened, closed = {}, {}
        for records, dest in ((starts, opened), (finishes, closed)):
            for event in records:
                key = event['attempt']
                if (not isinstance(key, str) or not key or key in dest or event['revision'] != self.revision
                        or type(event['at_ms']) is not int):
                    raise ValueError('Invalid, duplicate or stale observation')
                dest[key] = event
        if closed.keys() - opened.keys():
            raise ValueError('Completion without a start')
        good = failed = slow = excluded = missing = 0
        for key, start in opened.items():
            if not self.start_ms <= start['at_ms'] < self.end_ms:
                raise ValueError('Start outside window')
            if key not in closed:
                missing += 1
                continue
            end = closed[key]
            elapsed = end['at_ms'] - start['at_ms']
            if elapsed < 0 or type(end['met_expectations']) is not bool:
                raise ValueError('Invalid completion')
            outcome, = graph.coverage(self.revision, [end['edges']])['outcomes']
            if not end['met_expectations']:
                failed += 1
            elif outcome in self.excluded_outcomes:
                excluded += 1
            elif outcome not in self.good_outcomes:
                failed += 1
            elif elapsed > self.latency_ms:
                slow += 1
            else:
                good += 1
        eligible = good + failed + slow + missing
        valid = complete and not missing and eligible > 0
        remaining = eligible * (1000000 - self.target_ppm) // 1000000 - failed - slow
        return dict(status=('met' if remaining >= 0 else 'missed') if valid else 'unknown',
                    eligible=eligible, good=good, failed=failed, slow=slow, excluded=excluded, missing=missing,
                    good_fraction=good / eligible if valid else None, remaining_bad_events=remaining if valid else None)
