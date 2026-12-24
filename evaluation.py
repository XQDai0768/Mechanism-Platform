"""Evaluate explicit ground truth on the same cases for each selected version."""

from copy import deepcopy
import json
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.datastructures import UploadFile

import catalog
import model_store
from core.types import copy_object
from run_files import MAX_FILE, TYPES, lookup

Name = Annotated[str, Field(min_length=1, max_length=100)]


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Name
    data: dict
    files: dict[str, str] = Field(default_factory=dict)
    expected: Any


class Dataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Name
    field: str = ""
    item_key: str = ""
    item_label: str = ""
    positive: list = Field(default_factory=list, max_length=100)
    cases: list[Case] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def check(self):
        copy_object(self.model_dump())
        if not self.source.strip() or any(not case.id.strip() for case in self.cases):
            raise ValueError("数据来源和样本编号不能为空")
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("样本编号不能重复")
        if bool(self.item_key) != bool(self.item_label) or (self.item_key and not self.field):
            raise ValueError("逐项评价需同时指定 field、item_key、item_label")
        if self.positive and not self.field:
            raise ValueError("计算查全率需要指定评价字段 field")
        labels = list(self.positive)
        for case in self.cases:
            if self.item_key:
                if not isinstance(case.expected, dict) or not case.expected or not all(case.expected):
                    raise ValueError(f"{case.id} 的 expected 需按位置编号给出真实类别")
                labels.extend(case.expected.values())
            elif self.positive:
                labels.append(case.expected)
            elif case.expected is None:
                raise ValueError(f"{case.id} 缺少预期结果")
        if any(type(x) not in (str, bool, int, float) or x == "" for x in labels):
            raise ValueError("真实类别和正类必须是非空字符串、布尔值或数值")
        return self


def unique_fields(pairs):
    # Duplicate JSON keys would silently discard ground truth.
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 中存在重复字段或重复的位置编号")
    return obj


async def read_form(form):
    upload = form.get("dataset")
    if not isinstance(upload, UploadFile) or not upload.size or upload.size > 2 * 1024 * 1024:
        raise ValueError("请上传不超过 2 MiB 的 JSON 数据集")
    try:
        raw = json.loads((await upload.read()).decode("utf-8-sig"), object_pairs_hook=unique_fields)
        dataset = Dataset.model_validate(raw)
    except ValidationError as exc:
        error = exc.errors()[0]
        path = ".".join(map(str, error["loc"]))
        raise ValueError(f"请检查数据集 {path} · {error['msg']}") from exc
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("请检查数据集的 UTF-8 编码和 JSON 格式") from exc
    attachments = {}
    total = 0
    for part in form.getlist("attachment"):
        if not isinstance(part, UploadFile) or not part.size or part.size > MAX_FILE:
            raise ValueError("每个附件须非空且不超过 16 MiB")
        if part.filename in attachments:
            raise ValueError(f"附件重名 · {part.filename}")
        total += part.size
        if total > 128 * 1024 * 1024:
            raise ValueError("每批附件最大 128 MiB")
        attachments[part.filename] = await part.read()
    return dataset, attachments


def template(card):
    sample = card.get("sample", {})
    if "dataset" in sample:
        return deepcopy(sample["dataset"])
    if "expected" not in sample:
        raise ValueError("此版本没有评价样例，请导入测试数据集。")
    field = ""
    expected = sample["expected"]
    if any(f["type"] in TYPES for f in card["outputs"]):
        target = next((f for f in card["outputs"] if f["type"] not in (*TYPES, "object")
                       and lookup(expected, f["name"]) is not None), None)
        if not target:
            raise ValueError("此版本需先提供可评价的结构化输出，不能用文件路径判断正确性。")
        field = target["name"]
        expected = lookup(expected, field)
    return dict(source=sample["source"], field=field, positive=[],
                cases=[dict(id="sample-1", data=sample["data"], expected=expected)])


def prepare(card, case, attachments):
    data = deepcopy(case.data)
    files = catalog.files_for(card)
    for field, name in case.files.items():
        if not files or name not in attachments:
            raise ValueError(f"缺少附件或文件字段 · {field} / {name}")
        files.upload(data, field, name, attachments[name])
    catalog.check_fields(card["inputs"], data)
    if files:
        files.check_paths(data)
    return data, files


