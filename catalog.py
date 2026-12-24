"""Local model catalog. Each command addresses exactly one registered version."""

import argparse
from dataclasses import asdict
from functools import partial
import json
from pathlib import Path
import sqlite3
import sys

import model_store
import python_model
from core.registry import Registry
from flow_runtime import check_fields, field_group
from core.runner import Runner
from core.types import Step
from run_files import RunFiles, TYPES


def registered_models(database=None):
    registry = Registry()
    cards = {}
    if database and database.exists():
        for card in model_store.read_scripts(database):
            key = model_store.key_of(card)
            registry.register(key, script_operation(card, database))
            cards[key] = card
    return cards, registry


def script_operation(card, database=None, *, package=None):
    key = model_store.key_of(card)

    def evaluate(data, parameters, *, files=None):
        source = package if package is not None else model_store.read_source(database, key)
        if python_model.digest(source) != card["source_sha256"]:
            raise ValueError("算法文件校验失败，已停止运行。")
        check_fields(card["inputs"], data)
        result = python_model.calculate(source, data, parameters, files or files_for(card))
        check_fields(card["outputs"], result)
        return result

    return evaluate


def catalog_rows(database, registered):
    rows = model_store.read_all(database)
    for row in rows:
        card = row["card"]
        key = model_store.key_of(card)
        row["bound"] = key in registered
        row["executable"] = row["bound"] and not row["disabled"] and not row["deleted"]
        if key in registered:
            # An editable description cannot replace a bound function's contract or sample.
            editable = ("name", "kind", "type", "applications", "scope", "tags", "documentation_url", "dependencies")
            merged = {**registered[key], **{name: card[name] for name in editable if name in card}}
            if merged["kind"] == "模型":
                merged.pop("type", None)
            row["card"] = merged
    return rows


def load_catalog(database=model_store.DEFAULT_DB):
    cards, registry = registered_models(database)
    if database is None or not database.exists():
        return cards, registry
    active = Registry()
    for row in catalog_rows(database, cards):
        card = row["card"]
        key = model_store.key_of(card)
        if row["deleted"]:
            cards.pop(key, None)
        else:
            cards[key] = card
            if row["disabled"]:
                card["disabled"] = True
    for key in registry.names():
        if key in cards and not cards[key].get("disabled"):
            active.register(key, registry.get(key))
    return cards, active


def files_for(card):
    if any(f["type"] in TYPES for f in card["inputs"] + card["outputs"]):
        return RunFiles(card)
    return None


def run_model(registry, key, source, data, files=None):
    if files is not None:
        # Bind the files to this call only, never to the shared registry.
        operation = partial(registry.get(key), files=files)
        registry = Registry()
        registry.register(key, operation)
    return asdict(Runner(registry).run(data, [Step(key)], source=source))


def same_value(actual, expected):
    # JSON booleans must not compare equal to 0/1, even inside open maps and arrays.
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and actual.keys() == expected.keys()
                and all(same_value(actual[k], v) for k, v in expected.items()))
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected)
                and all(same_value(a, b) for a, b in zip(actual, expected)))
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual is expected
    return actual == expected


def check_sample(registry, key, sample, files=None):
    report = run_model(registry, key, sample["source"], sample["data"], files)
    if "expected" in sample:
        report["matches_expected"] = report["status"] == "ok" and same_value(report["output"], sample["expected"])
    return report


def main(argv=None, *, database=model_store.DEFAULT_DB):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    for name in ("show", "sample", "run"):
        command = commands.add_parser(name)
        command.add_argument("model", help="id@version")
        if name == "run":
            command.add_argument("input", type=Path, help="JSON file containing source and data")
    args = parser.parse_args(argv)
    try:
        cards, registry = load_catalog(database)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.command == "list":
        for key, card in cards.items():
            status = "" if key in registry.names() else "  [仅登记]"
            if card.get("disabled"):
                status = "  [已停用]"
            label = card["kind"] + (" · " + card["type"] if "type" in card else "")
            print(f"{key}  {card['name']}  {label}  {', '.join(card['applications'])}{status}")
        return 0
    if args.model not in cards:
        print(f"Unknown model version: {args.model}", file=sys.stderr)
        return 2
    card = cards[args.model]
    if args.command == "show":
        # Keep the original top-level description maps for existing CLI clients.
        view = dict(card, fields={"inputs": card["inputs"], "outputs": card["outputs"]})
        for group in ("inputs", "outputs"):
            view[group] = {f["name"]: f["description"] for f in card[group] if "." not in f["name"]}
        print(json.dumps(view, indent=2, ensure_ascii=False))
        return 0
    if card.get("disabled"):
        print("该版本已停用，请先在页面启用。", file=sys.stderr)
        return 2
    if args.model not in registry.names():
        print("该版本仅登记了说明，尚未绑定算法实现。", file=sys.stderr)
        return 2
    try:
        if args.command == "sample":
            if "expected" not in card.get("sample", {}):
                raise ValueError("此版本没有可自检的样例与预期输出。")
            report = check_sample(registry, args.model, card["sample"], files_for(card))
            success = report["matches_expected"]
        else:
            request = json.loads(args.input.read_text(encoding="utf-8"))
            if not isinstance(request, dict) or set(request) != {"source", "data"}:
                raise ValueError("Request must contain source and data")
            report = run_model(registry, args.model, request["source"], request["data"])
            success = report["status"] == "ok"
    except (ValueError, OSError, RecursionError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
