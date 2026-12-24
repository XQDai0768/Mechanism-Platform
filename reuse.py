"""Resolve explicit input bindings against immutable, local run snapshots."""

from pydantic import BaseModel, ConfigDict, Field

import catalog
import model_store
import run_files
from recommend import accepts


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    model_key: str = Field(min_length=1, max_length=161)
    run_id: int = Field(strict=True, gt=0, lt=2**63)
    output: str = Field(min_length=1, max_length=80)
    input: str = Field(min_length=1, max_length=80)
    merge_by: str | None = Field(default=None, min_length=1, max_length=80)
    row: int | None = Field(default=None, strict=True, ge=1)


def leaf(fields, name):
    field = next((f for f in fields if f["name"] == name), None)
    if not field or any(f["name"].startswith(name + ".") for f in fields):
        raise ValueError(f"请指定已声明的末级字段，无法使用 {name}")
    return field


def indexed(rows, key):
    if not isinstance(rows, list) or not rows:
        raise ValueError("按键合并需要非空的对象数组")
    result = {}
    for row in rows:
        value = row.get(key) if isinstance(row, dict) else None
        if type(value) not in (int, str) or not str(value).strip() or value in result:
            raise ValueError(f"每行须有唯一的 {key}，类型为非空字符串或整数")
        result[value] = row
    return result


def merge_rows(incoming, base, key, preview=False):
    source = indexed(incoming, key)
    if base is None:
        return incoming
    target = indexed(base, key)
    if source.keys() != target.keys():
        raise ValueError(f"两个数组的 {key} 集合不一致，请核对缺少或多余的记录")
    return [combine(row, source[k], preview) for k, row in target.items()]


def combine(row, incoming, preview):
    if not preview:
        for key, value in incoming.items():
            if key in row and not catalog.same_value(row[key], value):
                raise ValueError(f"{key} 与来源记录不符，请重新带入或解除复用")
    return row | incoming


def fill_row(target, binding, output, value, base, preview):
    # Array columns are not declared fields. Require a matching column in the target example.
    sample = run_files.lookup(target.get("sample", {}).get("data", {}), binding.input)
    example = sample[0] if isinstance(sample, list) and sample else None
    column = binding.output
    if (binding.merge_by or output["type"] not in ("number", "integer", "string", "boolean", "object")
            or not isinstance(example, dict) or column not in example):
        raise ValueError("逐行复用要求目标样例有同名的标量或对象列")
    catalog.check_fields([dict(name="column", label=column, type=output["type"], required=True)],
                         {"column": example[column]})
    rows = [{}] if base is None else base
    index = binding.row - 1
    if not isinstance(rows, list) or index >= len(rows) or not isinstance(rows[index], dict):
        raise ValueError("请指定已有的对象行，行号从 1 开始")
    rows = rows.copy()
    rows[index] = combine(rows[index], {column: value}, preview)
    return rows


def resolve(database, cards, target, binding, base=None, *, preview=False):
    origin = cards.get(binding.model_key)
    if not origin:
        raise ValueError("来源版本不存在或未绑定")
    model_store.require_active(database, binding.model_key)
    output = leaf(origin["outputs"], binding.output)
    field = leaf(target["inputs"], binding.input)
    if binding.row:
        if field["type"] != "array":
            raise ValueError("逐行复用仅适用于对象数组")
    elif not accepts(output["type"], field["type"]):
        raise ValueError("输出与输入类型不兼容")
    if output.get("unit") and field.get("unit") and output["unit"] != field["unit"]:
        raise ValueError("字段单位不同，请先换算")
    run = model_store.read_run(database, binding.model_key, binding.run_id)
    if not run or run["status"] != "ok" or run.get("matches_expected") is False:
        raise ValueError("请选择该版本成功且自检未失败的运行记录")
    value = run_files.lookup(run["output"], binding.output)
    if value is None:
        raise ValueError(f"记录没有输出 {binding.output}")
    if binding.row:
        value = fill_row(target, binding, output, value, base, preview)
    elif binding.merge_by:
        if field["type"] != "array":
            raise ValueError("仅对象数组支持按键合并")
        value = merge_rows(value, base, binding.merge_by, preview)
    if field["type"] in run_files.TYPES:
        item = model_store.read_file(database, binding.model_key, binding.run_id, "output", binding.output)
        if not item:
            raise ValueError("记录中没有对应的输出附件")
        run_files.check_format(field, item["name"], item["content"])
        return {"file": {k: item[k] for k in ("name", "media")}, "content": item["content"]}
    # Validate the selected value without requiring unrelated form fields during preview.
    catalog.check_fields([dict(field, name="value")], {"value": value})
    return {"value": value}


def apply(database, cards, target, data, bindings, files):
    seen = {}
    for binding in bindings:
        name = binding.input
        rows = seen.setdefault(name, set())
        if binding.row in rows or None in rows or (not binding.row and rows):
            raise ValueError(f"输入 {name} 被重复绑定")
        rows.add(binding.row)
        result = resolve(database, cards, target, binding, run_files.lookup(data, name))
        if "file" in result:
            files.upload(data, name, result["file"]["name"], result["content"])
            continue
        obj = data
        *parents, key = name.split(".")
        for parent in parents:
            obj = obj.setdefault(parent, {})
            if not isinstance(obj, dict):
                raise ValueError(f"{name} 的上层字段应为对象")
        if not (binding.merge_by or binding.row) and key in obj and not catalog.same_value(obj[key], result["value"]):
            raise ValueError(f"{name} 与来源记录不符，请重新带入或解除复用")
        obj[key] = result["value"]
