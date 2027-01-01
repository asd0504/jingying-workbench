"""模型状态检查、模型包选择与按需下载（不默认下载）。

模型目录：优先 JINGYING_MODEL_DIR 环境变量；其次设置页保存的目录（QSettings
modelDir）；冻结版默认 %LOCALAPPDATA%\\JingYing\\models，源码运行默认项目 models/。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from app.engines.common import CancelledError
from app.runtime import paths as runtime_paths

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_DIR = PROJECT_ROOT / "models"
SETTINGS_KEY_OUTFIT_MODEL = "outfitModel"


def models_dir() -> Path:
    return runtime_paths.models_dir()


def default_models_dir() -> Path:
    return runtime_paths.default_models_dir()


def lama_path() -> Path:
    env = os.environ.get("JINGYING_LAMA_PATH")
    if env:
        return Path(env)
    return models_dir() / "lama.pt"


def sd15_dir() -> Path:
    env = os.environ.get("JINGYING_SD15_DIR")
    if env:
        return Path(env)
    return models_dir() / "sd15-inpaint"


def model_path(key: str) -> Path:
    """模型文件（LaMa）或模型目录（diffusers 目录型模型）的完整路径。"""
    from scripts.download_models import model_info

    info = model_info(key)
    if info["layout"] == "file":
        if key == "lama":
            return lama_path()
        return models_dir() / info["filename"]
    if key == "sd15-inpaint":
        return sd15_dir()
    return models_dir() / info["dirname"]


def outfit_model_key() -> str:
    """当前选用的换装底座模型 key（默认 sd15-inpaint）。"""
    from scripts.download_models import OUTFIT_MODEL_KEYS

    env = os.environ.get("JINGYING_OUTFIT_MODEL", "").strip()
    if env:
        return env if env in OUTFIT_MODEL_KEYS else "sd15-inpaint"
    try:
        from PySide6.QtCore import QSettings
        from app.runtime.paths import APP, ORG

        saved = str(QSettings(ORG, APP).value(SETTINGS_KEY_OUTFIT_MODEL, "") or "").strip()
        if saved in OUTFIT_MODEL_KEYS:
            return saved
    except Exception:  # noqa: BLE001
        pass
    return "sd15-inpaint"


def set_outfit_model(key: str) -> str:
    """切换 AI 换装使用的底座模型；只记录选择，不自动下载模型。"""
    from scripts.download_models import OUTFIT_MODEL_KEYS

    if key not in OUTFIT_MODEL_KEYS:
        raise ValueError(f"该模型不能作为换装底座：{key}")
    try:
        from PySide6.QtCore import QSettings
        from app.runtime.paths import APP, ORG

        s = QSettings(ORG, APP)
        s.setValue(SETTINGS_KEY_OUTFIT_MODEL, key)
        s.sync()
    except Exception:  # noqa: BLE001
        pass
    return key


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def model_status(key: str, deep: bool = False) -> dict:
    """检查单个模型包状态：missing / corrupt / ok。"""
    from scripts.download_models import model_files, model_info

    info = model_info(key)
    files = model_files(key)
    total_size = sum(s for _, s, _ in files)
    root = model_path(key)
    base = {
        "key": key,
        "name": info["name"],
        "path": str(root),
        "size": total_size,
        "ok": False,
        "state": "missing",
        "detail": "",
        "missing": [],
        "optional": bool(info["optional"]),
        "category": info["category"],
        "min_tier": info["min_tier"],
        "file_count": len(files),
    }
    if info["layout"] == "file":
        # LaMa：单文件
        rel, size, sha = files[0]
        if not root.exists():
            base["detail"] = "模型文件缺失"
            base["missing"] = [rel]
            return base
        actual = root.stat().st_size
        if actual != size:
            base["state"] = "corrupt"
            base["detail"] = f"文件大小不符（{actual} / {size} 字节）"
            base["missing"] = [rel]
            return base
        if deep and sha:
            if _sha256(root) != sha:
                base["state"] = "corrupt"
                base["detail"] = "SHA256 校验失败，文件可能损坏，建议重新下载"
                base["missing"] = [rel]
                return base
            base["detail"] = "SHA256 校验通过"
        else:
            base["detail"] = "文件大小校验通过（点击「校验 / 修复」做完整 SHA256）"
        base["ok"] = True
        base["state"] = "ok"
        return base

    # 目录型模型
    missing: list[str] = []
    corrupt: list[str] = []
    for rel, size, sha in files:
        p = root / rel
        if not p.exists():
            missing.append(rel)
            continue
        if p.stat().st_size != size:
            corrupt.append(rel)
            continue
        if deep and sha and _sha256(p) != sha:
            corrupt.append(rel)
    base["missing"] = missing + corrupt
    if missing or corrupt:
        base["state"] = "missing" if missing else "corrupt"
        parts = []
        if missing:
            parts.append(f"缺失 {len(missing)} 个文件")
        if corrupt:
            parts.append(f"{len(corrupt)} 个文件大小/校验不符")
        base["detail"] = "；".join(parts)
        return base
    base["ok"] = True
    base["state"] = "ok"
    if deep:
        hashed = sum(1 for _, _, sha in files if sha)
        if hashed == len(files):
            base["detail"] = "SHA256 全部校验通过"
        elif hashed:
            base["detail"] = f"{len(files)} 个文件校验通过（含 {hashed} 个 SHA256 强校验）"
        else:
            base["detail"] = f"{len(files)} 个文件大小校验通过"
    else:
        base["detail"] = (
            f"{len(files)} 个模型文件大小校验通过（点击「校验 / 修复」做完整 SHA256）"
        )
    return base


def lama_status(deep: bool = False) -> dict:
    return model_status("lama", deep=deep)


def sd15_status(deep: bool = False) -> dict:
    return model_status("sd15-inpaint", deep=deep)


def model_status_all(deep: bool = False) -> list[dict]:
    from scripts.download_models import ALL_MODEL_KEYS

    return [model_status(k, deep=deep) for k in ALL_MODEL_KEYS]


def selected_model_key(feature: str) -> str:
    """读取某功能上次选用的模型 key（没有保存则返回推荐项）。"""
    from scripts.download_models import FEATURE_MODELS, recommend_model

    keys = FEATURE_MODELS.get(feature, [])
    if not keys:
        return ""
    try:
        from PySide6.QtCore import QSettings
        from app.runtime.paths import APP, ORG

        saved = str(QSettings(ORG, APP).value(f"selectedModel/{feature}", "") or "").strip()
        if saved in keys:
            return saved
    except Exception:  # noqa: BLE001
        pass
    return recommend_model(feature)


def set_selected_model(feature: str, key: str) -> str:
    from scripts.download_models import FEATURE_MODELS

    if key not in FEATURE_MODELS.get(feature, []):
        raise ValueError(f"模型 {key} 不属于功能 {feature}")
    try:
        from PySide6.QtCore import QSettings
        from app.runtime.paths import APP, ORG

        s = QSettings(ORG, APP)
        s.setValue(f"selectedModel/{feature}", key)
        s.sync()
    except Exception:  # noqa: BLE001
        pass
    return key


def _existing_ancestor(path: Path) -> Path:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def disk_free_bytes(path: Path | None = None) -> int:
    """返回模型目录所在磁盘的剩余空间（字节）；失败返回 -1。"""
    import shutil

    target = _existing_ancestor(Path(path) if path is not None else models_dir())
    try:
        return int(shutil.disk_usage(str(target)).free)
    except Exception:  # noqa: BLE001
        return -1


def model_download_need(key: str) -> int:
    """估算还需下载的字节数（已就绪文件不计入）。"""
    from scripts.download_models import model_files, model_info

    info = model_info(key)
    root = model_path(key)
    need = 0
    for rel, size, _sha in model_files(key):
        dest = root if info["layout"] == "file" else root / rel
        if not dest.exists() or dest.stat().st_size != size:
            part = dest.with_suffix(dest.suffix + ".part")
            have = part.stat().st_size if part.exists() and part.stat().st_size <= size else 0
            need += max(0, size - have)
    return need


def can_download_model(key: str) -> tuple[bool, int, int]:
    """返回 (空间是否足够, 所需字节, 剩余字节)。未知模型抛出 ValueError。"""
    need = model_download_need(key)
    free = disk_free_bytes(_existing_ancestor(model_path(key)))
    return (free < 0 or free >= need), need, free


def is_ready(key: str) -> bool:
    try:
        return bool(model_status(key, deep=False)["ok"])
    except Exception:  # noqa: BLE001
        return False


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
    """按需下载并校验指定模型；已通过校验的文件跳过，支持取消与 .part 续传。"""
    from scripts.download_models import (
        _download_one,
        model_files,
        model_info,
        urls_for_model,
    )

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")

    def report(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(max(0, min(100, int(pct))), 100, msg)

    try:
        check_cancel()
        info = model_info(key)  # 未知 key 抛 ValueError
        files = model_files(key)
        total_all = sum(s for _, s, _ in files)
        root = model_path(key)
        ok_space, need_bytes, free_bytes = can_download_model(key)
        if not ok_space:
            raise RuntimeError(
                f"磁盘剩余空间不足：还需 {format_gb(need_bytes)}，当前仅剩 {format_gb(free_bytes)}。"
                "请清理磁盘或更换模型目录后重试。"
            )
        from app.engines.model_security import audit_model, license_acknowledged

        sec_report = audit_model(key, deep=False)
        if not sec_report.get("safe"):
            raise RuntimeError("模型未通过安全审查，已阻止下载：" + str(sec_report.get("detail", "")))
        if not license_acknowledged(key):
            raise RuntimeError("尚未确认该模型的许可证与安全审查信息，请先在模型弹窗或设置页确认。")
        if info["layout"] == "file":
            root.parent.mkdir(parents=True, exist_ok=True)
        else:
            root.mkdir(parents=True, exist_ok=True)

        short = {
            "lama": "LaMa",
            "sd15-inpaint": "SD1.5",
            "lcm-lora-sdv1-5": "LCM-LoRA",
            "realisticvision-inpaint": "RealisticVision",
            "sdxl-inpaint": "SDXL",
            "sd15-base": "SD1.5 文生图",
            "wan21-t2v-1.3b": "Wan2.1 文生视频",
            "real-esrgan-x4plus": "Real-ESRGAN x4plus",
            "real-esrgan-x4v3": "Real-ESRGAN x4v3",
        }.get(key, info["name"])
        report(0, f"正在校验 {info['name']}…")
        offset = 0
        for rel, size, sha in files:
            check_cancel()
            dest = root / rel if info["layout"] == "dir" else root
            urls = urls_for_model(key, rel)

            def on_progress(done: int, total: int, _rel=rel, _offset=offset, _size=size) -> None:
                frac = min(1.0, max(0.0, done / max(1, total)))
                agg = _offset + frac * _size
                pct = int(agg * 100 / max(1, total_all))
                if progress_cb:
                    progress_cb(pct, 100, f"{short} · {_rel}（总进度 {pct}%）")

            ok = _download_one(
                dest,
                size,
                sha,
                urls,
                force=force,
                check_only=False,
                progress_cb=on_progress,
                cancel_event=cancel_event,
            )
            if not ok:
                raise RuntimeError(f"{info['name']} 下载或校验失败：{rel}，请检查网络后重试。")
            offset += size
        report(100, f"{info['name']} 已就绪")
        return
    except ValueError:
        raise
    except RuntimeError as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消") from exc
        raise