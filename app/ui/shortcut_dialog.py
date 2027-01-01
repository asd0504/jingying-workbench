"""快捷键一览 / 自定义对话框（v0.16.0）。

非模态对话框：展示全部分组快捷键，支持选中后修改按键（按键捕获）、冲突提示、
单项恢复默认、全部恢复默认与总开关；设置页与 F1 共用同一个 ShortcutDialog。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app.ui.shortcuts import (
    GLOBAL_SCOPE,
    InvalidShortcutError,
    ShortcutConflictError,
    ShortcutError,
    ShortcutManager,
    normalize_key,
    pretty_key,
)


class KeyCaptureDialog(QDialog):
    """按键捕获：按下任意单个按键组合并返回标准化键位。"""

    def __init__(self, action_title: str, current_key: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置快捷键")
        self.setModal(True)
        self.setMinimumWidth(420)
        self._captured = ""
        self._current_title = action_title

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        title = QLabel(f"为「{action_title}」设置新快捷键")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        tip = QLabel(
            f"请直接按下新的快捷键组合（当前：{pretty_key(current_key)}）。\n"
            "例如 Ctrl+Shift+K、Alt+F5；按 Esc 取消。仅支持单个按键组合。"
        )
        tip.setObjectName("hintLabel")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.key_edit = QLineEdit()
        self.key_edit.setReadOnly(True)
        self.key_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key_edit.setText(pretty_key(current_key))
        self.key_edit.setMinimumHeight(42)
        self.key_edit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addWidget(self.key_edit)

        self.hint_label = QLabel("等待按键…")
        self.hint_label.setObjectName("hintLabel")
        self.hint_label.setWordWrap(True)
        lay.addWidget(self.hint_label)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        ok_btn.setText("确定")
        cancel_btn.setText("取消")
        for btn in (ok_btn, cancel_btn):
            btn.setAutoDefault(False)
            btn.setDefault(False)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        lay.addWidget(self.button_box)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def focusNextPrevChild(self, next: bool) -> bool:  # noqa: N802
        # 捕获模式下 Tab / Shift+Tab 也作为组合键，不切换焦点
        return False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.reject()
            return
        if key in (
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
            Qt.Key.Key_AltGr,
        ):
            self.hint_label.setText("已按下修饰键，请继续按下主键（例如 K、F5、Enter）。")
            event.accept()
            return
        try:
            seq = QKeySequence(event.keyCombination())
            text = seq.toString(QKeySequence.SequenceFormat.PortableText)
            canon = normalize_key(text)
        except InvalidShortcutError as exc:
            self.hint_label.setText(str(exc))
            event.accept()
            return
        self._captured = canon
        self.key_edit.setText(pretty_key(canon))
        self.hint_label.setText("已捕获新快捷键；按「确定」保存，或继续按其他组合替换。")
        event.accept()

    def captured_key(self) -> str:
        if self._captured:
            return self._captured
        try:
            return normalize_key(self.key_edit.text())
        except ShortcutError:
            return ""


class ShortcutDialog(QDialog):
    """快捷键一览 / 自定义窗口（非模态，可多窗口并存但不鼓励）。"""

    COL_GROUP = 0
    COL_ACTION = 1
    COL_KEY = 2
    COL_DESC = 3

    def __init__(self, manager: ShortcutManager, parent=None) -> None:
        super().__init__(parent)
        self._manager = manager
        self.last_error = ""
        self.setWindowTitle("快捷键一览")
        self.resize(900, 640)
        self.setMinimumSize(760, 480)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        head = QLabel("快捷键一览与自定义")
        head.setObjectName("sectionTitle")
        lay.addWidget(head)
        desc = QLabel(
            "选中一行后点击「修改按键…」或双击该行，按下新的按键组合即可改键；与已有动作冲突时会提示并拒绝保存。"
            "单键（如 R / B / E）在输入框聚焦时不会抢字；Ctrl+Enter、F1 与导航类组合在输入框聚焦时仍可用。"
        )
        desc.setObjectName("hintLabel")
        desc.setWordWrap(True)
        lay.addWidget(desc)

        top_row = QHBoxLayout()
        self.enabled_check = QCheckBox("启用快捷键（关闭后所有快捷键暂不生效）")
        self.enabled_check.setChecked(manager.enabled)
        self.enabled_check.toggled.connect(self._on_enabled_toggled)
        top_row.addWidget(self.enabled_check)
        top_row.addStretch(1)
        self.hint_label = QLabel(f"共 {len(manager.specs)} 项")
        self.hint_label.setObjectName("hintLabel")
        top_row.addWidget(self.hint_label)
        lay.addLayout(top_row)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["分组", "动作", "快捷键", "说明"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(self.COL_GROUP, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_ACTION, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_KEY, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_DESC, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda _idx: self.edit_selected())
        lay.addWidget(self.table, 1)

        self._ids: list[str] = []
        self._row_by_id: dict[str, int] = {}
        self._populate()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.edit_btn = QPushButton("修改按键…")
        self.edit_btn.setObjectName("primaryBtn")
        self.edit_btn.setToolTip("为选中的动作设置新的按键组合（也可以直接双击该行）")
        self.edit_btn.clicked.connect(self.edit_selected)
        self.reset_selected_btn = QPushButton("恢复此项默认")
        self.reset_selected_btn.setToolTip("把选中动作的快捷键恢复为默认值")
        self.reset_selected_btn.clicked.connect(self.reset_selected)
        self.reset_all_btn = QPushButton("全部恢复默认")
        self.reset_all_btn.setToolTip("清除所有自定义改键，恢复全部默认快捷键")
        self.reset_all_btn.clicked.connect(lambda: self.reset_all(confirm=True))
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.edit_btn)
        btn_row.addWidget(self.reset_selected_btn)
        btn_row.addWidget(self.reset_all_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        manager.changed.connect(self._refresh_from_manager)
        self.refresh()
        if self._ids:
            self.table.selectRow(0)

    # ---------- 数据填充 ----------
    def _populate(self) -> None:
        specs = self._manager.specs
        self.table.setRowCount(len(specs))
        self._ids = []
        self._row_by_id = {}
        for row, spec in enumerate(specs):
            self._ids.append(spec.id)
            self._row_by_id[spec.id] = row
            group_item = QTableWidgetItem(GLOBAL_SCOPE if spec.scope == GLOBAL_SCOPE else spec.scope)
            action_item = QTableWidgetItem(spec.title)
            key_item = QTableWidgetItem("")
            desc_item = QTableWidgetItem(spec.description)
            for item in (group_item, action_item, key_item, desc_item):
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            key_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, self.COL_GROUP, group_item)
            self.table.setItem(row, self.COL_ACTION, action_item)
            self.table.setItem(row, self.COL_KEY, key_item)
            self.table.setItem(row, self.COL_DESC, desc_item)
        self.table.resizeRowsToContents()

    def refresh(self) -> None:
        for sid, row in self._row_by_id.items():
            item = self.table.item(row, self.COL_KEY)
            if item is None:
                continue
            key_text = pretty_key(self._manager.binding(sid))
            modified = not self._manager.is_default(sid)
            item.setText(f"{key_text} *" if modified else key_text)
            tip = "自定义快捷键（* 表示已改键）" if modified else "默认快捷键"
            item.setToolTip(tip)
        self.enabled_check.blockSignals(True)
        self.enabled_check.setChecked(self._manager.enabled)
        self.enabled_check.blockSignals(False)
        custom_count = sum(1 for s in self._manager.specs if not self._manager.is_default(s.id))
        self.hint_label.setText(f"共 {len(self._manager.specs)} 项 · 已自定义 {custom_count} 项")

    def _refresh_from_manager(self) -> None:
        self.refresh()

    # ---------- 查询辅助（测试 / 外部调用） ----------
    def shortcut_ids(self) -> list[str]:
        return list(self._ids)

    def key_text_for(self, shortcut_id: str) -> str:
        row = self._row_by_id[shortcut_id]
        item = self.table.item(row, self.COL_KEY)
        return item.text().replace(" *", "") if item is not None else ""

    def select_shortcut(self, shortcut_id: str) -> None:
        row = self._row_by_id[shortcut_id]
        self.table.selectRow(row)

    def selected_shortcut_id(self) -> str | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._ids):
            return self._ids[row]
        return None

    # ---------- 修改 ----------
    def apply_key(self, shortcut_id: str, key_text: str) -> bool:
        """尝试写入新按键；冲突或非法时记录 last_error 并返回 False（不弹窗，便于测试）。"""
        self.last_error = ""
        try:
            self._manager.set_binding(shortcut_id, key_text)
        except ShortcutError as exc:
            self.last_error = str(exc)
            return False
        self.refresh()
        return True

    def edit_selected(self) -> None:
        sid = self.selected_shortcut_id()
        if sid is None:
            return
        spec = self._manager.spec(sid)
        dlg = KeyCaptureDialog(spec.title, self._manager.binding(sid), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_key = dlg.captured_key()
        if not new_key:
            return
        if not self.apply_key(sid, new_key):
            QMessageBox.warning(self, "无法设置快捷键", self.last_error)

    def reset_selected(self) -> bool:
        sid = self.selected_shortcut_id()
        if sid is None:
            return False
        self._manager.reset_default(sid)
        self.refresh()
        return True

    def reset_all(self, *, confirm: bool = True) -> bool:
        if confirm:
            ans = QMessageBox.question(
                self,
                "全部恢复默认",
                "确定清除所有自定义改键，恢复全部默认快捷键？",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False
        self._manager.reset_defaults()
        self.refresh()
        return True

    def _on_enabled_toggled(self, checked: bool) -> None:
        self._manager.set_enabled(checked)
        self.refresh()
