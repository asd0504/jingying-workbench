"""OCR 自动选区候选确认对话框。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)


class OcrCandidateDialog(QDialog):
    """列出 OCR 识别到的疑似水印文字，勾选后写入选区。"""

    def __init__(self, candidates, parent=None, *, title: str = "OCR 自动选区") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(460, 360)
        self._candidates = list(candidates)

        lay = QVBoxLayout(self)
        tip = QLabel("已按「靠边 / 短文本 / 小字号」评分排序，取消勾选不需要的项后点击「加入选区」。")
        tip.setObjectName("pageDesc")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.list_widget = QListWidget()
        for cand in self._candidates:
            text = f"{cand.text}  ·  置信度 {cand.score:.2f}  ·  {cand.reason}"
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, cand)
            self.list_widget.addItem(item)
        lay.addWidget(self.list_widget, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("加入选区")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def selected_candidates(self) -> list:
        out = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return out