"""前后对比视图：支持分屏滑块、并排对比、按住看原图与同步缩放/拖动。

该控件不依赖具体业务模块，只接收两张图（QImage / QPixmap / RGB ndarray）：
- split：处理结果铺满，拖动中线查看左侧原图（默认）
- side ：左右并排，两图共享缩放与平移
- 按住「看原图」或空格：临时显示原图
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

MIN_ZOOM = 0.5
MAX_ZOOM = 16.0


def qimage_from_rgb(rgb: np.ndarray) -> QImage:
    """把 H×W×3 uint8 / RGB float 数组转为独立持有的 QImage。"""
    arr = np.asarray(rgb)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError("需要 H×W×3 的 RGB 图像")
    arr = np.ascontiguousarray(arr[:, :, :3])
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).round().astype(np.uint8)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).copy()


def _to_qimage(image: object) -> Optional[QImage]:
    if image is None:
        return None
    if isinstance(image, QImage):
        return image.copy()
    if isinstance(image, QPixmap):
        return image.toImage()
    if isinstance(image, np.ndarray):
        return qimage_from_rgb(image)
    raise TypeError("仅支持 QImage / QPixmap / RGB ndarray 或 None")


class CompareView(QWidget):
    """前后对比控件。"""

    mode_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, toolbar: bool = True) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._before: Optional[QImage] = None
        self._after: Optional[QImage] = None
        self._mode = "split"
        self._hold_original = False
        self._split_ratio = 0.5
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._dragging_split = False
        self._panning = False
        self._last_mouse = QPoint()

        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(4)

        self._bar: Optional[QWidget] = None
        self.btn_split: Optional[QPushButton] = None
        self.btn_side: Optional[QPushButton] = None
        self.btn_hold: Optional[QPushButton] = None
        self.btn_reset: Optional[QPushButton] = None
        self.zoom_label: Optional[QLabel] = None
        if toolbar:
            self._build_toolbar()

        self._canvas = _CompareCanvas(self)
        self._root.addWidget(self._canvas, 1)

    # ---------- 工具栏 ----------
    def _build_toolbar(self) -> None:
        bar = QWidget(self)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.btn_split = QPushButton("分屏", bar)
        self.btn_split.setCheckable(True)
        self.btn_split.setChecked(True)
        self.btn_side = QPushButton("并排", bar)
        self.btn_side.setCheckable(True)
        group = QButtonGroup(bar)
        group.setExclusive(True)
        group.addButton(self.btn_split)
        group.addButton(self.btn_side)
        self.btn_split.clicked.connect(lambda: self.set_mode("split"))
        self.btn_side.clicked.connect(lambda: self.set_mode("side"))
        self.btn_hold = QPushButton("按住看原图", bar)
        self.btn_hold.setObjectName("secondaryBtn")
        self.btn_hold.pressed.connect(lambda: self.set_hold_original(True))
        self.btn_hold.released.connect(lambda: self.set_hold_original(False))
        self.btn_reset = QPushButton("重置视图", bar)
        self.btn_reset.setObjectName("secondaryBtn")
        self.btn_reset.clicked.connect(self.reset_view)
        self.zoom_label = QLabel("100%", bar)
        self.zoom_label.setObjectName("hintLabel")
        for w in (self.btn_split, self.btn_side, self.btn_hold, self.btn_reset):
            lay.addWidget(w)
        lay.addStretch(1)
        lay.addWidget(self.zoom_label)
        self._bar = bar
        self._root.addWidget(bar, 0)

    # ---------- 数据 ----------
    def set_images(self, before: object, after: object) -> None:
        """同时设置原图与处理结果，并重置视图状态。"""
        self._before = _to_qimage(before)
        self._after = _to_qimage(after)
        self.reset_view()

    def clear(self) -> None:
        self._before = None
        self._after = None
        self.reset_view()

    @property
    def has_images(self) -> bool:
        return self._before is not None and self._after is not None

    # ---------- 状态 ----------
    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        if mode not in ("split", "side"):
            raise ValueError("mode 仅支持 split / side")
        if mode == self._mode:
            self._sync_buttons()
            return
        self._mode = mode
        self._sync_buttons()
        self._canvas.update()
        self.mode_changed.emit(mode)

    def _sync_buttons(self) -> None:
        if self.btn_split is not None and self.btn_side is not None:
            self.btn_split.setChecked(self._mode == "split")
            self.btn_side.setChecked(self._mode == "side")

    @property
    def split_ratio(self) -> float:
        return self._split_ratio

    def set_split_ratio(self, ratio: float) -> None:
        self._split_ratio = min(0.95, max(0.05, float(ratio)))
        self._canvas.update()

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, zoom: float, anchor: QPointF | None = None) -> None:
        new_zoom = min(MAX_ZOOM, max(MIN_ZOOM, float(zoom)))
        if abs(new_zoom - self._zoom) < 1e-6:
            return
        if anchor is None:
            anchor = QPointF(self._canvas.width() / 2.0, self._canvas.height() / 2.0)
        center = QPointF(self._canvas.width() / 2.0, self._canvas.height() / 2.0)
        k = new_zoom / self._zoom
        self._pan = QPointF(
            (anchor.x() - center.x()) - (anchor.x() - center.x() - self._pan.x()) * k,
            (anchor.y() - center.y()) - (anchor.y() - center.y() - self._pan.y()) * k,
        )
        self._zoom = new_zoom
        self._update_zoom_label()
        self._canvas.update()

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom * 1.25)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom / 1.25)

    def reset_view(self) -> None:
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._split_ratio = 0.5
        self._hold_original = False
        self._sync_buttons()
        self._update_zoom_label()
        if self._canvas is not None:
            self._canvas.update()

    def set_hold_original(self, hold: bool) -> None:
        value = bool(hold)
        if value == self._hold_original:
            return
        self._hold_original = value
        self._canvas.update()

    @property
    def holding_original(self) -> bool:
        return self._hold_original

    def _update_zoom_label(self) -> None:
        if self.zoom_label is not None:
            self.zoom_label.setText(f"{int(round(self._zoom * 100))}%")

    # ---------- 内部绘制几何 ----------
    def _fit_scale(self, area: QRectF) -> float:
        if not self.has_images:
            return 1.0
        img = self._after if self._after is not None else self._before
        assert img is not None
        iw, ih = max(1, img.width()), max(1, img.height())
        aw, ah = max(1.0, area.width()), max(1.0, area.height())
        return min(aw / iw, ah / ih) * 0.98

    def _areas(self) -> tuple[QRectF, Optional[QRectF]]:
        r = QRectF(self._canvas.rect())
        if self._mode == "side":
            half = (r.width() - 2.0) / 2.0
            left = QRectF(r.left(), r.top(), half, r.height())
            right = QRectF(r.left() + half + 2.0, r.top(), half, r.height())
            return left, right
        return r, None

    def _draw_image(self, painter: QPainter, img: QImage, area: QRectF, scale: float) -> None:
        iw, ih = img.width(), img.height()
        disp_w, disp_h = iw * scale, ih * scale
        cx = area.center().x() + self._pan.x()
        cy = area.center().y() + self._pan.y()
        target = QRectF(cx - disp_w / 2.0, cy - disp_h / 2.0, disp_w, disp_h)
        painter.save()
        painter.setClipRect(area)
        if scale * self._fit_scale(area) >= 2.0:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        else:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(target, img)
        painter.restore()

    def _paint(self, painter: QPainter) -> None:
        painter.fillRect(self._canvas.rect(), QColor(24, 26, 31))
        if not self.has_images:
            painter.setPen(QColor(150, 156, 168))
            painter.setFont(QFont("Microsoft YaHei UI", 10))
            painter.drawText(self._canvas.rect(), Qt.AlignmentFlag.AlignCenter, "暂无可对比的图片")
            return
        before = self._before
        after = self._after
        assert before is not None and after is not None

        left_area, right_area = self._areas()
        scale_factor = self._zoom
        fit = self._fit_scale(left_area) * scale_factor

        if self._hold_original:
            self._draw_image(painter, before, QRectF(self._canvas.rect()), fit)
            self._draw_label(painter, "原图", self._canvas.rect(), left=True)
            return

        if self._mode == "side" and right_area is not None:
            self._draw_image(painter, before, left_area, fit)
            self._draw_image(painter, after, right_area, fit)
            self._draw_label(painter, "原图", left_area, left=True)
            self._draw_label(painter, "处理结果", right_area, left=False)
            painter.setPen(QPen(QColor(70, 74, 84), 1))
            x = left_area.right() + 1.0
            painter.drawLine(QPointF(x, 0), QPointF(x, self._canvas.height()))
            return

        # split：结果铺底，左侧裁剪显示原图
        full = QRectF(self._canvas.rect())
        self._draw_image(painter, after, full, fit)
        split_x = full.width() * self._split_ratio
        painter.save()
        painter.setClipRect(QRectF(0, 0, split_x, full.height()))
        self._draw_image(painter, before, full, fit)
        painter.restore()
        self._draw_label(painter, "原图", QRectF(0, 0, split_x, full.height()), left=True)
        self._draw_label(painter, "处理结果", QRectF(split_x, 0, full.width() - split_x, full.height()), left=False)
        # 分隔线 + 手柄
        pen = QPen(QColor(255, 255, 255, 220), 2)
        painter.setPen(pen)
        painter.drawLine(QPointF(split_x, 0), QPointF(split_x, full.height()))
        cy = full.height() / 2.0
        painter.setBrush(QColor(255, 255, 255, 230))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(split_x, cy), 13, 13)
        painter.setPen(QPen(QColor(40, 44, 54), 2))
        painter.drawText(
            QRectF(split_x - 13, cy - 13, 26, 26),
            Qt.AlignmentFlag.AlignCenter,
            "⇄",
        )

    def _draw_label(self, painter: QPainter, text: str, area: QRectF, *, left: bool) -> None:
        if area.width() < 70:
            return
        painter.save()
        painter.setFont(QFont("Microsoft YaHei UI", 9, QFont.Weight.DemiBold))
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(text) + 16
        th = fm.height() + 8
        x = area.left() + 10 if left else area.right() - tw - 10
        y = area.top() + 10
        bg = QRectF(x, y, tw, th)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 140))
        painter.drawRoundedRect(bg, 6, 6)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(bg, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class _CompareCanvas(QWidget):
    """内部绘制面：把鼠标/滚轮/键盘事件交给 CompareView 处理。"""

    def __init__(self, owner: CompareView) -> None:
        super().__init__(owner)
        self._owner = owner
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        self._owner._paint(painter)
        painter.end()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._owner._canvas.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._owner.has_images:
                return
            pos = event.position()
            if self._owner.mode == "split" and not self._owner._hold_original:
                split_x = self.width() * self._owner._split_ratio
                if abs(pos.x() - split_x) <= 22:
                    self._owner._dragging_split = True
                    self.setCursor(Qt.CursorShape.SplitHCursor)
                    return
            self._owner._panning = True
            self._owner._last_mouse = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if self._owner._dragging_split:
            self._owner.set_split_ratio(pos.x() / max(1, self.width()))
            event.accept()
            return
        if self._owner._panning:
            delta = pos.toPoint() - self._owner._last_mouse
            self._owner._last_mouse = pos.toPoint()
            self._owner._pan += QPointF(delta)
            self._owner._canvas.update()
            event.accept()
            return
        if self._owner.has_images and self._owner.mode == "split" and not self._owner._hold_original:
            near = abs(pos.x() - self.width() * self._owner._split_ratio) <= 22
            self.setCursor(Qt.CursorShape.SplitHCursor if near else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._owner._dragging_split = False
        self._owner._panning = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._owner.reset_view()
            event.accept()

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self._owner.has_images:
            return
        steps = event.angleDelta().y() / 120.0
        if abs(steps) < 1e-6:
            return
        self._owner.set_zoom(self._owner._zoom * (1.15 ** steps), event.position())
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._owner.set_hold_original(True)
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self._owner.zoom_in()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Minus:
            self._owner.zoom_out()
            event.accept()
            return
        if event.key() == Qt.Key.Key_0:
            self._owner.reset_view()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._owner.set_hold_original(False)
            event.accept()
            return
        super().keyReleaseEvent(event)


def show_compare_dialog(
    parent: QWidget | None,
    before: object,
    after: object,
    *,
    title: str = "前后对比",
) -> QDialog:
    """打开非模态前后对比窗口；返回对话框（父窗口负责持有引用）。"""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(960, 660)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(10, 10, 10, 10)
    view = CompareView(dlg)
    view.set_images(before, after)
    lay.addWidget(view, 1)
    dlg.setModal(False)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dlg.show()
    return dlg


__all__ = ["CompareView", "qimage_from_rgb", "show_compare_dialog"]