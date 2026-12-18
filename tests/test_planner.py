from __future__ import annotations

import itertools
import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Mapping, Sequence

from planner.duty import evaluate_duty
from planner.models import InputData, Leg, Plan, parse_input
from planner.optimizer import select_duties
from planner.service import generate_plans, plan_scenarios
from planner.validator import PlanValidationError, validate_plan

ROOT = Path(__file__).resolve().parents[1]


def _raw_leg(
    leg_id: str,
    origin: str,
    destination: str,
    depart: int,
    arrive: int,
) -> dict[str, object]:
    return {
        "id": leg_id,
        "origin": origin,
        "destination": destination,
        "depart": depart,
        "arrive": arrive,
    }


def _leg_map(*legs: Leg) -> dict[str, Leg]:
    return {leg.id: leg for leg in legs}


def _data(
    legs: Sequence[dict[str, object]],
    proposals: Mapping[str, Sequence[str]],
    updates: Sequence[dict[str, object]] = (),
) -> InputData:
    return parse_input(
        {
            "legs": list(legs),
            "proposals": {duty_id: list(leg_ids) for duty_id, leg_ids in proposals.items()},
            "updates": list(updates),
        }
    )


def _independent_duty_is_legal(
    leg_ids: Sequence[str],
    timetable: Mapping[str, Leg],
) -> tuple[bool, int]:
    """Test oracle for legality; intentionally does not call production code."""
    if not 1 <= len(leg_ids) <= 3:
        return False, 0
    legs = [timetable.get(leg_id) for leg_id in leg_ids]
    if any(leg is None for leg in legs):
        return False, 0
    concrete_legs = [leg for leg in legs if leg is not None]
    if any(leg.depart >= leg.arrive for leg in concrete_legs):
        return False, 0
    waiting = 0
    for current, following in zip(concrete_legs, concrete_legs[1:]):
        gap = following.depart - current.arrive
        if current.destination != following.origin or gap < 15:
            return False, waiting
        waiting += gap
    elapsed = concrete_legs[-1].arrive - concrete_legs[0].depart
    return elapsed <= 90, waiting


def _independent_best_score(
    timetable: Mapping[str, Leg],
    proposals: Mapping[str, Sequence[str]],
) -> tuple[int, int, int]:
    """Exhaustively score combinations as a separate optimizer test oracle."""
    duty_ids = tuple(proposals)
    best = (0, 0, 0)
    for size in range(3):
        for selected in itertools.combinations(duty_ids, size):
            covered: set[str] = set()
            waiting = 0
            valid = True
            for duty_id in selected:
                legal, duty_wait = _independent_duty_is_legal(
                    proposals[duty_id], timetable
                )
                duty_legs = set(proposals[duty_id])
                if not legal or covered.intersection(duty_legs):
                    valid = False
                    break
                covered.update(duty_legs)
                waiting += duty_wait
            if valid:
                best = max(best, (len(covered), -size, -waiting))
    return best


def _plan_score(
    selected: Sequence[str],
    timetable: Mapping[str, Leg],
    proposals: Mapping[str, Sequence[str]],
) -> tuple[int, int, int]:
    covered = {
        leg_id for duty_id in selected for leg_id in proposals[duty_id]
    }
    waiting = sum(
        evaluate_duty(proposals[duty_id], timetable).waiting_time
        for duty_id in selected
    )
    return len(covered), -len(selected), -waiting


