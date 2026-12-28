"""可交互画布：显示图片/视频帧，支持矩形框选、画笔、橡皮擦与标注覆盖层。"""

from __future__ import annotations

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


class ImageCanvas(QWidget):
    content_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(520, 420)
        self.setAcceptDrops(False)
        self.setMouseTracking(True)
        self.mode = "image"  # image | video
        self.tool = "rect"  # rect | brush | eraser
        self.brush_size = 26
        self.base_rgb: np.ndarray | None = None
        self.base_image: QImage | None = None
        self.mask: np.ndarray | None = None
        self.regions: list[tuple[float, float, float, float]] = []
        self.show_overlay = True
        self._overlay_image: QImage | None = None
        self._overlay_dirty = True
        self._undo: list[object] = []
        self._drag_start: tuple[int, int] | None = None
        self._drag_cur: tuple[int, int] | None = None
        self._painting = False
        self._last_pt: tuple[int, int] | None = None

    # ---------- 数据设置 ----------
    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.clear_all()

    def clear_all(self) -> None:
        self.base_rgb = None
        self.base_image = None
        self.mask = None
        self.regions = []
        self._undo.clear()
        self._overlay_image = None
        self._drag_start = None
        self._drag_cur = None
        self._painting = False
        self.update()

    def set_tool(self, tool: str) -> None:
        self.tool = tool

    def set_image(self, rgb: np.ndarray | None, *, reset_annotations: bool = False) -> None:
        if rgb is None:
            self.base_rgb = None
            self.base_image = None
            self.update()
            return
        arr = np.ascontiguousarray(rgb[:, :, :3])
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        self.base_rgb = arr
        h, w = arr.shape[:2]
        self.base_image = QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).copy()
        if reset_annotations:
            self._undo.clear()
            if self.mode == "image":
                self.mask = np.zeros((h, w), dtype=np.uint8)
            else:
                self.regions = []
            self._overlay_dirty = True
        elif self.mode == "image" and (self.mask is None or self.mask.shape[:2] != (h, w)):
            self.mask = np.zeros((h, w), dtype=np.uint8)
            self._overlay_dirty = True
        self.update()

    def set_show_overlay(self, visible: bool) -> None:
        self.show_overlay = bool(visible)
        self.update()

    def has_annotations(self) -> bool:
        if self.mode == "image":
            return self.mask is not None and bool(np.any(self.mask))
        return len(self.regions) > 0

    def get_mask(self) -> np.ndarray | None:
        return None if self.mask is None else self.mask.copy()

    def get_regions(self) -> list[tuple[float, float, float, float]]:
        return list(self.regions)

    # ---------- 撤销 / 清空 ----------
    def _push_undo(self) -> None:
        if self.mode == "image" and self.mask is not None:
            self._undo.append(self.mask.copy())
        elif self.mode == "video":
            self._undo.append(list(self.regions))
        if len(self._undo) > 30:
            self._undo.pop(0)

    def undo(self) -> None:
        if not self._undo:
            return
        state = self._undo.pop()
        if self.mode == "image" and isinstance(state, np.ndarray) and self.mask is not None:
            if state.shape == self.mask.shape:
                self.mask = state
                self._overlay_dirty = True
        elif self.mode == "video" and isinstance(state, list):
            self.regions = list(state)
        self.update()
        self.content_changed.emit()

    def clear_annotations(self) -> None:
        if not self.has_annotations():
            return
        self._push_undo()
        if self.mode == "image" and self.mask is not None:
            self.mask[:] = 0
            self._overlay_dirty = True
        else:
            self.regions = []
        self.update()
        self.content_changed.emit()

    # ---------- 坐标与覆盖层 ----------
    def _view_transform(self) -> tuple[float, float, float]:
        if self.base_rgb is None:
            return 0.0, 0.0, 1.0
        ih, iw = self.base_rgb.shape[:2]
        margin = 14.0
        avail_w = max(1.0, self.width() - 2 * margin)
        avail_h = max(1.0, self.height() - 2 * margin)
        scale = min(avail_w / iw, avail_h / ih)
        dw, dh = iw * scale, ih * scale
        ox = (self.width() - dw) / 2.0
        oy = (self.height() - dh) / 2.0
        return ox, oy, scale

    def _to_image(self, pos: QPointF) -> tuple[int, int]:
        ox, oy, scale = self._view_transform()
        ix = int(round((pos.x() - ox) / scale))
        iy = int(round((pos.y() - oy) / scale))
        if self.base_rgb is not None:
            ih, iw = self.base_rgb.shape[:2]
            ix = max(0, min(iw - 1, ix))
            iy = max(0, min(ih - 1, iy))
        return ix, iy

    def _to_widget_rect(self, x: float, y: float, w: float, h: float) -> QRectF:
        ox, oy, scale = self._view_transform()
        return QRectF(ox + x * scale, oy + y * scale, w * scale, h * scale)

    def _rebuild_overlay(self) -> None:
        self._overlay_dirty = False
        if self.mode != "image" or self.mask is None:
            self._overlay_image = None
            return
        h, w = self.mask.shape[:2]
        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        sel = self.mask > 0
        if np.any(sel):
            rgba[sel] = (255, 52, 72, 105)
        self._overlay_image = QImage(rgba.data, w, h, w * 4, QImage.Format_RGBA8888).copy()

    def _draw_region_rect(self, painter: QPainter, rect: QRectF, label: str | None = None) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 45, 65, 62))
        painter.drawRoundedRect(rect, 3, 3)
        pen = QPen(QColor(255, 45, 65, 235), 2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 3, 3)
        if label:
            painter.setFont(QFont("Microsoft YaHei UI", 8, QFont.Weight.Bold))
            badge = QRectF(rect.left() + 3, rect.top() + 3, 18, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 45, 65, 225))
            painter.drawRoundedRect(badge, 4, 4)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)

    # ---------- 事件 ----------
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self.base_rgb is None or self.base_image is None:
            painter.fillRect(self.rect(), QColor("#f7f9fc"))
            pen = QPen(QColor("#c8d4e8"), 2, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            r = self.rect().adjusted(22, 22, -22, -22)
            painter.drawRoundedRect(r, 16, 16)
            painter.setPen(QColor("#8b9bb3"))
            painter.setFont(QFont("Microsoft YaHei UI", 12, QFont.Weight.DemiBold))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "拖入图片或视频\n或点击右上角「打开文件」",
            )
            painter.end()
            return

        ox, oy, scale = self._view_transform()
        ih, iw = self.base_rgb.shape[:2]
        target = QRectF(ox, oy, iw * scale, ih * scale)
        painter.drawImage(target, self.base_image)

        if self.show_overlay:
            if self.mode == "image" and self.mask is not None:
                if self._overlay_dirty:
                    self._rebuild_overlay()
                if self._overlay_image is not None:
                    painter.drawImage(target, self._overlay_image)
            elif self.mode == "video":
                for idx, (x, y, w, h) in enumerate(self.regions, start=1):
                    self._draw_region_rect(painter, self._to_widget_rect(x, y, w, h), str(idx))

            if self._drag_start is not None and self._drag_cur is not None and self.tool == "rect":
                x0, y0 = self._drag_start
                x1, y1 = self._drag_cur
                rx, ry = min(x0, x1), min(y0, y1)
                rw, rh = abs(x1 - x0), abs(y1 - y0)
                if rw >= 2 and rh >= 2:
                    self._draw_region_rect(painter, self._to_widget_rect(rx, ry, rw, rh))

            if self._painting and self._last_pt is not None and self.mode == "image":
                wx, wy = self._last_pt
                r = max(2.0, self.brush_size * scale)
                color = QColor(255, 52, 72, 110) if self.tool == "brush" else QColor(255, 255, 255, 150)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawEllipse(QPointF(ox + wx * scale, oy + wy * scale), r, r)

        # 底部角标：当前显示的是原图还是预览
        painter.setPen(QColor("#7b8ba3"))
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.base_rgb is None or not self.show_overlay or event.button() != Qt.MouseButton.LeftButton:
            return
        if self.mode == "video" and self.tool != "rect":
            return
        pt = self._to_image(event.position())
        if self.tool == "rect":
            self._drag_start = pt
            self._drag_cur = pt
            self.update()
        else:
            self._push_undo()
            self._painting = True
            self._last_pt = pt
            self._paint_at(pt, pt)
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.base_rgb is None or not self.show_overlay:
            return
        if self._drag_start is not None:
            self._drag_cur = self._to_image(event.position())
            self.update()
        elif self._painting and self._last_pt is not None:
            pt = self._to_image(event.position())
            self._paint_at(self._last_pt, pt)
            self._last_pt = pt
            self._overlay_dirty = True
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._drag_start is not None and self._drag_cur is not None and self.base_rgb is not None:
            x0, y0 = self._drag_start
            x1, y1 = self._drag_cur
            self._drag_start = None
            self._drag_cur = None
            rx, ry = min(x0, x1), min(y0, y1)
            rw, rh = abs(x1 - x0), abs(y1 - y0)
            if rw >= 3 and rh >= 3:
                self._push_undo()
                if self.mode == "image" and self.mask is not None:
                    self.mask[ry : ry + rh, rx : rx + rw] = 255
                    self._overlay_dirty = True
                else:
                    self.regions.append((float(rx), float(ry), float(rw), float(rh)))
                self.content_changed.emit()
            self.update()
        elif self._painting:
            self._painting = False
            self._last_pt = None
            self._overlay_dirty = True
            self.update()
            self.content_changed.emit()

    def _paint_at(self, p0: tuple[int, int], p1: tuple[int, int]) -> None:
        if self.mode != "image" or self.mask is None:
            return
        val = 255 if self.tool == "brush" else 0
        thickness = max(2, int(self.brush_size * 2))
        if p0 == p1:
            cv2.circle(self.mask, p0, max(1, self.brush_size), val, -1, lineType=cv2.LINE_AA)
        else:
            cv2.line(self.mask, p0, p1, val, thickness, lineType=cv2.LINE_AA)
        self._overlay_dirty = True