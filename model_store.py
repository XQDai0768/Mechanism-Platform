"""SQLite storage for versioned model descriptions and local runs."""

from contextlib import closing
import json
import hashlib
from pathlib import Path
import sqlite3
from typing import Literal, get_args
from uuid import uuid4

DEFAULT_DB = Path(__file__).parent / "data" / "catalog.sqlite3"
EntryKind = Literal["算法", "模型"]
AlgorithmType = Literal["训练", "推理", "识别", "匹配", "分析", "其他"]


def upgrade_card(card):
    """Read legacy catalog rows and exported packages without rewriting them."""
    old = card.get("type")
    result = card.copy()
    result.pop("author", None)
    valid = get_args(AlgorithmType)
    result.setdefault("kind", "算法")
    if result["kind"] == "模型":
        result.pop("type", None)
    if not isinstance(old, str) or not old.strip() or ("kind" in card and old in valid):
        return result
    if result["kind"] == "算法":
        result["type"] = legacy_algorithm_type(card)
    if old in valid:
        return result
    tags = card.get("tags", [])
    if (isinstance(tags, list) and len(tags) < 20 and len(old) <= 100
            and old.casefold() not in {str(tag).casefold() for tag in tags}):
        result["tags"] = [*tags, old]
    return result


def legacy_algorithm_type(card):
    old = card["type"]
    valid = get_args(AlgorithmType)
    return next((name for name in valid if name in old), "其他")


class Conflict(ValueError):
    """A version already exists or another editor changed it."""


class Forbidden(ValueError):
    """Only the owner or administrator may manage this ID."""


# Account names start with a letter or digit. This value only appears on the wire.
OTHER_OWNER = "@other"
OTHER_APP = "其他应用"


def check_owner(db, model_id, username, *, new=False, owner=None):
    row = db.execute("SELECT username FROM model_owners WHERE model_id = ?", (model_id,)).fetchone()
    if username != "admin":
        if owner is not None:
            raise Forbidden("仅管理员可以指定所属应用。")
        if (row and row[0] != username) or (not row and not new):
            raise Forbidden("仅归属账号或管理员可以管理此条目。请为自己的算法或模型使用独立标识。")

    target = row[0] if row else username
    if owner is not None:
        target = None if owner == OTHER_OWNER else owner
        if new and row and row[0] != target:
            raise Conflict("该标识属于其他应用，请更换标识或在编辑信息中转交。")
    if target is None:
        return None, OTHER_APP
    account = db.execute("SELECT nickname FROM accounts WHERE username = ?", (target,)).fetchone()
    if not account:
        raise Conflict("所属应用账号不存在，请重新选择。")
    return target, account[0]


def claim(db, card, username, owner, revision):
    # Recheck under the write lock. A failed revision check rolls back the transfer too.
    db.execute("BEGIN IMMEDIATE")
    model_id = card["id"]
    target, nickname = check_owner(db, model_id, username, new=revision is None, owner=owner)
    if revision is None:
        db.execute("INSERT OR IGNORE INTO model_owners VALUES (?, ?)", (model_id, target))
    elif owner is not None:
        changed = db.execute("""UPDATE model_owners SET username = ?
                                WHERE model_id = ? AND username IS NOT ?""", (target, model_id, target))
        if changed.rowcount:
            # Invalidate open editors for sibling versions, including those in the recycle bin.
            db.execute("""UPDATE models SET revision = lower(hex(randomblob(16))), updated = CURRENT_TIMESTAMP
                          WHERE substr(model_key, 1, instr(model_key, '@') - 1) = ? AND model_key <> ?""",
                       (model_id, key_of(card)))
    return dict(card, applications=[nickname])


def key_of(card):
    return f"{card['id']}@{card['version']}"


