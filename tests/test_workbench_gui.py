from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog

from app.engines.outfit import model_ready
from app.runtime.ffmpeg import probe_video
from app.ui.main_window import MainWindow


def _wait_idle(qtbot, page, timeout=60000) -> None:
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=timeout)


def test_workbench_navigation(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    assert window.nav_buttons and len(window.nav_buttons) == 6
    assert window.pages.count() == 6
    titles = ["去水印", "快速高清", "格式转换", "分离音视频", "AI 换装", "文稿净化"]
    for i, btn in enumerate(window.nav_buttons):
        qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
        assert window.pages.currentIndex() == i
        assert window.windowTitle() == f"净影 · {titles[i]}"
    assert window.watermark_page is window.pages.widget(0)
    assert window.hd_page is window.pages.widget(1)
    assert window.convert_page is window.pages.widget(2)
    assert window.av_page is window.pages.widget(3)
    assert window.outfit_page is window.pages.widget(4)
    assert window.doc_page is window.pages.widget(5)
    window.close()


def test_gui_convert_and_hd(qtbot, tmp_path: Path, sample_image) -> None:
    src, _ = sample_image
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    # 格式转换：JPG
    cp = window.convert_page
    window.nav_buttons[2].click()
    cp.load_path(str(src))
    assert cp.convert_btn.isEnabled()
    out_jpg = tmp_path / "gui_conv.jpg"
    orig = QFileDialog.getSaveFileName
    try:
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out_jpg), "JPG (*.jpg)"))
        cp.format_combo.setCurrentIndex(cp.format_combo.findData(".jpg"))
        qtbot.mouseClick(cp.convert_btn, Qt.MouseButton.LeftButton)
        _wait_idle(qtbot, cp)
    finally:
        QFileDialog.getSaveFileName = orig
    assert out_jpg.exists() and out_jpg.stat().st_size > 1000
    with Image.open(out_jpg) as im:
        assert im.format == "JPEG"

    # 快速高清：自定义 2.0 倍率（验证不会被默认短边 1080 覆盖）
    hp = window.hd_page
    window.nav_buttons[1].click()
    hp.load_path(str(src))
    idx = hp.target_combo.findData("scale")
    hp.target_combo.setCurrentIndex(idx)
    hp.scale_spin.setValue(2.0)
    assert "960" in hp.predict_label.text() and "540" in hp.predict_label.text()
    out_png = tmp_path / "gui_hd.jpg"
    try:
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out_png), "JPG (*.jpg)"))
        qtbot.mouseClick(hp.hd_btn, Qt.MouseButton.LeftButton)
        _wait_idle(qtbot, hp)
    finally:
        QFileDialog.getSaveFileName = orig
    assert out_png.exists()
    with Image.open(out_png) as im:
        assert im.size == (960, 540)
        assert im.format == "JPEG"
    window.close()


def test_gui_split_and_doc_page(qtbot, tmp_path: Path, sample_video) -> None:
    src, _ = sample_video
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    ap = window.av_page
    window.nav_buttons[3].click()
    ap.load_path(str(src))
    out_dir = tmp_path / "split_out"
    out_dir.mkdir()
    ap.dir_edit.setText(str(out_dir))
    qtbot.mouseClick(ap.run_btn, Qt.MouseButton.LeftButton)
    _wait_idle(qtbot, ap, timeout=60000)
    videos = list(out_dir.glob("*_无声.mp4"))
    audios = list(out_dir.glob("*_音频.*"))
    assert len(videos) == 1 and len(audios) == 1
    assert probe_video(videos[0]).has_audio is False

    dp = window.doc_page
    window.nav_buttons[5].click()
    md = tmp_path / "input.md"
    md.write_text("# 标题(测试)\n\n这是正文,含**格式**。\n本文由AI生成\n（AI生成）\n✨ 装饰\n", encoding="utf-8")
    dp.load_path(str(md))
    qtbot.mouseClick(dp.preview_btn, Qt.MouseButton.LeftButton)
    assert dp.tabs.currentIndex() == 1
    preview = dp.output_edit.toPlainText()
    assert "标题（测试）" in preview
    assert "AI生成" not in preview and "✨" not in preview and "**" not in preview

    out_txt = tmp_path / "gui_doc_out.txt"
    orig = QFileDialog.getSaveFileName
    try:
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out_txt), "纯文本 (*.txt)"))
        dp.format_combo.setCurrentIndex(dp.format_combo.findData("txt"))
        qtbot.mouseClick(dp.export_btn, Qt.MouseButton.LeftButton)
    finally:
        QFileDialog.getSaveFileName = orig
    assert out_txt.exists()
    saved = out_txt.read_text(encoding="utf-8-sig")
    assert "标题（测试）" in saved and "AI生成" not in saved
    window.close()


def test_gui_outfit_gate(qtbot, tmp_path: Path) -> None:
    img = tmp_path / "ai_like.png"
    Image.new("RGB", (320, 480), (230, 230, 235)).save(img)
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    op = window.outfit_page
    window.nav_buttons[4].click()
    op.load_path(str(img))
    assert op.ai_gate_check.isChecked() is False
    assert op.preview_btn.isEnabled() is False
    assert op.preview_btn.isEnabled() is False

    # 未勾选 AI 图确认时，即使有蒙版与描述也不能生成
    op.canvas.mask[100:300, 80:240] = 255
    op.canvas.content_changed.emit()
    qtbot.wait(20)
    op.prompt_edit.setPlainText("黑色连衣裙")
    qtbot.wait(20)
    assert op.canvas.has_annotations()
    assert op.preview_btn.isEnabled() is False
    op.ai_gate_check.setChecked(True)
    qtbot.wait(20)
    if model_ready():
        assert op.preview_btn.isEnabled() is True
        assert op.export_btn.isEnabled() is True
    else:
        assert op.preview_btn.isEnabled() is False
    window.close()