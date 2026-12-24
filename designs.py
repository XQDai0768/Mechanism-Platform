"""Private drawing drafts and portable, versioned algorithm packages."""

from contextlib import closing, contextmanager
from graphlib import CycleError, TopologicalSorter
import json
import re
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, FiniteFloat, StrictBool

import catalog
from core.registry import Registry
import model_export
import model_store
import python_model
import workflow


class Point(BaseModel):
    x: FiniteFloat
    y: FiniteFloat


class Block(Point):
    id: workflow.Name
    key: str
    parents: list[str]
    mapping: dict[str, str]


class Drawing(BaseModel):
    name: str = Field(max_length=100)
    source: str = Field(max_length=100)
    nodes: list[Block] = Field(min_length=2, max_length=66)
    inputs: list[dict]
    outputs: list[dict]
    base: str = ""
    scope: str = Field(default="", max_length=1000)


class Autosave(BaseModel, extra="forbid"):
    enabled: StrictBool


def autosave_enabled(db, username):
    row = db.execute("SELECT design_autosave FROM accounts WHERE username=?", (username,)).fetchone()
    return bool(row[0])


def draft_name(db, owner, requested, key="", *, copy=False):
    name = requested.strip()
    unnamed = not name or name == "未命名算法"
    numbered = re.fullmatch(r"未命名算法[0-9]+", name)
    if not (unnamed or numbered or copy):
        return name
    names = {row[0] for row in db.execute(
        "SELECT name FROM design_drafts WHERE owner=? AND id<>?", (owner, key))}
    if not copy and not unnamed and name not in names:
        return name
    for i in range(1, len(names) + 2):
        suffix = "（副本）" if i == 1 else f"（副本{i}）"
        candidate = f"未命名算法{i}" if unnamed or numbered else name[:100-len(suffix)] + suffix
        if candidate not in names:
            return candidate


