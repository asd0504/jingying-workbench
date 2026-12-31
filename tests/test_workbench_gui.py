from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from app.engines.outfit import model_ready
from app.runtime.ffmpeg import probe_video
from app.ui.main_window import MainWindow
from app.ui.theme import DEFAULT_THEME, apply_theme


def _wait_idle(qtbot, page, timeout=60000) -> None:
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=timeout)


def test_workbench_navigation(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    assert window.nav_buttons and len(window.nav_buttons) == 16
    assert window.pages.count() == 16
    titles = ["去水印", "快速高清", "格式转换", "分离音视频", "AI 换装", "文稿净化", "批量处理", "小组联动", "视频生成", "文生图", "对话助手", "模型部署", "设置与模型", "API 与 MCP", "隐私打码", "创意画布"]
    # 懒加载：初始只实例化去水印页，其余为占位控件
    assert window.pages.widget(1) is not None and not hasattr(window.pages.widget(1), "on_page_shown")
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
    assert window.batch_page is window.pages.widget(6)
    assert window.group_page is window.pages.widget(7)
    assert window.video_page is window.pages.widget(8)
    assert window.text2img_page is window.pages.widget(9)
    assert window.chat_page is window.pages.widget(10)
    assert window.deploy_page is window.pages.widget(11)
    assert window.settings_page is window.pages.widget(12)
    assert window.api_page is window.pages.widget(13)
    assert window.privacy_page is window.pages.widget(14)
    assert window.canvas_page is window.pages.widget(15)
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


def test_gui_theme_switch_and_api_page(qtbot, tmp_path: Path, monkeypatch) -> None:
    import app.engines.api_settings as api_settings
    import app.ui.pages.api_page as api_page_mod

    cfg_file = tmp_path / "api.json"
    monkeypatch.setattr(api_settings, "config_path", lambda: cfg_file)
    saved_keys: dict[str, str] = {}
    monkeypatch.setattr(api_page_mod, "get_api_key", lambda: saved_keys.get("key", ""))
    monkeypatch.setattr(api_page_mod, "save_api_key", lambda key: (saved_keys.__setitem__("key", key), True)[1])
    monkeypatch.setattr(api_page_mod, "clear_api_key", lambda: (saved_keys.pop("key", None), True)[1])

    settings = QSettings("JingYing", "JingYingWorkbench")
    old_theme = str(settings.value("theme", DEFAULT_THEME) or DEFAULT_THEME)
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    try:
        # 六套主题可切换并写回设置
        assert window.theme_combo.count() == 6
        idx = window.theme_combo.findData("奶油杏")
        assert idx >= 0
        window.theme_combo.setCurrentIndex(idx)
        qtbot.wait(30)
        assert "#f7f0e4" in QApplication.instance().styleSheet()
        assert settings.value("theme") == "奶油杏"
        assert window.theme_combo.currentData() == "奶油杏"

        # API 页面：预设、保存配置（Key 不落盘）、MCP 自检
        api = window.api_page
        window.nav_buttons[13].click()
        assert window.pages.currentIndex() == 13
        api.provider_combo.setCurrentIndex(1)
        assert "openai.com" in api.base_edit.text()
        api.base_edit.setText("https://example.com/v1")
        api.model_edit.setText("demo-model")
        api.key_edit.setText("sk-test-1234567890")
        qtbot.mouseClick(api.api_save_btn, Qt.MouseButton.LeftButton)
        qtbot.wait(20)
        assert cfg_file.exists()
        raw = cfg_file.read_text(encoding="utf-8")
        assert json.loads(raw) == {"base_url": "https://example.com/v1", "model": "demo-model"}
        assert "sk-test-1234567890" not in raw
        assert saved_keys["key"] == "sk-test-1234567890"
        assert api.key_edit.text() == ""
        assert "sk-****7890" in api.api_status_label.text()

        qtbot.mouseClick(api.mcp_selfcheck_btn, Qt.MouseButton.LeftButton)
        qtbot.wait(20)
        assert "MCP 自检通过" in api.mcp_status_label.text()
        assert "8 个工具" in api.mcp_status_label.text()
        cfg_text = api.mcp_config_edit.toPlainText()
        assert "jingying-studio" in cfg_text and "app.mcp_server" in cfg_text
    finally:
        settings.setValue("theme", old_theme)
        apply_theme(old_theme)
        window.close()


def test_gui_convert_document_and_video_formats(qtbot, tmp_path: Path, sample_video) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    cp = window.convert_page
    window.nav_buttons[2].click()
    try:
        # 视频格式列表包含新增常用格式
        src_video, _ = sample_video
        cp.load_path(str(src_video))
        formats = [cp.format_combo.itemData(i) for i in range(cp.format_combo.count())]
        for ext in (".flv", ".wmv", ".mpg", ".ts", ".m4v", ".mp4", ".gif"):
            assert ext in formats
        assert cp.fast_check.isVisible() and cp.fast_check.isEnabled()

        # 文稿载入：格式列表切到文稿格式，质量与快速无损控件隐藏
        md = tmp_path / "gui_conv_doc.md"
        md.write_text("# 测试标题\n\n- 条目一\n- 条目二\n", encoding="utf-8")
        cp.load_path(str(md))
        formats = [cp.format_combo.itemData(i) for i in range(cp.format_combo.count())]
        assert formats == [".docx", ".txt", ".md", ".html", ".rtf"]
        assert cp.format_combo.currentData() == ".docx"
        assert cp.quality_spin.isHidden() and cp.fast_check.isHidden()

        out_html = tmp_path / "gui_conv_doc.html"
        cp.format_combo.setCurrentIndex(cp.format_combo.findData(".html"))
        orig = QFileDialog.getSaveFileName
        try:
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out_html), "HTML (*.html)"))
            qtbot.mouseClick(cp.convert_btn, Qt.MouseButton.LeftButton)
            _wait_idle(qtbot, cp)
        finally:
            QFileDialog.getSaveFileName = orig
        assert out_html.exists()
        html = out_html.read_text(encoding="utf-8")
        assert "测试标题" in html and "<h1>" in html and "条目一" in html
    finally:
        window.close()