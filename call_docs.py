"""Generate examples from a contract and optional creator-supplied sample."""

from copy import deepcopy
import json
from pprint import pformat
from textwrap import indent

from model_store import key_of
from run_files import TYPES, lookup


def example(url, body, paths=None):
    raw = json.dumps(body, ensure_ascii=False, indent=2)
    login = url.split("/api/models/")[0] + "/api/auth/login"
    py = f"""from getpass import getpass
import requests

session = requests.Session()
credentials = {{"username": input("账号: "), "password": getpass("密码: ")}}
session.post({login!r}, json=credentials, timeout=10).raise_for_status()
url = {url!r}
body = {pformat(body, sort_dicts=False)}
"""
    ps = f"""$login = @{{ username = Read-Host '账号'; password = Read-Host '密码' -MaskInput }} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri '{login}' -ContentType 'application/json; charset=utf-8' -Body $login -SessionVariable session | Out-Null
"""
    ps += f"$url = '{url}'\n$body = @'\n{raw}\n'@\n"
    if paths is None:
        media = "application/json"
        py += "response = session.post(url, json=body, timeout=30)"
        ps += "$run = Invoke-RestMethod -Method Post -WebSession $session -Uri $url -ContentType 'application/json; charset=utf-8' -Body $body"
    else:
        media = "multipart/form-data"
        py = "import json\nfrom contextlib import ExitStack\n" + py
        py += f"paths = {pformat(paths, sort_dicts=False)}\n"
        py += """with ExitStack() as stack:
    parts = {"metadata": (None, json.dumps(body))}
    for name, path in paths.items():
        parts[name] = stack.enter_context(open(path, "rb"))
    response = session.post(url, files=parts, timeout=30)"""
        ps += f"$paths = @'\n{json.dumps(paths, ensure_ascii=False, indent=2)}\n'@ | ConvertFrom-Json -AsHashtable\n"
        ps += """$form = @{metadata = $body}
foreach ($name in $paths.Keys) {
    $form[$name] = Get-Item -LiteralPath $paths[$name] -ErrorAction Stop
}
$run = Invoke-RestMethod -Method Post -WebSession $session -Uri $url -Form $form"""
    py += """
response.raise_for_status()
run = response.json()
if run["status"] != "ok":
    raise RuntimeError(run["error"])
print(run["output"])"""
    ps += """
if ($run.status -ne 'ok') { throw $run.error }
$run.output | ConvertTo-Json -Depth 100"""
    return dict(url=url, media=media, body=raw, python=py, powershell=ps)


def build(card, origin):
    url = f"{origin}/api/models/{key_of(card)}/runs"
    sample = card.get("sample", {})
    body = {"source": sample.get("source", ""), "data": deepcopy(sample.get("data", {}))}
    examples = [example(url, body)]
    request = "source 为必填的数据来源（1 至 100 个字符），data 按输入参数组成对象。点分字段表示嵌套对象，选填项可省略。"
    usage = "示例先登录并保留会话，再发起计算。登录过期返回 401，需重新登录。执行示例会创建运行记录。替换样例时请同时更新 source。Python 示例需安装 requests，PowerShell 请使用 7 或以上版本。"
    if not sample:
        usage = "此版本未提供样例。请先按参数定义填写 source 和 data，再运行调用模板。"
    upload = ""
    response = [
        "HTTP 201 表示已保存记录。检查 status，ok 时读取 output，error 时读取 error。id 为运行编号，elapsed_ms 为计算耗时。",
        "请求失败时读取 detail。404 表示未绑定算法，409 表示版本不可用或已变更，422 表示参数不符合约定。",
    ]
    fields = [f["name"] for f in card["inputs"] if f["type"] in TYPES]
    if fields:
        paths = {}
        if not sample:
            examples.clear()
            paths = {"input:" + name: "" for name in fields}
        for name in fields:
            if lookup(body["data"], name) is None:
                continue
            target = body["data"]
            *parents, leaf = name.split(".")
            for parent in parents:
                target = target[parent]
            paths["input:" + name] = target.pop(leaf)
        examples.append(example(url + "/files", body, paths))
        upload = ("上传时将请求 JSON 放在 metadata 表单项，文件字段从 data 中移除。"
                  "在 paths 中填写本地路径，或在解压后的 main.py 所在目录运行。可用文件字段为 "
                  + "、".join("input:" + f for f in fields) + "。")
        request += "直接发送 JSON 时仅可引用包内样例文件。"
        response.append("每个文件最大 16 MiB，输入、输出各合计不超过 32 MiB。图片支持静态 PNG、JPEG、WebP，最多 2500 万像素。请求过大返回 413。")
    if fields or any(f["type"] in TYPES for f in card["outputs"]):
        response.append("附件信息见 files，按 side 和 field 下载。GET " + url + "/{id}/files/{side}/{field}?download=true")
    return dict(examples=examples, request=request, upload=upload, usage=usage, response=response,
                expected=json.dumps(sample["expected"], ensure_ascii=False, indent=2) if "expected" in sample else None)


def markdown(card, guide, disabled):
    # Indented blocks keep model-supplied text and sample strings literal.
    sections = [f"# {key_of(card)} 调用文档"]
    if disabled:
        sections.append("此版本当前已停用，启用后才能调用。")
    info = [card["name"], card["scope"], "所属应用 · " + "、".join(card["applications"]),
            "入库类型 · " + card["kind"]]
    if "type" in card:
        info.append("用途分类 · " + card["type"])
    for key, label in (("dependencies", "运行依赖"), ("documentation_url", "参考文档")):
        if card.get(key):
            info.append(label + " · " + card[key])
    sections.append(indent("\n".join(info), "    "))
    for title, fields in (("输入参数", card["inputs"]), ("输出参数", card["outputs"])):
        lines = []
        for field in fields:
            parts = [field["name"], field["label"], field.get("format") or field["type"], "必需" if field["required"] else "可选",
                     field.get("unit"), field.get("description")]
            for key, symbol in (("minimum", "≥"), ("maximum", "≤")):
                if field.get(key) is not None:
                    parts.append(symbol + str(field[key]))
            lines.append(" · ".join(filter(None, parts)))
        sections.extend(["## " + title, indent("\n".join(lines) or "无", "    ")])
    sections.extend(["## 调用说明", guide["request"], guide["usage"], *guide["response"]])
    if guide["upload"]:
        sections.append(guide["upload"])
    for item in guide["examples"]:
        sections.extend(["## POST " + item["media"], indent(item["url"], "    "),
                         "### Python", indent(item["python"], "    "),
                         "### PowerShell 7", indent(item["powershell"], "    ")])
    if guide["expected"] is not None:
        sections.extend(["## 样例预期输出", indent(guide["expected"], "    ")])
    return "\n\n".join(sections) + "\n"
