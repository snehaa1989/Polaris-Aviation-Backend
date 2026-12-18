"""Independent feasibility and reporting validation for generated plans."""

from __future__ import annotations

from typing import Mapping, Sequence

from planner.duty import evaluate_duty
from planner.models import Leg, Plan


class PlanValidationError(ValueError):
    """Raised when a plan is infeasible or reports incorrect results."""


def validate_plan(
    plan: Plan,
    timetable: Mapping[str, Leg],
    proposals: Mapping[str, Sequence[str]],
    expected_snapshot: str,
) -> None:
    """Validate feasibility and reporting without evaluating plan optimality."""
    if plan.snapshot != expected_snapshot:
        raise PlanValidationError(
            f"Expected snapshot {expected_snapshot!r}, got {plan.snapshot!r}"
        )

    if len(plan.selected) != len(set(plan.selected)):
        raise PlanValidationError("Selected duty IDs must be unique")
    if len(plan.selected) > 2:
        raise PlanValidationError("A plan may use at most two crews")

    covered: set[str] = set()
    for duty_id in plan.selected:
        if duty_id not in proposals:
            raise PlanValidationError(f"Unknown selected duty: {duty_id}")
        evaluation = evaluate_duty(proposals[duty_id], timetable)
        if not evaluation.legal:
            raise PlanValidationError(
                f"Selected duty {duty_id} is illegal: {evaluation.reason}"
            )
        duty_legs = set(proposals[duty_id])
        if covered.intersection(duty_legs):
            raise PlanValidationError("Selected duties overlap on one or more legs")
        covered.update(duty_legs)

    if len(plan.uncovered) != len(set(plan.uncovered)):
        raise PlanValidationError("Uncovered leg IDs must not contain duplicates")
    unknown_uncovered = set(plan.uncovered) - set(timetable)
    if unknown_uncovered:
        raise PlanValidationError(
            f"Unknown uncovered legs: {sorted(unknown_uncovered)}"
        )

    expected_uncovered = set(timetable) - covered
    if set(plan.uncovered) != expected_uncovered:
        raise PlanValidationError(
            "Uncovered legs do not match the legs omitted from the selected duties"
        )

    expected_status = "COMPLETE" if not expected_uncovered else "PARTIAL"
    if plan.status != expected_status:
        raise PlanValidationError(
            f"Expected status {expected_status}, got {plan.status}"
        )
