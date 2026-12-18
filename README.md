# Polaris Aviation duty planner

A standard-library Python command-line application that checks supplied flight
duties, selects the best feasible combination for up to two crews, and replans
after each sequential timetable update.

## Prerequisites

- Python 3.11 or newer
- No third-party Python packages

## Project structure

```text
.
├── main.py
├── planner/
│   ├── __init__.py
│   ├── duty.py
│   ├── models.py
│   ├── optimizer.py
│   ├── service.py
│   └── validator.py
├── tests/
│   └── test_planner.py
├── Example input.json
├── README.md
└── .gitignore
```

## Installation and setup

The project has no package installation step. Create an isolated virtual
environment if desired.

### Windows (PowerShell)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell prevents environment activation, run commands directly with
`.venv\Scripts\python.exe`.

### macOS

```bash
python3.11 -m venv .venv
source .venv/bin/activate
```

### Linux

```bash
python3.11 -m venv .venv
source .venv/bin/activate
```

No dependencies need to be installed after activation.

## Run the planner

Pass the input JSON path as the only positional argument:

```text
python main.py "Example input.json"
```

The output is JSON written to standard output. Input and planning errors are
reported on standard error, and a nonzero exit code indicates failure.

## Input and output

Input is one JSON object with:

- `legs`: up to 10 objects with unique string `id`, string `origin` and
  `destination`, and integer `depart` and `arrive` minutes.
- `proposals`: up to 12 duty IDs mapped to ordered lists of one to three
  distinct, known leg IDs.
- `updates`: up to 5 objects with a unique `name`, known `leg`, and replacement
  integer `depart` and `arrive` values.

Times are same-day minutes from midnight; departure must precede arrival.
Updates replace both times and accumulate in input order. A result includes a
`base` plan followed by one plan per update, in the same order:

```json
{
  "plans": [
    {
      "snapshot": "base",
      "selected": ["P1", "P4"],
      "uncovered": [],
      "status": "COMPLETE"
    }
  ]
}
```

Each plan reports selected duty IDs, every uncovered leg ID exactly once, and
`COMPLETE` or `PARTIAL`. Duties must connect in their supplied order, with at
least 15 minutes between legs and no more than 90 minutes from first departure
to final arrival. Selection maximizes covered legs, then minimizes crews, then
minimizes waiting time.

### Supplied example

Run:

```text
python main.py "Example input.json"
```

The supplied input produces:

```json
{
  "plans": [
    {
      "snapshot": "base",
      "selected": ["P1", "P4"],
      "uncovered": [],
      "status": "COMPLETE"
    },
    {
      "snapshot": "delay-L3",
      "selected": ["P2", "P4"],
      "uncovered": ["L3"],
      "status": "PARTIAL"
    }
  ]
}
```

`P3` and `P4` are an equally optimal updated selection; deterministic tie
resolution may instead choose `P2` and `P4`.

## Run the tests

From the project root:

```text
python -m unittest discover -s tests -v
```

Tests use only the Python standard library.

## Call the independent validator

`planner.validator.validate_plan` accepts a `Plan`, a timetable mapping leg
IDs to `Leg` instances, the supplied proposal mapping, and the expected
snapshot label. It raises `PlanValidationError` if the plan fails feasibility
or reporting checks. It intentionally does not check whether the plan is
optimal.

```python
from planner.models import Leg, Plan
from planner.validator import validate_plan

timetable = {"L1": Leg("L1", "A", "B", 0, 20)}
proposals = {"P1": ("L1",)}
plan = Plan("base", ("P1",), (), "COMPLETE")
validate_plan(plan, timetable, proposals, "base")
```

Every plan returned by the application is passed through this validator.

## Limitations and submission note

The planner follows the assignment input limits (10 legs, 12 proposals, and 5
updates), assumes the supplied times are valid same-day minutes, and does not
generate or modify duties. It selects from proposals only.

`DECISIONS.md` is intentionally not included: the candidate must write the
assignment's written answers independently.
