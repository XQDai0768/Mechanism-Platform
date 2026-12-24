"""Offline checks for declared packages. Never import model code or install anything."""

import json
import platform
import re
import subprocess
import sys

from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version

from python_model import worker_env


class CheckError(Exception):
    pass


def installed_versions(names):
    """Use the model worker's isolated interpreter, excluding the user site."""
    if not names:
        return {}
    probe = """
import json, sys
from importlib.metadata import version, PackageNotFoundError

versions = {}
for name in json.load(sys.stdin):
    try:
        versions[name] = version(name)
    except PackageNotFoundError:
        versions[name] = None
print(json.dumps(versions))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe],
        input=json.dumps(sorted(names)), capture_output=True, encoding="utf-8",
        env=worker_env(), timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=True,
    )
    return json.loads(result.stdout)


def parse(text):
    for line in text.splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        # Keep version ranges such as Pillow>=11,<14 together.
        for item in re.split(r"[,，、](?=\s*[a-zA-Z0-9])", line):
            item = item.strip()
            if item in ("Python 标准库", "标准库", "仅标准库", "无第三方依赖"):
                yield item, Requirement("python")
                continue
            try:
                req = Requirement(item.replace("≥", ">=").replace("≤", "<="))
                yield item, None if req.url or req.extras or req.marker else req
            except InvalidRequirement:
                yield item, None


def assess(req, installed, python):
    if req is None:
        return None, "manual"
    version = python if req.name.lower() == "python" else installed[req.name]
    if version is None:
        return None, "missing"
    try:
        return version, "ok" if Version(version) in req.specifier else "conflict"
    except InvalidVersion:
        return version, "manual"


def check_all(declarations):
    """Probe once for all versions in one request. Free-form notes need review."""
    parsed = {text: list(parse(text)) for text in set(declarations)}
    names = {req.name for rows in parsed.values() for _, req in rows
             if req and req.name.lower() != "python"}
    try:
        installed = installed_versions(names)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise CheckError("无法读取模型运行环境，请检查 Python 解释器后重试。") from exc
    python = platform.python_version()
    reports = {}
    for text, rows in parsed.items():
        items = []
        for label, req in rows:
            version, status = assess(req, installed, python)
            items.append(dict(requirement=label, installed=version, status=status))
        states = {item["status"] for item in items}
        if not states:
            status = "unknown"
        elif states & {"missing", "conflict"}:
            status = "failed"
        else:
            status = "manual" if "manual" in states else "ok"
        reports[text] = dict(python=python, status=status, items=items)
    return reports
