from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog

from app.engines import model_manager
from app.runtime.ffmpeg import probe_video
from app.ui.main_window import MainWindow

# 去水印端到端冒烟需要真实 LaMa 权重（按需下载，不随仓库分发）；模型未下载时跳过，避免误触发下载弹窗。
pytestmark = pytest.mark.skipif(
    not model_manager.is_ready("lama"),
    reason="LaMa 去水印模型尚未按需下载（约 197 MB），跳过依赖真实权重的 GUI 冒烟用例",
)


def _drag_rect(window: MainWindow, rect: tuple[float, float, float, float]) -> None:
    canvas = window.canvas
    ox, oy, scale = canvas._view_transform()
    x, y, w, h = rect
    p1 = QPoint(int(ox + x * scale), int(oy + y * scale))
    p2 = QPoint(int(ox + (x + w) * scale), int(oy + (y + h) * scale))
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
    QTest.mouseMove(canvas, p2, 15)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p2)


def test_gui_image_preview_and_export(qtbot, tmp_path: Path, sample_image) -> None:
    src, (rx, ry, rw, rh) = sample_image
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    window.load_path(str(src))
    assert window.mode == "image"
    assert window.image_rgb is not None

    _drag_rect(window, (rx, ry, rw, rh))
    qtbot.waitUntil(lambda: window.canvas.has_annotations(), timeout=2000)
    assert window.preview_btn.isEnabled()

    qtbot.mouseClick(window.preview_btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not window._busy and window._worker is None, timeout=60000)
    assert window.preview_rgb is not None
    assert window.preview_rgb.shape == window.image_rgb.shape
    assert window.export_btn.isEnabled()

    out = tmp_path / "gui_clean.png"
    original_dialog = QFileDialog.getSaveFileName
    try:
        QFileDialog.getSaveFileName = staticmethod(lambda *args, **kwargs: (str(out), "PNG 图片 (*.png)"))
        qtbot.mouseClick(window.export_btn, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(lambda: not window._busy and window._worker is None, timeout=60000)
    finally:
        QFileDialog.getSaveFileName = original_dialog
    assert out.exists() and out.stat().st_size > 1000


def test_gui_video_preview_and_export(qtbot, tmp_path: Path, sample_video) -> None:
    src, (rx, ry, rw, rh) = sample_video
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    window.load_path(str(src))
    assert window.mode == "video"
    assert window.video_info is not None
    assert window.time_slider.value() == 0

    _drag_rect(window, (rx, ry, rw, rh))
    qtbot.waitUntil(lambda: window.canvas.has_annotations(), timeout=2000)
    assert window.canvas.get_regions()

    qtbot.mouseClick(window.preview_btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not window._busy and window._worker is None, timeout=60000)
    assert window.preview_rgb is not None

    out = tmp_path / "gui_clean.mp4"
    original_dialog = QFileDialog.getSaveFileName
    try:
        QFileDialog.getSaveFileName = staticmethod(lambda *args, **kwargs: (str(out), "MP4 视频 (*.mp4)"))
        qtbot.mouseClick(window.export_btn, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(lambda: not window._busy and window._worker is None, timeout=90000)
    finally:
        QFileDialog.getSaveFileName = original_dialog
    assert out.exists() and out.stat().st_size > 1000
    info = probe_video(out)
    assert info.width == 256 and info.height == 144
    assert info.has_audio