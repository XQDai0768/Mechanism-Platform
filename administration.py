"""Administration of local accounts, activity and run history."""
from contextlib import closing
from hashlib import sha256
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

import accounts
from model_store import log_activity


def require_admin(request: Request):
    if not request.state.user["admin"]:
        raise HTTPException(403, "仅管理员可以管理系统。")


def require_upload(request: Request):
    if not request.state.can_upload:
        raise HTTPException(403, "该账号暂无入库权限，请联系管理员。")


# Only record named operations. Never serialize request bodies, cookies or exceptions.
ACTIONS = {
    "/api/auth/register": "注册", "/api/auth/login": "登录", "/api/auth/logout": "退出",
    "/api/auth/nickname": "修改昵称", "/api/auth/password": "修改密码",
    "/api/models": "登记", "/api/models/python": "上传",
    "/api/models/{key}": "编辑", "/api/models/{key}/state": "版本状态",
    "/api/models/{key}/download": "下载", "/api/designs": "保存草稿",
    "/api/designs/{key}": "删除草稿", "/api/workflows/publish": "组合发布",
    "/api/workflows/{action}": "组合试运行", "/api/workflows/{action}/files": "组合试运行",
}


def record_request(database, request, status):
    path = getattr(request.scope.get("route"), "path", "")
    action = ACTIONS.get(path)
    if status >= 400 and path in ("/api/models/{key}/runs", "/api/models/{key}/runs/files",
                                 "/api/models/{key}/sample", "/api/models/{key}/evaluations"):
        action = "调用失败"
    if not action or (request.method == "GET" and action != "下载"):
        return
    user = getattr(request.state, "user", {})
    actor = user.get("username") or getattr(request.state, "actor", None)
    if not actor:
        return
    if path == "/api/models/{key}" and request.method == "DELETE":
        action = "移入回收站"
    if action == "版本状态":
        action = {"enable": "启用", "disable": "停用", "restore": "恢复"}.get(request.query_params.get("action"), action)
    if action == "组合试运行":
        action = {"validate": "组合校验", "publish": "组合发布"}.get(request.path_params.get("action"), action)
    if action == "上传" and getattr(request.state, "preview", False):
        action = "读取包描述"
    target = getattr(request.state, "target", request.path_params.get("key", ""))
    if status < 400 and action in ("编辑", "登记", "上传", "组合发布") and request.query_params.get("owner"):
        target += " → " + request.query_params["owner"]
    with closing(sqlite3.connect(database)) as db, db:
        log_activity(db, actor, action, target[:240], status < 400 and not getattr(request.state, "failed", False))


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


class Cleanup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    days: int = Field(ge=1, le=36500)
    actor: str = Field(default="", max_length=40)
    key: str = Field(default="", max_length=180)
    confirmation: str = Field(default="", max_length=64)


def prepare_cleanup(db, scope):
    # Temp tables live only for this request. Protect every source, including older reports.
    db.execute("CREATE TEMP TABLE protected(id INTEGER PRIMARY KEY)")
    db.execute("""INSERT OR IGNORE INTO protected
        SELECT json_extract(d.value,'$.run_id') FROM evaluations e,
        json_each(e.report,'$.results') r, json_each(r.value,'$.details') d
        WHERE json_extract(d.value,'$.run_id') IS NOT NULL""")
    db.execute("""INSERT OR IGNORE INTO protected
        SELECT json_extract(link.value,'$.run_id') FROM model_runs r, json_each(r.record,'$.reuse') link
        WHERE json_extract(link.value,'$.run_id') IS NOT NULL""")
    cutoff = db.execute("SELECT date('now', ?)", (f"-{scope.days} days",)).fetchone()[0]
    db.execute("""CREATE TEMP TABLE candidates AS SELECT id FROM model_runs WHERE created < ?
        AND (?='' OR model_key=?) AND (?='' OR json_extract(record,'$.actor')=?)""",
               (cutoff, scope.key, scope.key, scope.actor, scope.actor))
    skipped = db.execute("DELETE FROM candidates WHERE id IN (SELECT id FROM protected)").rowcount
    count, last = db.execute("SELECT count(*), max(id) FROM candidates").fetchone()
    files, size = db.execute("""SELECT count(*), coalesce(sum(length(content)),0)
        FROM run_files WHERE run_id IN (SELECT id FROM candidates)""").fetchone()
    digest = sha256(f"{scope.actor}|{scope.key}|{cutoff}|{files}|{size}".encode())
    for (run_id,) in db.execute("SELECT id FROM candidates ORDER BY id"):
        digest.update(f":{run_id}".encode())
    return dict(count=count, last=last, files=files, bytes=size, protected=skipped,
                cutoff=cutoff, confirmation=digest.hexdigest())


