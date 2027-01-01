"""冻结版/源码版统一文件日志与原生致命异常记录。

日志放在用户数据目录，避免写入只读安装目录；PyInstaller 窗口模式下
``sys.stdout/stderr`` 可能为 None，因此同时补齐 Python 层输出和 faulthandler。
"""

from __future__ import annotations

import faulthandler
import logging
import platform
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.runtime.paths import is_frozen, local_appdata_dir

_CONFIGURED = False
_FAULT_HANDLE = None
_STD_STREAM_HANDLES: list = []


def _install_excepthooks() -> None:
    log = logging.getLogger("jingying.uncaught")
    previous_excepthook = sys.excepthook

    def excepthook(exc_type, exc_value, exc_traceback) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            previous_excepthook(exc_type, exc_value, exc_traceback)
            return
        log.error("主线程未捕获异常", exc_info=(exc_type, exc_value, exc_traceback))
        previous_excepthook(exc_type, exc_value, exc_traceback)

    def thread_excepthook(args) -> None:
        log.error(
            "线程未捕获异常：thread=%s",
            getattr(args.thread, "name", "unknown"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook


def setup_logging() -> Path:
    """初始化根日志、标准输出重定向和 faulthandler；重复调用时只返回日志目录。"""
    global _CONFIGURED, _FAULT_HANDLE

    log_dir = local_appdata_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    if _CONFIGURED:
        return log_dir

    log_path = log_dir / "jingying.log"
    handler = RotatingFileHandler(
        log_path,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    # 窗口模式下 PyInstaller 可能把标准流设为 None；补齐后第三方库 print 不会直接丢异常。
    for name, filename in (("stdout", "stdout.log"), ("stderr", "stderr.log")):
        if getattr(sys, name, None) is None:
            handle = open(log_dir / filename, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
            setattr(sys, name, handle)
            _STD_STREAM_HANDLES.append(handle)

    _FAULT_HANDLE = open(log_dir / "fault.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    faulthandler.enable(file=_FAULT_HANDLE, all_threads=True)
    _install_excepthooks()

    try:
        from app import __version__
    except Exception:  # noqa: BLE001
        __version__ = "unknown"

    logging.getLogger("jingying.startup").info(
        "净影工作台启动 version=%s frozen=%s python=%s os=%s executable=%s",
        __version__,
        is_frozen(),
        platform.python_version(),
        platform.platform(),
        sys.executable,
    )

    _CONFIGURED = True
    return log_dir
