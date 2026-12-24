"""Match active versions to an explicit task. No model is executed here."""

import catalog
import dependencies
from model_store import key_of
from run_files import TYPES


def adapt(fields, data, changes, parent=""):
    """Prefer exact keys, then unique labels at this object level."""
    group = catalog.field_group(fields, parent)
    if parent and not group:
        return data
    result = {}
    for name, value in data.items():
        key = name
        if key not in group:
            matches = [k for k, f in group.items() if f["label"] == name]
            if not matches:
                raise ValueError(f"未识别输入字段 {name}")
            if len(matches) > 1:
                raise ValueError(f"显示名 {name} 对应多个字段，请使用参数标识")
            key = matches[0]
            changes.append(f"{name} → {group[key]['name']}")
        field = group[key]
        if key in result:
            raise ValueError(f"重复提供 {field['name']}")
        if field["type"] in TYPES:
            raise ValueError(f"{name} 需在表单中选择文件，请按类型匹配")
        if field["type"] == "object" and isinstance(value, dict):
            value = adapt(fields, value, changes, field["name"])
        result[key] = value
    return result


def accepts(given, wanted):
    return given == wanted or (given == "integer" and wanted == "number")


def required_fields(fields, parent=""):
    """A required child under an optional object is itself conditional."""
    for field in catalog.field_group(fields, parent).values():
        if field["required"]:
            yield field
            if field["type"] == "object":
                yield from required_fields(fields, field["name"])


def match(card, query):
    if query.kind and query.kind != card["kind"]:
        return None
    category = card.get("type")
    if query.category and query.category != category:
        return None
    fields = card["inputs"]
    outputs = card["outputs"]
    if query.application and query.application not in card["applications"]:
        return
    terms = query.task.casefold().split()
    keywords = [card["name"], card["id"], category or "", *card.get("tags", [])]
    keywords += [f["label"] + " " + f["name"] for f in fields + outputs]
    if not all(any(term in word.casefold() for word in keywords) for term in terms):
        return
    for given in query.inputs:
        if not any(accepts(given, f["type"]) for f in fields):
            return

    reasons = ["分类 · " + category] if category else []
    if query.application:
        reasons.append("应用 · " + query.application)
    if terms:
        reasons.append("关键词 · " + query.task)
    issues = []
    guaranteed = list(required_fields(outputs))
    for wanted in query.outputs:
        matches = [f for f in outputs if accepts(f["type"], wanted)]
        if not matches:
            return
        names = "、".join(f["label"] for f in matches)
        if any(f in guaranteed for f in matches):
            reasons.append("输出 · " + names)
        else:
            issues.append("仅可选输出 · " + names)
    data = None
    if query.data is not None:
        changes = []
        try:
            adapted = adapt(fields, query.data, changes)
            catalog.check_fields(fields, adapted)
            data = adapted
            reasons.extend(["输入字段校验通过", *changes])
        except ValueError as exc:
            issues.append(str(exc))
    elif query.inputs:
        missing = [f for f in required_fields(fields) if not any(accepts(t, f["type"]) for t in query.inputs)]
        for f in missing:
            issues.append(f"缺少输入类型 · {f['label']} ({f['type']})")
        if not missing:
            reasons.append("必填输入类型已覆盖")
    return dict(key=key_of(card), reasons=reasons, issues=issues, data=data)


def recommend(rows, query):
    candidates = []
    for row in rows:
        if not row["executable"]:
            continue
        card = row["card"]
        result = match(card, query)
        if result:
            result.update(name=card["name"], kind=card["kind"], revision=row["revision"], scope=card["scope"])
            candidates.append((result, card.get("dependencies", "")))

    reports = dependencies.check_all(text for _, text in candidates)
    results = []
    for result, text in candidates:
        report = reports[text]
        if report["status"] == "failed":
            for item in report["items"]:
                if item["status"] in ("missing", "conflict"):
                    problem = "未安装" if item["status"] == "missing" else "版本不符"
                    result["issues"].append(problem + " · " + item["requirement"])
        result["environment"] = report["status"]
        results.append(result)
    # Keep catalog order for equivalent versions. The caller makes the final choice.
    return sorted(results, key=lambda r: (bool(r["issues"]), r["environment"] != "ok", len(r["issues"])))