def validate(dataset, cards, attachments):
    """Reject incompatible datasets before starting any model."""
    for key, card in cards.items():
        outputs = {f["name"]: f for f in card["outputs"]}
        target = outputs.get(dataset.field)
        if dataset.field and not target:
            raise ValueError(f"{key} 未声明输出字段 {dataset.field}")
        if dataset.item_key and target["type"] != "array":
            raise ValueError(f"{key} 逐项评价需要数组输出")
        if dataset.positive and not dataset.item_key:
            for label in dataset.positive:
                catalog.check_fields([dict(target, name="value", label=f"{key} 的正类")], {"value": label})
        if any(f["type"] in TYPES and (not target or name == dataset.field or name.startswith(dataset.field + "."))
               for name, f in outputs.items()):
            raise ValueError(f"{key} 请指定非文件输出作为评价字段")
        for case in dataset.cases:
            try:
                data, files = prepare(card, case, attachments)
                if len(cards) > 1 and files and any(lookup(data, f) is not None and f not in case.files
                                                    for f in files.inputs):
                    raise ValueError("多版本对比请用 files 上传同一份附件，避免使用不同包内的样例")
                if not target:
                    if not isinstance(case.expected, dict):
                        raise ValueError("整条输出的 expected 应为对象")
                    catalog.check_fields(card["outputs"], case.expected)
                elif not dataset.item_key:
                    catalog.check_fields([dict(target, name="value")], {"value": case.expected})
            except ValueError as exc:
                raise ValueError(f"{key} · {case.id} · {exc}") from exc


def prediction(dataset, output, expected):
    if not dataset.field:
        return output
    value = lookup(output, dataset.field)
    if not dataset.item_key:
        if value is None:
            raise ValueError("未返回指定评价字段")
        return value
    if not isinstance(value, list):
        raise ValueError("未返回指定的结果数组")
    by_id = {}
    for item in value:
        key = item.get(dataset.item_key) if isinstance(item, dict) else None
        if not isinstance(key, str) or key not in expected or key in by_id:
            raise ValueError("结果项编号无效、重复或缺少对应标注")
        if dataset.item_label not in item:
            raise ValueError(f"结果项 {key} 缺少判定字段 {dataset.item_label}")
        by_id[key] = item[dataset.item_label]
    return by_id


def score(dataset, case, run):
    error = run["error"]
    actual = None
    if run["status"] == "ok":
        try:
            actual = prediction(dataset, run["output"], case.expected)
        except ValueError as exc:
            error = str(exc)
    truths = case.expected if dataset.item_key else {"value": case.expected}
    predictions = actual if dataset.item_key else {"value": actual}
    correct = positives = hits = 0
    for key, truth in truths.items():
        match = error is None and catalog.same_value((predictions or {}).get(key), truth)
        positive = any(catalog.same_value(truth, label) for label in dataset.positive)
        correct += int(match)
        positives += int(positive)
        hits += int(match and positive)
    return dict(run_id=run["id"], elapsed_ms=run["elapsed_ms"], actual=actual, error=error,
                total=len(truths), correct=correct, positives=positives, hits=hits)


def summarize(key, details):
    total = sum(d["total"] for d in details)
    correct = sum(d["correct"] for d in details)
    positives = sum(d["positives"] for d in details)
    hits = sum(d["hits"] for d in details)
    return dict(key=key, details=details, correct=correct, total=total, hits=hits, positives=positives,
                accuracy=correct / total, recall=hits / positives if positives else None,
                errors=sum(bool(d["error"]) for d in details),
                mean_ms=sum(d["elapsed_ms"] for d in details) / len(details))


def evaluate(database, registry, cards, dataset, attachments, *, actor=None):
    """Yield progress after each saved run. Only finished comparisons become reports."""
    results = []
    done = 0
    for key, card in cards.items():
        details = []
        for case in dataset.cases:
            model_store.require_active(database, key)
            data, files = prepare(card, case, attachments)
            report = catalog.run_model(registry, key, dataset.source, data, files)
            run = model_store.save_run(database, key, data, report, files, actor=actor, action="批量测试")
            details.append(score(dataset, case, run))
            done += 1
            yield dict(done=done, key=key, case=case.id)
        results.append(summarize(key, details))
    report = dict(dataset=dataset.model_dump(), results=results)
    model_id = next(iter(cards.values()))["id"]
    yield dict(report=model_store.save_evaluation(database, model_id, report))
