"""Command-line entry point for the duty planner."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from planner.service import generate_plans


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan legal aviation duties.")
    parser.add_argument("input", type=Path, help="path to the input JSON file")
    arguments = parser.parse_args(argv)

    try:
        with arguments.input.open("r", encoding="utf-8") as input_file:
            raw_input = json.load(input_file)
        if not isinstance(raw_input, dict):
            raise ValueError("The JSON document must contain an object")
        result = generate_plans(raw_input)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
