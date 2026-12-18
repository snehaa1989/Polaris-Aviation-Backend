"""Typed data structures and input parsing for the planner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class Leg:
    id: str
    origin: str
    destination: str
    depart: int
    arrive: int


@dataclass(frozen=True)
class Update:
    name: str
    leg: str
    depart: int
    arrive: int


@dataclass(frozen=True)
class InputData:
    legs: tuple[Leg, ...]
    proposals: Mapping[str, tuple[str, ...]]
    updates: tuple[Update, ...]


@dataclass(frozen=True)
class Plan:
    snapshot: str
    selected: tuple[str, ...]
    uncovered: tuple[str, ...]
    status: str

    def to_dict(self) -> dict[str, object]:
        return {
            "snapshot": self.snapshot,
            "selected": list(self.selected),
            "uncovered": list(self.uncovered),
            "status": self.status,
        }


def parse_input(raw: Mapping[str, Any]) -> InputData:
    """Convert decoded JSON data to immutable domain models."""
    try:
        raw_legs = raw["legs"]
        raw_proposals = raw["proposals"]
        raw_updates = raw["updates"]
    except KeyError as error:
        raise ValueError(f"Missing required input field: {error.args[0]}") from error

    if not isinstance(raw_legs, list):
        raise ValueError("'legs' must be a list")
    if len(raw_legs) > 10:
        raise ValueError("'legs' may contain at most 10 entries")

    legs: list[Leg] = []
    leg_ids: set[str] = set()
    for index, item in enumerate(raw_legs):
        if not isinstance(item, dict):
            raise ValueError(f"legs[{index}] must be an object")
        leg = Leg(
            id=_string(item, "id", f"legs[{index}]"),
            origin=_string(item, "origin", f"legs[{index}]"),
            destination=_string(item, "destination", f"legs[{index}]"),
            depart=_integer(item, "depart", f"legs[{index}]"),
            arrive=_integer(item, "arrive", f"legs[{index}]"),
        )
        if leg.id in leg_ids:
            raise ValueError(f"Duplicate leg ID: {leg.id}")
        if leg.depart >= leg.arrive:
            raise ValueError(f"Leg {leg.id} must depart before it arrives")
        legs.append(leg)
        leg_ids.add(leg.id)

    if not isinstance(raw_proposals, dict):
        raise ValueError("'proposals' must be an object")
    if len(raw_proposals) > 12:
        raise ValueError("'proposals' may contain at most 12 duties")

    proposals: dict[str, tuple[str, ...]] = {}
    for duty_id, raw_duty in raw_proposals.items():
        if not isinstance(duty_id, str):
            raise ValueError("Duty IDs must be strings")
        if not isinstance(raw_duty, list) or not 1 <= len(raw_duty) <= 3:
            raise ValueError(f"Duty {duty_id} must contain one to three legs")
        if any(not isinstance(leg_id, str) for leg_id in raw_duty):
            raise ValueError(f"Duty {duty_id} must contain string leg IDs")
        duty = tuple(raw_duty)
        if len(set(duty)) != len(duty):
            raise ValueError(f"Duty {duty_id} contains duplicate legs")
        unknown = set(duty) - leg_ids
        if unknown:
            raise ValueError(f"Duty {duty_id} references unknown legs: {sorted(unknown)}")
        proposals[duty_id] = duty

    if not isinstance(raw_updates, list):
        raise ValueError("'updates' must be a list")
    if len(raw_updates) > 5:
        raise ValueError("'updates' may contain at most 5 entries")

    updates: list[Update] = []
    update_names: set[str] = set()
    for index, item in enumerate(raw_updates):
        if not isinstance(item, dict):
            raise ValueError(f"updates[{index}] must be an object")
        update = Update(
            name=_string(item, "name", f"updates[{index}]"),
            leg=_string(item, "leg", f"updates[{index}]"),
            depart=_integer(item, "depart", f"updates[{index}]"),
            arrive=_integer(item, "arrive", f"updates[{index}]"),
        )
        if update.name == "base" or update.name in update_names:
            raise ValueError(f"Update name must be unique and different from 'base': {update.name}")
        if update.leg not in leg_ids:
            raise ValueError(f"Update {update.name} references unknown leg: {update.leg}")
        if update.depart >= update.arrive:
            raise ValueError(f"Update {update.name} must depart before it arrives")
        updates.append(update)
        update_names.add(update.name)

    return InputData(tuple(legs), proposals, tuple(updates))


def _string(item: Mapping[str, Any], key: str, context: str) -> str:
    value = item.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{context}.{key} must be a string")
    return value


def _integer(item: Mapping[str, Any], key: str, context: str) -> int:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{context}.{key} must be an integer")
    return value
