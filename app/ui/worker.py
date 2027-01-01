"""后台任务线程，供各功能页复用。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from app.engines.common import CancelledError


class Worker(QThread):
    progress = Signal(int, int, str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:  # noqa: D401
        try:
            result = self._fn(lambda done, total, msg="": self.progress.emit(int(done), int(total), str(msg)))
            self.succeeded.emit(result)
        except Exception as exc:  # noqa: BLE001 - 由主线程统一展示
            message = str(exc) or exc.__class__.__name__
            if isinstance(exc, CancelledError) or message == "已取消":
                message = "已取消"
            self.failed.emit(message)