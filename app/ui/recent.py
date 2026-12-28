"""最近打开文件记录（QSettings 持久化，最多 8 条）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

from app.ui.prefs import ORG, APP

KEY = "recentFiles"
MAX_RECENT = 8


def _settings() -> QSettings:
    return QSettings(ORG, APP)


def recent_files() -> list[str]:
    raw = _settings().value(KEY, [])
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw] if raw else []
    out: list[str] = []
    for item in raw:
        text = str(item).strip()
        if text:
            out.append(text)
    return out[:MAX_RECENT]


def add_recent(path: str) -> list[str]:
    p = str(Path(path).resolve())
    items = [x for x in recent_files() if x != p]
    items.insert(0, p)
    items = items[:MAX_RECENT]
    _settings().setValue(KEY, items)
    _settings().sync()
    return items


def clear_recent() -> None:
    _settings().remove(KEY)
    _settings().sync()


__all__ = ["MAX_RECENT", "recent_files", "add_recent", "clear_recent"]