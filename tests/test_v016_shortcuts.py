"""v0.16.0 可自定义快捷键：注册表 / 持久化 / 冲突检测 / 主窗口分发 / 对话框 / 设置页。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit

from app import __version__
from app.ui.main_window import NAV_ORDER, MainWindow
from app.ui.shortcut_dialog import KeyCaptureDialog, ShortcutDialog
from app.ui.shortcuts import (
    GLOBAL_SCOPE,
    SHORTCUT_SPECS,
    InvalidShortcutError,
    ShortcutConflictError,
    ShortcutManager,
    normalize_key,
    pretty_key,
    scopes_overlap,
    shortcut_allowed_in_focus,
)


def _ini_settings(tmp_path) -> QSettings:
    return QSettings(str(tmp_path / "shortcut-test.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def manager(tmp_path):
    return ShortcutManager(settings=_ini_settings(tmp_path))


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


def _press(qtbot, widget, key, modifier=Qt.KeyboardModifier.NoModifier) -> None:
    qtbot.keyClick(widget, key, modifier)
    qtbot.wait(60)
    QTest.qWait(20)


# ---------------- 纯逻辑 ----------------
def test_registry_defaults_are_unique_and_normalized() -> None:
    assert len(SHORTCUT_SPECS) >= 40
    ids = [s.id for s in SHORTCUT_SPECS]
    assert len(ids) == len(set(ids))
    # 默认键位在作用域重叠（同页 / 与全局）的动作之间不得冲突；不同页面可复用 Ctrl+Enter 等
    for i, a in enumerate(SHORTCUT_SPECS):
        for b in SHORTCUT_SPECS[i + 1 :]:
            if scopes_overlap(a.scope, b.scope):
                assert normalize_key(a.default_key) != normalize_key(b.default_key), (a.id, b.id)
    assert all(s.scope == GLOBAL_SCOPE or s.scope for s in SHORTCUT_SPECS)
    # 主键盘 Enter 事件对应 Ctrl+Return；界面仍显示 Ctrl+Enter
    assert normalize_key("Ctrl+Enter") == "Ctrl+Return"
    assert normalize_key("Ctrl+Return") == "Ctrl+Return"
    assert pretty_key("Ctrl+Return") == "Ctrl+Enter"
    assert normalize_key("ctrl+shift+k") == "Ctrl+Shift+K"


def test_normalize_rejects_invalid_keys() -> None:
    for bad in ("", "   ", "Ctrl+", "Ctrl+Shift", "Alt", "Ctrl+K, Ctrl+J"):
        with pytest.raises(InvalidShortcutError):
            normalize_key(bad)


def test_binding_persistence_enabled_toggle_and_reset(tmp_path) -> None:
    settings = _ini_settings(tmp_path)
    mgr = ShortcutManager(settings=settings)
    assert mgr.enabled is True
    assert mgr.binding("wm.tool_brush") == "B"

    assert mgr.set_binding("wm.tool_brush", "Ctrl+Shift+B") == "Ctrl+Shift+B"
    assert mgr.binding("wm.tool_brush") == "Ctrl+Shift+B"
    mgr.set_enabled(False)

    mgr2 = ShortcutManager(settings=_ini_settings(tmp_path))
    assert mgr2.binding("wm.tool_brush") == "Ctrl+Shift+B"
    assert mgr2.enabled is False
    assert mgr2.is_default("wm.tool_brush") is False

    mgr2.reset_default("wm.tool_brush")
    assert mgr2.binding("wm.tool_brush") == "B"
    assert mgr2.is_default("wm.tool_brush") is True

    mgr2.set_binding("wm.undo", "Ctrl+Alt+Z")
    mgr2.set_binding("canvas.redo", "Ctrl+Alt+Y")
    mgr2.reset_defaults()
    assert mgr2.binding("wm.undo") == "Ctrl+Z"
    assert mgr2.binding("canvas.redo") == "Ctrl+Y"

    mgr3 = ShortcutManager(settings=_ini_settings(tmp_path))
    assert mgr3.binding("wm.undo") == "Ctrl+Z"
    assert mgr3.enabled is False
    mgr3.set_enabled(True)
    assert ShortcutManager(settings=_ini_settings(tmp_path)).enabled is True


def test_conflict_detection_and_atomic_rejection(manager) -> None:
    original = manager.binding("wm.export")
    with pytest.raises(ShortcutConflictError) as info:
        manager.set_binding("wm.export", "Ctrl+Enter")
    assert info.value.conflict_id == "wm.preview"
    assert "预览效果" in str(info.value)
    assert manager.binding("wm.export") == original

    with pytest.raises(ShortcutConflictError) as info2:
        manager.set_binding("chat.new", "Ctrl+O")
    assert info2.value.conflict_id == "global.open"
    assert manager.binding("chat.new") == "Ctrl+N"

    with pytest.raises(InvalidShortcutError):
        manager.set_binding("wm.undo", "Ctrl+")

    # 把 A 改成 B 的原键位、再把 B 改成别的键位：合法；之后 A 不能再抢回
    manager.set_binding("wm.tool_eraser", "Ctrl+Alt+E")
    manager.set_binding("wm.tool_brush", "E")
    with pytest.raises(ShortcutConflictError):
        manager.set_binding("wm.tool_eraser", "E")
    # 恢复默认时 E 已被 brush 占用，reset 后仍应回退到不冲突的默认（由重置逻辑保证顺序）
    manager.reset_defaults()
    assert manager.binding("wm.tool_brush") == "B"
    assert manager.binding("wm.tool_eraser") == "E"


def test_shortcut_allowed_in_focus_rules(qtbot) -> None:
    line = QLineEdit()
    plain = QPlainTextEdit()
    assert shortcut_allowed_in_focus("R", line) is False
    assert shortcut_allowed_in_focus("Space", plain) is False
    assert shortcut_allowed_in_focus("Ctrl+Z", line) is False
    assert shortcut_allowed_in_focus("Ctrl+Shift+Z", plain) is False
    assert shortcut_allowed_in_focus("Ctrl+Enter", plain) is True
    assert shortcut_allowed_in_focus("F1", line) is True
    assert shortcut_allowed_in_focus("Ctrl+O", line) is True
    assert shortcut_allowed_in_focus("Alt+2", line) is True
    assert shortcut_allowed_in_focus("R", None) is True
    assert shortcut_allowed_in_focus("B", QLineEdit()) is False


# ---------------- 主窗口 ----------------
def test_global_shortcuts_and_help_dialog(qtbot, monkeypatch) -> None:
    window = _show_window(qtbot)
    # F1 打开非模态快捷键一览
    _press(qtbot, window, Qt.Key.Key_F1)
    dlg = window._shortcut_dialog
    assert dlg is not None and dlg.isVisible()
    assert isinstance(dlg, ShortcutDialog)
    dlg.close()
    qtbot.wait(60)
    window.activateWindow()
    window.setFocus()
    QTest.qWait(40)

    # Alt+2 -> 侧栏第 2 个页面（快速高清，索引 1）
    _press(qtbot, window, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
    assert window.pages.currentIndex() == NAV_ORDER[1] == 1

    # Ctrl+Tab / Ctrl+Shift+Tab 按侧栏顺序循环
    _press(qtbot, window, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
    assert window.pages.currentIndex() == NAV_ORDER[2]
    _press(qtbot, window, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert window.pages.currentIndex() == NAV_ORDER[1]

    # Ctrl+, -> 设置与模型（索引 12）
    _press(qtbot, window, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    assert window.pages.currentIndex() == 12

    # Ctrl+O 按当前页智能打开：去水印页调用打开文件对话框
    window._switch_page(0)
    opened: list[int] = []
    monkeypatch.setattr(window, "_open_dialog", lambda: opened.append(1))
    _press(qtbot, window, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
    assert opened == [1]
    window.close()


def test_page_scoped_shortcut_custom_and_toggle(qtbot, monkeypatch) -> None:
    window = _show_window(qtbot)
    window._switch_page(0)  # v0.19.0 默认首页为对话助手，本用例验证去水印页快捷键
    assert window.pages.currentIndex() == 0
    mgr = window.shortcut_manager

    # 输入框聚焦时单键 B 不抢字
    window.tool_rect_btn.click()
    window.context_spin.setFocus()
    qtbot.wait(40)
    _press(qtbot, window, Qt.Key.Key_B)
    assert window.tool_brush_btn.isChecked() is False
    assert window.tool_rect_btn.isChecked() is True

    # 非输入焦点时 B 切到画笔
    window.tool_rect_btn.setFocus()
    qtbot.wait(30)
    _press(qtbot, window, Qt.Key.Key_B)
    assert window.tool_brush_btn.isChecked() is True
    assert window.canvas.tool == "brush"

    # 自定义改键立即生效，旧键不再触发
    window.tool_rect_btn.click()
    mgr.set_binding("wm.tool_brush", "Ctrl+Shift+B")
    qtbot.wait(30)
    assert "Ctrl+Shift+B" in window.tool_brush_btn.toolTip()
    window.tool_rect_btn.setFocus()
    qtbot.wait(20)
    _press(qtbot, window, Qt.Key.Key_B)
    assert window.tool_brush_btn.isChecked() is False
    _press(qtbot, window, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert window.tool_brush_btn.isChecked() is True
    assert window.canvas.tool == "brush"

    # 关闭总开关后全部快捷键不生效
    mgr.set_enabled(False)
    window._switch_page(0)
    window.activateWindow()
    window.setFocus()
    QTest.qWait(30)
    _press(qtbot, window, Qt.Key.Key_F1)
    assert window._shortcut_dialog is None
    _press(qtbot, window, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
    assert window.pages.currentIndex() == 0
    # 工具按钮仍可正常点击，只是快捷键暂停
    window.tool_rect_btn.click()
    assert window.canvas.tool == "rect"

    mgr.set_enabled(True)
    _press(qtbot, window, Qt.Key.Key_F1)
    assert window._shortcut_dialog is not None
    window._shortcut_dialog.close()
    window.close()


def test_chat_ctrl_enter_sends_from_editor(qtbot) -> None:
    window = _show_window(qtbot)
    window.go_to_page("对话助手")
    qtbot.wait(80)
    page = window.chat_page
    sent: list[int] = []
    page._on_send = lambda: sent.append(1)
    page.input_edit.setPlainText("测试发送")
    page.input_edit.setFocus()
    qtbot.wait(40)
    assert window.focusWidget() is page.input_edit
    _press(qtbot, window, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert sent == [1]
    # 输入框内普通字符仍由输入框处理，不触发水印页快捷键
    assert window.pages.currentIndex() == 10
    window.close()


def test_canvas_shortcuts_are_routed_and_customizable(qtbot) -> None:
    window = _show_window(qtbot)
    window.go_to_page("创意画布")
    qtbot.wait(80)
    page = window.canvas_page
    assert window.pages.currentIndex() == 15
    mgr = window.shortcut_manager
    calls: list[str] = []
    page.save_project = lambda: calls.append("save")

    page.view.setFocus()
    qtbot.wait(30)
    assert window.focusWidget() is page.view
    _press(qtbot, window, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert calls == ["save"]

    mgr.set_binding("canvas.save", "Ctrl+Shift+S")
    qtbot.wait(30)
    calls.clear()
    page.view.setFocus()
    qtbot.wait(20)
    _press(qtbot, window, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert calls == []
    _press(qtbot, window, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert calls == ["save"]
    window.close()


# ---------------- 对话框 / 设置页 ----------------
def test_shortcut_dialog_list_edit_conflict_and_reset(qtbot, manager) -> None:
    dlg = ShortcutDialog(manager, None)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(50)
    assert len(dlg.shortcut_ids()) == len(SHORTCUT_SPECS)
    assert dlg.key_text_for("wm.preview") == "Ctrl+Enter"
    assert dlg.key_text_for("wm.tool_brush") == "B"

    dlg.select_shortcut("wm.tool_brush")
    assert dlg.selected_shortcut_id() == "wm.tool_brush"

    # 冲突：拒绝保存，记录错误，原键位不变
    assert dlg.apply_key("wm.export", "Ctrl+Enter") is False
    assert "占用" in dlg.last_error
    assert manager.binding("wm.export") == "Ctrl+S"
    assert dlg.key_text_for("wm.export") == "Ctrl+S"

    # 非法输入
    assert dlg.apply_key("wm.export", "Ctrl+Shift") is False
    assert dlg.last_error

    # 合法改键：表格立即刷新并带 * 标记，管理器持久化
    dlg.select_shortcut("wm.tool_brush")
    assert dlg.apply_key("wm.tool_brush", "Ctrl+Alt+B") is True
    assert manager.binding("wm.tool_brush") == "Ctrl+Alt+B"
    row = dlg._row_by_id["wm.tool_brush"]
    assert dlg.table.item(row, ShortcutDialog.COL_KEY).text() == "Ctrl+Alt+B *"

    # 恢复选中项默认
    dlg.select_shortcut("wm.tool_brush")
    assert dlg.reset_selected() is True
    assert manager.binding("wm.tool_brush") == "B"
    assert dlg.key_text_for("wm.tool_brush") == "B"

    # 全部恢复默认（测试中跳过确认弹窗）
    dlg.apply_key("wm.tool_brush", "Ctrl+Alt+B")
    dlg.apply_key("wm.undo", "Ctrl+Alt+Z")
    assert dlg.reset_all(confirm=False) is True
    assert manager.binding("wm.tool_brush") == "B"
    assert manager.binding("wm.undo") == "Ctrl+Z"

    # 总开关同步
    dlg.enabled_check.setChecked(False)
    qtbot.wait(30)
    assert manager.enabled is False
    dlg.enabled_check.setChecked(True)
    qtbot.wait(30)
    assert manager.enabled is True
    dlg.close()


def test_key_capture_dialog(qtbot) -> None:
    cap = KeyCaptureDialog("画笔工具", "B", None)
    qtbot.addWidget(cap)
    cap.show()
    cap.activateWindow()
    qtbot.wait(30)
    # 仅按修饰键不产生结果
    QTest.keyPress(cap, Qt.Key.Key_Control)
    QTest.keyRelease(cap, Qt.Key.Key_Control)
    qtbot.wait(20)
    assert cap.captured_key() == "B"
    # 组合键捕获
    _press(qtbot, cap, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert cap.captured_key() == "Ctrl+Shift+K"
    assert cap.key_edit.text() == "Ctrl+Shift+K"
    # 小键盘 Enter 统一为主键盘 Return，界面显示 Enter
    _press(qtbot, cap, Qt.Key.Key_Enter, Qt.KeyboardModifier.ControlModifier)
    assert cap.captured_key() == "Ctrl+Return"
    assert cap.key_edit.text() == "Ctrl+Enter"
    cap.close()


def test_settings_page_shortcut_card_syncs_manager(qtbot) -> None:
    window = _show_window(qtbot)
    window.go_to_page("设置与模型")
    qtbot.wait(80)
    page = window.settings_page
    assert hasattr(page, "shortcuts_enabled_check")
    assert page.shortcuts_enabled_check.isChecked() is True
    assert page.shortcuts_manage_btn.isEnabled() is True
    page.shortcuts_enabled_check.setChecked(False)
    qtbot.wait(30)
    assert window.shortcut_manager.enabled is False
    assert "已关闭" in page.shortcuts_hint.text()
    # 管理器变化反向同步到设置页
    window.shortcut_manager.set_enabled(True)
    qtbot.wait(30)
    assert page.shortcuts_enabled_check.isChecked() is True

    page._on_open_shortcuts()
    qtbot.wait(40)
    dlg = window._shortcut_dialog
    assert dlg is not None and dlg.isVisible()
    dlg.close()
    window.close()


def test_version_bumped() -> None:
    assert __version__ == "0.19.0"