def install_drafts(app, database):
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS design_drafts (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
            drawing TEXT NOT NULL, revision TEXT NOT NULL, updated TEXT DEFAULT CURRENT_TIMESTAMP)""")

    @app.get("/api/designs")
    def drafts(request: Request):
        user = request.state.user
        with closing(sqlite3.connect(database)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("""
                SELECT id, owner, name, revision, updated FROM design_drafts
                WHERE owner=? OR ? ORDER BY updated DESC, rowid DESC""", (user["username"], user["admin"]))]

    def find(db, request, key):
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM design_drafts WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, "草稿不存在或已删除。")
        user = request.state.user
        if row["owner"] != user["username"] and not user["admin"]:
            raise model_store.Forbidden("只有创建者或管理员可以维护草稿。")
        return dict(row)

    @app.get("/api/designs/autosave")
    def get_autosave(request: Request):
        with closing(sqlite3.connect(database)) as db:
            return {"enabled": autosave_enabled(db, request.state.user["username"])}

    @app.put("/api/designs/autosave")
    def set_autosave(request: Request, body: Autosave):
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("UPDATE accounts SET design_autosave=? WHERE username=?",
                       (body.enabled, request.state.user["username"]))
        return body

    @app.get("/api/designs/suggest-name")
    def suggest_name(request: Request, key: str = "", copy: bool = False):
        with closing(sqlite3.connect(database)) as db:
            current = find(db, request, key) if key else None
            if copy and current:
                return {"name": draft_name(db, request.state.user["username"], current["name"], copy=True)}
            owner = current["owner"] if current else request.state.user["username"]
            return {"name": draft_name(db, owner, "", key)}

    @app.get("/api/designs/{key}")
    def open_draft(request: Request, key: str):
        with closing(sqlite3.connect(database)) as db:
            row = find(db, request, key)
            row["drawing"] = json.loads(row["drawing"])
            return row

    @app.post("/api/designs")
    async def save(request: Request, body: Drawing, key: str = "", revision: str = "", automatic: bool = False):
        # Incomplete field mappings and empty sample values are valid while drawing.
        ids = [node.id for node in body.nodes]
        if ids[:2] != ["input", "output"] or len(ids) != len(set(ids)):
            raise HTTPException(422, "请检查起点、终点和重复的节点编号。")
        if any(p not in ids for n in body.nodes for p in n.parents):
            raise HTTPException(422, "连线引用了不存在的节点。")
        try:
            tuple(TopologicalSorter({n.id: n.parents for n in body.nodes}).static_order())
        except CycleError as exc:
            raise HTTPException(422, "草稿存在循环依赖。") from exc
        if any(not isinstance(f.get("value"), str) or not isinstance(f.get("name"), str) for f in body.inputs):
            raise HTTPException(422, "输入字段格式无效。")
        if any(not isinstance(o.get("path"), str) or not isinstance(o.get("alias"), str)
               or o["path"].split(".")[0] not in ids for o in body.outputs):
            raise HTTPException(422, "请检查最终输出来源。")
        token = uuid4().hex
        user = request.state.user["username"]
        with closing(sqlite3.connect(database)) as db, db:
            # Assign a free number and save within the same transaction, even across tabs.
            db.execute("BEGIN IMMEDIATE")
            owner = find(db, request, key)["owner"] if key else user
            if automatic and (owner != user or not autosave_enabled(db, user)):
                raise model_store.Conflict("此草稿未开启自动保存，请手动保存。")
            body.name = name = draft_name(db, owner, body.name, key)
            text = body.model_dump_json()
            if len(text.encode()) > 8 * 1024 * 1024:
                raise HTTPException(413, "草稿不能超过 8 MiB，请缩小测试数据。")
            if key:
                changed = db.execute("""UPDATE design_drafts SET drawing=?, name=?, revision=?,
                    updated=CURRENT_TIMESTAMP WHERE id=? AND revision=?""", (text, name, token, key, revision))
                if not changed.rowcount:
                    raise model_store.Conflict("草稿已被修改，请另存或重新打开。")
            else:
                key = uuid4().hex
                db.execute("INSERT INTO design_drafts(id,owner,name,drawing,revision) VALUES (?,?,?,?,?)",
                           (key, request.state.user["username"], name, text, token))
        request.state.target = key
        return {"id": key, "revision": token, "name": name, "owner": owner}

    @app.delete("/api/designs/{key}")
    async def delete(request: Request, key: str, revision: str):
        with closing(sqlite3.connect(database)) as db, db:
            find(db, request, key)
            if not db.execute("DELETE FROM design_drafts WHERE id=? AND revision=?", (key, revision)).rowcount:
                raise model_store.Conflict("草稿已被修改，请刷新列表。")
        return {"id": key}


def snapshot(database, card):
    """Only server-built composite packages can be opened as a design."""
    if not card.get("composite"):
        raise HTTPException(422, "此版本没有组合设计。")
    path = model_export.package_for(database, card)
    with ZipFile(path) as archive:
        return path, json.loads(archive.read("workflow.json"))


@contextmanager
def components(database, entries, registry, trial, base):
    """A previously published design resolves its pinned nodes before consulting the live catalog."""
    cards = {model_store.key_of(row["card"]): row["card"] for row in entries if row["executable"]}
    if not base:
        yield cards, registry, {}
        return

    path, bundle = snapshot(database, base)
    keys = {node.algorithm for node in trial.workflow.nodes}
    with TemporaryDirectory() as folder, ZipFile(path) as archive:
        local = Registry()
        frozen = {}
        for key in keys:
            if key in bundle["parts"]:
                target = Path(folder) / f"{len(frozen)}.zip"
                with archive.open(bundle["parts"][key]) as src, target.open("wb") as dest:
                    shutil.copyfileobj(src, dest)
                frozen[key] = target
                cards[key] = dict(bundle["cards"][key], package=True)
                local.register(key, lambda data, params, path=target, files=None: python_model.calculate(path, data, params, files))
            elif key in cards:
                local.register(key, registry.get(key))
        yield cards, local, frozen


def public_outputs(graph, cards, inputs):
    fields = {"input": workflow.fields_by_name(inputs)}
    for node in graph.nodes:
        if node.algorithm not in cards:
            raise ValueError(f"节点 {node.id} 的版本不可用。")
        fields[node.id] = workflow.fields_by_name(cards[node.algorithm]["outputs"])
    result = []
    for alias, path in graph.outputs.items():
        origin, name = path.split(".", 1)
        field = fields.get(origin, {}).get(name)
        if not field:
            raise ValueError(f"无法确定输出字段 {path} 的类型")
        result.append(dict(field, name=alias, required=True))
    return result


def build(target, database, trial, positions, plan, cards, registry, frozen, inputs, external):
    root = Path(__file__).parent
    parts = {}
    contracts = {}
    total = 0
    with ZipFile(target, "w", ZIP_DEFLATED) as bundle:
        bundle.write(root / "composite_main.py", "main.py")
        for file in ("flow_runtime.py", "flow_files.py", "run_files.py", "python_model.py", "core/types.py"):
            bundle.write(root / file, file)
        bundle.writestr("core/__init__.py", "")
        for node in trial.workflow.nodes:
            key = node.algorithm
            if key in parts:
                continue
            card = cards[key]
            # Store each implementation once. Do not include unrelated sample or account data.
            contracts[key] = {k: v for k, v in card.items() if k not in
                              ("sample", "source_sha256", "python_file", "package", "composite")}
            name = parts[key] = f"parts/{len(parts)}.zip"
            source = frozen.get(key) or model_export.package_for(database, card)
            with (source.open("rb") if isinstance(source, Path) else source) as src:
                total += src.seek(0, 2)
                if total > python_model.MAX_EXPANDED:
                    raise ValueError("组合包中的节点文件合计超过 512 MiB。")
                src.seek(0)
                with bundle.open(name, "w") as dest:
                    shutil.copyfileobj(src, dest)
        if external:
            for (_, field), item in external.attachments.items():
                bundle.writestr(trial.data[field], item["content"])
        info = dict(inputs=inputs, workflow=trial.workflow.model_dump(), plan=plan, cards=contracts, parts=parts,
                    positions={key: point.model_dump() for key, point in positions.items()})
        bundle.writestr("workflow.json", model_store.encode(info))
    if target.stat().st_size > python_model.MAX_UPLOAD:
        raise ValueError("组合包超过 256 MiB，请减少节点或缩小权重文件。")
