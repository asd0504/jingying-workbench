"""轻量用户偏好（启动早期可用，不依赖重型引擎/界面模块）。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QSettings

ORG = "JingYing"
APP = "JingYingWorkbench"
SETTINGS_KEY_TEMP = "tempDir"


def apply_saved_temp_dir() -> str | None:
    """启动时应用用户保存过的临时目录（若存在且可创建）。"""
    saved = str(QSettings(ORG, APP).value(SETTINGS_KEY_TEMP, "") or "").strip()
    if not saved:
        return None
    try:
        p = Path(saved)
        p.mkdir(parents=True, exist_ok=True)
        os.environ["TMP"] = str(p)
        os.environ["TEMP"] = str(p)
        tempfile.tempdir = str(p)
        return str(p)
    except Exception:  # noqa: BLE001
        return None