"""v0.17.0 对话助手界面改版（豆包风格气泡 / Markdown / 复制 / 输入键 / 主题）
与工具台侧栏可收起（默认完全隐藏 + 左上角 ☰ 展开 / 持久化）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QKeyEvent, QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.engines import chat
from app.ui.main_window import NAV_ORDER, THEME_SETTINGS_APP, THEME_SETTINGS_ORG, MainWindow
from app.ui.theme import apply_theme, current_palette, current_theme
from app.ui.theme_tokens import THEMES


def _ready_ollama(monkeypatch) -> None:
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": True, "running": True, "models": ["qwen2.5:3b", "qwen3:4b"],
        "state": "ready", "state_label": "就绪", "detail": "运行中 · 2 个本地模型",
    })
    monkeypatch.setattr(chat, "load_chat_settings", lambda provider: {
        "provider": provider, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:3b",
    })
    monkeypatch.setattr(chat, "save_chat_settings", lambda *a, **k: {"provider": "local"})


def _new_chat(monkeypatch, qtbot=None):
    _ready_ollama(monkeypatch)
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    if qtbot is not None:
        qtbot.addWidget(cp)
    return cp


@pytest.fixture
def clean_sidebar_setting():
    s = QSettings(THEME_SETTINGS_ORG, THEME_SETTINGS_APP)
    old = s.value("sidebarCollapsed", None)
    s.setValue("sidebarCollapsed", False)
    s.sync()
    try:
        yield s
    finally:
        if old is None:
            s.remove("sidebarCollapsed")
        else:
            s.setValue("sidebarCollapsed", old)
        s.sync()


def _show_window(qtbot) -> MainWindow:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.raise_()
    window.activateWindow()
    window.setFocus()
    QTest.qWaitForWindowExposed(window)
    qtbot.wait(120)
    return window


# ---------------- 对话助手：气泡 / Markdown / 复制 / 空状态 ----------------
def test_chat_bubbles_markdown_and_copy(qtbot, monkeypatch) -> None:
    cp = _new_chat(monkeypatch, qtbot)
    cp.resize(980, 760)
    cp.show()
    cp.history = [
        {"role": "user", "content": "第一行\n第二行"},
        {"role": "assistant", "content": "## 标题\n\n**加粗** 正文\n\n- 列表一\n- 列表二"},
    ]
    cp._render()
    qtbot.wait(80)

    widgets = cp.display.message_widgets
    assert [w.role for w in widgets] == ["user", "assistant"]
    assert widgets[0].copy_btn is not None and widgets[0].edit_btn is not None and widgets[0].delete_btn is not None
    assert widgets[0].text.toPlainText() == "第一行\n第二行"
    QApplication.clipboard().setText("")
    widgets[0].copy_btn.click()
    assert QApplication.clipboard().text() == "第一行\n第二行"
    # 助手消息渲染 Markdown（并保留普通单换行），原始文本仍可由复制按钮取回
    assert widgets[1].copy_btn is not None
    rendered = widgets[1].text.toPlainText()
    assert "标题" in rendered and "##" not in rendered
    assert "加粗" in rendered and "**" not in rendered
    assert "列表一" in rendered and "列表二" in rendered
    assert "## 标题" in cp.display.toPlainText()  # 复制/导出用原文仍保留

    QApplication.clipboard().setText("")
    widgets[1].copy_btn.click()
    assert QApplication.clipboard().text() == "## 标题\n\n**加粗** 正文\n\n- 列表一\n- 列表二"
    assert widgets[1].copy_btn.text() == "已复制"
    qtbot.wait(20)


def test_chat_empty_state_quick_cards_and_thinking_bubble(qtbot, monkeypatch) -> None:
    from app.engines import chat as chat_mod

    cp = _new_chat(monkeypatch, qtbot)
    cp.resize(980, 760)
    cp.show()
    qtbot.wait(40)
    assert len(cp.quick_buttons) == 4
    assert not cp.display._empty.isHidden()
    # 空状态快捷卡片回填输入框
    cp.quick_buttons[0].click()
    assert cp.input_edit.toPlainText() == chat_mod.QUICK_PROMPTS[0][1]

    cp.history = [{"role": "user", "content": "你好"}]
    cp._render(thinking=True)
    qtbot.wait(40)
    assert cp.display._empty.isHidden()
    assert len(cp.display.message_widgets) == 2
    assert cp.display.message_widgets[-1].thinking is True
    assert "正在思考" in cp.display.toPlainText()

    cp.history.append({"role": "assistant", "content": "你好，我是本地模型。"})
    cp._render()
    qtbot.wait(40)
    assert len(cp.display.message_widgets) == 2
    assert all(not w.thinking for w in cp.display.message_widgets)
    assert cp.display.message_widgets[-1].copy_btn is not None

    cp._on_clear()
    qtbot.wait(40)
    assert cp.display.message_widgets == []
    assert not cp.display._empty.isHidden()
    assert cp.display.toPlainText() == ""


def test_chat_enter_sends_shift_enter_newline(qtbot, monkeypatch) -> None:
    cp = _new_chat(monkeypatch, qtbot)
    cp.show()
    qtbot.wait(30)
    sent: list[int] = []
    cp._on_send = lambda: sent.append(1)  # type: ignore[method-assign]
    cp.input_edit.setPlainText("第一行")
    cur = cp.input_edit.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.End)
    cp.input_edit.setTextCursor(cur)

    QApplication.sendEvent(
        cp.input_edit,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier),
    )
    assert sent == []
    assert cp.input_edit.toPlainText() == "第一行\n"

    cur = cp.input_edit.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.End)
    cp.input_edit.setTextCursor(cur)
    QApplication.sendEvent(
        cp.input_edit,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
    )
    assert sent == [1]

    # Ctrl+Enter 不在 eventFilter 中拦截/发送，继续交给主窗口可改键快捷键
    QApplication.sendEvent(
        cp.input_edit,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier),
    )
    assert sent == [1]


def test_chat_theme_refresh_updates_message_palette(qtbot, monkeypatch) -> None:
    old_theme = current_theme()
    cp = _new_chat(monkeypatch, qtbot)
    try:
        for name in ("极简白", "静夜黑", "森屿绿"):
            apply_theme(name)
            cp.history = [{"role": "assistant", "content": "**主题** 测试"}]
            cp._render()
            cp.refresh_theme()
            qtbot.wait(30)
            text = cp.display.message_widgets[0].text
            expected = THEMES[name]["text"].lower()
            assert text.palette().color(QPalette.ColorRole.Text).name().lower() == expected
            assert current_palette()["bg"] == THEMES[name]["bg"]
    finally:
        apply_theme(old_theme)


def test_chat_settings_panel_collapsible_and_model_pill(qtbot, monkeypatch) -> None:
    cp = _new_chat(monkeypatch, qtbot)
    cp.show()
    qtbot.wait(30)
    assert cp.settings_panel.isHidden() is True
    assert "qwen2.5:3b" in cp.model_pill.text() and cp.model_pill.text().startswith("本地")
    cp.settings_toggle_btn.click()
    assert cp.settings_panel.isHidden() is False
    assert cp.settings_toggle_btn.text() == "收起设置"
    cp.settings_toggle_btn.click()
    assert cp.settings_panel.isHidden() is True
    assert cp.settings_toggle_btn.text() == "设置/记忆"


# ---------------- 侧栏收起 / 展开 / 持久化 ----------------
def test_sidebar_collapse_expand_and_persist(qtbot, clean_sidebar_setting) -> None:
    window = _show_window(qtbot)
    assert window._sidebar_collapsed is False
    assert window.sidebar.isHidden() is False
    assert window.sidebar_expand_btn.isHidden() is True

    window.sidebar_collapse_btn.click()
    qtbot.wait(50)
    assert window._sidebar_collapsed is True
    assert window.sidebar.isHidden() is True
    assert window.sidebar_expand_btn.isHidden() is False
    assert window._content_layout.contentsMargins().left() == 40

    # 收起后仍然能切页
    assert window.go_to_page("对话助手") is True
    qtbot.wait(80)
    assert window.pages.currentIndex() == 10
    next_idx = NAV_ORDER[NAV_ORDER.index(10) + 1] if 10 in NAV_ORDER else NAV_ORDER[1]
    window._run_shortcut_action("global.next_page")
    qtbot.wait(80)
    assert window.pages.currentIndex() == next_idx

    # 状态已写入 QSettings
    clean_sidebar_setting.sync()
    assert bool(clean_sidebar_setting.value("sidebarCollapsed")) is True

    # 左上角 ☰ 展开
    window.sidebar_expand_btn.click()
    qtbot.wait(50)
    assert window._sidebar_collapsed is False
    assert window.sidebar.isHidden() is False
    assert window.sidebar_expand_btn.isHidden() is True
    assert window._content_layout.contentsMargins().left() == 0

    # 再次收起 + 关闭，重新打开窗口应恢复“收起”
    window._set_sidebar_collapsed(True)
    window.close()
    qtbot.wait(40)
    window2 = MainWindow()
    qtbot.addWidget(window2)
    window2.show()
    qtbot.wait(100)
    assert window2._sidebar_collapsed is True
    assert window2.sidebar.isHidden() is True
    assert window2.sidebar_expand_btn.isHidden() is False
    window2._set_sidebar_collapsed(False)
    window2.close()


def test_sidebar_ctrl_b_shortcut_toggles(qtbot, clean_sidebar_setting) -> None:
    window = _show_window(qtbot)
    assert window._sidebar_collapsed is False
    qtbot.keyClick(window, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
    qtbot.wait(80)
    assert window._sidebar_collapsed is True
    assert window.sidebar.isHidden() is True
    window.sidebar_expand_btn.click()
    qtbot.wait(50)
    assert window._sidebar_collapsed is False
    assert window.sidebar.isHidden() is False