def encode(card):
    return json.dumps(card, ensure_ascii=False, allow_nan=False)


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS models (
                model_key TEXT PRIMARY KEY,
                description TEXT NOT NULL,
                revision TEXT NOT NULL,
                updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Add lifecycle flags to existing catalogs without rewriting their rows.
        columns = {col[1] for col in db.execute("PRAGMA table_info(models)")}
        for flag in ("disabled", "deleted"):
            if flag not in columns:
                db.execute(f"ALTER TABLE models ADD COLUMN {flag} INTEGER NOT NULL DEFAULT 0")
        db.execute("""
            CREATE TABLE IF NOT EXISTS model_runs (
                id INTEGER PRIMARY KEY,
                model_key TEXT NOT NULL,
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                record TEXT NOT NULL
            )
        """)
        # Preserve historical IDs after cleaning even the newest run in a legacy database.
        db.execute("CREATE TABLE IF NOT EXISTS removed_runs (id INTEGER PRIMARY KEY, high_water INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO removed_runs VALUES (1,0)")
        db.execute("""CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, ok INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS runs_by_model ON model_runs(model_key, id)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS evaluations (
                id INTEGER PRIMARY KEY,
                model_id TEXT NOT NULL,
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                source TEXT NOT NULL,
                report TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS run_files (
                run_id INTEGER NOT NULL REFERENCES model_runs(id),
                side TEXT NOT NULL,
                field TEXT NOT NULL,
                name TEXT NOT NULL,
                media TEXT NOT NULL,
                content BLOB NOT NULL,
                PRIMARY KEY (run_id, side, field)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS python_models (
                model_key TEXT PRIMARY KEY REFERENCES models(model_key),
                source BLOB NOT NULL,
                metadata TEXT NOT NULL
            )
        """)
        # Import older installations that kept ZIP files beside SQLite.
        for key, source, meta in db.execute(
                "SELECT model_key,source,metadata FROM python_models WHERE typeof(source)='text'").fetchall():
            metadata = json.loads(meta)
            if metadata.get("package"):
                content = (path.parent / "packages" / Path(source).name).read_bytes()
                if hashlib.sha256(content).hexdigest() != metadata["source_sha256"]:
                    raise ValueError(f"{key} 的原程序包校验失败，已取消迁移。")
                db.execute("UPDATE python_models SET source=? WHERE model_key=?", (content, key))


def read_all(path):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        owners = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'model_owners'").fetchone():
            owners = {key: dict(username=user, nickname=name or OTHER_APP) for key, user, name in db.execute(
                "SELECT model_id, username, nickname FROM model_owners LEFT JOIN accounts USING(username)")}
        rows = db.execute("SELECT * FROM models ORDER BY rowid")
        result = []
        for row in rows:
            entry = dict(row)
            entry.pop("model_key")
            entry["card"] = upgrade_card(json.loads(entry.pop("description")))
            owner = owners.get(entry["card"]["id"])
            if owner:
                entry["owner"] = owner
                entry["card"]["applications"] = [owner["nickname"]]
            # CLI may open a pre-upgrade catalog before server startup.
            entry["disabled"] = bool(entry.get("disabled"))
            entry["deleted"] = bool(entry.get("deleted"))
            result.append(entry)
        return result


def revision_of(path, key):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT revision, deleted FROM models WHERE model_key = ?", (key,)).fetchone()
        if row and row[1]:
            raise Conflict("该版本已在回收站，请先恢复或换用新版本号。")
        return row[0] if row else None


def change_state(path, key, revision, action):
    changes = {
        "disable": ("disabled = 1", "disabled = 0 AND deleted = 0"),
        "enable": ("disabled = 0", "disabled = 1 AND deleted = 0"),
        "delete": ("deleted = 1", "deleted = 0"),
        "restore": ("deleted = 0", "deleted = 1"),
    }
    change, condition = changes[action]
    with closing(sqlite3.connect(path)) as db, db:
        cursor = db.execute(f"""
            UPDATE models SET {change}, revision = ?, updated = CURRENT_TIMESTAMP
            WHERE model_key = ? AND revision = ? AND {condition}
        """, (uuid4().hex, key, revision))
        if not cursor.rowcount:
            raise Conflict("版本状态已变化，请刷新目录后重试。")


def require_active(path, key):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT disabled, deleted FROM models WHERE model_key = ?", (key,)).fetchone()
        if not row or row[1]:
            raise Conflict("该版本已删除，请先从回收站恢复。")
        if row[0]:
            raise Conflict("该版本已停用，请先启用。")


def write_card(db, card, revision):
    key = key_of(card)
    if revision is None:
        cursor = db.execute("""
            INSERT INTO models(model_key, description, revision) VALUES (?, ?, ?)
            ON CONFLICT(model_key) DO NOTHING
        """, (key, encode(card), uuid4().hex))
        if not cursor.rowcount:
            raise Conflict("该标识和版本已存在，请更换版本号。")
    else:
        cursor = db.execute("""
            UPDATE models SET description = ?, revision = ?, updated = CURRENT_TIMESTAMP
            WHERE model_key = ? AND revision = ? AND deleted = 0
        """, (encode(card), uuid4().hex, key, revision))
        if not cursor.rowcount:
            raise Conflict("该版本已被修改或移除，请刷新目录后重试。")


def insert(path, card, *, username=None, owner=None):
    with closing(sqlite3.connect(path)) as db, db:
        if username:
            card = claim(db, card, username, owner, None)
        write_card(db, card, None)


def change(path, key, revision, card, *, username=None, owner=None):
    # Match the last read revision in the write itself, including after a delete/recreate.
    with closing(sqlite3.connect(path)) as db, db:
        if card is not None:
            if username:
                card = claim(db, card, username, owner, revision)
            return write_card(db, card, revision)
        cursor = db.execute("""
            DELETE FROM models WHERE model_key = ? AND revision = ? AND deleted = 0
            AND NOT EXISTS (SELECT 1 FROM python_models WHERE model_key = ?)
            AND NOT EXISTS (SELECT 1 FROM model_runs WHERE model_key = ?)
        """, (key, revision, key, key))
        if not cursor.rowcount:
            raise Conflict("该版本已被修改或移除，请刷新目录后重试。")


def read_scripts(path):
    """Read contracts only. Fetch the package on demand, never the entire library."""
    with closing(sqlite3.connect(path)) as db:
        return [upgrade_card(json.loads(card)) | json.loads(meta)
                for card, meta in db.execute("""
                    SELECT description, metadata FROM models JOIN python_models USING(model_key)
                """)]


def read_source(path, key):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT source FROM python_models WHERE model_key=?", (key,)).fetchone()
    if not row:
        raise ValueError("缺少算法文件记录。")
    return row[0]


def publish(path, card, revision, source, metadata, report, files=None, *, username=None, owner=None):
    key = key_of(card)
    with closing(sqlite3.connect(path)) as db, db:
        if username:
            card = claim(db, card, username, owner, revision)
        write_card(db, card, revision)
        try:
            db.execute("INSERT INTO python_models VALUES (?, ?, ?)", (key, source, encode(metadata)))
        except sqlite3.IntegrityError as exc:
            raise Conflict("已绑定的算法不能覆盖，请新建版本。") from exc
        if report is not None:
            return write_run(db, key, metadata["sample"]["data"], report, files, username, "入库验证")


def log_activity(db, actor, action, target="", ok=True):
    db.execute("INSERT INTO activity(actor,action,target,ok) VALUES(?,?,?,?)", (actor, action, target, ok))


def save_run(path, key, data, report, files=None, *, actor=None, action="运行"):
    with closing(sqlite3.connect(path)) as db, db:
        return write_run(db, key, data, report, files, actor, action)


def write_run(db, key, data, report, files, actor=None, action="运行"):
    # Each catalog run has one step. Store its output only once.
    step = report["steps"][0]
    record = dict(source=report["source"], data=data, status=report["status"],
                  elapsed_ms=step["elapsed_ms"], output=report["output"], error=step["error"],
                  matches_expected=report.get("matches_expected"))
    if report.get("reuse"):
        record["reuse"] = report["reuse"]
    attachments = []
    if files:
        for (side, field), item in files.attachments.items():
            if side == "output" and report["status"] != "ok":
                continue
            attachments.append(dict(side=side, field=field, name=item["name"],
                                    media=item["media"], size=len(item["content"])))
        record["files"] = attachments
    if actor:
        record["actor"] = actor
    cursor = db.execute("""INSERT INTO model_runs(id,model_key,record)
        SELECT max(high_water,coalesce((SELECT max(id) FROM model_runs),0))+1,?,?
        FROM removed_runs WHERE id=1""", (key, encode(record)))
    if actor:
        log_activity(db, actor, action, f"{key}  #{cursor.lastrowid}",
                     record["status"] == "ok" and record["matches_expected"] is not False)
    for item in attachments:
        content = files.attachments[item["side"], item["field"]]["content"]
        db.execute("INSERT INTO run_files VALUES (?, ?, ?, ?, ?, ?)",
                   (cursor.lastrowid, item["side"], item["field"], item["name"], item["media"], content))
    created, = db.execute("SELECT created FROM model_runs WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(id=cursor.lastrowid, created=created, **record)


def save_evaluation(path, model_id, report):
    with closing(sqlite3.connect(path)) as db, db:
        cursor = db.execute("INSERT INTO evaluations(model_id, source, report) VALUES (?, ?, ?)",
                            (model_id, report["dataset"]["source"], encode(report)))
        created, = db.execute("SELECT created FROM evaluations WHERE id=?", (cursor.lastrowid,)).fetchone()
        return dict(id=cursor.lastrowid, created=created, **report)


def evaluations(path, model_id):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            "SELECT id, created, source FROM evaluations WHERE model_id=? ORDER BY id DESC", (model_id,))]


def read_evaluation(path, model_id, report_id):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT created, report FROM evaluations WHERE model_id=? AND id=?",
                         (model_id, report_id)).fetchone()
        if row:
            return dict(id=report_id, created=row[0], **json.loads(row[1]))


def read_file(path, key, run_id, side, field):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("""
            SELECT name, media, content FROM run_files JOIN model_runs ON run_files.run_id = model_runs.id
            WHERE model_key = ? AND run_id = ? AND side = ? AND field = ?
        """, (key, run_id, side, field)).fetchone()
        if row:
            return dict(name=row[0], media=row[1], content=row[2])


def read_run(path, key, run_id):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT record FROM model_runs WHERE model_key = ? AND id = ?",
                         (key, run_id)).fetchone()
        return json.loads(row[0]) if row else None


def read_runs(path, key, before=None, limit=20):
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute("""
            SELECT id, created, record FROM model_runs
            WHERE model_key = ? AND (? IS NULL OR id < ?)
            ORDER BY id DESC LIMIT ?
        """, (key, before, before, limit))
        return [dict(id=run_id, created=created, **json.loads(raw))
                for run_id, created, raw in rows]
