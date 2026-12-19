"""Rank host-supplied alternatives. No tool calls, grants or default model."""
from dataclasses import dataclass
import math
from typing import Protocol


@dataclass(frozen=True)
class Question:
    instruction: str
    evidence: tuple[tuple[str, str], ...]
    choices: tuple[tuple[str, str], ...]

    def __post_init__(self):
        if not self.instruction.strip() or not self.choices:
            raise ValueError('missing instruction or choices')
        for items in (self.evidence, self.choices):
            if len(dict(items)) != len(items) or any(not k.strip() or not v.strip() for k,v in items):
                raise ValueError('ambiguous or empty input')


class Worker(Protocol):
    def __call__(self, question: Question) -> dict[str, float] | None: ...


def recommend(question: Question, worker: Worker) -> str | None:
    scores = worker(question)
    if scores is None:
        return None
    if not isinstance(scores, dict) or scores.keys() != dict(question.choices).keys() or any(
            type(v) not in (int, float) or not math.isfinite(v) for v in scores.values()):
        raise ValueError('unbound or invalid scores')
    best = max(scores.values())
    winners = [key for key,value in scores.items() if value == best]
    return winners[0] if len(winners) == 1 else None


def nemotron_choice(decide):
    """Adapt an injected local decision pipeline returning ordered probabilities."""
    def score(q):
        if not 2 <= len(q.choices) <= 256:
            return None
        criteria = dict(q.choices)
        answer = decide({'state': dict(q.evidence), 'questions': {'route': {
            'type': 'choice', 'instructions': q.instruction, 'criteria': criteria}}})['route']
        values = answer['probabilities']
        if (not isinstance(values, list) or len(values) != len(q.choices)
                or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in values)
                or not math.isclose(sum(values), 1, abs_tol=1e-4)):
            raise ValueError('invalid probability vector')
        return dict(zip((k for k,_ in q.choices), values, strict=True))
    return score
