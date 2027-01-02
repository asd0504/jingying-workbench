"""工作台各功能页共用组件与任务基类。"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.engines.common import CancelledError
from app.ui.worker import Worker


def header_block(title: str, desc: str) -> tuple[QWidget, QVBoxLayout]:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(4, 2, 4, 6)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("pageTitle")
    d = QLabel(desc)
    d.setObjectName("pageDesc")
    d.setWordWrap(True)
    lay.addWidget(t)
    lay.addWidget(d)
    return box, lay


class MainCard(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 14, 14, 12)
        self.body.setSpacing(10)


class SideCard(QFrame):
    def __init__(self, parent=None, width: int | None = 330) -> None:
        super().__init__(parent)
        self.setObjectName("sideCard")
        # width=None 表示自适应宽度（用于整页可滚动布局，避免窄窗口固定宽度裁切）
        if width is not None:
            self.setFixedWidth(width)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 16, 16, 14)
        self.body.setSpacing(9)
        self.body.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)


def section_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("sectionTitle")
    return lbl


def path_label() -> QLabel:
    lbl = QLabel("未选择文件")
    lbl.setObjectName("infoLabel")
    lbl.setWordWrap(True)
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lbl


class BaseTaskPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._busy = False
        self._worker: Worker | None = None
        self._cancel_event: threading.Event | None = None
        self._pending_success = None

    def make_status_area(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.status_label = QLabel("")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(34)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._on_cancel)
        row.addWidget(self.status_label, 1)
        row.addWidget(self.cancel_btn, 0, Qt.AlignmentFlag.AlignTop)
        return row

    def make_progress_bar(self) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setVisible(False)
        return bar

    def controls_for_busy(self) -> list:
        return []

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for w in self.controls_for_busy():
            if w is not None:
                w.setEnabled(not busy)
        if hasattr(self, "progress_bar"):
            self.progress_bar.setVisible(busy)
            if busy:
                self.progress_bar.setRange(0, 0)
                self.progress_bar.setValue(0)
        if hasattr(self, "cancel_btn"):
            self.cancel_btn.setVisible(busy)
            if busy:
                self.cancel_btn.setEnabled(True)
        self.refresh_actions()

    def refresh_actions(self) -> None:
        pass

    def _set_status(self, text: str) -> None:
        if hasattr(self, "status_label"):
            self.status_label.setText(text)

    def start_job(self, job, on_success) -> None:
        """job(progress, cancel_event)：progress(done, total, msg)。"""
        self._cancel_event = threading.Event()
        self._pending_success = on_success
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setValue(0)
        self._set_busy(True)
        self._set_status("正在准备…")
        worker = Worker(lambda progress: job(progress, self._cancel_event), self)
        self._worker = worker
        worker.progress.connect(self._on_worker_progress)
        worker.succeeded.connect(self._on_worker_succeeded)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def start_stream_job(self, job, on_success, on_chunk) -> None:
        """流式任务：job(progress, cancel_event, emit_chunk)，分块经 chunk 信号回到主线程。"""
        self._cancel_event = threading.Event()
        self._pending_success = on_success
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setValue(0)
        self._set_busy(True)
        self._set_status("正在准备…")
        worker = Worker(lambda progress, emit: job(progress, self._cancel_event, emit), self, wants_chunk=True)
        self._worker = worker
        worker.progress.connect(self._on_worker_progress)
        worker.chunk.connect(on_chunk)
        worker.succeeded.connect(self._on_worker_succeeded)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def _on_worker_progress(self, done: int, total: int, msg: str) -> None:
        if total > 0:
            pct = max(0, min(100, int(done * 100 / total)))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
            if msg:
                self._set_status(msg)
            else:
                self._set_status(f"处理中：{pct}%")
        else:
            self.progress_bar.setRange(0, 0)
            if msg:
                self._set_status(msg)

    def _on_worker_succeeded(self, result) -> None:
        self._set_busy(False)
        if self._pending_success is not None:
            try:
                self._pending_success(result)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "结果展示失败", str(exc))
                self._set_status(f"结果展示失败：{exc}")
        self._pending_success = None

    def _on_worker_failed(self, message: str) -> None:
        self._set_busy(False)
        self._pending_success = None
        if message == "已取消":
            self._set_status("已取消，未修改任何原文件。")
        else:
            self._set_status(f"处理失败：{message}")
            QMessageBox.warning(self, "处理失败", message)

    def _on_worker_finished(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_cancel(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self._set_status("正在取消…")
            if hasattr(self, "cancel_btn"):
                self.cancel_btn.setEnabled(False)

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            if not self._worker.wait(6000):
                self._worker.terminate()
                self._worker.wait(1000)


def guess_initial_dir(pictures: bool = False) -> Path:
    return Path.home() / ("Pictures" if pictures else "Downloads")


def open_in_explorer(path: str | os.PathLike[str]) -> None:
    """在系统文件管理器中定位文件，或打开已有文件夹。"""
    p = Path(path)
    if sys.platform.startswith("win"):
        if p.is_file():
            subprocess.Popen(["explorer", "/select,", str(p)])
        else:
            p.mkdir(parents=True, exist_ok=True)
            os.startfile(str(p))  # type: ignore[attr-defined]
        return
    target = p if p.is_file() else p.parent if not p.exists() else p
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


def wrap_progress(progress):
    """把引擎的 progress(pct, msg) 适配为 Worker 的 (pct, 100, msg)。"""

    def cb(pct: int, msg: str = "") -> None:
        progress(int(pct), 100, str(msg or ""))

    return cb