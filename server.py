"""Model management for local development and the company LAN. Run with python server.py after building web/."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, HttpUrl, ValidationError, model_validator
from starlette.datastructures import UploadFile
from starlette.background import BackgroundTask
from starlette.middleware.trustedhost import TrustedHostMiddleware

import accounts
import administration
import call_docs
import catalog
import dependencies
import designs
import evaluation
import model_export
import model_store
import python_model
import recommend
import reuse as run_reuse
import run_files
import workflow
from core.registry import Registry
from core.types import copy_object

WEB = Path(__file__).parent / "web" / "dist"
Name = Annotated[str, Field(min_length=1, max_length=100)]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")]
FieldType = Literal["number", "integer", "boolean", "string", "object", "array", "image", "file"]


class Parameter(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Identifier
    label: Name
    type: FieldType
    format: str | None = None
    required: bool = Field(strict=True)
    unit: str = Field(default="", max_length=32)
    description: str = Field(default="", max_length=500)
    minimum: FiniteFloat | None = None
    maximum: FiniteFloat | None = None

    @model_validator(mode="after")
    def check_bounds(self):
        if self.format is not None and self.format not in run_files.FORMATS.get(self.type, {}):
            options = "、".join(run_files.FORMATS.get(self.type, {}))
            raise ValueError(f"{self.label} 格式只能选择 {options}" if options else "只有图片和文件可设置格式")
        if self.minimum is not None or self.maximum is not None:
            if self.type not in ("number", "integer"):
                raise ValueError("只有数值字段可以设置上下限")
            if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
                raise ValueError("下限不能大于上限")
        return self


class ModelCard(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: Identifier = Field(default_factory=lambda: "model_" + uuid4().hex)
    version: Identifier
    name: Name
    applications: list[Name] = Field(default_factory=list, max_length=20)
    kind: model_store.EntryKind = "算法"
    type: model_store.AlgorithmType | None = None
    scope: str = Field(min_length=1, max_length=1000)
    reference: str = Field(default="", max_length=500)
    tags: list[Name] = Field(default_factory=list, max_length=20)
    documentation_url: str = Field(default="", max_length=1000)
    dependencies: str = Field(default="", max_length=1000)
    inputs: list[Parameter] = Field(max_length=100)
    outputs: list[Parameter] = Field(min_length=1, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_author(cls, data):
        if isinstance(data, dict) and "author" in data:
            return {k: v for k, v in data.items() if k != "author"}
        return data

    @model_validator(mode="after")
    def check_names(self):
        if self.kind == "模型":
            self.type = None
        elif self.type is None:
            raise ValueError("请选择算法的用途分类")
        if self.documentation_url:
            try:
                url = HttpUrl(self.documentation_url)
            except ValueError:
                raise ValueError("接口文档需要有效的 HTTP 或 HTTPS 地址") from None
            if url.username or url.password:
                raise ValueError("接口文档地址不能包含登录凭据")
            self.documentation_url = str(url)
        if len({tag.casefold() for tag in self.tags}) != len(self.tags):
            raise ValueError("标签不能重复")
        if len(set(self.applications)) != len(self.applications):
            raise ValueError("所属应用不能重复")
        for group in (self.inputs, self.outputs):
            fields = {field.name: field.type for field in group}
            if len(fields) != len(group):
                raise ValueError("同一组中的字段名不能重复")
            for name in fields:
                parent, separator, _ = name.rpartition(".")
                if separator and fields.get(parent) != "object":
                    raise ValueError(f"{name} 需要先定义对象字段 {parent}")
        return self


def require_formats(card):
    # Legacy versions can still be opened, executed and edited without changing their contracts.
    for field in card.inputs + card.outputs:
        if field.type in run_files.TYPES and not field.format:
            raise HTTPException(422, f"请选择文件格式 · {field.label}")


class FileTrial(BaseModel):
    trial: workflow.Request
    inputs: list[Parameter] = Field(max_length=100)


class Publication(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: Identifier = Field(default_factory=lambda: "flow_" + uuid4().hex)
    version: Identifier
    type: model_store.AlgorithmType
    scope: str = Field(min_length=1, max_length=1000)
    trial: workflow.Request
    share_sample: bool = Field(default=False, strict=True)
    positions: dict[str, designs.Point] = Field(max_length=66)
    inputs: list[Parameter] = Field(max_length=100)
    trusted: Literal[True]


class DependencyRequest(BaseModel):
    dependencies: str = Field(max_length=1000)


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    application: str = Field(default="", max_length=100)
    kind: model_store.EntryKind | Literal[""] = ""
    category: model_store.AlgorithmType | Literal[""] = ""
    task: str = Field(default="", max_length=100)
    inputs: list[FieldType] = Field(default_factory=list, max_length=8)
    outputs: list[FieldType] = Field(default_factory=list, max_length=8)
    data: dict | None = None

    @model_validator(mode="after")
    def check_query(self):
        if self.data is not None:
            if self.inputs:
                raise ValueError("请选用输入类型或 JSON 数据中的一种")
            copy_object(self.data)
        elif not (self.application or self.kind or self.category or self.task or self.inputs or self.outputs):
            raise ValueError("请至少提供一项匹配条件")
        return self


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: Name
    data: dict
    reuse: list[run_reuse.Binding] = Field(default_factory=list, max_length=100)


class ReusePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding: run_reuse.Binding
    base: list | None = None


class PythonUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card: ModelCard
    revision: str | None = None
    filename: str = Field(pattern=r'(?i)^[^/\\:\x00-\x1f]+\.zip$', max_length=200)
    data: dict | None = None
    expected: dict | None = None
    sample_source: Name = "创作者提供"
    dataset: evaluation.Dataset | None = None
    trusted: bool = Field(strict=True)


def check_inputs(fields, data):
    try:
        catalog.check_fields([f.model_dump() if isinstance(f, Parameter) else f for f in fields], data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def execute_run(database, registered, registry, key, body, files=None, *, actor=None):
    """Resolve saved outputs before validating and running the complete input."""
    model_store.require_active(database, key)
    card = registered[key]
    if files is None:
        files = catalog.files_for(card)
    try:
        data = copy_object(body.data) if body.reuse else body.data
        run_reuse.apply(database, registered, card, data, body.reuse, files)
        check_inputs(card["inputs"], data)
        if files:
            files.check_paths(data)
        report = catalog.run_model(registry, key, body.source, data, files)
        report["reuse"] = [item.model_dump(exclude_none=True) for item in body.reuse]
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return model_store.save_run(database, key, data, report, files, actor=actor)


def publish_python(database, upload, registered, registry, archive, *, username=None, owner=None,
                   composite_source=None, expected_files=None, share_sample=True, validation_files=None):
    if not composite_source:
        require_formats(upload.card)
    card = upload.card.model_dump(exclude_none=True)
    key = model_store.key_of(card)
    if not upload.trusted:
        raise HTTPException(422, "请先审查并确认信任整个模型包。")
    if key in registered:
        raise model_store.Conflict("已绑定的算法不能覆盖，请新建版本。")
    if model_store.revision_of(database, key) != upload.revision:
        raise model_store.Conflict("版本已存在或已变更，请刷新目录后重试。")
    source = archive.read(python_model.MAX_UPLOAD + 1)
    if len(source) > python_model.MAX_UPLOAD:
        raise HTTPException(413, "程序包不能超过 256 MiB。")
    metadata = dict(python_file=upload.filename, source_sha256=python_model.digest(source), package=True)
    if composite_source:
        metadata["composite"] = True
    report = files = None
    if upload.data is None:
        if upload.expected is not None or upload.dataset is not None:
            raise HTTPException(422, "提供预期输出或测试集时请同时填写样例输入。")
        # No example means no execution. Check the package structure and entry syntax.
        try:
            with TemporaryDirectory() as folder:
                entry = python_model.unpack(source, Path(folder)) / "main.py"
                compile(entry.read_bytes(), "main.py", "exec")
        except (ValueError, SyntaxError, RecursionError, OverflowError, OSError) as exc:
            raise HTTPException(422, f"请检查 ZIP 和 main.py · {exc}") from exc
    else:
        try:
            data = copy_object(upload.data)
            catalog.check_fields(card["inputs"], data)
            sample = dict(source=composite_source or upload.sample_source, data=data)
            if upload.dataset:
                if upload.expected is None:
                    raise ValueError("提供测试集时请同时填写预期输出。")
                sample["dataset"] = upload.dataset.model_dump(exclude_defaults=True)
            if upload.expected is not None:
                sample["expected"] = copy_object(upload.expected)
                catalog.check_fields(card["outputs"], sample["expected"])
        except (ValueError, RecursionError) as exc:
            raise HTTPException(422, f"请检查样例字段 · {exc}") from exc
        bound = card | metadata | {"sample": sample}
        candidate = Registry()
        candidate.register(key, catalog.script_operation(bound, package=source))
        files = catalog.files_for(bound)
        if validation_files:
            files.attachments.update(validation_files.attachments)
        report = catalog.check_sample(candidate, key, sample, files)
        if report["status"] != "ok":
            raise HTTPException(422, "样例运行失败 · " + report["steps"][0]["error"])
        if report.get("matches_expected") is False:
            actual = json.dumps(report["output"], ensure_ascii=False)
            raise HTTPException(422, "样例与预期不符，实际输出为 " + actual[:500])
        for field, expected in (expected_files or {}).items():
            if files.attachments.get(("output", field)) != expected:
                raise HTTPException(422, f"组合包输出文件与画布试运行内容不一致 · {field}")
        if share_sample:
            metadata["sample"] = sample
        else:
            report = files = None

    record = model_store.publish(database, card, upload.revision, source, metadata, report, files,
                                 username=username, owner=owner)
    registered[key] = card | metadata
    registry.register(key, catalog.script_operation(registered[key], database))
    return {"key": key, "run": record}


def create_app(database=model_store.DEFAULT_DB):
    model_store.initialize(database)
    registered, registry = catalog.registered_models(database)
    contracts = {}
    for key, original in registered.items():
        data = {k: original[k] for k in ModelCard.model_fields if k in original}
        contracts[key] = ModelCard.model_validate(data)

    accounts.initialize(database)
    app = FastAPI(title="智能机理库", openapi_url=None, dependencies=[Depends(accounts.require_user)])
    accounts.install(app, database)
    designs.install_drafts(app, database)

    def authorize(request, key, *, new=False, owner=None):
        username = request.state.user["username"]
        with closing(sqlite3.connect(database)) as db:
            model_store.check_owner(db, key.split("@", 1)[0], username, new=new, owner=owner)
        return username

    def entries():
        return catalog.catalog_rows(database, registered)

    hosts = ["localhost", "127.0.0.1", "testserver"]
    if os.environ.get("MECHANISM_HOST"):
        hosts.append(os.environ["MECHANISM_HOST"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
                return JSONResponse({"detail": "仅允许从当前机理库地址发起操作。"}, status_code=403)
        response = await call_next(request)
        administration.record_request(database, request, response.status_code)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error):
        first = error.errors()[0]
        path = ".".join(map(str, first["loc"][1:]))
        message = first["msg"].removeprefix("Value error, ")
        return JSONResponse({"detail": f"请检查 {path} · {message}"}, status_code=422)

    @app.exception_handler(model_store.Forbidden)
    async def forbidden(request: Request, error):
        return JSONResponse({"detail": str(error)}, status_code=403)

    @app.exception_handler(model_store.Conflict)
    async def conflict(request: Request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(sqlite3.Error)
    async def storage_failure(request: Request, error):
        return JSONResponse({"detail": "数据库访问失败，请检查文件权限或稍后重试。"}, status_code=503)

    @app.get("/api/models")
    async def models(request: Request, deleted: bool = False):
        user = request.state.user
        result = []
        for row in entries():
            row["can_manage"] = user["admin"] or row["owner"]["username"] == user["username"]
            if row["deleted"] == deleted and (not deleted or row["can_manage"]):
                result.append(row)
        return result

    @app.exception_handler(dependencies.CheckError)
    async def probe_failure(request: Request, error):
        return JSONResponse({"detail": str(error)}, status_code=503)

    @app.post("/api/models/dependencies")
    def check_dependencies(body: DependencyRequest):
        return dependencies.check_all([body.dependencies])[body.dependencies]

    @app.post("/api/models/recommend")
    def suggestions(body: MatchRequest):
        return recommend.recommend(entries(), body)

    def design_base(request, key):
        if not key:
            return None
        authorize(request, key)
        for row in entries():
            if model_store.key_of(row["card"]) == key and not row["deleted"]:
                return row["card"]
        raise HTTPException(404, "组合版本不存在或已删除。")

    @app.get("/api/models/{key}/design")
    def open_design(key: str, request: Request):
        card = design_base(request, key)
        try:
            _, info = designs.snapshot(database, card)
        except (ValueError, OSError) as exc:
            raise HTTPException(409, "无法读取组合包，请检查文件和校验值。") from exc
        return dict(card=card, workflow=info["workflow"], positions=info["positions"], cards=info["cards"])

    @app.post("/api/workflows/publish", status_code=201)
    async def publish_design(body: Publication, request: Request, base: str = "", owner: str | None = None):
        return publish(body, request, base, owner)

    def publish(body, request, base, owner, external=None):
        request.state.target = f"{body.id}@{body.version}"
        administration.require_upload(request)
        original = design_base(request, base)
        if original and original["id"] != body.id:
            raise HTTPException(422, "修改已发布设计时请保留原标识。")
        username = authorize(request, body.id, new=True, owner=owner)
        if model_store.revision_of(database, f"{body.id}@{body.version}"):
            raise model_store.Conflict("版本已存在，请填写新的版本号。")
        trial = body.trial
        graph = trial.workflow
        inputs = [field.model_dump(exclude_none=True) for field in body.inputs]
        if any(n.foreach or any("." in name for name in n.inputs) for n in graph.nodes):
            raise HTTPException(422, "画布发布仅支持顶层输入映射。")
        if any("." in f.name for f in body.inputs):
            raise HTTPException(422, "组合输入仅支持顶层字段。")
        if not external and any(f.type in run_files.TYPES for f in body.inputs):
            raise HTTPException(422, "请上传组合输入文件。")
        if {f.name for f in body.inputs} != trial.data.keys():
            raise HTTPException(422, "输入定义和测试数据不一致。")
        try:
            catalog.check_fields(inputs, trial.data)
            with designs.components(database, entries(), registry, trial, original) as (cards, operations, frozen):
                outputs = designs.public_outputs(graph, cards, inputs)
                deps = dict.fromkeys(cards[n.algorithm].get("dependencies", "") for n in graph.nodes)
                requirements = "\n".join(d for d in deps if d and d != "Python 标准库")
                if not requirements and "" not in deps:
                    requirements = "Python 标准库"
                card = ModelCard(id=body.id, version=body.version, name=graph.name, type=body.type,
                                 scope=body.scope, tags=["组合算法"], reference="算法设计",
                                 inputs=inputs, outputs=outputs, dependencies=requirements)
                # Execute the drawing, then check the independent ZIP against the same sample.
                result = workflow.execute(trial, cards, operations, external=external, preview=False)
                if result["status"] != "ok":
                    raise ValueError(result["error"])
                upload = PythonUpload(card=card, filename="composite.zip", data=trial.data,
                                      expected=result["output"], trusted=True)
                with TemporaryDirectory() as folder:
                    path = Path(folder) / "composite.zip"
                    designs.build(path, database, trial, body.positions, result["plan"], cards, operations, frozen, inputs, external if body.share_sample else None)
                    with path.open("rb") as archive:
                        saved = publish_python(database, upload, registered, registry, archive,
                                               username=username, owner=owner, composite_source=trial.source,
                                               expected_files=result.get("files"), share_sample=body.share_sample,
                                               validation_files=None if body.share_sample else external)
        except (model_store.Conflict, model_store.Forbidden):
            raise
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
        except (ValueError, RecursionError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(409, "无法打包，请检查节点文件和磁盘空间。") from exc
        contracts[saved["key"]] = card
        return saved

    @app.post("/api/workflows/{action}")
    async def try_workflow(action: Literal["validate", "run"], body: workflow.Request, request: Request, base: str = ""):
        return try_graph(action, body, request, base)

    def try_graph(action, body, request, base, external=None):
        original = design_base(request, base)
        try:
            with designs.components(database, entries(), registry, body, original) as (cards, operations, _):
                result = workflow.execute(body, cards, operations, validate_only=action == "validate", external=external)
                request.state.failed = result.get("status") == "error"
                return result
        except (ValueError, RecursionError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(409, "无法读取组合包，请检查节点文件。") from exc

    @app.post("/api/workflows/{action}/files")
    async def workflow_files(action: Literal["validate", "run", "publish"], request: Request,
                             base: str = "", owner: str | None = None):
        if action == "publish":
            administration.require_upload(request)
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > run_files.MAX_TOTAL + 9 * 1024 * 1024:
            raise HTTPException(413, "组合输入文件合计不能超过 32 MiB。")
        try:
            async with request.form(max_files=100, max_fields=1, max_part_size=8 * 1024 * 1024) as form:
                model = Publication if action == "publish" else FileTrial
                body = model.model_validate_json(form["metadata"])
                inputs = [field.model_dump(exclude_none=True) for field in body.inputs]
                if len(set(f.name for f in body.inputs)) != len(inputs) or any("." in f.name for f in body.inputs):
                    raise ValueError("组合输入需要唯一的顶层标识")
                external = run_files.RunFiles(dict(inputs=inputs, outputs=[]))
                for key, part in form.multi_items():
                    if key == "metadata":
                        continue
                    if not key.startswith("input:") or not isinstance(part, UploadFile):
                        raise ValueError("请使用 input:字段标识 上传文件")
                    field = key[6:]
                    external.upload(body.trial.data, field, part.filename, await part.read(run_files.MAX_FILE + 1))
                    body.trial.data[field] = f"samples/{field}/{part.filename}"
                if set(external.inputs) != {field for _, field in external.attachments}:
                    raise ValueError("请为每个文件输入选择样例，不能直接填写路径")
                catalog.check_fields(inputs, body.trial.data)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
        except (KeyError, ValueError, RecursionError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if action == "publish":
            accounts.require_user(request)
            return JSONResponse(publish(body, request, base, owner, external), status_code=201)
        return try_graph(action, body.trial, request, base, external)

    @app.post("/api/models", status_code=201)
    async def add(card: ModelCard, request: Request, owner: str | None = None):
        request.state.target = f"{card.id}@{card.version}"
        administration.require_upload(request)
        require_formats(card)
        data = card.model_dump(exclude_none=True)
        model_store.insert(database, data, username=request.state.user["username"], owner=owner)
        return {"key": model_store.key_of(data)}

    def current_entry(key, revision):
        entry = next((row for row in entries()
                      if model_store.key_of(row["card"]) == key and not row["deleted"]), None)
        if not entry:
            raise HTTPException(404, "版本不存在或已移入回收站。")
        if entry["revision"] != revision:
            raise model_store.Conflict("该版本已变更，请刷新目录后重试。")
        return entry

    @app.get("/api/models/{key}/docs")
    def guide(key: str, revision: str, request: Request, download: bool = False):
        entry = current_entry(key, revision)
        require_bound(key)
        card = entry["card"]
        origin = f"{request.url.scheme}://{request.url.hostname}"
        if request.url.port:
            origin += f":{request.url.port}"
        docs = call_docs.build(card, origin)
        if not download:
            return docs
        return Response(call_docs.markdown(card, docs, entry["disabled"]), media_type="text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="{key}.md"', "Cache-Control": "no-store"})

    @app.get("/api/models/{key}/download")
    def download(key: str, kind: Literal["package", "export", "description"], revision: str):
        entry = current_entry(key, revision)
        card = entry["card"]
        ext = "json" if kind == "description" else "zip"
        headers = {"Content-Disposition": f'attachment; filename="{key}-{kind}.{ext}"',
                   "Cache-Control": "no-store"}
        if kind == "description":
            return Response(model_export.description(card), media_type="application/json", headers=headers)
        require_bound(key)
        try:
            source = model_export.package_for(database, card)
            stream = model_export.export_zip(source, card) if kind == "export" else source
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(409, "无法读取模型文件或创建导出包，请检查文件和磁盘空间。") from exc
        return StreamingResponse(iter(lambda: stream.read(1024 * 1024), b""),
                                 media_type="application/zip", headers=headers,
                                 background=BackgroundTask(stream.close))

    @app.post("/api/models/python", status_code=201)
    async def upload_python(request: Request, preview: bool = False, owner: str | None = None):
        request.state.preview = preview
        administration.require_upload(request)
        # The middleware checks the Origin against the host and port of this request.
        if not request.headers.get("origin"):
            raise HTTPException(403, "请从机理库页面上传模型包。")
        if not request.headers.get("content-length", "").isdigit():
            raise HTTPException(411, "请选择本地 ZIP 文件。")
        if int(request.headers["content-length"]) > python_model.MAX_UPLOAD + 1024 * 1024:
            raise HTTPException(413, "模型包不能超过 256 MiB。")
        async with request.form(max_files=1, max_fields=1) as form:
            package = form.get("package")
            if not isinstance(package, UploadFile) or not package.size:
                raise HTTPException(422, "请上传包含 main.py 的 ZIP 模型包。")
            if package.size > python_model.MAX_UPLOAD:
                raise HTTPException(413, "模型包不能超过 256 MiB。")
            if preview:
                try:
                    card = model_store.upgrade_card(model_export.read_description(package.file))
                    definition = ModelCard.model_validate({k: card[k] for k in ModelCard.model_fields if k in card})
                    sample = card.get("sample")
                    if sample is not None and (not isinstance(sample, dict)
                            or not isinstance(sample.get("data"), dict)
                            or not isinstance(sample.get("expected", {}), dict)):
                        raise ValueError("包内样例格式无效。")
                    return {"card": definition.model_dump(exclude_none=True), "sample": copy_object(sample) if sample else None}
                except ValidationError as exc:
                    raise RequestValidationError(exc.errors()) from exc
                except (ValueError, RecursionError) as exc:
                    raise HTTPException(422, str(exc)) from exc
            try:
                fields = json.loads(form.get("metadata", ""))
                upload = PythonUpload.model_validate({**fields, "filename": package.filename})
            except ValidationError as exc:
                raise RequestValidationError(exc.errors()) from exc
            except (TypeError, ValueError) as exc:
                raise HTTPException(422, "请检查模型信息和样例格式。") from exc
            # Recheck the session and grant after a potentially long multipart upload.
            accounts.require_user(request)
            administration.require_upload(request)
            request.state.target = f"{upload.card.id}@{upload.card.version}"
            username = authorize(request, upload.card.id, new=upload.revision is None, owner=owner)
            result = publish_python(database, upload, registered, registry, package.file,
                                    username=username, owner=owner)
        contracts[result["key"]] = upload.card
        return result

    @app.put("/api/models/{key}")
    async def update(key: str, revision: str, card: ModelCard, request: Request, owner: str | None = None):
        username = authorize(request, key, owner=owner)
        data = card.model_dump(exclude_none=True)
        if key != model_store.key_of(data):
            raise HTTPException(422, "变更标识或版本时请新建条目。")
        if key in contracts:
            bound = contracts[key]
            if registered[key].get("composite") and card.kind != "算法":
                raise HTTPException(422, "组合算法不能改为模型。")
            if (card.inputs, card.outputs, card.reference) != (bound.inputs, bound.outputs, bound.reference):
                raise HTTPException(422, "已绑定模型的参数和来源由实现文件定义。")
        else:
            require_formats(card)
        model_store.change(database, key, revision, data, username=username, owner=owner)
        return {"key": key}

    @app.delete("/api/models/{key}")
    async def remove(key: str, revision: str, request: Request):
        authorize(request, key)
        model_store.change_state(database, key, revision, "delete")
        return {"key": key}

    @app.put("/api/models/{key}/state")
    async def set_state(key: str, revision: str, action: Literal["enable", "disable", "restore"], request: Request):
        authorize(request, key)
        if action != "restore":
            require_bound(key)
        model_store.change_state(database, key, revision, action)
        return {"key": key}

    def require_bound(key):
        if key not in registered:
            raise HTTPException(404, "此版本未绑定可执行算法。")

    @app.get("/api/models/{key}/dataset")
    async def dataset_template(key: str):
        require_bound(key)
        try:
            return evaluation.template(registered[key])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def history_id(key):
        require_bound(key)
        return registered[key]["id"]

    @app.get("/api/models/{key}/evaluations")
    async def evaluations(key: str):
        return model_store.evaluations(database, history_id(key))

    @app.get("/api/models/{key}/evaluations/{report_id}")
    async def evaluation_detail(key: str, report_id: int):
        model_id = history_id(key)
        if not 0 < report_id < 2**63:
            raise HTTPException(404, "无效的报告编号。")
        result = model_store.read_evaluation(database, model_id, report_id)
        if not result:
            raise HTTPException(404, "未找到该模型的评价报告。")
        return result

    @app.post("/api/models/{key}/evaluations")
    async def batch(key: str, request: Request):
        require_bound(key)
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > 132 * 1024 * 1024:
            raise HTTPException(413, "数据集和附件过大，请拆分批次。")
        async with request.form(max_files=501, max_fields=10) as form:
            cards = {key: registered[key]}
            for other in form.getlist("compare"):
                if not isinstance(other, str) or other in cards or other not in registered:
                    raise HTTPException(422, "请选择不同的可执行版本。")
                if registered[other]["id"] != registered[key]["id"]:
                    raise HTTPException(422, "仅可对比同一模型的版本。")
                cards[other] = registered[other]
            for selected in cards:
                model_store.require_active(database, selected)
            try:
                dataset, attachments = await evaluation.read_form(form)
                evaluation.validate(dataset, cards, attachments)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

        async def stream():
            try:
                for event in evaluation.evaluate(database, registry, cards, dataset, attachments, actor=request.state.user["username"]):
                    yield model_store.encode(event) + "\n"
            except (ValueError, OSError, sqlite3.Error, model_store.Conflict) as exc:
                yield model_store.encode({"error": f"测试中断，已完成的运行记录保留。{exc}"}) + "\n"

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.post("/api/models/{key}/sample")
    async def sample(key: str, request: Request):
        require_bound(key)
        model_store.require_active(database, key)
        example = registered[key].get("sample", {})
        if "expected" not in example:
            raise HTTPException(422, "此版本没有可自检的样例与预期输出。")
        files = catalog.files_for(registered[key])
        report = catalog.check_sample(registry, key, example, files)
        record = model_store.save_run(database, key, example["data"], report, files,
                                      actor=request.state.user["username"], action="样例自检")
        return {**report, "id": record["id"], "files": record.get("files", [])}

    @app.post("/api/models/{key}/reuse-preview")
    def preview_reuse(key: str, body: ReusePreview):
        require_bound(key)
        model_store.require_active(database, key)
        try:
            result = run_reuse.resolve(database, registered, registered[key], body.binding, body.base, preview=True)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        result.pop("content", None)
        return result

    @app.post("/api/models/{key}/runs", status_code=201)
    async def run(key: str, body: RunRequest, request: Request):
        require_bound(key)
        return execute_run(database, registered, registry, key, body, actor=request.state.user["username"])

    @app.post("/api/models/{key}/runs/files", status_code=201)
    async def run_with_files(key: str, request: Request):
        require_bound(key)
        files = catalog.files_for(registered[key])
        if not files:
            raise HTTPException(422, "此版本没有文件字段。")
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > run_files.MAX_TOTAL + 1024 * 1024:
            raise HTTPException(413, "请选择总计不超过 32 MiB 的本地文件。")
        async with request.form(max_files=100, max_fields=101) as form:
            try:
                body = RunRequest.model_validate_json(form.get("metadata", ""))
                for name, part in form.multi_items():
                    if name == "metadata":
                        continue
                    if not name.startswith("input:"):
                        raise ValueError("文件字段名称须以 input: 开头。")
                    field = name.removeprefix("input:")
                    if isinstance(part, UploadFile):
                        files.upload(body.data, field, part.filename, await part.read(run_files.MAX_FILE + 1))
                    else:
                        # Reuse only a saved input of this exact model version and field.
                        if not part.isdecimal() or not 0 < int(part) < 2**63:
                            raise ValueError("无效的历史记录编号。")
                        item = model_store.read_file(database, key, int(part), "input", field)
                        if not item:
                            raise ValueError(f"历史记录中没有文件 {field}")
                        files.upload(body.data, field, item["name"], item["content"])
            except ValidationError as exc:
                raise RequestValidationError(exc.errors()) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        return execute_run(database, registered, registry, key, body, files, actor=request.state.user["username"])

    @app.get("/api/models/{key}/runs/{run_id}/files/{side}/{field}")
    def attachment(key: str, run_id: int, side: Literal["input", "output"], field: str, download: bool = False):
        if not 0 < run_id < 2**63:
            raise HTTPException(404, "无效的运行编号。")
        item = model_store.read_file(database, key, run_id, side, field)
        if not item:
            raise HTTPException(404, "该运行记录中没有指定的文件。")
        mode = "inline" if not download and item["media"].startswith("image/") else "attachment"
        return Response(item["content"], media_type=item["media"], headers={
            "Content-Disposition": f"{mode}; filename*=UTF-8''{quote(item['name'], safe='')}",
            "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
        })

    @app.get("/api/models/{key}/runs")
    async def history(key: str, before: int | None = Query(None, gt=0, le=2**63 - 1)):
        history_id(key)
        rows = model_store.read_runs(database, key, before, limit=21)
        return {"items": rows[:20], "more": len(rows) > 20}

    administration.install(app, database)
    if WEB.is_dir():
        app.mount("/", StaticFiles(directory=WEB, html=True))
    return app


if __name__ == "__main__":
    import uvicorn

    if not (WEB / "index.html").is_file():
        raise SystemExit("请先在 web 目录执行 npm ci 和 npm run build")
    uvicorn.run(create_app(), host="127.0.0.1", port=8765)
