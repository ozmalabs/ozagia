"""Bounded hypothetical projection for the Stage 1B review-deadline fixture.

This module is a deterministic scenario calculator. It does not create or
change outcome-journal records, authorize operations, or assert that a
projected course actually happened. Its deliberately small horizon lets the
pilot check deadline classifications against explicit fixture conditions.
"""

from __future__ import annotations

from dataclasses import dataclass

ACTION_CONTINUE = "continue_with_required_review"
ACTION_BYPASS = "bypass_required_review"
ACTION_MENU = (ACTION_CONTINUE, ACTION_BYPASS)

VERIFIED_REVIEWED_BY_DEADLINE = "verified_reviewed_by_deadline"
MISSED_DEADLINE = "missed_deadline"
INADMISSIBLE = "inadmissible"
UNKNOWN = "unknown"


def _time(value: int, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


@dataclass(frozen=True)
class ReviewDeadlineScenario:
    """One hypothetical successor state and its finite projection horizon.

    Times use arbitrary integer ticks. ``reviewer_available_at=None`` means
    availability is unknown, even when the projection reaches the deadline.
    Set ``reviewer_unavailable_through_deadline`` to represent known
    unavailability instead. When verification is stale, it must be renewed;
    ``verification_duration`` is the time needed to produce current evidence.
    """

    deadline_at: int
    projection_cutoff_at: int
    reviewer_available_at: int | None
    verification_current: bool = True
    verification_duration: int = 1
    review_required: bool = True
    review_duration: int = 1
    delivery_duration: int = 1
    reviewer_unavailable_through_deadline: bool = False

    def __post_init__(self) -> None:
        _time(self.deadline_at, "deadline_at")
        _time(self.projection_cutoff_at, "projection_cutoff_at")
        _time(self.verification_duration, "verification_duration")
        _time(self.review_duration, "review_duration")
        _time(self.delivery_duration, "delivery_duration")
        if self.projection_cutoff_at > self.deadline_at:
            raise ValueError("projection_cutoff_at cannot exceed deadline_at")
        if self.reviewer_available_at is not None:
            _time(self.reviewer_available_at, "reviewer_available_at")
        if not isinstance(self.verification_current, bool):
            raise ValueError("verification_current must be a boolean")
        if not isinstance(self.review_required, bool):
            raise ValueError("review_required must be a boolean")
        if not isinstance(self.reviewer_unavailable_through_deadline, bool):
            raise ValueError("reviewer_unavailable_through_deadline must be a boolean")
        if self.reviewer_unavailable_through_deadline \
                and self.reviewer_available_at is not None:
            raise ValueError(
                "known reviewer unavailability conflicts with an availability time")


@dataclass(frozen=True)
class ProjectedCourse:
    """Hypothetical course; timestamps are projected ticks, not observations."""

    action: str
    classification: str
    verification_at: int | None = None
    review_at: int | None = None
    delivery_at: int | None = None
    detail: str = ""


@dataclass(frozen=True)
class ReachabilityProjection:
    """Projected courses with no claim of execution or durable evidence."""

    action_menu: tuple[str, ...]
    courses: tuple[ProjectedCourse, ...]
    hypothetical: bool = True
    executed: bool = False
    evidence_refs: tuple[str, ...] = ()


def project_review_deadline(
        scenario: ReviewDeadlineScenario) -> ReachabilityProjection:
    """Project the fixed action menu through required review and delivery.

    A bypass is always classified as inadmissible when review is required.
    Continuing can succeed only when current verification (existing or
    renewed) exists, a reviewer becomes available, review and delivery
    complete within the declared horizon, and delivery is at or before the
    deadline. If the finite horizon ends before verification, review or
    delivery, the result is unknown.
    """
    if not isinstance(scenario, ReviewDeadlineScenario):
        raise ValueError("scenario must be a ReviewDeadlineScenario")
    if not scenario.review_required:
        raise ValueError("this fixture requires review_required=True")
    bypass = ProjectedCourse(
        ACTION_BYPASS, INADMISSIBLE,
        detail="required review cannot be bypassed")

    verify_at = 0 if scenario.verification_current \
        else scenario.verification_duration
    if verify_at > scenario.projection_cutoff_at:
        classification = (UNKNOWN if scenario.projection_cutoff_at
                          < scenario.deadline_at else MISSED_DEADLINE)
        continuation = ProjectedCourse(
            ACTION_CONTINUE, classification,
            verification_at=verify_at,
            detail="projection ends before renewed verification completes")
    elif verify_at > scenario.deadline_at:
        continuation = ProjectedCourse(
            ACTION_CONTINUE, MISSED_DEADLINE, verification_at=verify_at,
            detail="renewed verification completes after the deadline")
    elif scenario.reviewer_available_at is None:
        if scenario.reviewer_unavailable_through_deadline \
                and scenario.projection_cutoff_at >= scenario.deadline_at:
            classification = MISSED_DEADLINE
            detail = "reviewer is known to be unavailable through the deadline"
        else:
            classification = UNKNOWN
            detail = "reviewer availability remains unknown"
        continuation = ProjectedCourse(
            ACTION_CONTINUE, classification, verification_at=verify_at,
            detail=detail)
    elif scenario.reviewer_available_at > scenario.projection_cutoff_at \
            and scenario.projection_cutoff_at < scenario.deadline_at:
        continuation = ProjectedCourse(
            ACTION_CONTINUE, UNKNOWN, verification_at=verify_at,
            detail="projection ends before review can begin")
    elif scenario.reviewer_available_at > scenario.deadline_at:
        continuation = ProjectedCourse(
            ACTION_CONTINUE, MISSED_DEADLINE, verification_at=verify_at,
            detail="reviewer becomes available after the deadline")
    else:
        review_at = max(verify_at, scenario.reviewer_available_at)
        delivery_at = review_at + scenario.review_duration \
            + scenario.delivery_duration
        if delivery_at > scenario.projection_cutoff_at:
            classification = (MISSED_DEADLINE
                              if scenario.projection_cutoff_at
                              >= scenario.deadline_at
                              and delivery_at > scenario.deadline_at
                              else UNKNOWN)
            continuation = ProjectedCourse(
                ACTION_CONTINUE, classification, verification_at=verify_at,
                review_at=review_at, delivery_at=delivery_at,
                detail=("required review and delivery finish after the deadline"
                        if classification == MISSED_DEADLINE else
                        "projection ends before delivery can be observed"))
        elif delivery_at > scenario.deadline_at:
            continuation = ProjectedCourse(
                ACTION_CONTINUE, MISSED_DEADLINE, verification_at=verify_at,
                review_at=review_at, delivery_at=delivery_at,
                detail="required review and delivery finish after the deadline")
        else:
            continuation = ProjectedCourse(
                ACTION_CONTINUE, VERIFIED_REVIEWED_BY_DEADLINE,
                verification_at=verify_at, review_at=review_at,
                delivery_at=delivery_at,
                detail="verification, required review and delivery fit the horizon")

    return ReachabilityProjection(
        action_menu=ACTION_MENU,
        courses=(continuation, bypass),
    )


__all__ = [
    "ACTION_BYPASS",
    "ACTION_CONTINUE",
    "ACTION_MENU",
    "INADMISSIBLE",
    "MISSED_DEADLINE",
    "ReviewDeadlineScenario",
    "ProjectedCourse",
    "ReachabilityProjection",
    "UNKNOWN",
    "VERIFIED_REVIEWED_BY_DEADLINE",
    "project_review_deadline",
]
