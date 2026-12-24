"""Value objects shared by callers and the runner."""

from dataclasses import dataclass, field
import json
from math import isfinite
from typing import Literal


def copy_object(value: dict) -> dict:
    """Validate a JSON object and detach it from caller-owned mutable state."""
    def check(item):
        if item is None or type(item) in (str, bool, int):
            return
        if type(item) is float and isfinite(item):
            return
        if type(item) is list:
            for child in item:
                check(child)
            return
        if type(item) is dict and all(type(key) is str for key in item):
            for child in item.values():
                check(child)
            return
        raise ValueError("Expected JSON values with string keys and finite numbers")

    if type(value) is not dict:
        raise ValueError("Expected a JSON object")
    check(value)
    return json.loads(json.dumps(value, allow_nan=False))


@dataclass(frozen=True)
class Step:
    operation: str
    parameters: dict = field(default_factory=dict)


@dataclass(frozen=True)
class StepResult:
    operation: str
    status: Literal["ok", "error"]
    elapsed_ms: float
    output: dict | None = None
    error: str | None = None


@dataclass(frozen=True)
class RunResult:
    source: str
    status: Literal["ok", "error"]
    steps: tuple[StepResult, ...]
    output: dict | None
