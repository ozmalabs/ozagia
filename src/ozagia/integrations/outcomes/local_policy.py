"""Strict project policy for local calendar intake and consultation identity."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from ozagia.config import load_config_section
from ozagia.core.outcomes.errors import OutcomeValidationError

from .calendar_ics import MAX_ICS_BYTES, MAX_ICS_EVENTS

_MAX_NOTIFICATION_TITLE_BYTES = 256
_MAX_NOTIFICATION_MESSAGE_BYTES = 4096
_MAX_RESPONDENTS = 64
_RESPONDENT_RE = re.compile(r"local-tty-uid:[0-9]+\Z")
_KEYS = frozenset({
    "allowed_local_respondents",
    "calendar_max_bytes",
    "calendar_max_events",
    "notification_max_title_bytes",
    "notification_max_message_bytes",
})


@dataclass(frozen=True)
class LocalOutcomesPolicy:
    """Validated settings; defaults preserve existing local behavior."""

    allowed_local_respondents: tuple[str, ...] | None = None
    calendar_max_bytes: int = MAX_ICS_BYTES
    calendar_max_events: int = MAX_ICS_EVENTS
    notification_max_title_bytes: int = _MAX_NOTIFICATION_TITLE_BYTES
    notification_max_message_bytes: int = _MAX_NOTIFICATION_MESSAGE_BYTES


def load_local_outcomes_policy(root: str) -> LocalOutcomesPolicy:
    """Read the project ``[outcomes]`` table without creating state.

    The existing config precedence applies (legacy project config overrides
    versioned project config). Unknown keys, malformed source files and values
    outside the adapter's established hard limits fail before the caller
    initializes its workflow store.
    """
    section = load_config_section(root, "outcomes")
    if section.errors:
        detail = "; ".join(
            f"{error.path}: {error.message}" for error in section.errors)
        raise OutcomeValidationError(f"invalid outcomes project config: {detail}")
    unknown = sorted(set(section.values) - _KEYS)
    if unknown:
        raise OutcomeValidationError(
            f"unknown [outcomes] setting(s): {', '.join(unknown)}")
    values = section.values
    respondents: tuple[str, ...] | None = None
    if "allowed_local_respondents" in values:
        raw = values["allowed_local_respondents"]
        if (not isinstance(raw, list) or not 1 <= len(raw) <= _MAX_RESPONDENTS
                or any(not isinstance(item, str) for item in raw)):
            raise OutcomeValidationError(
                "outcomes.allowed_local_respondents must be a list "
                "of 1..64 local-tty-uid values")
        if any(not _RESPONDENT_RE.fullmatch(item) for item in raw):
            raise OutcomeValidationError(
                "outcomes.allowed_local_respondents entries must be "
                "local-tty-uid:<numeric uid>")
        if len(set(raw)) != len(raw):
            raise OutcomeValidationError(
                "outcomes.allowed_local_respondents must be unique")
        respondents = tuple(raw)
    return LocalOutcomesPolicy(
        allowed_local_respondents=respondents,
        calendar_max_bytes=_bounded_int(
            values, "calendar_max_bytes", MAX_ICS_BYTES),
        calendar_max_events=_bounded_int(
            values, "calendar_max_events", MAX_ICS_EVENTS),
        notification_max_title_bytes=_bounded_int(
            values, "notification_max_title_bytes",
            _MAX_NOTIFICATION_TITLE_BYTES),
        notification_max_message_bytes=_bounded_int(
            values, "notification_max_message_bytes",
            _MAX_NOTIFICATION_MESSAGE_BYTES),
    )


def _bounded_int(values: dict[str, Any], key: str, maximum: int) -> int:
    value = values.get(key, maximum)
    if (isinstance(value, bool) or not isinstance(value, int)
            or not 1 <= value <= maximum):
        raise OutcomeValidationError(
            f"outcomes.{key} must be an integer from 1 to {maximum}")
    return value


__all__ = ["LocalOutcomesPolicy", "load_local_outcomes_policy"]
