"""创意画布工程文件读写（.jycanvas，schema_version=1）。

目录结构（每个工程一个目录）：
    <base>/<工程名>/project.jycanvas      主文件（UTF-8 JSON）
    <base>/<工程名>/project.autosave.jycanvas
    <base>/<工程名>/project.bak1..bak5   保存前自动轮转的备份
    <base>/<工程名>/assets/            原图、蒙版、缩略图等（相对路径引用）
    <base>/<工程名>/cache/             节点输出缓存
    <base>/<工程名>/exports/           导出结果
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .model import Asset, Graph, GraphError, validate_graph

PROJECT_FILENAME = "project.jycanvas"
PROJECT_EXT = ".jycanvas"
AUTOSAVE_FILENAME = "project.autosave.jycanvas"
BACKUP_PREFIX = "project.bak"
MAX_BACKUPS = 5
SUBDIRS = ("assets", "cache", "exports")

_ILLEGAL_NAME = re.compile(r'[\\/:*?"<>|\r\n\t]+')


class ProjectError(Exception):
    """工程文件读写或路径校验失败。"""


def sanitize_name(name: str) -> str:
    """把用户输入的工程名规范成安全的目录名；为空或只剩非法字符时抛 ProjectError。"""
    cleaned = _ILLEGAL_NAME.sub("_", str(name or "").strip()).strip(". ")
    if not cleaned or cleaned in (".", "..") or not cleaned.strip("_"):
        raise ProjectError("工程名不能为空，且不能只包含非法字符")
    return cleaned[:80]


def project_dir(base_dir: str | Path, name: str) -> Path:
    """返回工程目录（不创建）。"""
    base = Path(base_dir).expanduser().resolve()
    return base / sanitize_name(name)


def project_file(project_dir: str | Path) -> Path:
    return Path(project_dir) / PROJECT_FILENAME


def ensure_project_dirs(project_dir: str | Path) -> Path:
    d = Path(project_dir)
    d.mkdir(parents=True, exist_ok=True)
    for sub in SUBDIRS:
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _rotate_backups(target: Path, max_backups: int = MAX_BACKUPS) -> None:
    """保存前轮转：bak(n-1)→bak(n) … bak1→bak2，当前文件→bak1。"""
    if not target.exists():
        return
    for i in range(max_backups, 1, -1):
        src = target.with_name(f"{BACKUP_PREFIX}{i - 1}")
        dst = target.with_name(f"{BACKUP_PREFIX}{i}")
        if src.exists():
            os.replace(src, dst)
    shutil.copy2(target, target.with_name(f"{BACKUP_PREFIX}1"))


def save_project(graph: Graph, project_dir: str | Path, *, backup: bool = True) -> Path:
    """把工程写入 project.jycanvas（原子写 + 自动轮转备份）。"""
    try:
        validate_graph(graph)
    except GraphError as exc:
        raise ProjectError(str(exc)) from exc
    d = ensure_project_dirs(project_dir)
    target = d / PROJECT_FILENAME
    graph.touch()
    text = json.dumps(graph.to_dict(), ensure_ascii=False, indent=2)
    if backup:
        _rotate_backups(target)
    _atomic_write_text(target, text)
    return target


def load_project(project_dir: str | Path) -> Graph:
    """读取 project.jycanvas；文件缺失、JSON 损坏或版本不支持时抛 ProjectError。"""
    path = Path(project_dir) / PROJECT_FILENAME
    if not path.exists():
        raise ProjectError(f"工程文件不存在：{path}")
    return _load_graph_file(path)


def _load_graph_file(path: Path) -> Graph:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProjectError(f"读取工程文件失败：{exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProjectError(f"工程文件不是合法 JSON（第 {exc.lineno} 行）：{exc.msg}") from exc
    try:
        graph = Graph.from_dict(data)
        validate_graph(graph)
    except GraphError as exc:
        raise ProjectError(str(exc)) from exc
    return graph


def new_project(base_dir: str | Path, name: str, app_version: str = "") -> tuple[Graph, Path]:
    """在 base_dir 下创建新工程目录并写入空工程。返回 (graph, project_dir)。"""
    from .model import new_graph

    d = ensure_project_dirs(project_dir(base_dir, name))
    graph = new_graph(app_version=app_version)
    save_project(graph, d, backup=False)
    return graph, d


# ---------------- 自动保存 ----------------
def save_autosave(graph: Graph, project_dir: str | Path) -> Path:
    try:
        validate_graph(graph)
    except GraphError as exc:
        raise ProjectError(str(exc)) from exc
    d = ensure_project_dirs(project_dir)
    target = d / AUTOSAVE_FILENAME
    graph.touch()
    _atomic_write_text(target, json.dumps(graph.to_dict(), ensure_ascii=False, indent=2))
    return target


def load_autosave(project_dir: str | Path) -> Graph:
    path = Path(project_dir) / AUTOSAVE_FILENAME
    if not path.exists():
        raise ProjectError(f"自动保存文件不存在：{path}")
    return _load_graph_file(path)


def autosave_info(project_dir: str | Path) -> dict[str, Any] | None:
    """返回自动保存时间/是否比主文件新；没有 autosave 时返回 None。"""
    d = Path(project_dir)
    auto = d / AUTOSAVE_FILENAME
    if not auto.exists():
        return None
    main = d / PROJECT_FILENAME
    auto_m = auto.stat().st_mtime
    main_m = main.stat().st_mtime if main.exists() else 0.0
    return {
        "path": str(auto),
        "mtime": auto_m,
        "newer_than_main": auto_m > main_m,
        "saved_at": datetime.fromtimestamp(auto_m).astimezone().isoformat(timespec="seconds"),
    }


# ---------------- 资源路径与导入 ----------------
def resolve_asset(project_dir: str | Path, asset: Asset) -> Path:
    """把 Asset.rel_path 解析为工程目录内的绝对路径；试图越界时抛 ProjectError。"""
    rel = str(asset.rel_path or "").replace("\\", "/").strip()
    if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ProjectError(f"资源路径必须是工程内的相对路径：{asset.rel_path!r}")
    parts = [p for p in rel.split("/") if p]
    if any(p == ".." for p in parts):
        raise ProjectError(f"资源路径不允许包含 ..：{asset.rel_path!r}")
    root = Path(project_dir).expanduser().resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ProjectError(f"资源路径越出工程目录：{asset.rel_path!r}") from exc
    return target


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _image_size(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(path) as im:
            return int(im.width), int(im.height)
    except Exception:  # noqa: BLE001 - 非图片或读取失败时尺寸留 0
        return 0, 0


def import_asset(
    graph: Graph,
    project_dir: str | Path,
    src_file: str | Path,
    *,
    kind: str = "image",
    subdir: str = "assets",
    prefix: str = "",
) -> Asset:
    """复制外部文件到工程 assets/ 并登记为 Asset（记录 sha256 与图片尺寸）。"""
    src = Path(src_file)
    if not src.exists():
        raise ProjectError(f"要导入的文件不存在：{src}")
    d = ensure_project_dirs(project_dir)
    stem = _ILLEGAL_NAME.sub("_", src.stem)[:40] or "file"
    suffix = src.suffix.lower() or ".bin"
    name = f"{datetime.now():%Y%m%d-%H%M%S}_{prefix}{stem}_{uuid.uuid4().hex[:6]}{suffix}"
    rel_path = f"{subdir}/{name}"
    dst = resolve_asset(project_dir, Asset(id="tmp", rel_path=rel_path))
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    w, h = _image_size(dst) if kind == "image" else (0, 0)
    asset = Asset(
        id=graph.next_id("a", {a.id for a in graph.assets}),
        rel_path=rel_path,
        sha256=sha256_file(dst),
        w=w,
        h=h,
        kind=kind,
    )
    graph.assets.append(asset)
    graph.touch()
    return asset


def list_projects(base_dir: str | Path, limit: int = 8) -> list[dict[str, Any]]:
    """列出 base_dir 下所有含 project.jycanvas 的工程，按修改时间倒序。"""
    base = Path(base_dir)
    if not base.exists():
        return []
    rows: list[dict[str, Any]] = []
    for child in base.iterdir():
        if not child.is_dir():
            continue
        pf = child / PROJECT_FILENAME
        if pf.exists():
            rows.append({"name": child.name, "dir": str(child), "mtime": pf.stat().st_mtime})
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return rows[:limit]


def format_mtime(mtime: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))
