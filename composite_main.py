"""Copied as main.py into a composite ZIP. No platform, database or network required."""

import json
from pathlib import Path
from types import SimpleNamespace

from flow_runtime import run_steps
from flow_files import FlowFiles
import python_model


def evaluate(data, parameters):
    root = Path(__file__).resolve().parent
    bundle = json.loads((root / "workflow.json").read_text(encoding="utf8"))
    graph = SimpleNamespace(**bundle["workflow"])
    graph.nodes = [SimpleNamespace(**node) for node in graph.nodes]

    transfer = FlowFiles.from_package(root, bundle["inputs"], data)

    def call(node, inputs):
        path = root / bundle["parts"][node.algorithm]
        return transfer.invoke(node, bundle["cards"][node.algorithm], inputs,
                               lambda values, files: python_model.calculate(path, values, {}, files))

    report = run_steps(graph, data, bundle["cards"], dict(plan=bundle["plan"], steps=[]), call)
    if report["status"] != "ok":
        raise ValueError(report["error"])
    transfer.finish(graph, report["output"], root)
    return report["output"]
