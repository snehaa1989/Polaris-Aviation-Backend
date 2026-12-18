## a. Choosing between competing duties

`planner.optimizer.select_duties` first filters the supplied proposals through
`planner.duty.evaluate_duty`, then enumerates every combination of zero, one,
or two legal duties with `itertools.combinations`. It rejects combinations
whose duties share a leg and compares feasible candidates by the tuple
`(covered legs, -crew count, -total waiting time)`. Tuple ordering applies the
assignment's priorities in order. Proposal IDs are sorted first, making
otherwise-equal choices deterministic.

This is exact for the assignment's search space: it examines all permitted
combinations rather than assuming a locally best duty leads to a globally best
plan. With `D` proposals and at most `K=3` legs per duty, legality checks and
enumeration take `O(D²K)` time and `O(DK)` space. Since `D` is capped at 12 and
`K` at 3, at most `1 + 12 + C(12,2) = 79` combinations are considered.
`test_optimizer_matches_independent_brute_force_reference` compares the
optimizer's score with a separate exhaustive test oracle, and
`test_two_shorter_compatible_duties_beat_greedy_longest_duty` covers a case
where taking the longest duty first would lose coverage.

The separately callable `planner.validator.validate_plan` checks feasibility
and reported fields, not optimality, so a valid but suboptimal plan can pass.
Generated plans are validated in `planner.service._create_validated_plan`
before they are returned.

## b. Changed-time example

The example uses these ordered flights and proposals:

| Leg | Route | Initial time |
| --- | --- | --- |
| L1 | A to B | 09:00–09:30 |
| L2 | B to C | 09:45–10:15 |
| L3 | C to D | 10:25–10:55 |

- P1: `[L1, L2]`
- P2: `[L1]`
- P3: `[L2, L3]`

Before the update, P1 has exactly 15 minutes between legs and is legal. P3 has
only 10 minutes between L2 and L3, so it is illegal. The best plan selects P1,
covers L1 and L2, and leaves L3 uncovered (PARTIAL).

Update L2 to **09:35–10:05**. P1 then has only 5 minutes between L1 and L2 and
becomes illegal. P3 now has 20 minutes between L2 and L3, so P2 and P3 are
compatible and together cover all three legs. The updated plan selects P2 and
P3 (COMPLETE). This scenario is covered by
`ReplanningTests.test_candidate_authored_changed_time_example`, which uses
minute values from midnight and checks both snapshots and their status.

## c. Design choice and test

The optimizer uses exhaustive enumeration instead of a greedy “longest duty
first” strategy. Greedy selection is simpler, but overlapping proposals can
make the longest individual duty block a better pair. Given the small stated
limit of 12 proposals and a maximum of two crews, enumeration is inexpensive
and guarantees the best feasible combination under the specified priorities.

`OptimalPlanSelectionTests.test_two_shorter_compatible_duties_beat_greedy_longest_duty`
would catch a regression to longest-first selection: it presents a three-leg
duty and two compatible shorter duties that together cover four distinct legs.
The expected result is the pair, not the individually longer duty. The full
test run also includes a separate brute-force comparison; the latest verified
result was **40 tests passed** with
`python -m unittest discover -s tests -v`.
