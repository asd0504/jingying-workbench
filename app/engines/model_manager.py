"""模型状态检查与按需下载（供设置页与 CLI/测试使用）。"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from app.engines import outfit
from app.engines.common import CancelledError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_DIR = PROJECT_ROOT / "models"


def models_dir() -> Path:
    return Path(os.environ.get("JINGYING_MODEL_DIR", str(DEFAULT_MODEL_DIR)))


def lama_path() -> Path:
    env = os.environ.get("JINGYING_LAMA_PATH")
    if env:
        return Path(env)
    return models_dir() / "lama.pt"


def sd15_dir() -> Path:
    return outfit.model_dir()


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def lama_status(deep: bool = False) -> dict:
    from scripts.download_models import MODELS

    spec = MODELS["lama"]
    path = lama_path()
    info = {
        "key": "lama",
        "name": "LaMa 去水印模型",
        "path": str(path),
        "size": spec["size"],
        "ok": False,
        "state": "missing",
        "detail": "",
    }
    if not path.exists():
        info["detail"] = "模型文件缺失"
        return info
    actual = path.stat().st_size
    if actual != spec["size"]:
        info["state"] = "corrupt"
        info["detail"] = f"文件大小不符（{actual} / {spec['size']} 字节）"
        return info
    if deep:
        if _sha256(path) != spec["sha256"]:
            info["state"] = "corrupt"
            info["detail"] = "SHA256 校验失败，文件可能损坏，建议重新下载"
            return info
        info["detail"] = "SHA256 校验通过"
    else:
        info["detail"] = "文件大小校验通过（点击「校验 / 修复」做完整 SHA256）"
    info["ok"] = True
    info["state"] = "ok"
    return info


def sd15_status(deep: bool = False) -> dict:
    from scripts.download_models import SD15_INPAINT_FILES

    root = sd15_dir()
    total_size = sum(s for _, s, _ in SD15_INPAINT_FILES)
    missing: list[str] = []
    corrupt: list[str] = []
    for rel, size, sha in SD15_INPAINT_FILES:
        p = root / rel
        if not p.exists():
            missing.append(rel)
            continue
        if p.stat().st_size != size:
            corrupt.append(rel)
            continue
        if deep and _sha256(p) != sha:
            corrupt.append(rel)
    info = {
        "key": "sd15-inpaint",
        "name": "SD1.5 Inpainting（AI 换装）",
        "path": str(root),
        "size": total_size,
        "ok": False,
        "state": "missing",
        "missing": missing + corrupt,
        "detail": "",
    }
    if missing or corrupt:
        info["state"] = "missing" if missing else "corrupt"
        parts = []
        if missing:
            parts.append(f"缺失 {len(missing)} 个文件")
        if corrupt:
            parts.append(f"{len(corrupt)} 个文件大小/校验不符")
        info["detail"] = "；".join(parts)
        return info
    info["ok"] = True
    info["state"] = "ok"
    info["detail"] = "SHA256 全部校验通过" if deep else "13 个模型文件大小校验通过（点击「校验 / 修复」做完整 SHA256）"
    return info


def model_status_all(deep: bool = False) -> list[dict]:
    return [lama_status(deep=deep), sd15_status(deep=deep)]


def format_gb(num_bytes: int | float) -> str:
    if num_bytes >= 1024**3:
        return f"{num_bytes / 1024**3:.2f} GB"
    return f"{num_bytes / 1024**2:.1f} MB"


def download_model(
    key: str,
    *,
    force: bool = False,
    progress_cb=None,
    cancel_event: threading.Event | None = None,
) -> None:
    """下载并校验指定模型；已校验通过的文件会跳过，缺失或损坏项自动补齐。"""
    from scripts.download_models import MODELS, SD15_INPAINT_FILES, _download_one, sd15_urls

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")

    try:
        check_cancel()
        if key == "lama":
            spec = MODELS["lama"]
            dest = lama_path()
            dest.parent.mkdir(parents=True, exist_ok=True)

            def on_progress(done: int, total: int) -> None:
                if progress_cb:
                    pct = int(done * 100 / max(1, total))
                    progress_cb(pct, 100, f"LaMa {done / 1024**2:.1f} / {total / 1024**2:.1f} MB（{pct}%）")

            if progress_cb:
                progress_cb(0, 100, "正在校验 LaMa 模型…")
            ok = _download_one(
                dest, spec["size"], spec["sha256"], spec["urls"],
                force=force, check_only=False, progress_cb=on_progress, cancel_event=cancel_event,
            )
            if not ok:
                raise RuntimeError("LaMa 模型下载或校验失败，请检查网络后重试。")
            if progress_cb:
                progress_cb(100, 100, "LaMa 模型已就绪")
            return

        if key == "sd15-inpaint":
            root = sd15_dir()
            root.mkdir(parents=True, exist_ok=True)
            total_all = sum(s for _, s, _ in SD15_INPAINT_FILES)
            offset = 0
            if progress_cb:
                progress_cb(0, 100, "正在校验 SD1.5 换装模型…")
            for rel, size, sha in SD15_INPAINT_FILES:
                check_cancel()
                dest = root / rel

                def on_progress(done: int, total: int, _offset=offset, _size=size, _rel=rel) -> None:
                    frac = min(1.0, max(0.0, done / max(1, total)))
                    agg = _offset + frac * _size
                    if progress_cb:
                        pct = int(agg * 100 / max(1, total_all))
                        progress_cb(pct, 100, f"SD1.5 · {_rel}（总进度 {pct}%）")

                ok = _download_one(
                    dest, size, sha, sd15_urls(rel),
                    force=force, check_only=False, progress_cb=on_progress, cancel_event=cancel_event,
                )
                if not ok:
                    raise RuntimeError(f"SD1.5 换装模型下载失败：{rel}，请检查网络后重试。")
                offset += size
            if progress_cb:
                progress_cb(100, 100, "SD1.5 换装模型已就绪")
            return

        raise ValueError(f"未知模型：{key}")
    except RuntimeError as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消") from exc
        raise