def install(app, database):
    router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])

    @router.get("/accounts")
    def access():
        with closing(sqlite3.connect(database)) as db:
            users = [dict(username=u, nickname=n, enabled=bool(v)) for u, n, v in
                     db.execute("SELECT username,nickname,can_upload FROM accounts ORDER BY rowid")]
            return dict(registration=accounts.registration_open(db), users=users)

    @router.put("/registration")
    async def registration(body: Switch, request: Request):
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("UPDATE registration SET enabled=? WHERE id=1", (body.enabled,))
            log_activity(db, request.state.user["username"], "开放注册" if body.enabled else "关闭注册")
        return body

    @router.put("/accounts/{username}/upload")
    async def grant(username: str, body: Switch, request: Request):
        if username == "admin":
            raise HTTPException(403, "管理员始终拥有入库权限。")
        with closing(sqlite3.connect(database)) as db, db:
            if not db.execute("UPDATE accounts SET can_upload=? WHERE username=?", (body.enabled, username)).rowcount:
                raise HTTPException(404, "账号不存在。")
            log_activity(db, request.state.user["username"], "允许入库" if body.enabled else "撤销入库", username)
        return body

    @router.get("/activity")
    def logs(actor: str = "", keyword: str = "", before: int = Query(0, ge=0, lt=2**63)):
        with closing(sqlite3.connect(database)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT * FROM activity WHERE (?=0 OR id<?) AND (?='' OR actor=?)
                AND (instr(action,?) OR instr(lower(target),lower(?))) ORDER BY id DESC LIMIT 51""",
                              (before, before, actor, actor, keyword, keyword)).fetchall()
            return {"items": [dict(row) for row in rows[:50]], "more": len(rows) > 50}

    @router.get("/storage")
    def storage():
        with closing(sqlite3.connect(database)) as db:
            keys = [k for k, in db.execute("SELECT DISTINCT model_key FROM model_runs ORDER BY model_key")]
            total, = db.execute("SELECT count(*) FROM model_runs").fetchone()
            files, size = db.execute("SELECT count(*),coalesce(sum(length(content)),0) FROM run_files").fetchone()
            return dict(total=total, keys=keys, files=files, bytes=size)

    @router.post("/cleanup")
    async def cleanup(body: Cleanup, request: Request):
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("BEGIN IMMEDIATE" if body.confirmation else "BEGIN")
            plan = prepare_cleanup(db, body)
            if not body.confirmation:
                return plan
            if not plan["count"] or plan["confirmation"] != body.confirmation:
                raise HTTPException(409, "可清理的记录已变化，请重新预览。")
            db.execute("UPDATE removed_runs SET high_water=max(high_water,?) WHERE id=1", (plan["last"],))
            db.execute("DELETE FROM run_files WHERE run_id IN (SELECT id FROM candidates)")
            db.execute("DELETE FROM model_runs WHERE id IN (SELECT id FROM candidates)")
            summary = (f"{body.actor or '全部账号'} · {body.key or '全部版本'} · {plan['cutoff']} 前 · "
                       f"{plan['count']} 条记录 · {plan['files']} 个附件")
            log_activity(db, request.state.user["username"], "清理运行记录", summary)
            return plan

    app.include_router(router)
