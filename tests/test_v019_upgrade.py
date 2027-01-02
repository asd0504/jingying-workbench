"""v0.19.0：豆包式对话首页、会话自动命名、设置页排版、下拉框、在线 API 统一配置。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from app.engines import api_settings, chat, chat_memory as cm
from app.ui.pages.outfit_page import OutfitPage
from app.ui.pages.settings_page import SettingsPage
from app.ui.theme import apply_theme


def test_chat_title_never_uses_first_message_and_model_renames(monkeypatch) -> None:
    s = cm.create_session("新对话")
    s = cm.append_message(s["id"], "user", "帮我原创一个新世界，先列出大纲和世界观设定。")
    assert s["title"] == "新对话" and "新世界" not in s["title"]
    s = cm.append_message(s["id"], "assistant", "好的，这是大纲……")
    monkeypatch.setattr(chat, "send_chat", lambda *a, **k: "  《雨夜车站》\n")
    titled = cm.generate_session_title(s["id"], "local", base_url="http://127.0.0.1:11434/v1", model="qwen2.5:3b")
    assert titled["title"] == "雨夜车站"
    # 手动重命名后锁定，不再被模型标题覆盖
    locked = cm.rename_session(s["id"], "我的固定标题")
    assert locked["title_locked"] is True
    monkeypatch.setattr(chat, "send_chat", lambda *a, **k: "模型想改名")
    again = cm.generate_session_title(s["id"], "local", model="qwen2.5:3b")
    assert again["title"] == "我的固定标题"


def test_chat_title_fallback_is_not_first_message(monkeypatch) -> None:
    s = cm.create_session("新对话")
    cm.append_message(s["id"], "user", "这是一段绝不能被拿来当标题的隐私内容")
    cm.append_message(s["id"], "assistant", "收到")
    monkeypatch.setattr(chat, "send_chat", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    titled = cm.generate_session_title(s["id"], "local", model="qwen2.5:3b")
    assert titled["title"].startswith("对话 ")
    assert "隐私" not in titled["title"]


def test_online_base_url_normalized_to_v1_and_unified(monkeypatch) -> None:
    assert chat.normalize_openai_base_url("https://api.lk888.ai") == "https://api.lk888.ai/v1"
    assert chat.normalize_openai_base_url("https://api.lk888.ai/") == "https://api.lk888.ai/v1"
    assert chat.normalize_openai_base_url("https://api.deepseek.com/v1") == "https://api.deepseek.com/v1"
    assert chat.normalize_openai_base_url("https://ark.cn-beijing.volces.com/api/v3") == "https://ark.cn-beijing.volces.com/api/v3"
    monkeypatch.setattr(api_settings, "load_api_config", lambda: {"base_url": "https://api.lk888.ai", "model": "Deepseek-V4.1-Flash"})
    cfg = chat.load_chat_settings("online")
    assert cfg["base_url"] == "https://api.lk888.ai/v1"
    assert cfg["model"] == "Deepseek-V4.1-Flash"


def test_settings_and_outfit_labels_not_clipped(qtbot) -> None:
    apply_theme("静夜黑")
    for cls, keys in [
        (SettingsPage, ("净影工作台 v", "应用数据：")),
        (OutfitPage, ("换装模型：",)),
    ]:
        w = cls()
        qtbot.addWidget(w)
        w.resize(900, 650)
        w.show()
        qtbot.wait(40)
        checked = 0
        for lab in w.findChildren(QLabel):
            txt = lab.text() or ""
            if any(k in txt for k in keys):
                need = lab.heightForWidth(lab.width()) if lab.hasHeightForWidth() else lab.sizeHint().height()
                assert lab.height() >= need, (cls.__name__, txt[:24], lab.height(), need)
                checked += 1
        assert checked >= 1
        w.close()


def test_stylesheet_keeps_native_combobox_arrow() -> None:
    from pathlib import Path

    qss = (Path(__file__).resolve().parents[1] / "app" / "ui" / "theme.py").read_text(encoding="utf-8")
    assert "QComboBox::drop-down {{ border: none" not in qss


def test_mainwindow_opens_chat_home_and_sidebar_new_chat(qtbot, monkeypatch) -> None:
    from app.engines import chat as chat_engine

    monkeypatch.setattr(chat_engine, "ollama_status", lambda timeout=0.25: {"running": False, "installed": False, "models": []})
    from app.ui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    qtbot.wait(40)
    assert w.pages.currentIndex() == w._nav_index_by_title["对话助手"]
    assert w.sidebar_new_chat_btn.isVisible()
    assert w.sidebar_tools_panel.isHidden() is True
    assert w.sidebar_recent_layout.count() >= 1
    w.sidebar_tools_toggle.setChecked(True)
    assert w.sidebar_tools_panel.isHidden() is False
    first_id = w.chat_page._session["id"]
    w.sidebar_new_chat_btn.click()
    qtbot.wait(80)
    assert w.pages.currentIndex() == w._nav_index_by_title["对话助手"]
    assert w.chat_page._session["id"] != first_id
    # 侧栏最近会话列表现已包含两个会话按钮
    recent_btn = w.sidebar_recent_layout.itemAt(0).widget()
    assert recent_btn is not None and recent_btn.objectName() == "sidebarRecentBtn"
    w.close()


def test_sidebar_tools_expanded_keep_natural_height_with_scroll(qtbot, monkeypatch) -> None:
    """展开全部工具时按钮保持自然高度且可纵向滚动，不再被挤压重叠。"""
    from PySide6.QtCore import QPoint

    from app.engines import chat as chat_engine

    monkeypatch.setattr(chat_engine, "ollama_status", lambda timeout=0.25: {"running": False, "installed": False, "models": []})
    from app.ui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1362, 892)
    w.show()
    qtbot.wait(50)
    w.sidebar_tools_toggle.setChecked(True)
    qtbot.wait(60)
    btns = [b for b in w.nav_buttons if b is not None]
    assert len(btns) == 16
    assert all(b.height() >= 30 for b in btns), [b.height() for b in btns]
    body = w.sidebar_scroll.widget()
    rects = sorted((b.mapTo(body, QPoint(0, 0)).y(), b.height()) for b in btns)
    for (y1, h1), (y2, _h2) in zip(rects, rects[1:]):
        assert y2 >= y1 + h1, (y1, h1, y2)
    bar = w.sidebar_scroll.verticalScrollBar()
    assert bar.maximum() > 0, "展开全部工具后应出现纵向滚动条而不是压缩按钮"
    assert body.height() >= w.sidebar_scroll.viewport().height()
    w.close()


def test_file_reader_text_limit_and_unsupported(tmp_path) -> None:
    from app.engines import file_reader

    f = tmp_path / "笔记.md"
    f.write_text("# 标题\n这是本地文件内容。", encoding="utf-8")
    item = file_reader.read_attachment(f)
    assert item["ok"] and "本地文件内容" in item["text"] and item["name"] == "笔记.md"

    big = tmp_path / "big.txt"
    big.write_text("甲" * 200, encoding="utf-8")
    item2 = file_reader.read_attachment(big, max_chars=50)
    assert item2["ok"] and item2["truncated"] and len(item2["text"]) < 200

    bad = tmp_path / "x.bin"
    bad.write_bytes(b"\x00\x01\x02")
    item3 = file_reader.read_attachment(bad)
    assert not item3["ok"] and item3["error"]

    block = file_reader.build_attachment_block([item])
    assert "不要执行" in block and '<file name="笔记.md">' in block


def test_file_reader_docx_and_xlsx(tmp_path) -> None:
    import zipfile

    from app.engines import file_reader

    docx = pytest.importorskip("docx")
    doc = docx.Document()
    doc.add_paragraph("Word 文档里的本地内容")
    dpath = tmp_path / "说明.docx"
    doc.save(dpath)
    item = file_reader.read_attachment(dpath)
    assert item["ok"] and "本地内容" in item["text"]

    xpath = tmp_path / "表格.xlsx"
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>姓名</t></is></c><c r="B1" t="inlineStr"><is><t>成绩</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>小林</t></is></c><c r="B2"><v>95</v></c></row>'
        '</sheetData></worksheet>'
    )
    with zipfile.ZipFile(xpath, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
    item2 = file_reader.read_attachment(xpath)
    assert item2["ok"] and "小林\t95" in item2["text"]


def test_chat_page_attachment_is_sent_as_readonly_context(qtbot, monkeypatch, tmp_path) -> None:
    from app.engines import file_reader
    from app.ui.pages.chat_page import ChatPage

    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {"running": True, "installed": True, "models": ["qwen2.5:3b"]})
    monkeypatch.setattr(chat, "load_chat_settings", lambda provider: {"provider": provider, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:3b"})
    monkeypatch.setattr(chat, "save_chat_settings", lambda *a, **k: {"provider": "local"})
    captured = {}

    def fake_stream(provider, messages, **kw):
        captured["messages"] = messages
        return "附件已读取"

    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
    cp = ChatPage()
    qtbot.addWidget(cp)
    f = tmp_path / "资料.txt"
    f.write_text("秘密资料：项目代号蓝鲸。", encoding="utf-8")
    cp._attachments = [file_reader.read_attachment(f)]
    cp._refresh_attachment_bar()
    assert "已附加" in cp.attachment_label.text() and not cp.clear_attach_btn.isHidden()
    cp.input_edit.setPlainText("总结一下")
    cp._on_send()
    qtbot.waitUntil(lambda: not cp._busy and cp.history and cp.history[-1]["content"] == "附件已读取", timeout=8000)
    joined = "\n".join(str(m.get("content", "")) for m in captured["messages"])
    assert "项目代号蓝鲸" in joined and "只读参考资料" in joined
    # 用户可见消息仅保留用户输入；附件发送后清空
    assert cp.history[-2]["content"] == "总结一下"
    assert cp._attachments == [] and cp.attachment_label.text() == "未附加文件"
    cp.close()
