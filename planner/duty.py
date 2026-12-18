"""Duty legality rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from planner.models import Leg

MIN_CONNECTION_MINUTES = 15
MAX_DUTY_MINUTES = 90
MAX_DUTY_LEGS = 3


@dataclass(frozen=True)
class DutyEvaluation:
    legal: bool
    waiting_time: int
    reason: str | None = None


def evaluate_duty(
    leg_ids: Sequence[str],
    timetable: Mapping[str, Leg],
) -> DutyEvaluation:
    """Check a supplied duty in order and report its inter-leg waiting time."""
    if not 1 <= len(leg_ids) <= MAX_DUTY_LEGS:
        return DutyEvaluation(False, 0, "A duty must contain one to three legs")

    legs: list[Leg] = []
    for leg_id in leg_ids:
        leg = timetable.get(leg_id)
        if leg is None:
            return DutyEvaluation(False, 0, f"Unknown leg: {leg_id}")
        if leg.depart >= leg.arrive:
            return DutyEvaluation(False, 0, f"Leg {leg_id} must depart before it arrives")
        legs.append(leg)

    waiting_time = 0
    for previous, following in zip(legs, legs[1:]):
        if previous.destination != following.origin:
            return DutyEvaluation(False, waiting_time, "Consecutive legs do not connect")
        wait = following.depart - previous.arrive
        if wait < MIN_CONNECTION_MINUTES:
            return DutyEvaluation(False, waiting_time, "Connection is shorter than 15 minutes")
        waiting_time += wait

    elapsed = legs[-1].arrive - legs[0].depart
    if elapsed > MAX_DUTY_MINUTES:
        return DutyEvaluation(False, waiting_time, "Duty exceeds 90 minutes")

    return DutyEvaluation(True, waiting_time)


def is_duty_legal(leg_ids: Sequence[str], timetable: Mapping[str, Leg]) -> bool:
    """Return whether the supplied duty is legal under the given timetable."""
    return evaluate_duty(leg_ids, timetable).legal
