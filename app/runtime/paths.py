"""应用数据与模型目录解析（源码运行与 PyInstaller 冻结版共用）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ORG = "JingYing"
APP = "JingYingWorkbench"
SETTINGS_KEY_MODEL_DIR = "modelDir"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def local_appdata_dir() -> Path:
    """Windows 下为 %LOCALAPPDATA%；其它系统回退到 ~/.local/share。"""
    override = os.environ.get("JINGYING_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "JingYing"
    return Path.home() / ".local" / "share" / "JingYing"


def default_models_dir() -> Path:
    """冻结版默认把模型放在用户目录，避免升级/重装安装目录时动到模型。"""
    if is_frozen():
        return local_appdata_dir() / "models"
    return PROJECT_ROOT / "models"


def _saved_model_dir() -> str:
    try:
        from PySide6.QtCore import QSettings

        return str(QSettings(ORG, APP).value(SETTINGS_KEY_MODEL_DIR, "") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def models_dir() -> Path:
    """模型根目录：环境变量 > 设置页保存的目录 > 默认目录。"""
    env = os.environ.get("JINGYING_MODEL_DIR", "").strip()
    if env:
        return Path(env)
    saved = _saved_model_dir()
    if saved:
        return Path(saved)
    return default_models_dir()


def set_saved_model_dir(path: str | os.PathLike[str] | None) -> None:
    try:
        from PySide6.QtCore import QSettings

        s = QSettings(ORG, APP)
        if path:
            s.setValue(SETTINGS_KEY_MODEL_DIR, str(path))
        else:
            s.remove(SETTINGS_KEY_MODEL_DIR)
        s.sync()
    except Exception:  # noqa: BLE001
        pass


def updates_dir() -> Path:
    return local_appdata_dir() / "updates"


def backups_dir() -> Path:
    return local_appdata_dir() / "backups"