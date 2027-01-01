"""长视频断点续跑：分片计划、检查点读写与恢复校验（纯逻辑，不依赖 ffmpeg/Qt）。

检查点放在输出目录下的隐藏目录 `.<输出名>.jingying-chunks/checkpoint.json`，
同一目录存放已完成的视频分片，成功后整体删除。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

CHECKPOINT_VERSION = 1
CHECKPOINT_NAME = "checkpoint.json"


def chunk_plan(total_units: int, chunk_units: int) -> list[tuple[int, int]]:
    """把 [0, total_units) 切成左闭右开区间；total_units<=0 时返回空列表。"""
    total = int(total_units)
    size = max(1, int(chunk_units))
    if total <= 0:
        return []
    return [(start, min(total, start + size)) for start in range(0, total, size)]


def file_fingerprint(path: str | os.PathLike[str]) -> dict[str, Any]:
    p = Path(path).resolve()
    st = p.stat()
    return {"path": str(p), "size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}


def params_hash(params: dict[str, Any]) -> str:
    """对影响输出的参数做稳定哈希（忽略键顺序）。"""
    raw = json.dumps(params, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def checkpoint_dir(output_path: str | os.PathLike[str]) -> Path:
    out = Path(output_path)
    return out.parent / f".{out.stem}.jingying-chunks"


def checkpoint_file(output_path: str | os.PathLike[str]) -> Path:
    return checkpoint_dir(output_path) / CHECKPOINT_NAME


def chunk_file(output_path: str | os.PathLike[str], index: int, suffix: str = ".mp4") -> Path:
    return checkpoint_dir(output_path) / f"chunk_{int(index):05d}{suffix or '.mp4'}"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def new_checkpoint(
    task_type: str,
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    params: dict[str, Any],
    *,
    total_units: int,
    chunk_units: int,
    extra: dict[str, Any] | None = None,
    suffix: str = ".mp4",
    save: bool = True,
) -> dict[str, Any]:
    """创建检查点并落盘。chunk_units 为每片帧数或时间单位，由调用方定义。"""
    out = Path(output_path)
    plan = chunk_plan(total_units, chunk_units)
    now = _now()
    cp: dict[str, Any] = {
        "version": CHECKPOINT_VERSION,
        "task_type": str(task_type),
        "input": file_fingerprint(input_path),
        "output": str(out),
        "params_hash": params_hash(params),
        "params": params,
        "total_units": int(total_units),
        "chunk_units": max(1, int(chunk_units)),
        "suffix": suffix or ".mp4",
        "chunks": [
            {
                "index": i,
                "start": start,
                "end": end,
                "file": f"chunk_{i:05d}{suffix or '.mp4'}",
                "status": "pending",
                "size": 0,
                "error": "",
            }
            for i, (start, end) in enumerate(plan)
        ],
        "extra": dict(extra or {}),
        "created_at": now,
        "updated_at": now,
    }
    if save:
        save_checkpoint(cp)
    return cp


def save_checkpoint(cp: dict[str, Any]) -> Path:
    out = Path(cp["output"])
    cp["updated_at"] = _now()
    cdir = checkpoint_dir(out)
    cdir.mkdir(parents=True, exist_ok=True)
    target = cdir / CHECKPOINT_NAME
    tmp = cdir / (CHECKPOINT_NAME + ".tmp")
    tmp.write_text(json.dumps(cp, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


def load_checkpoint(path_or_output: str | os.PathLike[str]) -> dict[str, Any] | None:
    """从 checkpoint.json 或输出文件路径加载；损坏/版本不符返回 None。"""
    p = Path(path_or_output)
    if p.is_dir():
        p = p / CHECKPOINT_NAME
    elif p.suffix.lower() != ".json":
        p = checkpoint_file(p)
    if not p.exists():
        return None
    try:
        cp = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(cp, dict) or cp.get("version") != CHECKPOINT_VERSION:
        return None
    if not isinstance(cp.get("chunks"), list) or "output" not in cp:
        return None
    return cp


def is_compatible(
    cp: dict[str, Any],
    input_path: str | os.PathLike[str],
    params: dict[str, Any],
) -> bool:
    """输入文件（路径/大小/修改时间）与参数都一致才允许续跑。"""
    try:
        fp = file_fingerprint(input_path)
    except OSError:
        return False
    old = cp.get("input") or {}
    return (
        str(old.get("path")) == fp["path"]
        and int(old.get("size", -1)) == fp["size"]
        and int(old.get("mtime_ns", -1)) == fp["mtime_ns"]
        and str(cp.get("params_hash", "")) == params_hash(params)
    )


def normalize_chunks(cp: dict[str, Any]) -> int:
    """核对已完成分片是否仍在且非空；失效的退回 pending，返回重置数量。"""
    cdir = checkpoint_dir(cp["output"])
    reset = 0
    for ch in cp.get("chunks", []):
        if ch.get("status") == "done":
            f = cdir / str(ch.get("file", ""))
            ok = f.exists() and f.stat().st_size > 0 and (
                int(ch.get("size", 0)) <= 0 or f.stat().st_size == int(ch.get("size", 0))
            )
            if not ok:
                ch["status"] = "pending"
                ch["size"] = 0
                reset += 1
    return reset


def next_pending(cp: dict[str, Any]) -> dict[str, Any] | None:
    """返回下一个未完成分片（pending / failed）；全部完成返回 None。"""
    for ch in cp.get("chunks", []):
        if ch.get("status") != "done":
            return ch
    return None


def mark_chunk_done(cp: dict[str, Any], index: int, *, size: int | None = None) -> None:
    for ch in cp["chunks"]:
        if int(ch["index"]) == int(index):
            cdir = checkpoint_dir(cp["output"])
            f = cdir / str(ch["file"])
            ch["status"] = "done"
            ch["size"] = int(size if size is not None else (f.stat().st_size if f.exists() else 0))
            ch["error"] = ""
            cp["updated_at"] = _now()
            return
    raise KeyError(f"未知分片索引：{index}")


def mark_chunk_failed(cp: dict[str, Any], index: int, error: str = "") -> None:
    for ch in cp["chunks"]:
        if int(ch["index"]) == int(index):
            ch["status"] = "failed"
            ch["error"] = str(error)[:500]
            cp["updated_at"] = _now()
            return
    raise KeyError(f"未知分片索引：{index}")


def progress(cp: dict[str, Any]) -> tuple[int, int]:
    chunks = cp.get("chunks", [])
    done = sum(1 for ch in chunks if ch.get("status") == "done")
    return done, len(chunks)


def concat_list_text(cp: dict[str, Any]) -> str:
    """生成 ffmpeg concat demuxer 列表；单引号按 ffmpeg 规则转义。"""
    cdir = checkpoint_dir(cp["output"]).resolve()
    lines = []
    for ch in sorted(cp.get("chunks", []), key=lambda c: int(c["index"])):
        if ch.get("status") != "done":
            continue
        p = str(cdir / str(ch["file"])).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{p}'")
    return "\n".join(lines) + ("\n" if lines else "")


def cleanup_checkpoint(output_path: str | os.PathLike[str]) -> None:
    """删除分片目录与检查点（成功后或用户选择清理时调用）。"""
    cdir = checkpoint_dir(output_path)
    shutil.rmtree(cdir, ignore_errors=True)


__all__ = [
    "CHECKPOINT_VERSION",
    "chunk_plan",
    "file_fingerprint",
    "params_hash",
    "checkpoint_dir",
    "checkpoint_file",
    "chunk_file",
    "new_checkpoint",
    "save_checkpoint",
    "load_checkpoint",
    "is_compatible",
    "normalize_chunks",
    "next_pending",
    "mark_chunk_done",
    "mark_chunk_failed",
    "progress",
    "concat_list_text",
    "cleanup_checkpoint",
]