"""Validate a versioned graph, then execute its nodes serially using the catalog."""

import argparse
import base64
import csv
from io import StringIO
from itertools import islice
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import sys
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

import catalog
from core.types import copy_object
from flow_files import FlowFiles
from flow_runtime import fields_by_name, project, read, rows_for, run_steps
from recommend import accepts
from run_files import TYPES

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")]
PathRef = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]+(\.[a-zA-Z0-9_-]+)+$", max_length=240)]


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Name
    algorithm: str = Field(pattern=r"^[\w.-]+@[\w.-]+$", max_length=161)
    inputs: dict[str, PathRef] = Field(max_length=100)
    foreach: PathRef | None = None


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    nodes: list[Node] = Field(min_length=1, max_length=64)
    outputs: dict[Name, PathRef] = Field(min_length=1, max_length=100)


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workflow: Workflow
    source: str = Field(min_length=1, max_length=100, pattern=r"\S")
    data: dict


def check_mapping(node, fields):
    for path in node.inputs:
        if path not in fields:
            raise ValueError(f"没有输入参数 {path}")
        if any(path.startswith(other + ".") for other in node.inputs):
            raise ValueError(f"重复映射了父字段和 {path}")
    # A whole object supplies its children. Mapping a child constructs its parent.
    supplied = set(node.inputs)
    for path in node.inputs:
        while "." in path:
            path = path.rsplit(".", 1)[0]
            supplied.add(path)
    for name, field in fields.items():
        if not field["required"] or name in supplied:
            continue
        parent = name.rpartition(".")[0]
        if parent and (parent not in supplied or any(name.startswith(p + ".") for p in node.inputs)):
            continue
        raise ValueError(f"缺少必需输入 {name}（{field['label']}）")


def check_edge(path, origin, target):
    if not origin["required"] and target["required"]:
        raise ValueError(f"{path} 是可选输出，不能保证每次都能提供该字段")
    if not accepts(origin["type"], target["type"]):
        raise ValueError(f"{path} 的类型 {origin['type']} 与目标类型 {target['type']} 不兼容")
    if target.get("format") and target["format"] != origin.get("format"):
        raise ValueError(f"{path} 文件格式不符，需要 {target['format']}")
    if origin.get("unit") and target.get("unit") and origin["unit"] != target["unit"]:
        raise ValueError(f"{path} 单位不同（{origin['unit']} 与 {target['unit']}），请先换算")


def check_external(node, target, path, context, rows, fields):
    per_row = path.startswith("item.")
    if per_row and not node.foreach:
        raise ValueError("仅逐行节点能使用 item")
    # Validate this binding separately. Other required fields may come from later results.
    branch = [dict(f, name="value" + name[len(target):]) for name, f in fields.items()
              if name == target or name.startswith(target + ".")]
    for i, row in enumerate(rows if per_row else [None], 1):
        try:
            value = read({**context, "item": row}, path)
            catalog.check_fields(branch, {"value": project(value, branch, "value")})
        except ValueError as exc:
            prefix = f"第 {i} 行 " if per_row else ""
            raise ValueError(f"{prefix}{path} → {target}，{exc}") from exc


def check_node(node, card, context, outputs):
    fields = fields_by_name(card["inputs"])
    check_mapping(node, fields)
    rows = rows_for(node, context)
    if node.foreach:
        written = {f["name"].split(".")[0] for f in card["outputs"]}
        for i, row in enumerate(rows, 1):
            if overlap := written & row.keys():
                raise ValueError(f"第 {i} 行已有输出同名字段 {min(overlap)}，请先改名")

    parents = set()
    for target, path in node.inputs.items():
        origin, name = path.split(".", 1)
        if origin in ("input", "item"):
            check_external(node, target, path, context, rows, fields)
            continue
        upstream = outputs.get(origin, {})
        if name not in upstream:
            raise ValueError(f"找不到上游输出 {path}")
        check_edge(path, upstream[name], fields[target])
        # Check known children too. Open maps are checked against actual values at run time.
        for child, spec in fields.items():
            if child.startswith(target + "."):
                source = name + child[len(target):]
                if source in upstream:
                    check_edge(origin + "." + source, upstream[source], spec)
        parents.add(origin)
    return parents, len(rows)


