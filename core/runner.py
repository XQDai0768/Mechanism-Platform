"""One thread, ordered function calls, stop on the first failure."""

from time import perf_counter

from core.registry import Registry
from core.types import RunResult, Step, StepResult, copy_object


class Runner:
    def __init__(self, registry: Registry) -> None:
        self.registry = registry

    def run(self, data: dict, steps: list[Step], *, source: str) -> RunResult:
        if not isinstance(source, str) or not source.strip():
            raise ValueError("A nonempty data source label is required")
        if not isinstance(steps, list) or not steps:
            raise ValueError("At least one step is required")
        current = copy_object(data)

        # Validate the entire plan before any operation can run.
        plan = []
        for step in steps:
            if not isinstance(step, Step):
                raise ValueError("Every step must be a Step")
            operation = self.registry.get(step.operation)
            plan.append((step.operation, operation, copy_object(step.parameters)))

        records = []
        for name, operation, parameters in plan:
            start = perf_counter()
            try:
                output = copy_object(operation(copy_object(current), parameters))
            except Exception as exc:
                records.append(StepResult(
                    operation=name,
                    status="error",
                    elapsed_ms=(perf_counter() - start) * 1000,
                    error=f"{type(exc).__name__}: {exc}",
                ))
                return RunResult(source, "error", tuple(records), None)
            records.append(StepResult(
                operation=name,
                status="ok",
                elapsed_ms=(perf_counter() - start) * 1000,
                output=output,
            ))
            current = output
        return RunResult(source, "ok", tuple(records), copy_object(current))