class DutyLegalityTests(unittest.TestCase):
    def test_exactly_fifteen_minutes_connection_is_legal(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 20),
            Leg("L2", "B", "C", 35, 55),
        )

        evaluation = evaluate_duty(("L1", "L2"), timetable)

        self.assertTrue(evaluation.legal)
        self.assertEqual(evaluation.waiting_time, 15)

    def test_fourteen_minute_connection_is_illegal(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 20),
            Leg("L2", "B", "C", 34, 55),
        )
        self.assertFalse(evaluate_duty(("L1", "L2"), timetable).legal)

    def test_exactly_ninety_minutes_is_legal_and_ninety_one_is_illegal(self) -> None:
        exact = _leg_map(
            Leg("L1", "A", "B", 0, 20),
            Leg("L2", "B", "C", 35, 90),
        )
        over = _leg_map(
            Leg("L1", "A", "B", 0, 20),
            Leg("L2", "B", "C", 35, 91),
        )

        self.assertTrue(evaluate_duty(("L1", "L2"), exact).legal)
        self.assertFalse(evaluate_duty(("L1", "L2"), over).legal)

    def test_single_leg_over_ninety_minutes_is_illegal(self) -> None:
        timetable = _leg_map(Leg("L1", "A", "B", 0, 91))
        self.assertFalse(evaluate_duty(("L1",), timetable).legal)

    def test_mismatched_stations_are_illegal(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 20),
            Leg("L2", "X", "C", 35, 55),
        )
        self.assertFalse(evaluate_duty(("L1", "L2"), timetable).legal)

    def test_chronologically_incompatible_legs_are_illegal(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 40, 60),
            Leg("L2", "B", "C", 30, 50),
        )
        self.assertFalse(evaluate_duty(("L1", "L2"), timetable).legal)

    def test_waiting_time_sums_all_gaps(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "B", "C", 25, 35),
            Leg("L3", "C", "D", 55, 65),
        )

        evaluation = evaluate_duty(("L1", "L2", "L3"), timetable)

        self.assertTrue(evaluation.legal)
        self.assertEqual(evaluation.waiting_time, 35)

    def test_supplied_duty_order_is_preserved(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 20),
            Leg("L2", "B", "C", 35, 55),
        )
        self.assertTrue(evaluate_duty(("L1", "L2"), timetable).legal)
        self.assertFalse(evaluate_duty(("L2", "L1"), timetable).legal)


class OptimalPlanSelectionTests(unittest.TestCase):
    def test_maximum_coverage_takes_priority(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "B", "C", 25, 35),
            Leg("L3", "C", "D", 50, 60),
            Leg("L4", "D", "E", 80, 85),
        )
        proposals = {
            "long": ("L1", "L2", "L3"),
            "left": ("L1", "L2"),
            "right": ("L3", "L4"),
        }
        selected = select_duties(timetable, proposals)
        self.assertEqual(set(selected), {"left", "right"})
        self.assertEqual(_plan_score(selected, timetable, proposals)[0], 4)

    def test_two_shorter_compatible_duties_beat_greedy_longest_duty(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "B", "C", 25, 35),
            Leg("L3", "C", "D", 50, 60),
            Leg("L4", "D", "E", 80, 85),
        )
        proposals = {
            "longest": ("L1", "L2", "L3"),
            "left": ("L1", "L2"),
            "right": ("L3", "L4"),
        }
        self.assertEqual(set(select_duties(timetable, proposals)), {"left", "right"})

    def test_fewer_crews_win_when_coverage_is_equal(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "B", "C", 25, 35),
        )
        proposals = {
            "combined": ("L1", "L2"),
            "first": ("L1",),
            "second": ("L2",),
        }
        self.assertEqual(select_duties(timetable, proposals), ("combined",))

    def test_lower_total_waiting_time_wins_after_coverage_and_crews(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "B", "C", 30, 40),
            Leg("L3", "C", "D", 55, 65),
        )
        proposals = {
            "first_then_second": ("L1",),
            "long_wait_pair": ("L1", "L2"),
            "short_wait_pair": ("L2", "L3"),
        }
        selected = select_duties(timetable, proposals)
        self.assertEqual(set(selected), {"first_then_second", "short_wait_pair"})
        self.assertEqual(_plan_score(selected, timetable, proposals), (3, -2, -15))

    def test_duties_sharing_a_leg_are_never_combined(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 20),
            Leg("L2", "X", "Y", 0, 20),
        )
        proposals = {"first": ("L1",), "duplicate": ("L1",), "other": ("L2",)}
        selected = select_duties(timetable, proposals)
        self.assertEqual(len(selected), 2)
        self.assertEqual(_plan_score(selected, timetable, proposals)[0], 2)
        self.assertFalse(
            set(proposals[selected[0]]).intersection(proposals[selected[1]])
        )

    def test_no_more_than_two_duties_are_selected(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "C", "D", 0, 10),
            Leg("L3", "E", "F", 0, 10),
        )
        proposals = {f"P{i}": (f"L{i}",) for i in range(1, 4)}
        self.assertEqual(len(select_duties(timetable, proposals)), 2)

    def test_equally_optimal_solutions_are_accepted(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "C", "D", 0, 10),
        )
        proposals = {
            "A1": ("L1",),
            "A2": ("L2",),
            "B1": ("L1",),
            "B2": ("L2",),
        }
        selected = select_duties(timetable, proposals)
        self.assertEqual(_plan_score(selected, timetable, proposals), (2, -2, 0))

    def test_empty_and_unusable_proposals_select_no_duties(self) -> None:
        timetable = _leg_map(Leg("L1", "A", "B", 0, 91))
        self.assertEqual(select_duties(timetable, {}), ())
        self.assertEqual(select_duties(timetable, {"too_long": ("L1",)}), ())

    def test_optimizer_matches_independent_brute_force_reference(self) -> None:
        timetable = _leg_map(
            Leg("L1", "A", "B", 0, 10),
            Leg("L2", "B", "C", 25, 35),
            Leg("L3", "C", "D", 50, 60),
            Leg("L4", "X", "Y", 0, 20),
            Leg("L5", "Y", "Z", 35, 55),
            Leg("L6", "M", "N", 0, 91),
        )
        proposals = {
            "P1": ("L1", "L2", "L3"),
            "P2": ("L1", "L2"),
            "P3": ("L2", "L3"),
            "P4": ("L4", "L5"),
            "P5": ("L1",),
            "P6": ("L3",),
            "P7": ("L6",),
            "P8": ("L4",),
            "P9": ("L5",),
            "P10": ("L1", "L2"),
            "P11": ("L2", "L3"),
            "P12": ("L4", "L5"),
        }

        selected = select_duties(timetable, proposals)

        self.assertEqual(
            _plan_score(selected, timetable, proposals),
            _independent_best_score(timetable, proposals),
        )


