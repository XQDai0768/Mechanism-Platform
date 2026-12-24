"""JSON data flow shared by live trials and standalone packages. Standard library only."""

from time import perf_counter

def field_group(fields, prefix):
    return {f["name"].split(".")[-1]: f for f in fields if f["name"].rpartition(".")[0] == prefix}


def check_fields(fields, data, prefix=""):
    # Object fields without declared children accept arbitrary JSON maps.
    group = field_group(fields, prefix)
    if not group and prefix:
        return
    unknown = data.keys() - group.keys()
    if unknown:
        raise ValueError(f"未声明的字段 {min(unknown)}")
    types = {"number": (int, float), "integer": (int,), "boolean": (bool,),
             "string": (str,), "object": (dict,), "array": (list,), "image": (str,), "file": (str,)}
    for name, field in group.items():
        label = field["label"]
        if name not in data:
            if field["required"]:
                raise ValueError(f"缺少必填字段 {label}")
            continue
        value = data[name]
        if type(value) not in types[field["type"]]:
            raise ValueError(f"{label} 类型应为 {field['type']}")
        if field.get("minimum") is not None and value < field["minimum"]:
            raise ValueError(f"{label}不能小于 {field['minimum']:g}")
        if field.get("maximum") is not None and value > field["maximum"]:
            raise ValueError(f"{label}不能大于 {field['maximum']:g}")
        if field["type"] == "object":
            check_fields(fields, value, field["name"])


def read(context, path):
    value = context
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            raise ValueError(f"找不到字段 {path}")
        value = value[part]
    return value


def assign(target, path, value):
    *parents, key = path.split(".")
    for part in parents:
        target = target.setdefault(part, {})
    target[key] = value


def fields_by_name(fields):
    return {field["name"]: field for field in fields}


def rows_for(node, context):
    if not node.foreach:
        return [None]
    if not node.foreach.startswith("input."):
        raise ValueError("foreach 需要引用原始输入中的对象数组")
    rows = read(context, node.foreach)
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{node.foreach} 应为非空对象数组")
    return rows


def project(value, fields, name):
    """Pass declared subfields only. An object with no child schema is an open map."""
    if not isinstance(value, dict):
        return value
    group = field_group(fields, name)
    if not group:
        return value
    return {k: project(v, fields, name + "." + k) for k, v in value.items() if k in group}


def run_steps(graph, data, cards, report, call):
    nodes = {n.id: n for n in graph.nodes}
    context = {"input": data}
    for entry in report["plan"]:
        node = nodes[entry["id"]]
        card = cards[node.algorithm]
        start = perf_counter()
        step = dict(id=node.id, status="ok")
        report["steps"].append(step)
        index = 0
        try:
            items = []
            for index, row in enumerate(rows_for(node, context), 1):
                local = {**context, "item": row}
                inputs = {}
                for name, path in node.inputs.items():
                    try:
                        value = read(local, path)
                    except ValueError:
                        if not fields_by_name(card["inputs"])[name]["required"]:
                            continue
                        raise
                    assign(inputs, name, project(value, card["inputs"], name))
                check_fields(card["inputs"], inputs)
                output = call(node, inputs)
                check_fields(card["outputs"], output)
                if node.foreach:
                    items.append(row | output)
            context[node.id] = {"items": items} if node.foreach else output
            step["output"] = context[node.id]
        except ValueError as exc:
            where = f"第 {index} 行" if node.foreach else ""
            step.update(status="error", error=f"节点 {node.id} {where} · {exc}")
            report.update(status="error", error=step["error"])
            return report
        finally:
            step["elapsed_ms"] = round((perf_counter() - start) * 1000, 3)
    try:
        report["output"] = {name: read(context, path) for name, path in graph.outputs.items()}
    except ValueError as exc:
        report.update(status="error", error=f"最终输出 · {exc}")
        return report
    report["status"] = "ok"
    return report
