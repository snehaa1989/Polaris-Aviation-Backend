"""Application service for planning a base timetable and sequential updates."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping

from planner.models import InputData, Leg, Plan, parse_input
from planner.optimizer import select_duties
from planner.validator import validate_plan


def plan_scenarios(data: InputData) -> tuple[Plan, ...]:
    """Create and independently validate one plan for the base and each update."""
    timetable = {leg.id: leg for leg in data.legs}
    plans = [_create_validated_plan("base", timetable, data.proposals)]

    for update in data.updates:
        timetable = dict(timetable)
        timetable[update.leg] = replace(
            timetable[update.leg],
            depart=update.depart,
            arrive=update.arrive,
        )
        plans.append(_create_validated_plan(update.name, timetable, data.proposals))

    return tuple(plans)


def generate_plans(raw_input: Mapping[str, Any]) -> dict[str, list[dict[str, object]]]:
    """Parse input and return the assignment's JSON output structure."""
    data = parse_input(raw_input)
    return {"plans": [plan.to_dict() for plan in plan_scenarios(data)]}


def _create_validated_plan(
    snapshot: str,
    timetable: Mapping[str, Leg],
    proposals: Mapping[str, tuple[str, ...]],
) -> Plan:
    selected = select_duties(timetable, proposals)
    covered = {
        leg_id
        for duty_id in selected
        for leg_id in proposals[duty_id]
    }
    uncovered = tuple(leg_id for leg_id in timetable if leg_id not in covered)
    plan = Plan(
        snapshot=snapshot,
        selected=selected,
        uncovered=uncovered,
        status="COMPLETE" if not uncovered else "PARTIAL",
    )
    validate_plan(plan, timetable, proposals, snapshot)
    return plan