class ReplanningTests(unittest.TestCase):
    def test_supplied_example_has_expected_base_and_updated_plan(self) -> None:
        with (ROOT / "Example input.json").open(encoding="utf-8") as input_file:
            result = generate_plans(json.load(input_file))

        plans = result["plans"]
        self.assertEqual([plan["snapshot"] for plan in plans], ["base", "delay-L3"])
        self.assertEqual(plans[0]["selected"], ["P1", "P4"])
        self.assertEqual(plans[0]["uncovered"], [])
        self.assertEqual(plans[0]["status"], "COMPLETE")
        self.assertIn(plans[1]["selected"], (["P2", "P4"], ["P3", "P4"]))
        self.assertEqual(plans[1]["uncovered"], ["L3"])
        self.assertEqual(plans[1]["status"], "PARTIAL")

    def test_previously_legal_duty_becomes_illegal_and_both_times_replace(self) -> None:
        data = _data(
            [
                _raw_leg("L1", "A", "B", 0, 20),
                _raw_leg("L2", "B", "C", 35, 55),
            ],
            {"P1": ("L1", "L2")},
            [
                {
                    "name": "delay",
                    "leg": "L2",
                    "depart": 34,
                    "arrive": 54,
                }
            ],
        )

        plans = plan_scenarios(data)

        self.assertEqual(plans[0].selected, ("P1",))
        self.assertEqual(plans[1].selected, ())
        self.assertEqual(plans[1].uncovered, ("L1", "L2"))
        self.assertEqual(data.legs[1], Leg("L2", "B", "C", 35, 55))

    def test_arrival_replacement_can_invalidate_a_single_leg_duty(self) -> None:
        data = _data(
            [_raw_leg("L1", "A", "B", 0, 20)],
            {"P1": ("L1",)},
            [{"name": "longer", "leg": "L1", "depart": 1, "arrive": 92}],
        )

        plans = plan_scenarios(data)

        self.assertEqual(plans[0].selected, ("P1",))
        self.assertEqual(plans[1].selected, ())
        self.assertEqual(data.updates[0].depart, 1)
        self.assertEqual(data.updates[0].arrive, 92)

    def test_multiple_updates_accumulate_and_snapshots_keep_order_and_state(self) -> None:
        data = _data(
            [
                _raw_leg("L1", "A", "B", 20, 30),
                _raw_leg("L2", "B", "C", 45, 90),
            ],
            {"P1": ("L1", "L2"), "P2": ("L1",), "P3": ("L2",)},
            [
                {"name": "first", "leg": "L1", "depart": 10, "arrive": 30},
                {"name": "second", "leg": "L2", "depart": 45, "arrive": 105},
            ],
        )

        plans = plan_scenarios(data)

        self.assertEqual([plan.snapshot for plan in plans], ["base", "first", "second"])
        self.assertEqual([plan.selected for plan in plans], [("P1",), ("P1",), ("P2", "P3")])
        self.assertEqual(data.legs, (Leg("L1", "A", "B", 20, 30), Leg("L2", "B", "C", 45, 90)))
        self.assertEqual(plans[0].selected, ("P1",))
        self.assertEqual(plans[1].selected, ("P1",))

    def test_update_can_make_previously_illegal_duty_legal(self) -> None:
        data = _data(
            [
                _raw_leg("L1", "A", "B", 0, 10),
                _raw_leg("L2", "B", "C", 24, 30),
            ],
            {"P1": ("L1", "L2")},
            [{"name": "re-time", "leg": "L2", "depart": 25, "arrive": 31}],
        )

        plans = plan_scenarios(data)

        self.assertEqual(plans[0].selected, ())
        self.assertEqual(plans[1].selected, ("P1",))

    def test_candidate_authored_changed_time_example(self) -> None:
        data = _data(
            [
                _raw_leg("L1", "A", "B", 540, 570),
                _raw_leg("L2", "B", "C", 585, 615),
                _raw_leg("L3", "C", "D", 625, 655),
            ],
            {
                "P1": ("L1", "L2"),
                "P2": ("L1",),
                "P3": ("L2", "L3"),
            },
            [
                {
                    "name": "retime-L2",
                    "leg": "L2",
                    "depart": 575,
                    "arrive": 605,
                }
            ],
        )

        plans = plan_scenarios(data)

        self.assertEqual([plan.snapshot for plan in plans], ["base", "retime-L2"])
        self.assertEqual(plans[0].selected, ("P1",))
        self.assertEqual(plans[0].uncovered, ("L3",))
        self.assertEqual(plans[0].status, "PARTIAL")
        self.assertEqual(plans[1].selected, ("P2", "P3"))
        self.assertEqual(plans[1].uncovered, ())
        self.assertEqual(plans[1].status, "COMPLETE")

    def test_empty_timetable_is_complete_and_empty_updates_give_base_only(self) -> None:
        result = generate_plans({"legs": [], "proposals": {}, "updates": []})
        self.assertEqual(
            result,
            {"plans": [{"snapshot": "base", "selected": [], "uncovered": [], "status": "COMPLETE"}]},
        )

    def test_empty_proposals_and_unusable_proposals_leave_legs_uncovered(self) -> None:
        for proposals in ({}, {"too_long": ["L1"]}):
            result = generate_plans(
                {
                    "legs": [_raw_leg("L1", "A", "B", 0, 91)],
                    "proposals": proposals,
                    "updates": [],
                }
            )
            self.assertEqual(result["plans"][0]["selected"], [])
            self.assertEqual(result["plans"][0]["uncovered"], ["L1"])
            self.assertEqual(result["plans"][0]["status"], "PARTIAL")


class IndependentValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = _data(
            [
                _raw_leg("L1", "A", "B", 0, 20),
                _raw_leg("L2", "B", "C", 35, 55),
                _raw_leg("L3", "X", "Y", 0, 20),
            ],
            {
                "P1": ("L1", "L2"),
                "P2": ("L1",),
                "P3": ("L2",),
                "P4": ("L3",),
                "P5": ("L1", "L3"),
                "P6": ("L1", "L2", "L3"),
            },
        )
        self.timetable = {leg.id: leg for leg in self.data.legs}
        self.proposals = self.data.proposals

    def test_accepts_valid_optimal_plan(self) -> None:
        plan = Plan("base", ("P1", "P4"), (), "COMPLETE")
        validate_plan(plan, self.timetable, self.proposals, "base")

    def test_accepts_feasible_but_suboptimal_plan(self) -> None:
        plan = Plan("base", ("P2",), ("L2", "L3"), "PARTIAL")
        validate_plan(plan, self.timetable, self.proposals, "base")

    def test_rejects_incorrect_snapshot(self) -> None:
        plan = Plan("wrong", ("P1", "P4"), (), "COMPLETE")
        self._assert_invalid(plan)

    def test_rejects_unknown_and_duplicate_duty_ids(self) -> None:
        self._assert_invalid(Plan("base", ("missing",), ("L1", "L2", "L3"), "PARTIAL"))
        self._assert_invalid(Plan("base", ("P4", "P4"), ("L1", "L2"), "PARTIAL"))

    def test_rejects_more_than_two_crews(self) -> None:
        self._assert_invalid(Plan("base", ("P2", "P3", "P4"), (), "COMPLETE"))

    def test_rejects_overlapping_duties(self) -> None:
        self._assert_invalid(Plan("base", ("P1", "P2"), ("L3",), "PARTIAL"))

    def test_rejects_illegal_duties(self) -> None:
        timetable = dict(self.timetable)
        timetable["L2"] = replace(timetable["L2"], depart=34)
        plan = Plan("base", ("P1",), ("L3",), "PARTIAL")
        with self.assertRaises(PlanValidationError):
            validate_plan(plan, timetable, self.proposals, "base")

    def test_rejects_missing_extra_duplicate_and_unknown_uncovered_legs(self) -> None:
        plans = (
            Plan("base", ("P2",), ("L3",), "PARTIAL"),
            Plan("base", ("P2",), ("L2", "L3", "L1"), "PARTIAL"),
            Plan("base", ("P2",), ("L2", "L3", "L3"), "PARTIAL"),
            Plan("base", ("P2",), ("L2", "unknown"), "PARTIAL"),
        )
        for plan in plans:
            with self.subTest(uncovered=plan.uncovered):
                self._assert_invalid(plan)

    def test_rejects_incorrect_complete_or_partial_status(self) -> None:
        self._assert_invalid(Plan("base", ("P2",), ("L2", "L3"), "COMPLETE"))
        self._assert_invalid(Plan("base", ("P1", "P4"), (), "PARTIAL"))

    def test_accepts_empty_timetable_as_complete(self) -> None:
        validate_plan(Plan("base", (), (), "COMPLETE"), {}, {}, "base")

    def test_rejects_plan_that_becomes_illegal_after_update(self) -> None:
        updated = dict(self.timetable)
        updated["L2"] = replace(updated["L2"], depart=34)
        plan = Plan("base", ("P1", "P4"), (), "COMPLETE")
        with self.assertRaises(PlanValidationError):
            validate_plan(plan, updated, self.proposals, "base")

    def _assert_invalid(self, plan: Plan) -> None:
        with self.assertRaises(PlanValidationError):
            validate_plan(plan, self.timetable, self.proposals, "base")


