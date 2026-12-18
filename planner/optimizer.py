"""Exact selection of up to two non-overlapping legal duties."""

from __future__ import annotations

from itertools import combinations
from typing import Mapping, Sequence

from planner.duty import evaluate_duty
from planner.models import Leg

MAX_CREWS = 2


def select_duties(
    timetable: Mapping[str, Leg],
    proposals: Mapping[str, Sequence[str]],
) -> tuple[str, ...]:
    """Return the globally best feasible duty IDs using exhaustive enumeration."""
    legal: list[tuple[str, frozenset[str], int]] = []
    for duty_id in sorted(proposals):
        leg_ids = tuple(proposals[duty_id])
        evaluation = evaluate_duty(leg_ids, timetable)
        if evaluation.legal:
            legal.append((duty_id, frozenset(leg_ids), evaluation.waiting_time))

    best_ids: tuple[str, ...] = ()
    best_score = (0, 0, 0)
    for crew_count in range(MAX_CREWS + 1):
        for crew_duties in combinations(legal, crew_count):
            covered: set[str] = set()
            total_waiting = 0
            for _, duty_legs, waiting_time in crew_duties:
                if covered.intersection(duty_legs):
                    break
                covered.update(duty_legs)
                total_waiting += waiting_time
            else:
                candidate_ids = tuple(item[0] for item in crew_duties)
                score = (len(covered), -crew_count, -total_waiting)
                if score > best_score:
                    best_score = score
                    best_ids = candidate_ids

    return best_ids
