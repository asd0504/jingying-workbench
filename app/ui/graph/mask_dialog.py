"""创意画布蒙版编辑对话框（v0.12 M5）：直接复用现有 ImageCanvas 画笔/矩形/橡皮擦能力。"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from app.ui.canvas import ImageCanvas


class MaskEditDialog(QDialog):
    """在给定底图上涂抹蒙版；确定后由调用方把 mask 存为工程 assets PNG。"""

    def __init__(self, rgb: np.ndarray | None, *, title: str = "编辑蒙版（涂抹需要修复/替换的区域）", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 660)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        tip = QLabel("矩形拖拽 / 画笔涂抹需要处理的区域；橡皮擦可擦除误涂部分。支持 Ctrl+Z 撤销。")
        tip.setObjectName("pageDesc")
        tip.setWordWrap(True)
        root.addWidget(tip)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)
        self._tool_btns: dict[str, QPushButton] = {}
        for key, label in (("rect", "矩形"), ("brush", "画笔"), ("eraser", "橡皮擦")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setToolTip(f"切换到{label}工具")
            btn.clicked.connect(lambda checked=False, k=key: self._set_tool(k))
            self._tool_group.addButton(btn)
            self._tool_btns[key] = btn
            bar.addWidget(btn)
        self.undo_btn = QPushButton("撤销")
        self.undo_btn.clicked.connect(lambda: self.canvas.undo())
        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(lambda: self.canvas.clear_annotations())
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.clear_btn)
        bar.addStretch(1)
        root.addLayout(bar)

        self.canvas = ImageCanvas(self)
        self.canvas.set_mode("image")
        if rgb is not None:
            self.canvas.set_image(rgb, reset_annotations=True)
        root.addWidget(self.canvas, 1)

        foot = QHBoxLayout()
        self.info_label = QLabel("" if rgb is not None else "没有可用的底图：请先连接输入图并选择图片，或先运行一次上游节点。")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(True)
        foot.addWidget(self.info_label, 1)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton("确定并写回蒙版")
        self.ok_btn.setObjectName("primaryBtn")
        self.ok_btn.setEnabled(rgb is not None)
        self.ok_btn.clicked.connect(self.accept)
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.ok_btn)
        root.addLayout(foot)

        self._set_tool("rect")

    def _set_tool(self, tool: str) -> None:
        self.canvas.set_tool(tool)
        for k, btn in self._tool_btns.items():
            btn.setChecked(k == tool)

    def mask(self) -> np.ndarray | None:
        return self.canvas.get_mask()

    def has_mask(self) -> bool:
        m = self.mask()
        return m is not None and bool(m.any())
