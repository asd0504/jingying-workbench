"""本地存储占用统计与安全清理（只清理应用自己的缓存/旧更新/旧备份，不碰用户原文件与模型权重）。"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from app.runtime import paths


def dir_size(path: str | Path) -> int:
    p = Path(path)
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    total = 0
    for q in p.rglob("*"):
        try:
            if q.is_file():
                total += q.stat().st_size
        except OSError:
            pass
    return total


def fmt_bytes(n: int | float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def storage_report() -> dict:
    """汇总应用数据目录、模型目录、更新暂存、备份与输出的占用。"""
    data = paths.local_appdata_dir()
    models = paths.models_dir()
    updates = paths.updates_dir()
    backups = paths.backups_dir()
    outputs = paths.PROJECT_ROOT / "outputs"
    parts = {
        "app_data": data,
        "models": models,
        "updates": updates,
        "backups": backups,
        "outputs": outputs,
    }
    sizes = {k: dir_size(v) for k, v in parts.items()}
    return {
        "paths": {k: str(v) for k, v in parts.items()},
        "sizes": sizes,
        "total_bytes": sum(sizes.values()),
    }


def storage_summary_text() -> str:
    rep = storage_report()
    lines = []
    labels = {
        "app_data": "应用数据", "models": "模型目录", "updates": "更新暂存",
        "backups": "旧备份", "outputs": "输出目录",
    }
    for k, label in labels.items():
        lines.append(f"{label}：{fmt_bytes(rep['sizes'].get(k, 0))}（{rep['paths'][k]}）")
    lines.append(f"合计：{fmt_bytes(rep['total_bytes'])}")
    return "\n".join(lines)


def _remove_path(p: Path) -> int:
    try:
        if p.is_dir():
            size = dir_size(p)
            shutil.rmtree(p, ignore_errors=False)
            return size
        if p.is_file():
            size = p.stat().st_size
            p.unlink()
            return size
    except OSError:
        return 0
    return 0


def cleanup_cache(
    *,
    include_updates: bool = True,
    include_backups: bool = True,
    include_partial: bool = True,
    older_than_days: int = 0,
) -> dict:
    """清理旧更新暂存、旧备份与模型目录里的 .part 残留分片。

    只处理应用目录（%LOCALAPPDATA%/JingYing 下的 updates、backups）和模型目录中的
    未完成下载分片；不删除任何已安装模型权重、不触碰用户 outputs 文件。
    """
    now = time.time()
    removed: list[str] = []
    freed = 0
    errors: list[str] = []
    cutoff = now - max(0, int(older_than_days)) * 86400

    def old_enough(p: Path) -> bool:
        try:
            return p.stat().st_mtime <= cutoff
        except OSError:
            return False

    if include_updates:
        for root in (paths.updates_dir(),):
            if root.exists():
                for child in root.iterdir():
                    if old_enough(child):
                        freed += _remove_path(child)
                        removed.append(str(child))
    if include_backups:
        root = paths.backups_dir()
        if root.exists():
            for child in root.iterdir():
                if old_enough(child):
                    freed += _remove_path(child)
                    removed.append(str(child))
    if include_partial:
        mroot = paths.models_dir()
        if mroot.exists():
            for part in mroot.rglob("*.part"):
                if old_enough(part):
                    freed += _remove_path(part)
                    removed.append(str(part))
    return {"removed": removed, "removed_count": len(removed), "freed_bytes": freed,
            "freed_text": fmt_bytes(freed), "errors": errors}


__all__ = ["cleanup_cache", "dir_size", "fmt_bytes", "storage_report", "storage_summary_text"]