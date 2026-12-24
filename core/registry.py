"""Explicit function registration; no discovery, decorators, or global state."""

from collections.abc import Callable
import inspect

Operation = Callable[[dict, dict], dict]


class Registry:
    def __init__(self) -> None:
        self._operations: dict[str, Operation] = {}

    def register(self, name: str, operation: Operation) -> None:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Operation name must be a nonempty string")
        if name in self._operations:
            raise ValueError(f"Duplicate operation: {name}")
        if not callable(operation):
            raise ValueError("Operation must be callable")
        if inspect.iscoroutinefunction(operation) or inspect.iscoroutinefunction(
            getattr(operation, "__call__", None)
        ):
            raise ValueError("Only synchronous operations are supported")
        self._operations[name] = operation

    def get(self, name: str) -> Operation:
        if not isinstance(name, str) or name not in self._operations:
            raise ValueError(f"Unknown operation: {name}")
        return self._operations[name]

    def names(self) -> list[str]:
        return sorted(self._operations)
