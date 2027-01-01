"""长期记忆管理对话框：查看、启用/停用、新增、删除、清空跨会话记忆。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from app.engines import chat_memory


class MemoryDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("长期记忆管理")
        self.resize(620, 440)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        hint = QLabel("长期记忆保存在本机，只在你启用「长期记忆」时注入对话。取消勾选可临时停用某条记忆；删除后不可恢复。")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.list_widget = QListWidget()
        self.list_widget.setToolTip("勾选=启用该条记忆")
        self.list_widget.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.list_widget, 1)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        add_row.addWidget(QLabel("类别"))
        self.category_combo = QComboBox()
        for key, label in chat_memory.MEMORY_CATEGORIES.items():
            self.category_combo.addItem(label, key)
        add_row.addWidget(self.category_combo)
        self.content_edit = QLineEdit()
        self.content_edit.setPlaceholderText("输入要长期记住的设定/偏好/事实，例如：主角怕冷，冬天总戴红围巾")
        self.content_edit.returnPressed.connect(self._on_add)
        add_row.addWidget(self.content_edit, 1)
        self.add_btn = QPushButton("添加")
        self.add_btn.setObjectName("primaryBtn")
        self.add_btn.clicked.connect(self._on_add)
        add_row.addWidget(self.add_btn)
        lay.addLayout(add_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.delete_btn = QPushButton("删除选中")
        self.delete_btn.setObjectName("toolBtn")
        self.delete_btn.clicked.connect(self._on_delete)
        self.clear_btn = QPushButton("清空全部")
        self.clear_btn.setObjectName("dangerBtn")
        self.clear_btn.clicked.connect(self._on_clear)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setObjectName("secondaryBtn")
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.delete_btn)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.close_btn)
        lay.addLayout(btn_row)

        self.status_label = QLabel("")
        self.status_label.setObjectName("hintLabel")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

    def refresh(self) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        items = chat_memory.list_memories()
        for m in items:
            cat = chat_memory.MEMORY_CATEGORIES.get(m.get("category", "fact"), "事实")
            item = QListWidgetItem(f"[{cat}] {m.get('content', '')}")
            item.setData(Qt.ItemDataRole.UserRole, m["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if m.get("enabled", True) else Qt.CheckState.Unchecked)
            self.list_widget.addItem(item)
        self.list_widget.blockSignals(False)
        self.status_label.setText(f"共 {len(items)} 条长期记忆。" if items else "还没有长期记忆。可在对话中点击「记住此设定」或在上方手动添加。")

    def add_memory_text(self, content: str, category: str = "fact") -> bool:
        try:
            chat_memory.add_memory(content, category)
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"添加失败：{exc}")
            return False
        self.refresh()
        self.status_label.setText("已添加长期记忆。")
        return True

    def _on_add(self) -> None:
        text = self.content_edit.text().strip()
        if not text:
            self.status_label.setText("请输入记忆内容。")
            return
        cat = self.category_combo.currentData() or "fact"
        if self.add_memory_text(text, cat):
            self.content_edit.clear()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        mid = item.data(Qt.ItemDataRole.UserRole)
        if not mid:
            return
        try:
            chat_memory.update_memory(mid, enabled=item.checkState() == Qt.CheckState.Checked)
            self.status_label.setText("已更新记忆启用状态。")
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"更新失败：{exc}")

    def _on_delete(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            self.status_label.setText("请先选中要删除的记忆。")
            return
        mid = item.data(Qt.ItemDataRole.UserRole)
        if chat_memory.delete_memory(mid):
            self.refresh()
            self.status_label.setText("已删除该条记忆。")

    def _on_clear(self) -> None:
        if not chat_memory.list_memories():
            self.status_label.setText("当前没有长期记忆。")
            return
        ans = QMessageBox.question(
            self, "清空长期记忆", "确定清空全部长期记忆吗？此操作不可恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        n = chat_memory.clear_memories()
        self.refresh()
        self.status_label.setText(f"已清空 {n} 条长期记忆。")


__all__ = ["MemoryDialog"]
