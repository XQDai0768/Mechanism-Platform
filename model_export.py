"""Version exports contain only the selected package and its public description."""

from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import shutil
from tempfile import SpooledTemporaryFile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
from zlib import error as CompressionError

import model_store
import python_model

MANIFEST = "mechanism-model.json"
FORMAT = "mechanism-model/1"
MAX_DESCRIPTION = 1024 * 1024


def package_for(database, card):
    """Return the original ZIP path, or build a small standalone ZIP in memory."""
    buffer = BytesIO()
    scripts = model_store.read_scripts(database, model_store.key_of(card))
    if not scripts:
        raise ValueError("缺少算法文件记录。")
    _, source = scripts[0]
    if python_model.digest(source) != card["source_sha256"]:
        raise ValueError("算法文件校验失败，请检查原文件。")
    if isinstance(source, Path):
        return source
    with ZipFile(buffer, "w") as package:
        package.writestr("main.py", source)
    buffer.seek(0)
    return buffer


def description(card):
    return json.dumps({"format": FORMAT, "card": card}, ensure_ascii=False,
                      allow_nan=False, indent=2).encode("utf-8")


def read_description(archive):
    # Read the one data file without extracting or executing the uploaded code.
    try:
        with ZipFile(archive) as package:
            item = package.getinfo(MANIFEST)
            if item.file_size > MAX_DESCRIPTION:
                raise ValueError("包内模型说明超过 1 MiB。")
            doc = json.loads(package.read(item))
    except KeyError as exc:
        raise ValueError("包内没有模型说明，普通 ZIP 可直接手动填表。") from exc
    except (BadZipFile, CompressionError, RuntimeError, UnicodeError, json.JSONDecodeError, EOFError) as exc:
        raise ValueError("无法读取包内模型说明，请检查 ZIP 和 JSON 格式。") from exc
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or not isinstance(doc.get("card"), dict):
        raise ValueError("无法识别包内的模型说明格式。")
    return doc["card"]


def export_zip(source, card):
    """Keep the upload layout, replacing a prior export's manifest on re-export."""
    info = description(card)
    if len(info) > MAX_DESCRIPTION:
        raise ValueError("模型说明超过 1 MiB，请缩小样例或单独下载模型包。")
    result = SpooledTemporaryFile(max_size=4 * 1024 * 1024)
    try:
        with ZipFile(source) as original, ZipFile(result, "w", ZIP_DEFLATED) as target:
            size = len(info)
            for item in original.infolist():
                name = str(PurePosixPath(item.filename.replace("\\", "/")))
                if name.casefold().startswith(MANIFEST + "/"):
                    raise ValueError(f"包内目录与 {MANIFEST} 同名，请分别下载模型包和说明。")
                if name.casefold() == MANIFEST:
                    # Never silently overwrite an unrelated file with the reserved name.
                    read_description(source)
                    continue
                size += item.file_size
                with original.open(item) as src, target.open(item.filename, "w") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
            target.writestr(MANIFEST, info)
            if size > python_model.MAX_EXPANDED or len(target.infolist()) > python_model.MAX_ENTRIES:
                raise ValueError("加入说明后超过解压限制，请分别下载模型包和说明。")
        if result.tell() > python_model.MAX_UPLOAD:
            raise ValueError("完整包超过 256 MiB，请分别下载模型包和说明。")
        result.seek(0)
        return result
    except Exception:
        result.close()
        raise
