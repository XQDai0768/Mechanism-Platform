"""Translate declared attachments to per-run paths. No binary data enters Runner."""

import csv
import json
from io import BytesIO, StringIO
from pathlib import Path

from python_model import unsafe_part

MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
TYPES = ("image", "file")


def image_type(content):
    from PIL import Image

    try:
        with Image.open(BytesIO(content), formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > 25_000_000 or getattr(image, "is_animated", False):
                raise ValueError("请使用不超过 2500 万像素的静态图片。")
            image.load()
            return Image.MIME[image.format]
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("图片无法解码，请上传完整的 PNG、JPEG 或 WebP 图片。") from exc


FORMATS = {
    "image": {"PNG": (".png",), "JPEG": (".jpg", ".jpeg"), "WEBP": (".webp",)},
    "file": {"PDF": (".pdf",), "CSV": (".csv",), "TXT": (".txt",), "JSON": (".json",)},
}
MEDIA = {"PDF": "application/pdf", "CSV": "text/csv", "TXT": "text/plain", "JSON": "application/json"}


def check_format(field, name, content):
    kind, fmt = field["type"], field.get("format")
    if fmt and fmt not in FORMATS[kind]:
        raise ValueError(f"{field['name']} 的文件格式无效")
    if fmt and Path(name).suffix.lower() not in FORMATS[kind][fmt]:
        raise ValueError(f"{field['name']} 需要 {fmt} 格式文件")
    if kind == "image":
        media = image_type(content)
        if fmt and media != "image/" + fmt.lower():
            raise ValueError(f"{name} 的图片内容不是 {fmt}")
        return media
    if not fmt:  # Existing unrestricted file fields.
        return "application/octet-stream"
    try:
        if fmt == "PDF":
            if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
                raise ValueError
        else:
            text = content.decode("utf-8-sig")
            if "\x00" in text or not text.strip():
                raise ValueError
            if fmt == "JSON":
                json.loads(text, parse_constant=lambda x: int(x))
            if fmt == "CSV":
                rows = (row for row in csv.reader(StringIO(text, newline=""), strict=True) if row)
                width = len(next(rows, []))
                if not width or any(len(row) != width for row in rows):
                    raise ValueError
    except (ValueError, csv.Error, RecursionError) as exc:
        hint = {"CSV": "请使用 UTF-8 编码、逗号分隔且各行列数一致的 CSV",
                "TXT": "请使用 UTF-8 编码的文本", "JSON": "请使用有效的 UTF-8 JSON",
                "PDF": "请检查 PDF 文件头和结束标记"}[fmt]
        raise ValueError(f"{name} 内容不符合 {fmt} 格式，{hint}。") from exc
    return MEDIA[fmt]


def lookup(data, name):
    for part in name.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def local_file(root, relative, directory):
    parts = relative.split("/")
    if (len(parts) < 2 or parts[0] != directory
            or any("\\" in p or unsafe_part(p) for p in parts)):
        raise ValueError(f"文件路径须位于 {directory}/ 内。")
    path = root.joinpath(*parts)
    if not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
        raise ValueError(f"文件不存在或为链接 · {relative}")
    if path.stat().st_size > MAX_FILE:
        raise ValueError(f"文件超过 16 MiB · {relative}")
    return path


class RunFiles:
    """One fresh attachment set for each validation, sample or manual run."""

    def __init__(self, card):
        self.inputs = {f["name"]: f for f in card["inputs"] if f["type"] in TYPES}
        self.outputs = {f["name"]: f for f in card["outputs"] if f["type"] in TYPES}
        self.sample = card.get("sample", {}).get("data", {})
        self.attachments = {}

    def add(self, side, field, name, content):
        if not content or len(content) > MAX_FILE:
            raise ValueError(f"{field} 需要非空文件，最大 16 MiB。")
        total = sum(len(v["content"]) for (s, _), v in self.attachments.items() if s == side)
        if total + len(content) > MAX_TOTAL:
            raise ValueError("单次输入或输出文件合计不能超过 32 MiB。")
        spec = (self.inputs if side == "input" else self.outputs)[field]
        media = check_format(spec, name, content)
        self.attachments[side, field] = dict(name=name, media=media, content=content)

    def upload(self, data, field, name, content):
        if field not in self.inputs or unsafe_part(field):
            raise ValueError(f"未声明的文件字段 {field}")
        if not name or len(name) > 150 or "/" in name or "\\" in name or unsafe_part(name):
            raise ValueError("文件名无效，请选择本地文件。")
        target = data
        parts = field.split(".")
        for part in parts[:-1]:
            target = target.setdefault(part, {})
            if not isinstance(target, dict):
                raise ValueError(f"{field} 的上层字段应为对象。")
        if parts[-1] in target:
            raise ValueError(f"重复输入 {field}")
        self.add("input", field, name, content)
        target[parts[-1]] = f"inputs/{field}/{name}"

    def check_paths(self, data):
        for field in self.inputs:
            value = lookup(data, field)
            if value is not None and ("input", field) not in self.attachments:
                if not isinstance(value, str) or value != lookup(self.sample, field) or not value.startswith("samples/"):
                    raise ValueError(f"{field} 请选择本地文件或使用包内 samples/ 样例。")

    def prepare(self, root, data):
        self.check_paths(data)
        if self.outputs:
            (root / "outputs").mkdir(exist_ok=True)
        for field in self.inputs:
            value = lookup(data, field)
            if value is None:
                continue
            uploaded = self.attachments.get(("input", field))
            if uploaded:
                path = root / value
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(uploaded["content"])
            else:
                path = local_file(root, value, "samples")
                self.add("input", field, path.name, path.read_bytes())

    def collect(self, root, output):
        for field in self.outputs:
            value = lookup(output, field)
            if value is None:
                continue
            if not isinstance(value, str):
                raise ValueError(f"{field} 应返回 outputs/ 下的相对路径。")
            path = local_file(root, value, "outputs")
            self.add("output", field, path.name, path.read_bytes())