class InputAndIntegrationTests(unittest.TestCase):
    def test_unsorted_input_legs_are_preserved_and_planned_correctly(self) -> None:
        result = generate_plans(
            {
                "legs": [
                    _raw_leg("L2", "B", "C", 35, 55),
                    _raw_leg("L1", "A", "B", 0, 20),
                ],
                "proposals": {"P1": ["L1", "L2"]},
                "updates": [],
            }
        )
        self.assertEqual(result["plans"][0]["selected"], ["P1"])
        self.assertEqual(result["plans"][0]["uncovered"], [])

    def test_single_leg_timetable_can_be_completed(self) -> None:
        result = generate_plans(
            {
                "legs": [_raw_leg("L1", "A", "B", 0, 90)],
                "proposals": {"P1": ["L1"]},
                "updates": [],
            }
        )
        self.assertEqual(
            result["plans"][0],
            {"snapshot": "base", "selected": ["P1"], "uncovered": [], "status": "COMPLETE"},
        )

    def test_maximum_supported_input_size(self) -> None:
        legs = [
            _raw_leg(f"L{i}", f"O{i}", f"D{i}", i * 100, i * 100 + 20)
            for i in range(10)
        ]
        proposals = {f"P{i}": [f"L{i % 10}"] for i in range(12)}
        updates = [
            {
                "name": f"update-{index}",
                "leg": f"L{index}",
                "depart": index * 100 + 1,
                "arrive": index * 100 + 21,
            }
            for index in range(5)
        ]

        result = generate_plans(
            {"legs": legs, "proposals": proposals, "updates": updates}
        )

        self.assertEqual(len(result["plans"]), 6)
        self.assertEqual(
            [plan["snapshot"] for plan in result["plans"]],
            ["base", "update-0", "update-1", "update-2", "update-3", "update-4"],
        )
        self.assertTrue(all(len(plan["selected"]) <= 2 for plan in result["plans"]))

    def test_cli_writes_valid_json_with_exact_output_schema(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), str(ROOT / "Example input.json")],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(set(result), {"plans"})
        self.assertTrue(result["plans"])
        for plan in result["plans"]:
            self.assertEqual(
                set(plan), {"snapshot", "selected", "uncovered", "status"}
            )
        self.assertEqual(completed.stderr, "")


if __name__ == "__main__":
    unittest.main()
