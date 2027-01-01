"""创意画布缓存（v0.12 M4）：内容寻址缓存键 + 文件缓存 + LRU 上限清理。"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

# 需要/允许进入缓存的节点类型（输入/蒙版直通/导出为廉价操作，不缓存）
CACHEABLE_TYPES = {"inpaint_lama", "upscale", "outfit", "face_restore", "text2img"}

DEFAULT_LIMIT_MB = 2048
INDEX_FILENAME = "index.json"

_TRANSIENT_KEYS = {"error", "_progress"}


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def clean_params(params: dict[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (params or {}).items() if k not in _TRANSIENT_KEYS and not str(k).startswith("_")}


def compute_cache_key(
    node_type: str,
    params: dict[str, Any] | None,
    upstream_keys: dict[str, str] | None = None,
    weight_sig: str = "",
) -> str:
    payload = {
        "v": 1,
        "type": node_type,
        "params": clean_params(params),
        "upstream": dict(sorted((upstream_keys or {}).items())),
        "weight": weight_sig,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


class CacheStore:
    def __init__(self, cache_dir: str | os.PathLike[str], limit_mb: int | float = DEFAULT_LIMIT_MB) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.limit_bytes = max(0, int(float(limit_mb) * 1024 * 1024))
        self.index_path = self.cache_dir / INDEX_FILENAME
        self._index: dict[str, dict[str, Any]] = self._load_index()

    # ---- 索引 ----
    def _load_index(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:  # noqa: BLE001
            pass
        return {}

    def _save_index(self) -> None:
        try:
            tmp = self.index_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._index, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.index_path)
        except Exception:  # noqa: BLE001
            pass

    # ---- 存取 ----
    def path_for(self, key: str) -> Path:
        return self.cache_dir / f"{key[:16]}.png"

    def get(self, key: str) -> Path | None:
        p = self.path_for(key)
        if not p.is_file() or p.stat().st_size <= 0:
            return None
        try:
            os.utime(p, None)  # 刷新 LRU 访问时间
        except OSError:
            pass
        return p

    def put(self, key: str, image, *, node_type: str = "", meta: dict[str, Any] | None = None) -> Path:
        """保存 RGB/RGBA uint8 数组为 PNG（cache/<前16位>.png），并写索引与清理。"""
        import numpy as np
        from PIL import Image

        arr = np.asarray(image)
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        if arr.ndim == 2:
            im = Image.fromarray(arr, mode="L")
        elif arr.shape[2] >= 4:
            im = Image.fromarray(arr[:, :, :4], mode="RGBA")
        else:
            im = Image.fromarray(arr[:, :, :3], mode="RGB")
        dst = self.path_for(key)
        tmp = dst.with_name(dst.stem + ".tmp.png")
        im.save(tmp, format="PNG")
        os.replace(tmp, dst)
        entry: dict[str, Any] = {
            "key": key,
            "file": dst.name,
            "node_type": node_type,
            "bytes": dst.stat().st_size,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        if meta:
            entry["meta"] = meta
        self._index[key] = entry
        self._save_index()
        self.prune()
        return dst

    def files(self) -> list[Path]:
        return [p for p in self.cache_dir.glob("*.png") if p.is_file()]

    def total_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.files())

    def prune(self, limit_bytes: int | None = None) -> list[str]:
        """按 mtime 从旧到新淘汰，直到总大小不超过上限；返回被删除的缓存键列表。"""
        limit = self.limit_bytes if limit_bytes is None else max(0, int(limit_bytes))
        files = sorted(self.files(), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        removed: list[str] = []
        for p in files:
            if total <= limit:
                break
            size = p.stat().st_size
            try:
                p.unlink()
            except OSError:
                continue
            total -= size
            removed.append(p.stem)
            for k in list(self._index):
                if k[:16] == p.stem:
                    self._index.pop(k, None)
        if removed:
            self._save_index()
        return removed

    def clear(self) -> int:
        count = 0
        for p in self.files():
            try:
                p.unlink()
                count += 1
            except OSError:
                pass
        self._index.clear()
        self._save_index()
        return count

    def info(self) -> dict[str, Any]:
        files = self.files()
        return {"files": len(files), "bytes": sum(p.stat().st_size for p in files), "limit_bytes": self.limit_bytes}
