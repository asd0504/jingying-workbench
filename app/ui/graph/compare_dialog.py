"""分支对比对话框（v0.13.0 M9）：并排展示一次运行中各分支终点的输出图。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

MAX_COLUMNS = 3
THUMB_SIDE = 260


def pixmap_for_source(source: Any) -> QPixmap | None:
    """把 ndarray(RGB) / 路径 / QPixmap 统一转为 QPixmap。"""
    if source is None:
        return None
    if isinstance(source, QPixmap):
        return source if not source.isNull() else None
    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.is_file():
            return None
        pm = QPixmap(str(p))
        return pm if not pm.isNull() else None
    arr = np.asarray(source)
    if arr.ndim != 3 or arr.shape[2] < 3:
        return None
    rgb = np.ascontiguousarray(arr[:, :, :3])
    if rgb.dtype != np.uint8:
        rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    h, w, _ = rgb.shape
    image = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
    pm = QPixmap.fromImage(image)
    return pm if not pm.isNull() else None


class CompareDialog(QDialog):
    """网格展示多个分支结果；每格：标题 + 等比缩放后的图片。"""

    def __init__(self, items: Sequence[tuple[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("分支对比")
        self.resize(920, 620)
        self._items = list(items)
        self._labels: list[str] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(8)
        tip = QLabel(f"共 {len(self._items)} 个分支输出（按拓扑执行结果收集）")
        tip.setObjectName("infoLabel")
        root.addWidget(tip)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(4, 4, 4, 4)
        grid.setSpacing(10)
        cols = max(1, min(MAX_COLUMNS, len(self._items)))
        for index, (label, source) in enumerate(self._items):
            self._labels.append(str(label))
            card = QFrame()
            card.setObjectName("sideCard")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(8, 8, 8, 8)
            cv.setSpacing(6)
            title = QLabel(str(label))
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setWordWrap(True)
            cv.addWidget(title)
            img_label = QLabel()
            img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            img_label.setMinimumSize(200, 160)
            pm = pixmap_for_source(source)
            if pm is not None:
                img_label.setPixmap(
                    pm.scaled(
                        THUMB_SIDE,
                        THUMB_SIDE,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            else:
                img_label.setText("（暂无可显示的图片）")
            cv.addWidget(img_label, 1)
            grid.addWidget(card, index // cols, index % cols)
        for c in range(cols):
            grid.setColumnStretch(c, 1)
        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        row = QVBoxLayout()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.close)
        row.addWidget(close_btn)
        root.addLayout(row)

    def labels(self) -> list[str]:
        return list(self._labels)

    def count(self) -> int:
        return len(self._items)
