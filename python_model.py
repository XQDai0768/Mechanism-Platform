"""Run a trusted Python package in a fresh directory. No security sandbox."""

import contextlib
import hashlib
from io import BytesIO
import inspect
import json
import os
from pathlib import Path, PureWindowsPath
import runpy
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

TIMEOUT = 10
MAX_UPLOAD = 256 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_ENTRIES = 2048


def digest(source):
    if isinstance(source, bytes):
        return hashlib.sha256(source).hexdigest()
    if isinstance(source, str):  # Legacy single-file versions in SQLite.
        return hashlib.sha256(source.encode("utf-8")).hexdigest()
    checksum = hashlib.sha256()
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            checksum.update(chunk)
    return checksum.hexdigest()


def unsafe_part(part):
    if not part or part.endswith((".", " ")) or any(c in part for c in '<>:"|?*\x00'):
        return True
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def unpack(archive, folder):
    """Only create ordinary files in a new, private directory."""
    if isinstance(archive, bytes):
        archive = BytesIO(archive)
    try:
        with ZipFile(archive) as package:
            entries = package.infolist()
            if len(entries) > MAX_ENTRIES or sum(f.file_size for f in entries) > MAX_EXPANDED:
                raise ValueError("模型包解压后不能超过 512 MiB 或 2048 个条目。")
            seen = set()
            for item in entries:
                name = item.orig_filename.replace("\\", "/").removesuffix("/")
                parts = [part for part in name.split("/") if part != "."]
                if any(unsafe_part(part) for part in parts):
                    raise ValueError("ZIP 内含无效路径，请使用包内相对路径。")
                if item.flag_bits & 1 or stat.S_ISLNK(item.external_attr >> 16):
                    raise ValueError("模型包不能包含加密文件或符号链接。")
                identity = "/".join(parts).casefold()
                if identity in seen:
                    raise ValueError(f"模型包内路径重复 · {name}")
                seen.add(identity)
                if item.is_dir():
                    continue
                target = folder.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with package.open(item) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
    except BadZipFile as exc:
        raise ValueError("请检查 ZIP 文件是否完整。") from exc

    if (folder / "main.py").is_file():
        return folder
    roots = [p for p in folder.iterdir() if (p / "main.py").is_file()]
    if len(roots) != 1:
        raise ValueError("请将 main.py 放在 ZIP 根目录，或放在唯一的一层项目文件夹中。")
    return roots[0]


def worker_env():
    return {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in os.environ}


def calculate(source, data, parameters, files=None):
    # Only the worker imports the algorithm. No user-supplied path is used.
    with TemporaryDirectory() as folder:
        root = Path(folder)
        if isinstance(source, str):
            (root / "main.py").write_text(source, encoding="utf-8", newline="")
        else:
            root = unpack(source, root)
        if files:
            files.prepare(root, data)
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve())],
                input=json.dumps([data, parameters], allow_nan=False), encoding="utf-8",
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=root, env=worker_env(),
                timeout=TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            raise ValueError(f"算法运行超过 {TIMEOUT} 秒，已停止。") from None
        if result.returncode or not result.stdout:
            raise ValueError(f"算法进程意外退出，退出码 {result.returncode}")
        response = json.loads(result.stdout)
        if "error" in response:
            raise ValueError(response["error"])
        if files:
            files.collect(root, response["output"])
        return response["output"]


def worker():
    # -I excludes the project directory. Load the same JSON contract as Runner.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from core.types import copy_object
    sys.path.pop(0)
    # Allow imports of sibling modules and packages inside the model.
    sys.path.insert(0, str(Path.cwd()))

    data, parameters = json.load(sys.stdin)
    with contextlib.redirect_stdout(sys.stderr):
        module = runpy.run_path("main.py")
        evaluate = module.get("evaluate")
        if not inspect.isfunction(evaluate) or inspect.iscoroutinefunction(evaluate):
            raise ValueError("请定义同步函数 evaluate(data, parameters)")
        try:
            inspect.signature(evaluate).bind(data, parameters)
        except TypeError:
            raise ValueError("入口函数需要接收两个位置参数 evaluate(data, parameters)") from None
        output = evaluate(data, parameters)
        if not isinstance(output, dict):
            raise ValueError("evaluate 必须返回 JSON 对象（dict）")
        return copy_object(output)


if __name__ == "__main__":
    try:
        response = {"output": worker()}
    except (Exception, SystemExit) as exc:
        response = {"error": f"{type(exc).__name__}: {exc}"[:1000]}
    print(json.dumps(response, allow_nan=False))