def plan(request, cards, registry, external=None):
    """Check every branch and every supplied external value before invoking any code."""
    context = {"input": copy_object(request.data)}
    outputs, dependencies, counts = {}, {}, {}
    for node in request.workflow.nodes:
        if node.id in ("input", "item") or node.id in outputs:
            raise ValueError(f"节点编号 {node.id} 重复或为保留字")
        card = cards.get(node.algorithm)
        if not card or node.algorithm not in registry.names() or card.get("disabled") or card.get("deleted"):
            raise ValueError(f"节点 {node.id} 的版本 {node.algorithm} 不存在、已停用或未绑定")
        if any(f["type"] in TYPES for f in card["inputs"] + card["outputs"]):
            if node.foreach or any("." in f["name"] for f in card["inputs"] + card["outputs"] if f["type"] in TYPES):
                raise ValueError(f"节点 {node.id} 的文件仅支持顶层字段，不能逐行传递")
            if not card.get("package") and not card.get("python_file"):
                raise ValueError(f"节点 {node.id} 需要支持文件的程序包")
        outputs[node.id] = ({"items": {"type": "array", "required": True}} if node.foreach
                            else fields_by_name(card["outputs"]))

    for node in request.workflow.nodes:
        try:
            for field in cards[node.algorithm]["inputs"]:
                path = node.inputs.get(field["name"], "")
                if path.startswith("input."):
                    spec = external.inputs.get(path[6:]) if external else None
                    if spec:
                        check_edge(path, spec, field)
                    elif field["type"] in TYPES:
                        raise ValueError(f"{path} 需要上传文件，不能直接填写路径")
            dependencies[node.id], counts[node.id] = check_node(node, cards[node.algorithm], context, outputs)
        except ValueError as exc:
            raise ValueError(f"节点 {node.id}，{exc}") from exc

    sorter = TopologicalSorter(dependencies)
    try:
        order = list(sorter.static_order())
    except CycleError as exc:
        raise ValueError("存在循环依赖 " + " → ".join(exc.args[1])) from exc

    needed = set()
    for path in request.workflow.outputs.values():
        origin, name = path.split(".", 1)
        if origin == "input":
            read(context, path)
        elif name not in outputs.get(origin, {}):
            raise ValueError(f"最终输出引用了不存在的字段 {path}")
        else:
            needed.add(origin)
    for key in reversed(order):
        if key in needed:
            needed.update(dependencies[key])
    if unused := dependencies.keys() - needed:
        raise ValueError(f"节点 {min(unused)} 未连接到最终输出")

    nodes = {n.id: n for n in request.workflow.nodes}
    return [dict(id=key, algorithm=nodes[key].algorithm, name=cards[nodes[key].algorithm]["name"],
                 parents=sorted(dependencies[key]), count=counts[key]) for key in order]


def preview_file(item):
    result = dict(name=item["name"], media=item["media"], data=base64.b64encode(item["content"]).decode("ascii"))
    if item["media"] == "text/csv":
        rows = csv.reader(StringIO(item["content"].decode("utf-8-sig"), newline=""))
        result["rows"] = [[cell[:256] for cell in row[:12]] for row in islice(rows, 21)]
    return result


def execute(request, cards, registry, *, validate_only=False, external=None, preview=True):
    schedule = plan(request, cards, registry, external)
    report = dict(name=request.workflow.name, source=request.source, plan=schedule,
                  status="validated", steps=[], output=None)
    if validate_only:
        return report

    transfer = FlowFiles(external)

    def call(node, inputs):
        def calculate(values, files):
            result = catalog.run_model(registry, node.algorithm, request.source, values, files)
            if result["status"] != "ok":
                raise ValueError(result["steps"][0]["error"])
            return result["output"]
        return transfer.invoke(node, cards[node.algorithm], inputs, calculate)

    run_steps(request.workflow, request.data, cards, report, call)
    if report["status"] == "ok":
        files = transfer.finish(request.workflow, report["output"])
        if files:
            report["files"] = {alias: preview_file(item) for alias, item in files.items()} if preview else files
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--check", action="store_true")

    args = parser.parse_args()
    try:
        body = Request.model_validate_json(args.file.read_bytes())
        catalog_data = catalog.load_catalog()
        result = execute(body, *catalog_data, validate_only=args.check)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return int(result["status"] == "error")
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
