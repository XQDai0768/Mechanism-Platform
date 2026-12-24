"""Local accounts, browser sessions and ownership shared by all versions of an ID."""

from contextlib import closing
from getpass import getpass
import hashlib
import os
import secrets
import sqlite3
import sys
import time

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from model_store import OTHER_APP

COOKIE = "mechanism_session"
LIFETIME = 12 * 3600


def initial_password():
    password = os.environ.pop("MECHANISM_ADMIN_PASSWORD", None)
    if password is None:
        if not sys.stdin or not sys.stdin.isatty():
            raise RuntimeError("首次启动请在终端设置管理员密码，或提供 MECHANISM_ADMIN_PASSWORD。")
        password = getpass("首次启动，请设置 admin 密码（8 到 128 位）: ")
        if password != getpass("请再次输入密码: "):
            raise RuntimeError("两次输入的密码不一致。")
    if not 8 <= len(password) <= 128 or not password.strip():
        raise RuntimeError("管理员密码须为 8 到 128 位，不能全为空格。")
    return password


def initialize(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS accounts (
            username TEXT PRIMARY KEY, nickname TEXT NOT NULL, verifier TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS sessions (
            digest TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES accounts, expires INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS model_owners (
            model_id TEXT PRIMARY KEY, username TEXT REFERENCES accounts)""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(accounts)")}
        if "design_autosave" not in columns:
            db.execute("ALTER TABLE accounts ADD COLUMN design_autosave INTEGER NOT NULL DEFAULT 1")
        if "can_upload" not in columns:
            db.execute("ALTER TABLE accounts ADD COLUMN can_upload INTEGER NOT NULL DEFAULT 1")
        if not db.execute("SELECT 1 FROM accounts WHERE username='admin'").fetchone():
            db.execute("INSERT OR IGNORE INTO accounts(username,nickname,verifier) VALUES ('admin',?,?)",
                       ("智能机理库", verifier(initial_password())))
        else:
            os.environ.pop("MECHANISM_ADMIN_PASSWORD", None)
        db.execute("CREATE TABLE IF NOT EXISTS registration (id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO registration VALUES (1,1)")
        db.execute("DELETE FROM sessions WHERE expires <= ?", (int(time.time()),))


def check_nickname(db, nickname, username):
    # Keep the uniqueness check and write together, even on older databases.
    db.execute("BEGIN IMMEDIATE")
    if nickname in (OTHER_APP, "全部应用"):
        raise HTTPException(409, "该名称用于应用筛选，请更换昵称。")
    if db.execute("SELECT 1 FROM accounts WHERE nickname = ? COLLATE NOCASE AND username <> ?",
                  (nickname, username)).fetchone():
        raise HTTPException(409, "该应用名称已被其他账号使用，请更换昵称。")


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,39}$")
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize(cls, value):
        return value.lower()


class Registration(Login):
    nickname: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("nickname", "password")
    @classmethod
    def nonempty(cls, value, info):
        if not value.strip():
            raise ValueError("昵称和密码不能为空")
        return value.strip() if info.field_name == "nickname" else value


class NicknameChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    nickname: str = Field(min_length=1, max_length=50)


class PasswordChange(BaseModel):
    current: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=6, max_length=128)


def verifier(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
    return salt + ":" + digest.hex()


def verify(db, username, password):
    row = db.execute("SELECT verifier FROM accounts WHERE username = ?", (username,)).fetchone()
    expected = row[0] if row else ("0" * 32 + ":" + "0" * 64)
    if not secrets.compare_digest(verifier(password, expected.split(":")[0]), expected) or not row:
        raise HTTPException(401, "账号或密码错误。")
    return expected


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def identity(username, nickname):
    return dict(username=username, nickname=nickname, admin=username == "admin")


def sign_in(db, request, response, username):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE digest = ? OR expires <= ?",
               (digest(request.cookies.get(COOKIE, "")), now))
    db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(token), username, now + LIFETIME))
    response.set_cookie(COOKIE, token, max_age=LIFETIME, httponly=True,
                        samesite="strict", secure=request.url.scheme == "https")
    name, = db.execute("SELECT nickname FROM accounts WHERE username = ?", (username,)).fetchone()
    return identity(username, name)


