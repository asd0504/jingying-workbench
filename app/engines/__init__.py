"""AI 修复引擎（延迟导入，避免导入 app.engines 任意子模块时加载 torch）。"""

from __future__ import annotations

__all__ = ["LamaEngine", "get_lama_engine", "find_lama_model"]


def __getattr__(name: str):
    if name in __all__:
        from . import lama

        return getattr(lama, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")