def require_user(request: Request):
    if request.scope["route"].path in ("/api/auth/login", "/api/auth/register", "/api/auth/registration"):
        return
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "请先登录。")
    with closing(sqlite3.connect(request.app.state.database)) as db:
        row = db.execute("""SELECT username, nickname, can_upload FROM sessions JOIN accounts USING(username)
                            WHERE digest = ? AND expires > ?""", (digest(token), int(time.time()))).fetchone()
    if not row:
        raise HTTPException(401, "登录已失效，请重新登录。")
    request.state.user = identity(*row[:2])
    request.state.can_upload = bool(row[2]) or request.state.user["admin"]


def registration_open(db):
    return bool(db.execute("SELECT enabled FROM registration WHERE id=1").fetchone()[0])


def install(app, database):
    app.state.database = database

    @app.get("/api/auth/registration")
    def registration():
        with closing(sqlite3.connect(database)) as db:
            return {"enabled": registration_open(db)}

    @app.get("/api/auth/access")
    def access(request: Request):
        return {"can_upload": request.state.can_upload}

    @app.post("/api/auth/register", status_code=201)
    def register(body: Registration, request: Request, response: Response):
        request.state.actor = body.username
        with closing(sqlite3.connect(database)) as db:
            if not registration_open(db):
                raise HTTPException(403, "管理员已关闭注册。")
        value = verifier(body.password)
        with closing(sqlite3.connect(database)) as db, db:
            check_nickname(db, body.nickname, body.username)
            if not registration_open(db):
                raise HTTPException(403, "管理员已关闭注册。")
            if not db.execute("INSERT OR IGNORE INTO accounts(username,nickname,verifier,can_upload) VALUES (?, ?, ?, 0)",
                              (body.username, body.nickname, value)).rowcount:
                raise HTTPException(409, "该账号已注册，请更换账号。")
            return sign_in(db, request, response, body.username)

    @app.post("/api/auth/login")
    def login(body: Login, request: Request, response: Response):
        with closing(sqlite3.connect(database)) as db, db:
            request.state.actor = body.username
            verify(db, body.username, body.password)
            return sign_in(db, request, response, body.username)

    @app.get("/api/auth/me")
    def me(request: Request):
        return request.state.user

    @app.put("/api/auth/nickname")
    def rename(body: NicknameChange, request: Request):
        user = request.state.user
        username, old = user["username"], user["nickname"]
        if body.nickname == old:
            return user
        with closing(sqlite3.connect(database)) as db, db:
            check_nickname(db, body.nickname, username)
            updated = db.execute("UPDATE accounts SET nickname = ? WHERE username = ? AND nickname = ?",
                                 (body.nickname, username, old))
            if not updated.rowcount:
                raise HTTPException(409, "昵称已变更，请刷新页面后重试。")
        return identity(username, body.nickname)

    @app.get("/api/models/applications")
    def applications():
        with closing(sqlite3.connect(database)) as db:
            names = [name for name, in db.execute("SELECT nickname FROM accounts ORDER BY rowid")]
            return list(dict.fromkeys([*names, OTHER_APP]))

    @app.get("/api/auth/users")
    def users(request: Request):
        if not request.state.user["admin"]:
            raise HTTPException(403, "仅管理员可查看应用账号列表。")
        with closing(sqlite3.connect(database)) as db:
            rows = db.execute("SELECT username, nickname FROM accounts ORDER BY rowid")
            return [dict(username=username, nickname=nickname) for username, nickname in rows]

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("DELETE FROM sessions WHERE digest = ?", (digest(request.cookies[COOKIE]),))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.post("/api/auth/password")
    def password(body: PasswordChange, request: Request, response: Response):
        username = request.state.user["username"]
        if not body.password.strip() or body.password == body.current:
            raise HTTPException(422, "新密码不能为空或与原密码相同。")
        with closing(sqlite3.connect(database)) as db, db:
            old = verify(db, username, body.current)
            if not db.execute("UPDATE accounts SET verifier = ? WHERE username = ? AND verifier = ?",
                              (verifier(body.password), username, old)).rowcount:
                raise HTTPException(409, "密码已变更，请重新登录。")
            db.execute("DELETE FROM sessions WHERE username = ?", (username,))
            return sign_in(db, request, response, username)
